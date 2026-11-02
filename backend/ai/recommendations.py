"""Empfehlungen (Spec §55, §31, §3 Level 2 — WP-023a).

**Eine Empfehlung ist eine Beobachtung plus eine Handlung.** Das ist der Unterschied zum
Insight (§29, `ai/insights.py`), und er ist der ganze Zweck dieses Moduls: „die Feuchte steigt
jeden Abend um 8 Prozentpunkte" ist eine Beobachtung; „die Abluft 15 Minuten vor Lights-Off um
10 % erhöhen" ist eine Empfehlung. Wer aus einem Insight nur einen Insight mit anderem Titel
macht, hat nichts gewonnen und eine zweite Liste zu pflegen.

**Sie handelt nicht.** Auf Level 2 (§3) schlägt sie vor, der Mensch nimmt an oder lehnt ab;
Ausführung ist Level 3 (WP-023b) und läuft dann über das Actuation Gateway (ADR-0004). Es
gibt hier bewusst keinen Weg von `accepted` zu einem Schaltvorgang.

**Die Texte hier sind Klartext, kein Markdown.** Sie gehen unverändert auf einen Bildschirm;
`**wichtig**` erscheint dort mit Sternchen. Aufgefallen im Bild, nachdem derselbe Fehler in
WP-020b schon einmal in eine Insight-Meldung geraten war — die Betonung, die im Docstring
richtig ist, ist im Benutzertext ein Zeichensalat.

**Kein Sprachmodell.** Das Beispiel, mit dem §31 die Empfehlung erklärt, ist aus vorhandenen
Messungen herleitbar — die Wirkungsmessung am Audit Log (§51, WP-020b) etwa sagt, ob ein
Gerät überhaupt etwas bewirkt. Ein Modell würde daraus einen schöneren Satz machen und keine
neue Erkenntnis. Freie Fragen sind §32 und brauchen eines.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import DateTime, Enum, Float, ForeignKey, Index, Integer, String, Text, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from automation.engine import UTC_ZONE
from automation.rules import Rule
from core.database import Base
from core.errors import ConflictError
from core.logging import get_logger
from core.models import HasMetadata, JsonDict, Timestamped, UUIDPrimaryKey
from devices.models import DeviceRole

log = get_logger(__name__)


class Status(enum.StrEnum):
    """Die sechs Werte aus §55, in der Reihenfolge des Lebenslaufs — plus `superseded`
    (WP-330), rein intern und nicht Teil der Spec-Aufzählung: eine Regel-Vorschlags-
    Empfehlung, deren Anlass entfallen ist, bevor ein Mensch entschieden hat."""

    NEW = "new"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    EXECUTED = "executed"
    SUCCESSFUL = "successful"
    UNSUCCESSFUL = "unsuccessful"
    SUPERSEDED = "superseded"
    """Nur die Anlage vergibt diesen Status (`AUTOPILOT_ONLY`), nie ein Mensch per Knopf.
    Anders als `rejected` ist das kein „nein", sondern „die Frage stellt sich nicht mehr" —
    z. B. weil die vorgeschlagene Regel inzwischen von Hand angelegt wurde (WP-330)."""


ALLOWED_TRANSITIONS: dict[Status, frozenset[Status]] = {
    Status.NEW: frozenset({Status.ACCEPTED, Status.REJECTED, Status.EXECUTED, Status.SUPERSEDED}),
    Status.ACCEPTED: frozenset({Status.EXECUTED, Status.REJECTED}),
    Status.REJECTED: frozenset(),
    Status.SUPERSEDED: frozenset(),
    Status.EXECUTED: frozenset({Status.SUCCESSFUL, Status.UNSUCCESSFUL}),
    Status.SUCCESSFUL: frozenset(),
    Status.UNSUCCESSFUL: frozenset(),
}
"""Welcher Statuswechsel erlaubt ist.

**Der Grund steht in §55, letzter Satz:** „Dadurch kann später gemessen werden, wie gut
AI-Empfehlungen tatsächlich waren." Diese Messung ist nur so viel wert wie die Wege, auf denen
ein Status entsteht. Ein Sprung von `new` auf `successful` wäre ein Erfolg ohne Ausführung —
und in einer Statistik nicht mehr von einem echten zu unterscheiden.

**`new` darf direkt nach `executed`** — aber nur der Autopilot (§3, Level 4 und 5) geht diesen
Weg, und der Grund ist eine Unterscheidung, die erhalten bleiben soll: `accepted` heisst „ein
**Mensch** hat zugesagt". Eine Empfehlung, die die Anlage selbst ausgeführt hat, wurde von
niemandem angenommen; sie durch `accepted` zu schleifen würde die Statistik aus §55
unbrauchbar machen, weil „freigegeben" und „selbst gemacht" dann gleich aussehen. Der Weg von
`new` nach `executed` bleibt dem Autopiloten vorbehalten: `execute` (Level 3) verlangt
ausdrücklich `accepted`.

`accepted` darf noch nach `rejected`: eine Zusage zurückzunehmen, solange nichts ausgeführt
ist, ist ein normaler Vorgang. Umgekehrt nicht — ein „nein" bleibt eins, und wer es sich anders
überlegt, bekommt beim nächsten Lauf eine neue Empfehlung (der Schlüssel wird nicht
gesperrt).

Die drei Endzustände sind endgültig: `rejected`, `successful`, `unsuccessful`. Sie zu
verlassen hiesse, die Geschichte des Grows umzuschreiben (§41).
"""


AUTOPILOT_ONLY: frozenset[tuple[Status, Status]] = frozenset(
    {(Status.NEW, Status.EXECUTED), (Status.NEW, Status.SUPERSEDED)}
)
"""Übergänge, die **nur** die Anlage selbst gehen darf.

`new` → `executed` ohne `accepted` gibt es, weil auf Level 4 niemand zugestimmt hat (§3). Ein
Mensch geht diesen Weg nicht: für ihn heisst Ausführen „erst freigeben, dann schalten", und
`execute` verlangt darum ausdrücklich `accepted`.

`new` → `superseded` (WP-330) gibt es aus demselben Grund wie die Ablehnung: kein Knopf dafür
in der Oberfläche, sonst müsste ein Mensch etwas ablehnen, was gar nicht mehr zur Wahl steht.

