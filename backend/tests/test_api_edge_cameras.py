"""Einen Camera Edge Node in einem Zug einrichten (WP-218).

Geprüft wird das, was den Vorgang von drei einzelnen Aufrufen unterscheidet:

1. **Alles oder nichts** — Node, Kamera, Zuordnung und Token entstehen zusammen. Die
   Zwischenstände sind stumm: eine Kamera ohne `node_id` weist jedes Bild mit 403 ab, und
   die Meldung verrät absichtlich nicht, was fehlt.
2. **Kein Zeitplan an der Kamera** — sonst versucht der Scheduler der Cloud stündlich,
   eine Kamera zu bedienen, die an einem anderen Rechner hängt.
3. **Kein stilles Ersetzen des Token** — ein neues macht den laufenden Pi sofort stumm.
4. **Das Ergebnis passt zum Ingest aus WP-216** — was hier eingerichtet wird, muss dort
   durchkommen. Der letzte Test geht genau diesen Weg.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from devices.models import Node
from grow.models import Grow, GrowStatus
from media.models import Camera, Image
from tests.test_media_storage import jpeg


@pytest.fixture
async def grow(committed_session: AsyncSession) -> str:
    eintrag = Grow(
        number=818, name="Edge-Setup", status=GrowStatus.ACTIVE, started_at=date(2026, 8, 1)
    )
    committed_session.add(eintrag)
    await committed_session.flush()
    kennung = eintrag.id
    await committed_session.commit()
    return kennung


def _formular(**abweichung: object) -> dict[str, object]:
    daten: dict[str, object] = {
        "node_id": "edge-zelt-01",
        "node_name": "Pi im Zelt",
        "camera_id": "cam-canopy",
        "camera_name": "BRIO Zelt",
        "cloud_url": "https://site-001.motherplant.io",
    }
    daten.update(abweichung)
    return daten


# ── Der eine Aufruf ─────────────────────────────────────────────────────────────


async def test_one_call_creates_node_camera_link_and_token(
    client: AsyncClient, grow: str, committed_session: AsyncSession
) -> None:
    antwort = await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))
    assert antwort.status_code == 201, antwort.text
    rumpf = antwort.json()

    node = await committed_session.get(Node, "edge-zelt-01")
    assert node is not None
    assert node.name == "Pi im Zelt"
    assert node.kind == "raspberrypi", "kein ESP32 — sonst bietet die Oberfläche Firmware an"
    assert node.token_hash is not None
    assert rumpf["token"] not in (node.token_hash or ""), "der Klartext gehört nicht in die DB"

    kamera = await committed_session.get(Camera, "cam-canopy")
    assert kamera is not None
    assert kamera.node_id == "edge-zelt-01", "ohne diese Zuordnung weist der Ingest jedes Bild ab"
    assert kamera.grow_id == grow
    assert kamera.driver_type == "edge"


async def test_the_camera_gets_no_schedule(
    client: AsyncClient, grow: str, committed_session: AsyncSession
) -> None:
    """**Den Takt bestimmt der Pi.**

    Stünde hier ein Intervall, gäbe `media/capture.due_kind` die Kamera frei und der
    Scheduler der Cloud versuchte stündlich, ein Gerät zu bedienen, das an einem anderen
    Rechner hängt — mit einem Fehler je Versuch, den niemand abstellen kann.
    """
    await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))
    kamera = await committed_session.get(Camera, "cam-canopy")
    assert kamera is not None
    assert kamera.interval_minutes is None
    assert kamera.reference_hour is None


async def test_capture_on_an_edge_camera_is_requested_not_triggered(
    client: AsyncClient, grow: str, committed_session: AsyncSession
) -> None:
    """Seit WP-233 scheitert „Jetzt aufnehmen" hier nicht mehr, sondern fordert an.

    **Vorher stand hier das Gegenteil**, und es war richtig: `v4l2` einzutragen wäre eine
    Lüge mit Folgen gewesen, `simulation` eine schlimmere — sie legte ein erfundenes Bild
    in einen echten Grow. Der Treiber sagte darum den einen Satz, der stimmte.

    Nur war der Satz eine Sackgasse: die Kamera am Pi liess sich aus der Oberfläche
    überhaupt nicht auslösen, und wer den Fokus einstellte, musste eine Stunde auf die
    nächste Intervallaufnahme warten. Der Wunsch geht jetzt den Weg, den der Node ohnehin
    nimmt (ADR-0029) — **der Treiber weigert sich unverändert**, er wird nur nicht mehr
    gefragt.
    """
    await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))

    antwort = await client.post("/api/v1/cameras/cam-canopy/capture")

    assert antwort.status_code == 200
    kamera = await committed_session.get(Camera, "cam-canopy")
    assert kamera is not None
    await committed_session.refresh(kamera)
    assert kamera.capture_requested_at is not None


async def test_the_edge_driver_still_refuses_to_be_triggered_directly() -> None:
    """Das Netz unter der Weiche: nichts darf eine Kamera an einem anderen Rechner ausloesen.

    Der Endpunkt fängt den Fall ab (`CameraPlugin.remote`). Ginge diese Weiche einmal
    verloren, soll der Treiber weiterhin sagen, was los ist, statt ein leeres Bild zu
    liefern oder stillschweigend nichts zu tun.
    """
    from core.clock import FrozenClock
    from core.errors import DriverError
    from drivers.camera_edge import EdgeCamera

    kamera = EdgeCamera("cam-canopy", {}, FrozenClock())
    with pytest.raises(DriverError, match="Edge Node"):
        await kamera.capture()


async def test_the_answer_carries_a_config_block_and_the_token_warning(
    client: AsyncClient, grow: str
) -> None:
    """Der Block ist das, was die Handarbeit ersetzt — und der Token steht **einmal**."""
    rumpf = (await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))).json()
    yaml = rumpf["config_yaml"]
    assert 'url: "https://site-001.motherplant.io"' in yaml
    assert 'node_id: "edge-zelt-01"' in yaml
    assert 'id: "cam-canopy"' in yaml
    assert "token_file:" in yaml
    assert rumpf["token"] not in yaml, "das Geheimnis gehört in seine eigene Datei (0600)"
    assert "kopieren" in rumpf["hinweis"]


async def test_without_a_grow_the_answer_says_no_pictures_are_lost(client: AsyncClient) -> None:
    """Wer den Pi vor dem Grow aufstellt, verliert nichts — der Ingest antwortet mit 409,
    und der Pi hält seine Aufnahmen (WP-216)."""
    rumpf = (await client.post("/api/v1/edge-cameras", json=_formular())).json()
    assert "nach" in rumpf["hinweis"], "der Satz muss das Nachliefern erwähnen"
    assert rumpf["grow_id"] is None


# ── Wiederholen und Ersetzen ────────────────────────────────────────────────────


async def test_a_second_call_does_not_create_a_second_node(
    client: AsyncClient, grow: str, committed_session: AsyncSession
) -> None:
    await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))
    zweite = await client.post(
        "/api/v1/edge-cameras", json=_formular(grow_id=grow, replace_token=True)
    )
    assert zweite.status_code == 201

    from sqlalchemy import func, select

    knoten = await committed_session.scalar(select(func.count()).select_from(Node))
    kameras = await committed_session.scalar(select(func.count()).select_from(Camera))
    assert (knoten, kameras) == (1, 1)


async def test_an_existing_token_is_not_replaced_silently(client: AsyncClient, grow: str) -> None:
    """**Die wichtigste Vorgabe dieses Endpunkts.**

    Ein neues Token macht einen laufenden Pi stumm: 401 ist für ihn endgültig, er hört auf
    zu senden. Das darf nicht der Nebeneffekt eines zweiten Klicks sein — und die Meldung
    muss die Folge nennen, nicht nur den Zustand.
    """
    await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))
    zweite = await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))
    assert zweite.status_code == 409
    meldung = zweite.json()["detail"]
    assert "401" in meldung and "hört auf zu senden" in meldung


async def test_the_old_token_keeps_working_after_a_refused_replacement(
    client: AsyncClient, grow: str, committed_session: AsyncSession
) -> None:
    """Ein abgelehnter zweiter Versuch darf nichts angefasst haben — sonst wäre die
    Ablehnung selbst der Ausfall, den sie verhindern soll."""
    erste = (await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))).json()
    await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))

    antwort = await _lade_hoch(client, token=erste["token"])
    assert antwort.status_code == 201, antwort.text


async def test_a_camera_of_another_node_is_refused(
    client: AsyncClient, grow: str, committed_session: AsyncSession
) -> None:
    """Eine Kamera gehört genau einem Node. Umhängen ist etwas anderes als Einrichten —
    an ihr hängen die Bilder, die schon da sind."""
    await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))
    antwort = await client.post(
        "/api/v1/edge-cameras",
        json=_formular(grow_id=grow, node_id="edge-zelt-02", replace_token=True),
    )
    assert antwort.status_code == 409
    assert "edge-zelt-01" in antwort.json()["detail"]


async def test_an_unknown_grow_is_named(client: AsyncClient) -> None:
    antwort = await client.post("/api/v1/edge-cameras", json=_formular(grow_id="gibtsnicht"))
    assert antwort.status_code == 422
    assert "gibtsnicht" in antwort.json()["detail"]


async def test_an_id_with_spaces_is_refused(client: AsyncClient) -> None:
    """Dieselbe Schreibweise wie bei Geräten und Kameras (Spec §10) — die Kennung taucht
    später in Pfaden und Topics auf."""
    antwort = await client.post("/api/v1/edge-cameras", json=_formular(node_id="edge zelt"))
    assert antwort.status_code == 422


# ── Die Liste ───────────────────────────────────────────────────────────────────


async def test_the_list_shows_the_edge_cameras_with_their_node_state(
    client: AsyncClient, grow: str
) -> None:
    await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))
    eintraege = (await client.get("/api/v1/edge-cameras")).json()
    assert len(eintraege) == 1
    assert eintraege[0]["camera_id"] == "cam-canopy"
    assert eintraege[0]["node_status"] == "offline", "noch nie geliefert"
    assert eintraege[0]["edge"] is None, "noch kein Heartbeat — das ist selbst eine Auskunft"


# ── Und der Beweis: was hier entsteht, kommt durch den Ingest ───────────────────


async def _lade_hoch(client: AsyncClient, *, token: str) -> Response:
    daten = jpeg()
    return await client.post(
        "/api/v1/ingest/cameras/cam-canopy/images",
        data={
            "capture_id": f"aufnahme-{token[:8]}",
            "captured_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
            "width": "12",
            "height": "7",
            "sha256": hashlib.sha256(daten).hexdigest(),
            "runtime_version": "0.1.0",
        },
        files={"image": ("bild.jpg", daten, "image/jpeg")},
        headers={"X-Node-Id": "edge-zelt-01", "X-Node-Token": token},
    )


async def test_what_is_set_up_here_gets_through_the_ingest(
    client: AsyncClient, grow: str, committed_session: AsyncSession
) -> None:
    """**Der Test, der die beiden Arbeitspakete zusammenhält.**

    WP-218 richtet ein, WP-216 nimmt an. Wenn die beiden auseinanderlaufen — ein falscher
    `driver_type`, eine fehlende Zuordnung, ein Token am falschen Platz —, fällt es hier
    auf und nicht erst an einem Pi im Zelt.
    """
    eingerichtet = (await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))).json()

    antwort = await _lade_hoch(client, token=eingerichtet["token"])
    assert antwort.status_code == 201, antwort.text

    from sqlalchemy import select

    bild = await committed_session.scalar(select(Image).where(Image.camera_id == "cam-canopy"))
    assert bild is not None
    assert bild.grow_id == grow, "der Grow kommt aus der Kamera, nicht vom Gerät"


# ── Der Takt und die Nachtruhe des Pi (WP-227) ─────────────────────────────────────


async def test_der_block_traegt_den_takt(client: AsyncClient, grow: str) -> None:
    """**Ohne `capture:` nimmt der Pi mit seiner eigenen Vorgabe auf.** Der Abschnitt fehlte
    ganz — die Einrichtung liess also die eine Einstellung offen, die den Betrieb bestimmt.
    """
    rumpf = (
        await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow, interval_minutes=15))
    ).json()
    assert "capture:" in rumpf["config_yaml"]
    assert "interval_minutes: 15" in rumpf["config_yaml"]


async def test_die_nachtruhe_steht_im_block_und_an_der_kamera(
    client: AsyncClient, grow: str, committed_session: AsyncSession
) -> None:
    """**Eine Quelle, zwei Leser** (WP-227): gespeichert wird an der Kamera — dieselben
    Spalten, die die Oberfläche für jede andere Kamera zeigt —, und der Block wird daraus
    gerendert.

    Vorher kannte die Anlage das Nachtfenster und der Pi kannte es, und niemand füllte es:
    er nahm die ganze Nacht auf, mit Licht aus.
    """
    rumpf = (
        await client.post(
            "/api/v1/edge-cameras",
            json=_formular(
                grow_id=grow,
                night_skip_enabled=True,
                night_start="22:00",
                night_end="06:00",
            ),
        )
    ).json()
    yaml = rumpf["config_yaml"]
    assert "night_skip_enabled: true" in yaml
    # **In Anfuehrungszeichen**: ein nacktes `22:00` darf YAML als Sexagesimalzahl lesen.
    assert 'night_start: "22:00"' in yaml
    assert 'night_end: "06:00"' in yaml

    kamera = await committed_session.get(Camera, "cam-canopy")
    assert kamera is not None
    await committed_session.refresh(kamera)
    assert kamera.night_skip_enabled is True
    assert kamera.night_start is not None and kamera.night_start.hour == 22
    assert kamera.night_end is not None and kamera.night_end.hour == 6
    # **Und trotzdem kein Zeitplan** (WP-218): der Scheduler der Anlage darf diese Kamera
    # weiterhin nicht bedienen.
    assert kamera.interval_minutes is None


async def test_ein_erneutes_einrichten_lasst_einen_gesetzten_takt_stehen(
    client: AsyncClient, grow: str, committed_session: AsyncSession
) -> None:
    """WP-547: dieser Endpunkt ist wiederholbar (Token rotieren, Namen ändern) — ein
    zweiter Aufruf darf einen inzwischen in der Oberfläche gesetzten Takt nicht
    stillschweigend auf `None` zurücksetzen.
    """
    await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))

    kamera = await committed_session.get(Camera, "cam-canopy")
    assert kamera is not None
    kamera.interval_minutes = 1440
    await committed_session.commit()

    await client.post(
        "/api/v1/edge-cameras",
        json=_formular(grow_id=grow, camera_name="BRIO Zelt, umbenannt", replace_token=True),
    )

    await committed_session.refresh(kamera)
    assert kamera.interval_minutes == 1440


async def test_ohne_nachtruhe_steht_kein_fenster_im_block(client: AsyncClient, grow: str) -> None:
    """Ein Fenster ohne Ruhe wäre ein Wert, der irgendwann wirkt, ohne dass jemand ihn
    eingeschaltet hat."""
    rumpf = (await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))).json()
    assert "night_skip_enabled" not in rumpf["config_yaml"]


async def test_eine_halbe_nachtruhe_wird_abgewiesen(client: AsyncClient, grow: str) -> None:
    """**Die Edge-Runtime startet damit nicht** (`CaptureConfig.__post_init__`). Einen Block
    auszugeben, der den Dienst auf dem Pi tötet, ist schlechter als eine Fehlermeldung im
    Formular — und dieselbe Bedingung steht als Check-Constraint an der Tabelle, wo sie
    sonst als 500 auffiele."""
    antwort = await client.post(
        "/api/v1/edge-cameras",
        json=_formular(grow_id=grow, night_skip_enabled=True, night_start="22:00"),
    )
    assert antwort.status_code == 422, antwort.text

    gleich = await client.post(
        "/api/v1/edge-cameras",
        json=_formular(
            grow_id=grow, night_skip_enabled=True, night_start="22:00", night_end="22:00"
        ),
    )
    assert gleich.status_code == 422, gleich.text


async def test_das_fenster_darf_ueber_mitternacht_gehen(client: AsyncClient, grow: str) -> None:
    """Der häufigste Fall überhaupt — und beide Seiten rechnen ihn gleich: Ende kleiner als
    Beginn heisst „über Mitternacht"."""
    antwort = await client.post(
        "/api/v1/edge-cameras",
        json=_formular(
            grow_id=grow, night_skip_enabled=True, night_start="23:30", night_end="05:15"
        ),
    )
    assert antwort.status_code == 201, antwort.text
    assert 'night_start: "23:30"' in antwort.json()["config_yaml"]


