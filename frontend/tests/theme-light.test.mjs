import assert from "node:assert/strict";
import { test } from "node:test";
import {
  dauerText,
  fortschritt,
  lichtfenster,
  lichtstand,
  lichtstrecken,
  minutenAusUhrzeit,
  ringVersatz,
} from "../lib/light-arc.ts";
import {
  FARBSCHEMA_STARTSKRIPT,
  STANDARD_FARBSCHEMA,
  farbschemaAusSpeicher,
  istFarbschema,
} from "../lib/theme.ts";

test("Uhrzeiten werden in Minuten umgerechnet", () => {
  assert.equal(minutenAusUhrzeit("07:00"), 420);
  assert.equal(minutenAusUhrzeit("19:30:00"), 1170);
  assert.equal(minutenAusUhrzeit("24:00"), 0);
  assert.equal(minutenAusUhrzeit("25:00"), null);
  assert.equal(minutenAusUhrzeit("abc"), null);
  assert.equal(minutenAusUhrzeit(undefined), null);
});

test("Lichtfenster: normal, über Mitternacht, ohne Plan", () => {
  assert.deepEqual(lichtfenster("07:00", "19:00"), {
    anMin: 420,
    dauerMin: 720,
    ueberMitternacht: false,
  });
  // 06:00–00:00 endet genau um Mitternacht: kein Umbruch.
  assert.equal(lichtfenster("06:00", "00:00")?.ueberMitternacht, false);
  assert.equal(lichtfenster("06:00", "00:00")?.dauerMin, 1080);
  assert.equal(lichtfenster("18:00", "06:00")?.ueberMitternacht, true);
  assert.equal(lichtfenster("07:00", "07:00"), null);
  assert.equal(lichtfenster(undefined, "19:00"), null);
});

test("Lichtstand: Restzeit an und bis zum Einschalten", () => {
  const f = lichtfenster("07:00", "19:00");
  assert.deepEqual(lichtstand(f, 11 * 60 + 42), { an: true, bisWechselMin: 7 * 60 + 18 });
  assert.deepEqual(lichtstand(f, 22 * 60), { an: false, bisWechselMin: 9 * 60 });
  const nacht = lichtfenster("18:00", "06:00");
  assert.equal(lichtstand(nacht, 2 * 60).an, true);
  assert.equal(lichtstand(nacht, 12 * 60).an, false);
});

test("Lichtstrecken teilen ein Fenster über Mitternacht in zwei", () => {
  assert.deepEqual(lichtstrecken(lichtfenster("06:00", "00:00")), [{ von: 0.25, bis: 1 }]);
  const zwei = lichtstrecken(lichtfenster("18:00", "06:00"));
  assert.equal(zwei.length, 2);
  assert.equal(zwei[1].von, 0);
  assert.equal(zwei[1].bis, 0.25);
});

test("Dauertext", () => {
  assert.equal(dauerText(498), "8 h 18 min");
  assert.equal(dauerText(45), "45 min");
  assert.equal(dauerText(120), "2 h");
});

test("Fortschritt und Ringversatz bleiben im Bereich", () => {
  assert.equal(fortschritt(58, 100), 0.58);
  assert.equal(fortschritt(150, 100), 1);
  assert.equal(fortschritt(5, 0), 0);
  assert.equal(ringVersatz(0, 50), 2 * Math.PI * 50);
  assert.ok(Math.abs(ringVersatz(1, 50)) < 1e-9);
  assert.ok(ringVersatz(2, 50) >= 0);
});

test("Farbschema: Standard, Gültigkeit, Startskript", () => {
  assert.equal(STANDARD_FARBSCHEMA, "graphit");
  assert.equal(farbschemaAusSpeicher("nachtwald"), "nachtwald");
  assert.equal(farbschemaAusSpeicher("rosa"), "graphit");
  assert.equal(farbschemaAusSpeicher(null), "graphit");
  assert.equal(istFarbschema("graphit"), true);
  assert.equal(istFarbschema(3), false);
  assert.match(FARBSCHEMA_STARTSKRIPT, /af-farbschema/);
  assert.match(FARBSCHEMA_STARTSKRIPT, /try\{/);
});
