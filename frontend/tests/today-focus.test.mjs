import assert from "node:assert/strict";
import test from "node:test";
import { pickTodayFocus } from "../lib/today-focus.ts";

const alert = (overrides = {}) => ({
  id: "a1",
  grow_id: "g1",
  severity: "critical",
  code: "vpd_high",
  message: "VPD zu hoch",
  subject_id: null,
  value: null,
  limit_value: null,
  duration_s: null,
  raised_at: "2026-09-14T09:00:00Z",
  resolved_at: null,
  notified_channels: {},
  ...overrides,
});

const recommendation = (overrides = {}) => ({
  id: "r1",
  grow_id: "g1",
  source: "adjustable_device",
  title: "Gießintervall verkürzen",
  observation: "Der Wasserverbrauch steigt.",
  reasoning: "Passt zum Wachstumsschub.",
  expected_result: "Gleichmässigere Substratfeuchte.",
  risk: "Gering.",
  confidence: 0.7,
  relevant_data: {},
  proposed_action: null,
  proposed_rule: null,
  proposed_rule_line: null,
  status: "new",
  ...overrides,
});

const insight = (overrides = {}) => ({
  id: "i1",
  grow_id: "g1",
  kind: "rate",
  subject: "humidity",
  message: "Muster erkannt.",
  evidence: {},
  first_seen_at: "2026-09-13T00:00:00Z",
  last_seen_at: "2026-09-14T00:00:00Z",
  occurrences: 3,
  resolved_at: null,
  engine_version: "v1",
  feedback_helpful: null,
  feedback_comment: null,
  feedback_at: null,
  ...overrides,
});

test("an open alert outranks everything else", () => {
  const result = pickTodayFocus({
    alerts: [alert()],
    recommendations: [recommendation()],
    insights: [insight()],
  });
  assert.equal(result.kind, "alert");
});

test("a resolved alert does not block the recommendation below it", () => {
  const result = pickTodayFocus({
    alerts: [alert({ resolved_at: "2026-09-14T08:00:00Z" })],
    recommendations: [recommendation()],
    insights: null,
  });
  assert.equal(result.kind, "recommendation");
});

test("a new recommendation outranks a plain insight", () => {
  const result = pickTodayFocus({
    alerts: [],
    recommendations: [recommendation()],
    insights: [insight()],
  });
  assert.equal(result.kind, "recommendation");
});

test("a recommendation that is not new is ignored", () => {
  const result = pickTodayFocus({
    alerts: [],
    recommendations: [recommendation({ status: "accepted" })],
    insights: [insight()],
  });
  assert.equal(result.kind, "insight");
});

test("falls back to an open insight", () => {
  const result = pickTodayFocus({
    alerts: [],
    recommendations: [],
    insights: [insight({ resolved_at: "2026-09-14T00:00:00Z" }), insight()],
  });
  assert.equal(result.kind, "insight");
});

test("nothing open yields none", () => {
  const result = pickTodayFocus({
    alerts: [],
    recommendations: [],
    insights: [],
  });
  assert.equal(result.kind, "none");
});

const acknowledgement = (subjectKind, subjectId, stateSnapshot = {}) => ({
  subject_kind: subjectKind,
  subject_id: subjectId,
  acknowledged_at: "2026-09-16T00:00:00Z",
  state_snapshot: stateSnapshot,
});

test("an acknowledged alert does not stand out, a recommendation below it does (WP-380a)", () => {
  const result = pickTodayFocus({
    alerts: [alert()],
    recommendations: [recommendation()],
    insights: null,
    acknowledgements: [acknowledgement("alert", "a1")],
  });
  assert.equal(result.kind, "recommendation");
});

test("an acknowledged insight stays hidden while its occurrences do not grow", () => {
  const result = pickTodayFocus({
    alerts: [],
    recommendations: [],
    insights: [insight({ occurrences: 3 })],
    acknowledgements: [acknowledgement("insight", "i1", { occurrences: 3 })],
  });
  assert.equal(result.kind, "none");
});

test("an acknowledged insight reappears once occurrences grow past the snapshot", () => {
  const result = pickTodayFocus({
    alerts: [],
    recommendations: [],
    insights: [insight({ occurrences: 5 })],
    acknowledgements: [acknowledgement("insight", "i1", { occurrences: 3 })],
  });
  assert.equal(result.kind, "insight");
});
