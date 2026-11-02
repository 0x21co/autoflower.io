"use client";

import { useState } from "react";
import { Field, Select, TextInput } from "@/components/Form";
import type { Device, Driver, Node, Zone } from "@/lib/api";
import { ALL_ROLES, roleLabel } from "@/lib/device-roles";

export const DEVICE_TYPES = [
  "exhaust",
  "circulation",
  "light",
  "humidifier",
  "dehumidifier",
  "heater",
  "ac",
  "irrigation",
  "co2",
];

/** Steuerungsart (Spec §8). Bestimmt, welche Regelform die Klima-Automatik für
 * dieses Gerät baut (`automation/synthesis.py`): `on_off` bekommt eine Regel mit
 * Ein-/Ausschaltschwelle, alles andere einen stetigen PID-Regler. Ein Gerät, das
 * hier fälschlich als stufenlos angelegt wird, obwohl es nur an/aus kennt, bekommt
 * einen PID-Regler, dessen gebrochene Sollwerte der Treiber an die Hardware auf 0/100
 * rundet — der Regler sieht seinen eigenen Befehl nie bestätigt und lässt das Gerät
 * zwischen 0 % und 100 % pendeln. Deshalb eine bewusste Wahl statt eines stillen
 * Vorgabewerts. */
export const CONTROL_MODES = [
  { value: "on_off", label: "An/Aus (Relais, Steckdose, Schaltrelais)" },
  { value: "percent", label: "Stufenlos regelbar (Dimmer, 0–100 %)" },
  { value: "pwm", label: "PWM" },
  { value: "analog_0_10v", label: "Analog 0–10 V" },
  { value: "command", label: "Eigene Befehle" },
];

/** Alles, was sich an einem Gerät einstellen lässt — Anlegen und Bearbeiten teilen sich
 * dieselben Felder (Benutzerwunsch 2026-09-19: „mit allen Feldern, die ich beim Anlegen
 * hatte"). Zahlen stehen als Text, damit ein leeres Feld „nicht gesetzt" heissen kann. */
export type DeviceFormValues = {
  id: string;
  name: string;
  type: string;
  role: string;
  excluded: boolean;
  driverType: string;
  controlMode: string;
  zoneId: string;
  nodeId: string;
  minOutput: string;
  maxOutput: string;
  minSwitchIntervalS: string;
  maxRuntimeS: string;
  ratedPowerW: string;
  description: string;
  config: Record<string, string>;
};

export const EMPTY_DEVICE_FORM: DeviceFormValues = {
  id: "",
  name: "",
  type: "exhaust",
  role: "",
  excluded: false,
  driverType: "simulation",
  controlMode: "on_off",
  zoneId: "",
  nodeId: "",
  minOutput: "0",
  maxOutput: "100",
  minSwitchIntervalS: "",
  maxRuntimeS: "",
  ratedPowerW: "",
  description: "",
  config: {},
};

/** Formularwerte aus einem gespeicherten Gerät — jeder Wert des Treiber-Konfigblocks
 * steht als Text da, auch solche, die das Schema des Treibers nicht (mehr) kennt. */
export function valuesFromDevice(device: Device): DeviceFormValues {
  const config: Record<string, string> = {};
  for (const [key, value] of Object.entries(device.driver_config ?? {})) {
    config[key] = typeof value === "string" ? value : JSON.stringify(value);
  }
  return {
    id: device.id,
    name: device.name,
    type: device.type,
    role: device.role ?? "",
    excluded: device.excluded_from_automation,
    driverType: device.driver_type,
    controlMode: device.control_mode,
    zoneId: device.zone_id ?? "",
    nodeId: device.node_id ?? "",
    minOutput: String(device.min_output),
    maxOutput: String(device.max_output),
    minSwitchIntervalS: String(device.min_switch_interval_s),
    maxRuntimeS: device.max_runtime_s === null ? "" : String(device.max_runtime_s),
    ratedPowerW: device.rated_power_w === null ? "" : String(device.rated_power_w),
    description: device.description ?? "",
    config,
  };
}

function optionalNumber(text: string): number | null {
  if (text.trim() === "") return null;
  const value = Number(text);
  return Number.isFinite(value) ? value : null;
}

/** Treiber-Konfiguration aus den Eingaben. `base` sind die bisherigen Werte: **Schlüssel,
 * die das Schema nicht kennt, bleiben erhalten** — sonst würde Speichern still Einstellungen
 * löschen, die nur in einer älteren Treiberversion Felder waren. Ein geleertes Feld
 * entfernt seinen Schlüssel (dann gilt die Vorgabe des Treibers). */
