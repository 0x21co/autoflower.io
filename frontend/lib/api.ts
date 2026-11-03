/**
 * Typisierter Zugriff auf die motherplant.io-API.
 *
 * Von Hand geschrieben und nicht generiert: die Oberflaeche braucht einen Bruchteil der
 * 42 Endpunkte, und ein generierter Client haette einen Buildschritt mehr, der beim
 * Aendern des Backends stillschweigend veralten kann. Was hier fehlt, faellt beim
 * Typecheck auf.
 */

const BASE = "/api/v1";

// ── Backup (WP-463) ─────────────────────────────────────────────────────────────
export interface BackupPlan {
  enabled: boolean;
  cron: string | null;
  interval_h: number;
  keep: number;
  target: "internal" | "usb";
  media: boolean;
  notify: boolean;
}
export interface BackupGeneration {
  name: string;
  created_at: string | null;
  size_bytes: number;
  encrypted: boolean;
}
export interface BackupOutcome {
  ok: boolean;
  created: string | null;
  skipped: string | null;
  error: string | null;
  encryption: string;
  offsite: string | null;
}
export interface UsbDevice {
  path: string;
  model: string;
  size_bytes: number;
  prepared: boolean;
  mounted: boolean;
  formattable: boolean;
  reason: string | null;
  free_bytes: number | null;
  total_bytes: number | null;
}
export interface BackupOverview {
  plan: BackupPlan;
  timezone: string;
  directory: string | null;
  target_problem: string | null;
  next_run: string | null;
  outcome: BackupOutcome | null;
  generations: BackupGeneration[];
  encryption: string;
  usb: {
    available: boolean;
    reason: string | null;
    missing_tools: string[];
    devices: UsbDevice[];
    operation: Record<string, unknown> | null;
  };
  media_target: "internal" | "usb";
}
export interface RestoreCandidate {
  key: string;
  source: "internal" | "usb" | "upload";
  name: string;
  created_at: string | null;
  encrypted: boolean;
  size_bytes: number;
}
export interface RestoreJob {
  id: string;
  state: "idle" | "running" | "done" | "failed";
  step: string;
  message: string;
  rows: number;
  tables: number;
  backup: string;
}
export interface RestoreOverview {
  candidates: RestoreCandidate[];
  job: RestoreJob;
  grows: number;
  confirmation: string;
  passphrase_configured: boolean;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: string,
  ) {
    super(`${status}: ${detail}`);
  }
}

/**
 * Macht aus einem Fehlerkoerper **immer** eine Zeichenkette (WP-074).
 *
 * `detail` ist nicht immer Text: bei einer abgelehnten Eingabe (HTTP 422) antwortet
 * FastAPI mit einer **Liste von Fehlerobjekten** `{type, loc, msg, input, ctx}`. Vorher
 * wurde diese Liste ungeprueft als `ApiError.detail` weitergereicht, obwohl der Typ
 * `string` verspricht — und `FormStatus` setzte sie in die Ausgabe. React kann ein
 * Objekt nicht darstellen und riss **die ganze Seite** ab: aus einer Eingabe, die
 * lediglich zu klein war, wurde ein Absturz.
 *
 * Aus `{"loc": ["body", "interval_minutes"], "msg": "Input should be greater than 0"}`
 * wird deshalb `interval_minutes: Input should be greater than 0`. `body` faellt weg —
 * es benennt die Stelle im Request, nicht das Feld, das der Benutzer gefuellt hat.
 */
