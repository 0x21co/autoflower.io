/**
 * Farbschema der Oberfläche (WP-565, ADR-0039).
 *
 * Zwei Schemata teilen sich dieselben Variablennamen aus `globals.css`:
 * - `graphit`: neutrales Dunkel mit Smaragd (Standard, Redesign-Variante F),
 * - `nachtwald`: das bisherige dunkle Grün (WP-527).
 *
 * Die Auswahl liegt im Browser (`localStorage`), nicht in der Anlage: sie ist eine
 * Geschmacksfrage des Geräts, kein Betriebszustand. Der Wert steht als
 * `data-theme` am `<html>`-Element; ein kleines Skript im `<head>` setzt ihn vor dem
 * ersten Zeichnen, damit die Seite nicht kurz im falschen Schema aufblitzt.
 */

export const FARBSCHEMEN = ["graphit", "nachtwald"] as const;
export type Farbschema = (typeof FARBSCHEMEN)[number];

export const STANDARD_FARBSCHEMA: Farbschema = "graphit";
export const FARBSCHEMA_SCHLUESSEL = "af-farbschema";

export function istFarbschema(wert: unknown): wert is Farbschema {
  return typeof wert === "string" && (FARBSCHEMEN as readonly string[]).includes(wert);
}

/** Gespeicherte Wahl oder der Standard; ein unbekannter Wert (alter Stand) zählt nicht. */
export function farbschemaAusSpeicher(roh: string | null | undefined): Farbschema {
  return istFarbschema(roh) ? roh : STANDARD_FARBSCHEMA;
}

/**
 * Inhalt des Skripts im `<head>`. Es darf nichts importieren und nie werfen — im privaten
 * Fenster kann schon der Zugriff auf `localStorage` fehlschlagen.
 */
export const FARBSCHEMA_STARTSKRIPT = `(function(){try{var t=localStorage.getItem(${JSON.stringify(
  FARBSCHEMA_SCHLUESSEL,
)});if(t==="graphit"||t==="nachtwald")document.documentElement.dataset.theme=t;}catch(e){}})();`;

/** Das gerade gesetzte Schema (aus `data-theme`); nur im Browser aufrufen. */
export function aktuellesFarbschema(): Farbschema {
  return farbschemaAusSpeicher(document.documentElement.dataset.theme);
}

/** Meldet jede Änderung von `data-theme` (auch aus einem anderen Bauteil). */
export function abonniereFarbschema(bei: () => void): () => void {
  const beobachter = new MutationObserver(bei);
  beobachter.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["data-theme"],
  });
  return () => beobachter.disconnect();
}

/** Setzt das Schema und merkt es sich. Ein gesperrter Speicher ist kein Fehler. */
export function setzeFarbschema(wert: Farbschema): void {
  document.documentElement.dataset.theme = wert;
  try {
    window.localStorage.setItem(FARBSCHEMA_SCHLUESSEL, wert);
  } catch {
    // Privates Fenster oder gesperrter Speicher: die Wahl gilt dann nur bis zum Neuladen.
  }
}
