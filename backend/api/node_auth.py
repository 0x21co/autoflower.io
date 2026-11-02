"""Prüfung des Node-Tokens am Ingest-Pfad (Spec §58, ADR-0008).

Eine Stelle, an der entschieden wird, ob ein Schreibzugriff eines Nodes zulässig ist.
Wer einen weiteren Ingest-Weg baut, hängt ihn hier an — sonst gibt es zwei Antworten
auf dieselbe Frage.

Zwei Regeln, und die Trennung dazwischen ist die ganze Entscheidung aus ADR-0008:

1. **Ein mitgeschicktes Token wird immer geprüft.** Ist es falsch, ist die Antwort 401
   — auch dann, wenn kein Token verlangt ist. Ein falsches Geheimnis ist ein Fehler und
   nie ein „dann eben ohne".
2. **Ob ein Token verlangt wird**, entscheidet `MOTHERPLANT_REQUIRE_NODE_TOKEN`, nicht der
   Betriebsmodus. Damit läuft derselbe Codepfad in der Simulation und im Ernstfall.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import ContextDep, SessionDep
from core.logging import get_logger
from core.secrets import verify_token
from devices.models import Node

log = get_logger(__name__)

HEADER = "X-Node-Token"


async def require_node(
    context: ContextDep,
    session: SessionDep,
    x_node_token: Annotated[str | None, Header(alias=HEADER)] = None,
    x_node_id: Annotated[str | None, Header(alias="X-Node-Id")] = None,
) -> str | None:
    """Prüft den Node-Zugang und gibt die Node-ID zurück, falls eine belegt ist.

    `None` heisst: ohne Token eingespeist, und das ist erlaubt. Der Rückgabewert ist
    für Aufrufer gedacht, die wissen wollen, **wer** geschrieben hat — nicht als
    Nebenwirkung der Prüfung.
    """
    required = context.settings.require_node_token

    if x_node_token is None:
        if required:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=(
                    f"Node-Token nötig: Header {HEADER} setzen. "
                    "Ein Token erzeugt POST /api/v1/nodes/{node_id}/token."
                ),
                headers={"WWW-Authenticate": HEADER},
            )
        return None

    node = await _matching_node(session, token=x_node_token, node_id=x_node_id)
    if node is None:
        # Bewusst ohne Angabe, **warum** es nicht passt: ob ein Node existiert, ist
        # eine Auskunft, die ein falsches Token nicht verdient. Und nie das Token im
        # Log — auch nicht gekürzt (die ersten Zeichen sind Teil des Geheimnisses).
        log.warning("Node-Token abgelehnt", extra={"node": x_node_id or "unbekannt"})
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Node-Token ungültig",
            headers={"WWW-Authenticate": HEADER},
        )
    return node


async def _matching_node(session: AsyncSession, *, token: str, node_id: str | None) -> str | None:
    """Die Node-ID, zu der das Token passt — oder `None`.

    Mit `X-Node-Id` ist es ein einziger Vergleich. Ohne müssen alle Nodes mit Token
    durchprobiert werden; das ist bei einer Handvoll Nodes in einer Box unbedenklich und
    erlaubt eine Firmware, die ihre eigene ID nicht mitschickt. `X-Node-Id` allein ist
    **keine** Berechtigung — nur eine Abkürzung für die Suche.
    """
    if node_id is not None:
        node = await session.get(Node, node_id)
        if node is not None and verify_token(token, node.token_hash):
            return node.id
        return None

    candidates = await session.scalars(select(Node).where(Node.token_hash.is_not(None)))
    for node in candidates:
        if verify_token(token, node.token_hash):
            return node.id
    return None


NodeDep = Annotated[str | None, Depends(require_node)]
