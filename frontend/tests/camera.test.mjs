import assert from "node:assert/strict";
import test from "node:test";

import {
  captureCameras,
  captureOutcome,
  isRemoteCamera,
  selectLiveCameraId,
} from "../lib/camera.ts";

test("an active camera remains available when historical images lost their camera link", () => {
  assert.equal(
    selectLiveCameraId([{ camera_id: null }], [{ id: "cam-canopy", enabled: true }]),
    "cam-canopy",
  );
});

test("the newest image belonging to an active camera keeps winning", () => {
  assert.equal(
    selectLiveCameraId(
      [{ camera_id: "cam-second" }, { camera_id: "cam-first" }],
      [
        { id: "cam-first", enabled: true },
        { id: "cam-second", enabled: true },
      ],
    ),
    "cam-second",
  );
});

test("disabled cameras are not offered for live viewing", () => {
  assert.equal(
    selectLiveCameraId(
      [{ camera_id: "cam-disabled" }],
      [{ id: "cam-disabled", enabled: false }],
    ),
    null,
  );
});

test("Aufnahme-Knopf: nur aktive Kameras, die des neuesten Bildes zuerst", () => {
  const cameras = [
    { id: "a", enabled: true },
    { id: "b", enabled: false },
    { id: "c", enabled: true },
  ];
  assert.deepEqual(
    captureCameras(cameras, "c").map((c) => c.id),
    ["c", "a"],
  );
  assert.deepEqual(
    captureCameras(cameras, null).map((c) => c.id),
    ["a", "c"],
  );
  assert.deepEqual(captureCameras([], null), []);
});

test("Edge- und SRT-Kameras werden angefordert, alle anderen ausgelöst", () => {
  assert.equal(isRemoteCamera({ driver_type: "edge" }), true);
  assert.equal(isRemoteCamera({ driver_type: "obsbot_tail_air_srt" }), true);
  assert.equal(isRemoteCamera({ driver_type: "usb" }), false);
});

test("Ergebnis: angefordert, gemacht oder mit Grund gescheitert", () => {
  const ok = {
    last_error: null,
    last_error_at: null,
    last_capture_at: "2026-09-19T10:00:00Z",
  };
  assert.deepEqual(captureOutcome({ driver_type: "edge" }, ok), { kind: "requested" });
  assert.deepEqual(captureOutcome({ driver_type: "usb" }, ok), { kind: "taken" });
  assert.deepEqual(
    captureOutcome(
      { driver_type: "usb" },
      {
        last_error: "Kein Signal",
        last_error_at: "2026-09-19T10:05:00Z",
        last_capture_at: "2026-09-19T10:00:00Z",
      },
    ),
    { kind: "failed", reason: "Kein Signal" },
  );
  // Ein Fehler von gestern gehört nicht zur Aufnahme von eben.
  assert.deepEqual(
    captureOutcome(
      { driver_type: "usb" },
      {
        last_error: "alt",
        last_error_at: "2026-09-18T10:00:00Z",
        last_capture_at: "2026-09-19T10:00:00Z",
      },
    ),
    { kind: "taken" },
  );
});