# ── Die Frist folgt dem Takt des Geraets (WP-228) ──────────────────────────────────


async def test_die_frist_folgt_dem_takt_des_pi(
    client: AsyncClient, grow: str, committed_session: AsyncSession
) -> None:
    """**Ein Node, der lief und „offline" hiess.**

    `Node.heartbeat_timeout_s` steht auf 60 s — der Wert kommt von einem ESP32, der alle
    30 s meldet. Die Edge-Runtime meldet sich alle fünf Minuten, war damit dauerhaft
    offline, und der Wachhund schrieb im selben Takt eine Warnung. Live gesehen am
    2026-09-07: `Node ohne Heartbeat, age_s 73.4`, alle fünf Minuten.

    Zwei verpasste Meldungen plus eine Minute Luft: eine verpasste ist Funk, zwei sind ein
    Zustand.
    """
    await client.post(
        "/api/v1/edge-cameras",
        json=_formular(grow_id=grow, heartbeat_interval_minutes=5),
    )
    node = await committed_session.get(Node, "edge-zelt-01")
    assert node is not None
    await committed_session.refresh(node)
    assert node.heartbeat_timeout_s == 5 * 60 * 2 + 60


async def test_ein_anderer_takt_ergibt_eine_andere_frist(
    client: AsyncClient, grow: str, committed_session: AsyncSession
) -> None:
    """Die Frist ist **abgeleitet**, kein zweiter Wert, den jemand nachziehen muss."""
    await client.post(
        "/api/v1/edge-cameras",
        json=_formular(grow_id=grow, heartbeat_interval_minutes=1),
    )
    node = await committed_session.get(Node, "edge-zelt-01")
    assert node is not None
    await committed_session.refresh(node)
    assert node.heartbeat_timeout_s == 180


