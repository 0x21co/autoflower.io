"""Automatisierungs-Wizard: geführte Regel-Vorschläge (WP-299, Spec §3, §12, §17).

**Kein neuer Rechenweg.** Was hier vorgeschlagen wird, ist dieselbe Rechnung wie der
AI-Modus (`ai_mode.build`) — Phase, Zielwerte, Lichtplan und die vorhandenen Geräte
ergeben einen Regelsatz (`synthesis.synthesize`). Der Unterschied liegt nicht in der
Herleitung, sondern im Besitzverhältnis danach:

* Der **AI-Modus** legt seine Regeln selbst an, hält sie mit der Phase synchron und
  baut sie beim nächsten `rebuild` neu — daran erkennbar, dass ihr Name mit
  `synthesis.RULE_PREFIX` (`ai:`) beginnt (`ai_mode._drop_synthesized`).
* Der **Wizard** schlägt denselben Regelsatz nur vor. Der Benutzer wählt aus, ändert
  Namen und Schwellen im gewohnten Regel-Editor und speichert jede Regel einzeln als
  ganz normale, selbst besessene Automation — genau wie eine von Hand angelegte.

**Warum trotzdem umbenannt wird.** Löschen würde `ai_mode.rebuild()` eine übernommene
Regel nicht — Besitz prüft `_drop_synthesized` über ein Metadatenfeld
(`row.extra["ai_mode"]`), das nur die eigene Anlage des Modus setzt, nicht der Name.
Aber `ai_mode.state()` **zeigt** dem Benutzer jede Regel mit `ai:`-Namen als „das tut
der Modus gerade" an (`row.name.startswith(f"{RULE_PREFIX}:")`) — unabhängig vom
tatsächlichen Besitz. Eine übernommene Vorschlags-Regel bei `ai:` stehen zu lassen,
liesse sie im AI-Modus-Bericht auftauchen, obwohl der Modus sie nie erzeugt hat und
nie anfassen wird. Der Präfixwechsel auf `WIZARD_PREFIX` verhindert diese Verwechslung.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from automation import ai_mode
from automation.rules import Rule
from automation.synthesis import SynthesisResult
from grow.models import Grow

WIZARD_PREFIX = "vorschlag"
"""Namenspräfix eines Wizard-Vorschlags, bis der Benutzer ihn überschreibt.

Bewusst nicht `ai:` (siehe Modulkopf) und bewusst sprechend — eine Regel, die noch
`vorschlag:` heisst, wurde offensichtlich übernommen, ohne dass jemand den Namen
angepasst hat."""


def _rename(rule: Rule) -> Rule:
    _, separator, rest = rule.name.partition(":")
    label = rest if separator else rule.name
    return rule.model_copy(update={"name": f"{WIZARD_PREFIX}:{label}"})


async def suggest(session: AsyncSession, grow: Grow, now: datetime) -> SynthesisResult:
    """Vorgeschlagener Regelsatz für den Wizard — umbenannt, sonst unverändert."""
    result = await ai_mode.build(session, grow, now)
    result.rules = [_rename(rule) for rule in result.rules]
    return result
