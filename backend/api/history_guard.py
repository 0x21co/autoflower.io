"""Löschen mit Historie ist eine Entscheidung, kein Seiteneffekt (Spec §41, §56).

**Der Anlass.** Zwei Docstrings behaupteten, Messwerte blieben beim Löschen stehen. Sie
tun es nicht: `measurement.sensor_id` ist `ON DELETE CASCADE`, und über
`sensor.grow_id` fällt beim Löschen eines Grows die ganze Zeitreihe mit. Empirisch
geprüft — drei Messwerte vorher, null nachher.

Der Vorsatz war richtig und steht überall im Projekt: die Historie zählt (§41), Alerts
werden nie gelöscht, das Audit Log hat bewusst keinen Fremdschlüssel auf den Grow, und
`measurement` trägt `grow_id` und `sensor_type_id` als eigene Spalten — genau damit eine
Zeile den Sensor überleben kann.

**Warum nicht `ON DELETE SET NULL`.** `measurement.sensor_id` ist `NOT NULL` und Teil des
Hypertable-Schlüssels. Der Ingest dedupliziert per `ON CONFLICT (time, sensor_id)`, und
ein NULL kollidiert mit nichts — die Deduplizierung wäre still kaputt. Ein NULL-Wert an
dieser Stelle wäre ein zweiter Fehler, um einen ersten zu verdecken.

**Der Weg.** Wer etwas mit Historie löscht, bekommt 409 mit der Zahl der betroffenen
Zeilen und dem Hinweis aufs Deaktivieren. Mit `force=true` wird gelöscht, und die
Antwort sagt, was verloren ging. Das Deaktivieren gibt es für Sensoren (`enabled`),
Geräte (`enabled`) und Grows (`status`) längst — es ist der normale Weg, und er war nur
nicht sichtbar.
"""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger

log = get_logger(__name__)


async def refuse_if_history(
    session: AsyncSession,
    *,
    force: bool,
    what: str,
    identifier: str,
    counts: dict[str, int],
    instead: str,
) -> None:
    """Wirft 409, wenn Historie vorhanden ist und nicht ausdrücklich gelöscht werden soll.

    `counts` nennt die Tabellen und Zeilenzahlen — die Meldung sagt, **was** verloren
    ginge, nicht nur dass etwas verloren ginge. Eine Warnung ohne Zahl liest man weg.

    `instead` ist der Weg, der die Historie behält. Ihn zu nennen ist der Unterschied
    zwischen einer Sperre und einer Hilfe.

    **Der Text nennt Handlungen, keine HTTP-Aufrufe.** Dieselbe Meldung erscheint im
    Terminal und in der Oberfläche — dort steht sie neben einem Knopf, der genau das
    tut. „PATCH mit {"enabled": false}" wäre dort eine Anleitung für etwas, das der
    Benutzer schon vor sich hat. Wie es über die API geht, steht in `/docs`.
    """
    affected = {table: count for table, count in counts.items() if count > 0}
    if not affected:
        return

    summary = ", ".join(f"{count} {table}" for table, count in sorted(affected.items()))
    if not force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{what} '{identifier}' hat Historie: {summary}. Löschen nimmt sie mit. "
                f"{instead} Sonst muss das Löschen ausdrücklich erzwungen werden "
                f"(force)."
            ),
        )

    # Ein erzwungenes Löschen mit Datenverlust gehört ins Log — es ist der einzige
    # Beleg, dass es passiert ist, denn danach fehlen die Zeilen.
    log.warning(
        "Loeschen mit Datenverlust erzwungen",
        extra={"was": what, "id": identifier, "verloren": summary},
    )


async def count_rows(session: AsyncSession, model: type, **filters: object) -> int:
    """Zeilen zählen. Eigene Funktion, damit die Endpunkte lesbar bleiben."""
    query = select(func.count()).select_from(model)
    for column, value in filters.items():
        query = query.where(getattr(model, column) == value)
    return await session.scalar(query) or 0