async def test_der_takt_steht_auch_im_block(client: AsyncClient, grow: str) -> None:
    """Steht auf dem Pi eine andere Zahl als in der Anlage, ist der Node entweder dauerhaft
    „offline" oder ein Ausfall fällt zu spät auf. Also **eine** Quelle, zwei Leser."""
    rumpf = (
        await client.post(
            "/api/v1/edge-cameras",
            json=_formular(grow_id=grow, heartbeat_interval_minutes=3),
        )
    ).json()
    assert "heartbeat:\n  interval_minutes: 3" in rumpf["config_yaml"]


# ── Der Node meldet, was seine Kamera kann (WP-234) ──────────────────────────────
#
# `plugin.controls()` kann eine entfernte Kamera nicht selbst befragen (kein offener
# Port, WP-233) — die Werte kommen über den Heartbeat und landen in
# `Node.extra["edge"]["controls"]`. Geprüft wird: dieselben Regler wie am Hub erscheinen,
# eine zu alte Meldung fällt zurück auf „nicht abfragbar", und ein Wert ausserhalb des
# gemeldeten Bereichs wird beim Speichern abgewiesen statt stillschweigend gesetzt.

_STEUERUNG = {
    "name": "exposure_time_absolute",
    "type": "int",
    "label": "Belichtungszeit",
    "min": 3,
    "max": 2047,
    "step": 1,
    "default": 250,
    "value": 250,
    "inactive": False,
    "automatic": False,
    "options": [],
}


