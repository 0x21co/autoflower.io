import type { DeviceRole } from "./api";
import { roleLabel } from "./device-roles.ts";

/**
 * Reine Anzeige-Logik für die Klima-Automatik-Seite (WP-376b).
 *
 * Getrennt von `app/ai-modus/page.tsx`, weil dieses Repo keinen Test-Unterbau für
 * gerenderte React-Komponenten hat (siehe `docs/STATUS.md`, WP-380c) — nur reine
 * Funktionen aus `lib/*.ts` lassen sich als Companion-Test prüfen (Muster aus
 * `lib/digital-twin.ts`, WP-377, und `lib/insight-resolution.ts`, WP-358).
 */

/** Ein Eintrag aus `AiModeState.rules` (WP-084). */
export interface RuleLike {
  name: string;
  description: string | null;
  enabled: boolean;
  priority: string;
  last_triggered_at: string | null;
}

/** `ai:<device-id>:<was>` — das stabile, von `automation/synthesis.py::_name()`
 * erzeugte Namensschema der Klima-Automatik-Regeln (Konzept Abschnitt 7). */
export interface ParsedRuleName {
  prefix: string;
  deviceId: string;
  what: string;
}

const RULE_NAME_PATTERN = /^([a-z0-9-]+):([a-z0-9-]+):([a-z0-9-]+)$/;

export function parseRuleName(name: string): ParsedRuleName | null {
  const match = RULE_NAME_PATTERN.exec(name);
  if (!match) return null;
  return { prefix: match[1]!, deviceId: match[2]!, what: match[3]! };
}

/** Nur `ai:`-Regeln sind von der Klima-Automatik synthetisiert (`RULE_PREFIX` in
 * `automation/synthesis.py`) — alles andere (z. B. `vorschlag:…` aus dem
 * Automations-Assistenten) bleibt technisch dargestellt, nicht falsch übersetzt. */
export const SYNTHESIS_PREFIX = "ai";

/**
 * Gruppenschlüssel für eine Steuerungsaufgabe (Konzept Abschnitt 4.4).
 *
 * `temperatur` und `temperatur-nacht` gehören fachlich zusammen ("Temperatur stabil
 * halten" gilt Tag wie Nacht), `plan` und `dunkel` ebenso (beides ist der Lichtplan).
 */
export function groupKeyFor(what: string): string {
  if (what === "temperatur" || what === "temperatur-nacht") return "temperatur";
  if (what === "feuchte") return "feuchte";
  if (what === "plan" || what === "dunkel") return "licht";
  if (what === "grundlast") return "grundlast";
  return what;
}

const GROUP_LABEL: Record<string, string> = {
  temperatur: "Temperatur stabil halten",
  feuchte: "Luftfeuchte im Zielbereich halten",
  licht: "Lichtplan einhalten",
  grundlast: "Gleichmäßig bewegen",
};

export function groupLabelFor(key: string): string {
  return GROUP_LABEL[key] ?? key;
}

/** Deutsche Beschriftung für `Rule.priority` (`automation/rules.py::Priority`) — ohne
 * sie kam der rohe englische Enum-Wert ("high") ungeuebersetzt bei einer Benutzerin an,
 * die mit "Priorität high" nichts anfangen konnte. */
const PRIORITY_LABEL: Record<string, string> = {
  low: "niedrig",
  normal: "normal",
  high: "hoch",
  critical: "kritisch",
};

export function priorityLabel(priority: string): string {
  return PRIORITY_LABEL[priority] ?? priority;
}

/**
 * Verständlicher Aufgabentext für ein `<device>:<was>`-Paar (Konzept Abschnitt 7's
 * Beispieltabelle, verallgemeinert statt der vier Beispiele hartkodiert).
 *
 * `role` ist die tatsächliche Rolle des Geräts (aus der Geräteliste, nicht aus dem
 * Regelnamen ableitbar) — sie entscheidet z. B., ob eine Feuchte-Regel "senkt" (Abluft)
 * oder "hält im Bereich" (Befeuchter/Entfeuchter/andere).
 */
export function taskText(what: string, role: DeviceRole | null): string {
  switch (what) {
    case "dunkel":
      return "Licht ausschalten — kein Lichtplan für diese Phase";
    case "plan":
      return "Phasenplan einhalten";
    case "grundlast":
      return role === "circulation" ? "gleichmäßig bewegen" : "Grundlast halten";
    case "temperatur":
      return "Temperatur stabil halten";
    case "temperatur-nacht":
      return "Temperatur nachts im Zielband halten";
    case "feuchte":
      return role === "exhaust"
        ? "hohe Luftfeuchte senken"
        : "Luftfeuchte im Zielbereich halten";
    default:
      return what.replaceAll("-", " ");
  }
}

/** Anzeigename für den Regelkopf, z. B. "Abluft – Temperatur stabil halten". */
export function ruleDisplayName(
  parsed: ParsedRuleName,
  role: DeviceRole | null,
  deviceName: string | null,
): string {
  const prefix = role ? roleLabel(role) : (deviceName ?? parsed.deviceId);
  return `${prefix} – ${taskText(parsed.what, role)}`;
}

/** Eine Zeile "Was AutoFlower gerade steuert" nach Übersetzung/Gruppierung. */
export interface DisplayRule {
  rule: RuleLike;
  parsed: ParsedRuleName | null;
  displayName: string;
  groupKey: string;
}

