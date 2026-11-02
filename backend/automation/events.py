"""Events der Automations-Domäne (Spec §56, §44).

Das Actuation Gateway schreibt jede Aktion ins Audit Log — auch begrenzte und
blockierte (ADR-0004). Bis WP-016a blieb das dort: sichtbar erst beim nächsten
Abfragen. Für eine Oberfläche, die einen Schaltvorgang zeigen soll, ist das zu spät.

Das Event trägt die Kennfelder und die **Audit-ID**, nicht die Begründung im Volltext.
Wer die Erklärung braucht, holt den Eintrag über `GET /audit` — die Begründung dafür
steht in ADR-0007.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from core.events import Event


@dataclass(frozen=True, kw_only=True)
class ActionExecuted(Event):
    """Eine Aktion hat das Gateway durchlaufen.

    **Auch wenn sie blockiert wurde.** Das ist der Punkt: „warum passiert nichts" ist
    die häufigste Frage an eine Automation (Spec §2), und eine blockierte Aktion ist
    eine Antwort darauf. Sie stillschweigend nicht zu melden wäre derselbe Fehler wie
    sie stillschweigend nicht zu protokollieren.
    """

    name: ClassVar[str] = "automation.action_executed"

    device_id: str
    outcome: str
    """`applied`, `clamped`, `blocked` oder `failed` — wie im Audit Log (§56)."""

    actor: str
    requested: float
    applied: float | None = None
    audit_id: str | None = None
    automation_name: str | None = None


@dataclass(frozen=True, kw_only=True)
class RuleEvaluationFailing(Event):
    """Eine Regel scheitert seit mehreren aufeinanderfolgenden Zyklen an derselben
    Ausnahme (WP-456b, Anlass WP-381).

    `evaluate_rules()` (`engine.py`) fängt eine unerwartete Ausnahme je Regel ab, damit
    sie nicht den ganzen Automationslauf des Grows mitreisst (`Skip.EVALUATION_ERROR`)
    — aber bis WP-456b meldete das **niemandem** etwas: nur `log.exception` und ein
    Eintrag im Auswertungsergebnis, das nirgends aufgehoben wird. Der Live-Vorfall lief
    20 Stunden mit 4818 Fehlschlägen, bevor er auffiel. Dieses Event ist die fehlende
    Meldung — nach demselben Muster wie `devices.events.DeviceHealthChanged`.
    """

    name: ClassVar[str] = "automation.rule_evaluation_failing"

    automation_id: str
    automation_name: str
    detail: str


@dataclass(frozen=True, kw_only=True)
class RuleEvaluationRecovered(Event):
    """Eine zuvor als dauerhaft fehlschlagend gemeldete Regel wertet wieder aus.

    Getrennt von `RuleEvaluationFailing`, aus demselben Grund wie
    `alerts.events.AlertResolved`/`AlertRaised`: eine Oberfläche soll auf „vorbei"
    anders reagieren als auf „neu".
    """

    name: ClassVar[str] = "automation.rule_evaluation_recovered"

    automation_id: str
    automation_name: str


@dataclass(frozen=True, kw_only=True)
class RuleActionBlocked(Event):
    """Der Vorschlag einer Regel wird seit mehreren Zyklen in Folge von der Safety
    Policy abgelehnt (WP-461, Anschluss an WP-456b).

    `evaluate_rules()` erkennt nur Kombinationskonflikte und Auswertungsfehler
    (WP-456a/b) — eine Regel, die sauber auswertet und deren Vorschlag jeden Zyklus
    unverändert an `Verdict.BLOCK` scheitert (z. B. eine Sicherheitsgrenze, die eine
    andere Regel nie erreichen lässt, oder ein Autonomie-Level, das die Regel gar nicht
    ausführen darf), blieb bis hierher unbemerkt: das Gateway protokolliert jeden
    Fehlschlag einzeln im Audit Log (ADR-0004), aber nichts fasst „das schon wieder"
    zusammen. `AlertSettings.notify_blocked_actions` existierte dafür bereits als
    Einstellung, hatte aber keine Wirkung — dieses Event ist ihr fehlender Auslöser.
    """

    name: ClassVar[str] = "automation.rule_action_blocked"

    automation_id: str
    automation_name: str
    detail: str


@dataclass(frozen=True, kw_only=True)
class RuleActionBlockedRecovered(Event):
    """Eine zuvor als dauerhaft blockiert gemeldete Regel wird wieder ausgeführt."""

    name: ClassVar[str] = "automation.rule_action_blocked_recovered"

    automation_id: str
    automation_name: str


@dataclass(frozen=True, kw_only=True)
class ControllerTargetUnreachable(Event):
    """Ein stetiger Regler steht seit längerem am Anschlag, ohne sein Ziel zu erreichen
    (WP-467, Anlass WP-466).

    Anders als bei `RuleActionBlocked` hält niemand die Regel auf: sie darf schalten, sie
    schaltet, und trotzdem ändert sich nichts mehr. Die Stellgrösse ist am Ende ihrer
    Wirkung — eine Abluft kann ein Zelt nicht unter „Raumtemperatur + Lampenlast" kühlen,
    ein Befeuchter nicht über die Feuchte der angesaugten Luft heben. Der Zielwert ist
    dann nicht falsch eingestellt, sondern mit **diesem Gerät** unerreichbar, und das ist
    eine Nachricht an den Menschen, keine, die die Anlage selbst beantworten kann.

    Der Anlass steht in WP-466: die Abluft lief 15 Stunden auf 100 % für 0,17 K, und
    aufgefallen ist das nur, weil der Betreiber den Lüfter gehört hat. Kein Alarm, kein
    Audit-Eintrag (den gibt es nur bei Änderung), nichts.
    """

    name: ClassVar[str] = "automation.controller_target_unreachable"

    automation_id: str
    automation_name: str
    device_id: str
    detail: str


@dataclass(frozen=True, kw_only=True)
class ControllerTargetReached(Event):
    """Ein zuvor als „Ziel unerreichbar" gemeldeter Regler kommt wieder aus dem Anschlag
    heraus — die Umgebung hat sich geändert (Nacht, Lampe aus, kühlerer Tag) oder jemand
    hat den Zielwert angepasst."""

    name: ClassVar[str] = "automation.controller_target_reached"

    automation_id: str
    automation_name: str
    device_id: str
