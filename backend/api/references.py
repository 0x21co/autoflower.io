"""Verweise prüfen, bevor die Datenbank es tut.

Ein Fremdschlüsselverstoss fällt erst beim `commit` auf — und kommt dann als 500 mit
einer Postgres-Meldung zurück ("violates foreign key constraint fk_sensor_node_id_node").
Im Einrichtungsformular ist das eine Sackgasse: die Meldung sagt nicht, welches Feld
gemeint ist, und schon gar nicht, was gültig wäre.

Darum prüfen die Endpunkte ihre optionalen Verweise selbst. Hier steht das einmal,
damit `sensors.py` und `devices.py` nicht auseinanderlaufen.
"""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def require_grow_zone_node(
    session: AsyncSession,
    *,
    grow_id: str | None = None,
    zone_id: str | None = None,
    node_id: str | None = None,
) -> None:
    """Wirft 422 mit lesbarem Text, wenn ein Verweis ins Leere zeigt.

    `None` heisst "nicht angegeben" und ist immer erlaubt: ein Sensor ohne Zone und ein
    Gerät ohne Node sind gültige Zustände.
    """
    from devices.models import Node
    from grow.models import Grow, Zone

    if grow_id is not None and await session.get(Grow, grow_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unbekannter Grow '{grow_id}'",
        )
    if zone_id is not None and await session.get(Zone, zone_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unbekannte Zone '{zone_id}'",
        )
    if node_id is not None and await session.get(Node, node_id) is None:
        known = list((await session.scalars(select(Node.id))).all())
        # Nodes werden nicht angelegt, sondern entdeckt (siehe docs/MQTT.md). Wer das
        # nicht weiss, sucht den Anlegen-Knopf — darum sagt die Meldung es.
        hint = (
            f"Bekannt: {', '.join(sorted(known))}"
            if known
            else "Es ist noch kein Node bekannt — Nodes melden sich selbst per MQTT an."
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unbekannter Node '{node_id}'. {hint}",
        )
