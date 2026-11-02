/**
 * Zeitplan-Vorlagen für die Backup-Seite (WP-463a).
 *
 * Gespeichert wird immer ein Cron-Ausdruck (`backend/core/cron.py`); die Oberfläche bietet
 * dafür drei Vorlagen und „eigener Zeitplan". Ob ein gespeicherter Ausdruck zu einer Vorlage
 * passt, wird aus dem Ausdruck gelesen — es gibt keine zweite gespeicherte Wahrheit.
 */

export type Vorlage = "daily" | "weekly" | "hours" | "custom";

export interface Zeitplan {
  vorlage: Vorlage;
  /** `HH:MM`, für täglich und wöchentlich. */
  uhrzeit: string;
  /** 0 = Sonntag … 6 = Samstag, für wöchentlich. */
  wochentag: number;
  /** Alle wie viele Stunden, für „hours". */
  stunden: number;
  cron: string;
}

export const WOCHENTAGE = [
  "Sonntag",
  "Montag",
  "Dienstag",
  "Mittwoch",
  "Donnerstag",
  "Freitag",
  "Samstag",
];

const zweistellig = (zahl: number) => String(zahl).padStart(2, "0");

export function zuCron(plan: Zeitplan): string {
  const [stunde, minute] = plan.uhrzeit.split(":").map((teil) => Number(teil));
  switch (plan.vorlage) {
    case "daily":
      return `${minute} ${stunde} * * *`;
    case "weekly":
      return `${minute} ${stunde} * * ${plan.wochentag}`;
    case "hours":
      return `0 */${plan.stunden} * * *`;
    default:
      return plan.cron.trim();
  }
}

export function ausCron(cron: string | null): Zeitplan {
  const vorgabe: Zeitplan = {
    vorlage: "daily",
    uhrzeit: "03:00",
    wochentag: 0,
    stunden: 6,
    cron: cron ?? "0 3 * * *",
  };
  if (!cron) return vorgabe;
  const text = cron.trim();
  const uhrzeit = (minute: string | undefined, stunde: string | undefined) =>
    `${zweistellig(Number(stunde))}:${zweistellig(Number(minute))}`;

  const taeglich = /^(\d{1,2}) (\d{1,2}) \* \* \*$/.exec(text);
  if (taeglich)
    return { ...vorgabe, vorlage: "daily", uhrzeit: uhrzeit(taeglich[1], taeglich[2]) };

  const woechentlich = /^(\d{1,2}) (\d{1,2}) \* \* ([0-6])$/.exec(text);
  if (woechentlich) {
    return {
      ...vorgabe,
      vorlage: "weekly",
      uhrzeit: uhrzeit(woechentlich[1], woechentlich[2]),
      wochentag: Number(woechentlich[3]),
    };
  }

  const stuendlich = /^0 \*\/(\d{1,2}) \* \* \*$/.exec(text);
  if (stuendlich) return { ...vorgabe, vorlage: "hours", stunden: Number(stuendlich[1]) };

  return { ...vorgabe, vorlage: "custom", cron: text };
}

export function groesse(bytes: number): string {
  if (bytes < 1024 ** 2) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}
