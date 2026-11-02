// Automatikstufen und Löschumfang — die Texte, die der Oberfläche erklären, was eine
// Stufe tut und was beim Löschen eines Grows verschwindet (WP-378).
//
// Grundlage ist `docs/ANALYSE_UND_DATENLEBENSZYKLUS.md`: Die Anlage analysiert für jeden
// aktiven Grow unabhängig von der Stufe. Die Stufe bestimmt nur, welche *Handlung* daraus
// entstehen darf. `backend/tests/fixtures/automation_levels.json` ist die gemeinsame
// Matrix; Backend-Test, Frontend-Test und `scripts/automation_levels_check.py` prüfen
// dagegen.

export interface AutomationLevel {
  level: number;
  /** Auswahltext im Formular. */
  label: string;
  /** Neue Empfehlungen entstehen erst ab dieser Stufe. */
  newRecommendations: boolean;
  /** Eingerichtete Regeln dürfen Geräte schalten. */
  rulesAct: boolean;
  /** Empfehlungen lassen sich per Knopfdruck ausführen. */
  executeAfterApproval: boolean;
  /** Die KI darf Geräte selbst steuern. */
  aiActs: boolean;
}

export const AUTOMATION_LEVELS: AutomationLevel[] = [
  {
    level: 0,
    label: "0 — keine Steuerung",
    newRecommendations: false,
    rulesAct: false,
    executeAfterApproval: false,
    aiActs: false,
  },
  {
    level: 1,
    label: "1 — eingerichtete Regeln handeln",
    newRecommendations: false,
    rulesAct: true,
    executeAfterApproval: false,
    aiActs: false,
  },
  {
    level: 2,
    label: "2 — neue Empfehlungen",
    newRecommendations: true,
    rulesAct: true,
    executeAfterApproval: false,
    aiActs: false,
  },
  {
    level: 3,
    label: "3 — Ausführen nach Freigabe",
    newRecommendations: true,
    rulesAct: true,
    executeAfterApproval: true,
    aiActs: false,
  },
  {
    level: 4,
    label: "4 — KI mit Gerätegrenzen",
    newRecommendations: true,
    rulesAct: true,
    executeAfterApproval: true,
    aiActs: true,
  },
  {
    level: 5,
    label: "5 — KI mit allgemeinen Grenzen",
    newRecommendations: true,
    rulesAct: true,
    executeAfterApproval: true,
    aiActs: true,
  },
];

export const LEVEL_SELECT_OPTIONS = AUTOMATION_LEVELS.map((l) => ({
  value: String(l.level),
  label: l.label,
}));

/** Anzeigenamen der Datenarten im Löschdialog, je Datenbanktabelle mit Grow-Bezug. */
export const DELETION_LABELS: Record<string, string> = {
  measurement: "Messwerte",
  derived_metric: "Berechnete Werte",
  image: "Bilder",
  image_observation: "Bildanalysen",
  grow_event: "Timeline-Einträge",
  grow_phase: "Phasen",
  zone: "Zonen",
  cost_entry: "Kosten",
  automation: "Automationen",
  alert: "Alarme",
  audit_entry: "Aktionsprotokoll",
  insight: "Beobachtungen",
  forecast: "Prognosen",
  recommendation: "Empfehlungen",
  digital_twin_effect: "Wirkungsmodelle (gelernte Gerätewirkungen)",
  device_output: "Geräteverlauf",
  notification_channel: "Grow-Benachrichtigungen",
  output_hold: "Befristete Geräteaktionen",
  plant_observation: "Pflanzenbeobachtungen",
  user_acknowledgement: "Quittierungen",
};
