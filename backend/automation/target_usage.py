"""Zielwert-Verwendung: was AutoFlower für eine Messgrösse tatsächlich tut (WP-376a).

**Ersetzt die feste Frontend-Liste `GEREGELT`** (`frontend/app/ai-modus/page.tsx`, vor
WP-376b), die `{"temperature", "temperature_night", "humidity", "vpd"}` fest annahm —
unabhängig davon, ob überhaupt ein Gerät mit passender Rolle existiert oder ob die
erzeugte Regel gerade abgeschaltet ist. Konzept:
`docs/product/REGELBETRIEB_UX_KONZEPT.md` Abschnitt 4.1, dort auch die Zieltexte.

**Wie „tatsächlich gesteuert" entschieden wird.** Nicht aus einer Annahme, sondern aus
zwei realen Quellen zugleich:

1. Für eine Messgrösse mit einer Rolle, die sie physikalisch beeinflussen kann
   (`QUANTITY_ROLES` — dieselbe Zuordnung, die `automation.synthesis` beim Bauen der
   Regeln selbst verwendet, hier nur zum Lesen wiederverwendet statt neu erfunden),
   muss ein **eingeschaltetes** Gerät dieser Rolle existieren.
2. Es muss eine **aktive** (`Automation.enabled`) Regel dieses Grows existieren, deren
   Trigger auf genau diese Messgrösse hört und deren Aktion ein Gerät dieser Rolle (oder
   die Rolle selbst, WP-267) trifft.

Fehlt eines von beidem — kein Gerät, oder ein Gerät ohne aktive Regel (abgeschaltet,
gelöscht, nie angelegt) — gilt die Grösse als **nicht** gesteuert, und die Antwort sagt
das ehrlich, statt eine Rolle zu unterstellen, die es nicht (mehr) gibt.

Für Messgrössen ohne steuernde Rolle (VPD, CO2, EC, ...) ist "gesteuert" strukturell
unmöglich: `devices.models.DeviceRole` kennt keine Rolle, die CO2 dosiert oder Nährstoffe
gibt (Spec-Entscheidung, siehe `automation.synthesis`-Modulkopf: „ohne Messung dosieren
ist bei CO2 eine Personengefahr"). Das ist keine hartkodierte Annahme über *diesen* Grow,
sondern eine Tatsache über das Datenmodell — und bleibt daher stabil, bis eine neue Rolle
eingeführt wird.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from automation.models import Automation
from automation.rules import Rule, rule_from_row
from devices.models import DeviceRole
from devices.roles import devices_for
from grow.models import Grow

QUANTITY_ROLES: dict[str, tuple[DeviceRole, ...]] = {
    "temperature": (DeviceRole.EXHAUST, DeviceRole.COOLER, DeviceRole.HEATER),
    "humidity": (DeviceRole.EXHAUST, DeviceRole.HUMIDIFIER, DeviceRole.DEHUMIDIFIER),
}
"""Welche Rolle welche Messgrösse physikalisch beeinflussen kann.