_STEUERUNG_LISTE = [_STEUERUNG]


async def _einrichten_und_melden(
    client: AsyncClient, grow: str, *, controls: list[dict[str, object]] | None = None
) -> None:
    einrichtung = (await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))).json()
    antwort = await client.post(
        "/api/v1/ingest/nodes/edge-zelt-01/heartbeat",
        json={"controls": _STEUERUNG_LISTE if controls is None else controls},
        headers={"X-Node-Id": "edge-zelt-01", "X-Node-Token": einrichtung["token"]},
    )
    assert antwort.status_code == 202, antwort.text


async def test_reported_controls_appear_like_a_hub_camera_s(client: AsyncClient, grow: str) -> None:
    await _einrichten_und_melden(client, grow)

    antwort = await client.get("/api/v1/cameras/cam-canopy/controls")
    assert antwort.status_code == 200
    rumpf = antwort.json()

    assert rumpf["supported"] is True
    assert rumpf["remote"] is True
    assert len(rumpf["controls"]) == 1
    regler = rumpf["controls"][0]
    assert regler["name"] == "exposure_time_absolute"
    assert regler["min"] == 3
    assert regler["max"] == 2047


async def test_without_a_report_the_camera_stays_in_the_free_form_fallback(
    client: AsyncClient, grow: str
) -> None:
    await client.post("/api/v1/edge-cameras", json=_formular(grow_id=grow))

    antwort = await client.get("/api/v1/cameras/cam-canopy/controls")
    rumpf = antwort.json()

    assert rumpf["supported"] is False
    assert rumpf["remote"] is True


