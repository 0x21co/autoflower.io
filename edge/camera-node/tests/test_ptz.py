"""PTZ-Relais: VISCA-over-IP (WP-548).

Geprueft wird die Uebersetzung „Wunsch der Anlage -> VISCA-Bytes" als reine Funktion
(ohne Netz, Spec §49) und dass das Relais pro Telegramm eine eigene, steigende
Sequenznummer vergibt.
"""

from __future__ import annotations

import pytest

from motherplant_edge import ptz


class _Aufzeichner:
    def __init__(self) -> None:
        self.gesendet: list[bytes] = []

    def send(self, payload: bytes) -> None:
        self.gesendet.append(payload)


def test_pan_left_has_the_left_direction_byte() -> None:
    (telegramm,) = ptz.visca_telegramme({"pan": "left", "speed": 5})
    assert telegramm == bytes([0x81, 0x01, 0x06, 0x01, 0x05, 0x05, 0x01, 0x03, 0xFF])


def test_tilt_up_has_the_up_direction_byte() -> None:
    (telegramm,) = ptz.visca_telegramme({"tilt": "up", "speed": 5})
    assert telegramm == bytes([0x81, 0x01, 0x06, 0x01, 0x05, 0x05, 0x03, 0x01, 0xFF])


def test_speed_is_clamped_to_the_visca_range() -> None:
    (telegramm,) = ptz.visca_telegramme({"pan": "left", "speed": 99})
    assert telegramm[4] == 0x18  # obere VISCA-Grenze, nicht 99


def test_zoom_stop_is_its_own_short_telegram() -> None:
    (telegramm,) = ptz.visca_telegramme({"zoom": "stop"})
    assert telegramm == bytes([0x81, 0x01, 0x04, 0x07, 0x00, 0xFF])


def test_zoom_in_sets_the_tele_bit() -> None:
    (telegramm,) = ptz.visca_telegramme({"zoom": "in", "speed": 24})
    assert telegramm[4] & 0x20


def test_zoom_out_sets_the_wide_bit() -> None:
    (telegramm,) = ptz.visca_telegramme({"zoom": "out", "speed": 24})
    assert telegramm[4] & 0x30 == 0x30


def test_pan_and_zoom_together_are_two_telegrams() -> None:
    telegramme = ptz.visca_telegramme({"pan": "left", "zoom": "in", "speed": 5})
    assert len(telegramme) == 2


def test_a_preset_is_its_own_telegram_and_ignores_pan() -> None:
    telegramme = ptz.visca_telegramme({"preset": 3, "pan": "left"})
    assert len(telegramme) == 1
    assert telegramme[0] == bytes([0x81, 0x01, 0x04, 0x3F, 0x02, 0x03, 0xFF])


def test_an_unknown_pan_value_is_reported() -> None:
    with pytest.raises(ptz.UnbekannterBefehlError):
        ptz.visca_telegramme({"pan": "sideways"})


def test_a_preset_out_of_range_is_reported() -> None:
    with pytest.raises(ptz.UnbekannterBefehlError):
        ptz.visca_telegramme({"preset": 999})


def test_an_empty_command_is_reported() -> None:
    """Ein Befehl ohne pan/tilt/zoom/preset haette keine Wirkung (wie `PtzIn` im
    Backend, das genau das schon beim Absenden ablehnt — hier noch einmal, falls eine
    aeltere Cloud doch einen leeren Befehl schickt)."""
    with pytest.raises(ptz.UnbekannterBefehlError):
        ptz.visca_telegramme({})


def test_the_relay_sends_one_encapsulated_payload_per_telegram() -> None:
    aufzeichner = _Aufzeichner()
    relais = ptz.Relais(aufzeichner)

    relais.schicken({"pan": "left", "zoom": "in", "speed": 5})

    assert len(aufzeichner.gesendet) == 2
    for paket in aufzeichner.gesendet:
        assert paket[:2] == ptz._HEADER_TYP_BEFEHL
        laenge = int.from_bytes(paket[2:4], "big")
        assert len(paket) == 8 + laenge


def test_the_relay_uses_a_rising_sequence_number() -> None:
    aufzeichner = _Aufzeichner()
    relais = ptz.Relais(aufzeichner)

    relais.schicken({"pan": "left", "speed": 5})
    relais.schicken({"pan": "right", "speed": 5})

    erste_sequenz = int.from_bytes(aufzeichner.gesendet[0][4:8], "big")
    zweite_sequenz = int.from_bytes(aufzeichner.gesendet[1][4:8], "big")
    assert zweite_sequenz == erste_sequenz + 1
