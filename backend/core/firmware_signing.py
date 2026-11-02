"""Signaturen für Firmware-Releases (Spec §59, WP-039b, ADR-0018).

**ECDSA über die Kurve P-256, nicht selbst implementiert.** Anders als bei AWS SigV4
(ADR-0016 — eine reine HMAC-Kette, kein Schlüsselpaar, von den Testvektoren der
AWS-Dokumentation unabhängig prüfbar) ist eine asymmetrische Signatur von Hand zu bauen ein
echtes Sicherheitsrisiko: ein einziger Fehler bei der Nonce-Erzeugung oder der
Kurvenarithmetik kann den privaten Schlüssel aus veröffentlichten Signaturen
zurückrechenbar machen. Dafür gibt es `cryptography` (gemessen 15 MB, in derselben
Grössenordnung wie reportlab).

**Die Signatur deckt einen bereits berechneten SHA-256-Digest, nicht die Rohdaten noch
einmal.** Der Node kennt die Prüfsumme aus dem `FirmwareRelease`-Katalog (WP-039a), bevor er
etwas herunterlädt — er kann die Signatur darum sofort prüfen, ohne ein einziges Byte der
eigentlichen Firmware geladen zu haben. Erst wenn die Signatur stimmt, folgt der Download.

**Rohe, unkomprimierte Kurvenpunkte für den öffentlichen Schlüssel** (`0x04 || X || Y`, 65
Byte), nicht PEM. mbedtls auf dem ESP32 kann diese Bytes direkt einlesen
(`mbedtls_ecp_point_read_binary`) — ein vollständiger PEM-/ASN.1-Parser für ein Feld, das
sich nie ändert, wäre unnötiger Code auf einem Gerät mit wenig Flash.
"""

from __future__ import annotations

from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_pem_private_key,
)


class SigningKeyError(RuntimeError):
    """Der konfigurierte Schlüssel fehlt oder ist keiner der erwarteten Art."""


def load_private_key(path: Path) -> ec.EllipticCurvePrivateKey:
    """Lädt den privaten Signierschlüssel — erzeugt mit `scripts/firmware_key.sh`.

    Prüft die Kurve **explizit**: ein falsch erzeugter oder falsch kopierter Schlüssel
    (RSA statt EC, eine andere Kurve) soll beim Start auffallen, nicht erst beim ersten
    Signierversuch mitten in einem Release-Upload.
    """
    if not path.is_file():
        raise SigningKeyError(
            f"MOTHERPLANT_FIRMWARE_SIGNING_KEY zeigt auf {path}, dort liegt keine Datei. "
            "scripts/firmware_key.sh erzeugt sie."
        )
    key = load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise SigningKeyError(
            f"{path} ist kein ECDSA-Schlüssel auf der Kurve P-256 (prime256v1). "
            "scripts/firmware_key.sh erzeugt den richtigen Typ."
        )
    return key


def sign_digest(private_key: ec.EllipticCurvePrivateKey, digest: bytes) -> bytes:
    """Signiert einen SHA-256-Digest (32 Byte). Gibt eine DER-kodierte ECDSA-Signatur
    zurück — dasselbe Format, das `mbedtls_ecdsa_read_signature` erwartet."""
    if len(digest) != 32:
        raise ValueError(f"Erwartet einen SHA-256-Digest (32 Byte), bekommen: {len(digest)} Byte")
    return private_key.sign(digest, ec.ECDSA(Prehashed(SHA256())))


def verify_digest(public_key: ec.EllipticCurvePublicKey, digest: bytes, signature: bytes) -> bool:
    """Prüft eine Signatur. Nur für Tests und den eigenen Health-Check gedacht — die
    eigentliche Prüfung, auf die es ankommt, läuft auf dem Node, nicht hier."""
    try:
        public_key.verify(signature, digest, ec.ECDSA(Prehashed(SHA256())))
        return True
    except InvalidSignature:
        return False


def public_key_raw_point(private_key: ec.EllipticCurvePrivateKey) -> bytes:
    """Der öffentliche Schlüssel als unkomprimierter Kurvenpunkt (65 Byte:
    `0x04 || X (32 Byte) || Y (32 Byte)`) — das Format für die Firmware-Konfiguration."""
    return private_key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
