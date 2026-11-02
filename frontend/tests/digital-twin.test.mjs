import assert from "node:assert/strict";
import test from "node:test";
import {
  directionSentence,
  effectSentence,
  learnSummary,
  quality,
} from "../lib/digital-twin.ts";

const MIN_SAMPLES = 4;

function model(overrides = {}) {
  return {
    id: "m1",
    device_id: "exhaust-main",
    device_name: "Abluft",
    quantity: "humidity",
    quantity_label: "Luftfeuchte",
    effect_per_output: -0.1,
    effect_per_10_output: -1.4,
    dispersion_per_output: 0.01,
    uncertainty_per_output: 0.01,
    uncertainty_per_10_output: 0.2,
    samples: 9,
    confidence: 0.7,
    window_from: "2026-09-01T00:00:00Z",
    window_to: "2026-09-10T00:00:00Z",
    computed_at: "2026-09-10T00:00:00Z",
    method: "median_effect_v1",
    ...overrides,
  };
}

test("belastbare Wirkung braucht hohe Konfidenz und eine verlässliche Richtung", () => {
  assert.equal(quality(model({ confidence: 0.7 }), MIN_SAMPLES), "belastbar");
});

test("wenige Aktionen über dem Minimum, aber noch unsichere Richtung, wird belastbarer statt belastbar", () => {
  assert.equal(
    quality(model({ confidence: 0.3, samples: 5 }), MIN_SAMPLES),
    "wird-belastbarer",
  );
});

test("genau die Mindestzahl ohne Konfidenz ist erste Tendenz", () => {
  assert.equal(
    quality(model({ confidence: 0.1, samples: MIN_SAMPLES }), MIN_SAMPLES),
    "erste-tendenz",
  );
});

test("Unsicherheit über der Wirkung selbst gilt als widersprüchlich, unabhängig von der Konfidenz", () => {
  assert.equal(
    quality(
      model({ effect_per_10_output: 0.1, uncertainty_per_10_output: 0.5, confidence: 0.9 }),
      MIN_SAMPLES,
    ),
    "widerspruechlich",
  );
});

test("die Richtung nennt den Gerätenamen und die Wirkrichtung, nicht die Geräte-ID", () => {
  const satz = directionSentence(model());
  assert.match(satz, /^Abluft senkt die Luftfeuchte$/);
  assert.doesNotMatch(satz, /exhaust-main/);
});

test("eine erhöhende Wirkung wird als 'erhöht' formuliert", () => {
  assert.match(directionSentence(model({ effect_per_10_output: 0.3 })), /erhöht/);
});

test("eine Wirkung nahe null wird nicht als Richtung behauptet", () => {
  assert.match(directionSentence(model({ effect_per_10_output: 0 })), /verändert.*kaum/);
});

test("der Effektsatz nennt Menge und Einheit", () => {
  const satz = effectSentence(model());
  assert.match(satz, /1\.40 °C|1\.40 Prozentpunkte/);
});

test("keine bewertete Geräteaktion bleibt ein ehrlicher Unverändert-Satz", () => {
  assert.equal(
    learnSummary({ new: [], changed: [], removed: [] }),
    "Keine neue bewertete Geräteaktion – Erfahrung ist unverändert.",
  );
});

test("der Lernbericht zählt neue, veränderte und entfernte Modelle korrekt", () => {
  const satz = learnSummary({
    new: ["Abluft – Luftfeuchte"],
    changed: [],
    removed: ["Heizung – Temperatur"],
  });
  assert.match(satz, /^2 Wirkungsmodelle betroffen: 1 neu, 1 entfernt/);
});
