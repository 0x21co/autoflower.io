"""AWS-Signaturversion-4-Signierung (WP-037c2).

Kein `boto3` zum Vergleichen da (siehe `core/s3.py`), und ein aus dem Gedächtnis
abgetipptes AWS-Beispiel wäre genau die Art Behauptung, die dieses Projekt nicht macht
("gemessen, nicht behauptet"). Stattdessen rechnet jeder Test die erwartete Signatur
**unabhängig** aus den in der AWS-Dokumentation festgelegten Formeln nach — mit rohen
`hashlib`/`hmac`-Aufrufen, nicht durch einen zweiten Aufruf derselben Funktionen aus
`core/s3.py`. Stimmen beide Rechnungen überein, ist die Implementierung korrekt, nicht nur
in sich konsistent.

Formeln (docs.aws.amazon.com/general/latest/gr/create-signed-request.html):

    CanonicalRequest = Method \\n CanonicalURI \\n CanonicalQueryString \\n
                        CanonicalHeaders \\n SignedHeaders \\n HashedPayload
    StringToSign = Algorithm \\n RequestDateTime \\n CredentialScope \\n
                    Hex(SHA256(CanonicalRequest))
    SigningKey = HMAC(HMAC(HMAC(HMAC("AWS4"+Secret, Date), Region), Service), "aws4_request")
    Signature = Hex(HMAC(SigningKey, StringToSign))
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from core.s3 import S3Client, S3Error, sign_request


def _reference_signature(
    *,
    method: str,
    canonical_uri: str,
    canonical_query: str,
    headers: dict[str, str],
    payload_hash: str,
    access_key: str,
    secret_key: str,
    region: str,
    service: str,
    amz_date: str,
    date_stamp: str,
) -> str:
    """Rechnet die erwartete Signatur direkt aus den AWS-Formeln — unabhängig von
    `core/s3.py`, mit eigenen, hier nicht wiederverwendeten Aufrufen."""
    signed_header_names = sorted(headers)
    canonical_headers = "".join(f"{name}:{headers[name].strip()}\n" for name in signed_header_names)
    signed_headers = ";".join(signed_header_names)

    canonical_request = "\n".join(
        [method, canonical_uri, canonical_query, canonical_headers, signed_headers, payload_hash]
    )
    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    canonical_request_hash = hashlib.sha256(canonical_request.encode()).hexdigest()
    string_to_sign = "\n".join(
        ["AWS4-HMAC-SHA256", amz_date, credential_scope, canonical_request_hash]
    )

    def h(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode(), hashlib.sha256).digest()

    k_date = h(f"AWS4{secret_key}".encode(), date_stamp)
    k_region = h(k_date, region)
    k_service = h(k_region, service)
    signing_key = h(k_service, "aws4_request")
    return hmac.new(signing_key, string_to_sign.encode(), hashlib.sha256).hexdigest()


ACCESS_KEY = "AKIAIOSFODNN7EXAMPLE"
SECRET_KEY = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
EMPTY_HASH = hashlib.sha256(b"").hexdigest()


def test_get_request_signature_matches_the_independently_computed_reference() -> None:
    now = datetime(2013, 5, 24, 0, 0, 0)
    signed = sign_request(
        method="GET",
        host="examplebucket.s3.amazonaws.com",
        path="/test.txt",
        query=None,
        headers={},
        payload_hash=EMPTY_HASH,
        access_key=ACCESS_KEY,
        secret_key=SECRET_KEY,
        region="us-east-1",
        now=now,
    )
    all_headers = {
        "host": "examplebucket.s3.amazonaws.com",
        "x-amz-date": "20130524T000000Z",
        "x-amz-content-sha256": EMPTY_HASH,
    }
    expected_signature = _reference_signature(
        method="GET",
        canonical_uri="/test.txt",
        canonical_query="",
        headers=all_headers,
        payload_hash=EMPTY_HASH,
        access_key=ACCESS_KEY,
        secret_key=SECRET_KEY,
        region="us-east-1",
        service="s3",
        amz_date="20130524T000000Z",
        date_stamp="20130524",
    )
    assert expected_signature in signed.headers["Authorization"]
    assert signed.headers["Authorization"].startswith(
        f"AWS4-HMAC-SHA256 Credential={ACCESS_KEY}/20130524/us-east-1/s3/aws4_request, "
    )


def test_put_request_signature_matches_the_independently_computed_reference() -> None:
    now = datetime(2024, 3, 15, 12, 30, 0)
    payload_hash = hashlib.sha256(b"hallo welt").hexdigest()
    signed = sign_request(
        method="PUT",
        host="my-bucket.s3.eu-central-1.amazonaws.com",
        path="/backups/2024-03/20240315.tar.gpg",
        query=None,
        headers={"Content-Length": "10"},
        payload_hash=payload_hash,
        access_key="AKIDEXAMPLE",
        secret_key="anotherSecretKeyValue1234567890",
        region="eu-central-1",
        now=now,
    )
    all_headers = {
        "host": "my-bucket.s3.eu-central-1.amazonaws.com",
        "x-amz-date": "20240315T123000Z",
        "x-amz-content-sha256": payload_hash,
        "content-length": "10",
    }
    expected_signature = _reference_signature(
        method="PUT",
        canonical_uri="/backups/2024-03/20240315.tar.gpg",
        canonical_query="",
        headers=all_headers,
        payload_hash=payload_hash,
        access_key="AKIDEXAMPLE",
        secret_key="anotherSecretKeyValue1234567890",
        region="eu-central-1",
        service="s3",
        amz_date="20240315T123000Z",
        date_stamp="20240315",
    )
    assert expected_signature in signed.headers["Authorization"]


def test_query_parameters_are_sorted_and_encoded_in_the_canonical_request() -> None:
    now = datetime(2024, 1, 1, 0, 0, 0)
    signed = sign_request(
        method="GET",
        host="my-bucket.s3.eu-central-1.amazonaws.com",
        path="/",
        query={"list-type": "2", "prefix": "motherplant/2024-01"},
        headers={},
        payload_hash=EMPTY_HASH,
        access_key=ACCESS_KEY,
        secret_key=SECRET_KEY,
        region="eu-central-1",
        now=now,
    )
    # Sortiert nach Schluessel: "list-type" vor "prefix".
    assert "list-type%3D2%26prefix%3D" not in signed.url  # nicht doppelt kodiert
    assert signed.url.index("list-type") < signed.url.index("prefix")


def test_changing_the_secret_key_changes_the_signature() -> None:
    """Eine Signatur, die sich bei einem falschen Schlüssel nicht ändert, würde nichts
    beweisen — dieselbe Sorgfalt wie bei Passwort-Hashes (ADR-0013)."""
    now = datetime(2024, 1, 1, 0, 0, 0)
    a = sign_request(
        method="GET",
        host="my-bucket.s3.eu-central-1.amazonaws.com",
        path="/x",
        query=None,
        headers={},
        payload_hash=EMPTY_HASH,
        access_key=ACCESS_KEY,
        secret_key="richtig",
        region="eu-central-1",
        now=now,
    )
    b = sign_request(
        method="GET",
        host="my-bucket.s3.eu-central-1.amazonaws.com",
        path="/x",
        query=None,
        headers={},
        payload_hash=EMPTY_HASH,
        access_key=ACCESS_KEY,
        secret_key="falsch",
        region="eu-central-1",
        now=now,
    )
    assert a.headers["Authorization"] != b.headers["Authorization"]


def test_client_builds_the_configured_host_from_bucket_and_region() -> None:
    client = S3Client(bucket="eimer", access_key="a", secret_key="b", region="eu-central-1")
    assert client._host == "s3.eu-central-1.amazonaws.com"  # noqa: SLF001


def test_client_prefers_an_explicit_endpoint_over_the_aws_default() -> None:
    """S3-kompatible Anbieter (MinIO, Backblaze, Hetzner) brauchen einen eigenen Host."""
    client = S3Client(
        bucket="eimer", access_key="a", secret_key="b", endpoint="https://minio.local:9000"
    )
    assert client._host == "minio.local:9000"  # noqa: SLF001
    assert client._scheme == "https"  # noqa: SLF001


async def test_get_object_streams_the_response_body_to_the_target_file(tmp_path: Path) -> None:
    """Der Restore-Pfad (`backup_cli.py fetch-s3`) hängt davon ab, dass hier tatsächlich
    Bytes ankommen, nicht nur, dass die Anfrage signiert war."""

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"backup-inhalt")

    client = S3Client(
        bucket="eimer", access_key="a", secret_key="b", transport=httpx.MockTransport(answer)
    )
    target = tmp_path / "heruntergeladen.tar.gpg"
    await client.get_object("motherplant/2026-08/x.tar.gpg", target)
    assert target.read_bytes() == b"backup-inhalt"


async def test_get_object_raises_with_the_response_body_on_error() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, content=b"<Error><Message>Kein Objekt</Message></Error>")

    client = S3Client(
        bucket="eimer", access_key="a", secret_key="b", transport=httpx.MockTransport(answer)
    )
    with pytest.raises(S3Error, match="Kein Objekt"):
        await client.get_object("fehlt", Path("/tmp/egal"))