export function buildConfig(
  driver: Driver | undefined,
  entered: Record<string, string>,
  base: Record<string, unknown> = {},
): Record<string, unknown> {
  if (!driver) return { ...base };
  const result: Record<string, unknown> = { ...base };
  for (const [key, field] of Object.entries(driver.config_schema)) {
    const raw = entered[key];
    if (raw === undefined) continue;
    if (raw === "") {
      delete result[key];
      continue;
    }
    if (field.type === "boolean") result[key] = raw === "true";
    else if (field.type === "string") result[key] = raw;
    else result[key] = Number(raw);
  }
  return result;
}

/** Der Anfragekörper für `POST /devices` (mit `id`, `grow_id`) und `PATCH /devices/{id}`
 * (alle Felder, damit ein geleertes Feld auch wirklich geleert wird). */
export function deviceBody(
  values: DeviceFormValues,
  driver: Driver | undefined,
  baseConfig: Record<string, unknown> = {},
): Record<string, unknown> {
  const body: Record<string, unknown> = {
    name: values.name || values.id,
    type: values.type,
    role: values.role === "" ? null : values.role,
    excluded_from_automation: values.role === "" ? values.excluded : false,
    driver_type: values.driverType,
    driver_config: buildConfig(driver, values.config, baseConfig),
    control_mode: values.controlMode,
    zone_id: values.zoneId || null,
    node_id: values.nodeId || null,
    min_output: Number(values.minOutput) || 0,
    max_output: Number(values.maxOutput) || 100,
    max_runtime_s: optionalNumber(values.maxRuntimeS),
    rated_power_w: optionalNumber(values.ratedPowerW),
    description: values.description.trim() === "" ? null : values.description.trim(),
  };
  const interval = optionalNumber(values.minSwitchIntervalS);
  // Leer beim Anlegen heisst „Vorgabe der Rolle" (Server), leer beim Bearbeiten „0".
  if (interval !== null) body.min_switch_interval_s = interval;
  return body;
}

function fieldHint(field: Driver["config_schema"][string]): string | undefined {
  const parts: string[] = [];
  if (field.type) parts.push(field.type);
  if (field.unit) parts.push(field.unit);
  if (field.default !== undefined) parts.push(`Vorgabe ${String(field.default)}`);
  return parts.length > 0 ? parts.join(" · ") : undefined;
}

/**
 * Die Eingabefelder eines Geräts — **eine** Stelle für „Gerät anlegen" und „Gerät
 * bearbeiten". Vorher kannte das Bearbeiten nur Name, Zone und Ausgangsgrenzen; wer Art,
 * Treiber, Steuerungsart oder die Treiber-Einstellungen ändern wollte, musste das Gerät
 * löschen und neu anlegen — und verlor dabei seine Energiehistorie.
 */
