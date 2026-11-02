"""Energie und Stromkosten (Spec §39, WP-029a).

Liest die Geräte-Zeitreihe und beantwortet drei Fragen: **was verbraucht heute wie viel**,
**was hat der Grow insgesamt verbraucht**, und **was kostet das**.

**Die tragende Entscheidung: jede Zahl sagt, woher sie kommt.**
`device_output.energy_wh` entsteht aus zwei Quellen — aus der gemessenen Leistung, wenn das
Gerät eine liefert, und sonst linear geschätzt aus `rated_power_w`. Eine Summe, die das
vermischt, sieht genauer aus als sie ist. 30 EUR gemessen und 30 EUR geschätzt sind nicht
dieselbe Aussage, und wer eine Anlage optimiert, muss wissen, welche der beiden er vor
sich hat.

**Gelesen wird aus der Rohtabelle, nicht aus einem Continuous Aggregate.** Der erste
Entwurf hatte einen, nach dem Vorbild der Messwert-Aggregate (Migration 0002). Er war ein
Fehler: eine Aggregation materialisiert bis zu einem Wasserzeichen, und nachträglich
eingefügte Zeilen davor sind unsichtbar, bis der nächste Refresh läuft. Beim Prüfen am
laufenden Stack kamen von 3.121 eingefügten Wattstunden **241** zurück — Faktor 13, und
die Zahl sah plausibel aus.

Gemessen lohnt die Verdichtung auch nicht: bei 207.609 Zeilen kostet die Summe über einen
ganzen Grow **40 ms**, und sie läuft höchstens einmal je Minute. Für Messwerte ist die
Rechnung eine andere — ein Chart lädt 260.000 Rohwerte je Sensor, die Energie sind ein
paar Zahlen.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from devices.models import Device

log = get_logger(__name__)

WH_PER_KWH = 1000.0


@dataclass(frozen=True, slots=True)
class DeviceEnergy:
    """Energie eines Geräts in einem Zeitraum."""

    device_id: str
    name: str
    type: str
    kwh: float
    measured_kwh: float
    estimated_kwh: float
    hours_on: float
    """Betriebsstunden, aus den tatsächlichen Intervalldauern (`device_output.on_seconds`).

    **Nicht aus der Zahl der Stichproben.** Der erste Versuch tat das und ergab am
    laufenden Stack 15,83 Stunden an einem Tag, der erst 13,4 Stunden alt war: geschrieben
    wird nicht nur im festen Abstand, sondern auch bei jeder Änderung, und eine
    Lichtrampe erzeugt viele Punkte. Eine plausibel aussehende falsche Zahl ist schlechter
    als keine.
    """

    @property
    def has_estimate(self) -> bool:
        return self.estimated_kwh > 0.0


@dataclass(frozen=True, slots=True)
class EnergyReport:
    """Was verbraucht wurde — und woher die Zahl kommt (Spec §39)."""

    grow_id: str
    since: datetime
    until: datetime
    devices: list[DeviceEnergy] = field(default_factory=list)

    @property
    def total_kwh(self) -> float:
        return sum(device.kwh for device in self.devices)

    @property
    def measured_kwh(self) -> float:
        return sum(device.measured_kwh for device in self.devices)

    @property
    def estimated_kwh(self) -> float:
        return sum(device.estimated_kwh for device in self.devices)

    @property
    def by_type(self) -> dict[str, float]:
        """Energie je Geräteart — die Darstellung aus Spec §39 („Light 1.42 kWh").

        Nach `Device.type` und nicht nach einer festen Liste: die Arten in §8 sind ein
        Beispiel, und Plugins bringen eigene mit (§60). Eine Kategorie „Other" wäre ein
        Sammelbecken, das mit jedem neuen Gerätetyp mehr verschweigt.
        """
        totals: dict[str, float] = {}
        for device in self.devices:
            totals[device.type] = totals.get(device.type, 0.0) + device.kwh
        return dict(sorted(totals.items(), key=lambda item: -item[1]))

    def cost(self, price_per_kwh: float | None) -> float | None:
        """Stromkosten, oder `None` ohne Preis.

        **Kein Standardpreis.** Ein geratener Strompreis erzeugt eine Zahl, die aussieht
        wie eine Rechnung und keine ist — und niemand prüft sie nach. Ohne
        `Grow.electricity_price_per_kwh` gibt es keine Kosten, und die Antwort sagt das
        (Spec §6: Preise gehören in die Konfiguration, nie in den Code).
        """
        if price_per_kwh is None:
            return None
        return self.total_kwh * price_per_kwh

    def describe(self) -> str:
        """Die Zeile aus Spec §39 — für Log und Terminal."""
        parts = [f"{name} {kwh:.2f} kWh" for name, kwh in self.by_type.items()]
        line = "   ".join(parts) or "keine Geräte"
        return f"{line}\nTotal {self.total_kwh:.2f} kWh"


def day_bounds(day: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    """Anfang und Ende eines Kalendertages in **Ortszeit**, als UTC-Zeitpunkte.

    „Energie heute" meint den Kalendertag der Anlage. In UTC gerechnet begänne der Tag in
    Mitteleuropa um 02:00 Ortszeit, und zwei Stunden Lampenlauf fielen dem Vortag zu —
    dieselbe Falle wie beim Lichtplan (WP-010) und den Bildpfaden (WP-028a).
    """
    start = datetime.combine(day, time(), tzinfo=zone)
    return start, start + timedelta(days=1)


async def energy_between(
    session: AsyncSession,
    *,
    grow_id: str,
    since: datetime,
    until: datetime,
) -> EnergyReport:
    """Energie je Gerät in einem Zeitraum.

    **Gelöschte Geräte zählen weiter** (WP-446): ihre Zeilen bleiben in `device_output`
    (kein Fremdschlüssel), und der `FULL OUTER JOIN` führt sie unter ihrer alten ID mit dem
    Zusatz „(gelöscht)". Vorher nahm das Löschen eines Geräts seine kWh mit, und die
    Stromkosten sanken.

    Der Join von Gerät und Zeilen ist Absicht: ein Gerät, das nicht lief, gehört mit 0 kWh in die
    Liste. Es weglassen hiesse, dass „das Gerät ist nicht dabei" und „das Gerät lief
    nicht" dasselbe aussehen — und dann sucht jemand einen Fehler in der Erfassung.

    Der Zeitpunkt eines Punktes ist das **Ende** des Intervalls, das seine `energy_wh`
    beschreibt. Ein Punkt genau auf `since` gehört damit noch zum Zeitraum davor; die
    Grenze ist deshalb `> since` und `<= until`. Bei fünf Minuten Abstand ist das eine
    kleine Zahl — aber bei zwei aneinandergrenzenden Tagesauswertungen wäre derselbe
    Punkt sonst zweimal gezählt.
    """
    rows = (
        await session.execute(
            text(
                """
                WITH o AS (
                    SELECT device_id,
                           SUM(energy_wh) AS energy_wh,
                           SUM(energy_wh) FILTER (WHERE NOT energy_estimated) AS measured_wh,
                           SUM(energy_wh) FILTER (WHERE energy_estimated) AS estimated_wh,
                           SUM(on_seconds) AS on_seconds
                      FROM device_output
                     WHERE time > :since
                       AND time <= :until
                       AND (grow_id = :grow_id
                            OR device_id IN (SELECT id FROM device WHERE grow_id = :grow_id))
                     GROUP BY device_id
                )
                SELECT COALESCE(d.id, o.device_id) AS id,
                       COALESCE(d.name, o.device_id || ' (gelöscht)') AS name,
                       COALESCE(d.type, 'gelöscht') AS type,
                       COALESCE(o.energy_wh, 0) AS energy_wh,
                       COALESCE(o.measured_wh, 0) AS measured_wh,
                       COALESCE(o.estimated_wh, 0) AS estimated_wh,
                       COALESCE(o.on_seconds, 0) AS on_seconds
                  FROM o
                  FULL OUTER JOIN (SELECT * FROM device WHERE grow_id = :grow_id) d
                       ON d.id = o.device_id
                 ORDER BY energy_wh DESC, id
                """
            ),
            {"grow_id": grow_id, "since": since, "until": until},
        )
    ).all()

    devices = [
        DeviceEnergy(
            device_id=row.id,
            name=row.name,
            type=row.type,
            kwh=float(row.energy_wh) / WH_PER_KWH,
            measured_kwh=float(row.measured_wh) / WH_PER_KWH,
            estimated_kwh=float(row.estimated_wh) / WH_PER_KWH,
            hours_on=float(row.on_seconds) / 3600.0,
        )
        for row in rows
    ]
    return EnergyReport(grow_id=grow_id, since=since, until=until, devices=devices)


async def devices_without_power_data(session: AsyncSession, grow_id: str) -> list[str]:
    """Geräte, deren Verbrauch gar nicht erfasst werden kann.

    Ein Relais ohne Leistungsmessung und ohne `rated_power_w` liefert **keine** Energie —
    weder gemessen noch geschätzt. Sein Verbrauch fehlt in der Summe vollständig, und das
    ist der gefährlichste der drei Fälle: die Zahl sieht vollständig aus.

    Darum nennt jede Antwort diese Geräte beim Namen, statt sie stillschweigend mit 0 kWh
    zu führen.
    """
    from sqlalchemy import select

    rows = list(
        (
            await session.scalars(
                select(Device)
                .where(Device.grow_id == grow_id, Device.enabled.is_(True))
                .order_by(Device.id)
            )
        ).all()
    )
    return [
        device.name
        for device in rows
        if device.rated_power_w is None
        and not bool(device.capabilities.get("power_measurement", False))
    ]
