"use client";

import { useEffect, useState } from "react";
import Link from "@/components/CompanionLink";
import { GrowPicker, useSelectedGrow } from "@/components/GrowPicker";
import { HeuteVerlauf } from "@/components/HeuteVerlauf";
import { LiveBadge } from "@/components/Live";
import { alter } from "@/components/Verlauf";
import {
  api,
  type Dashboard,
  type DashboardDevice,
  type DashboardQuantity,
  type Phase,
  type Series,
  type TimelineEntry,
} from "@/lib/api";
import { label, signed, time, unit, value } from "@/lib/format";
import { useLiveData, usePolling } from "@/lib/hooks";
import { T, useSprache } from "@/lib/i18n";
import { contextualHref } from "@/lib/navigation";
import {
  dauerText,
  fortschritt,
  lichtfenster,
  lichtstand,
  lichtstrecken,
  minutenSeitMitternacht,
  ringVersatz,
} from "@/lib/light-arc";
import { phaseLabel } from "@/lib/phase-targets";
import "./heute-entwurf/heute-entwurf.css";
import "./grow-timeline.css";

const REFRESH_MS = 3_000;
const METRIC_ORDER = ["temperature", "humidity", "vpd", "co2"];

export default function GrowPage() {
  const { t } = useSprache();
  const { grows, selected, select, error: growError, loading } = useSelectedGrow();
  const { data, error, live, lastEventAt } = useLiveData(
    () => (selected ? api.dashboard(selected) : Promise.resolve(null)),
    selected,
    { fastMs: REFRESH_MS },
  );
  const { data: phases } = usePolling(
    () => (selected ? api.phases(selected) : Promise.resolve(null)),
    60_000,
    selected,
  );

  if (growError) {
    return (
      <p className="notice error">
        {t("Grows konnten nicht geladen werden:")} {growError}
      </p>
    );
  }
  if (loading)
    return (
      <p className="empty">
        <T>Wird geladen …</T>
      </p>
    );
  if (!selected && grows.length === 0) return <FirstGrow />;
  if (!data && error)
    return (
      <p className="notice error">
        {t("Aktualisierung fehlgeschlagen:")} {error}
      </p>
    );
  if (!data)
    return (
      <p className="empty">
        <T>Wird geladen …</T>
      </p>
    );

  return (
    <div className="today-concept today-live">
      <GrowHeader
        dashboard={data}
        picker={<GrowPicker grows={grows} selected={selected} onSelect={select} />}
        live={<LiveBadge status={live} lastEventAt={lastEventAt} />}
      />
      {error && (
        <p className="notice">
          {t("Aktualisierung fehlgeschlagen:")} {error}
        </p>
      )}
      {!data.safety_configured && <SafetySetupNotice />}
      <GrowOverview dashboard={data} phases={phases ?? null} />
      <div className="home-main-row">
        <div className="home-main-col">
          <CurrentMetrics dashboard={data} />
          <DevicePanel dashboard={data} />
        </div>
        <ActivityPanel growId={data.grow.id} at={data.at} />
      </div>
    </div>
  );
}

function FirstGrow() {
  return (
    <section className="empty-state card">
      <span className="eyebrow">
        <T>Dein Grow beginnt hier</T>
      </span>
      <h1>
        <T>Willkommen bei AutoFlower</T>
      </h1>
      <p>
        <T>
          Richte deinen ersten Grow ein. Danach begleitet AutoFlower Klima, Ereignisse,
          Bilder und Veränderungen an einem Ort.
        </T>
      </p>
      <div className="actions">
        <Link className="button-link primary" href="/start">
          <T>Grow einrichten</T>
        </Link>
      </div>
    </section>
  );
}

function GrowHeader({
  dashboard,
  picker,
  live,
}: {
  dashboard: Dashboard;
  picker: React.ReactNode;
  live: React.ReactNode;
}) {
  const { grow } = dashboard;
  return (
    <header className="today-concept-head live-head">
      <div>
        <h1>{grow.name}</h1>
      </div>
      <div className="today-head-actions">
        {live}
        {picker}
        <Link className="button-link" href={`/setup?bereich=grow&grow=${grow.id}`}>
          <T>Grow verwalten</T>
        </Link>
      </div>
    </header>
  );
}

