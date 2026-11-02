"""Konfiguration."""

from __future__ import annotations

import pytest

from core.config import Mode, NodeTransport, Settings


def test_simulation_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ein frischer Clone muss ohne Hardware starten (Spec §49).

    **`_env_file=None` allein genügt nicht.** Es schaltet die Datei ab, nicht die
    Umgebung — und `Settings` liest jede Variable mit dem Präfix `MOTHERPLANT_` weiterhin
    aus dem Prozess. Der Test behauptete damit eine Unabhängigkeit, die er nicht hatte:
    er war grün, solange der Testcontainer zufällig `SIMULATION` gesetzt hatte, und wurde
    rot, als WP-123 dafür sorgte, dass die `.env` der Anlage endlich gelesen wird.

    Ein Test, der die Vorgabe im Code prüfen will, muss die Umgebung ausdrücklich
    wegräumen. Sonst prüft er die Einrichtung des Rechners, auf dem er läuft.
    """
    monkeypatch.delenv("MOTHERPLANT_MODE", raising=False)
    assert Settings(_env_file=None).mode is Mode.SIMULATION


def test_cloud_is_never_required() -> None:
    """Local First: nur LOCAL_CLOUD aktiviert Cloud-Funktionen (Spec §2)."""
    assert Settings(_env_file=None, mode=Mode.LOCAL).cloud_enabled is False
    assert Settings(_env_file=None, mode=Mode.SIMULATION).cloud_enabled is False
    assert Settings(_env_file=None, mode=Mode.LOCAL_CLOUD).cloud_enabled is True


def test_cors_origins_accept_comma_separated_string() -> None:
    settings = Settings(_env_file=None, cors_origins="http://a,http://b")
    assert settings.cors_origins == ("http://a", "http://b")


def test_settings_are_immutable() -> None:
    settings = Settings(_env_file=None)
    with pytest.raises(Exception, match="frozen|immutable"):
        settings.port = 1234  # type: ignore[misc]


def test_env_prefix_is_applied(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOTHERPLANT_PORT", "9999")
    assert Settings(_env_file=None).port == 9999


# ── Zeitzone (WP-011c) ──────────────────────────────────────────────────────────


def test_the_default_timezone_is_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ein geratener Standard wie „Europe/Berlin" wäre schlimmer als ein
    offensichtlich falscher: er fällt niemandem auf.

    `delenv`, weil der Compose-Stack `MOTHERPLANT_TIMEZONE` setzen darf — ohne das
    prüfte der Test die Umgebung und nicht den Standard.
    """
    monkeypatch.delenv("MOTHERPLANT_TIMEZONE", raising=False)
    assert Settings().timezone == "UTC"


def test_an_iana_name_is_accepted() -> None:
    assert Settings(timezone="Europe/Berlin").zone.key == "Europe/Berlin"


def test_an_unknown_timezone_is_refused_at_startup() -> None:
    """Besser beim Start als bei der ersten Rampe."""
    with pytest.raises(ValueError, match="unbekannte Zeitzone"):
        Settings(timezone="Erde/Gartenhaus")


def test_an_abbreviation_is_not_a_timezone() -> None:
    """„CEST" hat keine Regel für Sommer- und Winterzeit — ein fester Offset wäre
    genau der Fehler, den die Zone verhindern soll."""
    with pytest.raises(ValueError):
        Settings(timezone="CEST")


# ── Eine öffentliche Anlage ist geschlossen (ADR-0025, WP-183a) ────────────────


def _public(**overrides: object) -> Settings:
    """`Settings` für eine öffentliche Anlage, mit dem Vorgabefall „alles richtig".

    Die Umgebung wird bewusst **nicht** weggeräumt: die Tests setzen jeden Wert, der
    zählt, ausdrücklich. Was hier zu prüfen ist, ist die Kombination — nicht, was auf dem
    Rechner steht, auf dem der Test läuft.
    """
    werte: dict[str, object] = {
        "_env_file": None,
        "public_instance": True,
        "require_auth": True,
        "require_node_token": True,
        "session_cookie_secure": True,
        "mode": Mode.LOCAL,
    }
    werte.update(overrides)
    return Settings(**werte)  # type: ignore[arg-type]


def test_a_public_instance_with_both_locks_starts() -> None:
    settings = _public()
    assert settings.public_instance is True
    assert settings.require_auth is True
    assert settings.require_node_token is True


def test_a_public_instance_without_login_does_not_start() -> None:
    """Der Fall, um den es geht: die Anlage steht im Internet und lässt jeden schalten.

    Ein Startfehler ist hier das mildere Ergebnis. Eine Anlage, die läuft und in `/health`
    „offen" meldet, liest niemand — sie läuft ja.
    """
    with pytest.raises(ValueError, match="MOTHERPLANT_REQUIRE_AUTH"):
        _public(require_auth=False)


