"""Die persistente Warteschlange (CAMERA_EDGE_NODE.md §11).

**Pflichtbestandteil des MVP, und der Teil mit den Reihenfolgeregeln.** Ein temporaerer
Netzwerkausfall darf keine Aufnahme verlieren — mehrere Stunden ohne Internet sind der
Normalfall, nicht die Ausnahme.

Zwei Dateien je Aufnahme, so wie §11.1 es vorschlaegt:

    /var/lib/motherplant-camera-edge/spool/
    ├── <capture-id>.jpg     das Bild, unveraendert wie es vom Geraet kam
    └── <capture-id>.json    die Metadaten, und der Nachweis, dass das Bild vollstaendig ist

Kein SQLite: §11.1 erlaubt beides, und eine Datenbank fuer eine Warteschlange mit einer
Zeile pro Stunde waere eine Abhaengigkeit und ein Sperrverhalten mehr, ohne dass etwas
davon gebraucht wuerde. Ein Verzeichnis kann man ausserdem mit `ls` verstehen, wenn
morgens um drei etwas klemmt.

**Die JSON-Datei ist die Freigabe, nicht das Bild.** Geschrieben wird erst das JPEG
(vollstaendig, mit `fsync`), dann die Metadaten. Ein Eintrag gilt nur, wenn beide da
sind. Damit gibt es keinen Zustand, in dem die Warteschlange ein halb geschriebenes Bild
hochlaedt — das ist dieselbe Regel wie in `backend/media/storage.py`, aus demselben
Grund, nur in der anderen Richtung.

**Geloescht wird erst, wenn die Cloud bestaetigt hat** (§11.2). Die Reihenfolge dabei ist
umgekehrt: erst die Freigabe, dann das Bild. Bleibt das Bild liegen, ist es Muell und
wird beim naechsten Durchgang aufgeraeumt; eine Freigabe ohne Bild waere ein Eintrag, der
bei jedem Versuch scheitert.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

SUFFIX_BILD = ".jpg"
SUFFIX_META = ".json"
SUFFIX_ROH = ".part"
"""Endung der noch unfertigen Datei. Wird beim Aufraeumen entfernt."""


class SpoolFullError(Exception):
    """Es wird nicht mehr geschrieben — mit dem Grund, der im Zustand sichtbar wird."""


@dataclass(slots=True)
class Eintrag:
    """Eine Aufnahme, die auf ihren Upload wartet."""

    capture_id: str
    captured_at: datetime
    width: int
    height: int
    size_bytes: int
    sha256: str
    camera_id: str
    attempts: int = 0
    last_error: str | None = None
    next_attempt_at: datetime | None = None
    runtime_version: str = ""

    def bild(self, wurzel: Path) -> Path:
        return wurzel / f"{self.capture_id}{SUFFIX_BILD}"

    def meta(self, wurzel: Path) -> Path:
        return wurzel / f"{self.capture_id}{SUFFIX_META}"

    def as_json(self) -> dict[str, Any]:
        return {
            "capture_id": self.capture_id,
            "captured_at": self.captured_at.isoformat(),
            "width": self.width,
            "height": self.height,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "camera_id": self.camera_id,
            "attempts": self.attempts,
            "last_error": self.last_error,
            "next_attempt_at": self.next_attempt_at.isoformat() if self.next_attempt_at else None,
            "runtime_version": self.runtime_version,
        }

    @classmethod
    def from_json(cls, roh: dict[str, Any]) -> Eintrag:
        return cls(
            capture_id=str(roh["capture_id"]),
            captured_at=datetime.fromisoformat(str(roh["captured_at"])),
            width=int(roh.get("width") or 0),
            height=int(roh.get("height") or 0),
            size_bytes=int(roh.get("size_bytes") or 0),
            sha256=str(roh.get("sha256") or ""),
            camera_id=str(roh.get("camera_id") or ""),
            attempts=int(roh.get("attempts") or 0),
            last_error=roh.get("last_error"),
            next_attempt_at=(
                datetime.fromisoformat(str(roh["next_attempt_at"]))
                if roh.get("next_attempt_at")
                else None
            ),
            runtime_version=str(roh.get("runtime_version") or ""),
        )


@dataclass(frozen=True, slots=True)
class Aufraeumbericht:
    """Was die Grenzen erzwungen haben — fuer Log und Heartbeat (§11.3)."""

    nach_alter: int = 0
    notverworfen: int = 0
    waisen: int = 0

    @property
    def etwas_verloren(self) -> bool:
        """Ob eine **nicht hochgeladene** Aufnahme verworfen wurde.

        Der Unterschied ist wichtig: Waisen sind Muell, ein Notverwurf ist Verlust.
        """
        return self.nach_alter > 0 or self.notverworfen > 0


class Spool:
    """Die Warteschlange auf der Platte."""

    def __init__(
        self,
        wurzel: Path,
        *,
        max_bytes: int,
        max_age_days: int = 0,
        min_free_bytes: int = 0,
    ) -> None:
        self._wurzel = wurzel
        self._max_bytes = max_bytes
        self._max_age_days = max_age_days
        self._min_free_bytes = min_free_bytes
        self._wurzel.mkdir(parents=True, exist_ok=True)

    @property
    def pfad(self) -> Path:
        return self._wurzel

    # ── Schreiben ───────────────────────────────────────────────────────────────

    def add(
        self,
        data: bytes,
        *,
        captured_at: datetime,
        width: int,
        height: int,
        camera_id: str,
        runtime_version: str = "",
        capture_id: str | None = None,
    ) -> Eintrag:
        """Legt eine Aufnahme ab und gibt ihren Eintrag zurueck.

        **Die `capture_id` entsteht hier, vor dem ersten Uploadversuch** (§12). Sie bleibt
        bei allen Wiederholungen gleich, und genau daran erkennt die Cloud den Fall, um
        den es geht: sie hat das Bild gespeichert, ihre Antwort ist unterwegs verloren
        gegangen, und der Pi haelt den Upload fuer gescheitert. Ohne die stabile Kennung
        laege dasselbe Bild danach zweimal in der Datenbank.
        """
        self._pruefe_platz(len(data))

        eintrag = Eintrag(
            capture_id=capture_id or str(uuid.uuid4()),
            captured_at=captured_at,
            width=width,
            height=height,
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            camera_id=camera_id,
            runtime_version=runtime_version,
        )

        # Erst das Bild, vollstaendig und auf der Platte. Dann die Freigabe.
        _schreibe_atomar(eintrag.bild(self._wurzel), data)
        self._schreibe_meta(eintrag)
        return eintrag

    def _schreibe_meta(self, eintrag: Eintrag) -> None:
        roh = json.dumps(eintrag.as_json(), ensure_ascii=False, indent=2).encode()
        _schreibe_atomar(eintrag.meta(self._wurzel), roh)

    def update(self, eintrag: Eintrag) -> None:
        """Schreibt geaenderte Metadaten zurueck — Versuchszaehler, Fehler, Wartezeit.

        **Ueber dieselbe atomare Ersetzung wie beim Anlegen.** Ein bei einem Stromausfall
        halb geschriebenes JSON waere ein Eintrag, den danach niemand mehr lesen kann —
        und das Bild dazu waere still verloren.
        """
        self._schreibe_meta(eintrag)

    # ── Lesen ───────────────────────────────────────────────────────────────────

    def pending(self, *, jetzt: datetime | None = None) -> list[Eintrag]:
        """Die wartenden Aufnahmen, **aelteste zuerst** (§11.2).

        Wer eine Wartezeit aus dem Zurueckweichen hat, kommt nicht mit — `jetzt`
        entscheidet darueber. Ohne `jetzt` kommen alle, das ist die Sicht fuer Anzeige
        und Zaehlung.
        """
        eintraege: list[Eintrag] = []
        for meta in sorted(self._wurzel.glob(f"*{SUFFIX_META}")):
            eintrag = self._lies(meta)
            if eintrag is None:
                continue
            if not eintrag.bild(self._wurzel).exists():
                # Freigabe ohne Bild: kann nur nach einem Abbruch mitten im Loeschen
                # entstehen. Der Upload waere aussichtslos, also weg damit.
                meta.unlink(missing_ok=True)
                continue
            if (
                jetzt is not None
                and eintrag.next_attempt_at is not None
                and eintrag.next_attempt_at > jetzt
            ):
                continue
            eintraege.append(eintrag)

        eintraege.sort(key=lambda item: item.captured_at)
        return eintraege

    def _lies(self, meta: Path) -> Eintrag | None:
        try:
            return Eintrag.from_json(json.loads(meta.read_text()))
        except (OSError, ValueError, KeyError):
            # Eine unlesbare Freigabe wird nicht geloescht: das Bild daneben ist
            # moeglicherweise brauchbar, und ein Mensch soll sich das ansehen koennen.
            # Sie zaehlt nur nicht als wartender Eintrag.
            return None

    def count(self) -> int:
        return len(self.pending())

    def bytes_used(self) -> int:
        """Wie viel die Warteschlange auf der Platte belegt — Waisen eingerechnet.

        Gefragt ist, was der Dienst belegt, und dazu gehoert alles, was in seinem
        Verzeichnis liegt. Eine Zahl, die Dateien uebersieht, die niemand mehr kennt,
        warnt zu spaet.
        """
        return sum(p.stat().st_size for p in self._wurzel.glob("*") if p.is_file())

    # ── Erledigen und Aufraeumen ────────────────────────────────────────────────

    def done(self, eintrag: Eintrag) -> None:
        """Entfernt eine bestaetigte Aufnahme — **erst die Freigabe, dann das Bild**."""
        eintrag.meta(self._wurzel).unlink(missing_ok=True)
        eintrag.bild(self._wurzel).unlink(missing_ok=True)

    def sweep(self, *, jetzt: datetime) -> Aufraeumbericht:
        """Erzwingt die Grenzen aus §11.3 und raeumt Reste auf.

        Die Reihenfolge ist die Entscheidung, die §11.3 verlangt:

        1. **Reste** — angefangene Dateien und Bilder ohne Freigabe. Muell, kein Verlust.
        2. **Alter**, falls `max_age_days` gesetzt ist. Wer das einschaltet, hat gesagt,
           dass ein zwei Wochen altes Zeltbild nichts mehr wert ist.
        3. **Notverwurf**, und nur wenn danach immer noch zu viel liegt. Die
           **aelteste** Aufnahme geht zuerst, und der Bericht sagt es deutlich — nach
           §11.3 ist das der letzte Ausweg und keine stille Aufbewahrungsregel.
        """
        waisen = self._reste_entfernen()
        nach_alter = self._nach_alter_entfernen(jetzt=jetzt) if self._max_age_days > 0 else 0
        notverworfen = self._notverwurf()
        return Aufraeumbericht(nach_alter=nach_alter, notverworfen=notverworfen, waisen=waisen)

    def _reste_entfernen(self) -> int:
        entfernt = 0
        for datei in self._wurzel.glob(f"*{SUFFIX_ROH}"):
            datei.unlink(missing_ok=True)
            entfernt += 1
        for bild in self._wurzel.glob(f"*{SUFFIX_BILD}"):
            if not bild.with_suffix(SUFFIX_META).exists():
                bild.unlink(missing_ok=True)
                entfernt += 1
        return entfernt

    def _nach_alter_entfernen(self, *, jetzt: datetime) -> int:
        grenze = jetzt - timedelta(days=self._max_age_days)
        entfernt = 0
        for eintrag in self.pending():
            if eintrag.captured_at < grenze:
                self.done(eintrag)
                entfernt += 1
        return entfernt

    def _notverwurf(self) -> int:
        if self.bytes_used() <= self._max_bytes:
            return 0
        entfernt = 0
        for eintrag in self.pending():  # aelteste zuerst
            if self.bytes_used() <= self._max_bytes:
                break
            self.done(eintrag)
            entfernt += 1
        return entfernt

    # ── Grenzen ─────────────────────────────────────────────────────────────────

    def _pruefe_platz(self, groesse: int) -> None:
        """Wirft `SpoolFullError`, bevor geschrieben wird.

        **Zwei Grenzen, und die zweite ist die wichtigere.** `max_bytes` ist die eigene
        Obergrenze; `min_free_bytes` schuetzt die Partition. Ein vollgelaufenes
        Wurzeldateisystem nimmt den ganzen Rechner mit — dann laesst sich auch nichts
        mehr aufraeumen (§11.2: „darf der Prozess nicht unkontrolliert das
        Root-Dateisystem fuellen").
        """
        if self.bytes_used() + groesse > self._max_bytes:
            raise SpoolFullError(
                f"Warteschlange am Limit: {self.bytes_used()} + {groesse} Bytes "
                f"ueberschreiten spool.max_bytes ({self._max_bytes})."
            )
        if self._min_free_bytes > 0:
            frei = shutil.disk_usage(self._wurzel).free
            if frei - groesse < self._min_free_bytes:
                raise SpoolFullError(
                    f"Nur noch {frei} Bytes frei auf der Partition von {self._wurzel}; "
                    f"spool.min_free_bytes verlangt {self._min_free_bytes}."
                )


def _schreibe_atomar(ziel: Path, data: bytes) -> None:
    """Schreibt vollstaendig oder gar nicht — **und ueberlebt einen Stromausfall**.

    `fsync` auf die Datei **und** auf das Verzeichnis: ohne das Zweite kann der
    Verzeichniseintrag nach einem harten Neustart fehlen, obwohl die Daten geschrieben
    sind. Auf einem Raspberry Pi an einer Zeltsteckdose ist der harte Neustart der
    normale Neustart — §11.2 verlangt ausdruecklich, dass die Warteschlange ihn
    uebersteht.
    """
    roh = ziel.with_suffix(ziel.suffix + SUFFIX_ROH)
    with roh.open("wb") as datei:
        datei.write(data)
        datei.flush()
        os.fsync(datei.fileno())
    roh.replace(ziel)
    verzeichnis = os.open(ziel.parent, os.O_RDONLY)
    try:
        os.fsync(verzeichnis)
    finally:
        os.close(verzeichnis)
