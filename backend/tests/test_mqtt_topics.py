"""Topic-Schema (Spec §45; Format: `docs/MQTT.md`).

Reine Zeichenketten-Arbeit, ohne Netz — damit das Schema für sich prüfbar bleibt.
"""

from __future__ import annotations

import pytest

from devices.mqtt import MqttMessage, MqttTopics


@pytest.fixture
def topics() -> MqttTopics:
    return MqttTopics("grow")


# ── Bauen ───────────────────────────────────────────────────────────────────────


def test_grow_number_is_padded() -> None:
    """Spec §45 schreibt `grow/001/...`, nicht `grow/1/...`."""
    assert MqttTopics.grow_key(1) == "001"
    assert MqttTopics.grow_key(47) == "047"
    assert MqttTopics.grow_key(1234) == "1234"


def test_topics_match_the_specification(topics: MqttTopics) -> None:
    assert topics.telemetry("001", "canopy", "temperature") == "grow/001/node/canopy/temperature"
    assert topics.telemetry("001", "canopy") == "grow/001/node/canopy"
    assert topics.device_state("001", "exhaust-main") == "grow/001/device/exhaust-main/state"
    assert topics.device_set("001", "exhaust-main") == "grow/001/device/exhaust-main/set"
    assert topics.node_status("001", "node-01") == "grow/001/node/node-01/status"
    assert topics.hub_status("001") == "grow/001/hub/status"


def test_base_topic_is_configurable() -> None:
    other = MqttTopics("motherplant")
    assert other.telemetry("001", "canopy", "co2") == "motherplant/001/node/canopy/co2"


def test_base_topic_slashes_are_trimmed() -> None:
    assert MqttTopics("/grow/").base == "grow"


# ── Zerlegen ────────────────────────────────────────────────────────────────────


def test_parse_telemetry_with_a_quantity(topics: MqttTopics) -> None:
    parsed = topics.parse_telemetry("grow/001/node/canopy/temperature")
    assert parsed is not None
    assert (parsed.grow, parsed.source, parsed.quantity) == ("001", "canopy", "temperature")


def test_parse_telemetry_without_a_quantity(topics: MqttTopics) -> None:
    """Sammelnachricht mit mehreren Werten (`docs/MQTT.md`)."""
    parsed = topics.parse_telemetry("grow/001/node/canopy")
    assert parsed is not None
    assert parsed.quantity is None


def test_status_and_available_are_not_measurements(topics: MqttTopics) -> None:
    """Sonst würde ein Heartbeat als Temperatur gespeichert."""
    assert topics.parse_telemetry("grow/001/node/node-01/status") is None
    assert topics.parse_telemetry("grow/001/node/node-01/available") is None


@pytest.mark.parametrize(
    "topic",
    [
        "andere/001/node/canopy/temperature",
        "grow/001/device/exhaust-main/state",
        "grow/001/node",
        "grow/001/node/canopy/temperature/zuviel",
        "",
    ],
)
def test_foreign_topics_are_rejected(topics: MqttTopics, topic: str) -> None:
    assert topics.parse_telemetry(topic) is None


def test_parse_node_meta(topics: MqttTopics) -> None:
    assert topics.parse_node_meta("grow/001/node/node-01/status") == ("001", "node-01", "status")
    assert topics.parse_node_meta("grow/001/node/node-01/available") == (
        "001",
        "node-01",
        "available",
    )
    assert topics.parse_node_meta("grow/001/node/node-01/temperature") is None


def test_parse_device(topics: MqttTopics) -> None:
    parsed = topics.parse_device("grow/001/device/exhaust-main/state")
    assert parsed is not None
    assert (parsed.grow, parsed.device_id, parsed.suffix) == ("001", "exhaust-main", "state")


def test_subscription_filters(topics: MqttTopics) -> None:
    assert topics.all_nodes() == "grow/+/node/#"
    assert topics.all_device_states() == "grow/+/device/+/state"


# ── Nutzlasten ──────────────────────────────────────────────────────────────────


def test_message_reads_a_bare_number() -> None:
    """Die einfache Form für kleine Firmware (`docs/MQTT.md`)."""
    assert MqttMessage(topic="t", payload=b"25.4").number() == pytest.approx(25.4)
    assert MqttMessage(topic="t", payload=b" 25.4 \n").number() == pytest.approx(25.4)


def test_message_reads_json() -> None:
    data = MqttMessage(topic="t", payload=b'{"value": 25.4, "unit": "celsius"}').json()
    assert data == {"value": 25.4, "unit": "celsius"}


def test_broken_payload_returns_none_instead_of_raising() -> None:
    """Eine fehlerhafte Nachricht von einem Node darf die Verarbeitung nicht anhalten."""
    broken = MqttMessage(topic="t", payload=b"{kein json")
    assert broken.json() is None
    assert broken.number() is None


def test_invalid_utf8_is_survived() -> None:
    message = MqttMessage(topic="t", payload=b"\xff\xfe")
    assert message.json() is None
    assert message.number() is None
    assert message.text()


def test_empty_payload() -> None:
    """Ein leeres Retained-Topic löscht den Zustand — darf nicht knallen."""
    empty = MqttMessage(topic="t", payload=b"")
    assert empty.json() is None
    assert empty.number() is None
