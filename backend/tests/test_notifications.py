"""Zustellkanäle als Plugin (Spec §38, §60, WP-033b).

Zwei Dinge stehen im Mittelpunkt, und beide sind älter als dieses Paket:

* **Ein fehlgeschlagener Versand, den niemand sieht, sieht aus wie „kein Alarm"** (§38) — der
  gefährlichste Zustand von allen. Darum hat ein Kanal Spalten für den letzten Erfolg und den
  letzten Fehler, und darum gibt es einen Endpunkt, der eine Probemeldung schickt.
* **Geheimnisse gehen nicht wieder hinaus** (§58). Auch nicht gekürzt: die ersten vier Zeichen
  eines Tokens sind schon eine Auskunft.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient

from alerts.channels import Notification
from alerts.engine import SEVERITY_ORDER, _severe_enough
from alerts.registry import NotifierRegistry

NOW = datetime(2026, 8, 20, 12, tzinfo=UTC)

MASKE = "***"
"""Was statt eines Geheimnisses in der Antwort steht (siehe `api/v1/notifications.py`)."""


# ── Das Register ──────────────────────────────────────────────────────────────


def test_the_shipped_webhook_channel_registers() -> None:
    """Ein Kanal, der nichts voraussetzt ausser einer URL — der einzige mitgelieferte.

    Telegram und Pushover brauchen Zugangsdaten, eine Bibliothek und einen Vertrag mit einem
    Anbieter; sie gehören als eigenes Paket installiert (`motherplant.notifiers`).
    """
    registry = NotifierRegistry()
    registry.discover()

    assert "webhook" in registry
    assert registry.errors() == (), registry.errors()
    plugin = registry.require("webhook")
    assert "url" in plugin.config_schema
    assert plugin.secret_fields == ("url",), "eine Webhook-URL kann das Geheimnis sein"


def test_a_device_driver_is_not_a_broken_notifier() -> None:
    """Dieselbe Asymmetrie wie bei den Kameras (WP-028b): in `drivers/` liegen alle Arten
    zusammen (ADR-0003), und ein Gerätetreiber hat hier nichts zu melden."""
    from core.plugins import KNOWN_ATTRIBUTES

    assert "NOTIFIER" in KNOWN_ATTRIBUTES, "sonst melden die anderen Register ihn als kaputt"

    registry = NotifierRegistry()
    registry.discover()
    assert registry.errors() == ()


def test_an_unknown_type_names_what_exists() -> None:
    from core.errors import ConfigurationError

    registry = NotifierRegistry()
    registry.discover()
    # **Bewusst ein Typ, den es wirklich nicht gibt.** Hier stand "telegram", solange der
    # Kanal fehlte — mit WP-111 gibt es ihn, und der Test prueefte ab da nichts mehr.
    with pytest.raises(ConfigurationError) as error:
        registry.create("brieftaube", {})
    assert "brieftaube" in str(error.value)


def test_a_webhook_without_a_url_fails_loudly() -> None:
    """**Eine Zustellung, die still nichts tut, wäre schlimmer als eine, die sich
    beschwert.**"""
    registry = NotifierRegistry()
    registry.discover()
    with pytest.raises(KeyError):
        registry.create("webhook", {})


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/intern",
        "http://localhost/intern",
        "http://169.254.169.254/latest/meta-data/",  # Cloud-Metadaten (AWS/GCP/Azure)
        "http://10.0.0.5/intern",
        "http://192.168.1.1/intern",
        "ftp://example.com/",
    ],
)
def test_a_webhook_into_the_own_network_is_refused(url: str) -> None:
    """**WP-504.** Wer einen Kanal anlegen darf (`operator` reicht — die Grobregel greift,
    weil `/notifications` in keiner `RULES`-Zeile steht), darf damit keine Anfragen an
    interne Adressen oder Cloud-Metadaten-Endpunkte auslösen. Ohne diese Prüfung war
    `POST /notifications/channels/{id}/test` ein SSRF-Weg zu jeder Adresse, die der Hub
    selbst erreicht.
    """
    registry = NotifierRegistry()
    registry.discover()
    with pytest.raises(ValueError):
        registry.create("webhook", {"url": url})


def test_a_webhook_to_a_public_address_is_accepted() -> None:
    """Gegenprobe: eine gewöhnliche öffentliche Adresse baut den Kanal weiterhin."""
    registry = NotifierRegistry()
    registry.discover()
    channel = registry.create("webhook", {"url": "https://example.com/hook"})
    assert channel is not None


# ── Der Schweregrad-Filter ────────────────────────────────────────────────────


def test_the_severity_filter_is_ordered_not_alphabetical() -> None:
    """**`"critical" < "warning"` ist alphabetisch wahr und fachlich falsch.**

    Ein Vergleich über die Zeichenkette sähe richtig aus und liesse genau die kritischen
    Meldungen durchfallen — deshalb eine ausdrückliche Rangfolge.
    """
    assert SEVERITY_ORDER["critical"] > SEVERITY_ORDER["warning"] > SEVERITY_ORDER["info"]
    assert _severe_enough("critical", "warning")
    assert not _severe_enough("info", "warning")
    assert _severe_enough("warning", "warning")


def test_an_unknown_severity_is_delivered_rather_than_swallowed() -> None:
    """Ein Kanal mit falsch geschriebener Mindestschwere soll **zu viel** zustellen: zu viel
    merkt man, zu wenig nicht."""
    assert _severe_enough("critical", "kritisch")
    assert _severe_enough("etwas-neues", "warning")


# ── Die Endpunkte ─────────────────────────────────────────────────────────────


@pytest.fixture
async def grow(client: AsyncClient) -> dict[str, Any]:
    response = await client.post("/api/v1/grows", json={"name": "Kanäle"})
    body: dict[str, Any] = response.json()
    return body


async def create(client: AsyncClient, **fields: Any) -> Any:
    payload = {
        "name": "Testhaken",
        "channel_type": "webhook",
        "config": {"url": "http://127.0.0.1:9/hook"},
        **fields,
    }
    return await client.post("/api/v1/notifications/channels", json=payload)


async def test_a_channel_can_be_created(client: AsyncClient) -> None:
    response = await create(client)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["channel_type"] == "webhook"
    assert body["enabled"] is True
    assert body["healthy"] is True, "noch nichts versucht heisst: nichts ist schiefgegangen"


async def test_the_url_does_not_come_back(client: AsyncClient) -> None:
    """**Auch nicht gekürzt.** Ein Token, das einmal in einer Liste steht, steht danach in
    einem Log, in einem Screenshot und in einem Fehlerbericht (§58)."""
    body = (await create(client, config={"url": "https://hooks.example.com/geheim/abc123"})).json()
    assert body["config"]["url"] == "***"
    assert "geheim" not in str(body)
    assert "abc123" not in str(body)

    liste = (await client.get("/api/v1/notifications/channels")).json()
    assert liste[0]["config"]["url"] == "***"


async def test_an_unknown_channel_type_is_refused_with_the_list(client: AsyncClient) -> None:
    """Ein Kanal mit unbekanntem Typ liesse sich anlegen und würde bei jedem Alarm still
    scheitern."""
    response = await create(client, channel_type="brieftaube")
    assert response.status_code == 422
    assert "webhook" in response.json()["detail"], "die Antwort nennt, was es gibt"


async def test_an_unknown_grow_is_refused(client: AsyncClient) -> None:
    response = await create(client, grow_id="gibt-es-nicht")
    assert response.status_code == 422


async def test_a_channel_without_a_grow_is_for_all(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Eine Anlage mit drei Zelten hat meist **einen** Weg nach draussen, nicht drei."""
    await create(client, name="Für alles", grow_id=None)
    await create(client, name="Nur Zelt A", grow_id=grow["id"])

    fuer_grow = (await client.get(f"/api/v1/notifications/channels?grow_id={grow['id']}")).json()
    assert {item["name"] for item in fuer_grow} == {"Für alles", "Nur Zelt A"}


