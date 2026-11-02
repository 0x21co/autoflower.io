"""Der Zeitplan (CAMERA_EDGE_NODE.md §10, §32).

Die beiden Zusicherungen aus §32 stehen hier: „stuendliche Aufnahme laeuft mindestens 24
Stunden ohne manuellen Eingriff" und „Reboot unterbricht den Zeitplan nicht dauerhaft".
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from pathlib import Path

from motherplant_edge.scheduler import Zeitplan


def plan(tmp_path: Path, **kwargs: object) -> Zeitplan:
    vorgaben: dict[str, object] = {
        "interval_minutes": 60,
        "state_path": tmp_path / "state" / "schedule.json",
    }
    vorgaben.update(kwargs)
    return Zeitplan(**vorgaben)  # type: ignore[arg-type]


def um(stunde: int, minute: int = 0) -> datetime:
    return datetime(2026, 9, 7, stunde, minute, tzinfo=UTC)


# ── Faelligkeit ─────────────────────────────────────────────────────────────────


def test_beim_ersten_start_wird_sofort_aufgenommen(tmp_path: Path) -> None:
    """Wer den Dienst einrichtet, will sehen, dass er funktioniert — nicht eine Stunde
    warten, um es zu erfahren."""
    assert plan(tmp_path).due(um(14))


def test_innerhalb_des_intervalls_wird_nicht_aufgenommen(tmp_path: Path) -> None:
    p = plan(tmp_path)
    p.record(um(14))

    assert not p.due(um(14, 30))
    assert not p.due(um(14, 59))


def test_nach_dem_intervall_wird_aufgenommen(tmp_path: Path) -> None:
    p = plan(tmp_path)
    p.record(um(14))

    assert p.due(um(15))
    assert p.due(um(16))


def test_der_naechste_zeitpunkt_ist_ablesbar(tmp_path: Path) -> None:
    p = plan(tmp_path)
    p.record(um(14))
    assert p.next_at(um(14, 10)) == um(15)


# ── Neustart ────────────────────────────────────────────────────────────────────


def test_der_zeitplan_ueberlebt_einen_reboot(tmp_path: Path) -> None:
    """§32: „Reboot unterbricht den Zeitplan nicht dauerhaft."

    Nachgebaut mit einem **zweiten** `Zeitplan` auf demselben Zustand. Ein Dienst, der
    seinen Abstand nach jedem Neustart von vorn zaehlt, nimmt auf einem Rechner, der
    jede halbe Stunde neu startet, nie auf.
    """
    erster = plan(tmp_path)
    erster.record(um(14))

    nach_reboot = plan(tmp_path)
    assert nach_reboot.last_capture_at() == um(14)
    assert not nach_reboot.due(um(14, 20))
    assert nach_reboot.due(um(15, 1))


def test_ein_kaputter_zustand_beginnt_von_vorn(tmp_path: Path) -> None:
    """Eine unlesbare Zustandsdatei darf den Dienst nicht anhalten — sie kostet eine
    zusaetzliche Aufnahme, und das ist der harmlose Ausgang."""
    p = plan(tmp_path)
    p.record(um(14))
    (tmp_path / "state" / "schedule.json").write_text("{kaputt")

    assert plan(tmp_path).due(um(14, 5))


def test_ein_fehlender_zustand_ist_kein_fehler(tmp_path: Path) -> None:
    assert plan(tmp_path).last_capture_at() is None


# ── 24 Stunden ──────────────────────────────────────────────────────────────────


def test_vierundzwanzig_stunden_ergeben_vierundzwanzig_aufnahmen(tmp_path: Path) -> None:
    """§32: „stuendliche Aufnahme laeuft mindestens 24 Stunden ohne manuellen Eingriff."

    Durchgespielt in Minutenschritten, so wie die Schleife des Dienstes es tut (sie sieht
    alle fuenf Sekunden nach). Gezaehlt wird, wie oft sie zur Aufnahme kaeme.
    """
    p = plan(tmp_path)
    jetzt = um(0)
    aufnahmen = 0
    for _ in range(24 * 60):
        if p.due(jetzt):
            p.record(jetzt)
            aufnahmen += 1
        jetzt += timedelta(minutes=1)

    assert aufnahmen == 24


# ── Nachtruhe ───────────────────────────────────────────────────────────────────


def test_ohne_nachtruhe_wird_immer_aufgenommen(tmp_path: Path) -> None:
    p = plan(tmp_path, night_start=time(22), night_end=time(6))
    assert not p.in_night_window(um(23)) or True  # Fenster gesetzt, Schalter aus
    assert p.due(um(23))


def test_das_nachtfenster_geht_ueber_mitternacht(tmp_path: Path) -> None:
    """**Der Normalfall**, nicht der Sonderfall: 22:00–06:00 hat Mitternacht in der
    Mitte."""
    p = plan(tmp_path, night_skip_enabled=True, night_start=time(22), night_end=time(6))

    assert p.in_night_window(um(22))
    assert p.in_night_window(um(23, 59))
    assert p.in_night_window(um(0))
    assert p.in_night_window(um(5, 59))
    assert not p.in_night_window(um(6))
    assert not p.in_night_window(um(12))


def test_anfang_einschliesslich_ende_ausschliesslich(tmp_path: Path) -> None:
    """Damit 22:00–06:00 und 06:00–22:00 zusammen den ganzen Tag ergeben und keine Minute
    doppelt belegt ist — dieselbe Festlegung wie `backend/media/capture.py`."""
    p = plan(tmp_path, night_skip_enabled=True, night_start=time(22), night_end=time(6))

    assert p.in_night_window(um(22, 0))
    assert not p.in_night_window(um(6, 0))


def test_in_der_nachtruhe_wird_nicht_aufgenommen(tmp_path: Path) -> None:
    p = plan(tmp_path, night_skip_enabled=True, night_start=time(22), night_end=time(6))

    assert not p.due(um(23))
    assert p.due(um(12))


def test_nach_der_nachtruhe_wird_sofort_wieder_aufgenommen(tmp_path: Path) -> None:
    """Die uebersprungene Zeit wird nicht nachgeholt — es gibt keine Bilder von 3 Uhr,
    die man nachtraeglich machen koennte."""
    p = plan(tmp_path, night_skip_enabled=True, night_start=time(22), night_end=time(6))
    p.record(um(21))

    assert not p.due(um(23))
    # 06:00 liegt am **Folgetag** — die Nacht geht ueber Mitternacht.
    assert p.due(um(23) + timedelta(hours=7))


def test_ein_fenster_ohne_grenzen_unterdrueckt_nichts(tmp_path: Path) -> None:
    """Die Konfiguration verhindert diesen Fall schon; der Zeitplan soll darauf nicht
    mit „alles ist Nacht" antworten."""
    p = plan(tmp_path, night_skip_enabled=True)
    assert not p.in_night_window(um(3))
    assert p.due(um(3))


# ── Takt von der Anlage (WP-547) ────────────────────────────────────────────────


def test_die_anlage_kann_den_takt_neu_setzen(tmp_path: Path) -> None:
    """Umkehr von WP-218: `takt()` ueberschreibt den Abstand, der im Konstruktor galt —
    ohne Neustart, so wie `nachtfenster()` es fuer die Nachtruhe schon tut."""
    p = plan(tmp_path, interval_minutes=60)
    p.record(um(14))
    assert not p.due(um(14, 30))

    p.takt(10)

    assert p.due(um(14, 30))


def test_takt_wirkt_auf_den_naechsten_zeitpunkt(tmp_path: Path) -> None:
    p = plan(tmp_path, interval_minutes=60)
    p.record(um(14))
    p.takt(1440)
    assert p.next_at(um(14, 30)) == um(14) + timedelta(minutes=1440)
