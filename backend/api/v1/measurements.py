"""Messwert-Endpunkte (Spec §44, §24)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, Request, status

from api.deps import ContextDep, IngestDep, MeasurementsDep, SessionDep
from api.node_auth import NodeDep
from devices.node_registry import mark_node_seen
from grow.models import Grow
from sensors.schemas import (
    CurrentValue,
    IngestResult,
    MeasurementBatch,
    Series,
    TimeRange,
)

router = APIRouter(prefix="/measurements", tags=["measurements"])


@router.post(
    "",
    response_model=IngestResult,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Messwerte entgegennehmen",
)
async def ingest(
    batch: MeasurementBatch,
    request: Request,
    service: IngestDep,
    node: NodeDep,
    context: ContextDep,
    session: SessionDep,
) -> IngestResult:
    """Nimmt einen Stapel Messwerte an.

    Antwortet mit 202 und einer Bilanz statt mit einem Fehler, wenn einzelne Werte
    abgelehnt wurden: ein Node soll wegen eines falsch konfigurierten Kanals nicht
    seinen ganzen Stapel verlieren. Welche Werte abgelehnt wurden und warum, steht in
    `rejections`.

    **Zugang** (ADR-0008): ein mitgeschicktes `X-Node-Token` wird immer geprüft; ob
    eines verlangt wird, entscheidet `MOTHERPLANT_REQUIRE_NODE_TOKEN`. Ein falsches Token
    ergibt 401, auch wenn keines verlangt ist — das ist der Unterschied zwischen
    „ungeschützt" und „stillschweigend ungeschützt".

    **Menge** (WP-183b): mehr als `MOTHERPLANT_INGEST_MAX_PER_MINUTE` Werte je Minute und
    Node ergeben 429. **Die Begrenzung steht hinter der Tokenprüfung**, und das ist keine
    Reihenfolge aus Bequemlichkeit: gezählt wird je Node, und wer der Node ist, weiss
    erst `require_node`. Ein Zähler vor der Prüfung liesse sich durch ein beliebiges
    falsches Token umgehen.
    """
    context.ingest_throttle.check(node, len(batch.measurements))
    # **Die authentifizierte Node geht mit** (S2, dem Review vom 2026-09-08).
    #
    # Bis zum Review bekam der Dienst nur die Messwerte. Der Endpunkt prüfte das Token,
    # gab die Identität aber nicht weiter — und der Dienst löste den Sensor aus dem
    # Rumpf auf. Ein gültiges Token von Node A schrieb damit für die Sensoren von Node B
    # derselben Anlage (§16). `None` heisst weiterhin „ohne Token eingespeist"; dann gibt
    # es keine Identität, an die etwas gebunden werden könnte (ADR-0008).
    ergebnis = await service.ingest(batch.measurements, node_id=node)

    # **Wer liefert, ist online.** Ueber MQTT schreibt der `status`-Pfad den Zeitstempel
    # fort; der HTTPS-Weg (ADR-0026) hat kein solches Topic. Ohne diese Zeile stand ein Node
    # auf OFFLINE, waehrend er alle zehn Sekunden Werte schickte — eine Ueberwachung, die
    # das meldet, ist wertlos (2026-09-06 an echter Hardware gefunden).
    #
    # **Nur mit Token.** Ohne ihn ist nicht bekannt, *wer* geliefert hat; einen Node aus dem
    # Inhalt der Werte zu erraten waere eine zweite, schwaechere Identitaet neben ADR-0008.
    if node is not None:
        await mark_node_seen(
            session,
            node_id=node,
            jetzt=context.clock.now(),
            ip_address=_absender(request),
        )
        await session.commit()
    return ergebnis


def _absender(request: Request) -> str | None:
    """Die Adresse des Nodes — nur zur Anzeige, nie als Berechtigung.

    **`X-Real-IP` ist hier vertrauenswuerdig und `X-Forwarded-For` nicht.** Unser eigenes
    nginx setzt den ersten Kopf mit `proxy_set_header X-Real-IP $remote_addr` und
    **ueberschreibt** damit, was ein Client mitschickt (`docker/proxy/site-host.conf.template`).
    `X-Forwarded-For` wird dagegen angehaengt, ein Client kann ihn also vorbelegen. Ohne
    Proxy — der lokale Hub — bleibt die Verbindungsadresse.
    """
    echt = request.headers.get("X-Real-IP")
    if echt:
        return echt[:45]
    return request.client.host[:45] if request.client is not None else None


@router.get("/series", response_model=Series, summary="Verdichtete Zeitreihe")
async def series(
    repository: MeasurementsDep,
    session: SessionDep,
    sensor_id: str | None = Query(default=None),
    grow_id: str | None = Query(default=None),
    sensor_type_id: str | None = Query(default=None),
    zone_id: str | None = Query(default=None),
    time_range: TimeRange = Query(default=TimeRange.DAY, alias="range"),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    min_quality: float = Query(default=0.0, ge=0.0, le=1.0),
) -> Series:
    """Zeitreihe eines Sensors oder einer Messgröße.

    Entweder `sensor_id` oder `grow_id` + `sensor_type_id` angeben. Die
    Verdichtungsstufe wählt der Server anhand des Zeitraums; welche Quelle benutzt
    wurde, steht im Feld `source`.
    """
    if sensor_id is None and not (grow_id and sensor_type_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="entweder sensor_id oder grow_id und sensor_type_id angeben",
        )

    grow_started_at: datetime | None = None
    if time_range is TimeRange.ENTIRE_GROW and grow_id:
        grow = await session.get(Grow, grow_id)
        if grow is not None:
            grow_started_at = datetime.combine(grow.started_at, datetime.min.time())

    window_start, window_end = repository.resolve_window(time_range, grow_started_at, end)
    if start is not None:
        window_start = start
    if end is not None:
        window_end = end

    if sensor_id is not None:
        try:
            return await repository.series(
                sensor_id=sensor_id,
                start=window_start,
                end=window_end,
                time_range=time_range,
                min_quality=min_quality,
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Sensor unbekannt"
            ) from exc

    assert grow_id is not None and sensor_type_id is not None  # durch die Prüfung oben
    return await repository.series_by_type(
        grow_id=grow_id,
        sensor_type_id=sensor_type_id,
        zone_id=zone_id,
        start=window_start,
        end=window_end,
        time_range=time_range,
        min_quality=min_quality,
    )


@router.get(
    "/current",
    response_model=list[CurrentValue],
    summary="Aktuelle Werte eines Grows",
)
async def current(grow_id: str, repository: MeasurementsDep) -> list[CurrentValue]:
    """Letzte Werte aller aktiven Sensoren, mit Alter und Stale-Kennzeichen.

    Grundlage des Dashboards (Spec §23). `stale` zeigt an, dass ein Wert zu alt für
    eine Regelentscheidung ist (Spec §35).
    """
    return await repository.current_values(grow_id)