async def test_renaming_keeps_the_configuration(client: AsyncClient) -> None:
    """**Wer `config` weglässt, behält sie.**

    Sonst löscht ein Umbenennen die URL, und die Zustellung hört auf, ohne dass jemand etwas
    davon merkt — derselbe Fehler, den das Sicherheitsformular in WP-023c beinahe gemacht
    hätte.
    """
    created = (await create(client, config={"url": "https://example.com/hook"})).json()

    umbenannt = await client.patch(
        f"/api/v1/notifications/channels/{created['id']}", json={"name": "Neuer Name"}
    )
    assert umbenannt.status_code == 200
    assert umbenannt.json()["name"] == "Neuer Name"

    # Der Wert selbst kommt nicht zurück — also über die Probemeldung prüfen, dass er noch da
    # ist: ohne URL gäbe es einen anderen Fehler als „nicht erreichbar".
    probe = await client.post(f"/api/v1/notifications/channels/{created['id']}/test")
    assert probe.status_code == 200
    assert probe.json()["delivered"] is False
    assert "KeyError" not in probe.json()["detail"], "die URL steht noch"


async def test_a_failed_test_is_written_to_the_channel(client: AsyncClient) -> None:
    """**Der wichtigste Endpunkt dieser Datei.**

    Ein Zustellweg, der nie ausprobiert wurde, ist eine Vermutung — der Fehler zeigt sich
    sonst zum ersten Mal in der Nacht, in der die Pumpe klemmt.
    """
    created = (await create(client)).json()

    probe = await client.post(f"/api/v1/notifications/channels/{created['id']}/test")
    assert probe.status_code == 200
    assert probe.json()["delivered"] is False

    danach = (await client.get("/api/v1/notifications/channels")).json()[0]
    assert danach["healthy"] is False
    assert danach["last_error"]
    assert danach["last_error_at"]