**Getrennt von `ALLOWED_TRANSITIONS`, weil zwei verschiedene Fragen dahinterstehen:** was ist
technisch möglich, und was darf ein Mensch wählen. `user_transitions` beantwortet die zweite,
und die Oberfläche baut ihre Knöpfe daraus — sonst stünde dort ein Knopf „ausführen" an
einer Empfehlung, die noch niemand freigegeben hat, und er ergäbe einen 409.
"""


def user_transitions(status: Status) -> list[Status]:
    """Was ein Mensch von hier aus tun darf, sortiert."""
    return sorted(
        target for target in ALLOWED_TRANSITIONS[status] if (status, target) not in AUTOPILOT_ONLY
    )


class Source(enum.StrEnum):
    """Woher eine Empfehlung kommt.

    Steht mit in der Antwort, weil die Herkunft die Belastbarkeit erklärt: eine Empfehlung aus
    sechs gemessenen Nächten ist etwas anderes als eine aus einem einzelnen Insight.
    """

    INEFFECTIVE_DEVICE = "ineffective_device"
    ENERGY_DRIFT = "energy_drift"
    ASSISTANT = "assistant"
    """Über das schreibende AI-Tool angelegt, nie direkt ausgeführt (WP-022)."""

    RULE_SUGGESTION = "rule_suggestion"
    """Eine ganze Regel fehlt, kein einzelner Schaltvorgang (WP-265) — siehe
    `Recommendation.proposed_rule`."""

    ADJUSTABLE_DEVICE = "adjustable_device"
    """Die Luftfeuchte liegt gerade ausserhalb des Zielbands, und ein justierbares Gerät
    könnte gegensteuern (WP-335) — eine einmalige, befristete Anpassung, keine Regel."""


class Recommendation(Base, UUIDPrimaryKey, Timestamped, HasMetadata):
    """Eine Empfehlung (Spec §55).

    Die Felder sind die aus §55 — und zwar alle. Ein Vorschlag ohne `risk` liest sich wie ein
    Vorschlag ohne Nachteile, und die gibt es an einer Anlage nicht.
    """

    __tablename__ = "recommendation"
    __table_args__ = (
        Index("ix_recommendation_grow_status", "grow_id", "status", "last_seen_at"),
        Index("ix_recommendation_open", "grow_id", "key", "status"),
    )

    grow_id: Mapped[str] = mapped_column(ForeignKey("grow.id", ondelete="CASCADE"), nullable=False)

    key: Mapped[str] = mapped_column(String(160), nullable=False)
    """Identität der Empfehlung — **nicht** der Titel.

    Der Titel trägt Zahlen („um 8,0 Prozentpunkte") und ändert sich mit jeder Messung; der
    Schlüssel ist Quelle plus Gegenstand. Ohne diese Trennung entstünde alle zehn Minuten
    eine neue Empfehlung, und die Liste wäre nach einem Tag unbenutzbar.
    """

    source: Mapped[Source] = mapped_column(
        Enum(Source, name="recommendation_source", native_enum=False, length=32), nullable=False
    )

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    observation: Mapped[str] = mapped_column(Text, nullable=False)
    """Was gemessen wurde. Mit Zahlen — sonst ist es eine Meinung."""

    reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    """Warum daraus die Handlung folgt."""

    expected_result: Mapped[str] = mapped_column(Text, nullable=False)
    """Was danach anders sein soll. **Prüfbar formuliert**, sonst ist am Ende nicht
    entscheidbar, ob die Empfehlung gut war — und genau das will §55 messen."""

    risk: Mapped[str] = mapped_column(Text, nullable=False)
    """Was der Eingriff kostet oder gefährdet."""

    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    """0 bis 1, aus der Datenlage gerechnet — nicht geschätzt."""

    relevant_data: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Die Zahlen, auf denen sie beruht (§55). Dieselbe Haltung wie bei den Insights: wer
    widersprechen will, braucht sie."""

    status: Mapped[Status] = mapped_column(
        Enum(Status, name="recommendation_status"), nullable=False, default=Status.NEW
    )
    status_note: Mapped[str | None] = mapped_column(Text, default=None)
    """Warum der Status so ist. Bei `rejected` das Wichtigste am ganzen Eintrag: eine
    abgelehnte Empfehlung mit Grund ist eine Information, ohne Grund ist sie Rauschen."""

    status_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )

    proposed_action: Mapped[JsonDict | None] = mapped_column(
        JSONB(none_as_null=True),  # type: ignore[no-untyped-call]  # Dialekt-Stub ohne Typangabe
        default=None,
    )
    """Der konkrete Schaltvorgang, falls es einen gibt (§3, Level-3-Beispiel).

    Form: `{"device_id": ..., "output": 55.0, "duration_s": 4500}`. **`None` ist der
    Normalfall** — die meisten Empfehlungen sind Hinweise („die Regel überprüfen"), und
    dafür gibt es keinen Knopf, der etwas schaltet.

    **`none_as_null=True` ist kein Stil, sondern ein Fund (WP-265).** Ohne diese Angabe
    speichert SQLAlchemy ein Python-`None` als JSON-Skalar `null` — eine Zeile, die
    `IS NULL` in Postgres verneint, obwohl sie fachlich „kein Schaltvorgang" bedeutet.
    `autopilot()`s Filter `proposed_action.is_not(None)` traf dadurch **jede**
    Hinweis-Empfehlung mit, nicht nur Empfehlungen mit echtem Schaltvorgang — bis hierhin
    unbemerkt, weil kein Test eine reine Hinweis-Empfehlung auf Autonomie-Level 4/5 gegen
    `autopilot()` laufen liess. Aufgefallen erst bei der ersten Empfehlungsart, die genau
    das tut (Regel-Vorschläge, `proposed_rule`)."""

    proposed_rule: Mapped[JsonDict | None] = mapped_column(
        JSONB(none_as_null=True),  # type: ignore[no-untyped-call]
        default=None,
    )
    """Eine noch nicht angelegte Dauerregel, falls die Empfehlung eine ist (WP-265).

    Form: eine vollständige `automation.rules.Rule` als JSON. Ausführen legt sie als
    **deaktivierte** Automation an (`ai/recommendations.py::execute`) — anders als
    `proposed_action` geht das nicht über das Actuation Gateway, sondern über denselben
    Weg wie eine von Hand angelegte Regel (WP-264). Höchstens eines von `proposed_action`
    und `proposed_rule` ist gesetzt, nie beide."""

    audit_entry_id: Mapped[str | None] = mapped_column(String(36), default=None)
    """Was aus der Empfehlung wurde (§56).

    Der Weg, auf dem `successful` **gemessen** statt behauptet wird: die Wirkungsmessung (§51)
    bewertet diesen Eintrag, und daraus folgt der Status.
    """

    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    occurrences: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    @property
    def open(self) -> bool:
        """Ob noch eine Entscheidung aussteht."""
        return self.status is Status.NEW

    def may_become(self, target: Status) -> bool:
        return target in ALLOWED_TRANSITIONS[self.status]


@dataclass(frozen=True, slots=True)
class Action:
    """Ein Schaltvorgang, wie §3 ihn für Level 3 beschreibt.

    „Exhaust 45 % -> 55 %, Duration 30 minutes" — Gerät, Ziel, Dauer. `from_output` ist der
    Stand bei der Erzeugung und dient der Anzeige; **verbindlich ist er nicht**, denn bis zum
    Approve kann sich etwas geändert haben. Ausgeführt wird gegen den dann aktuellen Stand,
    und die Safety Policy prüft ohnehin erneut.
    """

    device_id: str
    output: float
    duration_s: int
    from_output: float
    valid_until: datetime
    quantity: str | None = None
    """Welche Messgrösse diese Aktion begründet (z. B. `"humidity"`) — bestimmt, ob eine
    daraus entstehende `OutputHold` eine fachlich andere Messgrösse desselben Geräts
    mitsperrt (WP-472). Beide Erzeuger in dieser Datei sind reine Feuchte-Vorschläge."""
    """Bis wann diese Aktion noch die richtige ist.

    **Der Grund ist eine Lücke, die ein Test aufgedeckt hat.** Der Aktor bei der Ausführung
    ist `user` (siehe `execute`), und ein Mensch ist von der Blindflug-Sperre ausgenommen
    (§35): er sieht die Pflanze, eine Regel sieht nur Zahlen. Hier gibt der Mensch aber eine
    Zahl frei, die er **nicht selbst gerechnet hat** — sie kommt aus Messwerten, die alt sein
    können. Die Ausnahme passt also nicht ganz, und statt sie zu dehnen bekommt die Aktion
    eine eigene Frist.

    Bei einer Stärke-Anpassung (WP-335) ist das `ADJUSTMENT_WINDOW_MIN` nach dem Vorschlag:
    eine vor einer Stunde vorgeschlagene, damals passende Erhöhung jetzt noch auszuführen
    wäre ein Eingriff, der mit der Begründung nichts mehr zu tun hat.
    """

    def to_json(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "output": round(self.output, 1),
            "duration_s": self.duration_s,
            "from_output": round(self.from_output, 1),
            "valid_until": self.valid_until.isoformat(),
            "quantity": self.quantity,
        }

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> Action:
        return cls(
            device_id=str(raw["device_id"]),
            output=float(raw["output"]),
            quantity=raw.get("quantity"),
            duration_s=int(raw["duration_s"]),
            from_output=float(raw.get("from_output") or 0.0),
            valid_until=datetime.fromisoformat(str(raw["valid_until"])),
        )


@dataclass(frozen=True, slots=True)
class Proposal:
    """Eine Empfehlung, bevor sie gespeichert ist."""

    key: str
    source: Source
    title: str
    observation: str
    reasoning: str
    expected_result: str
    risk: str
    confidence: float
    relevant_data: dict[str, Any] = field(default_factory=dict)
    action: Action | None = None
    """Der Schaltvorgang, **falls es jetzt einer ist**.

    Ein zeitlich begrenzter Vorschlag (z. B. eine Stärke-Anpassung, WP-335) ist ausserhalb
    seines Fensters ein richtiger Hinweis, aber keine Aktion mehr — ein Knopf, der Stunden
    später noch etwas schaltet, wäre ein Knopf, der etwas anderes tut als er sagt.
    """

    rule: Rule | None = None
    """Eine vorgeschlagene Dauerregel, **falls es eine ist** (WP-265) — Gegenstück zu
    `action`. Höchstens eines von beiden wird gesetzt."""


MIN_AUTONOMY_LEVEL = 2
"""Ab welchem Level Empfehlungen entstehen (§3).

Level 0 heisst „nur messen und speichern; **keine Empfehlungen**", Level 1 „AI analysiert
Daten, beschreibt Muster" — also Insights, keine Vorschläge. Erst Level 2 ist
„Recommendations".

**Das ist eine Bedingung an der Quelle, kein Filter in der Oberfläche.** Wer auf Level 0
stellt, will nicht, dass die Anlage Vorschläge macht; sie im Hintergrund trotzdem zu erzeugen
und nur nicht anzuzeigen wäre eine andere Anlage als die eingestellte.
"""


