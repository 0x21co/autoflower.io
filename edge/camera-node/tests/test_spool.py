"""Die persistente Warteschlange (CAMERA_EDGE_NODE.md §11, §12, §33).

Die Testfaelle sind die Anforderungen aus §11.2, einzeln: Prozessneustart, Reboot,
Loeschen erst nach Bestaetigung, aelteste zuerst, Speichergrenze, kein volles
Wurzeldateisystem.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from motherplant_edge.spool import Spool, SpoolFullError

JPEG = b"\xff\xd8\xff\xe0" + b"x" * 500 + b"\xff\xd9"


def spool(tmp_path: Path, **kwargs: object) -> Spool:
    vorgaben: dict[str, object] = {"max_bytes": 10 * 1024 * 1024}
    vorgaben.update(kwargs)
    return Spool(tmp_path / "spool", **vorgaben)  # type: ignore[arg-type]


def um(stunde: int) -> datetime:
    return datetime(2026, 9, 7, stunde, 0, tzinfo=UTC)


# ── Ablegen ─────────────────────────────────────────────────────────────────────


def test_eine_aufnahme_liegt_als_bild_und_metadaten(tmp_path: Path) -> None:
    s = spool(tmp_path)
    eintrag = s.add(JPEG, captured_at=um(14), width=3840, height=2160, camera_id="cam-canopy")

    assert eintrag.bild(s.pfad).read_bytes() == JPEG
    roh = json.loads(eintrag.meta(s.pfad).read_text())
    assert roh["capture_id"] == eintrag.capture_id
    assert roh["captured_at"] == um(14).isoformat()
    assert roh["width"] == 3840
    assert roh["camera_id"] == "cam-canopy"


def test_die_aufnahme_id_entsteht_vor_dem_ersten_upload(tmp_path: Path) -> None:
    """§12: die `capture_id` steht **vor** dem ersten Versuch fest und bleibt gleich.

    Das ist die ganze Grundlage der Idempotenz: die Cloud hat das Bild gespeichert, ihre
    Antwort ging verloren, der Pi sendet erneut — und ohne stabile Kennung laege dasselbe
    Bild danach zweimal in der Datenbank.
    """
    s = spool(tmp_path)
    eintrag = s.add(JPEG, captured_at=um(14), width=1, height=1, camera_id="cam")

    (wieder,) = s.pending()
    assert wieder.capture_id == eintrag.capture_id
    # Auch nach einem Fehlversuch, der die Metadaten neu schreibt.
    wieder.attempts = 3
    s.update(wieder)
    assert s.pending()[0].capture_id == eintrag.capture_id


def test_zwei_aufnahmen_bekommen_verschiedene_ids(tmp_path: Path) -> None:
    s = spool(tmp_path)
    a = s.add(JPEG, captured_at=um(14), width=1, height=1, camera_id="cam")
    b = s.add(JPEG, captured_at=um(15), width=1, height=1, camera_id="cam")
    assert a.capture_id != b.capture_id


def test_die_pruefsumme_gehoert_zum_bild(tmp_path: Path) -> None:
    import hashlib

    s = spool(tmp_path)
    eintrag = s.add(JPEG, captured_at=um(14), width=1, height=1, camera_id="cam")
    assert eintrag.sha256 == hashlib.sha256(JPEG).hexdigest()


# ── Ueberleben ──────────────────────────────────────────────────────────────────


def test_die_warteschlange_ueberlebt_einen_neustart(tmp_path: Path) -> None:
    """§11.2: „Queue ueberlebt Prozessneustart."

    Nachgebaut, indem ein **zweites** `Spool`-Objekt auf dasselbe Verzeichnis sieht —
    genau das tut der Dienst nach `systemctl restart`.
    """
    erste = spool(tmp_path)
    eintrag = erste.add(JPEG, captured_at=um(14), width=3840, height=2160, camera_id="cam")

    zweite = spool(tmp_path)
    (wieder,) = zweite.pending()
    assert wieder.capture_id == eintrag.capture_id
    assert wieder.captured_at == um(14)
    assert wieder.width == 3840


def test_der_aufnahmezeitpunkt_bleibt_der_aufnahmezeitpunkt(tmp_path: Path) -> None:
    """§13: `captured_at` wird beim spaeteren Upload **nicht** neu erzeugt.

    Ein Bild, das drei Stunden in der Warteschlange lag, gehoert in der Timeline an die
    Stelle, an der es aufgenommen wurde — sonst vergleicht „zwei Tage vergleichen"
    verschiedene Tageszeiten.
    """
    s = spool(tmp_path)
    s.add(JPEG, captured_at=um(14), width=1, height=1, camera_id="cam")

    spaeter = spool(tmp_path)
    assert spaeter.pending()[0].captured_at == um(14)


# ── Reihenfolge ─────────────────────────────────────────────────────────────────


def test_aelteste_aufnahme_zuerst(tmp_path: Path) -> None:
    """§11.2: „Upload-Reihenfolge bevorzugt aelteste Aufnahme zuerst."""
    s = spool(tmp_path)
    s.add(JPEG, captured_at=um(16), width=1, height=1, camera_id="cam")
    s.add(JPEG, captured_at=um(14), width=1, height=1, camera_id="cam")
    s.add(JPEG, captured_at=um(15), width=1, height=1, camera_id="cam")

    assert [e.captured_at for e in s.pending()] == [um(14), um(15), um(16)]


def test_eine_wartezeit_haelt_einen_eintrag_zurueck(tmp_path: Path) -> None:
    """Wer aus dem Zurueckweichen (§21) eine Wartezeit hat, kommt noch nicht dran."""
    s = spool(tmp_path)
    eintrag = s.add(JPEG, captured_at=um(14), width=1, height=1, camera_id="cam")
    eintrag.next_attempt_at = um(15)
    s.update(eintrag)

    assert s.pending(jetzt=um(14)) == []
    assert len(s.pending(jetzt=um(16))) == 1
    # Ohne `jetzt` ist es die Sicht fuer Anzeige und Zaehlung: alle.
    assert len(s.pending()) == 1


# ── Loeschen ────────────────────────────────────────────────────────────────────


def test_erst_nach_bestaetigung_geloescht(tmp_path: Path) -> None:
    """§11.2: „JPEG wird erst geloescht, wenn die Cloud den Upload bestaetigt hat."""
    s = spool(tmp_path)
    eintrag = s.add(JPEG, captured_at=um(14), width=1, height=1, camera_id="cam")

    assert eintrag.bild(s.pfad).exists()
    s.done(eintrag)
    assert not eintrag.bild(s.pfad).exists()
    assert not eintrag.meta(s.pfad).exists()
    assert s.pending() == []


def test_ein_bild_ohne_freigabe_zaehlt_nicht_und_wird_aufgeraeumt(tmp_path: Path) -> None:
    """Der Zustand nach einem Abbruch mitten im Schreiben.

    Die JSON-Datei ist die Freigabe: ohne sie ist das Bild nicht vollstaendig, und es
    hochzuladen waere ein halbes Bild in der Timeline.
    """
    s = spool(tmp_path)
    (s.pfad / "verwaist.jpg").write_bytes(JPEG)

    assert s.pending() == []
    bericht = s.sweep(jetzt=um(14))
    assert bericht.waisen == 1
    assert not (s.pfad / "verwaist.jpg").exists()
    assert not bericht.etwas_verloren  # Muell ist kein Verlust


def test_eine_freigabe_ohne_bild_verschwindet(tmp_path: Path) -> None:
    """Kann nur nach einem Abbruch mitten im Loeschen entstehen. Ein Upload waere
    aussichtslos."""
    s = spool(tmp_path)
    eintrag = s.add(JPEG, captured_at=um(14), width=1, height=1, camera_id="cam")
    eintrag.bild(s.pfad).unlink()

    assert s.pending() == []
    assert not eintrag.meta(s.pfad).exists()


def test_angefangene_dateien_werden_aufgeraeumt(tmp_path: Path) -> None:
    s = spool(tmp_path)
    (s.pfad / "abbruch.jpg.part").write_bytes(b"halb")
    assert s.sweep(jetzt=um(14)).waisen == 1


def test_eine_unlesbare_freigabe_wird_nicht_geloescht(tmp_path: Path) -> None:
    """Das Bild daneben ist moeglicherweise brauchbar — ein Mensch soll es ansehen
    koennen. Es zaehlt nur nicht als wartender Eintrag."""
    s = spool(tmp_path)
    (s.pfad / "kaputt.jpg").write_bytes(JPEG)
    (s.pfad / "kaputt.json").write_text("{kein json")

    assert s.pending() == []
    s.sweep(jetzt=um(14))
    assert (s.pfad / "kaputt.json").exists()


# ── Grenzen ─────────────────────────────────────────────────────────────────────


def test_ueber_der_speichergrenze_wird_nicht_mehr_geschrieben(tmp_path: Path) -> None:
    """§11.2: „Queue braucht ein konfigurierbares Speicherlimit."

    **Und der Fehler ist sichtbar**, nicht still: die Aufnahme ist verloren, und der
    Dienst sagt es (§11.3).
    """
    s = spool(tmp_path, max_bytes=1200)
    s.add(JPEG, captured_at=um(14), width=1, height=1, camera_id="cam")

    with pytest.raises(SpoolFullError, match="max_bytes"):
        s.add(JPEG, captured_at=um(15), width=1, height=1, camera_id="cam")


def test_ein_fast_volles_dateisystem_haelt_den_dienst_an(tmp_path: Path) -> None:
    """§11.2: „darf der Prozess nicht unkontrolliert das Root-Dateisystem fuellen."

    Die Grenze steht bewusst absurd hoch: gemeint ist die Partition, und der Test soll
    auf jeder Maschine dieselbe Antwort geben.
    """
    s = spool(tmp_path, min_free_bytes=2**62)
    with pytest.raises(SpoolFullError, match="min_free_bytes"):
        s.add(JPEG, captured_at=um(14), width=1, height=1, camera_id="cam")


def test_alte_aufnahmen_gehen_nach_der_aufbewahrungszeit(tmp_path: Path) -> None:
    s = spool(tmp_path, max_age_days=7)
    s.add(JPEG, captured_at=um(14) - timedelta(days=10), width=1, height=1, camera_id="cam")
    s.add(JPEG, captured_at=um(14), width=1, height=1, camera_id="cam")

    bericht = s.sweep(jetzt=um(14))
    assert bericht.nach_alter == 1
    assert bericht.etwas_verloren
    assert len(s.pending()) == 1


def test_ohne_aufbewahrungszeit_bleibt_alles(tmp_path: Path) -> None:
    """`max_age_days: 0` heisst „nicht nach Alter verwerfen" — Aufnahmen sind Historie."""
    s = spool(tmp_path, max_age_days=0)
    s.add(JPEG, captured_at=um(14) - timedelta(days=400), width=1, height=1, camera_id="cam")

    assert s.sweep(jetzt=um(14)).nach_alter == 0
    assert len(s.pending()) == 1


