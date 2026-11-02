"""Grow-spezifischer Digital Twin und adaptive Regelung (Spec §50–§52, §54).

Die Quelle ist nicht das Sprachmodell und auch keine zweite Wirkungsmessung. WP-013
schreibt an jeden ausgeführten Audit-Eintrag die tatsächlich gemessene Änderung. Dieses
Modul lernt daraus je Grow, Gerät und Messgröße die Antwort auf einen Prozentpunkt
Ausgangsänderung.

Der robuste Median ist Absicht: eine offene Tür, ein gegossener Topf oder ein Lichtwechsel
kann während eines 15-Minuten-Fensters stärker wirken als der Aktor. Ein Mittelwert würde
diesen einzelnen fremden Einfluss als Eigenschaft des Geräts speichern. Median plus MAD
nennt neben dem erwarteten Effekt auch, wie uneinig die Vorgeschichte ist.

Die Modellzeile ist zugleich die strukturierte AI Memory aus §54 für diesen Befund. Sie
trägt Subjekt, Zahl, Stichproben, Unsicherheit, Zeitraum und Verfahrensversion. Freier
Konversationstext wäre dafür die falsche Wahrheit.

Adaptive Control erzeugt weiterhin nur einen ``ProposedAction``. Es mischt den statischen
PID-Vorschlag höchstens zur Hälfte mit dem aus der gelernten Wirkung hergeleiteten Ausgang.
Danach bleibt der unveränderte Pfad Automation → Safety Policy → Actuation Gateway → Treiber
(ADR-0004). Ein Modell kann also weder eine Grenze umgehen noch selbst Hardware ansprechen.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from statistics import median
from typing import cast

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, UniqueConstraint, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from automation.effects import EffectExpectation
from automation.engine import ProposedAction
from automation.models import ActionOutcome, AuditEntry, SubjectType
from core.database import Base
from core.models import Timestamped, UUIDPrimaryKey

MIN_MODEL_SAMPLES = 4
"""Unter vier Aktionen gibt es keine gelernte Aussage.