async def record(
    session: AsyncSession, *, grow_id: str, proposal: Proposal, now: datetime
) -> Recommendation:
    """Legt eine Empfehlung ab — oder schreibt die offene fort.

    Entprellung wie bei den Insights: bei einer offenen (`new`) mit demselben Schlüssel werden
    Zahlen, Texte und `last_seen_at` aktualisiert, `first_seen_at` bleibt.

    **Eine bereits entschiedene Empfehlung wird nicht angefasst.** Wer angenommen hat, soll
    nicht plotzlich einen anderen Titel vor sich haben; und eine abgelehnte wieder auf `new` zu
    setzen würde die Ablehnung überschreiben. Stattdessen entsteht eine neue Zeile — der
    Schlüssel ist absichtlich nicht `unique`.
    """
    existing = await session.scalar(
        select(Recommendation).where(
            Recommendation.grow_id == grow_id,
            Recommendation.key == proposal.key,
            Recommendation.status == Status.NEW,
        )
    )
    if existing is not None:
        existing.last_seen_at = now
        existing.occurrences += 1
        existing.proposed_action = proposal.action.to_json() if proposal.action else None
        existing.proposed_rule = (
            proposal.rule.model_dump(mode="json", exclude_none=True) if proposal.rule else None
        )
        existing.title = proposal.title
        existing.observation = proposal.observation
        existing.reasoning = proposal.reasoning
        existing.expected_result = proposal.expected_result
        existing.risk = proposal.risk
        existing.confidence = proposal.confidence
        existing.relevant_data = proposal.relevant_data
        await session.flush()
        return existing

    row = Recommendation(
        grow_id=grow_id,
        key=proposal.key,
        source=proposal.source,
        title=proposal.title,
        observation=proposal.observation,
        reasoning=proposal.reasoning,
        expected_result=proposal.expected_result,
        risk=proposal.risk,
        confidence=proposal.confidence,
        relevant_data=proposal.relevant_data,
        proposed_action=proposal.action.to_json() if proposal.action else None,
        proposed_rule=(
            proposal.rule.model_dump(mode="json", exclude_none=True) if proposal.rule else None
        ),
        status=Status.NEW,
        first_seen_at=now,
        last_seen_at=now,
    )
    session.add(row)
    await session.flush()
    log.info(
        "Empfehlung",
        extra={"grow": grow_id, "quelle": proposal.source.value, "schluessel": proposal.key},
    )
    return row


def change_status(
    row: Recommendation, *, target: Status, now: datetime, note: str | None = None
) -> Recommendation:
    """Setzt den Status, wenn der Übergang erlaubt ist.

    Wirft `ConflictError` mit den erlaubten Zielen im Text. **Kein stilles Ignorieren:** wer
    „annehmen" drückt und nichts passiert, drückt noch einmal — und wer ein `successful`
    ohne Ausführung setzen darf, macht die Auswertung aus §55 wertlos.
    """
    if row.status is target:
        return row
    if not row.may_become(target):
        erlaubt = sorted(item.value for item in ALLOWED_TRANSITIONS[row.status])
        raise ConflictError(
            f"Eine Empfehlung im Status '{row.status.value}' kann nicht auf "
            f"'{target.value}' wechseln"
            + (
                f" — möglich ist: {', '.join(erlaubt)}."
                if erlaubt
                else " — dieser Status ist endgültig."
            )
        )
    row.status = target
    row.status_changed_at = now
    if note is not None:
        row.status_note = note
    return row


ADJUSTMENT_WINDOW_MIN = 15
"""Wie lange eine vorgeschlagene Stärke-Anpassung gelten soll, bevor sie verfällt.

Kein Dauerzustand: eine befristete Nachjustierung (WP-335), nach der die normale Regelung
(so vorhanden) wieder übernimmt. Ursprünglich eine Stunde; auf Wunsch des Betreibers für
sein kleines Zelt (60×60) auf 15 Minuten verkürzt (WP-488) — dort wirkt eine Anpassung
deutlich schneller, eine Stunde Sperre für die PID-Regel war unnötig lang. Weiterhin: lang
genug, um zu wirken, kurz genug, dass eine veraltete Empfehlung nicht mit alten Zahlen
ausgeführt wird."""

STEP_MIN_PERCENT = 5.0
STEP_MAX_PERCENT = 30.0
STEP_PER_DEVIATION_POINT = 3.0
"""Wie stark die vorgeschlagene Anpassung mit der Abweichung vom Zielband wächst.

**Proportional, nicht fest** (Benutzerentscheidung zu WP-335): ein Prozentpunkt über dem
Zielband ist ein anderer Befund als zehn. Drei Prozentpunkte Ausgangserhöhung je
Prozentpunkt Abweichung, begrenzt auf 5–30 %, weil hier keine feste Grösse vorliegt,
sondern eine laufend unterschiedlich grosse Abweichung."""

_SENKT_FEUCHTE: tuple[DeviceRole, ...] = (DeviceRole.EXHAUST, DeviceRole.DEHUMIDIFIER)
_HEBT_FEUCHTE: tuple[DeviceRole, ...] = (DeviceRole.HUMIDIFIER,)
"""Welche Rolle die Feuchte in welche Richtung bewegt — dieselbe Zuordnung wie
`automation/synthesis.py::_humidity_rules` (`Direction.INVERSE`/`DIRECT`), hier nicht
importiert, weil diese Funktion nur die Richtung braucht, keine ganze Regel. Zwei
getrennte Konstanten für dieselbe Information wären ein Widerspruch, den niemand
auflösen könnte, wenn beide Stellen je auseinanderliefen — das Risiko wird hier bewusst
eingegangen, weil `_humidity_rules` VPD-Kaskade und Hysterese mitbringt, die diese
Funktion nicht braucht und nicht duplizieren soll."""


async def from_adjustable_devices(
    session: AsyncSession, *, grow_id: str, now: datetime, zone: ZoneInfo = UTC_ZONE
) -> list[Proposal]:
    """Schlägt eine befristete Stärke-Anpassung vor, wenn die Feuchte gerade ausserhalb
    des Zielbands liegt und ein passendes, wirklich justierbares Gerät existiert (WP-335).

    **Keine Regel, kein Dauerzustand.** Anders als `from_missing_rules` (die dasselbe
    Zielband für eine dauerhafte Automation nutzt) ist das hier eine einmalige, situative
    Einschätzung aus dem aktuellen Messwert — auf ausdrücklichen Wunsch des Benutzers:
    dynamisches Nachjustieren gehört nicht in eine feste Regel mit festen Schwellen,
    sondern in eine Empfehlung, die er wie jede andere über „Freigeben & ausführen"
    bestätigt.

    **Nur wirklich justierbare Geräte kommen infrage.** `Device.is_dimmable`
    (`control_mode is not ControlMode.ON_OFF`) ist dieselbe, einzige Quelle für „kann
    dieses Gerät mehr als an/aus", die auch `automation/synthesis.py` und
    `integrations/home_assistant.py` benutzen — keine zweite, separat zu pflegende Liste.

    **Nur eine Richtung: erhöhen.** Ein Gerät herunterzuregeln, um die Feuchte
    zurückzudrängen, wäre ein zweiter, riskanterer Eingriff (ein Gerät, das schon läuft,
    stärker abzuschalten) und ist hier bewusst nicht umgesetzt.
    """
    from devices.models import Device, DeviceState
    from devices.roles import devices_for
    from grow.queries import active_targets

    # **Rampe und Tag/Nacht gelten** (WP-374d): das Zielband ist das des heutigen Phasentags
    # und der jetzigen Tageszeit, nicht der rohe Phasenwert — wie bei Alarmen und Score.
    active = await active_targets(session, grow_id, now, zone)
    if active.phase is None:
        return []
    target = active.ranges.get("humidity")
    if target is None or not target.defined:
        return []

    gemessen = await _current_humidity(session, grow_id=grow_id, now=now)
    if gemessen is None or target.contains(gemessen.value):
        return []

    zu_hoch = target.maximum is not None and gemessen.value > target.maximum
    rollen = _SENKT_FEUCHTE if zu_hoch else _HEBT_FEUCHTE
    grenze = target.maximum if zu_hoch else target.minimum
    assert grenze is not None  # `target.contains` hätte sonst schon True geliefert
    abweichung = abs(gemessen.value - grenze)

    devices_by_role = await devices_for(session, grow_id, roles=rollen)
    kandidat: Device | None = None
    for rolle in rollen:
        for device in devices_by_role.get(rolle, []):
            if device.is_dimmable:
                kandidat = device
                break
        if kandidat is not None:
            break
    if kandidat is None:
        return []

    state = await session.get(DeviceState, kandidat.id)
    from_output = float(state.output) if state is not None else 0.0
    schritt = min(STEP_MAX_PERCENT, max(STEP_MIN_PERCENT, abweichung * STEP_PER_DEVIATION_POINT))
    ziel = kandidat.clamp(from_output + schritt)
    if ziel <= from_output + 0.5:
        # Das Gerät läuft schon so hoch, wie es darf — Hinweis ohne Aktion.
        action = None
    else:
        action = Action(
            device_id=kandidat.id,
            output=ziel,
            duration_s=ADJUSTMENT_WINDOW_MIN * 60,
            from_output=from_output,
            valid_until=now + timedelta(minutes=ADJUSTMENT_WINDOW_MIN),
            quantity="humidity",
        )

    richtung = "über" if zu_hoch else "unter"
    return [
        Proposal(
            key=f"adjustable_device:{kandidat.id}",
            source=Source.ADJUSTABLE_DEVICE,
            title=f"{kandidat.name} kurzzeitig nachjustieren",
            observation=(
                f"Die Feuchte liegt bei {gemessen.value:.1f} % — {abweichung:.1f} "
                f"Prozentpunkte {richtung} dem Zielband ({grenze:.1f} %) der laufenden "
                f"Phase, Messwert von {gemessen.age_s / 60.0:.0f} Minuten."
            ),
            reasoning=(
                f"{kandidat.name} ist als '{kandidat.role.value if kandidat.role else '—'}' "
                "eingerichtet und lässt sich stufenlos regeln. Eine Anpassung proportional "
                "zur Abweichung ist ein situativer Ausgleich, keine Dauerregel — die "
                "bestehende Regelung (falls vorhanden) bleibt unverändert."
            ),
            expected_result=(
                "Die Feuchte nähert sich wieder dem Zielband. Prüfbar am nächsten Messwert "
                "nach der Anpassung."
            ),
            risk=(
                f"{kandidat.name} läuft für bis zu {ADJUSTMENT_WINDOW_MIN} Minuten stärker "
                "als bisher — mehr Strom, und je nach Rolle mehr Luftaustausch oder mehr "
                "zugeführte Feuchte, falls sich die Lage in der Zwischenzeit von selbst "
                "ändert."
            ),
            confidence=_confidence_from_deviation(abweichung),
            relevant_data={
                "humidity": gemessen.value,
                "target_min": target.minimum,
                "target_max": target.maximum,
                "deviation": abweichung,
                "device": kandidat.name,
                "role": kandidat.role.value if kandidat.role else None,
                "reading_age_s": gemessen.age_s,
            },
            action=action,
        )
    ]


