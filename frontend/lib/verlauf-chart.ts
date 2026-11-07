/**
 * Geometrie des Tagesdiagramms auf „Heute“ (WP-565, Redesign-Variante C): Kurve mit Fläche,
 * Zielband und Endpunkt in einem festen Koordinatenraum. Reine Rechnung ohne DOM, damit sie
 * sich mit `node --test` prüfen lässt; gezeichnet wird in `components/HeuteVerlauf.tsx`.
 */

export interface Punkt {
  /** Zeitpunkt in Millisekunden. */
  t: number;
  v: number;
}

export interface DiagrammGeometrie {
  linie: string;
  flaeche: string;
  /** Zielband als y-Koordinaten (oben kleiner); `null`, wenn kein Bereich bekannt ist. */
  band: { oben: number; unten: number } | null;
  ende: { x: number; y: number } | null;
  /** Waagerechte Hilfslinien. */
  gitter: number[];
}

const RAND = 14;

export function diagrammGeometrie(
  punkte: Punkt[],
  zielMin: number | null,
  zielMax: number | null,
  breite: number,
  hoehe: number,
): DiagrammGeometrie {
  const gitter = [0, 1, 2, 3, 4].map((i) => RAND + (i * (hoehe - 2 * RAND)) / 4);
  const gueltig = punkte
    .filter((p) => Number.isFinite(p.t) && Number.isFinite(p.v))
    .sort((a, b) => a.t - b.t);
  const hatBand = zielMin !== null && zielMax !== null && zielMax > zielMin;
  if (gueltig.length < 2) {
    return { linie: "", flaeche: "", band: null, ende: null, gitter };
  }

  // Wertebereich: die Kurve, dazu das Zielband, damit es nie aus dem Bild fällt.
  const werte = gueltig.map((p) => p.v);
  if (hatBand) werte.push(zielMin as number, zielMax as number);
  let lo = Math.min(...werte);
  let hi = Math.max(...werte);
  if (hi - lo < 1e-9) {
    lo -= 1;
    hi += 1;
  }
  const rand = (hi - lo) * 0.08;
  lo -= rand;
  hi += rand;

  const t0 = (gueltig[0] as Punkt).t;
  const t1 = (gueltig[gueltig.length - 1] as Punkt).t;
  const spanne = t1 - t0 || 1;
  const x = (t: number) => ((t - t0) / spanne) * breite;
  const y = (v: number) => hoehe - RAND - ((v - lo) / (hi - lo)) * (hoehe - 2 * RAND);

  const koords = gueltig.map((p) => [x(p.t), y(p.v)] as const);
  const linie = koords
    .map(([px, py], i) => `${i === 0 ? "M" : "L"}${px.toFixed(1)} ${py.toFixed(1)}`)
    .join(" ");
  const flaeche = `${linie} L${breite} ${hoehe} L0 ${hoehe}Z`;
  const letzter = koords[koords.length - 1] as readonly [number, number];

  return {
    linie,
    flaeche,
    band: hatBand ? { oben: y(zielMax as number), unten: y(zielMin as number) } : null,
    ende: { x: letzter[0], y: letzter[1] },
    gitter,
  };
}

/** Änderung zwischen erstem und letztem Punkt; `null` bei weniger als zwei Punkten. */
export function aenderung(punkte: Punkt[]): number | null {
  if (punkte.length < 2) return null;
  return (punkte[punkte.length - 1] as Punkt).v - (punkte[0] as Punkt).v;
}
