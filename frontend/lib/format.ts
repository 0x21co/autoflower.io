/**
 * Darstellung von Zahlen und Zustaenden.
 *
 * An einer Stelle, damit eine Temperatur ueberall gleich aussieht. Zwei Ansichten, die
 * dieselbe Zahl unterschiedlich runden, sehen wie ein Widerspruch aus.
 */

/** Nachkommastellen je Messgroesse. Eine Feuchte auf zwei Stellen ist Scheingenauigkeit. */
const PRECISION: Record<string, number> = {
  temperature: 1,
  leaf_temperature: 1,
  water_temperature: 1,
  humidity: 1,
  substrate_moisture: 1,
  co2: 0,
  light: 0,
  ppfd: 0,
  vpd: 2,
  leaf_vpd: 2,
  leaf_air_delta: 1,
  absolute_humidity: 2,
  dew_point: 1,
  canopy_cover: 1,
  growth_rate: 2,
};

const UNIT_LABEL: Record<string, string> = {
  celsius: "°C",
  percent: "%",
  ppm: "ppm",
  kpa: "kPa",
  g_m3: "g/m³",
  lux: "lx",
  watt: "W",
  umol_m2s: "µmol/m²s",
  kelvin: "K",
  celsius_per_10min: "°C/10min",
  percent_per_10min: "%/10min",
  ppm_per_10min: "ppm/10min",
  kpa_per_10min: "kPa/10min",
  percent_per_day: "%/Tag",
};

const QUANTITY_LABEL: Record<string, string> = {
  temperature: "Temperatur",
  humidity: "Luftfeuchtigkeit",
  co2: "CO₂",
  leaf_temperature: "Blatttemperatur",
  substrate_moisture: "Substratfeuchte",
  water_temperature: "Wassertemperatur",
  light: "Licht",
  ppfd: "PPFD",
  vpd: "VPD",
  leaf_vpd: "Blatt-VPD",
  leaf_air_delta: "Blatt-Luft-Differenz",
  absolute_humidity: "Absolute Feuchte",
  dew_point: "Taupunkt",
  zone_temperature_gradient: "Temperaturgradient",
  stability_overall: "Klimastabilität",
  stability_temperature: "Stabilität Temperatur",
  stability_humidity: "Stabilität Feuchte",
  stability_vpd: "Stabilität VPD",
  temperature_trend: "Temperaturtrend",
  humidity_trend: "Feuchtetrend",
  co2_trend: "CO₂-Trend",
  canopy_cover: "Pflanzenbedeckung",
  growth_rate: "Wachstumsrate",
};

export function label(quantity: string): string {
  return QUANTITY_LABEL[quantity] ?? quantity.replaceAll("_", " ");
}

export function unit(raw: string): string {
  return UNIT_LABEL[raw] ?? raw;
}

export function value(quantity: string, raw: number | null | undefined): string {
  if (raw === null || raw === undefined) return "—";
  return raw.toFixed(PRECISION[quantity] ?? 2);
}

/** Ein Trend braucht ein Vorzeichen: `+1.8` sagt mehr als `1.8`. */
export function signed(quantity: string, raw: number): string {
  const text = value(quantity, raw);
  return raw > 0 ? `+${text}` : text;
}

export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  return `${hours} h ${minutes % 60} min`;
}

export function time(iso: string): string {
  return new Date(iso).toLocaleTimeString("de-DE", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function dateTime(iso: string): string {
  return new Date(iso).toLocaleString("de-DE", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/**
 * ISO-Zeitstempel für ein `<input type="datetime-local">` (WP-513).
 *
 * Der Eingabetyp arbeitet in der Ortszeit des Browsers, nicht in UTC — `Date` liefert
 * mit `getFullYear()`/`getHours()`/… bereits die Ortszeit, `toISOString()` dagegen immer
 * UTC. Deshalb hier von Hand zusammengesetzt statt über `toISOString().slice(0, 16)`,
 * was den Zeitpunkt in eine andere Zeitzone verschieben würde.
 */
export function toDatetimeLocalValue(iso: string): string {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** Die Umkehrung von `toDatetimeLocalValue`: der Feldwert (Ortszeit) als ISO-UTC-Zeitstempel. */
export function fromDatetimeLocalValue(value: string): string {
  return new Date(value).toISOString();
}