def _confidence_from_deviation(abweichung: float) -> float:
    """Konfidenz aus der Grösse der Abweichung — **gerechnet, nicht geschätzt**.

    Eine Abweichung knapp ausserhalb des Bands kann Messrauschen sein; eine grosse ist
    kaum noch anders erklärbar. Begrenzt auf 0,9: eine Formel aus einem einzelnen Messwert
    behauptet keine Gewissheit, die eine Messreihe hätte.
    """
    return round(min(0.9, 0.4 + 0.05 * abweichung), 2)


@dataclass(frozen=True, slots=True)
class _AktuelleMessung:
    value: float
    age_s: float


async def _current_humidity(
    session: AsyncSession, *, grow_id: str, now: datetime
) -> _AktuelleMessung | None:
    """Der zuletzt gemeldete Feuchtewert dieses Grows — oder `None`, wenn keiner frisch
    genug ist.

    Dieselbe Veralten-Prüfung wie `sensors/metrics.py::_current_readings`
    (`stale_after_s`), hier eigenständig, weil jene Methode an einer Instanz mit eigener
    Uhr hängt und diese Funktion nur einen einzelnen Wert braucht, nicht alle Messgrössen
    aller Zonen."""
    from sensors.models import Sensor

    sensor = await session.scalar(
        select(Sensor)
        .where(
            Sensor.grow_id == grow_id,
            Sensor.sensor_type_id == "humidity",
            Sensor.enabled.is_(True),
            Sensor.last_value.is_not(None),
        )
        .order_by(Sensor.last_seen_at.desc())
    )
    if sensor is None or sensor.last_seen_at is None or sensor.last_value is None:
        return None
    age_s = (now - sensor.last_seen_at).total_seconds()
    if age_s > sensor.stale_after_s:
        return None
    return _AktuelleMessung(value=sensor.last_value, age_s=age_s)


async def generate(
    session: AsyncSession, *, grow_id: str, now: datetime, zone: ZoneInfo = UTC_ZONE
) -> list[Recommendation]:
    """Erzeugt die Empfehlungen dieses Grows und schreibt sie fort.

    **Level 0 und 1 erzeugen keine** (§3). Die Prüfung steht hier und nicht im Endpunkt: es
    gibt mehrere Aufrufer (Endpunkt, Hintergrundlauf), und eine Bedingung, die an jedem davon
    einzeln hängt, ist irgendwann an einem vergessen.
    """
    from grow.models import Grow

    grow = await session.get(Grow, grow_id)
    if grow is None or grow.autonomy_level < MIN_AUTONOMY_LEVEL:
        return []

    proposals = [
        *await from_insights(session, grow_id=grow_id, now=now),
        *await from_missing_rules(session, grow_id=grow_id, now=now),
        *await from_adjustable_devices(session, grow_id=grow_id, now=now, zone=zone),
    ]
    return [
        await record(session, grow_id=grow_id, proposal=proposal, now=now) for proposal in proposals
    ]


INSIGHT_AGE = timedelta(days=3)
"""Wie alt ein Insight sein darf, damit daraus noch eine Empfehlung wird.

Ein Befund von vor zwei Wochen, der seither offen ist, hat entweder keine Folgen oder niemand
sieht ihn an — in beiden Fällen hilft ein Vorschlag mit alten Zahlen nicht.
"""


async def from_insights(session: AsyncSession, *, grow_id: str, now: datetime) -> list[Proposal]:
    """Macht aus zwei Insight-Arten eine Handlung (§29 → §55).

    **Nicht aus allen.** „RH steigt ungewöhnlich schnell" und „zwei Sensoren laufen
    auseinander" sagen nicht, was zu tun ist: das erste kann zehn Ursachen haben, das zweite
    verlangt eine Prüfung vor Ort. Eine Empfehlung, die „bitte nachsehen" sagt, ist der
    Insight mit einem anderen Etikett — und dann zwei Listen für dieselbe Sache.

    Diese zwei tragen dagegen eine Handlung in sich:

    * **Ein Gerät, das schaltet, ohne dass sich etwas ändert** (§29): die Regel gehört
      geprüft — und wenn die Messgröße in die *falsche* Richtung ging, gehört sie
      umgedreht.
    * **Ein Verbrauch, der seit Tagen über dem üblichen liegt**: entweder läuft das Gerät
      länger als nötig, oder es ist defekt. Beides ist nachsehbar, und die Empfehlung sagt,
      wo.
    """
    from ai.insights import Insight, InsightKind

    rows = (
        await session.scalars(
            select(Insight).where(
                Insight.grow_id == grow_id,
                Insight.resolved_at.is_(None),
                Insight.last_seen_at >= now - INSIGHT_AGE,
                Insight.kind.in_((InsightKind.NO_EFFECT, InsightKind.ENERGY_DRIFT)),
            )
        )
    ).all()

    proposals: list[Proposal] = []
    for insight in rows:
        data = dict(insight.evidence)
        if insight.kind is InsightKind.NO_EFFECT:
            gegen = int(data.get("counterproductive") or 0)
            regeln = ", ".join(str(item) for item in (data.get("rules") or [])) or "die Regel"
            proposals.append(
                Proposal(
                    key=f"ineffective:{insight.subject}",
                    source=Source.INEFFECTIVE_DEVICE,
                    title=f"Regel \u201e{regeln}\u201c überprüfen",
                    observation=insight.message,
                    reasoning=(
                        "Eine Regel, die schaltet, ohne dass sich die Messgröße bewegt, "
                        "kostet Strom und Verschleiss und verdeckt das eigentliche Problem."
                        + (
                            " Bei einem Teil der Eingriffe ging die Messgröße in die falsche "
                            "Richtung — dann ist die Wirkungsrichtung der Regel vermutlich "
                            "verkehrt (Sollwert oder Vorzeichen)."
                            if gegen
                            else " Mögliche Ursachen: das Gerät erreicht die Zone nicht, es "
                            "ist zu klein, oder die Regel greift zu spät."
                        )
                    ),
                    expected_result=(
                        "Nach der Änderung bewerten die nächsten Eingriffe messbar besser — "
                        "prüfbar an derselben Wirkungsmessung, die diesen Befund erzeugt hat."
                    ),
                    risk=(
                        "Eine Regel zu ändern, die tatsächlich wirkt, verschlechtert die "
                        "Regelung. Darum erst die Wirkungsmessung im Protokoll ansehen."
                    ),
                    confidence=_confidence_from_share(data),
                    relevant_data=data,
                )
            )
        else:
            proposals.append(
                Proposal(
                    key=f"energy-drift:{insight.subject}",
                    source=Source.ENERGY_DRIFT,
                    title="Erhöhten Verbrauch nachsehen",
                    observation=insight.message,
                    reasoning=(
                        "Ein Verbrauch, der über Tage steigt, hat zwei plausible Ursachen: "
                        "das Gerät läuft länger (dann liegt es an der Regelung oder an der "
                        "Umgebung) oder es zieht mehr Leistung als vorher (dann ist es "
                        "defekt). Welche von beiden, sagt die Laufzeit im Energiebericht."
                    ),
                    expected_result=(
                        "Der Tagesverbrauch liegt wieder im üblichen Bereich, oder die "
                        "Ursache ist benannt und der höhere Verbrauch begründet."
                    ),
                    risk=(
                        "Keiner — nachsehen kostet nur Zeit. Wer stattdessen die Laufzeit "
                        "begrenzt, ohne die Ursache zu kennen, regelt gegen ein Symptom."
                    ),
                    confidence=_confidence_from_factor(data),
                    relevant_data=data,
                )
            )
    return proposals


