"""Wann aufgenommen wird (CAMERA_EDGE_NODE.md §10).

**Die Runtime steuert ihre Aufnahmezeit selbst** (§10): eine Kamera, die physisch am
Raspberry Pi haengt, kann die Cloud nicht ueber ihren lokalen V4L2-Treiber ausloesen.
`due()` und `in_night_window()` laufen deshalb immer hier.

**Der Takt selbst darf seit WP-547 von der Anlage kommen** (Umkehr von WP-218, auf
Wunsch des Benutzers): `takt()` setzt ihn neu, wenn die Anlage einen Wert schickt — die
oertliche `config.yaml` bleibt nur der Startwert.

**Und er ueberlebt einen Neustart** (§32). Der Zeitpunkt der letzten Aufnahme liegt auf
der Platte, nicht im Speicher. Ein Dienst, der seinen Abstand nach jedem Neustart von
vorn zaehlt, nimmt bei einem Rechner, der jede halbe Stunde neu startet, nie auf — und
bei einem, der einmal taeglich neu startet, ein Bild zu viel.
"""

from __future__ import annotations

import json
from datetime import datetime, time, timedelta
from pathlib import Path


class Zeitplan:
    """Der Intervallgeber, mit seinem Zustand auf der Platte."""

    def __init__(
        self,
        *,
        interval_minutes: int,
        state_path: Path,
        night_skip_enabled: bool = False,
        night_start: time | None = None,
        night_end: time | None = None,
    ) -> None:
        self._interval = timedelta(minutes=interval_minutes)
        self._state = state_path
        self._night_skip = night_skip_enabled
        self._night_start = night_start
        self._night_end = night_end
        self._state.parent.mkdir(parents=True, exist_ok=True)

    def nachtfenster(
        self,
        *,
        night_skip_enabled: bool,
        night_start: time | None,
        night_end: time | None,
    ) -> None:
        """Setzt die Nachtruhe neu — aus den Einstellungen der Anlage (WP-233).

        **Nicht im Konstruktor mitgegeben, sondern nachtraeglich gesetzt**, weil der
        Dienst laeuft, wenn sie sich aendert: wer in der Oberflaeche eine Nachtruhe
        einschaltet, soll sie nicht erst nach einem Neustart des Pi bekommen.
        """
        self._night_skip = night_skip_enabled
        self._night_start = night_start
        self._night_end = night_end

    def takt(self, interval_minutes: int) -> None:
        """Setzt den Aufnahmeabstand neu — aus den Einstellungen der Anlage (WP-547).

        **Umkehr von WP-218:** der Takt war dort bewusst aussen vor, weil er ein zweiter
        Zeitplan in der Cloud waere. Jetzt gilt dieselbe Regel wie fuer die Nachtruhe,
        auf Wunsch des Benutzers (2026-10-27) — wer in der Oberflaeche den Takt aendert,
        soll ihn nicht erst nach einem Neustart des Pi bekommen. Die oertliche
        `config.yaml` bleibt der Startwert, solange die Anlage dazu nichts sagt
        (`Fernstand.interval_minutes is None`).
        """
        self._interval = timedelta(minutes=interval_minutes)

    # ── Zustand ─────────────────────────────────────────────────────────────────

    def last_capture_at(self) -> datetime | None:
        try:
            roh = json.loads(self._state.read_text())
        except (OSError, ValueError):
            return None
        wert = roh.get("last_capture_at")
        if not wert:
            return None
        try:
            return datetime.fromisoformat(str(wert))
        except ValueError:
            return None

    def record(self, moment: datetime) -> None:
        """Haelt fest, dass jetzt aufgenommen wurde.

        Geschrieben wird **nach** der Aufnahme. Andersherum haette ein Absturz zwischen
        Vermerk und Aufnahme eine Stunde verschluckt.
        """
        self._state.write_text(json.dumps({"last_capture_at": moment.isoformat()}, indent=2))

    # ── Faelligkeit ─────────────────────────────────────────────────────────────

    def due(self, jetzt: datetime) -> bool:
        """Ob jetzt aufgenommen werden soll.

        **Beim allerersten Start sofort.** Wer den Dienst einrichtet, will sehen, dass er
        funktioniert, und nicht eine Stunde warten, um es zu erfahren.
        """
        if self._night_skip and self.in_night_window(jetzt):
            return False
        letzte = self.last_capture_at()
        if letzte is None:
            return True
        return jetzt - letzte >= self._interval

    def next_at(self, jetzt: datetime) -> datetime:
        """Wann die naechste Aufnahme faellig ist — fuer Log und Heartbeat."""
        letzte = self.last_capture_at()
        if letzte is None:
            return jetzt
        return letzte + self._interval

    def in_night_window(self, moment: datetime) -> bool:
        """Ob dieser Zeitpunkt in der Nachtruhe liegt.

        Anfang **einschliesslich**, Ende **ausschliesslich** — damit 22:00–06:00 und
        06:00–22:00 zusammen den ganzen Tag ergeben und keine Minute doppelt belegt ist.
        Dieselbe Festlegung wie in `backend/media/capture.py`; zwei verschiedene
        Antworten darauf, ob um 06:00 aufgenommen wird, waeren eine Fehlersuche wert,
        die niemand fuehren will.

        **Das Fenster darf ueber Mitternacht gehen** — das ist sogar der Normalfall. Ist
        das Ende kleiner als der Anfang, liegt Mitternacht dazwischen.
        """
        if self._night_start is None or self._night_end is None:
            return False
        jetzt = moment.time()
        if self._night_start <= self._night_end:
            return self._night_start <= jetzt < self._night_end
        return jetzt >= self._night_start or jetzt < self._night_end