function SafetySetupNotice() {
  return (
    <div className="setup-nudge">
      <div>
        <strong>
          <T>Schutz noch nicht vollständig eingerichtet</T>
        </strong>
        <span>
          <T>
            Lege Sicherheitsgrenzen fest, damit AutoFlower dich bei kritischen Werten
            zuverlässig warnen kann.
          </T>
        </span>
      </div>
      <Link href="/setup?bereich=safety">
        <T>Jetzt einrichten</T> →
      </Link>
    </div>
  );
}

function CurrentMetrics({ dashboard }: { dashboard: Dashboard }) {
  const zones = dashboard.zones.filter((zone) => zone.quantities.length > 0);
  const primary =
    zones.find((zone) =>
      zone.quantities.some((q) => q.state === "above" || q.state === "below"),
    ) ?? zones[0];
  if (!primary)
    return (
      <section className="home-zones-empty">
        <div>
          <strong>
            <T>Noch keine Messwerte</T>
          </strong>
          <span>
            <T>Sobald ein Sensor liefert, erscheinen seine aktuellen Werte hier.</T>
          </span>
        </div>
        <Link href="/setup?bereich=sensoren">
          <T>Sensoren einrichten</T> →
        </Link>
      </section>
    );

  const quantities = [...primary.quantities]
    .sort((a, b) => {
      const ai = METRIC_ORDER.indexOf(a.quantity);
      const bi = METRIC_ORDER.indexOf(b.quantity);
      return (ai < 0 ? 99 : ai) - (bi < 0 ? 99 : bi);
    })
    .slice(0, 4);
  const total = zones.reduce((sum, zone) => sum + zone.quantities.length, 0);

  return (
    <section className="concept-section">
      <div className="concept-section-head no-title">
        <span className="section-note">
          {primary.name ?? <T>Ohne Zone</T>} · <T>Stand</T> {time(dashboard.at)}
        </span>
      </div>
      <HeuteVerlauf
        growId={dashboard.grow.id}
        zoneKey={primary.key}
        quantities={quantities}
      />
      <div className="concept-metrics">
        {quantities.map((quantity) => (
          <Metric
            key={quantity.quantity}
            growId={dashboard.grow.id}
            zoneKey={primary.key}
            quantity={quantity}
          />
        ))}
      </div>
      <div className="metrics-after">
        <span className="small muted">
          {total > quantities.length && (
            <>
              <T>Gezeigt</T>: {quantities.length} <T>von</T> {total}
            </>
          )}
        </span>
      </div>
    </section>
  );
}

function Metric({
  growId,
  zoneKey,
  quantity,
}: {
  growId: string;
  zoneKey: string | null;
  quantity: DashboardQuantity;
}) {
  const { data } = usePolling(
    () => api.series(growId, quantity.quantity, "6h"),
    60_000,
    `${growId}:${zoneKey}:${quantity.quantity}`,
  );
  const usableSeries = data?.zone_id === zoneKey || data?.zone_id === null ? data : null;
  const delta = seriesDelta(usableSeries);
  const tone =
    quantity.state === "above" || quantity.state === "below"
      ? "watch"
      : quantity.state === "stale"
        ? "unknown"
        : "";
  const target = targetText(quantity);
  return (
    <Link
      className={`concept-metric card-link ${tone}`}
      href={contextualHref(
        `/ueberwachung?grow=${encodeURIComponent(growId)}&messgroesse=${encodeURIComponent(quantity.quantity)}${quantity.sensor_id ? `&sensor=${encodeURIComponent(quantity.sensor_id)}` : ""}${zoneKey ? `&ort=${encodeURIComponent(zoneKey)}` : ""}`,
        "/",
      )}
    >
      <div className="metric-top">
        <span>{label(quantity.quantity)}</span>
        <i>
          <T>{stateLabel(quantity.state)}</T>
        </i>
      </div>
      <div className="metric-reading">
        <strong>{value(quantity.quantity, quantity.value)}</strong>
        <span>{unit(quantity.unit)}</span>
      </div>
      <Sparkline series={usableSeries} />
      <div className="metric-foot">
        <span>{target}</span>
        <strong>
          {delta === null
            ? "—"
            : `${signed(quantity.quantity, delta)} ${unit(quantity.unit)} / 6 h`}
        </strong>
      </div>
      {quantity.measured_at && (
        <div className="metric-age">
          <T>Sensor gemeldet</T> {alter(quantity.measured_at).text}
        </div>
      )}
    </Link>
  );
}