async def from_missing_rules(
    session: AsyncSession, *, grow_id: str, now: datetime
) -> list[Proposal]:
    """Schlägt Regeln vor, die der AI-Modus (WP-084) für diesen Grow bauen würde, aber
    die noch nicht existieren (WP-265).

    **Kein neuer Erkennungsweg.** `automation.ai_mode.build()` rechnet aus Phase,
    Zielband und vorhandenen Geräten bereits den vollständigen Regelsatz, den der
    AI-Modus anwenden würde — inklusive Hysterese, Nachtwache und VPD-Kaskade. Diese
    Funktion nimmt daraus nur die **schaltenden** Regeln (Hysterese, kein Lichtplan und
    keine Grundlast — das sind Einrichtungsentscheidungen, kein „Muster erkannt") und
    prüft, welche kein bestehendes, aktives Gegenstück haben. Zwei getrennte Wahrheiten
    für „was wäre eine gute Regel" wären ein Widerspruch, den niemand auflösen könnte,
    wenn AI-Modus-Synthese und Empfehlung je andere Zahlen nennen.

    **Der Massstab ist das Zielband der Phase, nicht eine gemessene Wiederholung.** Anders
    als bei einer datengestützten Empfehlung (z. B. `from_adjustable_devices`) wird hier
    nicht aus einem gemessenen Verlauf gerechnet — das Zielband selbst sagt bereits, was
    eine richtige Regel wäre. Die Konfidenz ist entsprechend fest und niedriger: ein
    Vorschlag „richte das Gerät nach dem Rezept ein" ist plausibel, aber nicht durch
    Messung bestätigt.
    """
    from automation import ai_mode
    from automation.models import Automation
    from automation.rules import rule_from_row
    from devices.roles import devices_for
    from grow.models import Grow

    grow = await session.get(Grow, grow_id)
    if grow is None:
        return []

    result = await ai_mode.build(session, grow, now)
    # Nur schaltende Regeln: `continuous` (Grundlast, Lichtplan) ist eine
    # Einrichtungsentscheidung, kein Muster, das "fehlt".
    candidates = [rule for rule in result.rules if rule.trigger.hysteresis is not None]
    if not candidates:
        await _supersede_resolved_rule_suggestions(
            session, grow_id=grow_id, now=now, current_keys=set()
        )
        return []

    devices_by_role = await devices_for(session, grow_id)
    role_of_device = {
        device.id: role for role, devices in devices_by_role.items() for device in devices
    }

    existing = (
        await session.scalars(
            select(Automation).where(Automation.grow_id == grow_id, Automation.enabled.is_(True))
        )
    ).all()
    existing_rules = [rule_from_row(row) for row in existing]
    covered_devices = {rule.action.device for rule in existing_rules if rule.action.device}
    covered_roles = {rule.action.role for rule in existing_rules if rule.action.role}

    # WP-345: eine bereits angenommene oder ausgeführte Regel-Vorschlags-Empfehlung nicht
    # ein zweites Mal vorschlagen. Ohne diese Prüfung schlug `from_missing_rules()` beim
    # nächsten Zehn-Minuten-Lauf denselben Schlüssel erneut vor — die neu angelegte Regel
    # ist bewusst deaktiviert (siehe Risikotext unten) und zählt darum nicht als
    # `covered_devices`, was ohne diesen zweiten Filter zu wiederholt angenommenen,
    # jedes Mal frisch angelegten Duplikaten führte (gemeldet vom Benutzer).
    already_handled_keys = set(
        (
            await session.scalars(
                select(Recommendation.key).where(
                    Recommendation.grow_id == grow_id,
                    Recommendation.source == Source.RULE_SUGGESTION,
                    Recommendation.status.in_((Status.ACCEPTED, Status.EXECUTED)),
                )
            )
        ).all()
    )

    proposals = []
    for rule in candidates:
        assert rule.action.device is not None  # Synthese zielt immer auf ein Gerät
        device_id = rule.action.device
        if device_id in covered_devices:
            continue
        role = role_of_device.get(device_id)
        if role is not None and role in covered_roles:
            continue
        key = f"rule_suggestion:{device_id}:{rule.trigger.key}"
        if key in already_handled_keys:
            continue

        phase_name = rule.conditions.phase or "der laufenden Phase"
        proposals.append(
            Proposal(
                key=key,
                source=Source.RULE_SUGGESTION,
                title=f"Regel für {device_id} fehlt",
                observation=(
                    f"{device_id} ist eingerichtet, aber keine Regel reagiert auf "
                    f"{rule.trigger.key}. Nach dem Zielband von Phase „{phase_name}“ "
                    f"wäre das: {rule.describe()}."
                ),
                reasoning=(
                    "Diese Regel ist dieselbe, die der AI-Modus für dieses Gerät anlegen "
                    "würde — sie folgt aus dem Zielband der laufenden Phase, nicht aus "
                    "einer eigenen Messreihe."
                ),
                expected_result=(
                    f"{device_id} hält die laufende Phase im Zielbereich, ohne dass du "
                    "manuell nachschaltest."
                ),
                risk=(
                    "Die Regel wird deaktiviert angelegt — sie schaltet nichts, bis du sie "
                    "auf /automations aktivierst. Vorher lohnt ein Blick auf die "
                    "Schwellenwerte."
                ),
                confidence=0.6,
                relevant_data={
                    "device_id": device_id,
                    "trigger_key": rule.trigger.key,
                    "phase": phase_name,
                    "notes": result.notes,
                },
                rule=rule,
            )
        )
    await _supersede_resolved_rule_suggestions(
        session, grow_id=grow_id, now=now, current_keys={proposal.key for proposal in proposals}
    )
    return proposals


async def _supersede_resolved_rule_suggestions(
    session: AsyncSession, *, grow_id: str, now: datetime, current_keys: set[str]
) -> None:
    """Zieht offene Regel-Vorschläge zurück, deren Anlass entfallen ist (WP-330).

    `from_missing_rules()` liefert bei jedem Lauf nur, was **jetzt** noch fehlt. Ohne
    diesen Abgleich blieb eine einmal gespeicherte Empfehlung auf `new` stehen, auch wenn
    ihr Schlüssel im nächsten Lauf nicht mehr auftaucht — z. B. weil die vorgeschlagene
    Regel inzwischen von Hand angelegt wurde. `record()` aktualisiert eine offene Zeile nur
    bei erneutem Vorschlag desselben Schlüssels; den umgekehrten Fall (Schlüssel fehlt jetzt)
    behandelte bisher niemand.
    """
    open_suggestions = (
        await session.scalars(
            select(Recommendation).where(
                Recommendation.grow_id == grow_id,
                Recommendation.source == Source.RULE_SUGGESTION,
                Recommendation.status == Status.NEW,
            )
        )
    ).all()
    changed = False
    for row in open_suggestions:
        if row.key in current_keys:
            continue
        change_status(
            row,
            target=Status.SUPERSEDED,
            now=now,
            note="Automatisch erkannt: die vorgeschlagene Regel besteht inzwischen oder ist "
            "nicht mehr nötig.",
        )
        changed = True
    if changed:
        await session.flush()


def _confidence_from_share(data: dict[str, Any]) -> float:
    """Aus Anteil und Anzahl der bewerteten Aktionen.

    Sieben von neun sind belastbarer als drei von vier, und beides ist belastbarer, je mehr
    Aktionen dahinterstehen.
    """
    judged = float(data.get("judged_actions") or 0)
    share = float(data.get("share") or 0.0)
    if judged <= 0.0:
        return 0.3
    return round(min(0.9, 0.3 + 0.6 * share * min(1.0, judged / 12.0)), 2)


def _confidence_from_factor(data: dict[str, Any]) -> float:
    """Aus dem Faktor, um den der Verbrauch gestiegen ist.

    Verdoppelt ist eindeutiger als dreissig Prozent mehr — und dreissig Prozent ist genau die
    Schwelle, an der der Befund entsteht, also der unsicherste Fall.
    """
    factor = float(data.get("factor") or 1.0)
    threshold = float(data.get("threshold_factor") or 1.3)
    if factor <= threshold:
        return 0.3
    return round(min(0.9, 0.3 + 0.6 * min(1.0, (factor - threshold) / threshold)), 2)


