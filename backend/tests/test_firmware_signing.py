"""Firmware-Signierung: ECDSA über P-256 (WP-039b, ADR-0018)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from core.firmware_signing import (
    SigningKeyError,
    load_private_key,
    public_key_raw_point,
    sign_digest,
    verify_digest,
)


def _write_key(path: Path, key: ec.EllipticCurvePrivateKey) -> None:
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
    )

    path.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))


def test_a_signature_verifies_against_the_matching_public_key() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    digest = hashlib.sha256(b"firmware-inhalt").digest()
    signature = sign_digest(key, digest)
    assert verify_digest(key.public_key(), digest, signature) is True


def test_a_tampered_digest_fails_verification() -> None:
    """Der eigentliche Sicherheitsnachweis: eine andere Firmware-Datei — auch nur ein
    verändertes Byte — hat einen anderen SHA-256-Digest, und die Signatur für den
    ursprünglichen Digest passt nicht mehr dazu."""
    key = ec.generate_private_key(ec.SECP256R1())
    real_digest = hashlib.sha256(b"echte-firmware").digest()
    signature = sign_digest(key, real_digest)
    tampered_digest = hashlib.sha256(b"manipulierte-firmware").digest()
    assert verify_digest(key.public_key(), tampered_digest, signature) is False


def test_a_signature_from_a_different_key_fails_verification() -> None:
    key_a = ec.generate_private_key(ec.SECP256R1())
    key_b = ec.generate_private_key(ec.SECP256R1())
    digest = hashlib.sha256(b"firmware-inhalt").digest()
    signature = sign_digest(key_a, digest)
    assert verify_digest(key_b.public_key(), digest, signature) is False


def test_sign_digest_refuses_anything_that_is_not_a_sha256_digest() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(ValueError, match="32 Byte"):
        sign_digest(key, b"zu kurz")


def test_public_key_raw_point_is_65_bytes_starting_with_0x04() -> None:
    """Unkomprimiertes Format — dasselbe, das mbedtls auf dem Node einliest."""
    key = ec.generate_private_key(ec.SECP256R1())
    point = public_key_raw_point(key)
    assert len(point) == 65
    assert point[0] == 0x04


def test_load_private_key_accepts_a_real_p256_key(tmp_path: Path) -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    path = tmp_path / "signing.key"
    _write_key(path, key)
    loaded = load_private_key(path)
    # Derselbe Schluessel signiert wie das Original -> gegen den oeffentlichen Schluessel
    # des Originals pruefbar.
    digest = hashlib.sha256(b"x").digest()
    assert verify_digest(key.public_key(), digest, sign_digest(loaded, digest))


def test_load_private_key_rejects_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(SigningKeyError, match="FIRMWARE_SIGNING_KEY"):
        load_private_key(tmp_path / "gibt-es-nicht.key")


def test_load_private_key_rejects_the_wrong_curve(tmp_path: Path) -> None:
    """Ein anderswie erzeugter Schlüssel (falsche Kurve) soll beim Laden auffallen,
    nicht erst beim ersten Signierversuch mitten in einem Release-Upload."""
    key = ec.generate_private_key(ec.SECP384R1())
    path = tmp_path / "falsche-kurve.key"
    _write_key(path, key)
    with pytest.raises(SigningKeyError, match="P-256"):
        load_private_key(path)
