"""Telemetrie-Ingest (Spec §14).

Der Weg eines Messwerts:

1. Sensor auflösen — über `sensor_id` oder über `node_id` + Typ
2. Einheit gegenreden — passt sie nicht, wird der Wert abgelehnt
3. Kalibrieren — `offset` und `scale` des Sensors (Spec §54)
4. Plausibilität prüfen — Werte außerhalb des Typ-Bereichs bekommen `quality = 0`
5. Gebündelt schreiben
6. Schnellzugriff aktualisieren (`Sensor.last_value`, `last_seen_at`)
7. Klimakennzahlen ableiten und mitschreiben (VPD und Verwandte, WP-114)
8. Events veröffentlichen

Zwei Entscheidungen, die bewusst so sind:

* **Unplausible Werte werden gespeichert, nicht verworfen.** Sie bekommen
  `quality = 0` und ein Event. Ein stiller Verlust würde später aussehen wie "der
  Sensor hat nichts geliefert" — die Unterscheidung zwischen defektem Sensor und
  fehlender Messung ist für die Analyse wichtig (Spec §29).
* **Falsche Einheit wird abgelehnt.** Ein in Fahrenheit gesendeter Wert als Celsius
  gespeichert ist schlimmer als ein fehlender Wert.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import Clock
from core.errors import TooManyError
from core.events import EventBus
from core.logging import get_logger
from sensors.events import ImplausibleValue, MeasurementRecorded, MeasurementsIngested
from sensors.metrics import DerivedMetricsEngine
from sensors.models import Measurement, Sensor
from sensors.schemas import IngestResult, MeasurementIn, RejectedMeasurement

log = get_logger(__name__)

WINDOW_S = 60.0
"""Die Länge des Fensters, über das gezählt wird. Eine Minute, und das ist keine Einstellung.

Die **Menge** ist eine (`MOTHERPLANT_INGEST_MAX_PER_MINUTE`); das Fenster ist die Einheit,
in der sie ausgedrückt ist. Zwei einstellbare Grössen, die miteinander verrechnet werden,
sind zusammen schwerer zu verstehen als eine.
"""

ZUKUNFT_TOLERANZ = timedelta(minutes=15)
"""Wie weit ein Zeitstempel in der Zukunft liegen darf, bevor er abgelehnt wird (S3).

Ein Node ohne NTP oder mit einer kurz falsch gehenden Uhr soll nicht an dieser Grenze
scheitern — 15 Minuten sind grosszügiger als jeder realistische Uhrenversatz und decken
trotzdem den Fall ab, um den es geht: ein Zeitstempel weit in der Zukunft hielte
`Sensor.last_seen_at` dauerhaft „frisch", ohne dass je wieder etwas ankäme.
"""

VERGANGENHEIT_GRENZE = timedelta(days=365)
"""Wie alt ein Zeitstempel höchstens sein darf (S3).

