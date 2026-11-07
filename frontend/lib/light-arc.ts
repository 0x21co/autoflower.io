/**
 * Rechnung hinter der Licht-Kachel und dem Fortschrittsring auf „Heute“ (WP-565).
 *
 * Reine Funktionen ohne DOM und ohne Uhr, damit sie sich mit `node --test` prüfen lassen.
 * Quelle der Zeiten ist der Lichtplan der laufenden Phase (`light_schedule.on/off`); ob das
 * Licht gerade wirklich an ist, sagt weiterhin das Dashboard, nicht diese Rechnung.
 */

const TAG = 1440;

/** „07:00“ oder „07:00:00“ → Minuten seit Mitternacht; sonst `null`. */
export function minutenAusUhrzeit(text: string | undefined | null): number | null {
  if (!text) return null;
  const treffer = /^(\d{1,2}):(\d{2})(?::\d{2})?$/.exec(text.trim());
  if (!treffer) return null;
  const h = Number(treffer[1]);
  const m = Number(treffer[2]);
  if (h > 24 || m > 59 || (h === 24 && m > 0)) return null;
  return (h * 60 + m) % TAG;
}

export interface Lichtfenster {
  /** Beginn in Minuten seit Mitternacht. */
  anMin: number;
  /** Dauer des Lichts in Minuten, 1…1439. */
  dauerMin: number;
  /** Fenster läuft über Mitternacht (z. B. 18:00–06:00). */
  ueberMitternacht: boolean;
}

/** Aus „an“ und „aus“ das Lichtfenster; `null`, wenn kein sinnvoller Plan vorliegt. */
export function lichtfenster(an?: string | null, aus?: string | null): Lichtfenster | null {
  const a = minutenAusUhrzeit(an);
  const b = minutenAusUhrzeit(aus);
  if (a === null || b === null || a === b) return null;
  const dauerMin = (b - a + TAG) % TAG;
  return { anMin: a, dauerMin, ueberMitternacht: a + dauerMin > TAG };
}

export interface Lichtstand {
  /** Nach Plan gerade an. */
  an: boolean;
  /** Minuten bis zum Ausschalten (an) bzw. bis zum Einschalten (aus). */
  bisWechselMin: number;
}

export function lichtstand(fenster: Lichtfenster, jetztMin: number): Lichtstand {
  const verstrichen = (((jetztMin - fenster.anMin) % TAG) + TAG) % TAG;
  const an = verstrichen < fenster.dauerMin;
  return { an, bisWechselMin: an ? fenster.dauerMin - verstrichen : TAG - verstrichen };
}

/** Die Lichtzeit auf der 24-Stunden-Achse als Anteile 0…1 (ein oder zwei Strecken). */
export function lichtstrecken(fenster: Lichtfenster): { von: number; bis: number }[] {
  const von = fenster.anMin / TAG;
  if (!fenster.ueberMitternacht) return [{ von, bis: von + fenster.dauerMin / TAG }];
  return [
    { von, bis: 1 },
    { von: 0, bis: (fenster.anMin + fenster.dauerMin - TAG) / TAG },
  ];
}

/** „8 h 18 min“, „45 min“, „2 h“. */
export function dauerText(min: number): string {
  const gerundet = Math.max(0, Math.round(min));
  const h = Math.floor(gerundet / 60);
  const m = gerundet % 60;
  if (h === 0) return `${m} min`;
  return m === 0 ? `${h} h` : `${h} h ${m} min`;
}

/** Minuten seit Mitternacht für eine Uhrzeit. */
export function minutenSeitMitternacht(zeit: Date): number {
  return zeit.getHours() * 60 + zeit.getMinutes();
}

/** Anteil 0…1 der Phase oder des Grows; nie außerhalb des Bereichs. */
export function fortschritt(tag: number, gesamt: number): number {
  if (!(gesamt > 0) || !Number.isFinite(tag)) return 0;
  return Math.min(1, Math.max(0, tag / gesamt));
}

/** `stroke-dashoffset` für einen Ring mit dem Radius `r` (Anteil 0…1 gefüllt). */
export function ringVersatz(anteil: number, r: number): number {
  const umfang = 2 * Math.PI * r;
  return umfang * (1 - Math.min(1, Math.max(0, anteil)));
}
