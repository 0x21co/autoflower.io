"use client";

import { useId, useMemo, useState } from "react";
import type { AuditEntry, Series } from "@/lib/api";
import { time, unit as unitLabel, value as formatValue } from "@/lib/format";
import { T } from "@/lib/i18n";

/**
 * Zeitreihendiagramm als handgezeichnetes SVG.
 *
 * Ohne Bibliothek, und das ist eine Entscheidung: die Kurven sind einfach (Zeit gegen
 * Wert, mehrere Serien uebereinander), `min`/`max` je Punkt liefert das Backend schon
 * mit, und ein SVG hat keine Abhaengigkeit und rendert auf einem Raspberry Pi ohne
 * Umwege. Sobald Zoom und Bereichsauswahl dazukommen, lohnt eine Bibliothek — vorher
 * waeren es 200 kB fuer eine Polylinie.
 *
 * **`min`/`max` werden als Band mitgezeichnet.** Eine Kurve nur aus Mittelwerten laesst
 * die Feuchtigkeitsspitze verschwinden, um die es in Spec §30 und §51 geht: bei einem
 * Zwei-Stunden-Bucket ist der Ausschlag im Mittel nicht mehr zu sehen. Das Band zeigt,
 * dass er da war.
 */

const PADDING = { top: 14, right: 18, bottom: 26, left: 52 };
const HEIGHT = 240;

export interface ChartSeries {
  series: Series;
  color: string;
  label: string;
}

/**
 * Prognose einer Messgroesse, wie sie ins Diagramm kommt (Spec §30, WP-021c).
 *
 * `mae` ist der **gemessene** mittlere Fehler dieses Horizonts, oder `null`, wenn noch kein
 * Backtest gelaufen ist. Der Unterschied wird gezeichnet: mit Spanne ein Band, ohne Spanne
 * eine gestrichelte Linie ohne Band — und nicht ein Band der Hoehe null, das wie
 * „fehlerfrei" aussieht.
 */
interface Marker {
  at: number;
  label: string;
  detail: string;
}