Eine einzelne Aktion ist ein Ereignis, zwei können derselbe Fremdeinfluss sein, drei zeigen
noch keine Wiederholung. Vier ist dieselbe Untergrenze, ab der der bestehende Insight für
wirkungslose Aktionen überhaupt eine Häufung behauptet (WP-020b).
"""

MIN_OUTPUT_CHANGE = 1.0
"""Kleinere Änderungen tragen zu viel Rundungs- und Sensorrauschen pro Prozentpunkt."""

MODEL_METHOD = "median_effect_v1"
SUPPORTED_QUANTITIES: frozenset[str] = frozenset({"temperature", "humidity", "vpd"})


@dataclass(frozen=True, slots=True)
class EffectSample:
    at: datetime
    output_change: float
    delta: float


@dataclass(frozen=True, slots=True)
class FittedEffect:
    effect_per_output: float
    dispersion: float
    uncertainty: float
    samples: int
    window_from: datetime
    window_to: datetime


def fit_effect_model(samples: Sequence[EffectSample]) -> FittedEffect | None:
    """Robuste Wirkung je Prozentpunkt aus gemessenen Aktionen.

    Nicht-endliche Werte und praktisch unveränderte Ausgänge sind keine Stichproben. Die
    Unsicherheit ist der robuste Standardfehler ``1.4826 * MAD / sqrt(n)``. Null ist dabei
    eine ehrliche mögliche Antwort: identische simulierte Wirkungen streuen nicht.
    """
    usable = [
        sample
        for sample in samples
        if math.isfinite(sample.delta)
        and math.isfinite(sample.output_change)
        and abs(sample.output_change) >= MIN_OUTPUT_CHANGE
    ]
    if len(usable) < MIN_MODEL_SAMPLES:
        return None

    slopes = [sample.delta / sample.output_change for sample in usable]
    center = float(median(slopes))
    mad = float(median(abs(value - center) for value in slopes))
    dispersion = 1.4826 * mad
    uncertainty = dispersion / math.sqrt(len(slopes))
    moments = [sample.at for sample in usable]
    return FittedEffect(
        effect_per_output=center,
        dispersion=dispersion,
        uncertainty=uncertainty,
        samples=len(usable),
        window_from=min(moments),
        window_to=max(moments),
    )


class DigitalTwinEffect(Base, UUIDPrimaryKey, Timestamped):
    """Strukturierte Grow-Memory für eine gelernte Gerätewirkung (§50, §54)."""

    __tablename__ = "digital_twin_effect"
    __table_args__ = (
        UniqueConstraint("grow_id", "device_id", "quantity", name="uq_digital_twin_effect_subject"),
    )

    grow_id: Mapped[str] = mapped_column(
        ForeignKey("grow.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_id: Mapped[str] = mapped_column(String(120), nullable=False)
    """Absichtlich kein Fremdschlüssel: die gelernte Geschichte überlebt das Gerät.

    Ein Gerät mit Historie lässt sich nur ausdrücklich löschen (WP-043). Danach soll der
    Grow trotzdem noch erklären können, was mit diesem Gerät gemessen wurde.
    """

    quantity: Mapped[str] = mapped_column(String(64), nullable=False)
    effect_per_output: Mapped[float] = mapped_column(Float, nullable=False)
    dispersion: Mapped[float] = mapped_column(Float, nullable=False)
    uncertainty: Mapped[float] = mapped_column(Float, nullable=False)
    samples: Mapped[int] = mapped_column(Integer, nullable=False)
    window_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_to: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    method: Mapped[str] = mapped_column(String(32), default=MODEL_METHOD, nullable=False)

    def expected_delta(self, output_change: float) -> float:
        return self.effect_per_output * output_change

    def expected_uncertainty(self, output_change: float) -> float:
        return self.uncertainty * abs(output_change)

    @property
    def confidence(self) -> float:
        return _confidence(self.effect_per_output, self.uncertainty, self.samples)

    def snapshot(self) -> ModelSnapshot:
        return ModelSnapshot.from_row(self)


@dataclass(frozen=True, slots=True)
class ModelSnapshot:
    """Datenbankfreie Modellansicht für Regler- und Simulationstests."""

    id: str
    grow_id: str
    device_id: str
    quantity: str
    effect_per_output: float
    dispersion: float
    uncertainty: float
    samples: int
    window_from: datetime
    window_to: datetime
    computed_at: datetime
    method: str

    @classmethod
    def from_row(cls, row: DigitalTwinEffect) -> ModelSnapshot:
        return cls(
            id=row.id,
            grow_id=row.grow_id,
            device_id=row.device_id,
            quantity=row.quantity,
            effect_per_output=row.effect_per_output,
            dispersion=row.dispersion,
            uncertainty=row.uncertainty,
            samples=row.samples,
            window_from=row.window_from,
            window_to=row.window_to,
            computed_at=row.computed_at,
            method=row.method,
        )

    def expected_delta(self, output_change: float) -> float:
        return self.effect_per_output * output_change

    def expected_uncertainty(self, output_change: float) -> float:
        return self.uncertainty * abs(output_change)

    @property
    def confidence(self) -> float:
        return _confidence(self.effect_per_output, self.uncertainty, self.samples)


def _confidence(effect: float, uncertainty: float, samples: int) -> float:
    """Transparente Gewichtung, keine behauptete Wahrscheinlichkeit.

    Zwölf Aktionen liefern die volle Stütze. Relative Unsicherheit zieht sie ab. Die Zahl
    wird nur als Mischanteil und sichtbare Modellgüte verwendet, nie als Safety-Grenze.
    """
    support = min(1.0, samples / 12.0)
    scale = abs(effect)
    if scale <= 1e-9:
        return 0.0
    precision = max(0.0, 1.0 - min(1.0, uncertainty / scale))
    return round(support * precision, 4)


async def _grouped_samples(
    session: AsyncSession, grow_id: str
) -> dict[tuple[str, str], list[EffectSample]]:
    """Bewertete Audit-Einträge dieses Grows, gruppiert nach Gerät und Messgröße.

    Gemeinsame Grundlage für ``learn()`` (nur Gruppen ab ``MIN_MODEL_SAMPLES``) und
    ``candidate_groups()`` (auch die noch nicht modellfähigen Gruppen darunter).
    """
    entries = (
        await session.scalars(
            select(AuditEntry)
            .where(
                AuditEntry.grow_id == grow_id,
                AuditEntry.subject_type == SubjectType.DEVICE,
                AuditEntry.outcome.in_((ActionOutcome.APPLIED, ActionOutcome.CLAMPED)),
                AuditEntry.effectiveness.is_not(None),
            )
            .order_by(AuditEntry.occurred_at)
        )
    ).all()

    grouped: defaultdict[tuple[str, str], list[EffectSample]] = defaultdict(list)
    for entry in entries:
        effect = dict(entry.effect)
        quantity = effect.get("quantity")
        delta = _number(effect.get("delta"))
        output_change = _number(effect.get("output_change"))
        if (
            not isinstance(quantity, str)
            or quantity not in SUPPORTED_QUANTITIES
            or delta is None
            or output_change is None
        ):
            continue
        grouped[(entry.subject_id, quantity)].append(
            EffectSample(
                at=entry.occurred_at,
                output_change=output_change,
                delta=delta,
            )
        )
    return grouped


@dataclass(frozen=True, slots=True)
class CandidateGroup:
    """Ein Gerät/Messgrößen-Paar mit Aktionen, aber (noch) ohne gelerntes Modell.

    Grundlage für die im Konzept (`ERFAHRUNG_UX_KONZEPT.md`, Abschnitt 4) geforderte
    Lernfortschrittsanzeige "3 von mindestens 4 Aktionen" — ohne dieses Zwischenergebnis
    verschwindet die Information nach `learn()` spurlos, weil nur gefittete Modelle
    gespeichert werden.
    """

    device_id: str
    quantity: str
    samples: int
    needed: int


async def candidate_groups(session: AsyncSession, grow_id: str) -> list[CandidateGroup]:
    """Gerät/Messgrößen-Paare mit brauchbaren, aber noch nicht ausreichenden Aktionen."""
    grouped = await _grouped_samples(session, grow_id)
    result: list[CandidateGroup] = []
    for (device_id, quantity), values in grouped.items():
        usable = [
            sample
            for sample in values
            if math.isfinite(sample.delta)
            and math.isfinite(sample.output_change)
            and abs(sample.output_change) >= MIN_OUTPUT_CHANGE
        ]
        if 0 < len(usable) < MIN_MODEL_SAMPLES:
            result.append(
                CandidateGroup(
                    device_id=device_id,
                    quantity=quantity,
                    samples=len(usable),
                    needed=MIN_MODEL_SAMPLES,
                )
            )
    return sorted(result, key=lambda group: (group.device_id, group.quantity))


@dataclass(frozen=True, slots=True)
class LearnOutcome:
    """Vorher-/Nachher-Ergebnis eines Lernlaufs (`ERFAHRUNG_UX_KONZEPT.md`, Abschnitt 6).

    Der bestehende Endpunkt gab nur den anschliessend aktuellen Schnappschuss zurück; ohne
    diese Gegenüberstellung kann die Oberfläche nicht ehrlich sagen, ob sich überhaupt etwas
    verändert hat.
    """

    models: list[DigitalTwinEffect]
    new: list[tuple[str, str]]
    changed: list[tuple[str, str]]
    unchanged: list[tuple[str, str]]
    removed: list[tuple[str, str]]


async def learn(session: AsyncSession, *, grow_id: str, now: datetime) -> list[DigitalTwinEffect]:
    """Rechnet alle Memories eines Grows aus dem Audit Log neu.

    Das Audit Log bleibt die Quelle. Darum wird nicht inkrementell ein zweiter Zähler
    fortgeschrieben: ein gelöschter oder korrigierter Eintrag muss beim nächsten Lauf auch
    aus dem Modell verschwinden.
    """
    outcome = await learn_with_outcome(session, grow_id=grow_id, now=now)
    return outcome.models


async def learn_with_outcome(session: AsyncSession, *, grow_id: str, now: datetime) -> LearnOutcome:
    """Wie ``learn()``, liefert zusätzlich das Vorher-/Nachher-Ergebnis je Gruppe."""
    grouped = await _grouped_samples(session, grow_id)

    fitted = {
        key: model
        for key, values in grouped.items()
        if (model := fit_effect_model(values)) is not None
    }
    existing = list(
        (
            await session.scalars(
                select(DigitalTwinEffect).where(DigitalTwinEffect.grow_id == grow_id)
            )
        ).all()
    )
    by_key = {(row.device_id, row.quantity): row for row in existing}

    removed: list[tuple[str, str]] = []
    for key, row in by_key.items():
        if key not in fitted:
            removed.append(key)
            await session.delete(row)

    new: list[tuple[str, str]] = []
    changed: list[tuple[str, str]] = []
    unchanged: list[tuple[str, str]] = []
    written: list[DigitalTwinEffect] = []
    for (device_id, quantity), model in sorted(fitted.items()):
        key = (device_id, quantity)
        stored = by_key.get(key)
        if stored is None:
            stored = DigitalTwinEffect(
                grow_id=grow_id,
                device_id=device_id,
                quantity=quantity,
                effect_per_output=model.effect_per_output,
                dispersion=model.dispersion,
                uncertainty=model.uncertainty,
                samples=model.samples,
                window_from=model.window_from,
                window_to=model.window_to,
                computed_at=now,
                method=MODEL_METHOD,
            )
            session.add(stored)
            new.append(key)
        else:
            same = stored.samples == model.samples and math.isclose(
                stored.effect_per_output, model.effect_per_output, abs_tol=1e-9
            )
            stored.effect_per_output = model.effect_per_output
            stored.dispersion = model.dispersion
            stored.uncertainty = model.uncertainty
            stored.samples = model.samples
            stored.window_from = model.window_from
            stored.window_to = model.window_to
            stored.computed_at = now
            stored.method = MODEL_METHOD
            (unchanged if same else changed).append(key)
        written.append(stored)

    await session.flush()
    return LearnOutcome(
        models=written, new=new, changed=changed, unchanged=unchanged, removed=removed
    )


def adapt_action(action: ProposedAction, model: ModelSnapshot) -> ProposedAction:
    """Mischt einen PID-Vorschlag mit der gelernten Wirkung.

    Ein Modell mit falschem Vorzeichen, hoher Unsicherheit oder anderer Messgröße wird nicht
    benutzt. Das ist kein Fehlerzustand: der statische, getestete PID bleibt der Rückfall.
    """
    trigger = action.inputs.get("trigger")
    current = _number(action.inputs.get("trigger_value"))
    target = _number(action.inputs.get("target"))
    if trigger != model.quantity or current is None or target is None:
        return action

    confidence = model.confidence
    if confidence <= 0.0 or abs(model.effect_per_output) <= 1e-9:
        return action

    desired_delta = target - current
    learned_change = desired_delta / model.effect_per_output
    pid_change = action.change
    if abs(learned_change) < 0.01 or abs(pid_change) < 0.01:
        return action
    if math.copysign(1.0, learned_change) != math.copysign(1.0, pid_change):
        # Modell und konfigurierte Regler-Richtung widersprechen sich. Ein lernender Regler
        # darf diesen Konflikt nicht heimlich entscheiden.
        return action

    minimum = _number(action.inputs.get("adaptive_min_output"))
    maximum = _number(action.inputs.get("adaptive_max_output"))
    low = 0.0 if minimum is None else minimum
    high = 100.0 if maximum is None else maximum
    learned_output = min(max(action.from_output + learned_change, low), high)

    # Der statische PID behält mindestens die Hälfte. Das Modell bekommt erst mit wachsender
    # Stichprobe und kleiner Unsicherheit Gewicht; es ersetzt keine getestete Regelung auf
    # einen Schlag.
    weight = min(0.5, confidence * 0.5)
    output = round((1.0 - weight) * action.output + weight * learned_output, 2)
    output = min(max(output, low), high)
    if abs(output - action.output) < 0.01:
        return action

    output_change = output - action.from_output
    expected = model.expected_delta(output_change)
    uncertainty = model.expected_uncertainty(output_change)
    inputs = {
        **action.inputs,
        "digital_twin_model_id": model.id,
        "digital_twin_method": model.method,
        "digital_twin_samples": model.samples,
        "digital_twin_effect_per_output": round(model.effect_per_output, 6),
        "digital_twin_uncertainty_per_output": round(model.uncertainty, 6),
        "digital_twin_expected_delta": round(expected, 4),
        "digital_twin_expected_uncertainty": round(uncertainty, 4),
        "digital_twin_confidence": confidence,
        "digital_twin_weight": round(weight, 4),
        "pid_output_before_adaptation": action.output,
    }
    reason = (
        f"{action.reason} · Digital Twin {model.samples} Aktionen, "
        f"erwartet {expected:+.2f} ± {uncertainty:.2f} {model.quantity}"
    )
    return replace(action, output=output, power=output > 0.0, reason=reason, inputs=inputs)


class DigitalTwinActionAdapter:
    """Datenbankgebundener Adapter für den AutomationScheduler."""

    async def adapt(
        self,
        session: AsyncSession,
        *,
        grow_id: str,
        actions: Sequence[ProposedAction],
    ) -> list[ProposedAction]:
        if not actions:
            return []
        rows = (
            await session.scalars(
                select(DigitalTwinEffect).where(DigitalTwinEffect.grow_id == grow_id)
            )
        ).all()
        models = {(row.device_id, row.quantity): row.snapshot() for row in rows}
        adapted: list[ProposedAction] = []
        for action in actions:
            quantity = action.inputs.get("trigger")
            model = models.get((action.device_id, quantity)) if isinstance(quantity, str) else None
            adapted.append(adapt_action(action, model) if model is not None else action)
        return adapted


async def model_for(
    session: AsyncSession, *, grow_id: str, device_id: str, quantity: str
) -> DigitalTwinEffect | None:
    """Belastbares Modell für eine konkrete Wirkung, oder ``None``."""
    return cast(
        DigitalTwinEffect | None,
        await session.scalar(
            select(DigitalTwinEffect).where(
                DigitalTwinEffect.grow_id == grow_id,
                DigitalTwinEffect.device_id == device_id,
                DigitalTwinEffect.quantity == quantity,
                DigitalTwinEffect.samples >= MIN_MODEL_SAMPLES,
            )
        ),
    )


async def effect_expectation(
    session: AsyncSession,
    grow_id: str,
    device_id: str,
    quantity: str,
    output_change: float,
) -> EffectExpectation | None:
    """Adapter für die bestehende Wirkungsmessung in ``automation.effects``."""
    model = await model_for(
        session,
        grow_id=grow_id,
        device_id=device_id,
        quantity=quantity,
    )
    if model is None:
        return None
    return EffectExpectation(
        model_id=model.id,
        expected_delta=model.expected_delta(output_change),
        uncertainty=model.expected_uncertainty(output_change),
        samples=model.samples,
    )


async def learn_after_effects(
    session: AsyncSession, grow_id: str, now: datetime
) -> list[DigitalTwinEffect]:
    """Signaturadapter für den Hintergrundtask der Wirkungsmessung."""
    return await learn(session, grow_id=grow_id, now=now)


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None
