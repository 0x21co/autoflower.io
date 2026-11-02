"""Verschlüsselte Backups (Spec §65, WP-037c1, Entscheidung F-006).

**Die Frage, um die es geht, ist nicht „lässt sich das verschlüsseln", sondern „wie merkt
jemand, dass er ein unlesbares Backup hat".** Ohne Antwort darauf ist Verschlüsselung ein Weg,
Daten zu verlieren. Die Tests prüfen darum vor allem die drei Arten von „unlesbar":

* beschädigte Datei — erkennbar **ohne** Schlüssel, über das Manifest daneben;
* falsche Passphrase — erkennbar, wenn die Anlage den Schlüssel hat;
* fehlender privater Schlüssel (Empfänger-Betrieb) — **nicht** erkennbar, und die Prüfung sagt
  genau das statt „in Ordnung".
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.encryption import (
    MANIFEST_SUFFIX,
    SUFFIX,
    EncryptionError,
    Recipe,
    available,
    check,
    decrypt,
    encrypt,
)

PASSPHRASE = "ein-langes-passwort-fuers-backup"


def make_backup(root: Path, *, name: str = "20260828T030000Z") -> Path:
    """Ein Backup-Verzeichnis in der Form, die `core.backup.dump` schreibt."""
    target = root / name
    (target / "data").mkdir(parents=True)
    (target / "media" / "2026" / "08").mkdir(parents=True)

    rows = [json.dumps({"id": index}) for index in range(3)]
    content = "\n".join(rows) + "\n"
    (target / "data" / "grow.ndjson").write_text(content, encoding="utf-8")
    (target / "media" / "2026" / "08" / "bild.png").write_bytes(b"\x89PNG-nicht-echt")

    import hashlib

    (target / "manifest.json").write_text(
        json.dumps(
            {
                "format_version": 1,
                "created_at": "2026-08-28T03:00:00+00:00",
                "tables": [
                    {
                        "name": "grow",
                        "rows": len(rows),
                        "sha256": hashlib.sha256(content.encode()).hexdigest(),
                    }
                ],
                "images": 1,
            }
        ),
        encoding="utf-8",
    )
    return target


@pytest.fixture
async def gpg_available() -> bool:
    """Ohne `gpg` werden diese Tests übersprungen — mit einem Grund.

    Das mitgelieferte Image bringt es mit (Dockerfile, F-006). Wer das Backend selbst baut und
    es weglässt, soll hier nicht rot sehen, aber auch nicht glauben, es sei geprüft.
    """
    return await available()


# ── Die Wahl der Betriebsart ──────────────────────────────────────────────────


def test_both_at_once_is_refused() -> None:
    """**Zwei Antworten auf zwei verschiedene Gefahren** — beide gleichzeitig zu setzen ist ein
    Widerspruch, den der Aufrufer sonst mitten in einem halb geschriebenen Backup ausbaden
    müsste."""

    class Settings:
        backup_gpg_recipient = "jemand@example.com"
        backup_gpg_passphrase = "geheim"

    with pytest.raises(EncryptionError) as error:
        Recipe.from_settings(Settings())
    assert "entscheiden Sie sich" in str(error.value)


def test_without_a_key_nothing_is_encrypted() -> None:
    """Die Vorgabe: unverschlüsselt, damit ein frischer Aufbau ein Backup bekommt, bevor
    jemand einen Schlüssel eingerichtet hat."""

    class Settings:
        backup_gpg_recipient = None
        backup_gpg_passphrase = None

    recipe = Recipe.from_settings(Settings())
    assert not recipe.enabled
    assert recipe.describe == "unverschlüsselt"


def test_the_mode_is_named_in_one_sentence() -> None:
    """`describe` steht in `/health` und in jedem Backup-Ergebnis — „es gibt ein Backup" ohne
    diese Angabe lässt offen, ob dort Klartext liegt."""
    assert "öffentlicher Schlüssel" in Recipe(recipient="a@b.c").describe
    assert "Passphrase" in Recipe(passphrase="x").describe


def test_only_a_passphrase_makes_it_verifiable_here() -> None:
    """Mit einem Empfänger-Schlüssel fehlt der private — **absichtlich**, denn genau das ist
    der Sinn dieser Betriebsart."""
    assert Recipe(passphrase="x").verifiable
    assert not Recipe(recipient="a@b.c").verifiable


# ── Verschlüsseln und zurück ──────────────────────────────────────────────────


async def test_a_backup_round_trip(tmp_path: Path, gpg_available: bool) -> None:
    if not gpg_available:
        pytest.skip("kein gpg im Image")
    quelle = make_backup(tmp_path)
    recipe = Recipe(passphrase=PASSPHRASE)

    datei = await encrypt(quelle, recipe, rows=3, images=1)
    assert datei.name.endswith(SUFFIX)
    assert not quelle.exists(), "das Klartext-Verzeichnis wird entfernt"

    ziel = tmp_path / "zurueck"
    entpackt = await decrypt(datei, ziel, recipe)
    assert (entpackt / "manifest.json").exists()
    assert (entpackt / "data" / "grow.ndjson").read_text(encoding="utf-8").count("\n") == 3
    assert (entpackt / "media" / "2026" / "08" / "bild.png").exists(), "Bilder sind mit drin"


async def test_the_plaintext_directory_is_gone(tmp_path: Path, gpg_available: bool) -> None:
    """**Eines stehenzulassen hiesse, dass die Verschlüsselung nichts bewirkt** — der
    Angreifer nimmt einfach die andere Datei."""
    if not gpg_available:
        pytest.skip("kein gpg im Image")
    quelle = make_backup(tmp_path)
    await encrypt(quelle, Recipe(passphrase=PASSPHRASE), rows=3, images=1)

    assert not quelle.exists()
    assert list(tmp_path.glob("*.ndjson")) == []


async def test_the_manifest_beside_it_carries_the_checksum(
    tmp_path: Path, gpg_available: bool
) -> None:
    """**Absichtlich unverschlüsselt.** Damit ist eine beschädigte Datei ohne Schlüssel
    erkennbar — der häufigste Fall von „unlesbar". Der Preis sind verratene Metadaten, und der
    steht als Hinweis im Manifest selbst."""
    if not gpg_available:
        pytest.skip("kein gpg im Image")
    quelle = make_backup(tmp_path)
    datei = await encrypt(quelle, Recipe(passphrase=PASSPHRASE), rows=3, images=1)

    manifest = Path(str(datei).removesuffix(SUFFIX) + MANIFEST_SUFFIX)
    document = json.loads(manifest.read_text(encoding="utf-8"))
    assert document["sha256"]
    assert document["rows"] == 3
    assert document["mode"] == "passphrase"
    assert document["verifiable_here"] is True
    assert "Metadaten" in document["note"], "der Preis steht dabei"


# ── Die drei Arten von „unlesbar" ─────────────────────────────────────────────


async def test_a_damaged_file_is_found_without_a_key(tmp_path: Path, gpg_available: bool) -> None:
    """**Der häufigste Fall**, und er braucht keinen Schlüssel: halb kopiert, Bitfehler auf dem
    NAS."""
    if not gpg_available:
        pytest.skip("kein gpg im Image")
    quelle = make_backup(tmp_path)
    datei = await encrypt(quelle, Recipe(passphrase=PASSPHRASE), rows=3, images=1)

    daten = bytearray(datei.read_bytes())
    daten[len(daten) // 2] ^= 0xFF
    datei.write_bytes(bytes(daten))

    # Ohne Schlüssel geprüft — genau der Fall, den ein Empfänger-Backup auch schafft.
    ergebnis = await check(datei, Recipe(recipient="a@b.c"))
    assert not ergebnis.intact
    assert not ergebnis.no_problems_found
    assert "beschädigt" in ergebnis.problems[0]


async def test_a_wrong_passphrase_is_found_when_the_key_is_here(
    tmp_path: Path, gpg_available: bool
) -> None:
    if not gpg_available:
        pytest.skip("kein gpg im Image")
    quelle = make_backup(tmp_path)
    datei = await encrypt(quelle, Recipe(passphrase=PASSPHRASE), rows=3, images=1)

    ergebnis = await check(datei, Recipe(passphrase="etwas-anderes"))
    assert ergebnis.intact, "die Datei selbst ist in Ordnung"
    assert not ergebnis.no_problems_found
    assert not ergebnis.content_checked
    assert any("Entschlüsseln gescheitert" in problem for problem in ergebnis.problems)


async def test_a_missing_manifest_is_named(tmp_path: Path, gpg_available: bool) -> None:
    """Ohne Manifest ist eine Beschädigung nur mit Schlüssel feststellbar — das gehört gesagt,
    nicht verschwiegen."""
    if not gpg_available:
        pytest.skip("kein gpg im Image")
    quelle = make_backup(tmp_path)
    datei = await encrypt(quelle, Recipe(passphrase=PASSPHRASE), rows=3, images=1)
    Path(str(datei).removesuffix(SUFFIX) + MANIFEST_SUFFIX).unlink()

    ergebnis = await check(datei, Recipe(passphrase=PASSPHRASE))
    assert not ergebnis.intact
    assert "Kein Manifest" in ergebnis.problems[0]


async def test_a_full_check_reports_that_it_was_full(tmp_path: Path, gpg_available: bool) -> None:
    """Mit Passphrase geht beides: entschlüsseln, Prüfsummen vergleichen, verwerfen."""
    if not gpg_available:
        pytest.skip("kein gpg im Image")
    quelle = make_backup(tmp_path)
    recipe = Recipe(passphrase=PASSPHRASE)
    datei = await encrypt(quelle, recipe, rows=3, images=1)

    ergebnis = await check(datei, recipe)
    assert ergebnis.fully_checked
    assert ergebnis.content_checked
    assert "verworfen" in ergebnis.note


async def test_a_damaged_content_is_found_by_the_full_check(
    tmp_path: Path, gpg_available: bool
) -> None:
    """**Der Fall, der die Verschlüsselung riskant machen würde:** eine Tabelle im Inneren ist
    beschädigt, die verschlüsselte Datei aber unversehrt. Nur die vollständige Prüfung findet
    das — und sie geht nur mit Passphrase."""
    if not gpg_available:
        pytest.skip("kein gpg im Image")
    quelle = make_backup(tmp_path)
    (quelle / "data" / "grow.ndjson").write_text('{"id": 99}\n', encoding="utf-8")
    recipe = Recipe(passphrase=PASSPHRASE)
    datei = await encrypt(quelle, recipe, rows=3, images=1)

    ergebnis = await check(datei, recipe)
    assert ergebnis.intact, "die Hülle ist heil"
    assert not ergebnis.no_problems_found, "der Inhalt nicht"
    assert any("Prüfsumme" in problem for problem in ergebnis.problems)


async def test_a_recipient_backup_says_what_it_could_not_check(
    tmp_path: Path, gpg_available: bool
) -> None:
    """**Die wichtigste Zeile dieser Datei.**

    Im Empfänger-Betrieb kann die Anlage den Inhalt nicht prüfen — sie hat den privaten
    Schlüssel absichtlich nicht. `no_problems_found` heisst dann „nichts gefunden", nicht
    „geprüft", und der Hinweis sagt, wo der Restore zu probieren ist. `ok` als Name hätte hier
    eine Zusage gegeben, die niemand gegeben hat.
    """
    if not gpg_available:
        pytest.skip("kein gpg im Image")
    quelle = make_backup(tmp_path)
    # Mit Passphrase verschlüsselt, aber als Empfänger-Backup geprüft: dieselbe Lage wie ein
    # echtes Empfänger-Backup, ohne im Test einen Schlüsselbund aufbauen zu müssen.
    datei = await encrypt(quelle, Recipe(passphrase=PASSPHRASE), rows=3, images=1)

    ergebnis = await check(datei, Recipe(recipient="woanders@example.com"))
    assert ergebnis.intact
    assert ergebnis.no_problems_found, "nichts gefunden"
    assert not ergebnis.fully_checked, "aber nicht vollständig geprüft"
    assert not ergebnis.content_checked
    assert "private Schlüssel" in ergebnis.note
    assert "Restore" in ergebnis.note


async def test_encrypting_without_a_key_is_refused(tmp_path: Path) -> None:
    quelle = make_backup(tmp_path)
    with pytest.raises(EncryptionError):
        await encrypt(quelle, Recipe(), rows=3, images=1)
    assert quelle.exists(), "und das Verzeichnis bleibt stehen"


async def test_a_broken_archive_is_not_silently_unpacked(
    tmp_path: Path, gpg_available: bool
) -> None:
    """Ein `.gpg`, das kein Archiv enthält, ist ein Fehler mit Text — nicht ein leeres
    Verzeichnis, das wie ein Restore aussieht."""
    if not gpg_available:
        pytest.skip("kein gpg im Image")
    quelle = tmp_path / "leer"
    quelle.mkdir()
    (quelle / "irgendwas.txt").write_text("kein Backup", encoding="utf-8")
    recipe = Recipe(passphrase=PASSPHRASE)
    datei = await encrypt(quelle, recipe, rows=0, images=0)

    ziel = tmp_path / "zurueck"
    entpackt = await decrypt(datei, ziel, recipe)
    assert entpackt.is_dir(), "entpacken geht — es ist nur kein Backup"

    from core.backup import verify_files

    problems = verify_files(entpackt)
    assert problems and "kein Backup dieses Formats" in problems[0]


async def test_the_shipped_image_has_gpg(gpg_available: bool) -> None:
    """**Geprüft und nicht vorausgesetzt.** Das Image bringt `gnupg` mit (F-006, Dockerfile) —
    wenn dieser Test fehlschlägt, ist es beim Bauen verlorengegangen, und dann gibt es keine
    verschlüsselten Backups."""
    assert gpg_available, "gnupg fehlt im Image — Dockerfile.backend prüfen"
