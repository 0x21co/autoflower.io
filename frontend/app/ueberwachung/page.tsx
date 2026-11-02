"use client";

import { useState } from "react";

import Link from "@/components/CompanionLink";
import { alter, Verlauf } from "@/components/Verlauf";
import { ClimateCharts } from "@/components/ClimateCharts";
import { Chart } from "@/components/Chart";
import { GrowPicker, useRoutedGrow } from "@/components/GrowPicker";
import {
  api,
  DERIVED_QUANTITIES,
  type QuantityStatus,
  type Sensor,
  type SensorTraffic,
  type Zone,
} from "@/lib/api";
import { usePolling } from "@/lib/hooks";
import { T } from "@/lib/i18n";
import { contextualHref } from "@/lib/navigation";
import { monitoringPresentation } from "@/lib/monitoring-presentation";
import { phaseLabel } from "@/lib/phase-targets";
import { usePathname, useSearchParams } from "next/navigation";

const ZUSTAND: Record<string, { text: string; klasse: string }> = {
  ok: { text: "Im Soll", klasse: "ok" },
  above: { text: "Zu hoch", klasse: "out" },
  below: { text: "Zu niedrig", klasse: "out" },
  stale: { text: "Nicht aktuell", klasse: "stale" },
  no_sensor: { text: "Sensor fehlt", klasse: "stale" },
  no_input: { text: "Eingangswerte fehlen", klasse: "stale" },
  measured: { text: "Noch nicht bewertet", klasse: "unrated" },
};

function zahl(value: number | null, stellen = 1): string {
  if (value === null) return "–";
  return value.toLocaleString("de-DE", { maximumFractionDigits: stellen });
}

function einheit(unit: string | null): string {
  const kurz: Record<string, string> = {
    celsius: "°C",
    percent: "%",
    kpa: "kPa",
    ppm: "ppm",
    umol_m2s: "µmol/m²s",
    lux: "lx",
    ms_cm: "mS/cm",
    ph: "",
  };
  if (unit === null) return "";
  return kurz[unit] ?? unit;
}