export function Chart({
  data,
  actions = [],
  height = HEIGHT,
}: {
  data: ChartSeries[];
  actions?: AuditEntry[];
  height?: number;
}) {
  const clipId = useId();
  const [hover, setHover] = useState<number | null>(null);
  const width = 900;

  const model = useMemo(() => build(data, width, height), [data, width, height]);

  const markers: Marker[] = useMemo(() => {
    if (model === null) return [];
    return actions
      .map((entry) => ({
        at: new Date(entry.occurred_at).getTime(),
        label: entry.subject_id,
        detail: `${entry.value_before.output ?? "?"} → ${entry.value_after.output ?? "?"} % · ${entry.reason}`,
      }))
      .filter((marker) => marker.at >= model.minTime && marker.at <= model.maxTime);
  }, [actions, model]);

  if (model === null) {
    return (
      <p className="empty">
        <T>Keine Messwerte im gewählten Zeitraum.</T>
      </p>
    );
  }

  return (
    <div className="chart">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
        role="img"
        aria-label={data.map((item) => item.label).join(", ")}
        onMouseLeave={() => setHover(null)}
        onMouseMove={(event) => {
          const box = event.currentTarget.getBoundingClientRect();
          const ratio = (event.clientX - box.left) / box.width;
          setHover(model.minTime + ratio * (model.maxTime - model.minTime));
        }}
      >
        <defs>
          <clipPath id={clipId}>
            <rect
              x={PADDING.left}
              y={PADDING.top}
              width={width - PADDING.left - PADDING.right}
              height={height - PADDING.top - PADDING.bottom}
            />
          </clipPath>
        </defs>

        {model.yTicks.map((tick) => (
          <g key={tick.value}>
            <line
              x1={PADDING.left}
              x2={width - PADDING.right}
              y1={tick.y}
              y2={tick.y}
              className="grid"
            />
            <text x={PADDING.left - 8} y={tick.y + 4} className="axis" textAnchor="end">
              {tick.text}
            </text>
          </g>
        ))}

        {model.xTicks.map((tick) => (
          <text key={tick.x} x={tick.x} y={height - 8} className="axis" textAnchor="middle">
            {tick.text}
          </text>
        ))}

        <g clipPath={`url(#${clipId})`}>
          {model.series.map((entry) => (
            <g key={entry.label}>
              {entry.band && (
                <path d={entry.band} fill={entry.color} opacity={0.16} stroke="none" />
              )}
              <path d={entry.line} fill="none" stroke={entry.color} strokeWidth={2} />
            </g>
          ))}

          {markers.map((marker, index) => {
            const x = model.toX(marker.at);
            return (
              <g key={`${marker.at}-${index}`}>
                <line
                  x1={x}
                  x2={x}
                  y1={PADDING.top}
                  y2={height - PADDING.bottom}
                  className="marker-line"
                />
                <circle cx={x} cy={PADDING.top + 4} r={3} className="marker-dot" />
              </g>
            );
          })}

          {hover !== null && (
            <line
              x1={model.toX(hover)}
              x2={model.toX(hover)}
              y1={PADDING.top}
              y2={height - PADDING.bottom}
              className="cursor-line"
            />
          )}
        </g>
      </svg>

      <div className="chart-legend">
        {model.series.map((entry, index) => (
          <span key={entry.label} className="row small">
            <span className="swatch" style={{ background: entry.color }} />
            {entry.label}
            <span className="muted">{unitLabel(data[index]!.series.unit)}</span>
            {!model.sameUnit && (
              // Ohne gemeinsame Achse traegt die Legende den Bereich — sonst hat die
              // Kurve keine Skala.
              <span className="muted num">
                {entry.low.toFixed(1)}–{entry.high.toFixed(1)}
              </span>
            )}
          </span>
        ))}
        {markers.length > 0 && (
          <span className="row small muted">
            <span className="swatch marker" />
            {markers.length} Aktion{markers.length === 1 ? "" : "en"}
          </span>
        )}
      </div>

      {hover !== null && <HoverReadout data={data} at={hover} />}

      <p className="small muted" style={{ marginTop: 6 }}>
        Quelle {data.map((entry) => entry.series.source).join(", ")} · Zeitabschnitt{" "}
        {data.map((entry) => `${entry.series.bucket_seconds} s`).join(", ")}
        {data.some((entry) => entry.series.source !== "raw") &&
          " · das schattierte Band zeigt Minimum und Maximum je Punkt"}
      </p>
    </div>
  );
}

/** Werte aller Serien zum Zeitpunkt unter dem Zeiger. */
function HoverReadout({ data, at }: { data: ChartSeries[]; at: number }) {
  return (
    <div className="chart-readout small">
      <span className="muted num">{time(new Date(at).toISOString())}</span>
      {data.map((entry) => {
        const nearest = closest(entry.series, at);
        return (
          <span key={entry.label} className="row">
            <span className="swatch" style={{ background: entry.color }} />
            {entry.label}
            <span className="num">
              {nearest === null
                ? "—"
                : formatValue(entry.series.sensor_type_id, nearest.value)}
            </span>
          </span>
        );
      })}
    </div>
  );
}

function closest(series: Series, at: number) {
  let best: { value: number; distance: number } | null = null;
  for (const point of series.points) {
    const distance = Math.abs(new Date(point.time).getTime() - at);
    if (best === null || distance < best.distance) best = { value: point.value, distance };
  }
  return best;
}

/**
 * Rechnet die Serien in Koordinaten um.
 *
 * **Gleiche Einheit:** eine gemeinsame Werteachse mit Zahlen. Die Kurven sind dann
 * direkt vergleichbar.
 *
 * **Verschiedene Einheiten:** jede Serie wird auf ihren **eigenen** Bereich skaliert,
 * und die Achse traegt keine Zahlen. Ihren Bereich nennt die Legende.
 *
 * Warum nicht eine gemeinsame Zahlenachse fuer alles: CO₂ liegt bei 400 bis 1500 ppm,
 * VPD bei 0,8 bis 1,6 kPa. Auf einer gemeinsamen linearen Achse waere die VPD-Kurve
 * eine Linie am Boden. Und warum keine zweite Achse rechts: dann sieht eine Kurve
 * hoeher aus als die andere, obwohl die Werte nichts miteinander zu tun haben — das
 * laedt zum Fehllesen ein. Uebereinandergelegt wird nach Spec §24, um **Verlaeufe** zu
 * vergleichen, nicht Betraege.
 */
