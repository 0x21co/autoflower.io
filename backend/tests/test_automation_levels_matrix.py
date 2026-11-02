"""Stufenmatrix gegen den Laufzeitcode (WP-378).

`fixtures/automation_levels.json` ist die eine Quelle für Oberfläche, Doku und diesen Test.
Weicht der Code ab, scheitert der Test — nicht erst ein Benutzer mit einer falschen Erklärung.
"""

from __future__ import annotations

import json
from pathlib import Path

from ai.recommendations import (
    AUTOPILOT_MIN_LEVEL,
    EXECUTE_MIN_LEVEL,
    MIN_AUTONOMY_LEVEL,
)
from automation.safety import ALLOWED_ACTORS_BY_LEVEL, Actor

MATRIX = json.loads((Path(__file__).parent / "fixtures" / "automation_levels.json").read_text())[
    "levels"
]


def test_matrix_covers_levels_zero_to_five() -> None:
    assert [row["level"] for row in MATRIX] == [0, 1, 2, 3, 4, 5]


def test_recommendations_are_gated_by_the_documented_level() -> None:
    for row in MATRIX:
        assert row["new_recommendations"] == (row["level"] >= MIN_AUTONOMY_LEVEL)


def test_execution_after_approval_is_gated_by_the_documented_level() -> None:
    for row in MATRIX:
        assert row["execute_after_approval"] == (row["level"] >= EXECUTE_MIN_LEVEL)


def test_ai_acts_only_from_the_autopilot_level() -> None:
    for row in MATRIX:
        assert row["ai_acts"] == (row["level"] >= AUTOPILOT_MIN_LEVEL)
        assert row["ai_acts"] == (Actor.AI in ALLOWED_ACTORS_BY_LEVEL[row["level"]])


def test_rules_act_from_level_one() -> None:
    for row in MATRIX:
        assert row["rules_act"] == (Actor.AUTOMATION in ALLOWED_ACTORS_BY_LEVEL[row["level"]])
