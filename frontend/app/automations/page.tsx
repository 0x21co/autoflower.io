"use client";

import { useState } from "react";
import {
  ApiError,
  api,
  type Automation,
  type DeviceRole,
  type DeviceStatus,
  type Evaluation,
  type Finding,
  type Quantity,
  type Rule,
  type RuleCombine,
  type RulePriority,
  type RuleSuggestion,
  type Zone,
} from "@/lib/api";
import Link from "@/components/CompanionLink";
import { GrowPicker, useSelectedGrow } from "@/components/GrowPicker";
import {
  Anlegen,
  BearbeitenKnopf,
  Checkbox,
  EditAktionen,
  Field,
  FormStatus,
  Select,
  TextInput,
  useKlappe,
  useSubmit,
} from "@/components/Form";
import { DeleteButton } from "@/components/Delete";
import { ALL_ROLES, roleLabel } from "@/lib/device-roles";
import { aggregateDeviceStatus } from "@/lib/device-status";
import { usePolling } from "@/lib/hooks";
import { dateTime } from "@/lib/format";

import { T } from "@/lib/i18n";

/**
 * Regel-Editor (WP-264).
 *
 * `automation/rules.py` und `api/v1/automations.py` (WP-010) konnten das alles schon —
 * anlegen, ändern, löschen, vorab durchrechnen. Diese Seite war bis hierhin eine reine
 * Leseansicht ohne Formular; das ist die eigentliche Lücke, die dieses WP schliesst.
 *
 * **Version 1 ist bewusst schmal:** Ziel ist ein einzelnes Gerät **oder** eine ganze
 * Rolle (WP-267 — „eine Gruppe von Geräten" ist hier keine neue Struktur, sondern die
 * ohnehin vorhandene Rolle aus `/devices`, WP-266), Schwellenwert → an/aus (mit
 * Pflicht-Hysterese, Spec §19), Schwellenwert → Ausgang in % oder Uhrzeitfenster →
 * an/aus (WP-292 — z. B. eine Steckdose direkt zwischen zwei Uhrzeiten schalten, ohne
 * Lichtplan der Phase). Trend-Bedingungen, Phasenbedingungen, PID und Lichtplan
 * bleiben der API vorbehalten.
 */
export default function AutomationsPage() {
  const { grows, selected, select } = useSelectedGrow();
  const [wizardOpen, setWizardOpen] = useState(false);
  const { data, error, refresh } = usePolling(
    () => (selected ? api.automations(selected) : Promise.resolve(null)),
    10_000,
    selected,
  );
  const { data: quantities } = usePolling(() => api.quantities(), 0);
  const { data: zones } = usePolling(
    () => (selected ? api.zones(selected) : Promise.resolve(null)),
    0,
    selected,
  );
  const { data: devices } = usePolling(
    () => (selected ? api.deviceStatus(selected) : Promise.resolve(null)),
    20_000,
    selected,
  );
  // **Dieselbe Berechnung wie die Vorschau, nur fortlaufend** — beantwortet „was
  // greift gerade", ohne einen zweiten Rechenweg für dieselbe Frage zu bauen.
  const { data: evaluation } = usePolling(
    () => (selected ? api.evaluateAutomations(selected) : Promise.resolve(null)),
    10_000,
    selected,
  );

  return (
    <>
      <div className="growhead">
        <span>Automation</span>
        <span className="spacer" />
        {selected && !wizardOpen && (
          <button type="button" className="ghost" onClick={() => setWizardOpen(true)}>
            <T>Automatisierungs-Wizard</T>
          </button>
        )}
        <GrowPicker grows={grows} selected={selected} onSelect={select} />
      </div>

      {selected && wizardOpen && (
        <div className="page-col wide">
          <AutomationWizard
            growId={selected}
            onClose={() => setWizardOpen(false)}
            onDone={() => {
              setWizardOpen(false);
              refresh();
            }}
          />
        </div>
      )}

      {/* `wide`, weil der Inhalt die Breite traegt (WP-076). Der gemeinsame
          Abstand des Containers ersetzt handgesetzte Kartenabstaende. */}
      {!wizardOpen && (
        <div className="page-col wide">
          {error && <p className="notice">{error}</p>}

          {!data ? (
            <p className="empty">
              <T>Wird geladen …</T>
            </p>
          ) : (
            <div className="card">
              {data.length === 0 ? (
                <p className="empty">
                  <T>
                    Noch keine Regeln angelegt. Mit Regeln kannst du angeschlossene Geräte
                    automatisch steuern. Dafür brauchst du mindestens ein eigenes Gerät.
                  </T>
                </p>
              ) : (
                <ul className="rows">
                  {data.map((automation) => (
                    <AutomationRow
                      key={automation.id}
                      automation={automation}
                      evaluation={evaluation ?? null}
                      quantities={quantities ?? []}
                      zones={zones ?? []}
                      devices={devices ?? []}
                      growId={selected!}
                      onDone={refresh}
                    />
                  ))}
                </ul>
              )}

              {selected && (devices?.length ?? 0) > 0 && (
                <Anlegen titel="Regel anlegen">
                  <NewRule
                    growId={selected}
                    quantities={quantities ?? []}
                    zones={zones ?? []}
                    devices={devices ?? []}
                    onDone={refresh}
                  />
                </Anlegen>
              )}
              {selected && (devices?.length ?? 0) === 0 && (
                <p className="small muted" style={{ marginTop: 14 }}>
                  <T>
                    Für eine Regel wird mindestens ein eigenes Gerät gebraucht — lege eines
                    unter
                  </T>{" "}
                  <Link href="/devices">
                    <T>Schaltbare Geräte</T>
                  </Link>{" "}
                  <T>an.</T>
                </p>
              )}
            </div>
          )}

          {selected && (data?.length ?? 0) > 0 && (
            <RuleConsistencyCheck growId={selected} />
          )}

          <p className="small muted" style={{ marginTop: 14 }}>
            <T>
              Bevor eine Regel ein Gerät steuert, wird die Änderung auf deine
              Sicherheitsgrenzen geprüft. Jede ausgeführte Änderung findest du mit Grund und
              Ergebnis beim jeweiligen
            </T>{" "}
            <Link href="/devices">
              <T>Gerät</T>
            </Link>
            .
          </p>
        </div>
      )}
    </>
  );
}

// ── Automatisierungs-Wizard (WP-299) ────────────────────────────────────────────────

/** Welche Werte einer vorgeschlagenen Regel sich sinnvoll bearbeiten lassen.
 *
 * **Nicht jeder Vorschlag lässt sich gleich behandeln.** Ein Schwellenwert-Gerät
 * (`ControlMode.ON_OFF`) bekommt eine Ein-/Aus-Regel mit Hysterese — genau die
 * Zahlen, die ein Benutzer anpassen will. Ein dimmbares Gerät bekommt stattdessen
 * einen PID-Regler oder folgt dem Lichtplan der Phase (`automation/synthesis.py`):
 * deren Sollwert kommt aus der Phase, nicht aus der Regel — dafür gibt es hier
 * nichts zum Verstellen, nur Name und Priorität.
 */