function build(data: ChartSeries[], width: number, height: number) {
  const points = data.flatMap((entry) => entry.series.points);
  if (points.length === 0) return null;

  const times = points.map((point) => new Date(point.time).getTime());
  const minTime = Math.min(...times);
  const lastMeasured = Math.max(...times);

  // **Die Achse muss die Zukunft mitzeichnen**, sonst liegt die Prognose ausserhalb des
  // Bildes und wird vom Clip verschluckt — ein Fehler, der wie „keine Prognose" aussieht.

  const maxTime = lastMeasured;
  const span = Math.max(1, maxTime - minTime);

  const sameUnit = new Set(data.map((entry) => entry.series.unit)).size === 1;

  const plotWidth = width - PADDING.left - PADDING.right;
  const plotHeight = height - PADDING.top - PADDING.bottom;
  const toX = (at: number) => PADDING.left + ((at - minTime) / span) * plotWidth;

  /** Wertebereich einer Punktmenge, mit etwas Luft nach oben und unten. */
  const rangeOf = (values: { min_value: number; max_value: number }[]) => {
    const low = Math.min(...values.map((point) => point.min_value));
    const high = Math.max(...values.map((point) => point.max_value));
    const pad = (high - low) * 0.08 || Math.abs(high) * 0.05 || 1;
    return { low: low - pad, high: high + pad };
  };

  const shared = rangeOf(points);

  const series = data.map((entry) => {
    const own = entry.series.points.length > 0 ? rangeOf(entry.series.points) : shared;
    const scale = sameUnit ? shared : own;
    const toY = (raw: number) =>
      PADDING.top +
      plotHeight -
      ((raw - scale.low) / (scale.high - scale.low || 1)) * plotHeight;

    const ordered = [...entry.series.points].sort(
      (a, b) => new Date(a.time).getTime() - new Date(b.time).getTime(),
    );
    const line = ordered
      .map((point, index) => {
        const command = index === 0 ? "M" : "L";
        return `${command}${toX(new Date(point.time).getTime()).toFixed(1)} ${toY(point.value).toFixed(1)}`;
      })
      .join(" ");

    // Band nur zeichnen, wenn verdichtet wurde: bei Rohdaten sind Minimum, Maximum und
    // Mittelwert identisch, und ein Band der Hoehe null ist nur Rauschen im Bild.
    const spread = ordered.some((point) => point.max_value - point.min_value > 1e-9);
    const band = spread
      ? [
          ...ordered.map((point, index) => {
            const command = index === 0 ? "M" : "L";
            return `${command}${toX(new Date(point.time).getTime()).toFixed(1)} ${toY(point.max_value).toFixed(1)}`;
          }),
          ...[...ordered]
            .reverse()
            .map(
              (point) =>
                `L${toX(new Date(point.time).getTime()).toFixed(1)} ${toY(point.min_value).toFixed(1)}`,
            ),
          "Z",
        ].join(" ")
      : null;

    return {
      label: entry.label,
      color: entry.color,
      line,
      band,
      low: own.low,
      high: own.high,
    };
  });

  const yTicks = sameUnit
    ? Array.from({ length: 5 }, (_, index) => {
        const raw = shared.low + ((shared.high - shared.low) * index) / 4;
        return {
          value: raw,
          y:
            PADDING.top +
            plotHeight -
            ((raw - shared.low) / (shared.high - shared.low || 1)) * plotHeight,
          text: raw.toFixed(Math.abs(raw) > 100 ? 0 : 1),
        };
      })
    : Array.from({ length: 5 }, (_, index) => ({
        value: index,
        y: PADDING.top + plotHeight - (plotHeight * index) / 4,
        text: "",
      }));

  const xTicks = Array.from({ length: 5 }, (_, index) => {
    const at = minTime + (span * index) / 4;
    return { x: toX(at), text: time(new Date(at).toISOString()) };
  });

  return { minTime, maxTime, lastMeasured, toX, series, yTicks, xTicks, sameUnit };
}
