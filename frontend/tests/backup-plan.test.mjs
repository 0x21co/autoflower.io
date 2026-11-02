import assert from "node:assert/strict";
import test from "node:test";
import { ausCron, groesse, zuCron } from "../lib/backup-plan.ts";

test("a daily cron is read back as the daily template", () => {
  const plan = ausCron("30 2 * * *");
  assert.equal(plan.vorlage, "daily");
  assert.equal(plan.uhrzeit, "02:30");
  assert.equal(zuCron(plan), "30 2 * * *");
});

test("a weekly cron keeps its weekday", () => {
  const plan = ausCron("0 4 * * 0");
  assert.equal(plan.vorlage, "weekly");
  assert.equal(plan.wochentag, 0);
  assert.equal(zuCron(plan), "0 4 * * 0");
});

test("an hourly interval round-trips", () => {
  const plan = ausCron("0 */6 * * *");
  assert.equal(plan.vorlage, "hours");
  assert.equal(plan.stunden, 6);
  assert.equal(zuCron(plan), "0 */6 * * *");
});

test("anything else is a custom schedule and stays as typed", () => {
  const plan = ausCron("30 2 * * 1-5");
  assert.equal(plan.vorlage, "custom");
  assert.equal(zuCron(plan), "30 2 * * 1-5");
});

test("no cron falls back to daily 03:00", () => {
  assert.equal(zuCron(ausCron(null)), "0 3 * * *");
});

test("sizes are human readable", () => {
  assert.equal(groesse(2 * 1024 ** 3), "2.0 GB");
  assert.equal(groesse(5 * 1024 ** 2), "5.0 MB");
});
