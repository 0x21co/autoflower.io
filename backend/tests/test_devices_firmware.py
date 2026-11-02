"""Versionsvergleich und Update-Ermittlung (WP-039a, Spec §59)."""

from __future__ import annotations

from devices.firmware import is_newer, latest_available, parse_version, passende_ziele
from devices.models import FirmwareRelease


def _release(target: str, version: str) -> FirmwareRelease:
    return FirmwareRelease(
        target=target,
        version=version,
        filename=f"{version}.bin",
        binary=b"\xe9",
        size_bytes=1,
        checksum_sha256="0" * 64,
        signature="ab" * 8,  # nur eine Zeichenkette hier noetig, keine echte Pruefung
    )


def test_parse_version_accepts_plain_dotted_numbers() -> None:
    assert parse_version("1.4.3") == (1, 4, 3)
    assert parse_version("0.1.0") == (0, 1, 0)
    assert parse_version("2") == (2,)


def test_parse_version_rejects_anything_not_purely_numeric() -> None:
    assert parse_version("1.4.3-beta") is None
    assert parse_version("v1.4.3") is None
    assert parse_version("") is None
    assert parse_version("1..3") is None


def test_is_newer_compares_numerically_not_lexicographically() -> None:
    # "1.4.10" > "1.4.9" numerisch, aber "1.4.10" < "1.4.9" als Zeichenkette — genau der
    # Fehler, den ein String-Vergleich hier machen würde.
    assert is_newer("1.4.10", "1.4.9") is True
    assert is_newer("1.4.9", "1.4.10") is False


def test_is_newer_equal_versions_is_false() -> None:
    assert is_newer("1.4.3", "1.4.3") is False


def test_is_newer_unknown_when_either_side_unparseable() -> None:
    assert is_newer("1.4.3-beta", "1.4.3") is None
    assert is_newer("1.4.3", "1.4.3-beta") is None


def test_latest_available_none_without_current_version() -> None:
    # Ein Node, der sich noch nie gemeldet hat, hat nichts, wogegen verglichen wird.
    assert latest_available(None, [_release("esp32", "1.5.0")]) is None


def test_latest_available_none_when_nothing_is_newer() -> None:
    releases = [_release("esp32", "1.0.0"), _release("esp32", "1.4.3")]
    assert latest_available("1.4.3", releases) is None


def test_latest_available_picks_the_highest_newer_release() -> None:
    releases = [
        _release("esp32", "1.4.3"),  # nicht neuer
        _release("esp32", "1.5.0"),
        _release("esp32", "1.6.0"),  # das hier gewinnt
        _release("esp32", "1.5.5"),
    ]
    assert latest_available("1.4.3", releases) == "1.6.0"


def test_latest_available_ignores_unparseable_releases() -> None:
    releases = [_release("esp32", "1.5.0-rc1"), _release("esp32", "1.4.3")]
    # "1.5.0-rc1" ist nicht vergleichbar und wird darum nicht als Update behauptet.
    assert latest_available("1.4.3", releases) is None


# ── Welche Release-Ziele zu einem Node passen (WP-209) ──────────────────────────


def test_a_node_with_its_build_target_matches_only_that_target() -> None:
    """Der Normalfall, seit der Einrichtungsweg das Ziel speichert."""
    assert passende_ziele("m5stack-atom") == frozenset({"m5stack-atom"})
    assert passende_ziele("esp32dev") == frozenset({"esp32dev"})


def test_a_legacy_node_matches_the_whole_family() -> None:
    """Der Altbestand — und der Grund, warum diese Funktion existiert.

    `Node.kind` stand seit dem ersten Entwurf auf `esp32` und wurde nie beschrieben, waehrend
    Releases ihr Build-Ziel tragen. `FirmwareRelease.target == Node.kind` traf darum **nie**,
    und die Oberflaeche meldete „fuer den Typ esp32 ist noch keine Version verfuegbar", egal
    wie viele im Katalog lagen. Ein solcher Node kann sein echtes Ziel nicht nachtraeglich
    erfahren — die Zuordnung Chip → Ziel entsteht am Kabel.
    """
    ziele = passende_ziele("esp32")
    assert "esp32dev" in ziele
    assert "m5stack-atom" in ziele


def test_an_unknown_kind_matches_only_itself() -> None:
    """Ein neuer Node-Typ braucht keine Aenderung hier (Spec §9, hardware-agnostisch) —
    aber er bekommt auch nicht die ESP32-Familie angeboten."""
    assert passende_ziele("rp2040") == frozenset({"rp2040"})