function Sparkline({ series }: { series: Series | null }) {
  const values = series?.points.map((point) => point.value).filter(Number.isFinite) ?? [];
  if (values.length < 2)
    return (
      <div className="sparkline-empty">
        <T>Noch kein Verlauf</T>
      </div>
    );
  const min = Math.min(...values);
  const max = Math.max(...values);
  const spread = max - min || 1;
  const points = values
    .map(
      (item, index) =>
        `${4 + (126 * index) / (values.length - 1)},${22 - ((item - min) / spread) * 18}`,
    )
    .join(" ");
  return (
    <svg viewBox="0 0 134 25" preserveAspectRatio="none" aria-hidden="true">
      <polyline points={points} />
    </svg>
  );
}

function seriesDelta(series: Series | null): number | null {
  if (!series || series.points.length < 2) return null;
  return series.points.at(-1)!.value - series.points.at(0)!.value;
}

function targetText(quantity: DashboardQuantity): string {
  if (quantity.target_min !== null && quantity.target_max !== null)
    return `Ziel ${value(quantity.quantity, quantity.target_min)}–${value(quantity.quantity, quantity.target_max)} ${unit(quantity.unit)}`;
  if (quantity.target !== null)
    return `Ziel ${value(quantity.quantity, quantity.target)} ${unit(quantity.unit)}`;
  return "Kein Zielbereich";
}

function stateLabel(state: DashboardQuantity["state"]): string {
  return {
    ok: "Im Ziel",
    above: "Zu hoch",
    below: "Zu niedrig",
    stale: "Nicht aktuell",
    measured: "Ohne Ziel",
    no_sensor: "Kein Sensor",
    unknown: "Unbekannt",
  }[state];
}

function DevicePanel({ dashboard }: { dashboard: Dashboard }) {
  const devices = dashboard.devices;
  const dimmable = devices.filter((device) => device.dimmable);
  const switchable = devices.filter((device) => !device.dimmable);
  return (
    <section className="concept-panel devices-panel">
      <div className="concept-section-head compact">
        <div>
          <h2>
            <T>Geräte</T>
          </h2>
        </div>
        <Link href="/devices">
          <T>Alle Geräte</T> →
        </Link>
      </div>
      {devices.length === 0 ? (
        <div className="compact-empty">
          <p>
            <T>Noch keine Geräte eingerichtet.</T>
          </p>
          <Link href="/setup?bereich=geraete">
            <T>Geräte einrichten</T> →
          </Link>
        </div>
      ) : (
        <>
          {dimmable.length > 0 && (
            <>
              {switchable.length > 0 && (
                <span className="concept-devices-heading">
                  <T>Dimmbare Geräte</T>
                </span>
              )}
              <div className="device-grid">
                {dimmable.map((device) => (
                  <Device
                    key={device.device_id}
                    device={device}
                    growId={dashboard.grow.id}
                  />
                ))}
              </div>
            </>
          )}
          {switchable.length > 0 && (
            <>
              {dimmable.length > 0 && (
                <span className="concept-devices-heading">
                  <T>An/Aus-Geräte</T>
                </span>
              )}
              <div className="device-grid">
                {switchable.map((device) => (
                  <Device
                    key={device.device_id}
                    device={device}
                    growId={dashboard.grow.id}
                  />
                ))}
              </div>
            </>
          )}
        </>
      )}
    </section>
  );
}

