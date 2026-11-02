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
  const { data: grows } = usePolling(() => api.grows(), 30000);
  const [fromGrow, setFromGrow] = useState("");
  const available = (data ?? []).filter((sensor) => sensor.grow_id === null);
  const others = (grows ?? [])
    .filter((grow) => grow.id !== growId)
    .map((grow) => ({
      grow,
      count: (data ?? []).filter((sensor) => sensor.grow_id === grow.id).length,
    }))
    .filter((entry) => entry.count > 0);
  if (!available.length && !others.length) return null;
  const adopt = async () => {
    setBusy(true);
    setError("");
    try {
      await api.adoptFromGrow(growId, fromGrow);
      setFromGrow("");
      refresh();
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="card">
      {others.length > 0 && (
        <>
          <h3>
            <T>Sensoren und Geräte aus einem früheren Grow übernehmen</T>
          </h3>
          <p>
            <T>
              Alle Sensoren und Geräte des gewählten Grows ziehen in diesen Grow um.
              Kalibrierung, Node-Zuordnung und Zonen bleiben erhalten; bisherige Messwerte
              bleiben beim alten Grow.
            </T>
          </p>
          <label>
            <T>Grow auswählen</T>
            <select
              value={fromGrow}
              onChange={(e) => setFromGrow(e.target.value)}
              disabled={busy}
            >
              <option value="">—</option>
              {others.map(({ grow, count }) => (
                <option key={grow.id} value={grow.id}>
                  {grow.name} ({count})
                </option>
              ))}
            </select>
          </label>
          <button disabled={busy || !fromGrow} onClick={adopt}>
            <T>Übernehmen</T>
          </button>
        </>
      )}
      {available.length === 0 ? null : (
        <>
          <h3>
            <T>Vorhandenen Sensor übernehmen</T>
          </h3>
          <p>
            <T>
              Wähle einen Sensor ohne Grow-Zuordnung. Er wird für diesen Grow aktiviert;
              seine Konfiguration und Kalibrierung bleiben erhalten.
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
        </>
      )}
    </div>
  );
}
