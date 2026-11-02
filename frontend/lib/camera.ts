import type { CameraInfo, ImageInfo } from "./api.ts";

/**
 * Kamera fuer die Live-Ansicht eines Grows.
 *
 * Ein historisches Bild ist kein Kamera-Verzeichnis: Wird eine Kamera geloescht und
 * spaeter neu eingerichtet, setzt der Fremdschluessel der alten Aufnahmen
 * `camera_id` bewusst auf `null`. Die Live-Ansicht muss trotzdem die heute aktive
 * Kamera anbieten. Bei mehreren aktiven Kameras bleibt die bisherige Semantik
 * erhalten und die Kamera der neuesten zuordenbaren Aufnahme gewinnt.
 */
export function selectLiveCameraId(
  images: Pick<ImageInfo, "camera_id">[],
  cameras: Pick<CameraInfo, "id" | "enabled">[],
): string | null {
  const enabled = cameras.filter((camera) => camera.enabled);
  const enabledIds = new Set(enabled.map((camera) => camera.id));
  const imageCamera = images.find(
    (image): image is { camera_id: string } =>
      image.camera_id !== null && enabledIds.has(image.camera_id),
  );
  return imageCamera?.camera_id ?? enabled[0]?.id ?? null;
}

/** Eine Kamera an einem Edge Node wird angefordert, nicht ausgelöst (WP-233, ADR-0029). */
export function isRemoteCamera(camera: Pick<CameraInfo, "driver_type">): boolean {
  return camera.driver_type === "edge" || camera.driver_type === "obsbot_tail_air_srt";
}

/**
 * Welche Kameras beim letzten Bild einen Aufnahme-Knopf bekommen: die aktiven, die Kamera
 * des neuesten Bildes zuerst. Stillgelegte nehmen auch auf Zuruf nicht auf (Backend: 409).
 */
export function captureCameras<T extends Pick<CameraInfo, "id" | "enabled">>(
  cameras: readonly T[],
  latestCameraId: string | null,
): T[] {
  const enabled = cameras.filter((camera) => camera.enabled);
  return [...enabled].sort(
    (a, b) => Number(b.id === latestCameraId) - Number(a.id === latestCameraId),
  );
}

export type CaptureOutcome =
  | { kind: "requested" }
  | { kind: "taken" }
  | { kind: "failed"; reason: string };

/**
 * Was der Knopf dem Benutzer sagt. Das Backend antwortet auch bei gescheiterter Aufnahme mit
 * 200 und trägt den Grund in `last_error` — ein Fehler steht dort nur, wenn er **nach** der
 * letzten erfolgreichen Aufnahme liegt, sonst wäre ein alter Fehler zu sehen.
 */
export function captureOutcome(
  camera: Pick<CameraInfo, "driver_type">,
  result: Pick<CameraInfo, "last_error" | "last_error_at" | "last_capture_at">,
): CaptureOutcome {
  if (isRemoteCamera(camera)) return { kind: "requested" };
  const errorAt = result.last_error_at ? Date.parse(result.last_error_at) : null;
  const captureAt = result.last_capture_at ? Date.parse(result.last_capture_at) : null;
  if (
    result.last_error &&
    errorAt !== null &&
    (captureAt === null || errorAt >= captureAt)
  ) {
    return { kind: "failed", reason: result.last_error };
  }
  return { kind: "taken" };
}