def test_der_notverwurf_nimmt_die_aelteste_und_meldet_es(tmp_path: Path) -> None:
    """§11.3: „aelteste nicht hochgeladene Aufnahme nur als letzter Notfall verwerfen und
    den Zustand deutlich melden."

    Nachgebaut, indem die Grenze **nach** dem Ablegen sinkt — im Betrieb passiert das,
    wenn jemand `max_bytes` herabsetzt oder die Aufnahmen groesser werden.
    """
    s = spool(tmp_path)
    s.add(JPEG, captured_at=um(14), width=1, height=1, camera_id="cam")
    s.add(JPEG, captured_at=um(15), width=1, height=1, camera_id="cam")
    s.add(JPEG, captured_at=um(16), width=1, height=1, camera_id="cam")

    eng = spool(tmp_path, max_bytes=1600)
    bericht = eng.sweep(jetzt=um(17))

    assert bericht.notverworfen >= 1
    assert bericht.etwas_verloren
    uebrig = [e.captured_at for e in eng.pending()]
    assert um(14) not in uebrig  # die aelteste ging zuerst
    assert um(16) in uebrig  # die neueste blieb


def test_bytes_und_anzahl_beschreiben_die_warteschlange(tmp_path: Path) -> None:
    s = spool(tmp_path)
    s.add(JPEG, captured_at=um(14), width=1, height=1, camera_id="cam")
    s.add(JPEG, captured_at=um(15), width=1, height=1, camera_id="cam")

    assert s.count() == 2
    assert s.bytes_used() > 2 * len(JPEG)  # Bilder plus Metadaten