function Device({ device, growId }: { device: DashboardDevice; growId: string }) {
  const showsPercent = device.usable && device.power && device.output > 0;
  const state = !device.usable
    ? device.health
    : device.power
      ? showsPercent
        ? `${device.output.toFixed(0)} %`
        : "An"
      : "Aus";
  const detail = !device.usable ? "Bitte prüfen" : device.power ? "Aktiv" : "Bereit";
  return (
    <Link
      className="device-card card-link"
      href={`/devices?grow=${encodeURIComponent(growId)}&geraet=${encodeURIComponent(device.device_id)}&from=%2F`}
    >
      <i className={device.usable ? (device.power ? "active" : "") : "error"} />
      <span>
        <strong>{device.name}</strong>
        <small>
          <T>{detail}</T>
        </small>
      </span>
      <b className={showsPercent ? "device-percent" : undefined}>
        <T>{state}</T>
      </b>
    </Link>
  );
}

function ActivityPanel({ growId, at }: { growId: string; at: string }) {
  const { t } = useSprache();
  const { data } = usePolling(() => api.timeline(growId), 30_000, growId);
  const cutoff = +new Date(at) - 24 * 3_600_000;
  const entries = [...(data ?? [])]
    .filter((entry) => +new Date(entry.occurred_at) >= cutoff)
    .sort((a, b) => +new Date(b.occurred_at) - +new Date(a.occurred_at))
    .slice(0, 8);
  return (
    <section className="concept-panel activity-panel">
      <div className="concept-section-head compact">
        <div>
          <h2>
            <T>Verlauf</T>
          </h2>
        </div>
      </div>
      {data === null ? (
        <p className="empty">
          <T>Wird geladen …</T>
        </p>
      ) : entries.length === 0 ? (
        <div className="activity-empty">
          <strong>
            <T>In diesem Zeitraum ist nichts passiert.</T>
          </strong>
          <span>
            <T>
              Automatische und manuelle Ereignisse erscheinen hier mit ihrer Begründung.
            </T>
          </span>
        </div>
      ) : (
        <ol className="concept-activity" tabIndex={0} aria-label={t("Jüngste Ereignisse")}>
          {entries.map((entry) => (
            <Activity key={entry.id} entry={entry} />
          ))}
        </ol>
      )}
      <Link className="panel-footer-link" href={`/timeline?grow=${growId}`}>
        <T>Vollständiger Verlauf</T> →
      </Link>
    </section>
  );
}

function Activity({ entry }: { entry: TimelineEntry }) {
  return (
    <li>
      <time>{time(entry.occurred_at)}</time>
      <i className={entry.source} />
      <div>
        <span>
          <T>{sourceLabel(entry.source)}</T>
        </span>
        <strong>{entry.title}</strong>
        {entry.note && <p>{entry.note}</p>}
      </div>
    </li>
  );
}

function sourceLabel(source: TimelineEntry["source"]): string {
  return {
    manual: "Manuell",
    device: "Manuell",
    automation: "Automatik",
    ai: "KI",
    system: "System",
    sensor: "Sensor",
    simulation: "Simulation",
  }[source];
}

/**
 * Kopfbereich von „Heute“ (WP-565, Redesign-Variante F): links der Fortschrittsring mit dem
 * Grow-Tag in der Mitte, rechts die Licht-Kachel mit Sonnenbogen.
 *
 * Die Phasenlängen kommen wie bei der früheren Zeitlinie aus `api.phases()`
 * (`planned_days`); die Trocken-/Erntephase (`name === "drying"`, `backend/core/seed.py`)
 * zählt nicht mit, weil hier nur der Zeltzeitraum gezeigt werden soll (Nutzerwunsch WP-423).
 * Die Rechnung steht in `lib/light-arc.ts` und ist dort getestet. Phasennamen laufen
 * ausschliesslich über `phaseLabel()`/`<T>`.
 */