function zeitpunkt(value: string | null): string {
  if (!value) return "–";
  return new Date(value).toLocaleString("de-DE", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function Messwertkarte({
  item,
  sensor,
  sensorRecord,
  zone,
}: {
  item: QuantityStatus;
  sensor: SensorTraffic | null;
  sensorRecord: Sensor | null;
  zone: Zone | null;
}) {
  const zustand = ZUSTAND[item.state] ?? { text: item.state, klasse: "unrated" };
  const stellen = item.quantity === "vpd" ? 2 : 1;

  return (
    <article
      id={`messgroesse-${item.quantity}`}
      className={`monitor-metric ${zustand.klasse}`}
    >
      <div className="monitor-metric-main">
        <header className="monitor-metric-head">
          <h2>{item.label}</h2>
          <span className="monitor-state">
            <span aria-hidden="true">{item.state === "ok" ? "✓" : "!"}</span>
            <T>{zustand.text}</T>
          </span>
        </header>

        <div className="monitor-value">
          {zahl(item.value, stellen)}
          <span>{einheit(item.unit)}</span>
        </div>

        <p className="monitor-target">
          {item.target_min !== null && item.target_max !== null ? (
            <>
              <T>Eingestellter Bereich</T>{" "}
              <strong>
                {zahl(item.target_min)}–{zahl(item.target_max)} {einheit(item.unit)}
              </strong>
            </>
          ) : (
            <T>Für diesen Wert ist noch kein Sollbereich eingestellt.</T>
          )}
        </p>
      </div>

      <div className="monitor-history">
        <strong className="monitor-share">
          {item.share_in_range === null ? "–" : `${zahl(item.share_in_range)} %`}
        </strong>
        <span>
          <strong>
            <T>der letzten 24 Stunden</T>
          </strong>
          <T>
            {item.share_in_range === null
              ? "noch ohne ausreichende Daten"
              : "im eingestellten Bereich"}
          </T>
        </span>
      </div>

      <details className="monitor-details">
        <summary>
          <T>Messdetails</T>
        </summary>
        <div className="monitor-detail-body">
          <p>
            <T>
              Der aktuelle Wert wird mit dem Sollbereich verglichen, der für diese Phase und
              Tageszeit eingestellt ist.
            </T>
          </p>
          <dl>
            {sensorRecord && (
              <div>
                <dt>
                  <T>Sensor</T>
                </dt>
                <dd>{sensorRecord.name}</dd>
              </div>
            )}
            {zone && (
              <div>
                <dt>
                  <T>Messort</T>
                </dt>
                <dd>{zone.name}</dd>
              </div>
            )}
            <div>
              <dt>
                <T>Letzte Messung</T>
              </dt>
              <dd>{zeitpunkt(item.measured_at)}</dd>
            </div>
            {item.deviation !== null && (
              <div>
                <dt>
                  <T>Abweichung vom Soll</T>
                </dt>
                <dd>
                  {zahl(item.deviation)} {einheit(item.unit)}
                </dd>
              </div>
            )}
            {item.trend !== null && Math.abs(item.trend) >= 0.05 && (
              <div>
                <dt>
                  <T>Veränderung in 10 Minuten</T>
                </dt>
                <dd>
                  {item.trend > 0 ? "+" : ""}
                  {zahl(item.trend, 2)} {einheit(item.unit)}
                </dd>
              </div>
            )}
          </dl>

          {sensor && (
            <div className="monitor-node-signal">
              <p className="small muted">
                <T>Lebenszeichen des liefernden Sensors</T>{" "}
                {alter(sensor.last_value_at).text}
              </p>
              <Verlauf werte={sensor.buckets} sekunden={sensor.bucket_seconds} />
            </div>
          )}
        </div>
      </details>
    </article>
  );
}

export default function UeberwachungPage() {
  const { grows, selected, select, error: growError } = useRoutedGrow();
  const pfad = usePathname();
  const params = useSearchParams();
  const focusedQuantity = params.get("messgroesse");
  const focusedSensorId = params.get("sensor");
  const focusedZoneKey = params.get("ort");
  const { data, error, loading } = usePolling(
    () => (selected ? api.monitoring(selected) : Promise.resolve(null)),
    30_000,
    selected,
  );
  const { data: traffic } = usePolling(() => api.traffic(24), 30_000);
  const { data: context } = usePolling(
    () =>
      selected
        ? Promise.all([api.sensors(selected), api.zones(selected)])
        : Promise.resolve(null),
    60_000,
    selected,
  );
  const sensorRecords = context?.[0] ?? [];
  const zones = context?.[1] ?? [];
  const sensorenById = new Map<string, SensorTraffic>();
  for (const node of traffic?.nodes ?? []) {
    for (const sensor of node.sensors) {
      sensorenById.set(sensor.sensor_id, sensor);
    }
  }

  if (growError)
    return (
      <p className="notice error">
        <T>Grows konnten nicht geladen werden:</T> {growError}
      </p>
    );

  const quantities = data?.quantities ?? [];
  const focused = quantities.find((item) => item.quantity === focusedQuantity);
  const requestedZone = zones.find((item) => item.key === focusedZoneKey) ?? null;
  const explicitSensor = sensorRecords.find(
    (item) => item.id === focusedSensorId && item.sensor_type_id === focusedQuantity,
  );
  const invalidSensor = !!focusedSensorId && !explicitSensor;
  const focusedSensor = focused
    ? (explicitSensor ??
      sensorRecords.find(
        (item) =>
          item.sensor_type_id === focused.quantity &&
          (!focusedZoneKey || item.zone_id === requestedZone?.id),
      ) ??
      null)
    : null;
  const focusedZone =
    requestedZone ?? zones.find((item) => item.id === focusedSensor?.zone_id) ?? null;
  const { auffaellig, passend, luecken, vollstaendig, titel } = monitoringPresentation(
    data ?? null,
    !!error,
  );

  return (
    <>
      <div className="growhead monitor-page-head">
        <div>
          <span className="number">
            <T>Klima im Überblick</T>
          </span>
          {data && (
            <p className="monitor-phase">
              {data.phase.name ? <T>{phaseLabel(data.phase.name)}</T> : <T>Keine Phase</T>}
              {data.phase.day !== null && (
                <>
                  {", "}
                  <T>Tag</T> {data.phase.day}
                </>
              )}
              {" · "}
              <T>{data.light.lights_on ? "Lichtphase" : "Dunkelphase"}</T>
            </p>
          )}
        </div>
        <GrowPicker grows={grows} selected={selected} onSelect={select} />
      </div>

      <div className="page-col wide monitor-page">
        <nav className="row" aria-label="Grow-Bereiche">
          <Link
            href={selected ? `/setup?bereich=grow&aufgabe=phase&grow=${selected}` : "/grow"}
          >
            <T>Aktuelle Phase</T>
          </Link>
          <Link
            href={selected ? `/setup?bereich=grow&aufgabe=ziele&grow=${selected}` : "/grow"}
          >
            <T>Zielbereiche & Licht</T>
          </Link>
          <Link
            href={
              selected ? `/setup?bereich=grow&aufgabe=messorte&grow=${selected}` : "/grow"
            }
          >
            <T>Messorte</T>
          </Link>
        </nav>
        {loading && !data ? (
          <p className="empty">
            <T>Wird geladen …</T>
          </p>
        ) : !data ? (
          <p className="empty">
            <T>
              {selected
                ? "Noch keine Überwachungsdaten verfügbar."
                : "Wähle einen Grow aus."}
            </T>
          </p>
        ) : (
          <>
            <section
              className={`monitor-summary ${error ? "stale" : auffaellig.length ? "attention" : !vollstaendig ? "incomplete" : "good"}`}
              aria-labelledby="monitor-title"
            >
              <span className="monitor-summary-icon" aria-hidden="true">
                {error || auffaellig.length || !vollstaendig ? "!" : "✓"}
              </span>
              <div>
                <h1 id="monitor-title">
                  <T>{titel}</T>
                </h1>
                <p>
                  <T>
                    {error
                      ? "Die Anzeige konnte nicht aktualisiert werden. Die Werte stammen aus dem letzten erfolgreichen Abruf."
                      : auffaellig.length
                        ? "Mindestens ein Wert liegt außerhalb des eingestellten Bereichs. Prüfe zuerst die hervorgehobenen Karten."
                        : vollstaendig
                          ? "Aktuell musst du nichts anpassen."
                          : "Die vorhandenen Messwerte sind unauffällig. Für eine vollständige Einschätzung fehlen noch Daten."}
                  </T>
                </p>
              </div>
            </section>

            {focused && invalidSensor && (
              <p className="notice">
                <T>
                  Der verlinkte Sensor gehört nicht zu diesem Grow oder misst eine andere
                  Größe.
                </T>
              </p>
            )}
            {focused && selected && !invalidSensor && (
              <FocusedMeasurement
                growId={selected}
                item={focused}
                sensor={focusedSensor}
                zone={focusedZone}
              />
            )}

            {(auffaellig.length > 0 || passend.length > 0) && (
              <section className="monitor-grid" aria-labelledby="monitor-values-title">
                <h2 className="monitor-sr-only" id="monitor-values-title">
                  <T>Bewertete Messwerte</T>
                </h2>
                {[...auffaellig, ...passend].map((item) => (
                  <Messwertkarte
                    key={item.quantity}
                    item={item}
                    sensor={
                      item.sensor_id ? (sensorenById.get(item.sensor_id) ?? null) : null
                    }
                    sensorRecord={
                      sensorRecords.find((record) => record.id === item.sensor_id) ?? null
                    }
                    zone={
                      zones.find(
                        (zone) =>
                          zone.id ===
                          sensorRecords.find((record) => record.id === item.sensor_id)
                            ?.zone_id,
                      ) ?? null
                    }
                  />
                ))}
              </section>
            )}

            {(luecken.length > 0 || !data.phase.name || quantities.length === 0) && (
              <section className="monitor-missing" aria-labelledby="monitor-missing-title">
                <h2 id="monitor-missing-title">
                  <T>Noch nicht vollständig bewertet</T>
                </h2>
                {!data.phase.name && (
                  <div className="monitor-gap">
                    <div>
                      <strong>
                        <T>Entwicklungsphase fehlt</T>
                      </strong>
                      <p>
                        <T>
                          Ohne aktuelle Phase können die passenden Sollbereiche nicht
                          gewählt werden.
                        </T>
                      </p>
                    </div>
                    <Link href={contextualHref("/setup?bereich=grow", pfad)}>
                      <T>Phase prüfen</T> →
                    </Link>
                  </div>
                )}
                {quantities.length === 0 && (
                  <p>
                    <T>
                      Es liegen noch keine Messwerte vor. Prüfe die angeschlossenen
                      Sensoren.
                    </T>
                  </p>
                )}
                {luecken.map((item) => (
                  <div className="monitor-gap" key={item.quantity}>
                    <div>
                      <strong>{item.label}</strong>
                      <p>
                        <T>
                          {item.state === "no_input"
                            ? item.quantity === "leaf_vpd"
                              ? "Dieser Wert wird aus Temperatur, Luftfeuchte und Blatttemperatur am selben Messort berechnet. Prüfe, ob alle Sensoren aktuelle Werte liefern."
                              : "Dieser Wert wird aus Temperatur und Luftfeuchte am selben Messort berechnet. Prüfe, ob beide Sensoren aktuelle Werte liefern."
                            : item.state === "no_sensor"
                              ? "Für diesen Sollbereich fehlt ein Sensor. Ob der Wert stimmt, lässt sich deshalb noch nicht beurteilen."
                              : item.state === "stale"
                                ? "Der Sensor liefert keine aktuellen Werte. Prüfe seine Verbindung und Stromversorgung."
                                : "Der Sensor misst, aber es ist noch kein Sollbereich eingestellt."}
                        </T>
                      </p>
                    </div>
                    <Link
                      href={contextualHref(
                        item.state === "measured"
                          ? `/setup?bereich=grow&aufgabe=ziele&grow=${selected}`
                          : `/setup?bereich=hardware&grow=${selected}`,
                        pfad,
                      )}
                    >
                      <T>
                        {item.state === "measured"
                          ? "Sollbereich einstellen"
                          : item.state === "no_input"
                            ? item.quantity === "leaf_vpd"
                              ? "Eingangssensoren prüfen"
                              : "Temperatur und Feuchte prüfen"
                            : "Sensor prüfen"}
                      </T>{" "}
                      →
                    </Link>
                  </div>
                ))}
              </section>
            )}

            {!focused && (
              <section className="monitor-charts" aria-labelledby="monitor-charts-title">
                <h2 id="monitor-charts-title">
                  <T>Klimaverlauf</T>
                </h2>
                <ClimateCharts growId={selected!} />
              </section>
            )}
            {focused && (
              <Link href={`/ueberwachung?grow=${selected}`}>
                <T>Alle Klimakurven ansehen</T> →
              </Link>
            )}

            <footer className="monitor-footer">
              <span>
                <T>Zuletzt aktualisiert</T>{" "}
                <time dateTime={data.at}>{zeitpunkt(data.at)}</time>
              </span>
              <Link href={contextualHref("/setup?bereich=grow", pfad)}>
                <T>Bewertung anhand deiner Sollbereiche</T> →
              </Link>
              <p>
                <T>
                  Die Werte beschreiben die gemessenen Bedingungen. Sie ersetzen keine
                  Beurteilung der Pflanzengesundheit.
                </T>
              </p>
            </footer>
          </>
        )}
      </div>
    </>
  );
}

function FocusedMeasurement({
  growId,
  item,
  sensor,
  zone,
}: {
  growId: string;
  item: QuantityStatus;
  sensor: Sensor | null;
  zone: Zone | null;
}) {
  const [range, setRange] = useState("24h");
  const { data: series, error } = usePolling(
    () =>
      sensor
        ? api.sensorSeries(sensor.id, range)
        : zone
          ? api.zoneSeries(growId, item.quantity, zone.id, range)
          : api.series(growId, item.quantity, range),
    60_000,
    `${growId}:${item.quantity}:${sensor?.id ?? zone?.id ?? "default"}:${range}`,
  );
  const value = sensor?.last_value ?? item.value;
  const measuredAt = sensor?.last_seen_at ?? item.measured_at;
  const mismatch = sensor && item.sensor_id !== sensor.id;
  return (
    <section className="card monitor-focused" aria-labelledby="focused-value-title">
      <span className="eyebrow">
        <T>Ausgewählter Messwert</T>
      </span>
      <h2 id="focused-value-title">
        {item.label}
        {zone ? ` · ${zone.name}` : ""}
      </h2>
      <p className="monitor-value">
        {zahl(value, item.quantity === "vpd" ? 2 : 1)} <span>{einheit(item.unit)}</span>
      </p>
      <p>
        {sensor
          ? `${sensor.name} · `
          : DERIVED_QUANTITIES.has(item.quantity)
            ? "Berechneter Wert · "
            : ""}
        <T>Letzte Messung</T> {zeitpunkt(measuredAt)}
      </p>
      {mismatch && (
        <p className="notice">
          <T>
            Der Klimaüberblick bewertet einen anderen Sensor derselben Messgröße. Der
            Verlauf unten gehört zum ausgewählten Messort.
          </T>
        </p>
      )}
      <p>
        <T>Eingestellter Bereich</T>:{" "}
        {item.target_min === null || item.target_max === null
          ? "–"
          : `${zahl(item.target_min)}–${zahl(item.target_max)} ${einheit(item.unit)}`}
      </p>
      <Link
        href={`/setup?bereich=grow&aufgabe=ziele&grow=${growId}&messgroesse=${encodeURIComponent(item.quantity)}`}
      >
        <T>Zielbereich bearbeiten</T> →
      </Link>
      <div className="row">
        <label>
          <T>Zeitraum</T>{" "}
          <select value={range} onChange={(event) => setRange(event.target.value)}>
            {["1h", "6h", "24h", "7d", "30d"].map((choice) => (
              <option key={choice} value={choice}>
                {choice}
              </option>
            ))}
          </select>
        </label>
      </div>
      {error && <p className="notice error">{error}</p>}
      {series && (
        <Chart
          data={[
            {
              series,
              color: "var(--series-2)",
              label: `${item.label}${zone ? ` · ${zone.name}` : ""}`,
            },
          ]}
        />
      )}
    </section>
  );
}
