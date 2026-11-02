"""Ein schlanker S3-Client für entfernte Backup-Ziele (Spec §65, WP-037c2).

**Kein `boto3`.** Gemessen: `boto3` + `botocore` kosten zusammen rund 32 MB im Image — mehr
als reportlab (8,7 MB, WP-036c), aber die AWS-Signaturversion 4 ist ein klar dokumentierter,
überschaubarer Algorithmus, und `httpx` ist ohnehin schon da. Ein Ziel, das die meisten
Installationen nie benutzen (Local First, ADR-0001 — Cloud ist seit F-005 erlaubt, nie
Voraussetzung), rechtfertigt keine 32-MB-Abhängigkeit für drei HTTP-Methoden.

Implementiert ist nur, was ein Backup-Ziel braucht: ein Objekt hochladen (`put_object`,
gestreamt von der Platte — ein 4-GB-Backup darf nicht vollständig in den Speicher passen
müssen), ein Objekt herunterladen (`get_object`, für den Restore-Pfad) und Objekte unter
einem Präfix auflisten (`list_objects`, für die monatliche Kostenobergrenze). Kein
Multipart-Upload, keine Bucket-Verwaltung, kein IAM — das sind eigene, hier nicht gebrauchte
Fähigkeiten.

Funktioniert gegen AWS S3 **und** S3-kompatible Anbieter (MinIO, Backblaze B2, Hetzner
Object Storage) über `endpoint_url` — dieselbe Signaturversion, nur eine andere Host-Angabe.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

import httpx

_ALGORITHM = "AWS4-HMAC-SHA256"
_EMPTY_PAYLOAD_HASH = hashlib.sha256(b"").hexdigest()


@dataclass(frozen=True, slots=True)
class S3Object:
    key: str
    size_bytes: int
    last_modified: str


class S3Error(RuntimeError):
    """Ein S3-Aufruf ist fehlgeschlagen — mit dem Antworttext, nicht nur dem Statuscode.

    S3-Fehlerantworten sind XML mit einem lesbaren `<Message>` — wer nur „403" sieht, weiss
    nicht, ob der Schlüssel falsch ist, die Signatur, oder die Region.
    """


def _uri_encode(value: str, *, safe_slash: bool) -> str:
    """AWS verlangt eine eigene Prozent-Kodierung: `~` bleibt unkodiert, `/` je nach
    Kontext (Pfad ja, Query-Werte nein) — `urllib.parse.quote`s Vorgabe weicht davon ab."""
    safe = "~/" if safe_slash else "~"
    return quote(value, safe=safe)


def _canonical_query(params: dict[str, str]) -> str:
    items = sorted(
        (_uri_encode(k, safe_slash=False), _uri_encode(v, safe_slash=False))
        for k, v in params.items()
    )
    return "&".join(f"{k}={v}" for k, v in items)


def _sign(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret_key: str, date_stamp: str, region: str, service: str) -> bytes:
    k_date = _sign(f"AWS4{secret_key}".encode(), date_stamp)
    k_region = _sign(k_date, region)
    k_service = _sign(k_region, service)
    return _sign(k_service, "aws4_request")


@dataclass(frozen=True, slots=True)
class SignedRequest:
    method: str
    url: str
    headers: dict[str, str]


def sign_request(
    *,
    method: str,
    host: str,
    path: str,
    query: dict[str, str] | None,
    headers: dict[str, str],
    payload_hash: str,
    access_key: str,
    secret_key: str,
    region: str,
    now: datetime,
    scheme: str = "https",
) -> SignedRequest:
    """Signiert eine Anfrage nach AWS Signature Version 4.

    Reine Funktion — kein Netzwerk, kein Zustand — genau darum ist sie unabhängig von
    `put_object`/`get_object` testbar: die Signatur lässt sich gegen die von AWS
    veröffentlichten Beispielwerte prüfen (`tests/test_s3_signing.py`), ohne einen Server zu
    brauchen.
    """
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")

    # Header-Namen **muessen** klein geschrieben in die kanonische Form — ein Aufrufer, der
    # "Content-Length" statt "content-length" uebergibt (der ueblichere Schreibstil in HTTP),
    # wuerde sonst eine Signatur erzeugen, die S3 als falsch zurueckweist.
    all_headers = {
        **{name.lower(): value for name, value in headers.items()},
        "host": host,
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_hash,
    }
    sorted_header_names = sorted(all_headers)
    canonical_headers = "".join(
        f"{name}:{all_headers[name].strip()}\n" for name in sorted_header_names
    )
    signed_headers = ";".join(sorted_header_names)

    canonical_uri = _uri_encode(path, safe_slash=True) or "/"
    canonical_query = _canonical_query(query or {})

    canonical_request = "\n".join(
        [method, canonical_uri, canonical_query, canonical_headers, signed_headers, payload_hash]
    )

    credential_scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = "\n".join(
        [
            _ALGORITHM,
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode()).hexdigest(),
        ]
    )

    signature = _sign(_signing_key(secret_key, date_stamp, region, "s3"), string_to_sign).hex()

    authorization = (
        f"{_ALGORITHM} Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )

    final_headers = {
        **headers,
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_hash,
        "Authorization": authorization,
    }
    url = f"{scheme}://{host}{path}"
    if canonical_query:
        url += f"?{canonical_query}"
    return SignedRequest(method=method, url=url, headers=final_headers)


class S3Client:
    """Gebunden an ein Ziel (Bucket, Region, Zugangsdaten) — dieselbe Bauweise wie
    `ImageStore`: eine Klasse statt Modulzustand, damit Tests ein anderes Ziel einsetzen
    können, ohne die echte Konfiguration zu berühren."""

    def __init__(
        self,
        *,
        bucket: str,
        access_key: str,
        secret_key: str,
        region: str = "eu-central-1",
        endpoint: str | None = None,
        timeout_s: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._bucket = bucket
        self._access_key = access_key
        self._secret_key = secret_key
        self._region = region
        # Ohne eigenen Endpunkt: der AWS-Standardhost fuer die Region — das deckt AWS S3 ab.
        # Ein eigener Endpunkt (MinIO, Backblaze, Hetzner) ersetzt ihn vollstaendig.
        self._host = endpoint or f"s3.{region}.amazonaws.com"
        self._scheme = "https"
        if endpoint and endpoint.startswith("http://"):
            self._scheme = "http"
            self._host = endpoint.removeprefix("http://")
        elif endpoint and endpoint.startswith("https://"):
            self._host = endpoint.removeprefix("https://")
        self._timeout = timeout_s
        # Nur fuer Tests gesetzt (dieselbe Transport-Injektion wie bei den AI-Providern,
        # `ai/providers/*.py`) — im Betrieb ist das immer `None`, und httpx nimmt den
        # echten Netzwerk-Transport.
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout, transport=self._transport)

    async def put_object(self, key: str, path: Path) -> None:
        """Lädt eine Datei hoch — **gestreamt**, nicht vollständig im Speicher.

        Ein Backup kann mehrere Gigabyte gross sein (Bilder, ADR-0009); auf einer Box in
        Raspberry-Pi-Klasse wäre „erst ganz einlesen, dann senden" der Unterschied zwischen
        einem Backup und einem Absturz.
        """
        size = path.stat().st_size
        payload_hash = _sha256_file(path)
        now = datetime.now(UTC)
        signed = sign_request(
            method="PUT",
            host=self._host,
            path=f"/{self._bucket}/{key}",
            query=None,
            headers={"Content-Length": str(size)},
            payload_hash=payload_hash,
            access_key=self._access_key,
            secret_key=self._secret_key,
            region=self._region,
            now=now,
            scheme=self._scheme,
        )
        async with self._client() as client:
            response = await client.put(
                signed.url, headers=signed.headers, content=_iter_file(path)
            )
        if response.status_code >= 300:
            raise S3Error(
                f"S3-Upload fehlgeschlagen ({response.status_code}): {response.text[:500]}"
            )

    async def get_object(self, key: str, target: Path) -> None:
        """Lädt ein Objekt herunter — für den Restore-Pfad."""
        now = datetime.now(UTC)
        signed = sign_request(
            method="GET",
            host=self._host,
            path=f"/{self._bucket}/{key}",
            query=None,
            headers={},
            payload_hash=_EMPTY_PAYLOAD_HASH,
            access_key=self._access_key,
            secret_key=self._secret_key,
            region=self._region,
            now=now,
            scheme=self._scheme,
        )
        async with (
            self._client() as client,
            client.stream("GET", signed.url, headers=signed.headers) as response,
        ):
            if response.status_code >= 300:
                body = await response.aread()
                raise S3Error(
                    f"S3-Download fehlgeschlagen ({response.status_code}): {body[:500]!r}"
                )
            with target.open("wb") as handle:
                async for chunk in response.aiter_bytes():
                    handle.write(chunk)

    async def list_objects(self, prefix: str) -> list[S3Object]:
        """Objekte unter einem Präfix — für die monatliche Kostenobergrenze.

        Bewusst nach Präfix und nicht der ganze Bucket: mit `{prefix}/{YYYY-MM}/` als
        Schlüssel-Layout ist die Anfrage von vornherein auf einen Monat begrenzt, statt
        jeden Monat mehr Objekte über den ganzen Bucket zu paginieren.
        """
        now = datetime.now(UTC)
        query = {"list-type": "2", "prefix": prefix}
        signed = sign_request(
            method="GET",
            host=self._host,
            path=f"/{self._bucket}",
            query=query,
            headers={},
            payload_hash=_EMPTY_PAYLOAD_HASH,
            access_key=self._access_key,
            secret_key=self._secret_key,
            region=self._region,
            now=now,
            scheme=self._scheme,
        )
        async with self._client() as client:
            response = await client.get(signed.url, headers=signed.headers)
        if response.status_code >= 300:
            raise S3Error(
                f"S3-Auflistung fehlgeschlagen ({response.status_code}): {response.text[:500]}"
            )
        return _parse_list_objects(response.text)


async def _iter_file(path: Path) -> AsyncIterator[bytes]:
    """Liest eine Datei in Blöcken für einen gestreamten Upload.

    `httpx.AsyncClient` verlangt einen **asynchronen** Iterator als Inhalt — ein
    synchrones Dateiobjekt direkt zu übergeben scheitert erst zur Laufzeit
    (`RuntimeError: Attempted to send a sync request with an AsyncClient instance`), nicht
    beim Schreiben des Codes. Das Lesen selbst bleibt blockierendes Datei-I/O; für ein
    Backup, das ohnehin sequenziell hochgeladen wird, ist das kein Verlust gegenüber einem
    eigenen Thread dafür.
    """
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            yield chunk


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_list_objects(xml_text: str) -> list[S3Object]:
    """Zerlegt die `ListObjectsV2`-Antwort — mit `xml.etree`, nicht handgestrickt.

    Kein XML-Parser mit externen Entitäten (`defusedxml` wäre eine weitere Abhängigkeit für
    eine Antwort, die vom **eigenen konfigurierten** S3-Ziel kommt, nicht von einem
    unbekannten Absender) — `xml.etree.ElementTree` reicht und ist Standardbibliothek.
    """
    from xml.etree import ElementTree

    root = ElementTree.fromstring(xml_text)
    ns = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}
    objects = []
    for entry in root.findall("s3:Contents", ns):
        key = entry.findtext("s3:Key", default="", namespaces=ns)
        size = int(entry.findtext("s3:Size", default="0", namespaces=ns))
        modified = entry.findtext("s3:LastModified", default="", namespaces=ns)
        objects.append(S3Object(key=key, size_bytes=size, last_modified=modified))
    return objects