export function DeviceFields({
  values,
  onChange,
  zones,
  nodes,
  drivers,
  idEditable,
}: {
  values: DeviceFormValues;
  onChange: (next: DeviceFormValues) => void;
  zones: Zone[];
  nodes: Node[];
  drivers: Driver[];
  idEditable: boolean;
}) {
  const [showAdvanced, setShowAdvanced] = useState(true);
  const driver = drivers.find((item) => item.driver_type === values.driverType);
  const set = <K extends keyof DeviceFormValues>(key: K, value: DeviceFormValues[K]) =>
    onChange({ ...values, [key]: value });

  const typeOptions = DEVICE_TYPES.includes(values.type)
    ? DEVICE_TYPES
    : [values.type, ...DEVICE_TYPES];
  const driverOptions = drivers.some((item) => item.driver_type === values.driverType)
    ? drivers.map((item) => item.driver_type)
    : [values.driverType, ...drivers.map((item) => item.driver_type)];

  return (
    <>
      <div className="form-grid">
        <Field
          label="ID"
          hint={
            idEditable
              ? "Verwende Kleinbuchstaben, Zahlen und Bindestriche. Die ID muss in der gesamten Installation eindeutig sein."
              : "Die ID ist der Schlüssel des Geräts (Verlauf, MQTT-Topics) und lässt sich nicht ändern."
          }
        >
          <TextInput
            value={values.id}
            onChange={(next) => set("id", next)}
            placeholder="exhaust-main"
            disabled={!idEditable}
          />
        </Field>
        <Field label="Name">
          <TextInput
            value={values.name}
            onChange={(next) => set("name", next)}
            placeholder="Abluft"
          />
        </Field>
        <Field label="Art">
          <Select
            value={values.type}
            onChange={(next) => set("type", next)}
            options={typeOptions.map((item) => ({ value: item, label: item }))}
          />
        </Field>
        <Field
          label="Rolle"
          hint="Wofür die Klima-Automatik das Gerät einsetzt. Ohne Rolle setzt sie es nicht ein."
        >
          <Select
            value={values.role}
            onChange={(next) => set("role", next)}
            options={[
              { value: "", label: "Keine Rolle" },
              ...ALL_ROLES.map((role) => ({ value: role, label: roleLabel(role) })),
            ]}
          />
        </Field>
        {values.role === "" && (
          <Field
            label="Nicht für die Automatik verwenden"
            hint="Ausdrücklich: die Klima-Automatik lässt dieses Gerät in Ruhe."
          >
            <Select
              value={values.excluded ? "true" : "false"}
              onChange={(next) => set("excluded", next === "true")}
              options={[
                { value: "false", label: "nein" },
                { value: "true", label: "ja" },
              ]}
            />
          </Field>
        )}
        <Field label="Treiber">
          <Select
            value={values.driverType}
            onChange={(next) => set("driverType", next)}
            options={driverOptions.map((item) => ({ value: item, label: item }))}
          />
        </Field>
        <Field
          label="Steuerungsart"
          hint="Bestimmt, ob die Klima-Automatik eine An/Aus-Regel mit Schwellwert oder einen stetigen Regler für dieses Gerät baut. Im Zweifel: An/Aus."
        >
          <Select
            value={values.controlMode}
            onChange={(next) => set("controlMode", next)}
            options={CONTROL_MODES}
          />
        </Field>
        <Field label="Zone">
          <Select
            value={values.zoneId}
            onChange={(next) => set("zoneId", next)}
            options={[
              { value: "", label: "ohne Zone" },
              ...zones.map((zone) => ({ value: zone.id, label: zone.name })),
            ]}
          />
        </Field>
        <Field label="Node" hint="Das Board, an dem das Gerät hängt (falls es eines gibt).">
          <Select
            value={values.nodeId}
            onChange={(next) => set("nodeId", next)}
            options={[
              { value: "", label: "kein Node" },
              ...nodes.map((node) => ({ value: node.id, label: node.name })),
            ]}
          />
        </Field>
        <Field
          label="Ausgang min/max %"
          hint="Minimaler und maximaler Steuerwert, den das Gerät unterstützt."
        >
          <div className="row">
            <TextInput
              type="number"
              value={values.minOutput}
              onChange={(next) => set("minOutput", next)}
            />
            <TextInput
              type="number"
              value={values.maxOutput}
              onChange={(next) => set("maxOutput", next)}
            />
          </div>
        </Field>
        <Field
          label="Nennleistung (W)"
          hint="Aufgenommene Leistung bei 100 %. Ohne Messung am Gerät rechnet die Stromkostenauswertung damit — ohne Angabe zählt dieses Gerät keinen Strom."
        >
          <TextInput
            type="number"
            value={values.ratedPowerW}
            onChange={(next) => set("ratedPowerW", next)}
            placeholder="z. B. 120"
          />
        </Field>
        <Field
          label="Mindestschaltzeit (s)"
          hint="So lange muss ein Gerät nach dem Umschalten mindestens stehen. Schützt Relais und Geräte vor ständigem Takten. Leer beim Anlegen: Vorgabe der Rolle (Luftbefeuchter 600 s), 0 schaltet die Sperre ab."
        >
          <TextInput
            type="number"
            value={values.minSwitchIntervalS}
            onChange={(next) => set("minSwitchIntervalS", next)}
            placeholder="0"
          />
        </Field>
        <Field
          label="Höchstlaufzeit (s)"
          hint="Nach dieser Zeit am Stück schaltet die Anlage das Gerät ab. Leer: keine Grenze."
        >
          <TextInput
            type="number"
            value={values.maxRuntimeS}
            onChange={(next) => set("maxRuntimeS", next)}
          />
        </Field>
        <Field label="Beschreibung">
          <TextInput
            value={values.description}
            onChange={(next) => set("description", next)}
            placeholder="z. B. Steckdose 3, Kabel gelb"
          />
        </Field>
      </div>

      {driver && (
        <>
          <p className="small muted">{driver.description}</p>
          <button
            type="button"
            className="ghost"
            onClick={() => setShowAdvanced((open) => !open)}
          >
            {showAdvanced
              ? "Treiber-Einstellungen ausblenden"
              : "Treiber-Einstellungen anzeigen"}
          </button>
          {showAdvanced &&
            Object.entries(driver.config_schema).map(([key, field]) => (
              <Field
                key={key}
                label={`${key}${field.required ? " *" : ""}`}
                hint={fieldHint(field)}
              >
                {field.type === "boolean" ? (
                  <Select
                    value={values.config[key] ?? ""}
                    onChange={(next) => set("config", { ...values.config, [key]: next })}
                    options={[
                      { value: "", label: "Vorgabe" },
                      { value: "true", label: "ja" },
                      { value: "false", label: "nein" },
                    ]}
                  />
                ) : (
                  <TextInput
                    type={field.type === "string" ? "text" : "number"}
                    value={values.config[key] ?? ""}
                    onChange={(next) => set("config", { ...values.config, [key]: next })}
                    placeholder={
                      field.example ??
                      (field.default !== undefined ? String(field.default) : "")
                    }
                  />
                )}
              </Field>
            ))}
        </>
      )}
    </>
  );
}
