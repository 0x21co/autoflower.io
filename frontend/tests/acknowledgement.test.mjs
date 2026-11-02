import assert from "node:assert/strict";
import test from "node:test";
import {
  acknowledgementKey,
  buildAcknowledgementMap,
  isAcknowledged,
} from "../lib/acknowledgement.ts";

const entry = (subjectKind, subjectId, stateSnapshot = {}) => ({
  subject_kind: subjectKind,
  subject_id: subjectId,
  acknowledged_at: "2026-09-16T00:00:00Z",
  state_snapshot: stateSnapshot,
});

test("an unknown subject is not acknowledged", () => {
  const map = buildAcknowledgementMap([]);
  assert.equal(isAcknowledged(map, "alert", "missing"), false);
});

test("an alert/recommendation/forecast is acknowledged by id alone", () => {
  const map = buildAcknowledgementMap([entry("forecast", "f1")]);
  assert.equal(isAcknowledged(map, "forecast", "f1"), true);
  assert.equal(isAcknowledged(map, "forecast", "f2"), false);
});

test("an insight stays acknowledged while occurrences do not exceed the snapshot", () => {
  const map = buildAcknowledgementMap([entry("insight", "i1", { occurrences: 4 })]);
  assert.equal(isAcknowledged(map, "insight", "i1", 3), true);
  assert.equal(isAcknowledged(map, "insight", "i1", 4), true);
});

test("an insight loses its acknowledgement once occurrences exceed the snapshot", () => {
  const map = buildAcknowledgementMap([entry("insight", "i1", { occurrences: 4 })]);
  assert.equal(isAcknowledged(map, "insight", "i1", 5), false);
});

test("an insight without a stored occurrences snapshot is treated as not acknowledged", () => {
  const map = buildAcknowledgementMap([entry("insight", "i1", {})]);
  assert.equal(isAcknowledged(map, "insight", "i1", 1), false);
});

test("the key combines subject kind and id, distinct subjects never collide", () => {
  assert.equal(acknowledgementKey("alert", "1"), "alert:1");
  assert.notEqual(acknowledgementKey("alert", "1"), acknowledgementKey("insight", "1"));
});