# ── Ausführung (§3 Level 3, §56, WP-023b) ────────────────────────────────────

EXECUTE_MIN_LEVEL = 3
"""Ab welchem Autonomie-Level eine Empfehlung ausgeführt werden kann (§3).

Level 3 ist „Approval Automation": die Anlage erzeugt konkrete Aktionen, **ausgeführt wird
erst nach Approve**. Auf Level 2 gibt es den Vorschlag, aber keinen Knopf, der schaltet — dort
setzt der Mensch es selbst um, und das ist der Unterschied zwischen den beiden Stufen.
"""


@dataclass(frozen=True, slots=True)
class Executed:
    """Was bei der Ausführung herauskam."""

    recommendation: Recommendation
    applied: float | None
    blocked_reason: str | None
    audit_entry_id: str | None

    @property
    def ok(self) -> bool:
        return self.applied is not None and self.blocked_reason is None


async def _execute_rule_suggestion(
    session: AsyncSession, *, row: Recommendation, now: datetime
) -> Executed:
    """Legt die vorgeschlagene Regel an — **nicht** über das Actuation Gateway (WP-265).

    Eine Regel ist kein Schaltvorgang, sondern eine Dauereinrichtung; sie geht darum
    denselben Weg wie eine von Hand im Regel-Editor angelegte (WP-264):
    `automation.rules.rule_to_columns()` in eine neue `Automation`-Zeile.

    **Immer deaktiviert angelegt, unabhängig vom Autonomie-Level.** Auch ein hohes
    Level hat hier keine Wirkung: eine neue, dauerhaft schaltende Regel soll ein Mensch
    einmal gesehen haben, bevor sie greift — anders als ein einzelner, befristeter
    Schaltvorgang (`Action.valid_until`), der sich selbst wieder erledigt, bleibt eine
    Regel, bis sie jemand ändert. `autopilot()` fasst diese Empfehlungsart ohnehin nicht
    an: sie filtert auf `proposed_action`, das hier `None` ist.

    **Legt nie eine zweite Regel für dasselbe Gerät/Ereignis an (WP-345).** Ohne diese
    Prüfung entstand bei jeder erneuten Ausführung — z. B. weil `from_missing_rules()`
    denselben Vorschlag noch einmal gemacht hatte — eine weitere, ebenfalls deaktivierte
    `Automation`-Zeile, ohne dass irgendwo geprüft wurde, ob schon eine besteht (vom
    Benutzer gemeldet: „fünf gleiche Regeln"). Der Suppressionsfilter in
    `from_missing_rules()` selbst schützt hier nicht, weil er nur *aktive* Regeln zählt.
    """
    from automation.models import Automation
    from automation.models import Priority as PriorityColumn
    from automation.rules import rule_from_row, rule_to_columns

    rule = Rule.model_validate(dict(row.proposed_rule or {}))

    existing_for_grow = (
        await session.scalars(select(Automation).where(Automation.grow_id == row.grow_id))
    ).all()
    duplicate = next(
        (
            candidate
            for candidate in existing_for_grow
            if rule_from_row(candidate).action.device == rule.action.device
            and rule_from_row(candidate).trigger.key == rule.trigger.key
        ),
        None,
    )
    if duplicate is not None:
        row.executed_at = now
        change_status(
            row,
            target=Status.EXECUTED,
            now=now,
            note=(
                f"Für {rule.action.device} und {rule.trigger.key} besteht bereits die "
                f"Regel „{duplicate.name}“ — keine zweite angelegt."
            ),
        )
        await session.flush()
        return Executed(recommendation=row, applied=None, blocked_reason=None, audit_entry_id=None)

    automation = Automation(grow_id=row.grow_id, name=rule.name)
    for key, value in rule_to_columns(rule).items():
        setattr(automation, key, value)
    automation.enabled = False
    automation.priority = PriorityColumn(rule.priority.value)
    session.add(automation)
    await session.flush()

    row.executed_at = now
    change_status(
        row,
        target=Status.EXECUTED,
        now=now,
        note=f"Regel „{rule.name}“ angelegt (deaktiviert) — auf /automations aktivieren.",
    )
    await session.flush()
    return Executed(recommendation=row, applied=None, blocked_reason=None, audit_entry_id=None)


async def execute(
    session: AsyncSession,
    *,
    row: Recommendation,
    gateway: Any,
    now: datetime,
    level: int,
) -> Executed:
    """Führt die vorgeschlagene Aktion aus — **ausschliesslich über das Gateway**.

    **Der Aktor ist `user`, nicht `ai`.** §3 sagt für Level 3: „Ausführung erst nach
    Approve/Reject", und die Safety Policy erlaubt `Actor.AI` erst ab Level 4. Beides passt
    zusammen: wer auf Approve gedrückt hat, hat entschieden — die Anlage hat vorbereitet.
    §56 fragt „wer hat die Anlage verändert", und das war der Mensch. Damit gilt für diesen
    Schaltvorgang dieselbe Prüfung wie für jeden Handgriff: Blindflug, Schaltsperre,
    Wassermenge, Grenzen.

    **Die Herkunft bleibt trotzdem sichtbar:** der Grund im Audit Log nennt die Empfehlung, und
    die Empfehlung merkt sich den Eintrag. Ohne diese Verbindung ist später nicht
    feststellbar, welche Vorschläge etwas bewirkt haben — genau das will §55 messbar machen.

    **Weil der Aktor `user` ist, greift die Blindflug-Sperre (§35) nicht** — sie nimmt Menschen
    aus, und das ist dort richtig begründet: der Mensch sieht die Pflanze. Hier gibt er
    allerdings eine Zahl frei, die er nicht selbst gerechnet hat. Darum hat die Aktion eine
    eigene Frist (`Action.valid_until`), und abgelaufen wird sie nicht ausgeführt. Die Lücke
    ist beim Testschreiben aufgefallen, nicht beim Entwerfen.

    Wirft `ConflictError`, wenn Status, Level, Aktion oder Frist nicht passen. Eine **Blockade durch
    die Safety Policy ist kein Fehler dieses Moduls**, sondern ein Ergebnis: der Status bleibt
    `accepted`, und der Grund wird zurückgegeben. Die Empfehlung ist damit weiter
    ausführbar, sobald die Sperre vorbei ist (etwa eine Schaltsperre).
    """
    from automation.safety import Actor, ActuationRequest

    if row.status is not Status.ACCEPTED:
        raise ConflictError(
            f"Nur eine angenommene Empfehlung kann ausgeführt werden — diese steht auf "
            f"'{row.status.value}'."
        )
    if row.proposed_action is None and row.proposed_rule is None:
        raise ConflictError(
            "Diese Empfehlung enthält keinen Schaltvorgang, sondern einen Hinweis. Was zu tun "
            "ist, steht in der Begründung."
        )
    if level < EXECUTE_MIN_LEVEL:
        raise ConflictError(
            f"Autonomie-Level {level} führt nichts aus (§3). Ab Level {EXECUTE_MIN_LEVEL} "
            f"erzeugt die Anlage konkrete Aktionen, die Sie freigeben."
        )

    if row.proposed_rule is not None:
        return await _execute_rule_suggestion(session, row=row, now=now)

    assert row.proposed_action is not None  # die Prüfung oben liess sonst kein Weiterkommen zu
    action = Action.from_json(dict(row.proposed_action))
    if now > action.valid_until:
        raise ConflictError(
            f"Dieser Schaltvorgang war bis {action.valid_until:%H:%M} sinnvoll und ist es "
            f"jetzt nicht mehr. Der nächste Lauf schlägt ihn neu vor, wenn es wieder passt."
        )

    result = await gateway.apply(
        ActuationRequest(
            device_id=action.device_id,
            output=action.output,
            actor=Actor.USER,
            reason=f"Freigegebene Empfehlung: {row.title}",
            automation_name=None,
            duration_s=action.duration_s,
            observations=dict(row.relevant_data),
            confidence=row.confidence,
            # Die Empfehlung stammt aus Messwerten (Wirkungsmessung), also gilt die
            # Blindflug-Sperre (§35): ohne frische Messwerte wird nicht geschaltet.
            reads_measurements=True,
            quantity=action.quantity,
        )
    )

    if not result.executed:
        grund = result.decision.describe() if result.decision is not None else result.error
        log.info(
            "Empfehlung nicht ausgeführt",
            extra={"empfehlung": row.id, "grund": grund},
        )
        return Executed(
            recommendation=row,
            applied=None,
            blocked_reason=grund,
            audit_entry_id=result.audit_id,
        )

    row.audit_entry_id = result.audit_id
    row.executed_at = now
    change_status(
        row,
        target=Status.EXECUTED,
        now=now,
        note=(
            f"{action.device_id} auf {result.applied:g} % " f"für {action.duration_s // 60} Minuten"
        ),
    )
    await session.flush()
    return Executed(
        recommendation=row,
        applied=result.applied,
        blocked_reason=None,
        audit_entry_id=result.audit_id,
    )


