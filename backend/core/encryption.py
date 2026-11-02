"""Backups verschlüsseln (Spec §65, WP-037c1, Entscheidung F-006).

**GnuPG als externes Werkzeug, keine Python-Abhängigkeit.** Die Begründung steht in F-006:
kein kompilierter Anteil im Image, und wer den Schlüssel verwaltet, ist der Betreiber und
nicht diese Anwendung.

**Zwei Betriebsarten, für zwei verschiedene Gefahren** — und die Anlage sagt bei jedem Backup,
welche gilt:

* **Empfänger** (`--recipient`, öffentlicher Schlüssel): der private Schlüssel liegt
  woanders, also kann selbst jemand mit vollem Zugriff auf die Anlage die Backups nicht lesen.
  Der Preis: **die Anlage kann ihre eigenen Backups nicht prüfen.** Sie sagt das, statt „in
  Ordnung" zu melden.
* **Passphrase** (symmetrisch): die Anlage kann vollständig prüfen — entschlüsseln,
  Prüfsummen vergleichen, verwerfen. Der Preis: der Schlüssel liegt neben dem Backup. Das
  schützt gegen eine gestohlene Platte, nicht gegen jemanden, der die Maschine hat.

**Das unverschlüsselte Manifest daneben ist Absicht.** Es trägt Zeitpunkt, Zeilenzahlen und
die Prüfsumme der **verschlüsselten** Datei. Damit ist der häufigste Fall von „unlesbar" —
halb kopiert, Bitfehler auf dem NAS — **ohne Schlüssel** erkennbar. Der Preis ist verratene
Metadaten: wann gesichert wurde und wie viele Zeilen drin sind. Kein Inhalt, aber es gehört
gesagt (§58).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import tarfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.logging import get_logger

log = get_logger(__name__)

SUFFIX = ".tar.gpg"
MANIFEST_SUFFIX = ".manifest.json"
GPG = "gpg"
CHUNK = 1024 * 1024


class EncryptionError(RuntimeError):
    """Verschlüsseln oder Entschlüsseln ist gescheitert.

    Ein eigener Fehler, weil der Aufrufer ihn anders behandelt als einen Schreibfehler: ein
    Backup, das geschrieben aber nicht verschlüsselt wurde, liegt **im Klartext** da und muss
    weg — sonst ist die Verschlüsselung eine Zusage, die nicht gilt.
    """


@dataclass(frozen=True, slots=True)
class Recipe:
    """Wie verschlüsselt wird — oder dass nicht verschlüsselt wird.

    Als eigenes Objekt und nicht zwei Einstellungen: „Empfänger **und** Passphrase gesetzt"
    ist ein Widerspruch, den jemand sonst zur Laufzeit ausbaden müsste, und zwar an der
    Stelle, an der ein Backup gerade halb geschrieben ist.
    """

    recipient: str | None = None
    passphrase: str | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.recipient or self.passphrase)

    @property
    def verifiable(self) -> bool:
        """Ob die Anlage ein eigenes Backup **inhaltlich** prüfen kann.

        Nur mit Passphrase. Mit einem Empfänger-Schlüssel fehlt ihr der private Schlüssel —
        absichtlich, denn genau das ist der Sinn dieser Betriebsart.
        """
        return bool(self.passphrase)

    @property
    def describe(self) -> str:
        if self.recipient:
            return f"verschlüsselt für '{self.recipient}' (öffentlicher Schlüssel)"
        if self.passphrase:
            return "verschlüsselt mit Passphrase"
        return "unverschlüsselt"

    @classmethod
    def from_settings(cls, settings: Any) -> Recipe:
        recipient = getattr(settings, "backup_gpg_recipient", None) or None
        passphrase = getattr(settings, "backup_gpg_passphrase", None) or None
        if recipient and passphrase:
            raise EncryptionError(
                "Empfänger und Passphrase sind beide gesetzt. Das sind zwei verschiedene "
                "Betriebsarten für zwei verschiedene Gefahren — entscheiden Sie sich für eine "
                "(MOTHERPLANT_BACKUP_GPG_RECIPIENT oder MOTHERPLANT_BACKUP_GPG_PASSPHRASE)."
            )
        return cls(recipient=recipient, passphrase=passphrase)


async def available() -> bool:
    """Ob `gpg` benutzbar ist.

    Geprüft und nicht vorausgesetzt: das Image bringt es mit, aber wer das Backend anders
    baut, hat es vielleicht nicht — und eine Verschlüsselung, die stillschweigend ausfällt,
    ist die schlechteste von allen.
    """
    return shutil.which(GPG) is not None


async def encrypt(directory: Path, recipe: Recipe, *, rows: int, images: int) -> Path:
    """Packt ein Backup-Verzeichnis und verschlüsselt es.

    Ergebnis: `<verzeichnis>.tar.gpg` und daneben `<verzeichnis>.manifest.json` mit der
    Prüfsumme der verschlüsselten Datei.

    **Das Klartext-Verzeichnis wird danach entfernt.** Eines stehenzulassen hiesse, dass die
    Verschlüsselung nichts bewirkt: der Angreifer nimmt einfach die andere Datei.

    Bricht es ab, bleibt das Verzeichnis stehen und der Fehler wird geworfen — ein halb
    geschriebenes `.gpg` wird gelöscht. Von zwei unvollständigen Zuständen ist der
    verständlichere zu wählen: „unverschlüsselt vorhanden" ist ein Zustand, den man sieht,
    „verschlüsselt und unbrauchbar" nicht.
    """
    if not recipe.enabled:
        raise EncryptionError("Kein Empfänger und keine Passphrase — nichts zu verschlüsseln.")
    if not await available():
        raise EncryptionError(
            "`gpg` ist nicht vorhanden. Das mitgelieferte Image bringt es mit — wer das "
            "Backend selbst baut, muss `gnupg` installieren, sonst gibt es keine "
            "verschlüsselten Backups."
        )

    archive = directory.with_suffix(".tar")
    target = Path(str(directory) + SUFFIX)
    try:
        await asyncio.to_thread(_pack, directory, archive)
        await _gpg_encrypt(archive, target, recipe)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    finally:
        archive.unlink(missing_ok=True)

    manifest = Path(str(directory) + MANIFEST_SUFFIX)
    manifest.write_text(
        json.dumps(
            {
                "encrypted_file": target.name,
                "sha256": await asyncio.to_thread(_digest, target),
                "bytes": target.stat().st_size,
                "created_at": datetime.now(UTC).isoformat(),
                "rows": rows,
                "images": images,
                "mode": "recipient" if recipe.recipient else "passphrase",
                "recipient": recipe.recipient,
                "verifiable_here": recipe.verifiable,
                "note": (
                    "Dieses Manifest ist absichtlich unverschlüsselt: damit ist eine "
                    "beschädigte Datei ohne Schlüssel erkennbar — der häufigste Fall von "
                    "'unlesbar'. Es verrät Metadaten (Zeitpunkt, Zeilenzahl), keinen Inhalt."
                ),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    shutil.rmtree(directory)
    log.info(
        "Backup verschlüsselt",
        extra={"datei": target.name, "art": recipe.describe, "bytes": target.stat().st_size},
    )
    return target


def _pack(directory: Path, archive: Path) -> None:
    """Packt das Verzeichnis. `tar` und nicht `zip`: Rechte und Symlinks bleiben, und der
    Datenstrom lässt sich ohne Zwischendatei durch `gpg` schicken — hier trotzdem als Datei,
    weil ein abgebrochener Lauf sonst ein halbes Archiv im Speicher hätte."""
    with tarfile.open(archive, "w") as handle:
        handle.add(directory, arcname=directory.name)


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


async def _gpg_encrypt(source: Path, target: Path, recipe: Recipe) -> None:
    if recipe.recipient:
        arguments = [
            GPG,
            "--batch",
            "--yes",
            "--encrypt",
            # `--trust-model always`: sonst verlangt gpg eine Vertrauensentscheidung an einem
            # Terminal, das es hier nicht gibt. Wer den Schlüssel einträgt, hat sie getroffen.
            "--trust-model",
            "always",
            "--recipient",
            recipe.recipient,
            "--output",
            str(target),
            str(source),
        ]
    else:
        arguments = [
            GPG,
            "--batch",
            "--yes",
            "--symmetric",
            "--cipher-algo",
            "AES256",
            "--passphrase-fd",
            "0",
            "--output",
            str(target),
            str(source),
        ]
    await _run(arguments, stdin=None if recipe.recipient else (recipe.passphrase or ""))


async def decrypt(source: Path, target_dir: Path, recipe: Recipe) -> Path:
    """Entschlüsselt und entpackt ein Backup. Liefert das entpackte Verzeichnis.

    Braucht den privaten Schlüssel (Empfänger-Betrieb) oder die Passphrase. Auf der Anlage
    selbst funktioniert das im Empfänger-Betrieb **nicht** — und das ist so gewollt.
    """
    if not await available():
        raise EncryptionError("`gpg` ist nicht vorhanden.")

    target_dir.mkdir(parents=True, exist_ok=True)
    archive = target_dir / (source.name.removesuffix(SUFFIX) + ".tar")
    arguments = [GPG, "--batch", "--yes", "--decrypt", "--output", str(archive), str(source)]
    if recipe.passphrase:
        arguments = [
            GPG,
            "--batch",
            "--yes",
            "--passphrase-fd",
            "0",
            "--decrypt",
            "--output",
            str(archive),
            str(source),
        ]
    await _run(arguments, stdin=recipe.passphrase or None)

    try:
        await asyncio.to_thread(_unpack, archive, target_dir)
    finally:
        archive.unlink(missing_ok=True)

    unpacked = target_dir / source.name.removesuffix(SUFFIX)
    if not unpacked.is_dir():
        raise EncryptionError(
            f"Nach dem Entpacken fehlt {unpacked.name} — das Archiv hat einen anderen Aufbau "
            f"als erwartet."
        )
    return unpacked


def _unpack(archive: Path, target_dir: Path) -> None:
    with tarfile.open(archive, "r") as handle:
        # `filter="data"`: keine absoluten Pfade, keine Gerätedateien, kein Ausbruch aus dem
        # Zielverzeichnis. Ein Backup ist Daten und kein Installationsprogramm.
        handle.extractall(target_dir, filter="data")


async def _run(arguments: list[str], *, stdin: str | None) -> None:
    process = await asyncio.create_subprocess_exec(
        *arguments,
        stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, error = await process.communicate(stdin.encode() if stdin is not None else None)
    if process.returncode != 0:
        # Der Text von gpg ist die einzige Information, die es gibt — er sagt „no public key",
        # „bad passphrase" oder „decryption failed", und das ist genau der Unterschied, den
        # jemand braucht.
        raise EncryptionError(
            f"gpg ist mit Code {process.returncode} gescheitert: "
            f"{error.decode(errors='replace').strip() or 'keine Ausgabe'}"
        )


@dataclass(frozen=True, slots=True)
class Check:
    """Was sich an einem verschlüsselten Backup prüfen liess — **und was nicht**."""

    path: Path
    intact: bool
    """Ob die verschlüsselte Datei unbeschädigt ist (Prüfsumme aus dem Manifest)."""

    content_checked: bool
    """Ob auch der Inhalt geprüft wurde. Im Empfänger-Betrieb **nie**."""

    problems: list[str]
    note: str

    @property
    def no_problems_found(self) -> bool:
        """Ob nichts gefunden wurde — **nicht** „geprüft und in Ordnung".

        Der Name ist lang und absichtlich so: `ok` würde im Empfänger-Betrieb `True` liefern,
        obwohl der Inhalt nie angesehen wurde, und wer nur diese Eigenschaft liest, hätte eine
        Zusage in der Hand, die niemand gegeben hat. „Kein Problem gefunden" und „geprüft"
        sind zwei Aussagen; `content_checked` sagt, welche gilt.
        """
        return self.intact and not self.problems

    @property
    def fully_checked(self) -> bool:
        """Ob Datei **und** Inhalt geprüft sind. Nur mit Passphrase möglich."""
        return self.no_problems_found and self.content_checked


async def check(path: Path, recipe: Recipe) -> Check:
    """Prüft ein verschlüsseltes Backup — so weit es hier geht.

    **Das ist die Antwort auf „wie merkt jemand, dass er ein unlesbares Backup hat?"** — und
    sie ist zweigeteilt, weil die Wahrheit zweigeteilt ist:

    * Die Prüfsumme aus dem unverschlüsselten Manifest fängt **Beschädigung**, und das ist
      der häufigste Fall. Sie braucht keinen Schlüssel.
    * Ein falscher oder verlorener Schlüssel lässt sich hier nur mit Passphrase feststellen.
      Im Empfänger-Betrieb sagt `content_checked = False` genau das — statt „in Ordnung" zu
      melden, was die gefährlichere Antwort wäre.
    """
    problems: list[str] = []
    manifest_path = Path(str(path).removesuffix(SUFFIX) + MANIFEST_SUFFIX)
    intact = False

    if not manifest_path.exists():
        problems.append(
            f"Kein Manifest neben {path.name} — dann ist eine Beschädigung nur mit Schlüssel "
            f"feststellbar."
        )
    else:
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
        digest = await asyncio.to_thread(_digest, path)
        intact = digest == document.get("sha256")
        if not intact:
            problems.append(
                "Die Prüfsumme weicht ab — die Datei ist beschädigt oder wurde verändert. "
                "Ein Entschlüsseln wird scheitern."
            )

    content_checked = False
    if recipe.verifiable and intact:
        import tempfile

        with tempfile.TemporaryDirectory() as temporary:
            try:
                unpacked = await decrypt(path, Path(temporary), recipe)
            except EncryptionError as error:
                problems.append(f"Entschlüsseln gescheitert: {error}")
            else:
                from core.backup import verify_files

                problems.extend(await asyncio.to_thread(verify_files, unpacked))
                content_checked = True

    return Check(
        path=path,
        intact=intact,
        content_checked=content_checked,
        problems=problems,
        note=(
            "Inhalt geprüft: entschlüsselt, Prüfsummen der Tabellen verglichen, verworfen."
            if content_checked
            else (
                "Nur die verschlüsselte Datei geprüft. Der Inhalt lässt sich hier nicht "
                "prüfen, weil der private Schlüssel absichtlich nicht auf dieser Anlage "
                "liegt — probieren Sie den Restore einmal dort, wo er liegt."
                if recipe.recipient
                else "Inhalt nicht geprüft."
            )
        ),
    )