type SuggestionKind = "switch" | "output" | "pid" | "light" | "other";

function suggestionKind(rule: Rule): SuggestionKind {
  if (rule.action.pid != null) return "pid";
  if (rule.action.light != null) return "light";
  if (rule.trigger.hysteresis != null) return "switch";
  if (rule.action.output != null) return "output";
  return "other";
}

function withRuleField<K extends keyof Rule>(rule: Rule, key: K, value: Rule[K]): Rule {
  return { ...rule, [key]: value };
}

function withHysteresisField(
  rule: Rule,
  field: "on_below" | "off_above" | "on_above" | "off_below",
  value: number,
): Rule {
  if (!rule.trigger.hysteresis || Number.isNaN(value)) return rule;
  return {
    ...rule,
    trigger: {
      ...rule.trigger,
      hysteresis: { ...rule.trigger.hysteresis, [field]: value },
    },
  };
}

function withOutputField(rule: Rule, value: number): Rule {
  if (Number.isNaN(value)) return rule;
  return { ...rule, action: { ...rule.action, output: value } };
}

interface WizardRow {
  key: string;
  include: boolean;
  rule: Rule;
  descriptionLine: string;
}

/**
 * Geführte Ersteinrichtung der Automation (WP-299) — für einen Grow, dessen Geräte
 * schon konfiguriert sind. Die Vorschläge kommen aus derselben Herleitung wie der
 * AI-Modus (Phase, Zielwerte, Lichtplan, vorhandene Geräte), sind aber **unbesessen**:
 * der Benutzer wählt aus, passt Schwellen und Namen an und speichert jede Regel
 * einzeln — genau wie eine von Hand angelegte (`automation/wizard.py`).
 */
