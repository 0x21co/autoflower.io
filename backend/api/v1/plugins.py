"""Plugin-Übersicht (Spec §60, WP-033a).

**Ein Endpunkt, der Fehler zeigt.** Wer ein Plugin schreibt, braucht genau eine Antwort:
ist es geladen — und wenn nicht, warum. Ohne sie sucht man an der falschen Stelle, denn ein
nicht geladenes Plugin sieht aus wie ein Plugin, das nichts tut.

Die Liste nennt auch die Arten aus §60, die es **noch nicht** gibt. Das ist keine Lücke im
Endpunkt, sondern die Reihenfolge: ein Plugin-Typ braucht erst einen Vertrag, gegen den er
sich schreiben lässt. Wer sonst nach „Notification Provider" sucht und nichts findet,
weiss nicht, ob er falsch gesucht hat.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from api.deps import ContextDep

router = APIRouter(prefix="/plugins", tags=["plugins"])


class PlannedKind(BaseModel):
    """Eine Plugin-Art aus §60, die noch keinen Vertrag hat."""

    kind: str
    spec: str
    status: str
    workpackage: str


PLANNED: tuple[PlannedKind, ...] = (
    PlannedKind(
        kind="AI Provider",
        spec="§61, §62",
        status="Kein Vertrag — ADR-0005 legt die Abstraktion fest, gebaut ist sie nicht.",
        workpackage="WP-034",
    ),
    PlannedKind(
        kind="Sensor-Quelle (ziehend)",
        spec="§7, §60",
        status=(
            "Sensoren sind push-basiert (MQTT, HTTP); eine ziehende Quelle (Modbus, 1-Wire) "
            "braucht einen eigenen Vertrag — ähnlich CameraDriver, der genau aus diesem "
            "Grund entstanden ist. Sensor-**Typen** gibt es seit WP-033c."
        ),
        workpackage="WP-033c",
    ),
    PlannedKind(
        kind="Analytics Module",
        spec="§60",
        status="Kein Vertrag — offen ist, was ein Modul lesen und was es schreiben darf.",
        workpackage="WP-033d",
    ),
    PlannedKind(
        kind="Integration",
        spec="§60",
        status=(
            "Kein Vertrag — offen ist, wo sie sich einhängt: Event-Bus, Actuation Gateway "
            "(dann gilt ADR-0004) oder nur API."
        ),
        workpackage="WP-033d",
    ),
)


class KindOut(BaseModel):
    """Eine Plugin-Art mit ihrem Bestand."""

    kind: str
    attribute: str
    """Unter welchem Namen ein Modul in `drivers/` sich anmeldet — `PLUGIN`, `CAMERA`."""

    entry_point_group: str
    """Entry-Point-Gruppe für fremde Pakete (§60): Erweiterung ohne Kern-Änderung."""

    loaded: list[dict[str, Any]]
    errors: list[dict[str, str]]


class PluginsOut(BaseModel):
    kinds: list[KindOut]
    planned: list[PlannedKind]
    error_count: int
    """Zahl aller Ladefehler.

    Steht oben, weil sie die einzige Zahl ist, bei der ein Wert über null etwas bedeutet.
    """


@router.get("", response_model=PluginsOut, summary="Plugins auflisten")
async def list_plugins(context: ContextDep) -> PluginsOut:
    """Welche Plugins geladen sind — und welche nicht (Spec §60).

    Mitgelieferte Plugins kommen aus dem Paket `drivers/`, fremde über Entry-Points. Ein
    defektes Plugin nimmt den Hub nicht mit; es steht hier mit seinem Fehler.
    """
    from alerts.registry import NotifierRegistry

    notifiers = NotifierRegistry()
    notifiers.discover()
    registries = (
        (context.drivers, "PLUGIN", "motherplant.drivers"),
        (context.cameras, "CAMERA", "motherplant.cameras"),
        (notifiers, "NOTIFIER", "motherplant.notifiers"),
        (context.sensor_types, "SENSOR_TYPES", "motherplant.sensor_types"),
    )
    kinds = [
        KindOut(
            kind=registry.kind,
            attribute=attribute,
            entry_point_group=group,
            loaded=registry.describe(),
            errors=[
                {"source": failure.source, "error": failure.error} for failure in registry.errors()
            ],
        )
        for registry, attribute, group in registries
    ]
    return PluginsOut(
        kinds=kinds,
        planned=list(PLANNED),
        error_count=sum(len(kind.errors) for kind in kinds),
    )
