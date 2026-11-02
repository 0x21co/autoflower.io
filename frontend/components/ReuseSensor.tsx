"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { usePolling } from "@/lib/hooks";
import { T } from "@/lib/i18n";

export function ReuseSensor({ growId, onDone }: { growId: string; onDone: () => void }) {
  const { data, refresh } = usePolling(() => api.sensors(), 30000);
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const available = (data ?? []).filter((sensor) => sensor.grow_id === null);
  if (!available.length) return null;
  return (
    <div className="card">
      <h3>
        <T>Vorhandenen Sensor übernehmen</T>
      </h3>
      <p>
        <T>
          Wähle einen Sensor ohne Grow-Zuordnung. Er wird für diesen Grow aktiviert; seine
          Konfiguration und Kalibrierung bleiben erhalten.
        </T>
      </p>
      {error && (
        <p role="alert" className="notice error">
          {error}
        </p>
      )}
      <label>
        <T>Sensor auswählen</T>
        <select
          value={selected}
          onChange={(e) => setSelected(e.target.value)}
          disabled={busy}
        >
          <option value="">—</option>
          {available.map((sensor) => (
            <option key={sensor.id} value={sensor.id}>
              {sensor.name}
            </option>
          ))}
        </select>
      </label>
      <button
        disabled={busy || !selected}
        onClick={async () => {
          setBusy(true);
          setError("");
          try {
            await api.updateSensor(selected, {
              grow_id: growId,
              zone_id: null,
              enabled: true,
            });
            setSelected("");
            refresh();
            onDone();
          } catch (e) {
            setError(e instanceof Error ? e.message : String(e));
          } finally {
            setBusy(false);
          }
        }}
      >
        <T>Diesem Grow zuweisen</T>
      </button>
    </div>
  );
}