Dieselbe Grenze wie bei einer Bildaufnahme (`api/v1/ingest.py`) und aus demselben Grund:
sie trennt sicher das Nachholen nach einem Netzausfall — Tage, im Extremfall Wochen — von
einer Uhr, die nach einem Stromausfall ohne Batterie auf 1970 steht.
"""


class IngestThrottle:
    """Begrenzt, wie viele Messwerte ein Node je Minute einspeisen darf (WP-183b).

    **Warum das am offenen Internet nötig ist und im Heimnetz nicht auffällt:** ein Node
    im Sekundentakt ist normal, tausend sind es nicht. Jede angenommene Zeile ist ein
    Eintrag in einer Hypertable — der Schaden eines Ingest-Sturms ist nicht eine langsame
    Antwort, sondern eine volle Platte, und die trifft alle anderen Kunden auf derselben
    Maschine mit.

    **Gezählt werden Messwerte, nicht Anfragen.** Ein Stapel mit zehntausend Werten ist
    eine Anfrage. Wer Anfragen zählt, zählt die falsche Grösse.

    **Je Node, nicht je Adresse** — aus demselben Grund wie bei `LoginThrottle` und einem
    zweiten dazu: hinter einem Router haben alle Geräte dieselbe Adresse, und in einer
    öffentlichen Anlage ist das Node-Token ohnehin Pflicht (ADR-0025). Der Node ist damit
    die Grösse, die sich nicht beliebig variieren lässt.

    **Abweisen, nicht verzögern** — anders als `LoginThrottle`. Dort ist Warten richtig,
    weil eine langsame Antwort dem Angreifer nichts verrät. Hier ist es falsch: eine
    gehaltene Verbindung je überzähligem Stapel ist genau die Ressource, die der Sturm
    angreift. Ein Node bekommt 429 und liefert später nach — dafür puffert er (WP-186).

    **Die Prüfung läuft immer, die Menge ist einstellbar.** Dieselbe Haltung wie bei
    ADR-0008: derselbe Codepfad in der Simulation und im Ernstfall, der Unterschied ist
    eine Zahl. `0` schaltet ab — ausdrücklich, nicht als Nebenwirkung eines Betriebsmodus.

    **Im Speicher, nicht in der Datenbank**, wie `LoginThrottle`: es ist ein Prozess
    (ADR-0001). Ein Neustart vergisst die Zählung, und das ist hier sogar erwünscht — nach
    einem Neustart darf ein Node nachliefern.
    """

    def __init__(
        self,
        clock: Clock,
        max_per_minute: int,
        *,
        einheit: str = "Messwerte",
        variable: str = "MOTHERPLANT_INGEST_MAX_PER_MINUTE",
    ) -> None:
        """`einheit` und `variable` stehen nur in der Fehlermeldung (WP-216).

        **Der Bildpfad zählt Bilder, nicht Messwerte** — und ein Node, der „zu viele
        Messwerte" liest, während er ein einzelnes Foto geschickt hat, sucht am falschen
        Ende. Die Zählung selbst ist dieselbe; eine zweite Fassung davon wäre eine zweite
        Stelle, an der ein Zeitfenster falsch sein kann.
        """
        self._clock = clock
        self._max = max_per_minute
        self._einheit = einheit
        self._variable = variable
        self._counts: dict[str, tuple[float, int]] = {}

    @property
    def enabled(self) -> bool:
        return self._max > 0

    def check(self, key: str | None, count: int) -> None:
        """Bucht `count` Messwerte auf `key` — oder wirft `TooManyError`.

        `key is None` heisst: ohne Token eingespeist. Das ist nur ohne
        `require_node_token` möglich und damit nie in einer öffentlichen Anlage
        (ADR-0025). Alle namenlosen Einspeisungen teilen sich darum **einen** Zähler: sie
        sind nicht auseinanderzuhalten, und ein gemeinsamer Zähler ist ehrlicher als gar
        keiner.

        **Ein Stapel, der für sich schon zu gross ist, wird ganz abgewiesen** und nicht
        teilweise angenommen. Eine halbe Annahme wäre eine Bilanz, die der Node nicht
        erwartet — `IngestResult` unterscheidet angenommen und abgelehnt je Wert, nicht
        „die ersten n".
        """
        if not self.enabled or count <= 0:
            return
        name = key or "(ohne Token)"
        now = self._clock.monotonic()
        start, used = self._counts.get(name, (now, 0))
        if now - start >= WINDOW_S:
            start, used = now, 0
        if used + count > self._max:
            log.warning(
                "Ingest abgewiesen",
                extra={"node": name, "angefragt": count, "im_fenster": used, "grenze": self._max},
            )
            raise TooManyError(
                f"Zu viele {self._einheit}: {self._max} je Minute und Node sind das "
                f"Höchste ({self._variable}). In diesem Fenster stehen bereits "
                f"{used}, angefragt sind {count}. Später erneut senden."
            )
        self._counts[name] = (start, used + count)


@dataclass(frozen=True, slots=True)
class _Resolved:
    """Ein eingehender Wert nach Auflösung und Kalibrierung."""

    index: int
    sensor: Sensor
    value: float
    quality: float
    implausible: bool


class IngestService:
    """Nimmt Messwerte an und schreibt sie in die Zeitreihe."""

    def __init__(self, session: AsyncSession, clock: Clock, events: EventBus) -> None:
        self._session = session
        self._clock = clock
        self._events = events

    async def ingest(
        self, measurements: Sequence[MeasurementIn], *, node_id: str | None = None
    ) -> IngestResult:
        """Nimmt einen Stapel an. `node_id` ist die **authentifizierte** Node.

        **Ohne sie wird nichts gebunden, und das ist Absicht** (ADR-0008): eine
        namenlose Einspeisung im Heimnetz ist erlaubt, und die vertrauten internen
        Aufrufer haben ihre Identitätsprüfung anderswo — die Simulation ist der Hub
        selbst, und die MQTT-Brücke löst den Sensor aus einem Topic auf, das der Broker
        bereits je Node begrenzt (WP-213). Wer eine Identität hat, muss sie hier
        hereingeben; sonst prüft niemand, ob das Ziel ihm gehört (S2).
        """
        if not measurements:
            return IngestResult(accepted=0, rejected=0, flagged=0)

        sensors = await self._load_sensors(measurements, node_id=node_id)
        resolved: list[_Resolved] = []
        rejections: list[RejectedMeasurement] = []
        now = self._clock.now()

        for index, incoming in enumerate(measurements):
            outcome = self._resolve(index, incoming, sensors, node_id=node_id, now=now)
            if isinstance(outcome, RejectedMeasurement):
                rejections.append(outcome)
            else:
                resolved.append(outcome)

        written: list[tuple[_Resolved, dict[str, Any]]] = (
            await self._write(resolved, measurements) if resolved else []
        )

        result = IngestResult(
            accepted=len(resolved),
            rejected=len(rejections),
            flagged=sum(1 for item, _ in written if item.implausible),
            deduplicated=len(resolved) - len(written),
            rejections=rejections,
        )

        if rejections:
            log.warning(
                "Messwerte abgelehnt",
                extra={"rejected": len(rejections), "first_reason": rejections[0].reason},
            )

        await self._events.publish(
            MeasurementsIngested(
                occurred_at=self._clock.now(),
                accepted=result.accepted,
                rejected=result.rejected,
                flagged=result.flagged,
            )
        )
        return result

    # ── Auflösung ──────────────────────────────────────────────────────────────

    async def _load_sensors(
        self, measurements: Sequence[MeasurementIn], *, node_id: str | None = None
    ) -> dict[str, Sensor]:
        """Lädt alle betroffenen Sensoren in einer Abfrage.

        Schlüssel sind sowohl die ID als auch `node_id/type`, damit die Auflösung pro
        Messwert ohne weitere Abfrage funktioniert.

        **Mit authentifizierter Node wird nur deren Zweig geladen** (S2). Das ist nicht
        nur eine Menge weniger: was gar nicht geladen wird, kann in `_resolve` auch nicht
        versehentlich getroffen werden. Die Prüfung dort bleibt trotzdem stehen — eine
        Grenze, die nur an einer Stelle hängt, ist eine Grenze auf Zeit.
        """
        ids = {m.sensor_id for m in measurements if m.sensor_id}
        if node_id is not None:
            node_keys = {(node_id, m.type) for m in measurements if m.type}
        else:
            node_keys = {(m.node_id, m.type) for m in measurements if m.node_id and m.type}

        lookup: dict[str, Sensor] = {}
        if ids:
            rows = await self._session.scalars(select(Sensor).where(Sensor.id.in_(ids)))
            for sensor in rows:
                lookup[sensor.id] = sensor
        if node_keys:
            nodes = {node for node, _ in node_keys}
            types = {type_id for _, type_id in node_keys}
            rows = await self._session.scalars(
                select(Sensor).where(Sensor.node_id.in_(nodes), Sensor.sensor_type_id.in_(types))
            )
            for sensor in rows:
                lookup[f"{sensor.node_id}/{sensor.sensor_type_id}"] = sensor
                lookup[sensor.id] = sensor
        return lookup

    def _resolve(
        self,
        index: int,
        incoming: MeasurementIn,
        sensors: dict[str, Sensor],
        *,
        node_id: str | None = None,
        now: datetime,
    ) -> _Resolved | RejectedMeasurement:
        # **Nicht-endliche Werte werden gemeldet, nicht gespeichert** (S3).
        #
        # `NaN` besteht jeden Bereichsvergleich, weil `NaN < x` und `NaN > x` beide
        # `false` ergeben — `_is_implausible` hätte den Wert als plausibel durchgelassen
        # und ihn als `Sensor.last_value` in jede Folgeberechnung getragen (VPD, Alerts,
        # Dashboard). `Infinity` besteht denselben Vergleich in die andere Richtung.
        if not math.isfinite(incoming.value):
            return RejectedMeasurement(
                index=index, reason="non_finite_value", detail=str(incoming.value)
            )

        # **Ein Zeitstempel ist eine Behauptung des Absenders** (S3), dieselbe
        # Überlegung wie bei `captured_at` einer Bildaufnahme. Ohne Zone gilt UTC — ein
        # naiver Zeitstempel als Ortszeit der Cloud zu lesen hiesse, dass derselbe
        # Messwert je nach Standort des Servers zu einer anderen Stunde in der Zeitreihe
        # steht.
        if incoming.timestamp is not None:
            moment = (
                incoming.timestamp
                if incoming.timestamp.tzinfo is not None
                else incoming.timestamp.replace(tzinfo=UTC)
            )
            if moment > now + ZUKUNFT_TOLERANZ:
                return RejectedMeasurement(
                    index=index, reason="timestamp_in_future", detail=moment.isoformat()
                )
            if moment < now - VERGANGENHEIT_GRENZE:
                return RejectedMeasurement(
                    index=index, reason="timestamp_too_old", detail=moment.isoformat()
                )

        # **Die Identität aus dem Token schlägt jede Angabe im Rumpf** (S2).
        #
        # `incoming.node_id` ist eine Behauptung des Absenders: bis zum Review hat sie
        # den Sensor aufgelöst, und ein gültiges Token von Node A schrieb damit für die
        # Sensoren von Node B derselben Anlage. Nachgewiesen am 2026-09-08 — der Wert
        # stand danach in der Zeitreihe des fremden Sensors und wirkte auf Dashboard,
        # Kennzahlen, Alarme und die lokale Automation (§16).
        #
        # Die Prüfung steht **vor** der Auflösung und nicht danach: wer eine fremde Node
        # nennt, bekommt keine Auskunft darüber, ob es dort einen Sensor dieses Typs gibt.
        if node_id is not None and incoming.node_id is not None and incoming.node_id != node_id:
            return RejectedMeasurement(index=index, reason="foreign_node", detail=incoming.node_id)

        key = incoming.sensor_id or f"{node_id or incoming.node_id}/{incoming.type}"
        sensor = sensors.get(key)
        if sensor is None:
            return RejectedMeasurement(index=index, reason="unknown_sensor", detail=key)

        # **Auch ein Sensor ohne Node ist ein fremder Sensor.** Er hängt am Hub und
        # gehört keinem Gerät — also auch nicht diesem.
        if node_id is not None and sensor.node_id != node_id:
            return RejectedMeasurement(index=index, reason="foreign_sensor", detail=sensor.id)

        if not sensor.enabled:
            return RejectedMeasurement(index=index, reason="sensor_disabled", detail=sensor.id)

        sensor_type = sensor.sensor_type
        if incoming.unit is not None and incoming.unit != sensor_type.unit:
            return RejectedMeasurement(
                index=index,
                reason="unit_mismatch",
                detail=f"erwartet {sensor_type.unit}, erhalten {incoming.unit}",
            )

        value = sensor.calibrate(incoming.value)
        implausible = self._is_implausible(value, sensor_type.min_value, sensor_type.max_value)
        return _Resolved(
            index=index,
            sensor=sensor,
            value=value,
            quality=0.0 if implausible else incoming.quality,
            implausible=implausible,
        )

    @staticmethod
    def _is_implausible(value: float, low: float | None, high: float | None) -> bool:
        return (low is not None and value < low) or (high is not None and value > high)

    # ── Schreiben ──────────────────────────────────────────────────────────────

    async def _write(
        self, resolved: Sequence[_Resolved], measurements: Sequence[MeasurementIn]
    ) -> list[tuple[_Resolved, dict[str, Any]]]:
        """Schreibt den Stapel und gibt zurück, was tatsächlich gespeichert wurde."""
        now = self._clock.now()

        # Innerhalb des Stapels nach (Zeit, Sensor) deduplizieren. PostgreSQL kann mit
        # ON CONFLICT DO UPDATE dieselbe Zeile nicht zweimal in einem Befehl ändern —
        # zwei Werte desselben Sensors ohne Zeitstempel landen aber genau dort. Der
        # spätere Eintrag im Stapel gewinnt.
        by_key: dict[tuple[datetime, str], tuple[_Resolved, dict[str, Any]]] = {}
        for item in resolved:
            measured_at = measurements[item.index].timestamp or now
            row: dict[str, Any] = {
                "time": measured_at,
                "sensor_id": item.sensor.id,
                "grow_id": item.sensor.grow_id,
                "zone_id": item.sensor.zone_id,
                "sensor_type_id": item.sensor.sensor_type_id,
                "value": item.value,
                "unit": item.sensor.sensor_type.unit,
                "quality": item.quality,
            }
            by_key[(measured_at, item.sensor.id)] = (item, row)

        written = list(by_key.values())

        # ON CONFLICT: derselbe Zeitstempel kann durch einen erneut gesendeten Stapel
        # noch einmal ankommen (MQTT liefert at-least-once). Der neuere Wert gewinnt.
        statement = pg_insert(Measurement).values([row for _, row in written])
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=["time", "sensor_id"],
                set_={
                    "value": statement.excluded.value,
                    "quality": statement.excluded.quality,
                },
            )
        )

        await self._update_last_values(written)
        await self._session.flush()
        await self._derive_climate(written)
        await self._publish(written)
        return written

    async def _derive_climate(self, written: Sequence[tuple[_Resolved, dict[str, Any]]]) -> None:
        """Leitet VPD und Verwandte ab und schreibt sie in die Zeitreihe (WP-114).

        **Hier und nicht in einem eigenen Takt.** Ein Rechenlauf alle dreissig Sekunden
        wuerde Punkte erzeugen, die zwischen den Messungen liegen — im Diagramm waeren
        die VPD-Kurve und die Temperaturkurve, aus der sie stammt, sichtbar
        gegeneinander verschoben. Hier bekommt jeder abgeleitete Wert den Zeitstempel
        **seiner** Messung und liegt deckungsgleich.

        **Warum ueberhaupt speichern und nicht beim Abruf rechnen?** Weil VPD nichtlinear
        ist: der Saettigungsdampfdruck folgt einer Exponentialkurve, also ist
        `VPD(mittel(T), mittel(RH))` nicht `mittel(VPD(T, RH))`. Wer beim Abruf rechnet,
        rechnet auf bereits verdichteten Stundenmittelwerten und bekommt einen
        systematisch falschen Wert — am staerksten genau dann, wenn im Zeitfenster etwas
        passiert ist. Also immer dann, wenn jemand hinsieht. Vorberechnen heisst: auf
        Rohaufloesung rechnen, danach verdichten. Das ist die Reihenfolge, in der das
        System es mit Messwerten laengst tut.

        **Ein Fehler hier darf den Ingest nicht kippen.** Der Messwert ist schon
        geschrieben und ist das Wertvollere; eine fehlende Kennzahl laesst sich
        nachrechnen (`POST /metrics/recompute`), ein verlorener Messwert nie.
        """
        # Juengster Messzeitpunkt je Grow: aus ihm stammen die `last_value`, auf denen
        # gerechnet wird, also traegt die Kennzahl denselben Stempel.
        neueste: dict[str, datetime] = {}
        for item, row in written:
            grow_id = item.sensor.grow_id
            if not grow_id:
                # Ein Sensor ohne Grow gehoert zu keiner Anlage — es gibt nichts, wofuer
                # eine Kennzahl gelten wuerde.
                continue
            measured_at: datetime = row["time"]
            if grow_id not in neueste or measured_at > neueste[grow_id]:
                neueste[grow_id] = measured_at

        engine = DerivedMetricsEngine(session=self._session, clock=self._clock)
        for grow_id, measured_at in neueste.items():
            try:
                values = await engine.compute_climate_now(grow_id)
                if values:
                    await engine.store(grow_id, values, at=measured_at)
            except Exception as error:
                log.exception(
                    "Klimakennzahlen konnten nicht abgeleitet werden",
                    extra={"grow": grow_id, "error": str(error)},
                )

    async def _update_last_values(
        self, written: Sequence[tuple[_Resolved, dict[str, Any]]]
    ) -> None:
        """Hält `Sensor.last_value` und `last_seen_at` aktuell — **monoton** (S3).

        Bei mehreren Werten desselben Sensors im Stapel gewinnt zuerst der **jüngste**,
        nicht der letzte in der Liste — Nodes senden nicht garantiert sortiert.

        **Und danach gewinnt nie ein älterer Zeitpunkt als der bereits gespeicherte.**
        Ohne diese Prüfung dreht ein nachträglich ankommender Batch — ein wiederholter
        MQTT-Stapel, ein Node, der nach einem Aussetzer seine Warteschlange nachliefert —
        den aktuellen Zustand zurück: `last_seen_at` sprang auf einen älteren Zeitpunkt
        und `last_value` mit ihm, obwohl inzwischen ein neuerer Wert vorlag. Nachgewiesen
        am 2026-09-08.

        **Als `UPDATE … WHERE` und nicht als Python-Vergleich am geladenen Objekt.** Zwei
        gleichzeitige Ingest-Aufrufe für denselben Sensor laden beide denselben Stand;
        ein Vergleich im Speicher sähe in beiden den alten Wert und beide hielten sich
        für berechtigt zu schreiben. Die Datenbank entscheidet mit derselben Bedingung,
        mit der sie auch schreibt — das ist race-sicher, ein Vergleich davor wäre es nicht.
        """
        newest: dict[str, tuple[datetime, float, Sensor]] = {}
        for item, row in written:
            measured_at: datetime = row["time"]
            current = newest.get(item.sensor.id)
            if current is None or measured_at > current[0]:
                newest[item.sensor.id] = (measured_at, item.value, item.sensor)

        for measured_at, value, sensor in newest.values():
            ergebnis = await self._session.execute(
                update(Sensor)
                .where(Sensor.id == sensor.id)
                .where(or_(Sensor.last_seen_at.is_(None), Sensor.last_seen_at < measured_at))
                .values(last_value=value, last_seen_at=measured_at)
            )
            # Das geladene Objekt nur nachziehen, wenn die Bedingung tatsächlich zutraf —
            # sonst zeigte es nach diesem Aufruf einen Stand, den die Datenbank gerade
            # abgelehnt hat, und jeder weitere Leser in dieser Transaktion sähe ihn falsch.
            if ergebnis.rowcount:
                sensor.last_value = value
                sensor.last_seen_at = measured_at

    async def _publish(self, written: Sequence[tuple[_Resolved, dict[str, Any]]]) -> None:
        for item, row in written:
            await self._events.publish(
                MeasurementRecorded(
                    occurred_at=self._clock.now(),
                    grow_id=item.sensor.grow_id,
                    sensor_id=item.sensor.id,
                    sensor_type_id=item.sensor.sensor_type_id,
                    zone_id=item.sensor.zone_id,
                    value=item.value,
                    unit=str(row["unit"]),
                    quality=item.quality,
                    measured_at=row["time"],
                )
            )
            if item.implausible:
                await self._events.publish(
                    ImplausibleValue(
                        occurred_at=self._clock.now(),
                        grow_id=item.sensor.grow_id,
                        sensor_id=item.sensor.id,
                        sensor_type_id=item.sensor.sensor_type_id,
                        value=item.value,
                        allowed_min=item.sensor.sensor_type.min_value,
                        allowed_max=item.sensor.sensor_type.max_value,
                    )
                )