def test_a_public_instance_without_node_tokens_does_not_start() -> None:
    with pytest.raises(ValueError, match="MOTHERPLANT_REQUIRE_NODE_TOKEN"):
        _public(require_node_token=False)


def test_a_public_instance_without_a_secure_cookie_does_not_start() -> None:
    """Dieselbe Lücke eine Ebene tiefer (WP-183b).

    Die Anmeldepflicht zwei Zeilen darüber ist umsonst, wenn das Sitzungscookie über eine
    unverschlüsselte Verbindung mitgeht — es genügt, dass irgendetwas den Browser einmal
    auf `http://` schickt.
    """
    with pytest.raises(ValueError, match="MOTHERPLANT_SESSION_COOKIE_SECURE"):
        _public(session_cookie_secure=False)


def test_the_message_names_every_missing_lock() -> None:
    """Wer alle vergessen hat, soll alle auf einmal erfahren.

    Ein Fehler, der nur den ersten von zwei Fehlern nennt, kostet einen zweiten Neustart —
    und wer den zweiten Fehler erst danach sieht, hält den ersten für den einzigen.
    """
    with pytest.raises(ValueError) as fehler:
        _public(require_auth=False, require_node_token=False, session_cookie_secure=False)
    text = str(fehler.value)
    assert "MOTHERPLANT_REQUIRE_AUTH" in text
    assert "MOTHERPLANT_REQUIRE_NODE_TOKEN" in text
    assert "MOTHERPLANT_SESSION_COOKIE_SECURE" in text


def test_a_public_instance_does_not_run_the_simulator() -> None:
    """Erfundene Messwerte sind in einer öffentlichen Anlage nicht von echten zu trennen.

    Das ist kein Nebenpunkt der Sicherheitsprüfung, sondern derselbe Gedanke: eine Anzeige
    ohne Deckung ist schlimmer als eine leere.
    """
    with pytest.raises(ValueError, match="SIMULATION"):
        _public(mode=Mode.SIMULATION)


def test_without_the_switch_nothing_changes() -> None:
    """Der Riegel greift **nur** bei `public_instance`.

    Ein frischer Clone muss weiter ohne Anmeldung und ohne Token laufen (§49, ADR-0008);
    genau daran ist ein strengerer Standard schon einmal gescheitert.
    """
    settings = Settings(
        _env_file=None,
        public_instance=False,
        require_auth=False,
        require_node_token=False,
        session_cookie_secure=False,
        mode=Mode.SIMULATION,
    )
    assert settings.public_instance is False
    assert settings.require_auth is False


# ── Worüber ein neuer Node sendet (WP-211) ─────────────────────────────────────


def test_mqtt_is_the_default_transport() -> None:
    """**MQTT ist die Vorgabe**, und das ist eine Entscheidung des Benutzers vom 2026-09-07.

    Über HTTPS gibt es keinen Weg **zum** Node: kein Status, keine Verfügbarkeit, kein OTA
    (WP-210). MQTT hat all das im Protokoll. HTTPS bleibt für Netze, in denen 8883 nicht
    hinausgeht — als Wahl, nicht als Vorgabe.
    """
    assert Settings(_env_file=None).node_transport is NodeTransport.MQTT


def test_the_transport_can_be_switched_to_the_api_path() -> None:
    settings = Settings(_env_file=None, node_transport="API")
    assert settings.node_transport is NodeTransport.API


def test_the_node_broker_address_is_empty_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Kein geratener Name.

    `mqtt_host` ist `mqtt` — die Adresse im Containernetz, die ein Node nie erreicht. Sie
    hier als Vorgabe zu nehmen ergäbe ein Board, das läuft und in kein Netz redet.

    **`monkeypatch.delenv`, nicht nur `_env_file=None`** — dieselbe Falle wie im ersten
    Test dieser Datei: `_env_file=None` schaltet die Datei ab, nicht die Umgebung, und der
    Compose-Container setzt `MOTHERPLANT_NODE_MQTT_HOST` ausdrücklich leer. Ohne das prüfte
    dieser Test die Einrichtung des Rechners, auf dem er läuft.
    """
    monkeypatch.delenv("MOTHERPLANT_NODE_MQTT_HOST", raising=False)
    settings = Settings(_env_file=None)
    assert not settings.node_mqtt_host
    assert settings.mqtt_host == "mqtt", "die interne Adresse bleibt, was sie ist"


def test_the_node_port_is_the_encrypted_one() -> None:
    """8883, nicht 1883. Über eine öffentliche Leitung ist Klartext genau das, wovor
    `/health` seit WP-038c1 warnt."""
    assert Settings(_env_file=None).node_mqtt_port == 8883
