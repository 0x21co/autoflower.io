"use client";
import { useState } from "react";
import { api, type CameraInfo } from "@/lib/api";
import { captureOutcome, isRemoteCamera, type CaptureOutcome } from "@/lib/camera";
import { T } from "@/lib/i18n";

/**
 * „Bild anfordern“ (Spec §26, manuelle Aufnahme) — dieselbe Handlung an jeder Stelle, an der
 * man ein Bild sehen will: beim letzten Bild und in den Kameraeinstellungen.
 *
 * **Anderes Wort für eine andere Zusage** (WP-233): eine Kamera am Edge Node wird nicht
 * ausgelöst, sondern angefordert — der Node holt den Wunsch beim nächsten Abruf ab. Darum
 * sagt der Knopf dort „Aufnahme anfordern“ und nach dem Klick, dass es dauern kann, statt ein
 * Bild zu versprechen, das erst in bis zu einer Minute da ist.
 */
export function CaptureButton({
  camera,
  label,
  onDone,
}: {
  camera: Pick<CameraInfo, "id" | "name" | "driver_type" | "enabled">;
  /** Bei mehreren Kameras: welche gemeint ist. */
  label?: string;
  onDone?: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<CaptureOutcome | null>(null);
  const [error, setError] = useState<string | null>(null);
  const remote = isRemoteCamera(camera);

  const capture = async () => {
    setBusy(true);
    setError(null);
    setOutcome(null);
    try {
      const result = await api.captureNow(camera.id);
      setOutcome(captureOutcome(camera, result));
      onDone?.();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="capture-button">
      <button
        type="button"
        disabled={busy || !camera.enabled}
        onClick={() => void capture()}
      >
        <T>{remote ? "Aufnahme anfordern" : "Jetzt aufnehmen"}</T>
        {label ? ` · ${label}` : ""}
      </button>
      {!camera.enabled && (
        <span className="small muted">
          <T>Die Kamera ist stillgelegt.</T>
        </span>
      )}
      {outcome?.kind === "requested" && (
        <span className="small muted" role="status">
          <T>
            Aufnahme angefordert. Der Node holt sie beim nächsten Abruf ab — spätestens nach
            einer Minute erscheint das Bild.
          </T>
        </span>
      )}
      {outcome?.kind === "taken" && (
        <span className="small muted" role="status">
          <T>Aufnahme gemacht.</T>
        </span>
      )}
      {outcome?.kind === "failed" && (
        <span className="notice error" role="alert">
          <T>Aufnahme fehlgeschlagen:</T> {outcome.reason}
        </span>
      )}
      {error && (
        <span className="notice error" role="alert">
          {error}
        </span>
      )}
    </div>
  );
}