function readDetail(body: unknown, fallback: string): string {
  if (typeof body !== "object" || body === null) return fallback;

  // **`message` zuerst.** Seit dem Review (P2-6) tragen *alle* Fehlerantworten dasselbe
  // Format — `{code, message, details, correlation_id}` — und `message` ist dort immer ein
  // Satz. Vorher gab es drei Formate, und `detail` war je nach Quelle Text oder eine Liste
  // von Fehlerobjekten; genau daran ist diese Funktion einmal gescheitert (siehe unten).
  //
  // `detail` steht in den Antworten weiterhin daneben und wird weiter gelesen: das Backend
  // stellt die rund 135 Endpunkte nicht in einem Zug um, und ein Client, der beides kann,
  // ist waehrend des Uebergangs der einzige, der immer etwas Lesbares zeigt.
  const message = (body as { message?: unknown }).message;
  if (typeof message === "string" && message.length > 0) return message;

  const raw =
    (body as { detail?: unknown; message?: unknown }).detail ??
    (body as { message?: unknown }).message;
  if (typeof raw === "string") return raw;
  if (Array.isArray(raw)) {
    const zeilen = raw
      .map((eintrag) => {
        if (typeof eintrag !== "object" || eintrag === null) return String(eintrag);
        const { loc, msg } = eintrag as { loc?: unknown; msg?: unknown };
        const feld = Array.isArray(loc)
          ? loc.filter((teil) => teil !== "body").join(".")
          : "";
        const text = typeof msg === "string" ? msg : JSON.stringify(eintrag);
        return feld ? `${feld}: ${text}` : text;
      })
      .filter(Boolean);
    if (zeilen.length > 0) return zeilen.join(" · ");
  }
  // Etwas Unerwartetes: lieber lesbar machen als die Seite abreissen lassen.
  return raw === undefined ? fallback : JSON.stringify(raw);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(BASE + path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    cache: "no-store",
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      detail = readDetail(await response.json(), detail);
    } catch {
      // Kein JSON — dann bleibt der Statustext. Ein Fehler beim Lesen des Fehlers
      // darf den Fehler nicht verschlucken.
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/**
 * Dasselbe fuer Multipart-Uploads.
 *
 * **Ohne `Content-Type`**: `FormData` setzt ihn samt Boundary selbst, und ein von Hand
 * gesetzter Kopf ueberschriebe die Boundary — der Server bekaeme dann einen Rumpf, den er
 * nicht zerlegen kann, und antwortete mit einem Fehler, der nach einer falschen Datei
 * aussieht.
 */
async function requestForm<T>(
  path: string,
  form: FormData,
  method: "POST" | "PUT" = "POST",
): Promise<T> {
  const response = await fetch(BASE + path, { method, body: form, cache: "no-store" });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      detail = readDetail(await response.json(), detail);
    } catch {
      // Kein JSON — dann bleibt der Statustext.
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

// ── Typen ──────────────────────────────────────────────────────────────────────

export type GrowStatus = "planned" | "active" | "paused" | "completed" | "aborted";

/** Ergebnis von `POST /edge-cameras` (WP-218). */
export interface EdgeCameraSetup {
  node_id: string;
  camera_id: string;
  grow_id: string | null;
  /** Klartext, **einmal**. Nicht gespeichert, nicht wiederholbar. */
  token: string;
  /** Fertiger Ausschnitt fuer `/etc/motherplant-camera-edge/config.yaml`. */
  config_yaml: string;
  hinweis: string;
}

/** Eine eingerichtete Edge-Kamera mit dem Zustand ihres Node (`GET /edge-cameras`). */
export interface EdgeCameraStatus {
  camera_id: string;
  camera_name: string;
  node_id: string | null;
  grow_id: string | null;
  enabled: boolean;
  node_status: string | null;
  last_seen_at: string | null;
  /** Was der Pi zuletzt gemeldet hat. `null` heisst: noch nie ein Heartbeat. */
  edge: Record<string, unknown> | null;
}

export interface Grow {
  id: string;
  number: number;
  name: string;
  status: GrowStatus;
  started_at: string;
  ended_at: string | null;
  plant_count: number;
  genetics: string | null;
  medium: string | null;
  notes: string | null;
  autonomy_level: number;
  electricity_price_per_kwh: number | null;
  day: number;
  is_experiment: boolean;
  experiment_question: string | null;
  experiment_primary_metric: string | null;
  baseline_grow_id: string | null;
}

export interface Reading {
  quantity: string;
  value: number | null;
  unit: string;
  zone: string | null;
  zone_name: string | null;
  stale: boolean;
  target_min: number | null;
  target: number | null;
  target_max: number | null;
  in_range: boolean | null;
}

/**
 * Eine Messgroesse an einem Ort.
 *
 * `state` ist dasselbe Vokabular wie unter `/monitoring` und kommt aus derselben
 * Funktion im Backend — damit dieselbe Zahl nicht auf zwei Seiten verschieden beurteilt
 * wird. `measured` heisst: gemessen, aber ohne Zielbereich, also **kein** „in Ordnung".
 */
export interface DashboardQuantity {
  quantity: string;
  sensor_id: string | null;
  value: number | null;
  unit: string;
  stale: boolean;
  derived: boolean;
  target_min: number | null;
  target: number | null;
  target_max: number | null;
  state: "ok" | "above" | "below" | "stale" | "measured" | "no_sensor" | "unknown";
  measured_at: string | null;
}

/** Ein Ort im Grow und alles, was dort gemessen wird. `key: null` = ohne Zone. */
export interface DashboardZone {
  key: string | null;
  name: string | null;
  quantities: DashboardQuantity[];
}

export interface DashboardDevice {
  device_id: string;
  name: string;
  type: string;
  output: number;
  power: boolean;
  usable: boolean;
  health: string;
  dimmable: boolean;
}

export interface DashboardAlert {
  severity: string;
  code: string;
  message: string;
  duration_s: number | null;
}

export interface Node {
  id: string;
  name: string;
  location: string | null;
  kind: string;
  status: "online" | "offline" | "fallback";
  firmware_version: string | null;
  available_firmware: string | null;
  ip_address: string | null;
  last_seen_at: string | null;
  heartbeat_timeout_s: number;
  sensor_count: number;
  /** Die MAC des Boards, wenn der Knoten am Kabel eingerichtet wurde (WP-166b2). */
  mac_address: string | null;
  /**
   * `unknown`, `pending` oder `confirmed`.
   *
   * **`confirmed` heisst: der Knoten hat sich beim Hub gemeldet** — nicht, dass die
   * serielle Ausgabe gut aussah. Ein Flash-Vorgang ohne Rueckmeldung laesst den Benutzer
   * im Dunkeln, und genau dort bricht es ab.
   */
  commissioning: "unknown" | "pending" | "confirmed";
}

export interface FirmwareRelease {
  id: string;
  target: string;
  version: string;
  notes: string | null;
  filename: string;
  size_bytes: number;
  checksum_sha256: string;
  created_at: string;
  /**
   * Ob diese Version auch auf ein **leeres** Board passt (WP-166b1).
   *
   * Das gewoehnliche Update-Image setzt Bootloader und Partitionstabelle im Flash
   * voraus; ein fabrikneuer ESP32 hat beides nicht. Ohne Factory-Image ist eine Version
   * fuer ein Update brauchbar und fuer die Erstinbetriebnahme nicht — und das muss die
   * Oberflaeche sagen koennen, **bevor** jemand ein Kabel ansteckt.
   */
  has_factory_image: boolean;
  factory_size_bytes: number | null;
  factory_checksum_sha256: string | null;
}

/**
 * Ein Board, das gerade am USB-Kabel des Hubs haengt (WP-166b2, ADR-0024).
 *
 * **Kein Geraetepfad.** Angesprochen wird ueber `key` (die USB-Kennung); `/dev/ttyUSB0`
 * ist keine Eigenschaft des Boards, sondern eine Reihenfolge — nach einem Portwechsel
 * heisst dasselbe Board anders. Wer den Pfad nie zu sehen bekommt, schreibt ihn auch nicht
 * auf.
 */
export interface AttachedBoard {
  key: string;
  label: string;
  chip: string | null;
  mac: string | null;
  /** Das Build-Ziel, aus dem Chip abgeleitet. `null` heisst „nicht sicher" — dann wird
   * nicht geraten, sondern gewaehlt. */
  target: string | null;
  usable: boolean;
  note: string | null;
  /** Der Knoten, der zu dieser MAC schon angelegt ist — damit niemand ein Board zweimal
   * einrichtet. */
  known_node_id: string | null;
}

export interface AttachedBoards {
  boards: AttachedBoard[];
  /** Warum nichts gefunden wurde. „Nichts gefunden" ist die haeufigste Antwort und die
   * nutzloseste. */
  hint: string | null;
  simulated: boolean;
}

export interface FlashResult {
  written_bytes: number;
  target: string;
  version: string;
  note: string | null;
}

export interface ProvisionResult {
  node_id: string;
  mac: string | null;
  saved: boolean;
  /** Was der **Knoten** zurueckgelesen hat — nicht, was geschickt wurde. */
  applied: Record<string, string>;
  errors: string[];
  missing: string[];
  log: string[];
  /** `pending`, bis der Knoten sich beim Hub meldet. Die serielle Ausgabe ist keine
   * Bestaetigung. */
  commissioning: "unknown" | "pending" | "confirmed";
}

export interface ProvisionRequest {
  node_id: string;
  name?: string | null;
  values?: Record<string, string>;
  include_hub_defaults?: boolean;
  reboot?: boolean;
}

/**
 * Was tatsaechlich auf dem Broker landet, wenn ein Update angestossen wird.
 *
 * Der Endpunkt gibt Topic und Nutzlast zurueck, statt nur „ok" zu sagen: ein Rollout
 * ist nicht sofort sichtbar (der Node laedt und flasht selbst, das dauert), und ohne
 * diese Rueckgabe waere nicht nachvollziehbar, was verschickt wurde.
 */
export interface OtaTrigger {
  topic: string;
  payload: Record<string, string>;
}

export interface DashboardLight {
  lights_on: boolean;
  source: string;
  description: string;
}

export interface Dashboard {
  grow: Grow;
  phase: string | null;
  phase_day: number | null;
  readings: Reading[];
  zones: DashboardZone[];
  metrics: Record<string, number>;
  devices: DashboardDevice[];
  alerts: DashboardAlert[];
  climate_stability: number | null;
  safety_configured: boolean;
  breach: string | null;
  light: DashboardLight;
  at: string;
}

export interface HealthComponent {
  status: "ok" | "degraded" | "down" | "not_configured";
  detail: string | null;
}

export interface Health {
  status: "ok" | "degraded" | "down";
  version: string;
  /** Kurzer Git-Hash des laufenden Stands; `null`, wenn unbekannt. */
  build?: string | null;
  mode: string;
  uptime_seconds: number;
  components: Record<string, HealthComponent>;
  /**
   * **Der Unterschied zwischen Form A und Form B** (ADR-0025). `true` heisst: diese Anlage
   * steht im Internet und gehoert einem Kunden ohne Hub — dort richtet er seine Nodes im
   * Browser ein (ADR-0026), weil das Backend im Rechenzentrum kein `/dev/ttyUSB*` erreicht.
   * `false` ist die lokale Anlage, und dort bleibt der Weg ueber den Hub.
   *
   * Diese drei Felder liefert `/health` seit WP-183a; sie fehlten hier nur im Typ — genau
   * die Drift, vor der Leitlinie 10 warnt.
   */
  public_instance: boolean;
  require_auth: boolean;
  require_node_token: boolean;
}

export interface SeriesPoint {
  time: string;
  value: number;
  min_value: number;
  max_value: number;
  samples: number;
}

export interface Series {
  sensor_id: string | null;
  sensor_type_id: string;
  zone_id: string | null;
  unit: string;
  bucket_seconds: number;
  source: string;
  points: SeriesPoint[];
}

/**
 * Groessen, die **nicht gemessen, sondern gerechnet** werden (WP-114).
 *
 * Sie liegen in einer anderen Tabelle als Messwerte und haben einen eigenen Endpunkt.
 * Der Verlauf fragte sie frueher ueber `/measurements/series` ab — syntaktisch
 * einwandfrei, und es konnte nie etwas zurueckkommen. Genau daran war der VPD
 * unsichtbar, ohne dass irgendwo ein Fehler erschien.
 */
export const DERIVED_QUANTITIES = new Set([
  "vpd",
  "leaf_vpd",
  "leaf_air_delta",
  "dew_point",
  "absolute_humidity",
  // Bildkennzahlen (WP-237) — dieselbe Falle wie oben: ohne diesen Eintrag ginge die
  // Abfrage an /measurements/series (Sensor-Rohwerte) und faende dort nie etwas.
  "canopy_cover",
  "growth_rate",
]);

export interface MetricSeries {
  metric: string;
  unit: string;
  zone_id: string;
  points: { time: string; value: number }[];
}

/** Das eine AC-Infinity-Konto der Anlage (WP-332) — nie das Passwort, §58. */
export interface ACInfinityAccount {
  configured: boolean;
  email: string | null;
  last_checked_at: string | null;
  last_error: string | null;
  healthy: boolean;
}

/** Ein Controller, wie ihn die AC-Infinity-Cloud meldet (WP-332). */
export interface ACInfinityDevice {
  dev_id: string;
  dev_name: string;
  dev_type: number;
  online: boolean;
}

export interface CameraControl {
  name: string;
  type: string;
  label: string;
  min: number | null;
  max: number | null;
  step: number | null;
  default: number | null;
  value: number | null;
  /** Eine Automatik sperrt diese Steuerung gerade — sie nimmt keinen Wert an. */
  inactive: boolean;
  /** Dieser Schalter sperrt andere, solange er an ist. */
  automatic: boolean;
  options: { value: number; label: string }[];
}

export interface CameraControls {
  supported: boolean;
  controls: CameraControl[];
  saved: Record<string, number>;
  saved_night: Record<string, number>;
  detail: string;
  /**
   * Die Kamera haengt an einem Edge Node (WP-233).
   *
   * `supported: false` **und** `remote: true` heisst nicht „nichts einzustellen",
   * sondern „von hier nicht abfragbar": das Geraet haengt an einem Pi, und der wird
   * nicht angesprochen (§20). Speichern geht trotzdem — der Node holt die Werte ab.
   */
  remote: boolean;
}

export interface CameraPreview {
  image: string;
  brightness: number;
  clipped: number;
  crushed: number;
  sharpness: number;
  usable: boolean;
  summary: string;
}

export interface CameraTune {
  controls: Record<string, number>;
  tried: number;
  summary: string;
  preview: CameraPreview | null;
}

export interface Alert {
  id: string;
  grow_id: string | null;
  severity: string;
  code: string;
  message: string;
  subject_id: string | null;
  value: number | null;
  limit_value: number | null;
  duration_s: number | null;
  raised_at: string;
  resolved_at: string | null;
  notified_channels: Record<string, string>;
}

export interface AuditEntry {
  id: string;
  occurred_at: string;
  actor_type: string;
  actor_id: string | null;
  subject_id: string;
  action: string;
  value_before: Record<string, number>;
  value_after: Record<string, number>;
  outcome: string;
  reason: string;
  automation_name: string | null;
  blocked_reason: string | null;
  repeat_count: number;
  last_repeated_at: string | null;
  effect: Record<string, number | string>;
  effectiveness: string | null;
}

/** Spiegelt `devices.models.DeviceRole` (WP-083). Geschlossene Liste — siehe dort. */
export type DeviceRole =
  | "exhaust"
  | "intake"
  | "circulation"
  | "heater"
  | "cooler"
  | "humidifier"
  | "dehumidifier"
  | "light"
  | "pump"
  | "co2";

export interface DeviceStatus {
  device_id: string;
  name: string;
  type: string;
  role: DeviceRole | null;
  driver_type: string;
  zone_id: string | null;
  enabled: boolean;
  usable: boolean;
  state: { power: boolean; output: number; power_w: number | null };
  capabilities: {
    dimming: boolean;
    min_output: number;
    max_output: number;
    output_step?: number | null;
  };
  /** Die **konfigurierten** Grenzen des Geräts — das, was sich ändern lässt. */
  min_output: number;
  max_output: number;
  health: {
    status: string;
    detail: string | null;
    checked_at: string | null;
    /** Wann der Treiber diesen Zustand zuletzt vom Gerät selbst bestätigt bekam —
     * nicht dasselbe wie `checked_at` (das ist nur, wann zuletzt geprüft wurde). */
    last_seen_at: string | null;
  };
  /** Schnitt aus konfigurierten Grenzen und Treiberfähigkeiten. **Ohne** die
   * Sicherheitsgrenzen des Grows — die legt die Safety Policy erst beim Schalten
   * darauf (Spec §34). */
  effective_min_output: number;
  effective_max_output: number;
  driver_error: string | null;
  /** Wann sich der Ausgang zuletzt tatsächlich geändert hat — nicht dasselbe wie
   * `health.last_seen_at` (das gilt auch bei unverändertem Zustand). */
  changed_at: string | null;
}

/** Spiegelt `automation.rules.Priority`. */
export type RulePriority = "low" | "normal" | "high" | "critical";

export interface RuleThreshold {
  above?: number | null;
  below?: number | null;
  /** Ab wann eine ausgelöste Regel ihren Ausgang loslässt (WP-433, „Halten“). */
  release?: number | null;
}

export interface RuleHysteresis {
  on_below?: number | null;
  off_above?: number | null;
  on_above?: number | null;
  off_below?: number | null;
}

/** Spiegelt `automation.rules.Trigger` — das Formular füllt Schwelle/Hysterese auf
 * Sensor/Kennzahl (WP-264) sowie ein Uhrzeitfenster (WP-292); `continuous` und der
 * Lichtplan-Trigger (`source: "clock"` ohne `window`) bleiben der API vorbehalten. */
/** Spiegelt `automation.rules.SecondaryCondition` (WP-296, WP-297): eine zweite,
 * unabhängige Hysterese, per `combine` mit dem Haupttrigger verknüpft — entweder
 * UND fürs Einschalten/ODER fürs Ausschalten (`and_on_or_off`, WP-296, z. B. Ablüfter
 * nur an, wenn Feuchte **und** Temperatur beide zu hoch sind) oder ODER fürs
 * Einschalten/UND fürs Ausschalten (`or_on_and_off`, WP-297, z. B. derselbe Ablüfter
 * kühlt auch bei reiner Hitze ohne hohe Feuchte). Nur mit einem Haupttrigger auf
 * `hysteresis` gültig. */
export type RuleCombine = "and_on_or_off" | "or_on_and_off";

export interface RuleSecondaryCondition {
  source: "sensor" | "metric";
  key: string;
  zone: string | null;
  hysteresis: RuleHysteresis;
  combine?: RuleCombine;
}

export interface RuleTrigger {
  source: "sensor" | "metric" | "clock";
  key: string | null;
  zone: string | null;
  threshold: RuleThreshold | null;
  hysteresis: RuleHysteresis | null;
  secondary?: RuleSecondaryCondition | null;
  /** Uhrzeitfenster als `["HH:MM", "HH:MM"]`, darf über Mitternacht gehen. Nur mit
   * `source: "clock"` (WP-292). */
  window?: [string, string] | null;
  continuous: boolean;
}

/** Spiegelt `automation.rules.Action` — genau eines von `device` oder `role`
 * (WP-267: „Gruppe von Geräten" ist die vorhandene Rolle, kein neues Konzept), und
 * genau eines von `output`/`delta`/`power`/`pid`/`light`. `role` ist nur mit `power`
 * oder `output` kombinierbar. `delta`, `pid`, `light`, `duration_s` bleiben der API
 * vorbehalten (WP-264 füllt nur `power`/`output`). */
export interface RuleAction {
  device?: string | null;
  role?: DeviceRole | null;
  output?: number | null;
  delta?: number | null;
  power?: boolean | null;
  pid?: unknown | null;
  light?: unknown | null;
  duration_s?: number | null;
}

export interface RuleConstraints {
  min_output?: number | null;
  max_output?: number | null;
}

/** Spiegelt `automation.rules.Rule` (Spec §18). */
export interface Rule {
  name: string;
  description?: string | null;
  enabled: boolean;
  trigger: RuleTrigger;
  conditions?: Record<string, unknown>;
  action: RuleAction;
  constraints?: RuleConstraints;
  cooldown_s: number;
  priority: RulePriority;
}

export interface Automation {
  id: string;
  grow_id: string | null;
  description_line: string;
  last_triggered_at: string | null;
  trigger_count: number;
  rule: Rule;
}

export interface ProposedAction {
  device_id: string;
  from_output: number;
  output: number;
  power: boolean;
  reason: string;
  automation_name: string;
  automation_id: string | null;
  priority: RulePriority;
  trigger_value: number | null;
  inputs: Record<string, unknown>;
  expires_at: string | null;
  line: string;
}

export interface SkippedRule {
  automation_id: string | null;
  automation_name: string;
  reason: string;
  detail: string | null;
}

export interface Evaluation {
  evaluated_at: string | null;
  actions: ProposedAction[];
  skipped: SkippedRule[];
}

/** Gewicht eines Befunds der Logikprüfung (WP-298) — verändert nichts, meldet nur. */
export type FindingSeverity = "info" | "warning" | "error";

export interface Finding {
  severity: FindingSeverity;
  code: string;
  message: string;
  rule_names: string[];
}

export interface ConsistencyCheck {
  findings: Finding[];
  checked_rules: number;
  phase_name: string | null;
}

/** Ein Vorschlag des Automatisierungs-Wizards (WP-299) — dieselbe Herleitung wie der
 * AI-Modus (Phase, Zielwerte, Lichtplan, vorhandene Geräte), aber unbesessen: der
 * Benutzer wählt, passt an und speichert jede Regel einzeln. */
export interface RuleSuggestion {
  rule: Rule;
  description_line: string;
}

export interface WizardSuggestions {
  ok: boolean;
  phase_name: string | null;
  problems: string[];
  warnings: string[];
  rules: RuleSuggestion[];
  notes: string[];
}

export interface WizardCreatedRule {
  id: string;
  name: string;
  description_line: string;
}

export interface NodeTransportInfo {
  /** `MQTT` oder `API`. */
  transport: string;
  /** Schluessel-Wert-Paare fuer `SET` — ohne die geraetespezifischen. */
  settings: Record<string, string>;
  /** Warum dieser Weg gerade nicht geht, im Wortlaut fuer den Benutzer. */
  problem: string | null;
}

export interface Quantity {
  id: string;
  unit: string;
  /** Wird berechnet statt gemessen — braucht keinen eigenen Sensor. */
  derived: boolean;
}

export interface SensorType {
  id: string;
  name: string;
  unit: string;
  category: string;
  min_value: number | null;
  max_value: number | null;
  is_builtin: boolean;
}

export interface Sensor {
  id: string;
  name: string;
  sensor_type_id: string;
  grow_id: string | null;
  zone_id: string | null;
  node_id: string | null;
  external_key: string | null;
  enabled: boolean;
  stale_after_s: number;
  offset: number;
  scale: number;
  last_value: number | null;
  last_seen_at: string | null;
}

export interface Zone {
  id: string;
  grow_id: string;
  key: string;
  name: string;
  description: string | null;
}

export interface Phase {
  id: string;
  grow_id: string;
  name: string;
  ordinal: number;
  started_at: string | null;
  ended_at: string | null;
  planned_days: number | null;
  targets: Record<string, { min?: number; target?: number; max?: number }>;
  light_schedule: LightSchedule;
}

/** Lichtplan einer Phase (Spec §12). Leeres Objekt heisst: kein Plan. */
export interface LightSchedule {
  on?: string;
  off?: string;
  ramp_min?: number;
  output?: number;
}

/** Feldbeschreibung aus dem `config_schema` eines Treibers (Spec §60). */
export interface DriverField {
  type?: string;
  required?: boolean;
  default?: unknown;
  unit?: string;
  example?: string;
}

export interface Driver {
  driver_type: string;
  version: string;
  description: string;
  config_schema: Record<string, DriverField>;
  /** Die Kamera liefert selbst, wird nicht abgefragt (WP-233/548) — braucht einen Node. */
  remote: boolean;
  /** Lässt sich schwenken/neigen/zoomen (WP-548). */
  ptz: boolean;
}

export interface DriversResponse {
  drivers: Driver[];
  errors: { source: string; error: string }[];
}

export interface SafetyStatus {
  grow_id: string;
  autonomy_level: number;
  limits: Record<string, unknown>;
  configured: boolean;
  breach: string | null;
  fail_safe_outputs: Record<string, number>;
}

export type EventSource =
  | "manual"
  | "automation"
  | "ai"
  | "system"
  | "sensor"
  | "device"
  /** Simulationsmodus (WP-474b): was die Automatik getan haette. Kein Vorgang. */
  | "simulation";

export interface TimelineEntry {
  id: string;
  day: number;
  occurred_at: string;
  type: string;
  source: EventSource;
  title: string;
  note: string | null;
  zone_id: string | null;
  subject_type: string | null;
  subject_id: string | null;
  image_ids: string[];
}

export interface ImageInfo {
  id: string;
  grow_id: string;
  zone_id: string | null;
  camera_id: string | null;
  event_id: string | null;
  captured_at: string;
  kind: "manual" | "interval" | "reference";
  image_format: string;
  width: number | null;
  height: number | null;
  size_bytes: number;
  caption: string | null;
}

/**
 * Adresse der Bilddatei.
 *
 * Eine Funktion und kein Feld in `ImageInfo`: der Ablageort ist eine Angelegenheit des
 * Backends (ADR-0009), und die Antwort gibt darum keinen Pfad heraus. Hier wird nur die
 * bekannte Endpunkt-Adresse gebildet.
 */
export interface CameraInfo {
  id: string;
  name: string;
  grow_id: string | null;
  zone_id: string | null;
  node_id: string | null;
  driver_type: string;
  driver_config: Record<string, unknown>;
  interval_minutes: number | null;
  reference_hour: number | null;
  /** In dieser Zeit wird nicht aufgenommen — schwarze Nachtbilder (WP-105). */
  night_skip_enabled: boolean;
  /** Ortszeit, `HH:MM:SS`. Kleiner als `night_end` heisst: Fenster ueber Mitternacht. */
  night_start: string | null;
  night_end: string | null;
  enabled: boolean;
  last_error: string | null;
  last_error_at: string | null;
  /** Ob sich diese Kamera schwenken/neigen/zoomen laesst (WP-548) — Eigenschaft des
   * Treibers, nicht der Zeile; die Oberflaeche zeigt PTZ-Bedienelemente nur damit. */
  ptz_capable: boolean;
  image_count: number;
  last_capture_at: string | null;
  last_image_id: string | null;
}

/** Ein PTZ-Befehl (WP-548) — mindestens eines von pan/tilt/zoom oder preset. */
export interface PtzCommand {
  pan?: "left" | "right" | "stop";
  tilt?: "up" | "down" | "stop";
  zoom?: "in" | "out" | "stop";
  speed?: number;
  preset?: number;
}

export interface Frame {
  image_id: string;
  captured_at: string;
  day: number;
  kind: "manual" | "interval" | "reference";
}

export interface Timelapse {
  grow_id: string;
  kind: string;
  count: number;
  first_at: string | null;
  last_at: string | null;
  video: { available: boolean; reason: string | null };
  frames: Frame[];
}

export interface ComparisonSide {
  day: number;
  image_id: string;
  captured_at: string;
  kind: string;
  note: string | null;
}

export interface Comparison {
  left: ComparisonSide;
  right: ComparisonSide;
  days_between: number;
}

export interface DeviceEnergy {
  device_id: string;
  name: string;
  type: string;
  kwh: number;
  measured_kwh: number;
  estimated_kwh: number;
  hours_on: number;
}

export interface Energy {
  grow_id: string;
  since: string;
  until: string;
  total_kwh: number;
  measured_kwh: number;
  estimated_kwh: number;
  by_type: Record<string, number>;
  devices: DeviceEnergy[];
  price_per_kwh: number | null;
  cost: number | null;
  without_power_data: string[];
  summary: string;
}

export type CostCategory = "water" | "consumable" | "hardware" | "other";

export interface CostEntry {
  id: string;
  grow_id: string | null;
  category: CostCategory;
  label: string;
  amount: number;
  occurred_on: string;
  quantity: number | null;
  unit: string | null;
  note: string | null;
  created_at: string;
}

export interface CategoryTotal {
  category: string;
  amount: number;
  quantity: number | null;
  unit: string | null;
  entries: number;
}

export interface DeviceCost {
  device_id: string;
  name: string;
  type: string;
  kwh: number;
  cost: number | null;
}

export interface CostSummary {
  grow_id: string;
  currency: string;
  electricity_kwh: number;
  electricity_cost: number | null;
  electricity_devices: DeviceCost[];
  grow_categories: CategoryTotal[];
  grow_total: number;
  installation_categories: CategoryTotal[];
  installation_total: number;
  note: string;
}

export interface Average {
  quantity: string;
  unit: string;
  value: number;
  samples: number;
}

export interface PhaseStability {
  phase: string;
  percent: number;
  samples: number;
  days: number;
}

export interface GrowReport {
  grow_id: string;
  number: number;
  name: string;
  status: string;
  started_at: string;
  ended_at: string | null;
  computed_at: string;
  duration_days: number;
  energy_kwh: number;
  energy_measured_kwh: number;
  energy_estimated_kwh: number;
  electricity_cost: number | null;
  /**
   * `null`, solange kein Strompreis hinterlegt und keine Kosten erfasst sind — das
   * Backend gibt hier `float | None` zurueck (`api/v1/grows.py`). Stand bis WP-070
   * faelschlich als `number` hier, weshalb der Typecheck den fehlenden Null-Fall auf dem
   * Dashboard nicht bemerkte und die Seite zur Laufzeit abstuerzte.
   */
  grow_cost_total: number | null;
  currency: string;
  water_litres: number | null;
  averages: Average[];
  stability_percent: number | null;
  stability_by_phase: PhaseStability[];
  interventions: {
    automation: number;
    ai: number;
    manual: number;
    system: number;
    total: number;
  };
  missing: string[];
  summary: string;
}

export interface CompareRow {
  metric: string;
  unit: string | null;
  direction: string;
  values: (number | null)[];
  per_day: boolean;
}

export interface Comparison {
  grow_ids: string[];
  columns: string[];
  rows: CompareRow[];
  caveats: string[];
}

export interface ExperimentOutcome {
  metric_key: string;
  metric_label: string;
  direction: string;
  unit: string | null;
  baseline: number | null;
  experiment: number | null;
  difference: number | null;
  percent: number | null;
  verdict: string;
}

export interface Experiment {
  grow_id: string;
  number: number;
  experiment_name: string;
  question: string | null;
  primary_metric: string | null;
  baseline_number: number | null;
  baseline_name: string | null;
  ready: boolean;
  outcome: ExperimentOutcome | null;
  caveats: string[];
  missing: string[];
  available_metrics: { key: string; label: string }[];
}

export interface ExportDataset {
  name: string;
  columns: string[];
  description: string;
  rows: number;
  csv: string;
  ndjson: string;
}

export interface ExportManifest {
  format_version: number;
  generated_at: string;
  grow: { id: string; number: number; name: string; status: string };
  datasets: ExportDataset[];
  not_included: string[];
  notes: string[];
  license_note: string;
  archive: string;
  parquet: { available: boolean; reason: string | null };
}

export interface Insight {
  id: string;
  grow_id: string;
  kind:
    | "rate"
    | "sensor_disagreement"
    | "no_effect"
    | "energy_drift"
    | "growth_decline"
    | "joint_finding";
  subject: string;
  message: string;
  evidence: Record<string, unknown>;
  first_seen_at: string;
  last_seen_at: string;
  occurrences: number;
  resolved_at: string | null;

  engine_version: string;
  feedback_helpful: boolean | null;
  feedback_comment: string | null;
  feedback_at: string | null;
}

/** Eine Vorhersage über eine Messgrösse und ihre spätere Selbstbenotung (WP-243). */
export interface Forecast {
  id: string;
  grow_id: string;
  quantity: string;
  kind: "target_band_exit";
  method_version: string;

  basis_value: number;
  basis_measured_at: string;
  trend_per_10min: number;
  sample_count: number;

  horizon_minutes: number;
  target_at: string;

  predicted_value: number;
  predicted_low: number;
  predicted_high: number;
  predicted_band_min: number | null;
  predicted_band_max: number | null;
  predicted_exit: boolean;

  resolution: "pending" | "hit" | "miss" | "no_data";
  resolved_at: string | null;
  resolution_reason: string | null;
  actual_value: number | null;
  actual_measured_at: string | null;
  actual_exit: boolean | null;

  created_at: string;
}

export interface ForecastQuality {
  method_version: string;
  quantity: string;
  sample_count: number;
  hits: number;
  misses: number;
  no_data: number;
  hit_rate: number | null;
  mean_absolute_error: number | null;
}

/**
 * Empfehlungen (Spec §55, WP-023a).
 *
 * `next_states` kommt vom Server: eine Oberfläche, die die Übergangsregel selbst nachbaut,
 * ist die zweite Fassung desselben Regelwerks — und die driftet.
 */
export type RecommendationStatus =
  | "new"
  | "accepted"
  | "rejected"
  | "executed"
  | "successful"
  | "unsuccessful"
  /** Nur vom Server vergeben (WP-330): der Anlass für einen Regel-Vorschlag ist entfallen,
   * bevor ein Mensch entschieden hat — kein Ablehnen, kein Knopf dafür. */
  | "superseded";

export interface Recommendation {
  id: string;
  grow_id: string;
  source:
    | "ineffective_device"
    | "energy_drift"
    | "assistant"
    | "rule_suggestion"
    | "adjustable_device";
  title: string;
  observation: string;
  reasoning: string;
  expected_result: string;
  risk: string;
  confidence: number;
  relevant_data: Record<string, unknown>;
  /**
   * Der konkrete Schaltvorgang, falls es einen gibt (§3, Level 3).
   *
   * `null` ist der Normalfall: die meisten Empfehlungen sind Hinweise. Bei der Nacht-Feuchte
   * hängt es an der Uhr — „15 Minuten vor Lights-Off" ist den ganzen Tag ein richtiger Hinweis
   * und nur eine Viertelstunde lang eine Aktion.
   */
  proposed_action: {
    device_id: string;
    output: number;
    duration_s: number;
    from_output: number;
    valid_until: string;
  } | null;
  /** Eine noch nicht angelegte Dauerregel, falls die Empfehlung eine ist (WP-265).
   * Höchstens eines von `proposed_action`/`proposed_rule` ist gesetzt. */
  proposed_rule: Record<string, unknown> | null;
  /** `Rule.describe()` der vorgeschlagenen Regel — für die Anzeige. */
  proposed_rule_line: string | null;
  audit_entry_id: string | null;
  executed_at: string | null;
  status: RecommendationStatus;
  status_note: string | null;
  status_changed_at: string | null;
  first_seen_at: string;
  last_seen_at: string;
  occurrences: number;
  next_states: RecommendationStatus[];
  /**
   * Ob „Annehmen" und „Ausführen" von hier aus zu einem Klick zusammenfallen dürfen
   * (WP-328). `true` nur auf Status `new`, mit einem Schaltvorgang und Autonomie-Level
   * ab der Ausführungsschwelle — vom Server berechnet, damit die Oberfläche die
   * Schwelle nicht selbst kennen muss.
   */
  can_execute_now: boolean;
}

export interface NotificationChannel {
  id: string;
  grow_id: string | null;
  name: string;
  channel_type: string;
  /** Geheimnisse stehen hier als `"***"` — auch nicht gekürzt (§58). */
  config: Record<string, unknown>;
  enabled: boolean;
  min_severity: string;
  last_success_at: string | null;
  last_error: string | null;
  last_error_at: string | null;
  /** Ob der **letzte Versuch** geklappt hat — nicht, ob der Kanal grundsätzlich taugt. */
  healthy: boolean;
}

export interface NotifierKind {
  key: string;
  version: string;
  description: string;
  config_schema: Record<
    string,
    { type?: string; required?: boolean; label?: string; hint?: string }
  >;
  secret_fields: string[];
}

export interface RetentionPreview {
  keep_days: number;
  cutoff: string | null;
  would_delete: number;
  bytes_freed: number;
  kept_daily: number;
  protected: number;
  deleted: number;
  note: string;
}

export interface AuthStatus {
  auth_required: boolean;
  users_exist: boolean;
  logged_in_as: string | null;
  role: "viewer" | "operator" | "admin" | "owner" | null;
  /** Ob dieser Zugang erst ein eigenes Passwort braucht (WP-124). Solange `true`, weist die
   *  API alles ausser dem Wechsel selbst ab. */
  must_change_password: boolean;
  cookie_secure: boolean;
}

export interface SensorTraffic {
  sensor_id: string;
  name: string;
  quantity: string;
  last_value_at: string | null;
  values_24h: number;
  /** Dieselbe Form wie `NodeTraffic.buckets`, aber nur für diesen Sensor (WP-270). */
  buckets: number[];
  bucket_seconds: number;
}

export interface NodeTraffic {
  node_id: string;
  name: string;
  status: string;
  ip_address: string | null;
  firmware_version: string | null;
  /** Aus dem Heartbeat — sagt „der Node lebt", nicht „er liefert". */
  last_seen_at: string | null;
  /** Der juengste Messwert irgendeines Sensors dieses Nodes. Darauf kommt es an. */
  last_value_at: string | null;
  values_24h: number;
  /** Feste Laenge, Luecken sind 0 — eine fehlende Stunde muss als Null dastehen. */
  buckets: number[];
  bucket_seconds: number;
  sensors: SensorTraffic[];
}

export interface Traffic {
  window_hours: number;
  bucket_seconds: number;
  generated_at: string;
  broker_connected: boolean;
  broker_received: number;
  broker_published: number;
  nodes: NodeTraffic[];
}

export interface AppUser {
  id: string;
  name: string;
  role: "viewer" | "operator" | "admin" | "owner";
  enabled: boolean;
  must_change_password: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface ApiTokenInfo {
  id: string;
  name: string;
  token_prefix: string;
  scope: "read" | "write";
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
  created_at: string;
}

export interface AgentProposal {
  id: string;
  grow_id: string;
  grow_name: string | null;
  kind: "safety_limits" | "autonomy_level";
  payload: Record<string, unknown>;
  current: Record<string, unknown> | null;
  reason: string;
  proposed_by: string;
  status: "pending" | "approved" | "rejected";
  created_at: string;
  decided_by: string | null;
  decided_at: string | null;
}

export function imageUrl(imageId: string): string {
  return `${BASE}/images/${imageId}/file`;
}

/**
 * Live-Ansicht einer Kamera — rollierende Einzelbilder, kein Video (WP-261, ADR-0030).
 *
 * Als `<img src=…>` einsetzbar: die Antwort ist `multipart/x-mixed-replace`, das jeder
 * Browser nativ als fortlaufend aktualisiertes Bild darstellt, ohne eigenen
 * Abspielcode. Die Verbindung bleibt offen, solange das `<img>`-Element gemountet ist —
 * es zu entfernen beendet die Live-Ansicht serverseitig (`StreamHub.abbestellen`).
 */
export function streamUrl(cameraId: string): string {
  return `${BASE}/cameras/${cameraId}/stream`;
}

export interface ActuateResult {
  device_id: string;
  requested: number;
  applied: number | null;
  verdict: string;
  constraint: string | null;
  detail: string | null;
  error: string | null;
  line: string;
}

/**
 * Ein bereits gesagter Satz im Gespräch mit dem Assistenten (WP-139).
 *
 * **Den Verlauf führt die Oberfläche.** Er geht bei jeder Frage mit hinaus, damit eine
 * Rückfrage („und warum?") sich auf das Vorherige beziehen kann; gespeichert wird er
 * nirgends. Wer die Seite verlässt, beginnt ein neues Gespräch.
 */
export interface AssistantTurn {
  role: "user" | "assistant";
  text: string;
}

/**
 * Ein akzeptiertes Problem in Insights (WP-380a) — nicht dasselbe wie das in WP-372
 * entfernte wirkungslose `acknowledged_at`. Verschwindet dadurch aus der dramatischen
 * Darstellung auf `/`, bis sich der Zustand wesentlich ändert (`state_snapshot`).
 */
export type AcknowledgementSubject = "alert" | "recommendation" | "forecast" | "insight";

export interface Acknowledgement {
  subject_kind: AcknowledgementSubject;
  subject_id: string;
  acknowledged_at: string;
  state_snapshot: Record<string, unknown>;
}

/**
 * Woher eine KI-berührte Aussage stammt (WP-153).
 *
 * **Eine Form für alle Flächen.** Vorher gab es dieselbe Angabe zweimal verschieden —
 * `generated_by` am Assistenten, Anbieter/Modell/Prompt-Version an der Bildaussage.
 */
export interface Herkunft {
  /** `"regel"` heisst: gerechnet, kein Modell beteiligt. Sonst `"anbieter/modell"`. */
  erzeugt_von: string;
  prompt_version: string | null;
  kontext_ref: string | null;
  erzeugt_am: string | null;
  /**
   * Dieselbe Aussage ohne Modell.
   *
   * Der tragende Teil: „mit KI" und „ohne KI" stehen damit nebeneinander, statt
   * beschrieben zu werden. `null` heisst, dass es ohne Modell nichts zu sagen gäbe —
   * bei einem Foto der Normalfall.
   */
  basis: string | null;
}

export interface TwinEnvironment {
  sensor_id: string;
  name: string;
  quantity: string;
  value: number;
  measured_at: string | null;
}

export interface TwinDeviceState {
  device_id: string;
  name: string;
  type: string;
  output: number | null;
  power: boolean | null;
  changed_at: string | null;
}

export interface TwinEffectModel {
  id: string;
  device_id: string;
  device_name: string;
  quantity: string;
  quantity_label: string;
  effect_per_output: number;
  effect_per_10_output: number;
  dispersion_per_output: number;
  uncertainty_per_output: number;
  uncertainty_per_10_output: number;
  samples: number;
  confidence: number;
  window_from: string;
  window_to: string;
  computed_at: string;
  method: string;
}

/** Gerät/Messgrößen-Paar mit Aktionen, aber noch unter der Mindestzahl (WP-377). */
export interface TwinCandidate {
  device_id: string;
  device_name: string;
  quantity: string;
  quantity_label: string;
  samples: number;
  needed: number;
}

export interface DigitalTwin {
  grow_id: string;
  current_environment: TwinEnvironment[];
  device_states: TwinDeviceState[];
  models: TwinEffectModel[];
  candidates: TwinCandidate[];
  minimum_samples: number;
}

/** Vorher-/Nachher-Ergebnis eines Lernlaufs statt nur des neuen Schnappschusses (WP-377). */
export interface DigitalTwinLearnResult {
  twin: DigitalTwin;
  new: string[];
  changed: string[];
  unchanged: string[];
  removed: string[];
}

// ── Aufrufe ────────────────────────────────────────────────────────────────────

/** Zielband einer Messgroesse, wie es fuer heute gilt (interpoliert, WP-082). */
export type TargetBand = { min?: number; target?: number; max?: number };

/** Eine Regel, die der AI-Modus erzeugt hat (WP-084). */
export type AiModeRule = {
  name: string;
  description: string | null;
  enabled: boolean;
  priority: string;
  last_triggered_at: string | null;
};

/** Was der AI-Modus gerade tut (WP-085). */
export type AiModeState = {
  enabled: boolean;
  dry_run: boolean;
  autonomy_level: number;
  phase: string | null;
  phase_day: number | null;
  planned_days: number | null;
  targets: Record<string, TargetBand>;
  rules: AiModeRule[];
  notes: string[];
  advance_due: boolean;
  advance_hint: string | null;
  leading_metric: string;
};

/** Gültige Werte für `AiModeState.leading_metric` (WP-471, `vpd_all_actuators` WP-497) —
 * dieselben wie `automation.synthesis.LEADING_METRICS` im Backend. */
export type LeadingMetric = "vpd" | "temperature+humidity" | "vpd_all_actuators";

/**
 * Zustand des Simulationsmodus (WP-474b): rechnet mit, was die Klima-Automatik täte,
 * ohne etwas zu schalten. Unabhängig vom AI-Modus selbst und von der Automatikstufe —
 * eigener Schalter, damit er auch läuft, während ein Referenzgerät (z. B. AC Infinity)
 * tatsächlich steuert.
 */
export type SimulationState = {
  enabled: boolean;
  ran_until: string | null;
  recorded: number;
};

/** Regler-Beiwerte für Temperatur und Feuchte (WP-479) — dieselben Felder wie
 * `automation.synthesis.PID_TUNING_FIELDS` im Backend. Gilt nur für **dimmbare**
 * Geräte dieser Rolle; ein reines An/Aus-Gerät regelt über eine Schwelle, nicht
 * über diese Werte. */
export type PidTuning = {
  temperature_kp: number;
  temperature_ki: number;
  temperature_kd: number;
  temperature_deadband: number;
  temperature_tolerance: number;
  humidity_kp: number;
  humidity_ki: number;
  humidity_kd: number;
  humidity_deadband: number;
  humidity_tolerance: number;
  humidity_confirm_cycles: number;
};

/** Was dem Start im Weg steht — vollstaendig, nicht das erste Hindernis. */
export type AiModePreflight = {
  ok: boolean;
  summary: string;
  problems: string[];
  warnings: string[];
  phase: string | null;
  roles_ok: boolean;
  missing_roles: string[];
  missing_sensor_types: string[];
  safety_missing: boolean;
};

export type AiModeReport = {
  enabled: boolean;
  ok: boolean;
  dry_run: boolean;
  summary: string;
  rules: string[];
  removed: number;
  notes: string[];
  skipped: { was: string; grund: string }[];
  problems: string[];
  warnings: string[];
};

/**
 * Eine Zeile der Tabelle „Zielwerte für heute" (WP-376a, Konzept Abschnitt 4.1) — was
 * AutoFlower für diese Messgrösse tatsächlich tut, aus echten Geräten und Regeln
 * abgeleitet. Ersetzt die feste Frontend-Liste `GEREGELT`.
 */
export type TargetUsage = {
  quantity: string;
  label: string;
  controlled: boolean;
  controlling_roles: string[];
  device_ids: string[];
  explanation: string;
};

/**
 * Ein Gerät aus `GET /devices` (WP-376a) — anders als `DeviceStatus` (Cache-Zustand,
 * `GET /devices/status`) die reine Registrierung inklusive Rollen-/Ausschlussstatus.
 */
export type Device = {
  id: string;
  name: string;
  type: string;
  role: DeviceRole | null;
  excluded_from_automation: boolean;
  grow_id: string | null;
  zone_id: string | null;
  node_id: string | null;
  enabled: boolean;
  driver_type: string;
  driver_config: Record<string, unknown>;
  control_mode: string;
  min_output: number;
  max_output: number;
  min_switch_interval_s: number;
  max_runtime_s: number | null;
  rated_power_w: number | null;
  description: string | null;
};

/** Ein Phasen-Template aus der Bibliothek (WP-082). */
export type PhaseTemplate = {
  id: string;
  key: string;
  version: number;
  name: string;
  description: string | null;
  medium: string | null;
  cultivar_type: string | null;
  is_system: boolean;
  source: string | null;
  data: {
    phases?: TemplatePhase[];
    priority?: Record<string, string[]>;
    safety?: Record<string, number>;
    [key: string]: unknown;
  };
  created_at: string;
};

export type TemplatePhase = {
  key: string;
  name: string;
  ordinal: number;
  planned_days?: number;
  notes?: string;
  targets?: Record<string, { min?: number; target?: number; max?: number }>;
  ramps?: Record<string, { day: number; target: number }[]>;
  light_schedule?: { on?: string; off?: string; ramp_min?: number };
  [key: string]: unknown;
};

/** Wie es um **eine** Messgroesse steht (WP-089). */
export type QuantityStatus = {
  quantity: string;
  label: string;
  unit: string | null;
  value: number | null;
  measured_at: string | null;
  target_min: number | null;
  target: number | null;
  target_max: number | null;
  /** ok | above | below | stale | no_sensor | no_input | measured */
  state: string;
  deviation: number | null;
  position: number | null;
  share_in_range: number | null;
  trend: number | null;
  /** Der liefernde Sensor/Node, für den Datenfluss in den Messdetails (WP-270). */
  sensor_id: string | null;
  node_id: string | null;
};

/**
 * Betreibt diese Anlage schaltbare Geräte? (WP-147)
 *
 * Anlagenweit, nicht je Grow: Verkabelung ist eine Eigenschaft des Zelts. `false` blendet
 * alles Gerätespezifische aus — Schaltpanel, Automation, Regel-Assistent, Erfahrung,
 * Autonomie-Level und die Gerätekarten der Einstellungen.
 */
export type Betriebsart = {
  geraetesteuerung: boolean;
  /** Wie viele Grows beim Abschalten auf Autonomie-Level 0 gesetzt wurden. */
  grows_zurueckgesetzt?: number;
};

/** Der Phasenueberblick: ist gerade alles in Ordnung? (WP-089) */
export type Monitoring = {
  /** ok | warning | unknown */
  overall: string;
  summary: string;
  phase: {
    name: string | null;
    day: number | null;
    planned_days: number | null;
    template_name: string | null;
    cultivar_type: string | null;
    medium: string | null;
  };
  light: { lights_on: boolean; source: string; description: string };
  quantities: QuantityStatus[];
  out_of_range: string[];
  without_sensor: string[];
  at: string;
};

/** Eine gefundene, noch nicht eingerichtete Kamera (WP-091). */
export type AvailableCamera = {
  driver_type: string;
  name: string;
  config: Record<string, unknown>;
  usable: boolean;
  note: string | null;
  already_configured: boolean;
};

export type AvailableCameras = {
  cameras: AvailableCamera[];
  /** Warum wohl nichts gefunden wurde — meist: nicht in den Container durchgereicht. */
  hint: string | null;
};

export const api = {
  health: () => request<Health>("/health"),
  forecasts: (growId: string) =>
    request<Forecast[]>(`/forecasts?grow_id=${encodeURIComponent(growId)}`),
  forecastQuality: (growId: string) =>
    request<ForecastQuality[]>(`/forecasts/quality?grow_id=${encodeURIComponent(growId)}`),
  digitalTwin: (growId: string) => request<DigitalTwin>(`/digital-twin/${growId}`),
  learnDigitalTwin: (growId: string) =>
    request<DigitalTwinLearnResult>(`/digital-twin/${growId}/learn`, { method: "POST" }),
  availableCameras: () => request<AvailableCameras>("/cameras/available"),
  monitoring: (growId: string) => request<Monitoring>(`/monitoring/${growId}`),
  aiMode: (growId: string) => request<AiModeState>(`/ai-mode/${growId}`),
  aiModePreflight: (growId: string) =>
    request<AiModePreflight>(`/ai-mode/${growId}/preflight`),
  aiModeTargetUsage: (growId: string) =>
    request<TargetUsage[]>(`/ai-mode/${growId}/target-usage`),
  setAiMode: (growId: string, enabled: boolean) =>
    request<AiModeReport>(`/ai-mode/${growId}`, {
      method: "PUT",
      body: JSON.stringify({ enabled }),
    }),
  rebuildAiMode: (growId: string) =>
    request<AiModeReport>(`/ai-mode/${growId}/rebuild`, { method: "POST" }),
  setLeadingMetric: (growId: string, leadingMetric: LeadingMetric) =>
    request<AiModeReport>(`/ai-mode/${growId}/leading-metric`, {
      method: "PUT",
      body: JSON.stringify({ leading_metric: leadingMetric }),
    }),
  pidTuning: (growId: string) => request<PidTuning>(`/ai-mode/${growId}/pid-tuning`),
  setPidTuning: (growId: string, changed: Partial<PidTuning>) =>
    request<AiModeReport>(`/ai-mode/${growId}/pid-tuning`, {
      method: "PUT",
      body: JSON.stringify(changed),
    }),
  simulation: (growId: string) => request<SimulationState>(`/ai-mode/${growId}/simulation`),
  setSimulation: (growId: string, enabled: boolean) =>
    request<SimulationState>(`/ai-mode/${growId}/simulation`, {
      method: "PUT",
      body: JSON.stringify({ enabled }),
    }),
  phaseTemplates: () => request<PhaseTemplate[]>("/phase-templates"),
  createPhaseTemplate: (body: {
    key: string;
    name: string;
    description: string | null;
    medium: string | null;
    cultivar_type: string | null;
    source: string | null;
    data: PhaseTemplate["data"];
  }) =>
    request<PhaseTemplate>("/phase-templates", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  applyPhaseTemplate: (key: string, growId: string, replace: boolean) =>
    request<{
      ok: boolean;
      summary: string;
      phases: string[];
      skipped: { was: string; grund: string }[];
    }>(`/phase-templates/${key}/apply/${growId}`, {
      method: "POST",
      body: JSON.stringify({ replace }),
    }),
  grows: () => request<Grow[]>("/grows"),
  dashboard: (growId: string) => request<Dashboard>(`/grows/${growId}/dashboard`),
  timeline: (growId: string) => request<TimelineEntry[]>(`/events/timeline/${growId}`),
  createNote: (body: Record<string, unknown>) =>
    request<TimelineEntry>("/events", { method: "POST", body: JSON.stringify(body) }),
  updateEvent: (eventId: string, body: Record<string, unknown>) =>
    request<TimelineEntry>(`/events/${eventId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteEvent: (eventId: string) =>
    request<void>(`/events/${eventId}`, { method: "DELETE" }),
  costs: (params: { growId?: string; installation?: boolean }) =>
    request<CostEntry[]>(
      params.installation
        ? "/costs?installation=true"
        : params.growId
          ? `/costs?grow_id=${params.growId}`
          : "/costs",
    ),
  costSummary: (growId: string) => request<CostSummary>(`/costs/summary?grow_id=${growId}`),
  report: (growId: string) => request<GrowReport>(`/grows/${growId}/report`),
  experiment: (growId: string) => request<Experiment>(`/grows/${growId}/experiment`),
  acknowledgements: (growId: string) =>
    request<Acknowledgement[]>(`/grows/${growId}/acknowledgements`),
  acknowledge: (growId: string, subjectKind: AcknowledgementSubject, subjectId: string) =>
    request<Acknowledgement>(`/grows/${growId}/acknowledgements`, {
      method: "POST",
      body: JSON.stringify({ subject_kind: subjectKind, subject_id: subjectId }),
    }),
  unacknowledge: (growId: string, subjectKind: AcknowledgementSubject, subjectId: string) =>
    request<void>(
      `/grows/${growId}/acknowledgements/${subjectKind}/${encodeURIComponent(subjectId)}`,
      { method: "DELETE" },
    ),
  notificationChannels: (growId?: string) =>
    request<NotificationChannel[]>(
      `/notifications/channels${growId ? `?grow_id=${growId}` : ""}`,
    ),
  notifierKinds: () =>
    request<{ kinds: NotifierKind[]; errors: unknown[]; note: string }>(
      "/notifications/providers",
    ),
  createChannel: (body: Record<string, unknown>) =>
    request<NotificationChannel>("/notifications/channels", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateChannel: (id: string, body: Record<string, unknown>) =>
    request<NotificationChannel>(`/notifications/channels/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteChannel: (id: string) =>
    request<void>(`/notifications/channels/${id}`, { method: "DELETE" }),
  testChannel: (id: string) =>
    request<{ delivered: boolean; detail: string }>(`/notifications/channels/${id}/test`, {
      method: "POST",
    }),
  retentionPreview: (growId?: string) =>
    request<RetentionPreview>(`/images/retention${growId ? `?grow_id=${growId}` : ""}`),
  runRetention: (growId?: string) =>
    request<RetentionPreview>(`/images/retention${growId ? `?grow_id=${growId}` : ""}`, {
      method: "POST",
    }),
  traffic: (hours = 24) => request<Traffic>(`/nodes/traffic/overview?hours=${hours}`),
  authStatus: () => request<AuthStatus>("/auth/status"),
  login: (name: string, password: string) =>
    request<AppUser>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ name, password }),
    }),
  logout: () => request<{ ended: boolean }>("/auth/logout", { method: "POST" }),
  users: () => request<AppUser[]>("/auth/users"),
  createUser: (body: { name: string; password: string; role?: string }) =>
    request<AppUser>("/auth/users", { method: "POST", body: JSON.stringify(body) }),
  updateUser: (id: string, body: { role?: string; enabled?: boolean }) =>
    request<AppUser>(`/auth/users/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  apiTokens: () => request<ApiTokenInfo[]>("/auth/tokens"),
  createApiToken: (body: { name: string; scope: string; expires_in_days: number }) =>
    request<ApiTokenInfo & { token: string }>("/auth/tokens", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  revokeApiToken: (id: string) => request<void>(`/auth/tokens/${id}`, { method: "DELETE" }),
  agentProposals: (status?: string) =>
    request<AgentProposal[]>(`/agent-proposals${status ? `?status=${status}` : ""}`),
  decideProposal: (id: string, decision: "approve" | "reject") =>
    request<AgentProposal>(`/agent-proposals/${id}/${decision}`, { method: "POST" }),
  changePassword: (current: string, next: string) =>
    request<{ sessions_ended: number }>("/auth/password", {
      method: "POST",
      body: JSON.stringify({ current, new: next }),
    }),
  recommendations: (growId: string, status?: RecommendationStatus) =>
    request<Recommendation[]>(
      `/recommendations?grow_id=${growId}${status ? `&status=${status}` : ""}`,
    ),
  exportManifest: (growId: string) => request<ExportManifest>(`/export/${growId}/manifest`),
  compareGrows: (ids: string[]) =>
    request<Comparison>(`/grows/compare?ids=${ids.join(",")}`),
  createCost: (body: Record<string, unknown>) =>
    request<CostEntry>("/costs", { method: "POST", body: JSON.stringify(body) }),
  updateCost: (entryId: string, body: Record<string, unknown>) =>
    request<CostEntry>(`/costs/${entryId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteCost: (entryId: string) => request<void>(`/costs/${entryId}`, { method: "DELETE" }),
  images: (growId: string, limit = 200) =>
    request<ImageInfo[]>(`/images?grow_id=${growId}&limit=${limit}`),
  timelapse: (growId: string, kind: string, hour?: number) =>
    request<Timelapse>(
      `/images/timelapse?grow_id=${growId}&kind=${kind}` +
        (hour === undefined ? "" : `&hour=${hour}`),
    ),
  compare: (growId: string, dayA: number, dayB: number) =>
    request<Comparison>(`/images/compare?grow_id=${growId}&day_a=${dayA}&day_b=${dayB}`),
  image: (imageId: string) => request<ImageInfo>(`/images/${encodeURIComponent(imageId)}`),
  /**
   * Adresse der Videodatei.
   *
   * Eine Adresse und kein `fetch`: der Download läuft über den Browser, damit ein 90 MB
   * grosses MP4 nicht erst durch den JavaScript-Speicher muss.
   */
  timelapseVideoUrl: (growId: string, kind: string, hour?: number) =>
    `${BASE}/images/timelapse/video?grow_id=${growId}&kind=${kind}` +
    (hour === undefined ? "" : `&hour=${hour}`),
  cameras: (growId?: string) =>
    request<CameraInfo[]>(growId ? `/cameras?grow_id=${growId}` : "/cameras"),
  cameraDrivers: () => request<DriversResponse>("/cameras/drivers"),
  /**
   * Einen Camera Edge Node in **einem** Aufruf einrichten (WP-218).
   *
   * Node, Kamera, Zuordnung und Token entstehen zusammen — drei einzelne Aufrufe waeren
   * drei Gelegenheiten, auf halber Strecke aufzuhoeren, und jeder Zwischenstand ist
   * stumm (eine Kamera ohne `node_id` weist am Ingest jedes Bild mit 403 ab).
   *
   * `cloud_url` schickt der Browser mit, weil **nur er** die Adresse kennt, unter der ein
   * Geraet diese Anlage erreicht: das Backend sieht seinen Containernamen, nicht den
   * Namen im Zertifikat. Sie wird nicht gespeichert, sondern steht einmal im
   * zurueckgegebenen YAML-Block.
   *
   * Der Token kommt **einmal** zurueck (ADR-0008) und ist danach nicht mehr zu bekommen.
   */
  setupEdgeCamera: (body: Record<string, unknown>) =>
    request<EdgeCameraSetup>("/edge-cameras", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  edgeCameras: () => request<EdgeCameraStatus[]>("/edge-cameras"),
  createCamera: (body: Record<string, unknown>) =>
    request<CameraInfo>("/cameras", { method: "POST", body: JSON.stringify(body) }),
  updateCamera: (cameraId: string, body: Record<string, unknown>) =>
    request<CameraInfo>(`/cameras/${cameraId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  /**
   * Zeitplan abschalten.
   *
   * Eigener Endpunkt, weil `null` in einem PATCH von „nicht mitgesendet" nicht zu
   * unterscheiden ist — ein leeres Formularfeld würde sonst still die Intervallaufnahme
   * abschalten.
   */
  clearCameraSchedule: (
    cameraId: string,
    what: { interval: boolean; reference: boolean },
  ) =>
    request<CameraInfo>(
      `/cameras/${cameraId}/schedule?interval=${what.interval}&reference=${what.reference}`,
      { method: "DELETE" },
    ),
  captureNow: (cameraId: string, kind?: string) =>
    request<CameraInfo>(`/cameras/${cameraId}/capture${kind ? `?kind=${kind}` : ""}`, {
      method: "POST",
    }),
  /** PTZ-Befehl anfordern (WP-548) — nur eine Anforderung, keine Ausfuehrung von hier
   * aus: der Edge Node holt sie beim naechsten Abruf ab (ADR-0029-Muster). */
  ptz: (cameraId: string, command: PtzCommand) =>
    request<CameraInfo>(`/cameras/${cameraId}/ptz`, {
      method: "POST",
      body: JSON.stringify(command),
    }),
  // ── AC-Infinity-Konto (WP-332) ──────────────────────────────────────────────
  acInfinityAccount: () => request<ACInfinityAccount>("/ac-infinity/account"),
  saveACInfinityAccount: (email: string, password: string) =>
    request<ACInfinityAccount>("/ac-infinity/account", {
      method: "PUT",
      body: JSON.stringify({ email, password }),
    }),
  deleteACInfinityAccount: () =>
    request<void>("/ac-infinity/account", { method: "DELETE" }),
  acInfinityDevices: () => request<ACInfinityDevice[]>("/ac-infinity/devices"),
  // ── Betriebsart: beobachtet die Anlage nur, oder steuert sie auch? (WP-147) ──
  betriebsart: () => request<Betriebsart>("/settings/betriebsart"),
  setzeBetriebsart: (geraetesteuerung: boolean) =>
    request<Betriebsart>("/settings/betriebsart", {
      method: "PUT",
      body: JSON.stringify({ geraetesteuerung }),
    }),

  // ── Backup: Zeitplan, USB-Stick, Wiederherstellung (WP-463) ──────────────────
  backup: () => request<BackupOverview>("/settings/backup"),
  saveBackupPlan: (plan: Omit<BackupPlan, "interval_h">) =>
    request<BackupPlan>("/settings/backup", { method: "PUT", body: JSON.stringify(plan) }),
  runBackup: () => request<BackupOutcome>("/settings/backup/run", { method: "POST" }),
  usbAction: (action: "format" | "mount" | "unmount", device: string, confirm?: string) =>
    request<{ request_id: string }>("/settings/backup/usb", {
      method: "POST",
      body: JSON.stringify({ action, device, confirm }),
    }),
  usbResult: (id: string) =>
    request<{ done: boolean; ok: boolean | null; message: string | null }>(
      `/settings/backup/usb/requests/${id}`,
    ),
  setMediaTarget: (target: "internal" | "usb") =>
    request<{ target: string }>("/settings/backup/media-target", {
      method: "PUT",
      body: JSON.stringify({ target }),
    }),
  restoreOverview: () => request<RestoreOverview>("/settings/backup/restore"),
  startRestore: (key: string, confirm: string, passphrase?: string) =>
    request<RestoreJob>("/settings/backup/restore", {
      method: "POST",
      body: JSON.stringify({ key, confirm, passphrase: passphrase || null }),
    }),
  uploadBackup: async (file: File) => {
    const response = await fetch(`${BASE}/settings/backup/upload/${file.name}`, {
      method: "PUT",
      body: file,
      cache: "no-store",
    });
    if (!response.ok) {
      let detail = response.statusText;
      try {
        detail = readDetail(await response.json(), detail);
      } catch {
        // Kein JSON — dann bleibt der Statustext.
      }
      throw new ApiError(response.status, detail);
    }
  },

  // ── Bildeinstellungen (WP-115) ──────────────────────────────────────────────
  cameraControls: (cameraId: string) =>
    request<CameraControls>(`/cameras/${cameraId}/controls`),
  saveCameraControls: (cameraId: string, controls: Record<string, number>, night = false) =>
    request<CameraInfo>(`/cameras/${cameraId}/controls`, {
      method: "PUT",
      body: JSON.stringify({ controls, night }),
    }),
  cameraPreview: (cameraId: string, controls: Record<string, number>) =>
    request<CameraPreview>(`/cameras/${cameraId}/preview`, {
      method: "POST",
      body: JSON.stringify({ controls, night: false }),
    }),
  tuneCamera: (cameraId: string) =>
    request<CameraTune>(`/cameras/${cameraId}/tune`, { method: "POST" }),
  deleteCamera: (cameraId: string, force = false) =>
    request<void>(`/cameras/${cameraId}${force ? "?force=true" : ""}`, {
      method: "DELETE",
    }),
  /**
   * Ein Bild ablegen.
   *
   * Ohne `Content-Type`: bei `FormData` setzt der Browser ihn selbst, samt der
   * `boundary`. Wer ihn hier von Hand setzt, schickt eine Anfrage, deren Rumpf niemand
   * mehr zerlegen kann — deshalb geht dieser Aufruf nicht durch `request`.
   */
  uploadImage: async (form: FormData): Promise<ImageInfo> => {
    const response = await fetch(`${BASE}/images`, { method: "POST", body: form });
    if (!response.ok) {
      let detail = response.statusText;
      try {
        const body = (await response.json()) as { detail?: string };
        detail = body.detail ?? detail;
      } catch {
        // Kein JSON — dann bleibt der Statustext.
      }
      throw new ApiError(response.status, detail);
    }
    return (await response.json()) as ImageInfo;
  },
  deleteImage: (imageId: string) =>
    request<void>(`/images/${imageId}`, { method: "DELETE" }),
  // Eine Zeitreihe, gleich ob gemessen oder gerechnet. **Die Fallunterscheidung liegt
  // hier und nur hier** — der Verlauf soll nicht wissen muessen, aus welcher Tabelle
  // eine Kurve stammt, sonst wandert dieselbe Bedingung frueher oder spaeter in jede
  // Seite, die eine Kurve zeichnet.
  series: async (growId: string, quantity: string, range: string): Promise<Series> => {
    if (!DERIVED_QUANTITIES.has(quantity)) {
      return request<Series>(
        `/measurements/series?grow_id=${growId}&sensor_type_id=${quantity}&range=${range}`,
      );
    }
    // Ohne `zone_id`: der Server sucht die Zone und sagt in der Antwort, welche es
    // wurde. Ein fest mitgegebenes Leerzeichen traefe die grow-weiten Kennzahlen und
    // damit nie einen VPD.
    const metrik = await request<MetricSeries>(
      `/metrics/series?grow_id=${growId}&metric=${quantity}&range=${range}`,
    );
    return {
      sensor_id: null,
      sensor_type_id: quantity,
      zone_id: metrik.zone_id || null,
      unit: metrik.unit,
      bucket_seconds: 0,
      source: "derived",
      // `min_value`/`max_value` gleich dem Wert: die Kennzahl kommt als eine Zahl je
      // Zeitpunkt: ein Band zu zeichnen, das es nicht gibt, waere eine Behauptung.
      points: metrik.points.map((punkt) => ({
        time: punkt.time,
        value: punkt.value,
        min_value: punkt.value,
        max_value: punkt.value,
        samples: 1,
      })),
    };
  },
  sensorSeries: (sensorId: string, range: string) =>
    request<Series>(
      `/measurements/series?sensor_id=${encodeURIComponent(sensorId)}&range=${range}`,
    ),
  zoneSeries: async (
    growId: string,
    quantity: string,
    zoneId: string,
    range: string,
  ): Promise<Series> => {
    const params = `grow_id=${encodeURIComponent(growId)}&zone_id=${encodeURIComponent(zoneId)}&range=${range}`;
    if (!DERIVED_QUANTITIES.has(quantity))
      return request<Series>(
        `/measurements/series?${params}&sensor_type_id=${encodeURIComponent(quantity)}`,
      );
    const result = await request<MetricSeries>(
      `/metrics/series?${params}&metric=${encodeURIComponent(quantity)}`,
    );
    return {
      sensor_id: null,
      sensor_type_id: quantity,
      zone_id: result.zone_id || null,
      unit: result.unit,
      bucket_seconds: 0,
      source: "derived",
      points: result.points.map((point) => ({
        time: point.time,
        value: point.value,
        min_value: point.value,
        max_value: point.value,
        samples: 1,
      })),
    };
  },
  deviceStatus: (growId?: string) =>
    request<DeviceStatus[]>(
      growId ? `/devices/status?grow_id=${growId}` : "/devices/status",
    ),
  actuate: (deviceId: string, output: number, reason: string) =>
    request<ActuateResult>(`/devices/${deviceId}/actuate`, {
      method: "POST",
      body: JSON.stringify({ output, reason }),
    }),
  alerts: (growId: string, onlyOpen = true) =>
    request<Alert[]>(`/alerts?grow_id=${growId}&only_open=${onlyOpen}`),
  audit: (growId: string, limit = 50, deviceId?: string) =>
    request<AuditEntry[]>(
      `/audit?grow_id=${growId}&limit=${limit}` +
        (deviceId ? `&subject_id=${deviceId}` : ""),
    ),
  automations: (growId: string) => request<Automation[]>(`/automations?grow_id=${growId}`),
  createAutomation: (growId: string | null, rule: Rule) =>
    request<Automation>("/automations", {
      method: "POST",
      body: JSON.stringify({ grow_id: growId, rule }),
    }),
  updateAutomation: (id: string, body: { rule?: Rule; enabled?: boolean }) =>
    request<Automation>(`/automations/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteAutomation: (id: string) =>
    request<void>(`/automations/${id}`, { method: "DELETE" }),
  previewAutomation: (growId: string, rule: Rule) =>
    request<Evaluation>("/automations/preview", {
      method: "POST",
      body: JSON.stringify({ grow_id: growId, rule }),
    }),
  evaluateAutomations: (growId: string) =>
    request<Evaluation>(`/automations/evaluate?grow_id=${growId}`, { method: "POST" }),
  checkAutomationConsistency: (growId: string) =>
    request<ConsistencyCheck>(`/automations/consistency-check?grow_id=${growId}`),
  automationWizardSuggestions: (growId: string) =>
    request<WizardSuggestions>(`/automation-wizard/${growId}/suggestions`),
  applyAutomationWizard: (growId: string, rules: Rule[]) =>
    request<WizardCreatedRule[]>(`/automation-wizard/${growId}/apply`, {
      method: "POST",
      body: JSON.stringify({ rules }),
    }),
  // ── Einrichten ───────────────────────────────────────────────────────────────

  createGrow: (body: Record<string, unknown>) =>
    request<Grow>("/grows", { method: "POST", body: JSON.stringify(body) }),
  updateGrow: (growId: string, body: Record<string, unknown>) =>
    request<Grow>(`/grows/${growId}`, { method: "PATCH", body: JSON.stringify(body) }),
  adoptFromGrow: (growId: string, fromGrowId: string) =>
    request<{ sensors: number; devices: number; zones_created: string[] }>(
      `/grows/${growId}/adopt`,
      { method: "POST", body: JSON.stringify({ from_grow_id: fromGrowId }) },
    ),
  growDeletion: (id: string) =>
    request<{ counts: Record<string, number>; allowed: boolean }>(`/grows/${id}/deletion`),
  purgeGrow: (id: string, confirmation: string) =>
    request<{ deleted: boolean; media_cleanup_pending: boolean }>(`/grows/${id}/purge`, {
      method: "POST",
      body: JSON.stringify({ confirmation }),
    }),
  zones: (growId: string) => request<Zone[]>(`/grows/${growId}/zones`),
  createZone: (growId: string, body: Record<string, unknown>) =>
    request<Zone>(`/grows/${growId}/zones`, { method: "POST", body: JSON.stringify(body) }),
  deleteZone: (growId: string, zoneId: string) =>
    request<void>(`/grows/${growId}/zones/${zoneId}`, { method: "DELETE" }),

  phases: (growId: string) => request<Phase[]>(`/grows/${growId}/phases`),
  updatePhase: (growId: string, phaseId: string, body: Record<string, unknown>) =>
    request<Phase>(`/grows/${growId}/phases/${phaseId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  activatePhase: (growId: string, phaseId: string) =>
    request<Phase>(`/grows/${growId}/phases/activate`, {
      method: "POST",
      body: JSON.stringify({ phase_id: phaseId }),
    }),

  sensorTypes: () => request<SensorType[]>("/sensors/types"),
  /**
   * Groessen, fuer die ein **Zielbereich** moeglich ist (WP-201).
   *
   * Sensor-Typen **und** berechnete Kennzahlen. Nicht dasselbe wie `sensorTypes`: VPD ist
   * kein Sensor, sondern eine Rechnung aus Temperatur und Feuchte — und liess sich darum
   * bis WP-201 nirgends als Ziel setzen, obwohl die Phasenvorlagen es tun.
   */
  quantities: () => request<Quantity[]>("/sensors/quantities"),
  sensors: (growId?: string) =>
    request<Sensor[]>(growId ? `/sensors?grow_id=${growId}` : "/sensors"),
  createSensor: (body: Record<string, unknown>) =>
    request<Sensor>("/sensors", { method: "POST", body: JSON.stringify(body) }),
  updateSensor: (sensorId: string, body: Record<string, unknown>) =>
    request<Sensor>(`/sensors/${sensorId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  // `force`: ohne die Angabe antwortet der Server mit 409 und nennt, wie viele
  // Messwerte mitgingen (WP-043). Diese Meldung **ist** die Rückfrage — die Oberfläche
  // zeigt sie im Wortlaut und erfindet keinen eigenen Warntext.
  deleteSensor: (sensorId: string, force = false) =>
    request<void>(`/sensors/${sensorId}${force ? "?force=true" : ""}`, {
      method: "DELETE",
    }),

  nodes: () => request<Node[]>("/nodes"),
  /**
   * Meldet einen Node an, der **ohne** serielle Leitung am Backend eingerichtet wurde
   * (ADR-0026) — der Weg des Kunden ohne Hub.
   *
   * Die MAC gehoert dazu, wenn sie bekannt ist: sie ist die Eigenschaft des Geraets, die
   * Kennung nur die Beschriftung. Ist das Board schon unter einer **anderen** Kennung
   * bekannt, behaelt es sie und die Antwort sagt es (`kennung_beibehalten`) — an einer
   * Kennung haengen Messwerte, Aktoren und Topics.
   */
  /**
   * Was der Einrichtungsweg auf ein Board schreiben soll (WP-211).
   *
   * **Die Anlage weiss, wie sie erreichbar ist; der Browser weiss es nicht** — er kennt nur
   * die Adresse der Oberflaeche. Bis WP-211 stand `api.host` hier fest verdrahtet; mit dem
   * Schalter MQTT/API waeren das zwei Fassungen derselben Frage geworden.
   */
  nodeTransport: () => request<NodeTransportInfo>("/provisioning/node-transport"),
  registerNode: (node: {
    node_id: string;
    name?: string;
    mac_address?: string;
    /** Build-Ziel des geflashten Images — damit kuenftige Updates den Node finden (WP-209). */
    target?: string;
  }) =>
    request<{ node_id: string; kennung_beibehalten: boolean }>("/nodes", {
      method: "POST",
      body: JSON.stringify(node),
    }),
  /**
   * Erzeugt ein Node-Token und **ersetzt** ein vorhandenes (ADR-0008).
   *
   * Der Klartext kommt **einmal** zurueck und wird nicht gespeichert. Beim Einrichten im
   * Browser geht er von hier direkt ueber die serielle Leitung auf den Node — er landet nie
   * in einem Image (ADR-0026, ADR-0024: keine vorgeflashten Nodes).
   */
  createNodeToken: (nodeId: string) =>
    request<{ node_id: string; token: string }>(
      `/nodes/${encodeURIComponent(nodeId)}/token`,
      { method: "POST" },
    ),
  /**
   * Einen Node aus der Liste entfernen (WP-168).
   *
   * Kein Eingriff an der Hardware: meldet sich der Node wieder, traegt ihn die Plattform
   * beim naechsten Meta-Topic erneut ein. Der Server lehnt mit 409 ab, wenn der Node
   * online ist oder noch Sensoren, Geraete oder Kameras an ihm haengen — die Meldung
   * nennt beides beim Namen und wird im Wortlaut angezeigt.
   */
  deleteNode: (nodeId: string) =>
    request<void>(`/nodes/${encodeURIComponent(nodeId)}`, { method: "DELETE" }),

  firmwareReleases: () => request<FirmwareRelease[]>("/firmware/releases"),
  /**
   * Das Factory-Image als Rohdaten — fuer den Erstflash im Browser (WP-186b).
   *
   * **Nicht ueber `request`**, weil das JSON erwartet. Und ohne Zwischenspeicher: ein Image
   * aus dem Cache waere die Fassung von gestern, und der Node liefe damit, ohne dass jemand
   * es sieht.
   */
  firmwareFactoryImage: async (releaseId: string): Promise<Uint8Array> => {
    const antwort = await fetch(
      `${BASE}/firmware/releases/${encodeURIComponent(releaseId)}/factory`,
      { cache: "no-store" },
    );
    if (!antwort.ok) {
      throw new ApiError(antwort.status, await antwort.text());
    }
    return new Uint8Array(await antwort.arrayBuffer());
  },
  // ── Einen Knoten am Kabel in Betrieb nehmen (WP-166b2/c, ADR-0024) ──────────────
  //
  // **Der Hub flasht, nicht der Browser.** Web Serial schied an zwei Punkten aus: es
  // verlangt einen Secure Context (die Anlage laeuft in der Vorgabe unter `http://`) und
  // haette die Broker-Zugangsdaten aus der API herausgezwungen (Spec §58, ADR-0024).
  attachedBoards: () => request<AttachedBoards>("/provisioning/boards"),
  /**
   * Dasselbe, aber mit Fortschritt (WP-166c).
   *
   * **Ein Fortschrittsbalken ist hier keine Zierde.** Das Schreiben dauert je nach Board
   * und Baudrate eine halbe bis anderthalb Minuten. Ohne Rueckmeldung sieht das aus wie
   * ein haengender Vorgang, und der naechste Griff ist der zum USB-Stecker — mitten im
   * Schreiben, mit einem halb beschriebenen Board als Ergebnis.
   *
   * Der Server schickt zeilenweise JSON (NDJSON). Die letzte Zeile traegt entweder
   * `result` oder `error`; ohne eine davon ist die Verbindung abgerissen, und das ist
   * etwas anderes als ein fehlgeschlagener Schreibvorgang.
   */
  flashBoardStream: async (
    key: string,
    releaseId: string,
    onProgress: (percent: number) => void,
  ): Promise<FlashResult> => {
    const response = await fetch(
      `${BASE}/provisioning/boards/${encodeURIComponent(key)}/flash/stream`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ release_id: releaseId }),
      },
    );
    if (!response.ok || !response.body) {
      let detail = response.statusText;
      try {
        detail = readDetail(await response.json(), detail);
      } catch {
        // Kein JSON — dann bleibt der Statustext.
      }
      throw new ApiError(response.status, detail);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let rest = "";
    let ergebnis: FlashResult | null = null;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      rest += decoder.decode(value, { stream: true });
      const zeilen = rest.split("\n");
      // Die letzte kann unvollstaendig sein — sie bleibt fuer den naechsten Durchlauf.
      rest = zeilen.pop() ?? "";
      for (const zeile of zeilen) {
        if (!zeile.trim()) continue;
        const ereignis = JSON.parse(zeile) as {
          percent?: number;
          result?: FlashResult;
          error?: string;
        };
        if (typeof ereignis.percent === "number") onProgress(ereignis.percent);
        if (ereignis.result) ergebnis = ereignis.result;
        if (ereignis.error) throw new ApiError(502, ereignis.error);
      }
    }
    if (!ergebnis) {
      throw new ApiError(
        502,
        "Die Verbindung zum Hub ist waehrend des Schreibens abgerissen. Ob das Board " +
          "vollstaendig beschrieben wurde, ist damit offen — den Vorgang wiederholen, " +
          "bevor es in Betrieb geht.",
      );
    }
    return ergebnis;
  },
  provisionBoard: (key: string, payload: ProvisionRequest) =>
    request<ProvisionResult>(`/provisioning/boards/${encodeURIComponent(key)}/provision`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  boardOutput: (key: string, seconds = 3) =>
    request<{ lines: string[] }>(
      `/provisioning/boards/${encodeURIComponent(key)}/output?seconds=${seconds}`,
    ),
  deleteFirmwareRelease: (releaseId: string) =>
    request<void>(`/firmware/releases/${releaseId}`, { method: "DELETE" }),
  /**
   * Stoesst ein Firmware-Update fuer **einen** Node an (WP-039b, ADR-0018).
   *
   * `grow` und `baseUrl` kommen vom Aufrufer, nicht aus der Konfiguration: ein Node ist
   * nicht an genau einen Grow gebunden (`Node` hat kein `grow_id`), und das Backend kennt
   * seine eigene, von aussen erreichbare Adresse grundsaetzlich nicht.
   */
  triggerOta: (nodeId: string, releaseId: string, grow: string, baseUrl: string) =>
    request<OtaTrigger>(`/nodes/${nodeId}/ota`, {
      method: "POST",
      body: JSON.stringify({ release_id: releaseId, grow, base_url: baseUrl }),
    }),
  uploadFirmwareRelease: (form: FormData) =>
    requestForm<FirmwareRelease>("/firmware/releases", form),

  drivers: () => request<DriversResponse>("/devices/drivers"),
  /**
   * Geräteliste mit Filtern (WP-376a) — für die Karte „Diese Geräte nutzt die
   * Klima-Automatik nicht" (Konzept Abschnitt 6). Anders als `deviceStatus()`
   * (Cache-Zustand für das Schaltpanel) liefert dies die reine Registrierung
   * inklusive `role`/`excluded_from_automation`.
   */
  devices: (
    params: {
      growId?: string;
      needsRoleDecision?: boolean;
      excludedFromAutomation?: boolean;
    } = {},
  ) => {
    const query = new URLSearchParams();
    if (params.growId) query.set("grow_id", params.growId);
    if (params.needsRoleDecision !== undefined)
      query.set("needs_role_decision", String(params.needsRoleDecision));
    if (params.excludedFromAutomation !== undefined)
      query.set("excluded_from_automation", String(params.excludedFromAutomation));
    const suffix = query.toString();
    return request<Device[]>(`/devices${suffix ? `?${suffix}` : ""}`);
  },
  createDevice: (body: Record<string, unknown>) =>
    request<Record<string, unknown>>("/devices", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateDevice: (deviceId: string, body: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/devices/${deviceId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteDevice: (deviceId: string, force = false) =>
    request<void>(`/devices/${deviceId}${force ? "?force=true" : ""}`, {
      method: "DELETE",
    }),

  safety: (growId: string) => request<SafetyStatus>(`/safety/${growId}`),
  setSafety: (growId: string, limits: Record<string, unknown>) =>
    request<SafetyStatus>(`/safety/${growId}`, {
      method: "PUT",
      body: JSON.stringify(limits),
    }),
};
