"use client";

import { useState } from "react";
import { api, type DashboardQuantity } from "@/lib/api";
import { label, signed, unit, value } from "@/lib/format";
import { usePolling } from "@/lib/hooks";
import { T, useSprache } from "@/lib/i18n";
import { aenderung, diagrammGeometrie, type Punkt } from "@/lib/verlauf-chart";

const BREITE = 760;
const HOEHE = 230;

/**
 * Tagesverlauf mit Zielband auf „Heute“ (WP-565, Redesign-Variante C).
 *
 * Ein Umschalter wählt die Messgröße (die ersten Größen der Hauptzone), das Diagramm zeigt
 * die letzten 24 Stunden über `api.series()` — dieselbe Quelle wie die Minikurven darunter,
 * keine neue Abfrage am Backend. Liegt der Wert außerhalb seines Zielbereichs, färbt sich die
 * Kurve in der Warnfarbe; Farbe allein trägt die Aussage nicht, der Text darunter nennt es.
 */
export function HeuteVerlauf({
  growId,
  zoneKey,
  quantities,
}: {
  growId: string;
  zoneKey: string | null;
  quantities: DashboardQuantity[];
}) {
  const { t } = useSprache();
  const [gewaehlt, setGewaehlt] = useState<string | null>(null);
  const aktuell = quantities.find((q) => q.quantity === gewaehlt) ?? quantities[0];
  const messgroesse = aktuell?.quantity ?? null;

  const { data } = usePolling(
    () => (messgroesse ? api.series(growId, messgroesse, "24h") : Promise.resolve(null)),
    60_000,
    `${growId}:${zoneKey}:${messgroesse}:24h`,
  );

  if (!aktuell || quantities.length === 0) return null;

  const nutzbar = data && (data.zone_id === zoneKey || data.zone_id === null) ? data : null;
  const punkte: Punkt[] =
    nutzbar?.points.map((p) => ({ t: Date.parse(p.time), v: p.value })) ?? [];
  const lo = aktuell.target_min;
  const hi = aktuell.target_max;
  const g = diagrammGeometrie(punkte, lo, hi, BREITE, HOEHE);
  const delta = aenderung(punkte);
  const ausserhalb = aktuell.state === "above" || aktuell.state === "below";
  const farbe = ausserhalb ? "var(--warn)" : "var(--primary)";
  const zielText =
    lo !== null && hi !== null
      ? `${t("Ziel")} ${value(aktuell.quantity, lo)}–${value(aktuell.quantity, hi)} ${unit(aktuell.unit)}`
      : t("Kein Zielbereich");
  const lage =
    aktuell.state === "above"
      ? t("über dem Zielband")
      : aktuell.state === "below"
        ? t("unter dem Zielband")
        : aktuell.state === "ok"
          ? t("im Zielband")
          : "";

  return (
    <section className="mp-panel today-chart" aria-label={t("Verlauf heute")}>
      <div className="today-chart-head">
        <h2>
          <T>Verlauf heute</T>
        </h2>
        <div className="row" role="group" aria-label={t("Messgröße")}>
          {quantities.map((q) => (
            <button
              key={q.quantity}
              type="button"
              className={q.quantity === aktuell.quantity ? "primary small" : "ghost small"}
              aria-pressed={q.quantity === aktuell.quantity}
              onClick={() => setGewaehlt(q.quantity)}
            >
              {label(q.quantity)}
            </button>
          ))}
        </div>
      </div>
      <div className="today-chart-big">
        <strong>{value(aktuell.quantity, aktuell.value)}</strong>
        <span>{unit(aktuell.unit)}</span>
        {delta !== null && (
          <i className="today-chart-delta">{signed(aktuell.quantity, delta)} / 24 h</i>
        )}
      </div>
      <p className="small muted">
        {zielText}
        {lage && <> · {lage}</>}
      </p>
      {g.linie ? (
        <svg
          className="today-chart-svg"
          viewBox={`0 0 ${BREITE} ${HOEHE}`}
          preserveAspectRatio="none"
          role="img"
          aria-label={`${label(aktuell.quantity)}, 24 h`}
        >
          {g.gitter.map((yy) => (
            <line key={yy} className="grid" x1="0" x2={BREITE} y1={yy} y2={yy} />
          ))}
          {g.band && (
            <>
              <rect
                className="band"
                x="0"
                y={g.band.oben}
                width={BREITE}
                height={g.band.unten - g.band.oben}
              />
              <line
                className="limit"
                x1="0"
                x2={BREITE}
                y1={g.band.oben}
                y2={g.band.oben}
              />
              <line
                className="limit"
                x1="0"
                x2={BREITE}
                y1={g.band.unten}
                y2={g.band.unten}
              />
            </>
          )}
          <path d={g.flaeche} style={{ fill: farbe }} className="area" />
          <path d={g.linie} style={{ stroke: farbe }} className="line" />
        </svg>
      ) : (
        <p className="empty">
          <T>Noch kein Verlauf</T>
        </p>
      )}
    </section>
  );
}