function GrowOverview({
  dashboard,
  phases,
}: {
  dashboard: Dashboard;
  phases: Phase[] | null;
}) {
  const ordered = (phases ?? [])
    .filter((p) => p.name !== "drying")
    .sort((a, b) => a.ordinal - b.ordinal);
  if (ordered.length === 0) return null;

  const FALLBACK_DAYS = 7;
  const gesamt = ordered.reduce((sum, p) => sum + (p.planned_days ?? FALLBACK_DAYS), 0);
  const index = ordered.findIndex((p) => p.name === dashboard.phase);
  const aktuell = index >= 0 ? ordered[index] : undefined;
  const naechste = index >= 0 ? ordered[index + 1] : undefined;
  const restTage =
    aktuell?.planned_days != null && dashboard.phase_day !== null
      ? Math.max(0, aktuell.planned_days - dashboard.phase_day)
      : null;
  const anteil = fortschritt(dashboard.grow.day, gesamt);
  const R = 52;
  const umfang = 2 * Math.PI * R;
  const beschreibung = [dashboard.grow.genetics, dashboard.grow.medium]
    .filter(Boolean)
    .join(" · ");

  return (
    <div className="mp-overview">
      <section className="mp-panel mp-hero" aria-label="Grow-Fortschritt">
        <div
          className="mp-ring"
          role="img"
          aria-label={`${dashboard.grow.day} / ${gesamt}`}
        >
          <svg viewBox="0 0 120 120" aria-hidden="true">
            <circle
              className="mp-ring-track"
              cx="60"
              cy="60"
              r={R}
              fill="none"
              strokeWidth="10"
            />
            <circle
              className="mp-ring-fill"
              cx="60"
              cy="60"
              r={R}
              fill="none"
              strokeWidth="10"
              strokeLinecap="round"
              strokeDasharray={umfang}
              strokeDashoffset={ringVersatz(anteil, R)}
            />
          </svg>
          <div className="mp-ring-center">
            <b>{dashboard.grow.day}</b>
            <span>
              <T>von</T> {gesamt} <T>Tagen</T>
            </span>
          </div>
        </div>
        <div>
          <h2>
            {dashboard.phase ? <T>{phaseLabel(dashboard.phase)}</T> : <T>Keine Phase</T>}
            {dashboard.phase_day !== null && (
              <>
                {", "}
                <T>Tag</T> {dashboard.phase_day}
                {aktuell?.planned_days != null && (
                  <>
                    {" "}
                    <T>von</T> {aktuell.planned_days}
                  </>
                )}
              </>
            )}
          </h2>
          {beschreibung && <p className="mp-hero-sub">{beschreibung}</p>}
          <div className="mp-facts">
            <div>
              <small>
                <T>Nächste Phase</T>
              </small>
              <b>
                {naechste ? (
                  <>
                    <T>{phaseLabel(naechste.name)}</T>
                    {restTage !== null && (
                      <>
                        {" "}
                        <T>in ca.</T> {restTage} d
                      </>
                    )}
                  </>
                ) : (
                  "—"
                )}
              </b>
            </div>
            <div>
              <small>
                <T>Lichtzyklus</T>
              </small>
              <b>{zyklusText(aktuell)}</b>
            </div>
          </div>
        </div>
      </section>
      <LightTile dashboard={dashboard} phase={aktuell} />
    </div>
  );
}

/** „12 / 12“ aus dem Lichtplan der Phase; „—“ ohne Plan. */
function zyklusText(phase: Phase | undefined): string {
  const fenster = lichtfenster(phase?.light_schedule?.on, phase?.light_schedule?.off);
  if (!fenster) return "—";
  const an = Math.round(fenster.dauerMin / 60);
  return `${an} / ${24 - an}`;
}

/** Die aktuelle Uhrzeit, jede halbe Minute erneuert (nur im Browser, nach dem Laden). */
function useMinuten(): number {
  const [jetzt, setJetzt] = useState(() => minutenSeitMitternacht(new Date()));
  useEffect(() => {
    const id = window.setInterval(
      () => setJetzt(minutenSeitMitternacht(new Date())),
      30_000,
    );
    return () => window.clearInterval(id);
  }, []);
  return jetzt;
}