async def test_a_stale_report_falls_back_to_not_queryable(
    client: AsyncClient, grow: str, committed_session: AsyncSession
) -> None:
    await _einrichten_und_melden(client, grow)

    node = await committed_session.get(Node, "edge-zelt-01")
    assert node is not None
    veraltet = datetime.now(UTC) - timedelta(days=2)
    aktualisiert = {**node.extra}
    aktualisiert["edge"] = {**aktualisiert["edge"], "gemeldet_at": veraltet.isoformat()}
    node.extra = aktualisiert
    await committed_session.commit()

    antwort = await client.get("/api/v1/cameras/cam-canopy/controls")
    rumpf = antwort.json()

    assert rumpf["supported"] is False
    assert rumpf["remote"] is True
    assert "vor" in rumpf["detail"]


async def test_a_value_outside_the_reported_range_is_refused(
    client: AsyncClient, grow: str
) -> None:
    await _einrichten_und_melden(client, grow)

    antwort = await client.put(
        "/api/v1/cameras/cam-canopy/controls",
        json={"controls": {"exposure_time_absolute": 5000}},
    )

    assert antwort.status_code == 422
    assert "exposure_time_absolute" in antwort.text


async def test_a_value_inside_the_reported_range_is_accepted(
    client: AsyncClient, grow: str, committed_session: AsyncSession
) -> None:
    await _einrichten_und_melden(client, grow)

    antwort = await client.put(
        "/api/v1/cameras/cam-canopy/controls",
        json={"controls": {"exposure_time_absolute": 500}},
    )

    assert antwort.status_code == 200, antwort.text
    kamera = await committed_session.get(Camera, "cam-canopy")
    assert kamera is not None
    assert kamera.controls == {"exposure_time_absolute": 500}


async def test_an_unknown_control_is_saved_without_range_checking(
    client: AsyncClient, grow: str, committed_session: AsyncSession
) -> None:
    """Für eine Steuerung, die nie gemeldet wurde, gibt es keine Grenze zu prüfen —
    fehlendes Wissen ist kein Grund, einen sonst gültigen Wert abzulehnen."""
    await _einrichten_und_melden(client, grow)

    antwort = await client.put(
        "/api/v1/cameras/cam-canopy/controls",
        json={"controls": {"brightness": 99999}},
    )

    assert antwort.status_code == 200, antwort.text
    kamera = await committed_session.get(Camera, "cam-canopy")
    assert kamera is not None
    assert kamera.controls == {"brightness": 99999}