async def test_the_error_text_does_not_leak_the_url(client: AsyncClient) -> None:
    """**Bei einem Slack- oder Discord-Webhook ist der Pfad das Geheimnis**, und `httpx` trägt
    die volle URL im Fehlertext (§58)."""
    created = (await create(client, config={"url": "http://127.0.0.1:9/geheimer-pfad"})).json()
    probe = await client.post(f"/api/v1/notifications/channels/{created['id']}/test")

    assert "geheimer-pfad" not in probe.json()["detail"]
    danach = (await client.get("/api/v1/notifications/channels")).json()[0]
    assert "geheimer-pfad" not in str(danach)


async def test_a_channel_can_be_removed(client: AsyncClient) -> None:
    created = (await create(client)).json()
    assert (
        await client.delete(f"/api/v1/notifications/channels/{created['id']}")
    ).status_code == 204
    assert (await client.get("/api/v1/notifications/channels")).json() == []


async def test_the_provider_list_says_what_is_not_in_it(client: AsyncClient) -> None:
    """Der lokale Kanal fehlt in der Liste, und das ist erklärungsbedürftig: er ist die
    Datenbankzeile selbst und funktioniert ohne Netz (§2)."""
    body = (await client.get("/api/v1/notifications/providers")).json()
    assert [kind["key"] for kind in body["kinds"]] == ["email", "telegram", "webhook"]
    assert body["errors"] == []
    assert "lokale Kanal" in body["note"]
    nach_art = {kind["key"]: kind for kind in body["kinds"]}
    assert nach_art["webhook"]["secret_fields"] == ["url"]
    # Beim Mailkanal ist nur das Passwort geheim: wer eine Anlage einrichtet, muss sehen
    # können, wohin die Alarme gehen (WP-090).
    assert nach_art["email"]["secret_fields"] == ["password"]
    # Beim Bot-Token dieselbe Erwaegung (WP-111): der Token ist ein Geheimnis, die
    # Chat-ID nicht — wer prueft, wohin die Alarme gehen, muss sie sehen koennen.
    assert nach_art["telegram"]["secret_fields"] == ["bot_token"]


# ── Am Alarm ──────────────────────────────────────────────────────────────────


async def test_a_disabled_channel_stays_disabled(client: AsyncClient) -> None:
    """Abgeschaltet heisst abgeschaltet — sonst wäre der Schalter eine Bitte."""
    created = (await create(client, enabled=False)).json()
    assert created["enabled"] is False

    liste = (await client.get("/api/v1/notifications/channels")).json()
    assert liste[0]["enabled"] is False


def test_the_notification_carries_the_numbers() -> None:
    """§38 nennt das Format. Eine Meldung ohne Zahlen ist eine Behauptung."""
    notification = Notification(
        code="temperature_high",
        severity="critical",
        message="Temperatur 32 über Sicherheitsgrenze 5",
        grow_id="g",
        subject_id="temperature",
        value=32.0,
        limit_value=5.0,
        duration_s=180,
        raised_at=NOW,
    )
    payload = notification.to_json()
    assert payload["value"] == 32.0
    assert payload["limit"] == 5.0
    assert "32" in notification.as_text()


