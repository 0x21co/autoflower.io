import assert from "node:assert/strict";
import test from "node:test";
import {
  contextualHref,
  returnDestination,
  navigationHome,
  appUrl,
} from "../lib/navigation.ts";
import { bandsFrom, phasePayload } from "../lib/phase-targets.ts";

test("Camera → gallery returns through the exact gallery tab after reload", () => {
  const gallery = contextualHref("/bilder?bereich=galerie", "/camera");
  assert.equal(returnDestination(gallery), "/camera");
  assert.equal(navigationHome(gallery), "/camera");
});
test("direct detail entry and cross-section links have usable return destinations", () => {
  assert.equal(returnDestination("/alerts"), "/");
  assert.equal(returnDestination(contextualHref("/charts", "/")), "/");
  assert.equal(contextualHref("/camera", "/alerts"), "/camera");
  assert.equal(navigationHome("/camera"), "/camera");
  assert.equal(
    contextualHref("/setup?bereich=grow", "/setup?bereich=system"),
    "/setup?bereich=grow",
  );
});
test("Grow climate and phase editing stay in the Grow navigation", () => {
  assert.equal(navigationHome("/ueberwachung?grow=g1&messgroesse=humidity"), "/grow");
  assert.equal(navigationHome("/setup?bereich=grow&aufgabe=ziele&grow=g1"), "/grow");
  assert.equal(navigationHome("/phase-templates?vorlage=standard"), "/grow");
  assert.equal(navigationHome("/devices?geraet=fan&from=%2F"), "/devices");
  assert.equal(returnDestination("/devices?geraet=fan&from=%2F"), "/");
});
test("return context cannot redirect externally or loop indefinitely", () => {
  for (const bad of [
    "https://evil.invalid",
    "//evil.invalid",
    "/\\evil.invalid",
    "/unknown",
    "/bildanalyse",
    "/ki",
  ])
    assert.equal(appUrl(bad), null);
  assert.equal(returnDestination("/alerts?from=https%3A%2F%2Fevil.invalid"), "/");
  assert.equal(returnDestination("/alerts?from=%2Falerts"), "/");
  let route = "/camera";
  for (let i = 0; i < 25; i++)
    route = contextualHref(i % 2 ? "/alerts" : "/bilder?bereich=galerie", route);
  assert.ok(route.length < 4000);
});
test("target edits preserve zero, optional fields, night quantities, and remove only all-blank bands", () => {
  const original = { temperature: { min: 0, max: 28 }, humidity_night: { target: 61 } };
  const draft = bandsFrom(original);
  assert.deepEqual(
    phasePayload([...draft, { quantity: "unused", min: "", target: "", max: "" }], ""),
    { value: { planned_days: null, targets: original } },
  );
  assert.equal(phasePayload(draft, "12").value.planned_days, 12);
});
test("invalid drafts do not silently discard targets", () => {
  for (const days of ["0", "-1", "1.2", "NaN"]) assert.ok(phasePayload([], days).error);
  for (const band of [
    { min: "wrong", target: "", max: "" },
    { min: "30", target: "", max: "20" },
    { min: "10", target: "5", max: "20" },
    { min: "", target: "30", max: "20" },
  ])
    assert.ok(phasePayload([{ quantity: "temperature", ...band }], "1").error);
});