# ── Ergebnis messen statt behaupten (§51, §55) ────────────────────────────────

MEASURED_SUCCESS = {"high", "medium"}
"""Bewertungen der Wirkungsmessung, die als Erfolg gelten."""

MEASURED_FAILURE = {"none", "counterproductive"}
"""Und die als Misserfolg.

`none` heisst „messbar nichts passiert", `counterproductive` „in die falsche Richtung" — beides
erfüllt keine Erwartung, die eine Empfehlung formuliert.
"""


async def settle(session: AsyncSession, *, now: datetime) -> list[Recommendation]:
    """Trägt das Ergebnis ausgeführter Empfehlungen nach (§55, §51).

    **Damit wird `successful` gemessen und nicht behauptet** — die offene Frage aus WP-023a.
    Die Wirkungsmessung (§51, WP-013) bewertet den Audit-Eintrag nach dem Bewertungsfenster;
    daraus folgt der Status.

    **`low` wird nicht automatisch entschieden.** „Messbar wenig" kann eine Erwartung erfüllen
    („der Peak bleibt unter 72 %") oder verfehlen — das hängt an der Erwartung und nicht an
    der Zahl. Dann bleibt die Empfehlung auf `executed`, mit einer Notiz, und der Mensch
    urteilt. Sie automatisch als Erfolg zu zählen wäre die bequeme und falsche Antwort:
    danach wäre die Statistik aus §55 nach oben verzerrt, und niemand wüsste um wie viel.
    """
    from automation.models import AuditEntry

    rows = (
        await session.scalars(
            select(Recommendation).where(
                Recommendation.status == Status.EXECUTED,
                Recommendation.audit_entry_id.is_not(None),
            )
        )
    ).all()
    if not rows:
        return []

    ids = [row.audit_entry_id for row in rows]
    judged = {
        entry.id: (entry.effectiveness, dict(entry.effect))
        for entry in (
            await session.scalars(
                select(AuditEntry).where(
                    AuditEntry.id.in_(ids), AuditEntry.effectiveness.is_not(None)
                )
            )
        ).all()
    }

    changed: list[Recommendation] = []
    for row in rows:
        found = judged.get(row.audit_entry_id or "")
        if found is None:
            continue
        effectiveness, effect = found
        value = str(effectiveness)
        if value in MEASURED_SUCCESS:
            target = Status.SUCCESSFUL
        elif value in MEASURED_FAILURE:
            target = Status.UNSUCCESSFUL
        else:
            # `low`: gemessen, aber nicht eindeutig. Die Notiz sagt es, der Status bleibt.
            row.status_note = (
                f"Gemessene Wirkung: gering ({_describe_effect(effect)}). Ob das Ihre "
                f"Erwartung erfüllt, entscheiden Sie."
            )
            continue

        change_status(
            row,
            target=target,
            now=now,
            note=f"Gemessene Wirkung: {value} ({_describe_effect(effect)}).",
        )
        changed.append(row)

    if changed:
        await session.flush()
        log.info("Empfehlungen bewertet", extra={"anzahl": len(changed)})
    return changed


def _describe_effect(effect: dict[str, Any]) -> str:
    """Die Wirkung in einem Satzteil — mit Zahlen, wie überall in diesem Projekt."""
    quantity = effect.get("quantity")
    before, after = effect.get("before"), effect.get("after")
    if quantity is None or before is None or after is None:
        return "keine Messwerte zum Vergleich"
    return f"{quantity} {float(before):.1f} → {float(after):.1f}"


# ── Autopilot (§3 Level 4 und 5, WP-023c) ─────────────────────────────────────

AUTOPILOT_MIN_LEVEL = 4
"""Ab welchem Level die Anlage **selbst** ausführt (§3).

Level 4 ist „Guarded Autopilot: AI handelt selbst innerhalb definierter Wertebereiche". Der
Aktor ist dann `ai`, und die Safety Policy lässt ihn genau ab hier zu
(`ALLOWED_ACTORS_BY_LEVEL`) — die Tabelle war von Anfang an so gebaut.
"""

GUARDED_RANGE_REQUIRED_UNTIL = 5
"""Bis zu welchem Level ein **ausdrücklich gesetzter** Bereich Pflicht ist.

**Die Unterscheidung zwischen Level 4 und 5, wie dieses Projekt sie liest.** §3 nennt für
Level 4 „innerhalb definierter Wertebereiche" und gibt Beispiele: „Exhaust allowed range
30–75 %, Humidifier 0–40 %, Light 60–100 %". Das Wort **definiert** ist die Bedingung: ohne
gesetzten Bereich für dieses Gerät handelt die Anlage auf Level 4 **nicht**. Sonst wäre
„Guarded Autopilot" dasselbe wie „Full Autopilot" mit anderem Namen, und die Stufe wäre ohne
Inhalt.

Auf Level 5 („System steuert weitgehend selbstständig; Benutzer setzt Zielwerte, Bereiche,
Phase, Prioritäten, Sicherheitsgrenzen") reichen die allgemeinen Grenzen: die Gerätegrenzen
(§10) und die Sicherheitsgrenzen des Grows (§34). Sie gelten ohnehin und werden von der Policy
geprüft — auf Level 5 sind sie das Netz, auf Level 4 zusätzlich der Bereich.
"""


@dataclass(frozen=True, slots=True)
class AutopilotResult:
    """Was der Autopilot getan und was er gelassen hat.

    **Beides gehört protokolliert.** „Die Anlage hat nichts getan" ist bei einer Autonomie
    von Level 4 eine Aussage, die jemand nachvollziehen will — und „warum nicht" ist die
    Frage, die dann kommt.
    """

    executed: list[Recommendation]
    skipped: list[tuple[Recommendation, str]]


async def autopilot(
    session: AsyncSession,
    *,
    grow_id: str,
    gateway: Any,
    now: datetime,
    level: int,
    safety_limits: JsonDict,
) -> AutopilotResult:
    """Führt offene Empfehlungen selbst aus (§3, Level 4 und 5).

    **Der Status springt über `accepted`.** Eine automatisch ausgeführte Empfehlung wurde von
    niemandem angenommen — `accepted` behält seine Bedeutung: **ein Mensch hat zugesagt.**
    Deshalb geht sie direkt von `new` auf `executed`, und die Notiz sagt, dass die Anlage es
    war. So bleibt die Auswertung aus §55 lesbar: „von Hand freigegeben" und „selbst
    ausgeführt" sind zwei verschiedene Dinge, und wer sie in einer Statistik vermischt, kann
    sie nicht mehr trennen.

    **Nur mit gesetztem Bereich** (Level 4, siehe `GUARDED_RANGE_REQUIRED_UNTIL`) und **nur
    innerhalb** davon. Eine Aktion, die die Policy erst begrenzen müsste, wird nicht
    ausgeführt: begrenzt schaltet sie etwas anderes, als die Empfehlung sagt, und dann stimmt
    ihre Erwartung nicht mehr. Sie bleibt liegen — für einen Menschen.

    **Und nur innerhalb der Frist der Aktion.** Das ist die Antwort auf die Frage, die vor
    diesem Paket im Workplan stand: was passiert mit einer Empfehlung, die niemand ansieht?
    Auf Level 4 wird sie nicht irgendwann ausgeführt, sondern nur, solange sie gilt.
    Danach entsteht beim nächsten Lauf eine neue, wenn die Lage noch dieselbe ist.
    """
    from automation.safety import Actor, ActuationRequest, SafetyLimits

    if level < AUTOPILOT_MIN_LEVEL:
        return AutopilotResult(executed=[], skipped=[])

    limits = SafetyLimits.model_validate(dict(safety_limits))
    rows = (
        await session.scalars(
            select(Recommendation).where(
                Recommendation.grow_id == grow_id,
                Recommendation.status == Status.NEW,
                Recommendation.proposed_action.is_not(None),
            )
        )
    ).all()

    executed: list[Recommendation] = []
    skipped: list[tuple[Recommendation, str]] = []
    for row in rows:
        action = Action.from_json(dict(row.proposed_action or {}))
        if now > action.valid_until:
            skipped.append((row, "die Aktion ist nicht mehr aktuell"))
            continue

        configured = limits.device_ranges.get(action.device_id)
        if configured is None and level < GUARDED_RANGE_REQUIRED_UNTIL:
            skipped.append(
                (
                    row,
                    f"für {action.device_id} ist kein erlaubter Bereich gesetzt — auf "
                    f"Level {level} handelt die Anlage nur innerhalb eines gesetzten "
                    f"Bereichs (§3)",
                )
            )
            continue
        if configured is not None and not (
            configured.minimum <= action.output <= configured.maximum
        ):
            skipped.append(
                (
                    row,
                    f"{action.output:g} % liegt ausserhalb des erlaubten Bereichs "
                    f"{configured.minimum:g}–{configured.maximum:g} %",
                )
            )
            continue

        result = await gateway.apply(
            ActuationRequest(
                device_id=action.device_id,
                output=action.output,
                actor=Actor.AI,
                reason=f"Autopilot (Level {level}): {row.title}",
                duration_s=action.duration_s,
                observations=dict(row.relevant_data),
                confidence=row.confidence,
                reads_measurements=True,
                quantity=action.quantity,
            )
        )
        if not result.executed:
            grund = result.decision.describe() if result.decision is not None else result.error
            skipped.append((row, grund or "nicht ausgeführt"))
            continue

        row.audit_entry_id = result.audit_id
        row.executed_at = now
        change_status(
            row,
            target=Status.EXECUTED,
            now=now,
            note=(
                f"Von der Anlage ausgeführt (Autonomie-Level {level}): {action.device_id} "
                f"auf {result.applied:g} % für {action.duration_s // 60} Minuten. "
                f"Niemand hat zugestimmt — das ist auf diesem Level so vorgesehen (§3)."
            ),
        )
        executed.append(row)

    if executed or skipped:
        await session.flush()
        log.info(
            "Autopilot",
            extra={
                "grow": grow_id,
                "level": level,
                "ausgefuehrt": len(executed),
                "liegengelassen": [grund for _, grund in skipped],
            },
        )
    return AutopilotResult(executed=executed, skipped=skipped)


