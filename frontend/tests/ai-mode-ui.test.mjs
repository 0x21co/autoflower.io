import assert from "node:assert/strict";
import test from "node:test";
import {
  associateNote,
  groupRules,
  parseRuleName,
  relevantCapabilityGaps,
  ruleDisplayName,
  taskText,
  toDisplayRule,
} from "../lib/ai-mode-ui.ts";

function rule(overrides = {}) {
  return {
    name: "ai:acabluft:temperatur",
    description: null,
    enabled: true,
    priority: "normal",
    last_triggered_at: null,
    ...overrides,
  };
}

test("parseRuleName liest ai:<device>:<was>", () => {
  assert.deepEqual(parseRuleName("ai:acabluft:temperatur"), {
    prefix: "ai",
    deviceId: "acabluft",
    what: "temperatur",
  });
  assert.equal(parseRuleName("vorschlag:mein-name"), null);
  assert.equal(parseRuleName("kaputt"), null);
});

test("taskText folgt der Konzept-Beispieltabelle (Abschnitt 7)", () => {
  assert.equal(taskText("temperatur", "exhaust"), "Temperatur stabil halten");
  assert.equal(taskText("feuchte", "exhaust"), "hohe Luftfeuchte senken");
  assert.equal(taskText("feuchte", "humidifier"), "Luftfeuchte im Zielbereich halten");
  assert.equal(taskText("grundlast", "circulation"), "gleichmäßig bewegen");
  assert.equal(taskText("plan", "light"), "Phasenplan einhalten");
});

test("ruleDisplayName baut 'Rolle – Aufgabe' wie im Konzept", () => {
  const parsed = parseRuleName("ai:acabluft:temperatur");
  assert.equal(ruleDisplayName(parsed, "exhaust", "Acabluft"), "Abluft – Temperatur stabil halten");
  // ohne bekannte Rolle: Gerätename statt Rollenname
  assert.equal(
    ruleDisplayName(parsed, null, "Steckdose links"),
    "Steckdose links – Temperatur stabil halten",
  );
});

test("toDisplayRule laesst Nicht-ai-Regeln technisch stehen", () => {
  const wizardRule = rule({ name: "vorschlag:mein-name" });
  const display = toDisplayRule(
    wizardRule,
    () => null,
    () => null,
  );
  assert.equal(display.displayName, "vorschlag:mein-name");
  assert.equal(display.groupKey, "sonstige");
});

test("groupRules gruppiert Tag- und Nachttemperatur zusammen", () => {
  const rules = [
    rule({ name: "ai:acabluft:temperatur" }),
    rule({ name: "ai:acabluft:temperatur-nacht" }),
    rule({ name: "ai:umluft:grundlast" }),
  ];
  const roleOf = (id) => (id === "acabluft" ? "exhaust" : id === "umluft" ? "circulation" : null);
  const groups = groupRules(rules, (r) => toDisplayRule(r, roleOf, () => null));
  assert.equal(groups.length, 2);
  assert.equal(groups[0].key, "temperatur");
  assert.equal(groups[0].rules.length, 2);
  assert.equal(groups[0].label, "Temperatur stabil halten");
  assert.equal(groups[1].label, "Gleichmäßig bewegen");
});

test("groupRules markiert eine Gruppe als aktiv, sobald eine Regel eingeschaltet ist", () => {
  const rules = [
    rule({ name: "ai:acabluft:temperatur", enabled: false }),
    rule({ name: "ai:acabluft:temperatur-nacht", enabled: true }),
  ];
  const groups = groupRules(rules, (r) =>
    toDisplayRule(
      r,
      () => "exhaust",
      () => null,
    ),
  );
  assert.equal(groups[0].anyActive, true);
});

test("associateNote ordnet einen Hinweis mit Geraete-Praefix ueber die Rolle zu", () => {
  const quantityOf = (id) => (id === "acabluft-node" ? "temperature" : null);
  assert.equal(
    associateNote("acabluft-node: Ausschaltschwelle für temperatur von 25 auf 24 angehoben", quantityOf),
    "temperature",
  );
});

test("associateNote erkennt VPD/Blatttemperatur-Hinweise als Feuchte-bezogen", () => {
  assert.equal(
    associateNote("Blatttemperatur ist geschätzt: Luft minus 2 K.", () => null),
    "humidity",
  );
  assert.equal(associateNote("kein Feuchteband in dieser Phase", () => null), "humidity");
});

test("associateNote erkennt reine Temperatur-Hinweise ohne Geraete-Praefix", () => {
  assert.equal(
    associateNote("kein Temperatur-Zielwert in dieser Phase — nicht geregelt", () => null),
    "temperature",
  );
});

test("associateNote liefert null, wenn nichts passt", () => {
  assert.equal(associateNote("3 Geräte ohne Aufgabe", () => null), null);
});

test("relevantCapabilityGaps: kontrollierte Groessen erzeugen keine Luecke", () => {
  const usage = [{ quantity: "temperature", controlled: true }];
  assert.deepEqual(relevantCapabilityGaps(usage), []);
});

test("relevantCapabilityGaps: ungeregelte Feuchte ist eine Luecke", () => {
  const usage = [
    { quantity: "temperature", controlled: true },
    { quantity: "humidity", controlled: false },
  ];
  assert.deepEqual(relevantCapabilityGaps(usage), [{ quantity: "humidity", controlled: false }]);
});

test("relevantCapabilityGaps: strukturell ungesteuerte Groessen (VPD, CO2, EC) sind keine Luecke", () => {
  const usage = [
    { quantity: "vpd", controlled: false },
    { quantity: "co2", controlled: false },
    { quantity: "ec", controlled: false },
  ];
  assert.deepEqual(relevantCapabilityGaps(usage), []);
});