function LightTile({
  dashboard,
  phase,
}: {
  dashboard: Dashboard;
  phase: Phase | undefined;
}) {
  const jetzt = useMinuten();
  const fenster = lichtfenster(phase?.light_schedule?.on, phase?.light_schedule?.off);
  const lightsOn = dashboard.light.lights_on;

  if (!fenster) {
    return (
      <section className="mp-panel mp-light" aria-label="Licht">
        <div className="mp-light-head">
          <h2>
            <T>Licht</T>
          </h2>
          <span className={`pill ${lightsOn ? "ok" : ""}`}>
            {lightsOn ? <T>an</T> : <T>aus</T>}
          </span>
        </div>
        <p className="mp-light-none">{dashboard.light.description}</p>
      </section>
    );
  }

  const stand = lichtstand(fenster, jetzt);
  const strecken = lichtstrecken(fenster);
  const W = 300;
  const hhmm = (min: number) =>
    `${String(Math.floor(min / 60) % 24).padStart(2, "0")}:${String(min % 60).padStart(2, "0")}`;
  const ausMin = (fenster.anMin + fenster.dauerMin) % 1440;
  // Der Bogen verbindet Anfang und Ende der Lichtzeit; über Mitternacht gibt es keinen.
  const erste = strecken[0];
  let bogen: string | null = null;
  if (erste && !fenster.ueberMitternacht) {
    const x0 = erste.von * W;
    const x1 = erste.bis * W;
    const griff = (x1 - x0) * 0.22;
    bogen = `M${x0.toFixed(1)} 41 C ${(x0 + griff).toFixed(1)} -10, ${(x1 - griff).toFixed(1)} -10, ${x1.toFixed(1)} 41`;
  }

  return (
    <section className="mp-panel mp-light" aria-label="Licht">
      <div className="mp-light-head">
        <h2>
          <T>Licht</T>
        </h2>
        <span className={`pill ${lightsOn ? "ok" : ""}`}>
          {lightsOn ? <T>an</T> : <T>aus</T>}
        </span>
      </div>
      <div className="mp-sun">
        <svg
          className="mp-sun-line"
          viewBox={`0 0 ${W} 96`}
          preserveAspectRatio="none"
          role="img"
          aria-label={`${hhmm(fenster.anMin)}–${hhmm(ausMin)}`}
        >
          <rect className="mp-sun-track" x="0" y="40" width={W} height="3" rx="2" />
          {strecken.map((s) => (
            <rect
              key={s.von}
              className="mp-sun-on"
              x={s.von * W}
              y="40"
              width={(s.bis - s.von) * W}
              height="3"
              rx="2"
            />
          ))}
          {bogen && <path className="mp-sun-arc" d={bogen} />}
        </svg>
        <svg
          className={`mp-sun-icon ${lightsOn ? "" : "off"}`}
          style={{ left: `${(jetzt / 1440) * 100}%` }}
          viewBox="-16 -16 32 32"
          aria-hidden="true"
        >
          <circle className="halo" r="15" />
          <path
            className="rays"
            d="M0-12v-3M0 12v3M-12 0h-3M12 0h3M8.5-8.5l2-2M-8.5 8.5l-2 2M8.5 8.5l2 2M-8.5-8.5l-2-2"
          />
          <circle className="core" r="6" />
        </svg>
      </div>
      <div className="mp-light-foot">
        <b>{hhmm(fenster.anMin)}</b>
        <span className="remaining">
          {stand.an ? (
            <>
              <T>noch</T> {dauerText(stand.bisWechselMin)}
            </>
          ) : (
            <>
              <T>an in</T> {dauerText(stand.bisWechselMin)}
            </>
          )}
        </span>
        <b>{hhmm(ausMin)}</b>
      </div>
    </section>
  );
}
