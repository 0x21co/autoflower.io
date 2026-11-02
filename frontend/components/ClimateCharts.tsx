"use client";

import { useMemo } from "react";
import { Chart, type ChartSeries } from "@/components/Chart";
import { api } from "@/lib/api";
import { label } from "@/lib/format";
import { usePersistentState, useLiveData } from "@/lib/hooks";
import { T } from "@/lib/i18n";

/** Zeitraeume aus Spec §24. */
const RANGES = [
  { key: "1h", label: "1 h" },
  { key: "6h", label: "6 h" },
  { key: "24h", label: "24 h" },
  { key: "7d", label: "7 d" },
  { key: "30d", label: "30 d" },
  { key: "entire", label: "Gesamter Grow" },
] as const;

/**
 * Groessen, die uebereinander gelegt werden koennen (Spec §24).
 *
 * **Die Farbe gehoert zur Messgroesse, nicht zu ihrem Rang in der Auswahl.** Eine
 * Temperaturkurve hat in jedem Diagramm dieselbe Farbe; ein Filter, der die Zahl der
 * Reihen aendert, faerbt die uebrigen nicht um. Wechselnde Farben je nach Auswahl
 * fuehren zu Fehllesungen.
 *
 * Die Werte sind CSS-Variablen und keine Hex-Angaben (WP-061): so liegt die Palette an
 * *einer* Stelle, und ein Wechsel des Erscheinungsbildes fasst diese Datei nicht an. Die
 * sechs Stufen stammen aus der geprueften Dunkel-Palette der Dataviz-Vorgaben und wurden
 * gegen die echte Kartenflaeche validiert — Helligkeitsband, Chroma, Farbfehlsichtigkeit
 * und Kontrast bestehen alle.
 */
const KLIMA_QUANTITIES = [
  { key: "temperature", color: "var(--series-2)" },
  { key: "humidity", color: "var(--series-1)" },
  { key: "co2", color: "var(--series-5)" },
  { key: "vpd", color: "var(--series-3)" },
  { key: "leaf_temperature", color: "var(--series-4)" },
  { key: "substrate_moisture", color: "var(--series-6)" },
] as const;

/**
 * Bildkennzahlen (WP-237) — eigene Gruppe, eigenes Diagramm.
 *
 * **Nicht in `KLIMA_QUANTITIES` gemischt.** Die sechs Klimafarben sind bereits
 * vollstaendig vergeben (WP-061); eine siebte bis zwoelfte Kategorie waere eine
 * generierte Farbe ohne Kontrast-/CVD-Pruefung — genau das verbieten die
 * Dataviz-Vorgaben. Zwei getrennte Diagramme duerfen dieselben sechs geprueften Farben
 * zweitverwenden, weil nie beide Gruppen gleichzeitig auf derselben Flaeche liegen.
 */
const VISION_QUANTITIES = [
  { key: "canopy_cover", color: "var(--series-3)" },
  { key: "growth_rate", color: "var(--series-6)" },
] as const;

const DEFAULT_QUANTITIES = ["temperature", "humidity"];

/**
 * Laedt Zeitreihen und Schaltvorgaenge zusammen.
 *
 * In **einem** Aufruf gebuendelt: Kurven und Marker muessen aus demselben Moment
 * stammen, sonst steht ein Schaltvorgang im Diagramm neben einer Kurve, die ihn noch
 * nicht kennt.
 */
async function load(growId: string, range: string, quantities: string[]) {
  const [series, audit] = await Promise.all([
    Promise.all(quantities.map((quantity) => api.series(growId, quantity, range))),
    api.audit(growId, 200),
  ]);
  return {
    series,
    // Blockierte Aktionen haben nichts bewirkt — sie als Marker zu zeichnen wuerde
    // eine Wirkung suggerieren, die es nicht gab.
    actions: audit.filter((entry) => entry.outcome !== "blocked"),
  };
}

/**
 * Baut die Reihen einer Gruppe (Klima oder Pflanzenbeobachtung) fürs Diagramm.
 *
 * Als eigenständige Funktion statt einer Closure im Komponentenkörper: eine Closure
 * bräuchte sich selbst als `useMemo`-Abhängigkeit (React würde sie sonst jedes Mal für
 * neu halten) — eine reine Funktion mit `data` als Parameter braucht das nicht.
 */
function toChartSeries(
  series: Awaited<ReturnType<typeof load>>["series"] | undefined,
  quantities: typeof KLIMA_QUANTITIES | typeof VISION_QUANTITIES,
): ChartSeries[] {
  return (series ?? [])
    .filter((loaded) => quantities.some((item) => item.key === loaded.sensor_type_id))
    .map((loaded) => ({
      series: loaded,
      color:
        quantities.find((item) => item.key === loaded.sensor_type_id)?.color ??
        "var(--muted)",
      label: label(loaded.sensor_type_id),
    }))
    .filter((item) => item.series.points.length > 0);
}

/**
 * Klimaverlauf als eigenstaendiger Baustein (WP-431): der komplette Inhalt von
 * `/charts` (Zeitraum, Messgroessen, Diagramme), aber ohne eigenen Kopf/Grow-Picker,
 * damit er auf `/charts` genauso wie eingebettet auf `/ueberwachung` funktioniert.
 */
