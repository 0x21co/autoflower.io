"""Entferntes Backup-Ziel: Konfiguration, Verschlüsselungspflicht, Kostenobergrenze
(WP-037c2)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from core.backup_remote import S3ConfigError, S3Target, upload_if_configured

LIST_XML_NAMESPACE = "http://s3.amazonaws.com/doc/2006-03-01/"


def _list_response(entries: list[tuple[str, int]]) -> str:
    contents = "".join(
        f"<Contents><Key>{key}</Key><Size>{size}</Size>"
        f"<LastModified>2026-08-01T00:00:00.000Z</LastModified></Contents>"
        for key, size in entries
    )
    return (
        f'<?xml version="1.0"?><ListBucketResult xmlns="{LIST_XML_NAMESPACE}">'
        f"{contents}</ListBucketResult>"
    )


def _settings(**overrides: object) -> SimpleNamespace:
    base: dict[str, object] = {
        "backup_s3_bucket": None,
        "backup_s3_endpoint": None,
        "backup_s3_region": "eu-central-1",
        "backup_s3_access_key": None,
        "backup_s3_secret_key": None,
        "backup_s3_prefix": "motherplant",
        "backup_s3_max_monthly_gb": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


# ── Konfiguration ─────────────────────────────────────────────────────────────


def test_no_bucket_means_no_target() -> None:
    assert S3Target.from_settings(_settings()) is None


def test_a_bucket_without_credentials_or_cap_is_refused() -> None:
    with pytest.raises(S3ConfigError) as excinfo:
        S3Target.from_settings(_settings(backup_s3_bucket="eimer"))
    detail = str(excinfo.value)
    assert "ACCESS_KEY" in detail
    assert "SECRET_KEY" in detail
    assert "MAX_MONTHLY_GB" in detail


def test_a_bucket_with_credentials_but_no_cap_is_still_refused() -> None:
    with pytest.raises(S3ConfigError) as excinfo:
        S3Target.from_settings(
            _settings(backup_s3_bucket="eimer", backup_s3_access_key="a", backup_s3_secret_key="b")
        )
    assert "MAX_MONTHLY_GB" in str(excinfo.value)


def test_a_fully_configured_bucket_is_accepted() -> None:
    target = S3Target.from_settings(
        _settings(
            backup_s3_bucket="eimer",
            backup_s3_access_key="a",
            backup_s3_secret_key="b",
            backup_s3_max_monthly_gb=5.0,
        )
    )
    assert target is not None
    assert target.bucket == "eimer"
    assert target.max_monthly_bytes == 5 * 1024**3


# ── Upload ────────────────────────────────────────────────────────────────────


def _target(
    *, transport: httpx.AsyncBaseTransport | None, max_monthly_gb: float = 10.0
) -> S3Target:
    result = S3Target.from_settings(
        _settings(
            backup_s3_bucket="eimer",
            backup_s3_access_key="a",
            backup_s3_secret_key="b",
            backup_s3_max_monthly_gb=max_monthly_gb,
        )
    )
    assert result is not None
    return S3Target(
        bucket=result.bucket,
        region=result.region,
        endpoint=result.endpoint,
        access_key=result.access_key,
        secret_key=result.secret_key,
        prefix=result.prefix,
        max_monthly_bytes=result.max_monthly_bytes,
        transport=transport,
    )


async def test_no_target_configured_returns_none(tmp_path: Path) -> None:
    backup = tmp_path / "backup.tar.gpg"
    backup.write_bytes(b"verschluesselt")
    assert (
        await upload_if_configured(backup, encrypted=True, target=None, now=datetime.now()) is None
    )


async def test_an_unencrypted_backup_is_never_uploaded(tmp_path: Path) -> None:
    """Kein Netzwerkaufruf noetig, um das zu pruefen — die Weigerung kommt vor jedem
    Kontakt zum S3-Ziel."""
    backup = tmp_path / "backup"
    backup.mkdir()
    (backup / "manifest.json").write_text("{}")

    def fail(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Es haette gar keine Anfrage an S3 geben duerfen")

    target = _target(transport=httpx.MockTransport(fail))
    outcome = await upload_if_configured(backup, encrypted=False, target=target, now=datetime.now())
    assert outcome is not None
    assert not outcome.uploaded
    assert "unverschlüsselt" in outcome.detail


async def test_a_small_encrypted_backup_is_uploaded(tmp_path: Path) -> None:
    archive = tmp_path / "20260828.tar.gpg"
    archive.write_bytes(b"x" * 1000)

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, text=_list_response([]))
        assert request.method == "PUT"
        return httpx.Response(200)

    target = _target(transport=httpx.MockTransport(answer))
    outcome = await upload_if_configured(
        archive, encrypted=True, target=target, now=datetime(2026, 8, 28)
    )
    assert outcome is not None
    assert outcome.uploaded
    assert "s3://eimer/motherplant/2026-08/20260828.tar.gpg" in outcome.detail


async def test_the_monthly_cap_skips_the_upload_without_deleting_the_local_backup(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "20260828.tar.gpg"
    # **Zwei Gigabyte als Loch, nicht als Inhalt.** `write_bytes(b"x" * 2 GB)` legte den
    # Puffer im Arbeitsspeicher an und holte auf einer 4-GB-Maschine zuverlaessig den
    # OOM-Killer -- der Test starb mit exit=137, ohne Meldung und ohne Fehlschlag, und sah
    # damit wie ein Maschinenproblem aus. Gebraucht wird nur die Groesse: `upload_if_configured`
    # liest `stat().st_size` und bricht an der Obergrenze ab, bevor die Datei geoeffnet wird.
    with archive.open("wb") as f:
        f.truncate(2 * 1024**3)

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET", "ein PUT haette die Obergrenze verletzt"
        # Schon 9 GB in diesem Monat hochgeladen; die Obergrenze ist 10 GB.
        return httpx.Response(
            200, text=_list_response([("motherplant/2026-08/alt.tar.gpg", 9 * 1024**3)])
        )

    target = _target(transport=httpx.MockTransport(answer), max_monthly_gb=10.0)
    outcome = await upload_if_configured(
        archive, encrypted=True, target=target, now=datetime(2026, 8, 28)
    )
    assert outcome is not None
    assert not outcome.uploaded
    assert "Monatsobergrenze" in outcome.detail
    assert archive.exists()  # lokal bleibt es unangetastet


async def test_a_listing_failure_skips_the_upload_instead_of_raising(tmp_path: Path) -> None:
    archive = tmp_path / "20260828.tar.gpg"
    archive.write_bytes(b"x" * 100)

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="<Error><Message>Zugriff verweigert</Message></Error>")

    target = _target(transport=httpx.MockTransport(answer))
    outcome = await upload_if_configured(
        archive, encrypted=True, target=target, now=datetime(2026, 8, 28)
    )
    assert outcome is not None
    assert not outcome.uploaded
    assert "Auflistung" in outcome.detail
