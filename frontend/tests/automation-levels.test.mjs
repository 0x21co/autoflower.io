import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { AUTOMATION_LEVELS, DELETION_LABELS } from "../lib/automation-levels.ts";

// Dieselbe Matrix wie im Backend-Test und in scripts/automation_levels_check.py (WP-378).
const matrix = JSON.parse(
  readFileSync("/backend/tests/fixtures/automation_levels.json", "utf8"),
).levels;

test("Stufen der Oberfläche entsprechen der gemeinsamen Matrix", () => {
  assert.equal(AUTOMATION_LEVELS.length, matrix.length);
  for (const row of matrix) {
    const ui = AUTOMATION_LEVELS[row.level];
    assert.equal(ui.level, row.level);
    assert.equal(ui.newRecommendations, row.new_recommendations, `Stufe ${row.level}`);
    assert.equal(ui.rulesAct, row.rules_act, `Stufe ${row.level}`);
    assert.equal(ui.executeAfterApproval, row.execute_after_approval, `Stufe ${row.level}`);
    assert.equal(ui.aiActs, row.ai_acts, `Stufe ${row.level}`);
  }
});

test("Stufenbezeichnungen behaupten nicht, Stufe 0/1 beendeten die Analyse", () => {
  for (const l of AUTOMATION_LEVELS) {
    assert.ok(!/nur überwachen|Insights/.test(l.label), l.label);
  }
});

test("Löschdialog nennt die analytischen Datenarten ausdrücklich", () => {
  const text = Object.values(DELETION_LABELS).join(" | ");
  for (const wort of [
    "Beobachtungen",
    "Prognosen",
    "Empfehlungen",
    "Wirkungsmodelle",
    "Aktionsprotokoll",
  ]) {
    assert.ok(text.includes(wort), wort);
  }
  assert.ok(!Object.values(DELETION_LABELS).includes("Insights"));
});