function AutomationWizard({
  growId,
  onClose,
  onDone,
}: {
  growId: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const {
    data: suggestions,
    error: ladeFehler,
    loading,
  } = usePolling(() => api.automationWizardSuggestions(growId), 0, growId);
  const [busy, setBusy] = useState(false);
  const [applyFehler, setApplyFehler] = useState<string | null>(null);

  // Lokaler Bearbeitungszustand, aus der Antwort abgeleitet — angepasst **während des
  // Renderns**, nicht in einem Effekt danach (React-Muster „state derived from props"):
  // ein Effekt würde einen zusätzlichen, sichtbaren Render-Durchlauf mit dem alten
  // Zustand einschieben, bevor die Vorschläge erscheinen.
  const [rows, setRows] = useState<WizardRow[]>([]);
  const [loadedFor, setLoadedFor] = useState<string | null>(null);
  if (suggestions && loadedFor !== growId) {
    setLoadedFor(growId);
    setRows(
      suggestions.rules.map((entry: RuleSuggestion, index: number) => ({
        key: `${entry.rule.name}-${index}`,
        include: true,
        rule: entry.rule,
        descriptionLine: entry.description_line,
      })),
    );
  }
  const problems = suggestions?.problems ?? [];
  const warnings = suggestions?.warnings ?? [];
  const notes = suggestions?.notes ?? [];
  const phaseName = suggestions?.phase_name ?? null;

  const updateRow = (key: string, patch: Partial<WizardRow>) =>
    setRows((current) =>
      current.map((row) => (row.key === key ? { ...row, ...patch } : row)),
    );

  const anwenden = async () => {
    const chosen = rows.filter((row) => row.include).map((row) => row.rule);
    if (chosen.length === 0) return;
    setBusy(true);
    setApplyFehler(null);
    try {
      await api.applyAutomationWizard(growId, chosen);
      onDone();
    } catch (error) {
      setApplyFehler(error instanceof ApiError ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const included = rows.filter((row) => row.include).length;

  return (
    <div className="card">
      <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
        <strong>
          <T>Automatisierungs-Wizard</T>
        </strong>
        {phaseName && <span className="small muted">{phaseName}</span>}
        <span className="spacer" />
        <button type="button" className="ghost" onClick={onClose}>
          <T>Abbrechen</T>
        </button>
      </div>

      <p className="small muted" style={{ marginTop: 8 }}>
        <T>
          Schlägt anhand des Wachstumsstadiums, seiner Zielwerte und der schon
          konfigurierten Geräte einen Regelsatz mit sinnvollen Standardwerten vor.
          Vorschläge abwählen oder anpassen, dann übernehmen — jede Regel bleibt danach im
          gewohnten Editor bearbeitbar.
        </T>
      </p>

      {loading && (
        <p className="empty">
          <T>Wird geladen …</T>
        </p>
      )}
      {ladeFehler && <p className="notice error">{ladeFehler}</p>}

      {!loading && !ladeFehler && (
        <>
          {problems.length > 0 && (
            <div className="notice error">
              <T>Für Vorschläge fehlt noch:</T>
              <ul>
                {problems.map((problem, index) => (
                  <li key={index}>{problem}</li>
                ))}
              </ul>
            </div>
          )}
          {warnings.length > 0 && (
            <div className="notice">
              <ul>
                {warnings.map((warning, index) => (
                  <li key={index}>{warning}</li>
                ))}
              </ul>
            </div>
          )}

          {rows.length === 0 ? (
            <p className="empty">
              <T>
                Noch keine Vorschläge möglich — dafür braucht es mindestens ein Gerät mit
                zugewiesener Aufgabe in einem laufenden Wachstumsstadium mit Zielwerten.
              </T>
            </p>
          ) : (
            <>
              <ul className="rows" style={{ marginTop: 12 }}>
                {rows.map((row) => (
                  <WizardRuleRow
                    key={row.key}
                    row={row}
                    onChange={(patch) => updateRow(row.key, patch)}
                  />
                ))}
              </ul>

              {notes.length > 0 && (
                <ul className="small muted" style={{ marginTop: 8 }}>
                  {notes.map((note, index) => (
                    <li key={index}>{note}</li>
                  ))}
                </ul>
              )}

              {applyFehler && <p className="notice error">{applyFehler}</p>}

              <div
                style={{ display: "flex", alignItems: "center", gap: 12, marginTop: 16 }}
              >
                <button
                  type="button"
                  className="primary"
                  disabled={busy || included === 0}
                  onClick={() => void anwenden()}
                >
                  <T>{busy ? "Legt an …" : `${included} Regel(n) anlegen`}</T>
                </button>
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}

function WizardRuleRow({
  row,
  onChange,
}: {
  row: WizardRow;
  onChange: (patch: Partial<WizardRow>) => void;
}) {
  const kind = suggestionKind(row.rule);
  const hysteresis = row.rule.trigger.hysteresis;
  const switchesOnWhenLow = hysteresis?.on_below != null;
  const onField = switchesOnWhenLow ? "on_below" : "on_above";
  const offField = switchesOnWhenLow ? "off_above" : "off_below";
  const onLabel = switchesOnWhenLow ? "An unter" : "An über";
  const offLabel = switchesOnWhenLow ? "Aus über" : "Aus unter";

  return (
    <li className="row" style={{ display: "block" }}>
      <div style={{ display: "flex", alignItems: "flex-start", gap: 10 }}>
        <Checkbox
          checked={row.include}
          onChange={(include) => onChange({ include })}
          label="Übernehmen"
        />
        <div style={{ flex: 1 }}>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
            <TextInput
              value={row.rule.name}
              onChange={(name) => onChange({ rule: withRuleField(row.rule, "name", name) })}
            />
            <Select
              value={row.rule.priority}
              onChange={(value) =>
                onChange({
                  rule: withRuleField(row.rule, "priority", value as RulePriority),
                })
              }
              options={PRIORITIES}
            />
            {kind === "switch" && hysteresis && (
              <>
                <Field label={onLabel}>
                  <input
                    type="number"
                    step="any"
                    disabled={!row.include}
                    value={hysteresis[onField] ?? ""}
                    onChange={(event) =>
                      onChange({
                        rule: withHysteresisField(
                          row.rule,
                          onField,
                          Number(event.target.value),
                        ),
                      })
                    }
                  />
                </Field>
                <Field label={offLabel}>
                  <input
                    type="number"
                    step="any"
                    disabled={!row.include}
                    value={hysteresis[offField] ?? ""}
                    onChange={(event) =>
                      onChange({
                        rule: withHysteresisField(
                          row.rule,
                          offField,
                          Number(event.target.value),
                        ),
                      })
                    }
                  />
                </Field>
              </>
            )}
            {kind === "output" && row.rule.action.output != null && (
              <Field label="Ausgang %">
                <input
                  type="number"
                  min={0}
                  max={100}
                  disabled={!row.include}
                  value={row.rule.action.output}
                  onChange={(event) =>
                    onChange({
                      rule: withOutputField(row.rule, Number(event.target.value)),
                    })
                  }
                />
              </Field>
            )}
          </div>
          <p className="small muted" style={{ marginTop: 4, marginBottom: 0 }}>
            {row.descriptionLine}
            {(kind === "pid" || kind === "light") && (
              <>
                {" "}
                <T>
                  — Sollwert kommt aus dem Wachstumsstadium, keine feste Schwelle zum
                  Anpassen.
                </T>
              </>
            )}
          </p>
        </div>
      </div>
    </li>
  );
}

// ── Logikprüfung (WP-298) ───────────────────────────────────────────────────────────

const SEVERITY_ORDER: Record<Finding["severity"], number> = {
  error: 0,
  warning: 1,
  info: 2,
};
const SEVERITY_LABEL: Record<Finding["severity"], string> = {
  error: "Blockiert",
  warning: "Achtung",
  info: "Hinweis",
};
const SEVERITY_TAG_CLASS: Record<Finding["severity"], string> = {
  error: "tag critical",
  warning: "tag warning",
  info: "tag info",
};

/**
 * Prüft den ganzen Regelsatz eines Grows gegen sich selbst, die Sicherheitsgrenzen und
 * die Lichtpläne (WP-298) — anders als die laufende Vorschau oben, die gegen den
 * **aktuellen Messwert** rechnet. Läuft nicht automatisch mit: die Prüfung ist ein
 * bewusster Schritt, kein weiteres Polling.
 */
function RuleConsistencyCheck({ growId }: { growId: string }) {
  const [busy, setBusy] = useState(false);
  const [findings, setFindings] = useState<Finding[] | null>(null);
  const [checkedRules, setCheckedRules] = useState<number | null>(null);
  const [fehler, setFehler] = useState<string | null>(null);

  const pruefen = async () => {
    setBusy(true);
    setFehler(null);
    try {
      const result = await api.checkAutomationConsistency(growId);
      setFindings(
        [...result.findings].sort(
          (a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity],
        ),
      );
      setCheckedRules(result.checked_rules);
    } catch (error) {
      setFehler(error instanceof ApiError ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card" style={{ marginTop: 16 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
        <strong>
          <T>Logikprüfung</T>
        </strong>
        <span className="spacer" />
        <button
          type="button"
          className="ghost"
          disabled={busy}
          onClick={() => void pruefen()}
        >
          <T>{busy ? "Prüft …" : "Regelsatz prüfen"}</T>
        </button>
      </div>
      <p className="small muted" style={{ marginTop: 8 }}>
        <T>
          Prüft alle Regeln dieses Grows zusammen mit den Sicherheitsgrenzen und den
          Lichtplänen der Phasen — unabhängig vom aktuellen Messwert. Findet z. B. Regeln
          auf demselben Gerät, die sich nicht zuverlässig kombinieren, oder Zielwerte
          jenseits der Sicherheitsgrenzen.
        </T>
      </p>

      {fehler && <p className="notice error">{fehler}</p>}

      {findings !== null && (
        <>
          {findings.length === 0 ? (
            <p className="notice ok">
              <T>Keine Auffälligkeiten gefunden.</T> ({checkedRules} <T>Regeln geprüft</T>)
            </p>
          ) : (
            <ul className="rows" style={{ marginTop: 8 }}>
              {findings.map((finding, index) => (
                <li
                  key={`${finding.code}-${index}`}
                  className="row"
                  style={{ display: "block" }}
                >
                  <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
                    <span className={SEVERITY_TAG_CLASS[finding.severity]}>
                      <T>{SEVERITY_LABEL[finding.severity]}</T>
                    </span>
                    <span>{finding.message}</span>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

// ── Regelentwurf: Zustand, Umwandlung, Aufbau ──────────────────────────────────────

/** „value": Messgröße gegen eine Schwelle. „window": Uhrzeitfenster (WP-292) — kein
 * Messwert, die Uhr selbst ist die Bedingung. */
type TriggerKind = "value" | "window";
type ActionKind = "switch" | "percent";
/** „high": schaltet/stellt bei zu hohem Wert (Abluft, Kühlung). „low": bei zu
 * niedrigem Wert (Heizung, Befeuchter). Dieselbe Unterscheidung wie
 * `Hysteresis.switches_on_when_low`, nur umgekehrt benannt (aus Anwendersicht: „worauf
 * reagiert die Regel", nicht „bei welchem Wert schaltet sie ein"). */
type Direction = "high" | "low";
/** „device": ein einzelnes Gerät. „role": alle Geräte einer Rolle (WP-267) —
 * dieselbe Rolle, die auf `/devices` zugewiesen wird, kein eigenes Gruppen-Konzept. */
type TargetKind = "device" | "role";

interface Draft {
  name: string;
  triggerKind: TriggerKind;
  quantityKey: string;
  zoneKey: string;
  windowStart: string;
  windowEnd: string;
  targetKind: TargetKind;
  deviceId: string;
  roleTarget: DeviceRole | "";
  actionKind: ActionKind;
  direction: Direction;
  onValue: string;
  offValue: string;
  thresholdValue: string;
  /** Freigabeschwelle (WP-433): leer = Regel lässt sofort los, sobald die Schwelle nicht mehr gilt. */
  releaseValue: string;
  outputValue: string;
  cooldownS: string;
  priority: RulePriority;
  /** Zweite Bedingung, UND fürs Einschalten / ODER fürs Ausschalten (WP-296) —
   * nur bei `triggerKind === "value"` und `actionKind === "switch"` nutzbar, weil
   * `Trigger.secondary` im Backend eine `hysteresis`-Bedingung als Haupttrigger
   * voraussetzt. */
  secondaryEnabled: boolean;
  secondaryQuantityKey: string;
  secondaryZoneKey: string;
  secondaryDirection: Direction;
  secondaryOnValue: string;
  secondaryOffValue: string;
  /** UND fürs Einschalten/ODER fürs Ausschalten (WP-296) oder umgekehrt (WP-297). */
  secondaryCombine: RuleCombine;
  /** Nur bei automatisch erzeugten PID-/Lichtplan-Regeln gesetzt (`action.pid`/
   * `action.light`, WP-516): Trigger und Aktion bleiben unverändert, nur Name,
   * Priorität, Mindestpause und die Ausgangsgrenzen (`constraints`) sind editierbar —
   * kein Schwellenwert-Feld, das fälschlich als Pflichtfeld erscheinen würde. */
  locked: Rule | null;
  minOutputValue: string;
  maxOutputValue: string;
}

function emptyDraft(devices: DeviceStatus[], quantities: Quantity[]): Draft {
  return {
    name: "",
    triggerKind: "value",
    quantityKey: quantities[0]?.id ?? "",
    zoneKey: "",
    windowStart: "22:00",
    windowEnd: "06:00",
    targetKind: "device",
    deviceId: devices[0]?.device_id ?? "",
    roleTarget: "",
    actionKind: "switch",
    direction: "high",
    onValue: "",
    offValue: "",
    thresholdValue: "",
    releaseValue: "",
    outputValue: "100",
    cooldownS: "300",
    priority: "normal",
    secondaryEnabled: false,
    secondaryQuantityKey: quantities[0]?.id ?? "",
    secondaryZoneKey: "",
    secondaryDirection: "high",
    secondaryOnValue: "",
    secondaryOffValue: "",
    secondaryCombine: "and_on_or_off",
    locked: null,
    minOutputValue: "",
    maxOutputValue: "",
  };
}

function draftFromRule(rule: Rule): Draft {
  // Nicht an `action.pid`/`action.light` festgemacht (WP-516, erster Anlauf war zu eng):
  // eine automatisch erzeugte Grundlast (Umluft/Zuluft, `_base_load_rules`) hat einen
  // festen `action.output` **ohne** Schwelle, weil ihr Trigger `continuous` ist — kein
  // Sensorwert schaltet sie je nach Grenze ein oder aus, sie gilt immer. Genau das
  // unterscheidet sie von einer echten Schwellen-/Hysterese-Regel: `continuous` ist die
  // verlässliche Grenze, nicht die Art der Aktion.
  const locked = rule.trigger.continuous ? rule : null;
  const hysteresis = rule.trigger.hysteresis;
  const threshold = rule.trigger.threshold;
  const window = rule.trigger.source === "clock" ? (rule.trigger.window ?? null) : null;
  const actionKind: ActionKind = rule.action.power != null ? "switch" : "percent";
  let direction: Direction = "high";
  let onValue = "";
  let offValue = "";
  let thresholdValue = "";
  let releaseValue = "";

  if (hysteresis) {
    if (hysteresis.on_above != null) {
      direction = "high";
      onValue = String(hysteresis.on_above);
      offValue = hysteresis.off_below != null ? String(hysteresis.off_below) : "";
    } else {
      direction = "low";
      onValue = hysteresis.on_below != null ? String(hysteresis.on_below) : "";
      offValue = hysteresis.off_above != null ? String(hysteresis.off_above) : "";
    }
  } else if (threshold) {
    if (threshold.above != null) {
      direction = "high";
      thresholdValue = String(threshold.above);
    } else {
      direction = "low";
      thresholdValue = threshold.below != null ? String(threshold.below) : "";
    }
    releaseValue = threshold.release != null ? String(threshold.release) : "";
  }

  const secondary = rule.trigger.secondary;
  let secondaryDirection: Direction = "high";
  let secondaryOnValue = "";
  let secondaryOffValue = "";
  if (secondary) {
    if (secondary.hysteresis.on_above != null) {
      secondaryDirection = "high";
      secondaryOnValue = String(secondary.hysteresis.on_above);
      secondaryOffValue =
        secondary.hysteresis.off_below != null
          ? String(secondary.hysteresis.off_below)
          : "";
    } else {
      secondaryDirection = "low";
      secondaryOnValue =
        secondary.hysteresis.on_below != null ? String(secondary.hysteresis.on_below) : "";
      secondaryOffValue =
        secondary.hysteresis.off_above != null
          ? String(secondary.hysteresis.off_above)
          : "";
    }
  }

  return {
    name: rule.name,
    triggerKind: window ? "window" : "value",
    quantityKey: rule.trigger.key ?? "",
    zoneKey: rule.trigger.zone ?? "",
    windowStart: window ? window[0].slice(0, 5) : "22:00",
    windowEnd: window ? window[1].slice(0, 5) : "06:00",
    targetKind: rule.action.role != null ? "role" : "device",
    deviceId: rule.action.device ?? "",
    roleTarget: rule.action.role ?? "",
    actionKind,
    direction,
    onValue,
    offValue,
    thresholdValue,
    releaseValue,
    outputValue: rule.action.output != null ? String(rule.action.output) : "100",
    cooldownS: String(rule.cooldown_s),
    priority: rule.priority,
    secondaryEnabled: secondary != null,
    secondaryQuantityKey: secondary?.key ?? "",
    secondaryZoneKey: secondary?.zone ?? "",
    secondaryDirection,
    secondaryOnValue,
    secondaryOffValue,
    secondaryCombine: secondary?.combine ?? "and_on_or_off",
    locked,
    minOutputValue:
      rule.constraints?.min_output != null ? String(rule.constraints.min_output) : "",
    maxOutputValue:
      rule.constraints?.max_output != null ? String(rule.constraints.max_output) : "",
  };
}

function buildRule(
  draft: Draft,
  quantities: Quantity[],
  enabled: boolean,
): { rule: Rule } | { error: string } {
  const name = draft.name.trim();
  if (!name) return { error: "Bitte einen Namen für die Regel angeben." };
  if (draft.triggerKind === "value" && !draft.quantityKey) {
    return { error: "Bitte eine Messgröße wählen." };
  }
  if (draft.targetKind === "device" && !draft.deviceId) {
    return { error: "Bitte ein Zielgerät wählen." };
  }
  if (draft.targetKind === "role" && !draft.roleTarget) {
    return { error: "Bitte eine Rolle als Ziel wählen." };
  }
  const target =
    draft.targetKind === "device"
      ? { device: draft.deviceId }
      : { role: draft.roleTarget as DeviceRole };

  const cooldown = Number(draft.cooldownS);

  if (draft.locked) {
    const base = {
      ...draft.locked,
      name,
      enabled,
      priority: draft.priority,
      cooldown_s: Number.isFinite(cooldown) && cooldown >= 0 ? cooldown : 300,
    };

    if (draft.locked.action.pid != null) {
      const hasMin = draft.minOutputValue.trim() !== "";
      const hasMax = draft.maxOutputValue.trim() !== "";
      const min = Number(draft.minOutputValue);
      const max = Number(draft.maxOutputValue);
      if (hasMin && (!Number.isFinite(min) || min < 0 || min > 100)) {
        return { error: "Der Mindest-Ausgang muss eine Zahl zwischen 0 und 100 % sein." };
      }
      if (hasMax && (!Number.isFinite(max) || max < 0 || max > 100)) {
        return { error: "Der Höchst-Ausgang muss eine Zahl zwischen 0 und 100 % sein." };
      }
      if (hasMin && hasMax && min > max) {
        return { error: "Der Mindest-Ausgang darf nicht über dem Höchst-Ausgang liegen." };
      }
      return {
        rule: {
          ...base,
          constraints: { min_output: hasMin ? min : null, max_output: hasMax ? max : null },
        },
      };
    }

    if (draft.locked.action.output != null) {
      const output = Number(draft.outputValue);
      if (
        draft.outputValue.trim() === "" ||
        !Number.isFinite(output) ||
        output < 0 ||
        output > 100
      ) {
        return { error: "Bitte einen Ausgang zwischen 0 und 100 % angeben." };
      }
      return { rule: { ...base, action: { ...draft.locked.action, output } } };
    }

    return { rule: base };
  }

  if (draft.triggerKind === "window") {
    if (!draft.windowStart || !draft.windowEnd) {
      return { error: "Bitte Start- und Endzeit für das Zeitfenster angeben." };
    }
    return {
      rule: {
        name,
        enabled,
        trigger: {
          source: "clock",
          key: null,
          zone: null,
          threshold: null,
          hysteresis: null,
          window: [draft.windowStart, draft.windowEnd],
          continuous: false,
        },
        action: { ...target, power: true },
        cooldown_s: Number.isFinite(cooldown) && cooldown >= 0 ? cooldown : 300,
        priority: draft.priority,
      },
    };
  }

  const isMetric =
    quantities.find((item) => item.id === draft.quantityKey)?.derived ?? false;

  if (draft.actionKind === "switch") {
    const on = Number(draft.onValue);
    const off = Number(draft.offValue);
    if (
      draft.onValue.trim() === "" ||
      draft.offValue.trim() === "" ||
      !Number.isFinite(on) ||
      !Number.isFinite(off)
    ) {
      return { error: "Bitte Einschalt- und Ausschaltschwelle als Zahl angeben." };
    }

    let secondary = null;
    if (draft.secondaryEnabled) {
      if (!draft.secondaryQuantityKey) {
        return {
          error: "Bitte eine zweite Messgröße wählen, oder die Bedingung entfernen.",
        };
      }
      const secondaryOn = Number(draft.secondaryOnValue);
      const secondaryOff = Number(draft.secondaryOffValue);
      if (
        draft.secondaryOnValue.trim() === "" ||
        draft.secondaryOffValue.trim() === "" ||
        !Number.isFinite(secondaryOn) ||
        !Number.isFinite(secondaryOff)
      ) {
        return {
          error:
            "Bitte Einschalt- und Ausschaltschwelle der zweiten Bedingung als Zahl angeben.",
        };
      }
      const secondaryIsMetric =
        quantities.find((item) => item.id === draft.secondaryQuantityKey)?.derived ?? false;
      secondary = {
        source: secondaryIsMetric ? ("metric" as const) : ("sensor" as const),
        key: draft.secondaryQuantityKey,
        zone: draft.secondaryZoneKey || null,
        hysteresis:
          draft.secondaryDirection === "high"
            ? { on_above: secondaryOn, off_below: secondaryOff }
            : { on_below: secondaryOn, off_above: secondaryOff },
        combine: draft.secondaryCombine,
      };
    }

    return {
      rule: {
        name,
        enabled,
        trigger: {
          source: isMetric ? "metric" : "sensor",
          key: draft.quantityKey,
          zone: draft.zoneKey || null,
          threshold: null,
          hysteresis:
            draft.direction === "high"
              ? { on_above: on, off_below: off }
              : { on_below: on, off_above: off },
          secondary,
          continuous: false,
        },
        action: { ...target, power: true },
        cooldown_s: Number.isFinite(cooldown) && cooldown >= 0 ? cooldown : 300,
        priority: draft.priority,
      },
    };
  }

  const threshold = Number(draft.thresholdValue);
  const output = Number(draft.outputValue);
  if (draft.thresholdValue.trim() === "" || !Number.isFinite(threshold)) {
    return { error: "Bitte einen Schwellenwert als Zahl angeben." };
  }
  const hasRelease = draft.releaseValue.trim() !== "";
  const release = Number(draft.releaseValue);
  if (hasRelease && !Number.isFinite(release)) {
    return { error: "Die Freigabeschwelle muss eine Zahl sein." };
  }
  if (hasRelease && draft.direction === "high" && release >= threshold) {
    return { error: "Die Freigabeschwelle muss unter der Schwelle liegen." };
  }
  if (hasRelease && draft.direction === "low" && release <= threshold) {
    return { error: "Die Freigabeschwelle muss über der Schwelle liegen." };
  }
  if (
    draft.outputValue.trim() === "" ||
    !Number.isFinite(output) ||
    output < 0 ||
    output > 100
  ) {
    return { error: "Bitte einen Ausgang zwischen 0 und 100 % angeben." };
  }
  return {
    rule: {
      name,
      enabled,
      trigger: {
        source: isMetric ? "metric" : "sensor",
        key: draft.quantityKey,
        zone: draft.zoneKey || null,
        threshold:
          draft.direction === "high"
            ? { above: threshold, below: null, release: hasRelease ? release : null }
            : { above: null, below: threshold, release: hasRelease ? release : null },
        hysteresis: null,
        continuous: false,
      },
      action: { ...target, output },
      cooldown_s: Number.isFinite(cooldown) && cooldown >= 0 ? cooldown : 300,
      priority: draft.priority,
    },
  };
}

const PRIORITIES: { value: RulePriority; label: string }[] = [
  { value: "low", label: "Niedrig" },
  { value: "normal", label: "Normal" },
  { value: "high", label: "Hoch" },
  { value: "critical", label: "Kritisch" },
];

function deviceLabel(device: DeviceStatus): string {
  return device.role ? `${roleLabel(device.role)} (${device.name})` : device.name;
}

// ── Formularfelder (gemeinsam für Anlegen und Bearbeiten) ──────────────────────────

function RuleFields({
  draft,
  onChange,
  quantities,
  zones,
  devices,
}: {
  draft: Draft;
  onChange: (patch: Partial<Draft>) => void;
  quantities: Quantity[];
  zones: Zone[];
  devices: DeviceStatus[];
}) {
  if (draft.locked) {
    const hasPid = draft.locked.action.pid != null;
    const hasLight = draft.locked.action.light != null;
    const hasOutput = draft.locked.action.output != null;
    return (
      <div className="form-grid">
        <Field label="Name" hint="Frei wählbar, z. B. „Abluft bei Hitze“.">
          <TextInput value={draft.name} onChange={(value) => onChange({ name: value })} />
        </Field>
        <p className="small muted" style={{ gridColumn: "1 / -1" }}>
          {hasPid && (
            <T>
              Sollwert und Regelverhalten kommen aus dem Wachstumsstadium (PID-Regler) —
              hier lässt sich nur die Ausgangsgrenze anpassen, z. B. die Grundlast.
            </T>
          )}
          {hasLight && (
            <T>
              Diese Regel folgt dem Lichtplan der Phase — kein Wert zum Anpassen ausser Name
              und Priorität.
            </T>
          )}
          {hasOutput && !hasPid && !hasLight && (
            <T>
              Diese Regel gilt immer, unabhängig von einem Messwert — deshalb kein
              Schwellenwert, nur der feste Ausgang.
            </T>
          )}
        </p>
        {hasOutput && !hasPid && (
          <Field
            label="Ausgang in %"
            hint="Fester Ausgang, den diese Regel dauerhaft stellt — z. B. die Grundlast eines Umluft- oder Zuluftgeräts."
          >
            <TextInput
              type="number"
              value={draft.outputValue}
              onChange={(value) => onChange({ outputValue: value })}
            />
          </Field>
        )}
        {hasPid && (
          <>
            <Field
              label="Mindest-Ausgang %"
              hint="Grundlast, unter die der Regler nicht geht — leer lassen für keine Untergrenze."
            >
              <TextInput
                type="number"
                value={draft.minOutputValue}
                onChange={(value) => onChange({ minOutputValue: value })}
              />
            </Field>
            <Field
              label="Höchst-Ausgang %"
              hint="Obergrenze für den Regler — leer lassen für keine Begrenzung."
            >
              <TextInput
                type="number"
                value={draft.maxOutputValue}
                onChange={(value) => onChange({ maxOutputValue: value })}
              />
            </Field>
          </>
        )}
        <Field label="Mindestpause" hint="Wartezeit vor erneutem Auslösen, in Sekunden.">
          <TextInput
            type="number"
            value={draft.cooldownS}
            onChange={(value) => onChange({ cooldownS: value })}
          />
        </Field>
        <Field label="Priorität">
          <Select
            value={draft.priority}
            onChange={(value) => onChange({ priority: value as RulePriority })}
            options={PRIORITIES}
          />
        </Field>
      </div>
    );
  }

  return (
    <div className="form-grid">
      <Field label="Name" hint="Frei wählbar, z. B. „Abluft bei Hitze“.">
        <TextInput value={draft.name} onChange={(value) => onChange({ name: value })} />
      </Field>

      <Field
        label="Auslöser"
        hint="Ein Uhrzeitfenster braucht keinen Sensor — es schaltet direkt zwischen zwei Uhrzeiten, unabhängig vom Lichtplan der Phase."
      >
        <Select
          value={draft.triggerKind}
          onChange={(value) =>
            onChange(
              value === "window"
                ? { triggerKind: "window", actionKind: "switch" }
                : { triggerKind: "value" },
            )
          }
          options={[
            { value: "value", label: "Ein Messwert" },
            { value: "window", label: "Ein Uhrzeitfenster" },
          ]}
        />
      </Field>

      {draft.triggerKind === "window" ? (
        <>
          <Field
            label="Von"
            hint="Das Fenster darf über Mitternacht gehen, z. B. 22:00 bis 06:00."
          >
            <TextInput
              type="time"
              value={draft.windowStart}
              onChange={(value) => onChange({ windowStart: value })}
            />
          </Field>
          <Field label="Bis">
            <TextInput
              type="time"
              value={draft.windowEnd}
              onChange={(value) => onChange({ windowEnd: value })}
            />
          </Field>
        </>
      ) : (
        <>
          <Field label="Wenn diese Messgröße">
            <Select
              value={draft.quantityKey}
              onChange={(value) => onChange({ quantityKey: value })}
              options={quantities.map((quantity) => ({
                value: quantity.id,
                label: quantity.id,
              }))}
            />
          </Field>

          <Field label="In dieser Zone" hint="Ohne Auswahl gilt der erste gefundene Wert.">
            <Select
              value={draft.zoneKey}
              onChange={(value) => onChange({ zoneKey: value })}
              options={[
                { value: "", label: "Beliebige Zone" },
                ...zones.map((zone) => ({ value: zone.key, label: zone.name })),
              ]}
            />
          </Field>

          <Field label="Reagiert auf">
            <Select
              value={draft.direction}
              onChange={(value) => onChange({ direction: value as Direction })}
              options={[
                { value: "high", label: "einen zu hohen Wert" },
                { value: "low", label: "einen zu niedrigen Wert" },
              ]}
            />
          </Field>

          <Field label="Art der Aktion">
            <Select
              value={draft.actionKind}
              onChange={(value) => onChange({ actionKind: value as ActionKind })}
              options={[
                { value: "switch", label: "Schalten (an/aus)" },
                { value: "percent", label: "Auf Prozentwert stellen" },
              ]}
            />
          </Field>
        </>
      )}

      <Field label="Ziel">
        <Select
          value={draft.targetKind}
          onChange={(value) => onChange({ targetKind: value as TargetKind })}
          options={[
            { value: "device", label: "Ein Gerät" },
            { value: "role", label: "Alle Geräte einer Rolle" },
          ]}
        />
      </Field>

      {draft.targetKind === "device" ? (
        <Field label="Ziel-Gerät">
          <Select
            value={draft.deviceId}
            onChange={(value) => onChange({ deviceId: value })}
            options={devices.map((device) => ({
              value: device.device_id,
              label: deviceLabel(device),
            }))}
          />
        </Field>
      ) : (
        <Field
          label="Ziel-Rolle"
          hint="Wirkt auf jedes Gerät mit dieser Rolle, unabhängig voneinander — auch auf eines, das später dazukommt."
        >
          <Select
            value={draft.roleTarget}
            onChange={(value) => onChange({ roleTarget: value as DeviceRole })}
            options={[
              { value: "", label: "bitte wählen" },
              ...ALL_ROLES.map((role) => ({ value: role, label: roleLabel(role) })),
            ]}
          />
        </Field>
      )}

      {draft.triggerKind === "value" &&
        (draft.actionKind === "switch" ? (
          <>
            <Field
              label={draft.direction === "high" ? "Einschalten über" : "Einschalten unter"}
              hint="Getrennte Ein-/Ausschaltschwelle ist Pflicht — sonst flattert das Gerät um den Grenzwert."
            >
              <TextInput
                type="number"
                value={draft.onValue}
                onChange={(value) => onChange({ onValue: value })}
              />
            </Field>
            <Field
              label={draft.direction === "high" ? "Ausschalten unter" : "Ausschalten über"}
            >
              <TextInput
                type="number"
                value={draft.offValue}
                onChange={(value) => onChange({ offValue: value })}
              />
            </Field>

            <Field
              label="Zweite Bedingung"
              hint="Bestimmt, wie die zweite Messgröße mit der ersten verknüpft wird."
            >
              <Checkbox
                checked={draft.secondaryEnabled}
                onChange={(checked) => onChange({ secondaryEnabled: checked })}
                label="Zusätzlich diese Messgröße verlangen"
              />
            </Field>

            {draft.secondaryEnabled && (
              <>
                <Field
                  label="Verknüpfung"
                  hint={
                    draft.secondaryCombine === "or_on_and_off"
                      ? "ODER fürs Einschalten (eine der beiden reicht), UND fürs Ausschalten (beide müssen im grünen Bereich sein) — z. B. Ablüfter kühlt schon bei reiner Hitze, auch ohne hohe Feuchte."
                      : "UND fürs Einschalten (beide Bedingungen müssen zutreffen), ODER fürs Ausschalten (eine reicht) — z. B. Ablüfter nur an, wenn Feuchte und Temperatur beide zu hoch sind."
                  }
                >
                  <Select
                    value={draft.secondaryCombine}
                    onChange={(value) =>
                      onChange({ secondaryCombine: value as RuleCombine })
                    }
                    options={[
                      {
                        value: "and_on_or_off",
                        label: "UND fürs Einschalten / ODER fürs Ausschalten",
                      },
                      {
                        value: "or_on_and_off",
                        label: "ODER fürs Einschalten / UND fürs Ausschalten",
                      },
                    ]}
                  />
                </Field>
                <Field label="Und diese zweite Messgröße">
                  <Select
                    value={draft.secondaryQuantityKey}
                    onChange={(value) => onChange({ secondaryQuantityKey: value })}
                    options={quantities.map((quantity) => ({
                      value: quantity.id,
                      label: quantity.id,
                    }))}
                  />
                </Field>
                <Field
                  label="In dieser Zone"
                  hint="Ohne Auswahl gilt der erste gefundene Wert."
                >
                  <Select
                    value={draft.secondaryZoneKey}
                    onChange={(value) => onChange({ secondaryZoneKey: value })}
                    options={[
                      { value: "", label: "Beliebige Zone" },
                      ...zones.map((zone) => ({ value: zone.key, label: zone.name })),
                    ]}
                  />
                </Field>
                <Field label="Reagiert auf">
                  <Select
                    value={draft.secondaryDirection}
                    onChange={(value) =>
                      onChange({ secondaryDirection: value as Direction })
                    }
                    options={[
                      { value: "high", label: "einen zu hohen Wert" },
                      { value: "low", label: "einen zu niedrigen Wert" },
                    ]}
                  />
                </Field>
                <Field
                  label={
                    draft.secondaryDirection === "high"
                      ? "Einschalten über"
                      : "Einschalten unter"
                  }
                  hint="Getrennte Ein-/Ausschaltschwelle ist auch hier Pflicht."
                >
                  <TextInput
                    type="number"
                    value={draft.secondaryOnValue}
                    onChange={(value) => onChange({ secondaryOnValue: value })}
                  />
                </Field>
                <Field
                  label={
                    draft.secondaryDirection === "high"
                      ? "Ausschalten unter"
                      : "Ausschalten über"
                  }
                >
                  <TextInput
                    type="number"
                    value={draft.secondaryOffValue}
                    onChange={(value) => onChange({ secondaryOffValue: value })}
                  />
                </Field>
              </>
            )}
          </>
        ) : (
          <>
            <Field
              label={draft.direction === "high" ? "Schwelle: über" : "Schwelle: unter"}
            >
              <TextInput
                type="number"
                value={draft.thresholdValue}
                onChange={(value) => onChange({ thresholdValue: value })}
              />
            </Field>
            <Field
              label={
                draft.direction === "high"
                  ? "Freigabeschwelle: unter (optional)"
                  : "Freigabeschwelle: über (optional)"
              }
              hint="Mit Freigabeschwelle hält die Regel ihren Ausgang, bis der Wert diese Grenze erreicht — statt sofort loszulassen, sobald er knapp unter der Schwelle liegt. Sinnvoll, wenn ein Regler (PID) dasselbe Gerät steuert. Leer lassen = altes Verhalten."
            >
              <TextInput
                type="number"
                value={draft.releaseValue}
                onChange={(value) => onChange({ releaseValue: value })}
              />
            </Field>
            <Field
              label="Ausgang in %"
              hint="Diese Aktion stellt den Ausgang, wenn die Bedingung eintritt — sie stellt ihn nicht automatisch zurück, sobald die Bedingung nicht mehr gilt. Für ein Gerät, das von selbst wieder ausschalten soll, „Schalten (an/aus)“ wählen."
            >
              <TextInput
                type="number"
                value={draft.outputValue}
                onChange={(value) => onChange({ outputValue: value })}
              />
            </Field>
          </>
        ))}

      <Field label="Mindestpause" hint="Wartezeit vor erneutem Auslösen, in Sekunden.">
        <TextInput
          type="number"
          value={draft.cooldownS}
          onChange={(value) => onChange({ cooldownS: value })}
        />
      </Field>
      <Field label="Priorität">
        <Select
          value={draft.priority}
          onChange={(value) => onChange({ priority: value as RulePriority })}
          options={PRIORITIES}
        />
      </Field>
    </div>
  );
}

function PreviewButton({
  growId,
  draft,
  quantities,
}: {
  growId: string;
  draft: Draft;
  quantities: Quantity[];
}) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Evaluation | null>(null);
  const [error, setError] = useState<string | null>(null);

  const run = async () => {
    const built = buildRule(draft, quantities, true);
    if ("error" in built) {
      setResult(null);
      setError(built.error);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setResult(await api.previewAutomation(growId, built.rule));
    } catch (thrown) {
      setResult(null);
      setError(thrown instanceof ApiError ? thrown.detail : String(thrown));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ marginTop: 4 }}>
      <button type="button" className="ghost" disabled={busy} onClick={() => void run()}>
        <T>{busy ? "Prüft …" : "Jetzt prüfen"}</T>
      </button>
      {error && <p className="notice error">{error}</p>}
      {result && (
        <div style={{ marginTop: 8 }}>
          {result.actions.length === 0 && result.skipped.length === 0 && (
            <p className="small muted">
              <T>Kein Ergebnis.</T>
            </p>
          )}
          {/* Bei einem Rollen-Ziel (WP-267) betrifft eine Regel mehrere Geräte —
              jedes bekommt seine eigene Zeile, sonst verschwiegen die Vorschau genau
              den Teil, der bei einer Gruppe neu ist. */}
          {result.actions.map((action, index) => (
            <p key={`action-${index}`} className="small">
              ✓ {action.line}
            </p>
          ))}
          {result.skipped.map((skip, index) => (
            <p key={`skip-${index}`} className="small muted">
              <T>Würde jetzt nicht auslösen:</T> {skipDetail(skip)}
            </p>
          ))}
        </div>
      )}
    </div>
  );
}

// ── Anlegen ─────────────────────────────────────────────────────────────────────

function NewRule({
  growId,
  quantities,
  zones,
  devices,
  onDone,
}: {
  growId: string;
  quantities: Quantity[];
  zones: Zone[];
  devices: DeviceStatus[];
  onDone: () => void;
}) {
  const [draft, setDraft] = useState<Draft>(() => emptyDraft(devices, quantities));
  const change = (patch: Partial<Draft>) =>
    setDraft((current) => ({ ...current, ...patch }));

  const { submit, busy, error, done } = useSubmit(
    async () => {
      const built = buildRule(draft, quantities, true);
      if ("error" in built) throw new Error(built.error);
      return api.createAutomation(growId, built.rule);
    },
    () => {
      setDraft(emptyDraft(devices, quantities));
      onDone();
    },
  );

  return (
    <>
      <FormStatus error={error} done={done} />
      <RuleFields
        draft={draft}
        onChange={change}
        quantities={quantities}
        zones={zones}
        devices={devices}
      />
      <PreviewButton growId={growId} draft={draft} quantities={quantities} />
      <div className="actions">
        <button className="primary" disabled={busy} onClick={() => void submit()}>
          <T>Regel anlegen</T>
        </button>
      </div>
    </>
  );
}

// ── Liste, Bearbeiten, Löschen ──────────────────────────────────────────────────

/** Deutsche Kurzfassung von `automation.engine.Skip` (WP-264) — nur Anzeige, der
 * englische Wert bleibt Schlüssel und Protokolltext (Spec §2). */
const SKIP_LABEL: Record<string, string> = {
  disabled: "Regel ist deaktiviert",
  no_value: "Kein aktueller Messwert",
  trigger_not_met: "Bedingung aktuell nicht erfüllt",
  condition_not_met: "Zusatzbedingung nicht erfüllt",
  cooldown: "Wartet auf Mindestpause",
  unknown_device: "Zielgerät unbekannt",
  device_unusable: "Zielgerät nicht nutzbar",
  no_target: "Kein Zielwert in der laufenden Phase",
  no_light_schedule: "Kein Lichtplan in der laufenden Phase",
  controller_hold: "Regler hält gerade",
};

function skipDetail(skip: { reason: string; detail: string | null }): string {
  const label = SKIP_LABEL[skip.reason] ?? skip.reason;
  return skip.detail ? `${label} (${skip.detail})` : label;
}

/** Zustand einer Regel im aktuellen Durchlauf — für „was greift gerade" (WP-264). */
/** Welche Geräte diese Regel schaltet — ein einzelnes (`action.device`) oder alle
 * einer Rolle (`action.role`, WP-267). Aus der Geräteliste ermittelt, nicht aus der
 * Auswertung: `SkippedRule` kennt keine `device_id`, und der echte Gerätezustand
 * soll auch dann stimmen, wenn die Regel gerade übersprungen wurde. */
function ruleTargetDevices(rule: Rule, devices: DeviceStatus[]): DeviceStatus[] {
  if (rule.action.device) {
    const match = devices.find((device) => device.device_id === rule.action.device);
    return match ? [match] : [];
  }
  if (rule.action.role) {
    return devices.filter((device) => device.role === rule.action.role);
  }
  return [];
}

function currentStatus(
  automationId: string,
  evaluation: Evaluation | null,
): { active: boolean; text: string } | null {
  if (!evaluation) return null;
  const action = evaluation.actions.find((item) => item.automation_id === automationId);
  if (action) return { active: true, text: action.line };
  const skip = evaluation.skipped.find((item) => item.automation_id === automationId);
  if (!skip) return null;
  if (skip.reason === "no_change") {
    // Die Bedingung greift — es gibt nur nichts mehr zu ändern, weil das Gerät schon
    // im Zielzustand ist (z. B. ein Lüfter, der bereits läuft).
    return { active: true, text: "Zielzustand bereits erreicht" };
  }
  return { active: false, text: skipDetail(skip) };
}

function AutomationRow({
  automation,
  evaluation,
  quantities,
  zones,
  devices,
  growId,
  onDone,
}: {
  automation: Automation;
  evaluation: Evaluation | null;
  quantities: Quantity[];
  zones: Zone[];
  devices: DeviceStatus[];
  growId: string;
  onDone: () => void;
}) {
  const klappe = useKlappe();
  const [draft, setDraft] = useState<Draft>(() => draftFromRule(automation.rule));
  const change = (patch: Partial<Draft>) =>
    setDraft((current) => ({ ...current, ...patch }));
  const status = currentStatus(automation.id, evaluation);
  const targets = ruleTargetDevices(automation.rule, devices);
  const deviceStatus = aggregateDeviceStatus(targets);

  const save = useSubmit(
    async () => {
      const built = buildRule(draft, quantities, automation.rule.enabled);
      if ("error" in built) throw new Error(built.error);
      return api.updateAutomation(automation.id, { rule: built.rule });
    },
    onDone,
    klappe,
  );
  const toggle = useSubmit(
    () => api.updateAutomation(automation.id, { enabled: !automation.rule.enabled }),
    onDone,
  );

  const abbrechen = () => {
    setDraft(draftFromRule(automation.rule));
    klappe.schliessen();
  };

  return (
    <li className="rowitem">
      <div className="rule-row-head">
        {/* Zeigt den echten Gerätezustand (wie auf der Geräteseite, `lib/device-status.ts`)
            — nicht mehr, ob diese Regel gerade auslösen würde. Ein deaktivierter oder
            gerade nicht greifender Trigger sagt nichts darüber aus, ob das Gerät läuft
            (Benutzer-Meldung: Ablüfter-Anzeige und Regel-Anzeige liefen auseinander). */}
        <span className={`dot ${deviceStatus.dotClass}`} title={deviceStatus.word} />
        <div>
          <strong>{automation.rule.name}</strong>
          {!automation.rule.enabled && (
            <span className="small muted">
              {" "}
              · <T>deaktiviert</T>
            </span>
          )}
          <div className="small muted">{automation.description_line}</div>
          <div className="small muted">{deviceStatus.word}</div>
          {automation.rule.enabled && status && (
            <div className={`small ${status.active ? "" : "muted"}`}>
              <T>Regel:</T> {status.text}
            </div>
          )}
        </div>
        <div className="rule-row-meta small muted">
          <span>{automation.trigger_count}×</span>
          <span>
            {automation.last_triggered_at ? dateTime(automation.last_triggered_at) : "nie"}
          </span>
        </div>
        <div className="rule-row-actions">
          <BearbeitenKnopf klappe={klappe} />
        </div>
      </div>

      {klappe.offen && (
        <div style={{ marginTop: 12 }}>
          <FormStatus error={save.error} done={save.done} />
          <RuleFields
            draft={draft}
            onChange={change}
            quantities={quantities}
            zones={zones}
            devices={devices}
          />
          <PreviewButton growId={growId} draft={draft} quantities={quantities} />
          <EditAktionen
            save={save}
            abbrechen={abbrechen}
            weitere={
              <>
                <button
                  type="button"
                  className="ghost"
                  disabled={toggle.busy}
                  onClick={() => void toggle.submit()}
                >
                  <T>{automation.rule.enabled ? "Deaktivieren" : "Aktivieren"}</T>
                </button>
                <DeleteButton
                  label="Löschen"
                  remove={() => api.deleteAutomation(automation.id)}
                  onDone={onDone}
                />
              </>
            }
          />
        </div>
      )}
    </li>
  );
}
