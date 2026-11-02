"""TLS zum MQTT-Broker (Spec §58, WP-038c1, Entscheidung F-007).

Geprüft wird der **Kontextbau**, nicht ein Handshake: ein echter Handshake braucht einen
Broker und gehört damit in `test_mqtt_integration.py`. Was hier zählt, sind die Fälle, in
denen eine Anlage sonst still falsch läuft — keine CA-Datei, oder eine abgeschaltete
Prüfung, von der niemand mehr weiss.
"""

from __future__ import annotations

import ssl
import subprocess
from pathlib import Path
from typing import Any, ClassVar

import pytest

from core.config import Settings
from devices.mqtt import TlsError, tls_context


@pytest.fixture(scope="module")
def ca_file(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Ein echtes CA-Zertifikat, mit `openssl` erzeugt.

    Kein vorgefertigtes Zertifikat im Repo: eines mit fester Gültigkeit läuft irgendwann
    ab, und dann scheitert ein Test aus einem Grund, der nichts mit dem Code zu tun hat.
    `openssl` liegt im Container (Dockerfile.backend, Kommentar zu gnupg).
    """
    directory = tmp_path_factory.mktemp("certs")
    key, crt = directory / "ca.key", directory / "ca.crt"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-sha256",
            "-days",
            "2",
            "-nodes",
            "-keyout",
            str(key),
            "-out",
            str(crt),
            "-subj",
            "/CN=AutoFlower Test CA",
        ],
        check=True,
        capture_output=True,
    )
    return crt


def _settings(**overrides: object) -> Settings:
    """Einstellungen **ohne** Einfluss der Umgebung.

    `mqtt_tls_ca_file` wird ausdrücklich auf `None` gesetzt, statt sich auf den Feld-Default
    zu verlassen: `Settings` liest `MOTHERPLANT_*` aus der Umgebung, und in einem Container, in
    dem TLS eingeschaltet ist, hätte „ohne CA" sonst eine CA. Genau so sind zwei dieser Tests
    beim ersten Lauf grün gewesen und beim zweiten rot.
    """
    values: dict[str, Any] = {
        "mqtt_enabled": True,
        "mqtt_tls_ca_file": None,
        "mqtt_username": None,
        "mqtt_password": None,
        **overrides,
    }
    return Settings(**values)


def test_an_empty_variable_means_no_tls() -> None:
    """**Compose gibt eine nicht gesetzte Variable als leeren Text weiter.** Ohne die
    Umsetzung nach `None` würde `Path("")` daraus — und das ist `Path(".")`, ein
    existierendes Verzeichnis. Der Hub würde TLS versuchen, ohne dass jemand es einschaltet.
    """
    assert _settings(mqtt_tls_ca_file="").mqtt_tls_ca_file is None
    assert tls_context(_settings(mqtt_tls_ca_file="   ")) is None


def test_without_a_ca_file_there_is_no_tls() -> None:
    """Klartext bleibt die Vorgabe — eine frische Installation muss laufen (ADR-0001)."""
    assert tls_context(_settings()) is None


def test_a_ca_file_yields_a_verifying_context(ca_file: Path) -> None:
    context = tls_context(_settings(mqtt_tls_ca_file=ca_file))
    assert context is not None
    assert context.verify_mode is ssl.CERT_REQUIRED
    assert context.check_hostname is True


def test_a_missing_ca_file_fails_immediately(tmp_path: Path) -> None:
    """**Der Fall, um den es geht.** Ohne diese Prüfung landet der Fehler im
    Reconnect-Loop: alle paar Sekunden ein Versuch, und `/health` meldet nur „nicht
    verbunden" — der wahre Grund steht nirgends.
    """
    with pytest.raises(TlsError) as raised:
        tls_context(_settings(mqtt_tls_ca_file=tmp_path / "fehlt.crt"))
    message = str(raised.value)
    assert "fehlt.crt" in message
    assert "scripts/certs.sh" in message, "die Meldung nennt, wie man es behebt"


def test_insecure_switches_the_hostname_check_off(ca_file: Path) -> None:
    """Verschlüsselt, aber ungeprüft, mit welchem Server. Der Hub warnt dafür bei jedem
    Verbindungsaufbau — geprüft im Health-Test unten."""
    context = tls_context(_settings(mqtt_tls_ca_file=ca_file, mqtt_tls_insecure=True))
    assert context is not None
    assert context.check_hostname is False
    assert context.verify_mode is ssl.CERT_NONE


def test_a_directory_is_not_a_certificate(tmp_path: Path) -> None:
    """`certs/` wird von Docker angelegt, wenn es fehlt — der Mount zeigt dann auf ein
    leeres Verzeichnis, und `MOTHERPLANT_MQTT_TLS_CA_FILE` auf etwas, das keine Datei ist."""
    with pytest.raises(TlsError):
        tls_context(_settings(mqtt_tls_ca_file=tmp_path))


# ── Was /health darüber sagt ─────────────────────────────────────────────────────
#
# Direkt gegen `_mqtt_health`, weil MQTT in den HTTP-Tests abgeschaltet ist (sonst hängt ein
# Hintergrundtask an einem Broker, den es nicht gibt). Der Punkt ist derselbe wie bei
# `require_node_token`: gefährlich ist nicht die offene Anlage, sondern die, die man für
# geschlossen hält.


class _Stub:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.mqtt = _Client()
        self.telemetry = _Telemetry()


class _Client:
    connected = True
    statistics: ClassVar[dict[str, int]] = {"received": 7}


class _Telemetry:
    class statistics:  # noqa: N801 — nachgebautes Attribut, kein Typname
        written = 3
        unresolved = 0


async def _detail(**overrides: object) -> str:
    """Der Detailtext der MQTT-Komponente aus `/health`.

    **Seit WP-213 ist `_mqtt_health` asynchron** — es zählt die Nodes mit eigenem
    Broker-Konto und braucht dafür die Datenbank. Ohne `mqtt_auth_dir` fragt es sie gar
    nicht, der Stub unten muss also keine mitbringen; `mypy` hat den fehlenden `await`
    gefunden, bevor ein Testlauf es getan hat.
    """
    from api.v1.health import _mqtt_health

    health = await _mqtt_health(_Stub(_settings(**overrides)))  # type: ignore[arg-type]
    assert health.detail is not None
    return health.detail


async def test_health_names_tls_when_it_is_on(ca_file: Path) -> None:
    assert "TLS" in await _detail(mqtt_tls_ca_file=ca_file)


async def test_health_warns_about_credentials_in_the_clear() -> None:
    """Zugangsdaten ohne TLS. Wer sie einträgt, hält die Verbindung für geschützt."""
    detail = await _detail(mqtt_username="motherplant", mqtt_password="geheim")
    assert "Klartext" in detail
    assert "certs.sh" in detail, "die Meldung nennt den Weg heraus"


async def test_health_does_not_warn_once_tls_is_on(ca_file: Path) -> None:
    detail = await _detail(
        mqtt_username="motherplant", mqtt_password="geheim", mqtt_tls_ca_file=ca_file
    )
    assert "Klartext" not in detail


async def test_health_names_the_disabled_hostname_check(ca_file: Path) -> None:
    """Der bequeme Schalter, den man nach dem Debuggen vergisst."""
    assert "Hostnamenprüfung" in await _detail(mqtt_tls_ca_file=ca_file, mqtt_tls_insecure=True)


# ── Der Start bleibt möglich ──────────────────────────────────────────────────────


async def test_a_wrong_certificate_path_does_not_take_the_hub_down(tmp_path: Path) -> None:
    """**Local First (Spec §2), auch hier.** Ein Tippfehler in der Zertifikatsangabe darf
    nicht die Oberfläche, den HTTP-Ingest und die Steuerung mitnehmen — genauso wenig wie ein
    Broker, der gerade nicht läuft. Der Grund muss aber ablesbar sein, sonst sucht man ihn
    beim Netz.
    """
    from core.clock import FrozenClock
    from devices.mqtt import MqttClient

    client = MqttClient(_settings(mqtt_tls_ca_file=tmp_path / "fehlt.crt"), FrozenClock())
    await client.start()
    try:
        assert client.connected is False
        assert client.last_error is not None
        assert "fehlt.crt" in client.last_error, "/health nennt den Grund"
    finally:
        await client.stop()
