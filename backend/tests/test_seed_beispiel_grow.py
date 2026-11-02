"""Der Beispiel-Grow wird nicht wiederbelebt (WP-167).

**Der Fehler, den diese Datei festhält:** auf der Produktivanlage war der Beispiel-Grow
gelöscht, seine beiden Nodes standen als wiederverwendbare Hardware noch da — so ist eine
vollständige Löschung gebaut (UX-021). `seed_example_grow` prüfte nur, ob es einen Grow
mit der Nummer 1 gibt, legte ihn also erneut an und scheiterte an `pk_node`.

**Die Folge war nicht der Fehler, sondern das, was er mitnahm.** Alle vier Seed-Schritte
liefen in einer Transaktion: mit dem Beispiel-Grow rollten Sensortypen und Phasenvorlagen
zurück. Ein Update konnte damit keine neue Vorlage ausliefern — und genau daran sind die
Substratfeuchte-Bänder aus WP-162 nie auf der Anlage angekommen.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.seed import (
    BEISPIEL_MARKE,
    BEISPIEL_NODES,
    seed_example_grow,
    seed_phase_templates,
    seed_sensor_types,
)
from core.settings_store import AppSetting
from devices.models import Node, NodeStatus
from grow.models import Grow, PhaseTemplate


@pytest.fixture(autouse=True)
async def types(committed_session: AsyncSession) -> None:
    """Der Beispiel-Grow bestückt Zonen mit Sensoren — die Typen sind der Schritt davor.

    Aus dem Seed selbst, nicht aus der Testhilfe: der Beispiel-Grow benutzt auch `ec` und
    `ph`, und zwei Listen kanonischer Sensortypen wären eine zu viel.
    """
    await seed_sensor_types(committed_session)
    await committed_session.commit()


async def test_ein_geloeschter_beispiel_grow_bleibt_geloescht(
    committed_session: AsyncSession,
) -> None:
    """Ihn beim nächsten Update wieder hinzustellen, wäre das Gegenteil der Zusage aus
    UX-021 — und es scheitert an der Hardware, die absichtlich stehen geblieben ist."""
    committed_session.add(
        Node(
            id=BEISPIEL_NODES[0],
            name="Grow Node #1",
            location="Canopy",
            status=NodeStatus.OFFLINE,
        )
    )
    await committed_session.commit()

    assert await seed_example_grow(committed_session) is None
    await committed_session.commit()
    assert await committed_session.scalar(select(Grow).where(Grow.number == 1)) is None


async def test_ohne_spuren_wird_er_angelegt(committed_session: AsyncSession) -> None:
    """Die Startausstattung einer frischen Installation bleibt eine."""
    grow_id = await seed_example_grow(committed_session)
    await committed_session.commit()
    assert grow_id is not None
    assert await committed_session.scalar(select(Grow).where(Grow.number == 1)) is not None


async def test_auch_ohne_nodes_bleibt_er_geloescht(committed_session: AsyncSession) -> None:
    """**Eine Spur, die man aufräumen kann, ist keine** (WP-168).

    Seit `DELETE /nodes/{id}` gibt es einen Weg, die Beispiel-Nodes zu entfernen. Danach
    wäre die Anlage für WP-167 eine frische Installation gewesen: kein Grow Nummer 1,
    keine Nodes — und der Beispiel-Grow beim nächsten Update wieder da. Der Vermerk steht
    deshalb in `app_setting`.
    """
    assert await seed_example_grow(committed_session) is not None
    await committed_session.commit()

    grow = await committed_session.scalar(select(Grow).where(Grow.number == 1))
    assert grow is not None
    await committed_session.delete(grow)
    for node_id in BEISPIEL_NODES:
        node = await committed_session.get(Node, node_id)
        if node is not None:
            await committed_session.delete(node)
    await committed_session.commit()

    assert await seed_example_grow(committed_session) is None
    await committed_session.commit()
    assert await committed_session.scalar(select(Grow).where(Grow.number == 1)) is None


async def test_eine_bestehende_anlage_bekommt_den_vermerk_nachtraeglich(
    committed_session: AsyncSession,
) -> None:
    """Ohne das müsste jemand von Hand etwas setzen, damit der Schutz greift."""
    committed_session.add(
        Node(
            id=BEISPIEL_NODES[0],
            name="Grow Node #1",
            location="Canopy",
            status=NodeStatus.OFFLINE,
        )
    )
    await committed_session.commit()

    assert await seed_example_grow(committed_session) is None
    await committed_session.commit()
    assert await committed_session.get(AppSetting, BEISPIEL_MARKE) is not None


async def test_ein_zweiter_lauf_legt_ihn_nicht_erneut_an(
    committed_session: AsyncSession,
) -> None:
    erster = await seed_example_grow(committed_session)
    await committed_session.commit()
    zweiter = await seed_example_grow(committed_session)
    await committed_session.commit()
    assert erster is not None
    assert zweiter is None


@pytest.mark.parametrize("lauf", [1, 2])
async def test_die_vorlagen_kommen_unabhaengig_vom_beispiel_grow(
    committed_session: AsyncSession, lauf: int
) -> None:
    """Der Schritt, der die Bänder ausliefert, darf nicht am Beispiel-Grow hängen."""
    await seed_phase_templates(committed_session)
    await committed_session.commit()
    keys = set((await committed_session.scalars(select(PhaseTemplate.key))).all())
    assert {"autoflower-standard", "photoperiod-soil-standard"} <= keys
