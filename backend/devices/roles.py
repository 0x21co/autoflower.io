"""Rollenzuordnung: welche Rolle ist besetzt, welche fehlt (WP-083, Spec §12).

Das fehlende Bindeglied zwischen Rezept und Anlage. `grow/profiles.py` nennt es im
Modulkopf als Grund, warum Geräte nicht in ein Profil gehören: sie haben
Installations-IDs (`exhaust-main`), und ein Rezept, das schalten soll, braucht die
Zuordnung *„Rolle im Rezept" → „Gerät in dieser Box"*. Dort steht dazu „das ist ein
eigenes Paket". Das ist es.

**Dieses Modul entscheidet nichts, es berichtet.** Was mit einer fehlenden Rolle
geschieht, entscheidet der Aufrufer: der AI-Modus verweigert den Start (WP-085), die
Oberfläche zeigt einen offenen Punkt. Beides braucht dieselbe Auskunft, und geraten wird
an keiner der beiden Stellen.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from devices.models import Device, DeviceRole

CLIMATE_ROLES: tuple[DeviceRole, ...] = (
    DeviceRole.EXHAUST,
    DeviceRole.INTAKE,
    DeviceRole.CIRCULATION,
    DeviceRole.HEATER,
    DeviceRole.COOLER,
    DeviceRole.HUMIDIFIER,
    DeviceRole.DEHUMIDIFIER,
    DeviceRole.LIGHT,
)
"""Rollen, die der erste Wurf des AI-Modus regelt (Entwurf §6.4).

`PUMP` und `CO2` fehlen mit Absicht: Bewässerung bleibt von Hand, solange WP-079 offen
ist, und CO2 wird überwacht statt dosiert. Beide existieren trotzdem als Rolle — eine
geschlossene Enum später zu erweitern kostet eine Migration.
"""

REQUIRED_ROLES: tuple[DeviceRole, ...] = (DeviceRole.EXHAUST, DeviceRole.CIRCULATION)
"""Ohne diese beiden ist Klimaregelung in einem Zelt nicht möglich.

Die Abluft ist das einzige Stellmittel, das Temperatur **und** Feuchte senkt; ohne sie
kann eine Regelung auf einen Zielbereich nur zusehen. Die Umluft wirkt nicht auf einen
Messwert, sondern auf die Grenzschicht am Blatt — ohne sie ist die gemessene Feuchte
nicht die, die die Pflanze erlebt, und die ganze VPD-Rechnung steht auf Sand.

Heizung, Kühlung, Be- und Entfeuchter sind **nicht** Pflicht: viele Zelte haben sie
nicht, und ohne sie regelt der Modus eben nur in eine Richtung. Das ist eine Einbusse,
kein Fehler — und es wird gemeldet.
"""


@dataclass
class RoleReport:
    """Welche Rolle wie besetzt ist.

    Auch die **unbesetzten** stehen darin. „Es fehlt nichts" und „ich habe nicht
    nachgesehen" sind zwei verschiedene Aussagen, und eine Liste nur der Treffer könnte
    beides bedeuten.
    """

    assigned: dict[DeviceRole, list[str]] = field(default_factory=dict)
    missing_required: list[DeviceRole] = field(default_factory=list)
    missing_optional: list[DeviceRole] = field(default_factory=list)
    unassigned_devices: list[str] = field(default_factory=list)
    """Geräte ohne Rolle. Für den AI-Modus unsichtbar — deshalb genannt und nicht
    stillschweigend übergangen."""

    @property
    def ok(self) -> bool:
        return not self.missing_required

    def describe(self) -> str:
        if not self.ok:
            fehlend = ", ".join(role.value for role in self.missing_required)
            return f"Pflichtrollen fehlen: {fehlend}"
        parts = [f"{len(self.assigned)} von {len(CLIMATE_ROLES)} Rollen besetzt"]
        if self.missing_optional:
            parts.append("ohne " + ", ".join(role.value for role in self.missing_optional))
        if self.unassigned_devices:
            parts.append(f"{len(self.unassigned_devices)} Geräte ohne Rolle")
        return ", ".join(parts)


async def report_for(session: AsyncSession, grow_id: str) -> RoleReport:
    """Die Rollenlage eines Grows.

    **Abgeschaltete Geräte zählen nicht als besetzt.** Ein deaktiviertes Gerät kann
    nichts regeln; es als besetzte Rolle zu führen hiesse, dem AI-Modus einen Start zu
    erlauben, bei dem er nichts erreichen kann — und der Grund stünde nirgends.
    """
    devices = (
        await session.scalars(select(Device).where(Device.grow_id == grow_id).order_by(Device.id))
    ).all()

    report = RoleReport()
    for device in devices:
        if device.role is None:
            report.unassigned_devices.append(device.id)
            continue
        if not device.enabled:
            continue
        report.assigned.setdefault(device.role, []).append(device.id)

    for role in CLIMATE_ROLES:
        if role in report.assigned:
            continue
        if role in REQUIRED_ROLES:
            report.missing_required.append(role)
        else:
            report.missing_optional.append(role)
    return report


async def devices_for(
    session: AsyncSession, grow_id: str, roles: tuple[DeviceRole, ...] = CLIMATE_ROLES
) -> dict[DeviceRole, list[Device]]:
    """Die eingeschalteten Geräte je Rolle — die Eingabe der Regelsynthese (WP-084).

    Sortiert nach ID, damit derselbe Grow immer denselben Regelsatz ergibt. Eine
    Synthese, die je nach Zeilenreihenfolge der Datenbank anders ausfällt, wäre nicht
    mehr nachrechenbar (§17).
    """
    rows = (
        await session.scalars(
            select(Device)
            .where(Device.grow_id == grow_id, Device.enabled.is_(True), Device.role.is_not(None))
            .order_by(Device.id)
        )
    ).all()
    grouped: dict[DeviceRole, list[Device]] = {}
    for device in rows:
        if device.role in roles:
            grouped.setdefault(device.role, []).append(device)
    return grouped