async def test_a_grow_can_be_deleted_with_its_channels(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """`ondelete=CASCADE`: ein Kanal für einen Grow, den es nicht mehr gibt, wäre eine Zeile,
    die niemand findet und niemand aufräumt.

    **Über die API gelöscht, nicht über eine eigene Session.** Der Testclient committet, eine
    zurückrollende Session daneben hält Sperren — und das Aufräumen am Testende wartet dann
    auf eine Transaktion, die nie endet. Genau dieser Hänger ist beim Schreiben passiert.
    """
    await create(client, grow_id=grow["id"])
    assert len((await client.get("/api/v1/notifications/channels")).json()) == 1

    geloescht = await client.delete(f"/api/v1/grows/{grow['id']}")
    assert geloescht.status_code in (204, 200), geloescht.text

    assert (await client.get("/api/v1/notifications/channels")).json() == []


# ── Einen Kanal bearbeiten (WP-173) ───────────────────────────────────────────


async def telegram(client: AsyncClient, **fields: Any) -> Any:
    payload: dict[str, Any] = {
        "name": "Telegram von Thomas",
        "channel_type": "telegram",
        "config": {"bot_token": "123:GEHEIM", "chat_id": "4711"},
        **fields,
    }
    return await client.post("/api/v1/notifications/channels", json=payload)


async def test_changing_the_chat_id_keeps_the_bot_token(client: AsyncClient) -> None:
    """**Der Fehler, wegen dem es WP-173 gibt.**

    Der Token kommt aus der API nicht zurück — die Oberfläche kann ihn also gar nicht
    mitschicken. Solange `config` die alte Konfiguration ersetzte, löschte das Berichtigen
    der Chat-Id den Token: die Zustellung hörte auf, und die Anlage sagte „gespeichert".
    """
    erstellt = (await telegram(client)).json()

    geaendert = await client.patch(
        f"/api/v1/notifications/channels/{erstellt['id']}", json={"config": {"chat_id": "99"}}
    )
    assert geaendert.status_code == 200, geaendert.text
    assert geaendert.json()["config"] == {"bot_token": MASKE, "chat_id": "99"}


async def test_a_secret_can_be_replaced_without_naming_the_others(client: AsyncClient) -> None:
    """Der andere Weg durch dieselbe Karte: nur der Token wird neu, die Chat-Id bleibt."""
    erstellt = (await telegram(client)).json()

    geaendert = await client.patch(
        f"/api/v1/notifications/channels/{erstellt['id']}",
        json={"config": {"bot_token": "999:NEU"}},
    )
    assert geaendert.status_code == 200, geaendert.text
    assert geaendert.json()["config"] == {"bot_token": MASKE, "chat_id": "4711"}


async def test_a_field_is_removed_by_naming_it_null(client: AsyncClient) -> None:
    """Weglassen heisst „unverändert" — dann braucht Entfernen ein eigenes Wort."""
    erstellt = (await telegram(client, config={"chat_id": "4711", "timeout_s": 30})).json()

    geaendert = await client.patch(
        f"/api/v1/notifications/channels/{erstellt['id']}", json={"config": {"timeout_s": None}}
    )
    assert geaendert.status_code == 200, geaendert.text
    assert geaendert.json()["config"] == {"chat_id": "4711"}


async def test_an_unknown_config_field_is_refused(client: AsyncClient) -> None:
    """Ein Tippfehler wäre sonst eine Änderung, die nichts tut — und ein Wert, der für immer
    in der Zeile stehen bleibt, weil zusammengeführt und nicht mehr ersetzt wird."""
    erstellt = (await telegram(client)).json()

    geaendert = await client.patch(
        f"/api/v1/notifications/channels/{erstellt['id']}", json={"config": {"chatid": "99"}}
    )
    assert geaendert.status_code == 422
    assert "chat_id" in geaendert.json()["detail"], "die Antwort nennt, was es gibt"

    angelegt = await telegram(client, name="Zweiter", config={"chatid": "99"})
    assert angelegt.status_code == 422


async def test_the_severity_can_be_changed(client: AsyncClient) -> None:
    """„Wann soll ich benachrichtigt werden" ist eine Einstellung, keine Neuanlage."""
    erstellt = (await telegram(client)).json()
    assert erstellt["min_severity"] == "warning"

    geaendert = await client.patch(
        f"/api/v1/notifications/channels/{erstellt['id']}", json={"min_severity": "critical"}
    )
    assert geaendert.status_code == 200, geaendert.text
    assert geaendert.json()["min_severity"] == "critical"


async def test_an_unknown_severity_is_refused(client: AsyncClient) -> None:
    """**Ein Tippfehler hier ist kein Tippfehler, sondern eine Änderung der Alarmschwelle.**

    `_severe_enough` schlägt für einen unbekannten Wert auf `0` zurück: aus „warnung" würde
    still „ab Info", und der Kanal meldete plötzlich alles.
    """
    erstellt = (await telegram(client)).json()

    for wert in ("warnung", "", "CRITICAL"):
        antwort = await client.patch(
            f"/api/v1/notifications/channels/{erstellt['id']}", json={"min_severity": wert}
        )
        assert antwort.status_code == 422, wert
        assert "critical" in antwort.json()["detail"]

    assert (await telegram(client, name="Neu", min_severity="warnung")).status_code == 422


async def test_the_name_and_the_severity_change_together(client: AsyncClient) -> None:
    """Eine Karte, ein Speichern — und die Zugangsdaten bleiben unangetastet."""
    erstellt = (await telegram(client)).json()

    geaendert = await client.patch(
        f"/api/v1/notifications/channels/{erstellt['id']}",
        json={"name": "Alarm-Bot", "min_severity": "info", "enabled": False},
    )
    assert geaendert.status_code == 200, geaendert.text
    body = geaendert.json()
    assert (body["name"], body["min_severity"], body["enabled"]) == ("Alarm-Bot", "info", False)
    assert body["config"] == {"bot_token": MASKE, "chat_id": "4711"}
