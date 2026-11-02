"""Betreibt diese Anlage schaltbare Geräte? (WP-147, Spec §3, §35)

**Vom Benutzer angestossen:** „das mit den Steuergeräten hat halt auch wieder zusätzlich
mehr Frickelarbeit vor Ort mit Kabeln und Strom zu tun — die Plattform wird gerne einfach
nur als Monitor-Tool benutzt, ohne wirklich Aktionen auszuführen, sondern nur zu
informieren. Deswegen wäre es besser, wenn man dann alles was gerätespezifisch ist
ausblendet, und das muss man irgendwie konfigurieren können."

**Diese Entscheidung war schon getroffen — nur nicht von ihm.** Sie stand als feste Liste
`GESPERRT` im Frontend (WP-108/109/130): vier Menüpunkte, durchgestrichen, für jeden, für
immer. Der Code beschrieb sie sogar als „Funktionen, die ohne eigene schaltbare Geräte
nichts tun können" — nur fragte niemand nach, ob es welche gibt. Wer Relais nachrüstete,
konnte sie über die Oberfläche nicht freischalten.

**Warum anlagenweit und nicht je Grow.** Verkabelung ist eine Eigenschaft des Zelts, nicht
des Durchgangs. Und `autonomy_level` beantwortet eine andere Frage — nicht „habe ich
Hardware", sondern „wie viel darf sie selbst entscheiden".

**Die eine Regel, die dieses Paket trägt: Ausblenden darf nichts laufen lassen.** Wer
zurück auf „nur beobachten" stellt, während eine Automation auf Level 3 arbeitet, bekäme
sonst eine Anlage, die weiter schaltet und deren Bedienung verschwunden ist. Genau das wäre
schlimmer als der Zustand vorher — darum setzt dieser Endpunkt beim Abschalten **jeden**
Grow auf Level 0 und sagt es in der Antwort.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import select, update

from api.deps import ContextDep, SessionDep, require_admin
from core import settings_store
from core.logging import get_logger
from grow.models import Grow

router = APIRouter(prefix="/settings/betriebsart", tags=["settings"])

log = get_logger(__name__)


class BetriebsartOut(BaseModel):
    """Was gerade gilt — und was der Wechsel gekostet hat."""

    geraetesteuerung: bool
    """`false` heisst: die Anlage beobachtet nur, alles Gerätespezifische ist ausgeblendet."""

    grows_zurueckgesetzt: int = 0
    """Wie viele Grows beim Abschalten auf Autonomie-Level 0 gesetzt wurden.

    Steht in der Antwort, damit die Oberfläche es sagen kann, statt es geschehen zu
    lassen: eine Automation, die aufhört zu handeln, ist eine Nachricht wert.
    """


class BetriebsartIn(BaseModel):
    geraetesteuerung: bool


@router.get("", response_model=BetriebsartOut, summary="Betreibt die Anlage Geräte?")
async def lies(context: ContextDep) -> BetriebsartOut:
    return BetriebsartOut(geraetesteuerung=context.settings.geraetesteuerung)


@router.put("", response_model=BetriebsartOut, summary="Betriebsart setzen")
async def setze(
    daten: BetriebsartIn, request: Request, session: SessionDep, context: ContextDep
) -> BetriebsartOut:
    """Setzt die Betriebsart — und räumt beim Abschalten hinter sich auf.

    **Angelegte Geräte werden nicht gelöscht.** Wer die Steuerung abschaltet, sagt „ich
    benutze das nicht", nicht „das gab es nie". Ein Gerät samt seiner Verlaufsdaten
    wegzuwerfen, weil jemand einen Schalter umlegt, wäre ein Datenverlust ohne Rückfrage —
    dieselbe Zurückhaltung wie beim Stilllegen statt Löschen eines Sensors (WP-041a).
    Wer die Steuerung später wieder einschaltet, findet alles vor.

    **Admin, nicht operator** (WP-504): das Präfix `/settings/betriebsart` liegt ausserhalb
    der `RULES`-Tabelle in `api/auth_guard.py` und fällt sonst auf die Grobregel `operator`
    zurück — obwohl der Schalter anlagenweit jeden Grow auf Autonomie-Level 0 zwingt, eine
    Einrichtungsentscheidung wie `/ai-mode` oder `/safety`. Dasselbe Präfix-Problem hat
    `backup.py` mit `/settings/backup`; dort wird ebenso pro Endpunkt mit `require_admin`
    statt über die Tabelle geprüft.
    """
    require_admin(request, "die Betriebsart zu ändern")
    zurueckgesetzt = 0

    if not daten.geraetesteuerung:
        # **Erst die Automation stoppen, dann ausblenden.** Andersherum gäbe es einen
        # Moment, in dem die Anlage schaltet und niemand mehr hinsehen kann.
        betroffen = (
            (await session.execute(select(Grow.id).where(Grow.autonomy_level > 0))).scalars().all()
        )
        if betroffen:
            await session.execute(
                update(Grow).where(Grow.autonomy_level > 0).values(autonomy_level=0)
            )
            zurueckgesetzt = len(betroffen)
            log.info(
                "Betriebsart auf Monitoring gestellt, Autonomie zurueckgesetzt",
                extra={"grows": zurueckgesetzt},
            )

    await settings_store.speichere(session, "geraetesteuerung", daten.geraetesteuerung)
    await session.commit()

    context.uebernimm_einstellungen(
        settings_store.anwenden(context.settings, {"geraetesteuerung": daten.geraetesteuerung})
    )
    return BetriebsartOut(
        geraetesteuerung=daten.geraetesteuerung, grows_zurueckgesetzt=zurueckgesetzt
    )
