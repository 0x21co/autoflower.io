import assert from "node:assert/strict";
import test from "node:test";
import { RESOLUTION_STEPS, resolutionCheck } from "../lib/insight-resolution.ts";

test("the resolution path stays short and ordered", () => {
  assert.deepEqual(RESOLUTION_STEPS, ["Verstehen", "Prüfen", "Lösen"]);
});

test("every attention kind gets a concrete check without claiming a diagnosis", () => {
  const kinds = ["alert", "recommendation", "forecast", "night", "insight"];
  for (const kind of kinds) {
    const check = resolutionCheck(kind);
    assert.ok(check.question.endsWith("?"));
    assert.ok(check.reason.length > 40);
  }
  assert.match(resolutionCheck("insight").reason, /Korrelation ist noch keine Ursache/);
  assert.match(resolutionCheck("forecast").reason, /noch kein eingetretenes Problem/);
});
