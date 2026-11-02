import type { DeviceRole } from "@/lib/api";

/**
 * Deutsche Anzeigenamen und Gruppierung für `DeviceRole` (WP-266).
 *
 * Reine Anzeige-Zuordnung, wie `phaseLabel()` in `lib/phase-targets.ts` (WP-262) —
 * die Enum-Werte selbst (`devices.models.DeviceRole`) bleiben englisch, weil sie in
 * Regeln, der Regelsynthese und der API stehen und dort nicht umbenannt werden.
 */
const ROLE_LABEL: Record<DeviceRole, string> = {
  exhaust: "Abluft",
  intake: "Zuluft",
  circulation: "Umluft",
  heater: "Heizung",
  cooler: "Kühlung",
  humidifier: "Befeuchter",
  dehumidifier: "Entfeuchter",
  light: "Licht",
  pump: "Pumpe",
  co2: "CO₂",
};

export function roleLabel(role: DeviceRole): string {
  return ROLE_LABEL[role];
}

/**
 * Überschriften der Geräte-Übersicht (WP-266): dieselbe fachliche Gruppierung, die
 * der Benutzerauftrag konkret nannte („der Lüfter oder die Lampe") — keine Zone,
 * keine benutzerdefinierte Gruppe, nur die vorhandene Rolle.
 */
const ROLE_GROUP: Record<DeviceRole, string> = {
  light: "Beleuchtung",
  exhaust: "Lüftung",
  intake: "Lüftung",
  circulation: "Lüftung",
  heater: "Klima",
  cooler: "Klima",
  humidifier: "Klima",
  dehumidifier: "Klima",
  co2: "Klima",
  pump: "Bewässerung",
};

export const NO_ROLE_GROUP = "Ohne Rolle";

export function roleGroup(role: DeviceRole | null): string {
  return role === null ? NO_ROLE_GROUP : ROLE_GROUP[role];
}

/** Reihenfolge der Gruppen in der Übersicht — „Ohne Rolle" zuletzt, nie versteckt. */
export const ROLE_GROUP_ORDER = [
  "Beleuchtung",
  "Lüftung",
  "Klima",
  "Bewässerung",
  NO_ROLE_GROUP,
];

/** Reihenfolge der Rollen im Zuweisungs-Dropdown. */
export const ALL_ROLES: DeviceRole[] = [
  "light",
  "exhaust",
  "intake",
  "circulation",
  "heater",
  "cooler",
  "humidifier",
  "dehumidifier",
  "pump",
  "co2",
];