# ── Schattenprotokoll (WP-494) ─────────────────────────────────────────────────

SHADOW_LEVELS = (4, 5)
"""Die beiden Stufen, für die die Vorschau läuft — dieselben wie beim echten Autopiloten."""

SHADOW_EVENT_TYPE = "autopilot_shadow"


@dataclass(frozen=True, slots=True)
class ShadowAction:
    """Eine einzelne Zeile der Vorschau — Titel der Empfehlung plus Alltagssprache, warum."""

    title: str
    note: str


@dataclass(frozen=True, slots=True)
class ShadowLevelResult:
    level: int
    would_execute: list[ShadowAction]
    would_skip: list[ShadowAction]


async def shadow_autopilot(
    session: AsyncSession,
    *,
    grow_id: str,
    gateway: Any,
    now: datetime,
    real_level: int,
    safety_limits: JsonDict,
) -> list[ShadowLevelResult]:
    """Zeigt, was der Autopilot auf Stufe 4 und 5 mit den gerade offenen Empfehlungen täte,
    während tatsächlich eine niedrigere Stufe läuft (WP-494, §3).

    **Schaltet nichts.** Läuft dieselben Vorfilter wie `autopilot()` und danach dieselbe
    Sicherheitsprüfung über `ActuationGateway.preview` — aber ohne Treiberaufruf, ohne
    Protokoll-Eintrag und ohne den Status einer Empfehlung zu ändern. Nur unterhalb
    `AUTOPILOT_MIN_LEVEL` sinnvoll: ab dort tut der echte Autopilot das bereits.
    """
    from automation.safety import Actor, ActuationRequest, SafetyLimits

    if not (1 <= real_level < AUTOPILOT_MIN_LEVEL):
        return []

    limits = SafetyLimits.model_validate(dict(safety_limits))
    rows = (
        await session.scalars(
            select(Recommendation).where(
                Recommendation.grow_id == grow_id,
                Recommendation.status == Status.NEW,
                Recommendation.proposed_action.is_not(None),
            )
        )
    ).all()

    results: list[ShadowLevelResult] = []
    for virtual_level in SHADOW_LEVELS:
        would_execute: list[ShadowAction] = []
        would_skip: list[ShadowAction] = []
        for row in rows:
            action = Action.from_json(dict(row.proposed_action or {}))
            if now > action.valid_until:
                would_skip.append(
                    ShadowAction(row.title, "Der Vorschlag ist inzwischen nicht mehr aktuell.")
                )
                continue

            configured = limits.device_ranges.get(action.device_id)
            if configured is None and virtual_level < GUARDED_RANGE_REQUIRED_UNTIL:
                would_skip.append(
                    ShadowAction(
                        row.title,
                        "Dafür wäre vorher ein ausdrücklich erlaubter Bereich für dieses "
                        "Gerät nötig gewesen — den gibt es noch nicht.",
                    )
                )
                continue
            if configured is not None and not (
                configured.minimum <= action.output <= configured.maximum
            ):
                would_skip.append(
                    ShadowAction(
                        row.title,
                        "Der vorgeschlagene Wert liegt ausserhalb dessen, was für dieses "
                        "Gerät erlaubt wäre.",
                    )
                )
                continue

            decision = await gateway.preview(
                ActuationRequest(
                    device_id=action.device_id,
                    output=action.output,
                    actor=Actor.AI,
                    reason=f"Schattenprotokoll: {row.title}",
                    duration_s=action.duration_s,
                    observations=dict(row.relevant_data),
                    confidence=row.confidence,
                    reads_measurements=True,
                    quantity=action.quantity,
                ),
                autonomy_level=virtual_level,
            )
            if not decision.allowed:
                would_skip.append(
                    ShadowAction(row.title, "Die Sicherheitsprüfung hätte das nicht zugelassen.")
                )
                continue

            would_execute.append(ShadowAction(row.title, "Hätte die Anlage selbst umgesetzt."))
        results.append(ShadowLevelResult(virtual_level, would_execute, would_skip))
    return results


def _shadow_payload(real_level: int, results: list[ShadowLevelResult]) -> JsonDict:
    """Was im `GrowEvent.payload` landet — technisch, für Auswertung/Fehlersuche.

    Bewusst getrennt von `title`/`note`: die sind für den Betreiber, das hier ist für eine
    spätere Analyse (§55) oder eine Fehlersuche."""
    return {
        "real_level": real_level,
        "levels": {
            str(result.level): {
                "would_execute": [action.title for action in result.would_execute],
                "would_skip": [
                    {"title": action.title, "reason": action.note} for action in result.would_skip
                ],
            }
            for result in results
        },
    }


def _shadow_text(results: list[ShadowLevelResult]) -> tuple[str, str] | None:
    """Baut Titel und Fliesstext für den Betreiber — in Alltagssprache, ohne Fachbegriffe.

    `None`, wenn es nichts zu berichten gibt (keine Empfehlung hätte irgendwo etwas bewirkt).
    """
    by_level = {result.level: result for result in results}
    cautious = by_level.get(4)
    open_ended = by_level.get(5)
    cautious_titles = [action.title for action in cautious.would_execute] if cautious else []
    open_titles = [action.title for action in open_ended.would_execute] if open_ended else []
    only_with_more_freedom = [title for title in open_titles if title not in cautious_titles]

    if not cautious_titles and not only_with_more_freedom:
        return None

    lines: list[str] = []
    if cautious_titles:
        lines.append(
            "Mit einer vorsichtigen automatischen Freigabe hätte die Anlage gerade selbst "
            "gehandelt: " + "; ".join(cautious_titles) + "."
        )
    if only_with_more_freedom:
        lines.append(
            "Mit noch mehr Freiraum hätte sie zusätzlich auch das hier selbst erledigt: "
            + "; ".join(only_with_more_freedom)
            + "."
        )
    title = "Was die Automatik gerade selbst erledigt hätte"
    return title, " ".join(lines)


async def record_shadow_autopilot(
    session: AsyncSession,
    *,
    grow_id: str,
    now: datetime,
    real_level: int,
    results: list[ShadowLevelResult],
) -> bool:
    """Legt das Schattenprotokoll-Ereignis an — aber nur, wenn sich gegenüber dem letzten
    Lauf etwas geändert hat (WP-494).

    Ohne diese Prüfung entstünde bei jedem zehnminütigen Insight-Zyklus ein neues Ereignis,
    solange dieselbe offene Empfehlung liegen bleibt — eine Timeline, die alle zehn Minuten
    dieselbe Zeile wiederholt, ist keine, die noch jemand liest.

    Gibt zurück, ob ein Ereignis angelegt wurde.
    """
    from grow.models import EventSource, GrowEvent

    payload = _shadow_payload(real_level, results)
    text = _shadow_text(results)

    last = await session.scalar(
        select(GrowEvent)
        .where(GrowEvent.grow_id == grow_id, GrowEvent.type == SHADOW_EVENT_TYPE)
        .order_by(GrowEvent.occurred_at.desc())
        .limit(1)
    )
    last_payload = dict(last.payload).get("levels") if last is not None else None
    if text is None:
        return False
    if last_payload == payload["levels"]:
        return False

    title, note = text
    session.add(
        GrowEvent(
            grow_id=grow_id,
            occurred_at=now,
            type=SHADOW_EVENT_TYPE,
            source=EventSource.AI,
            title=title,
            note=note,
            payload=payload,
        )
    )
    await session.flush()
    return True