export function toDisplayRule(
  rule: RuleLike,
  roleOf: (deviceId: string) => DeviceRole | null,
  nameOf: (deviceId: string) => string | null,
): DisplayRule {
  const parsed = parseRuleName(rule.name);
  if (!parsed || parsed.prefix !== SYNTHESIS_PREFIX) {
    return { rule, parsed, displayName: rule.name, groupKey: "sonstige" };
  }
  const role = roleOf(parsed.deviceId);
  return {
    rule,
    parsed,
    displayName: ruleDisplayName(parsed, role, nameOf(parsed.deviceId)),
    groupKey: groupKeyFor(parsed.what),
  };
}

export interface RuleGroup {
  key: string;
  label: string;
  rules: DisplayRule[];
  anyActive: boolean;
}

/** Gruppiert Regeln nach Steuerungsaufgabe, in der Reihenfolge des ersten Auftretens
 * (stabil, kein Sortieren nach Text — sonst springt die Liste bei Übersetzung). */
export function groupRules(rules: RuleLike[], displayOf: (rule: RuleLike) => DisplayRule) {
  const order: string[] = [];
  const byKey = new Map<string, DisplayRule[]>();
  for (const rule of rules) {
    const display = displayOf(rule);
    if (!byKey.has(display.groupKey)) {
      byKey.set(display.groupKey, []);
      order.push(display.groupKey);
    }
    byKey.get(display.groupKey)?.push(display);
  }
  return order.map(
    (key): RuleGroup => ({
      key,
      label: key === "sonstige" ? "Weitere Regeln" : groupLabelFor(key),
      rules: byKey.get(key) ?? [],
      anyActive: (byKey.get(key) ?? []).some((entry) => entry.rule.enabled),
    }),
  );
}

/**
 * Ordnet einen Synthesehinweis (`SynthesisResult.notes`) möglichst einer Messgrösse zu
 * (Konzept Abschnitt 5) — textbasierte Heuristik, kein strukturiertes Feld vom Backend
 * (das wäre eine eigene, kleine Backend-Änderung, siehe STATUS.md „Was fehlt").
 *
 * Reihenfolge der Prüfung ist bewusst: ein Hinweis, der mit einer bekannten Geräte-ID
 * beginnt (`"<device-id>: …"`, das Muster aus `_hysteresis_for()`), lässt sich über die
 * Geräterolle einer Messgrösse zuordnen. Sonst entscheiden Schlüsselwörter.
 */
export function associateNote(
  note: string,
  deviceQuantity: (deviceId: string) => string | null,
): string | null {
  const deviceMatch = /^([a-z0-9-]+):\s/i.exec(note);
  if (deviceMatch) {
    const quantity = deviceQuantity(deviceMatch[1] ?? "");
    if (quantity) return quantity;
  }
  const lower = note.toLowerCase();
  if (
    lower.includes("vpd") ||
    lower.includes("blatttemperatur") ||
    lower.includes("feuchteband")
  )
    return "humidity";
  if (lower.includes("temperatur")) return "temperature";
  return null;
}

/**
 * Ist eine fehlende optionale Fähigkeit (`preflight.missing_roles`, nicht als
 * `roles_ok`-Blocker, sondern eine derzeit ungenutzte Gegenrichtung) für die aktuell
 * gültigen Zielwerte überhaupt relevant? (Konzept Abschnitt 4.3.)
 *
 * Angenäherte Regel, weil das Backend (noch) keine direkte "betrifft diesen Zielwert"-
 * Verknüpfung liefert: eine fehlende Rolle ist relevant, wenn `target-usage` für
 * mindestens eine von ihr typischerweise gesteuerte Messgrösse `controlled: false`
 * zurückgibt UND für diese Messgrösse überhaupt ein Zielband existiert.
 */
export interface TargetUsageLike {
  quantity: string;
  controlled: boolean;
}

/**
 * Welche Messgrössen überhaupt durch ein Gerät beeinflussbar sind — Spiegel der
 * Schlüssel von `automation.target_usage.QUANTITY_ROLES`
 * (`backend/automation/target_usage.py`), nicht dupliziert als "ist geregelt"-Annahme
 * (das liefert das Backend über `controlled`), sondern nur als "kann strukturell
 * überhaupt geregelt werden" — laut Backend-Doku eine Tatsache über
 * `devices.models.DeviceRole`, keine Annahme über einen einzelnen Grow, und daher
 * stabil genug für diese eine Unterscheidung. VPD/CO2/EC/pH sind bewusst nicht
 * enthalten: für sie ist "ungesteuert" der Normalfall, keine Fähigkeitslücke.
 */
const CONTROLLABLE_QUANTITIES = new Set(["temperature", "humidity"]);

/**
 * Fähigkeitslücken, die für die aktuellen Zielwerte relevant sind (Konzept Abschnitt
 * 4.3) — eine Messgrösse, die grundsätzlich geregelt werden könnte, es aber gerade
 * nicht wird (`controlled: false`, `target-usage`, WP-376a).
 *
 * Angenäherte Regel, weil das Backend nicht zusätzlich sagt, welche Rolle fehlt oder ob
 * "kein Gerät" oder "Gerät da, aber keine aktive Regel" der Grund ist — beides liefert
 * `target-usage` nur als denselben `explanation`-Text. Die Oberfläche verlinkt deshalb
 * verallgemeinert auf die Geräteliste statt eine einzelne Rolle vorzuschlagen (siehe
 * STATUS.md „Was fehlt").
 */
export function relevantCapabilityGaps(usage: TargetUsageLike[]): TargetUsageLike[] {
  return usage.filter(
    (entry) => CONTROLLABLE_QUANTITIES.has(entry.quantity) && !entry.controlled,
  );
}
