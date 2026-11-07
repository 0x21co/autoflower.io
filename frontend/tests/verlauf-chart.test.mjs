import assert from "node:assert/strict";
import { test } from "node:test";
import { aenderung, diagrammGeometrie } from "../lib/verlauf-chart.ts";

const reihe = [
  { t: 0, v: 20 },
  { t: 1000, v: 24 },
  { t: 2000, v: 22 },
];

test("Kurve, Fläche und Endpunkt liegen im Bild", () => {
  const g = diagrammGeometrie(reihe, 21, 25, 760, 230);
  assert.match(g.linie, /^M0\.0 /);
  assert.ok(g.flaeche.endsWith("L760 230 L0 230Z"));
  assert.equal(g.ende.x, 760);
  assert.ok(g.ende.y > 0 && g.ende.y < 230);
  assert.equal(g.gitter.length, 5);
});

test("Zielband: oben liegt über unten, beides im Bild", () => {
  const g = diagrammGeometrie(reihe, 21, 25, 760, 230);
  assert.ok(g.band.oben < g.band.unten);
  assert.ok(g.band.oben >= 0 && g.band.unten <= 230);
});

test("Das Zielband erweitert den Wertebereich, auch wenn die Kurve darunter bleibt", () => {
  const g = diagrammGeometrie(reihe, 40, 50, 760, 230);
  assert.ok(g.band.oben >= 0);
  assert.ok(g.band.unten <= 230);
});

test("Ohne Zielbereich gibt es kein Band", () => {
  assert.equal(diagrammGeometrie(reihe, null, null, 760, 230).band, null);
  assert.equal(diagrammGeometrie(reihe, 25, 25, 760, 230).band, null);
});

test("Zu wenige oder ungültige Punkte ergeben eine leere Zeichnung", () => {
  const leer = diagrammGeometrie([{ t: 0, v: 1 }], 1, 2, 760, 230);
  assert.equal(leer.linie, "");
  assert.equal(leer.ende, null);
  const nan = diagrammGeometrie([{ t: 0, v: NaN }, { t: 1, v: 2 }], null, null, 760, 230);
  assert.equal(nan.linie, "");
});

test("Eine gleichbleibende Kurve teilt nicht durch null", () => {
  const g = diagrammGeometrie(
    [
      { t: 0, v: 5 },
      { t: 10, v: 5 },
    ],
    null,
    null,
    100,
    100,
  );
  assert.ok(!g.linie.includes("NaN"));
});

test("Änderung über den Zeitraum", () => {
  assert.equal(aenderung(reihe), 2);
  assert.equal(aenderung([{ t: 0, v: 1 }]), null);
});
