import assert from "node:assert/strict";
import test from "node:test";
import { monitoringPresentation } from "../lib/monitoring-presentation.ts";
const data = (states, phase = "seedling") => ({
  overall: "ok",
  phase: { name: phase },
  quantities: states.map((state) => ({ state })),
});
test("only complete assessed readings give an all-clear", () => {
  assert.equal(
    monitoringPresentation(data(["ok"])).titel,
    "Alle gemessenen Werte liegen im Soll.",
  );
  for (const state of ["no_sensor", "stale", "measured", "future_state"]) {
    const result = monitoringPresentation(data(["ok", state]));
    assert.equal(result.vollstaendig, false);
    assert.equal(result.luecken.length, 1);
    assert.equal(result.titel, "Die Einschätzung ist noch nicht vollständig.");
  }
});
test("empty readings and missing phase cannot give an all-clear", () => {
  for (const value of [null, data([]), data(["ok"], null)])
    assert.equal(monitoringPresentation(value).vollstaendig, false);
});
test("deviations come first without hiding missing information", () => {
  const result = monitoringPresentation(data(["ok", "above", "no_sensor", "below"]));
  assert.equal(result.auffaellig.length, 2);
  assert.equal(result.luecken.length, 1);
  assert.equal(result.titel, "Mehrere Messwerte liegen außerhalb des Sollbereichs.");
});
test("failed refresh overrides cached all-clear", () => {
  assert.equal(
    monitoringPresentation(data(["ok"]), true).titel,
    "Die Verbindung ist unterbrochen",
  );
});