Dieselbe Zuordnung wie in `automation.synthesis._temperature_rules` und
`_humidity_rules` — nicht dupliziert erfunden, sondern von dort übernommen, weil sie dort
bereits die verbindliche Aussage ist: was der AI-Modus baut, hängt genau an diesen
Rollen."""

QUANTITY_LABELS: dict[str, str] = {
    "temperature": "Temperatur",
    "temperature_night": "Nachttemperatur",
    "humidity": "Luftfeuchte",
    "vpd": "VPD",
    "co2": "CO2",
    "ec": "EC",
    "ph": "pH",
}
"""Anzeigename einer Messgrösse. Fällt auf den Rohschlüssel zurück, wenn eine Phase eine
noch unbekannte Grösse in ihren Zielwerten nennt — kein Grund, die Antwort zu verweigern."""

ROLE_LABELS: dict[DeviceRole, str] = {
    DeviceRole.EXHAUST: "Abluft",
    DeviceRole.INTAKE: "Zuluft",
    DeviceRole.CIRCULATION: "Umluft",
    DeviceRole.HEATER: "Heizung",
    DeviceRole.COOLER: "Kühlung",
    DeviceRole.HUMIDIFIER: "Befeuchter",
    DeviceRole.DEHUMIDIFIER: "Entfeuchter",
    DeviceRole.LIGHT: "Licht",
    DeviceRole.PUMP: "Pumpe",
    DeviceRole.CO2: "CO2",
}

SPECIAL_NOTES: dict[str, str] = {
    "vpd": "Bestimmt zusammen mit der Temperatur das Feuchteziel.",
    "co2": "Wird beobachtet; AutoFlower dosiert kein CO2.",
    "ec": "Wird beobachtet; AutoFlower dosiert keine Nährstoffe.",
    "ph": "Wird beobachtet; AutoFlower dosiert keine Nährstoffe.",
}
"""Feste Erklärung für Messgrössen, die strukturell nie gesteuert werden (siehe
Modulkopf) — keine Annahme über den Grow, sondern über das Datenmodell."""


@dataclass
class QuantityUsage:
    """Was AutoFlower für eine Messgrösse tatsächlich tut — eine Zeile der Tabelle aus
    Konzept Abschnitt 4.1."""

    quantity: str
    label: str
    controlled: bool
    controlling_roles: list[DeviceRole] = field(default_factory=list)
    device_ids: list[str] = field(default_factory=list)
    explanation: str = ""


def _label(quantity: str) -> str:
    return QUANTITY_LABELS.get(quantity, quantity)


def _role_label(role: DeviceRole) -> str:
    return ROLE_LABELS.get(role, role.value)


def _join_roles(roles: list[DeviceRole]) -> str:
    names = [_role_label(role) for role in roles]
    if len(names) <= 1:
        return names[0] if names else ""
    return ", ".join(names[:-1]) + " und " + names[-1]


async def _active_rules(session: AsyncSession, grow_id: str) -> list[Rule]:
    rows = (
        await session.scalars(
            select(Automation).where(Automation.grow_id == grow_id, Automation.enabled.is_(True))
        )
    ).all()
    return [rule_from_row(row) for row in rows]


async def usage_for(
    session: AsyncSession, grow: Grow, targets: dict[str, dict[str, float]]
) -> list[QuantityUsage]:
    """Zielwert-Verwendung für jede Messgrösse, die heute einen Zielwert hat.

    `targets` kommt vom Aufrufer (`automation.ai_mode.state`) — dieselben, für heute
    interpolierten Zielwerte, die die Oberfläche ohnehin schon zeigt. Welche Messgrössen
    überhaupt betrachtet werden, ergibt sich damit aus der **tatsächlichen** Phase dieses
    Grows, nicht aus einer festen Liste.
    """
    all_roles = tuple({role for roles in QUANTITY_ROLES.values() for role in roles})
    devices_by_role = await devices_for(session, grow.id, roles=all_roles)
    rules = await _active_rules(session, grow.id)

    result: list[QuantityUsage] = []
    for quantity in targets:
        roles = QUANTITY_ROLES.get(quantity, ())
        if not roles:
            result.append(
                QuantityUsage(
                    quantity=quantity,
                    label=_label(quantity),
                    controlled=False,
                    explanation=SPECIAL_NOTES.get(
                        quantity,
                        f"Wird beobachtet; AutoFlower regelt {_label(quantity)} "
                        "derzeit nicht automatisch.",
                    ),
                )
            )
            continue

        controlling_roles: list[DeviceRole] = []
        device_ids: list[str] = []
        for role in roles:
            role_devices = {device.id: device for device in devices_by_role.get(role, [])}
            if not role_devices:
                continue
            role_is_active = any(
                rule.trigger.key == quantity
                and (rule.action.device in role_devices or rule.action.role is role)
                for rule in rules
            )
            if role_is_active:
                controlling_roles.append(role)
                device_ids.extend(role_devices)

        if controlling_roles:
            result.append(
                QuantityUsage(
                    quantity=quantity,
                    label=_label(quantity),
                    controlled=True,
                    controlling_roles=controlling_roles,
                    device_ids=device_ids,
                    explanation=(
                        f"{_join_roles(controlling_roles)} "
                        f"{'hält' if len(controlling_roles) == 1 else 'halten'} "
                        f"{_label(quantity)} im Bereich."
                    ),
                )
            )
        else:
            result.append(
                QuantityUsage(
                    quantity=quantity,
                    label=_label(quantity),
                    controlled=False,
                    explanation=SPECIAL_NOTES.get(
                        quantity,
                        f"Wird beobachtet; AutoFlower regelt {_label(quantity)} "
                        "derzeit nicht automatisch — kein eingeschaltetes Gerät mit "
                        "passender Rolle oder keine aktive Regel dafür.",
                    ),
                )
            )
    return result


__all__ = ["QUANTITY_ROLES", "QuantityUsage", "usage_for"]