export function ClimateCharts({ growId }: { growId: string }) {
  const [range, setRange] = usePersistentState<string>("motherplant.chart.range", "24h");
  const [active, setActive] = usePersistentState<string[]>(
    "motherplant.chart.quantities",
    DEFAULT_QUANTITIES,
  );
  // Ueber den Abfrage-Hook geladen, nicht mit einem eigenen Effekt: er setzt Zustand
  // nur in der asynchronen Rueckgabe und haelt beim Aktualisieren den letzten Wert.
  const { data, error, loading } = useLiveData(() => load(growId, range, active), growId, {
    // Hier bringt Echtzeit am meisten: 30 s Abfrage heisst bei einer Ein-Stunden-Ansicht,
    // dass der rechte Rand des Diagramms eine halbe Minute alt ist.
    fastMs: 30_000,
    slowMs: 60_000,
    pollKey: `${growId}-${range}-${active.join(",")}`,
  });

  const klimaChartData: ChartSeries[] = useMemo(
    () => toChartSeries(data?.series, KLIMA_QUANTITIES),
    [data],
  );
  const visionChartData: ChartSeries[] = useMemo(
    () => toChartSeries(data?.series, VISION_QUANTITIES),
    [data],
  );

  /**
   * Angehakte Groessen, zu denen es im Zeitraum nichts zu zeichnen gibt.
   *
   * **Sie werden benannt, nicht verschluckt** (WP-114). Eine leere Reihe fiel vorher
   * still aus dem Diagramm: man hakte VPD an, und es passierte einfach nichts — keine
   * leere Kurve, keine Meldung, kein Fehler. Der Verlauf fragte die Kennzahl jahrelang
   * an der falschen Stelle ab, und niemand konnte es sehen. Ein Diagramm, das
   * verschweigt, was es nicht zeigen kann, versteckt genau die Fehler, die man sucht.
   */
  const ohneDaten = (data?.series ?? [])
    .filter((loaded) => loaded.points.length === 0)
    .map((loaded) => label(loaded.sensor_type_id));

  const toggle = (quantity: string) =>
    setActive(
      active.includes(quantity)
        ? active.filter((item) => item !== quantity)
        : [...active, quantity],
    );

  const aktiveKlima = active.filter((key) =>
    KLIMA_QUANTITIES.some((item) => item.key === key),
  );
  const aktiveVision = active.filter((key) =>
    VISION_QUANTITIES.some((item) => item.key === key),
  );

  return (
    <>
      <div className="card">
        <div className="row" style={{ marginBottom: 12 }}>
          {RANGES.map((item) => (
            <button
              key={item.key}
              onClick={() => setRange(item.key)}
              style={
                range === item.key
                  ? { borderColor: "var(--accent)", color: "var(--text)" }
                  : undefined
              }
            >
              {item.label}
            </button>
          ))}
        </div>
        <div className="row">
          {KLIMA_QUANTITIES.map((item) => (
            <button
              key={item.key}
              onClick={() => toggle(item.key)}
              style={
                active.includes(item.key)
                  ? { borderColor: item.color, color: "var(--text)" }
                  : { opacity: 0.6 }
              }
            >
              <span className="swatch" style={{ background: item.color }} />
              {label(item.key)}
            </button>
          ))}
        </div>
      </div>

      {error && <p className="notice">{error}</p>}
      {ohneDaten.length > 0 && (
        <p className="notice">
          {ohneDaten.length === 1
            ? `Für ${ohneDaten[0]} liegen in diesem Zeitraum keine Werte vor.`
            : `Für ${ohneDaten.join(", ")} liegen in diesem Zeitraum keine Werte vor.`}
        </p>
      )}
      {aktiveKlima.length === 0 ? (
        <p className="empty">
          <T>Wähle eine Messgröße aus.</T>
        </p>
      ) : (
        <div className="card">
          {loading && klimaChartData.length === 0 ? (
            <p className="empty">
              <T>Wird geladen …</T>
            </p>
          ) : (
            <Chart data={klimaChartData} actions={data?.actions ?? []} />
          )}
        </div>
      )}

      {/* Pflanzenbeobachtung (WP-237) — eigene Gruppe, eigenes Diagramm: siehe
          Begründung bei VISION_QUANTITIES oben. */}
      <div className="card" style={{ marginTop: 24 }}>
        <p className="small muted" style={{ marginBottom: 8 }}>
          <T>Pflanzenbeobachtung</T>
        </p>
        <div className="row">
          {VISION_QUANTITIES.map((item) => (
            <button
              key={item.key}
              onClick={() => toggle(item.key)}
              style={
                active.includes(item.key)
                  ? { borderColor: item.color, color: "var(--text)" }
                  : { opacity: 0.6 }
              }
            >
              <span className="swatch" style={{ background: item.color }} />
              {label(item.key)}
            </button>
          ))}
        </div>
      </div>

      {aktiveVision.length > 0 && (
        <div className="card">
          {loading && visionChartData.length === 0 ? (
            <p className="empty">
              <T>Wird geladen …</T>
            </p>
          ) : (
            <Chart data={visionChartData} actions={data?.actions ?? []} />
          )}
        </div>
      )}

      <p className="small muted" style={{ marginTop: 14 }}>
        <T>
          Die senkrechten Linien markieren Schaltvorgänge aus dem Protokoll. So kannst du
          nachvollziehen, wie sich eine Änderung auf die Messwerte ausgewirkt hat.
        </T>
      </p>
    </>
  );
}
