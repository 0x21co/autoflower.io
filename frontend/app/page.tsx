"use client";

import Link from "@/components/CompanionLink";
import { GrowPicker, useSelectedGrow } from "@/components/GrowPicker";
import { HeuteVerlauf } from "@/components/HeuteVerlauf";
import { LiveBadge } from "@/components/Live";
import { alter } from "@/components/Verlauf";
import { NavIcon } from "@/components/Icons";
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
      <GrowTimeline dashboard={data} phases={phases ?? null} />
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

function DayNightIcon({ lightsOn }: { lightsOn: boolean }) {
  if (lightsOn)
    return (
      <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
        <circle cx="12" cy="12" r="5" fill="currentColor" />
        <g stroke="currentColor" strokeWidth="1.6" strokeLinecap="round">
          <line x1="12" y1="1.5" x2="12" y2="4.5" />
          <line x1="12" y1="19.5" x2="12" y2="22.5" />
          <line x1="1.5" y1="12" x2="4.5" y2="12" />
          <line x1="19.5" y1="12" x2="22.5" y2="12" />
          <line x1="4.4" y1="4.4" x2="6.5" y2="6.5" />
          <line x1="17.5" y1="17.5" x2="19.6" y2="19.6" />
          <line x1="4.4" y1="19.6" x2="6.5" y2="17.5" />
          <line x1="17.5" y1="6.5" x2="19.6" y2="4.4" />
        </g>
      </svg>
    );
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
      <path fill="currentColor" d="M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5a8.5 8.5 0 1 0 11 11Z" />
    </svg>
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
 * Grow-Zeitlinie: vom Keimen bis zum Rausnehmen (die Ernte-/Trockenphase selbst wird
 * hier bewusst nicht dargestellt — Nutzerwunsch WP-423, beim Zurueckbau des
 * Dashboard-Redesigns in WP-425 uebernommen). Die Positionierung nutzt denselben
 * Phasen-Vertrag, den schon `api.phases()` fuer die Grow-Verwaltung liefert (`ordinal`,
 * `planned_days`) und dieselbe Phase/Tag-Angabe, die oben im Kopfbereich steht
 * (`dashboard.phase`, `dashboard.phase_day`) — kein neues Backend-Feld noetig.
 *
 * Phasennamen kommen ausschliesslich ueber `phaseLabel()`/`<T>` (siehe
 * `frontend/lib/phase-targets.ts`) — dieselbe Uebersetzungsquelle wie in der
 * Kopfzeile, keine zweite Phasennamen-Liste (WP-425: vorher waren die Namen
 * teils Deutsch, teils unuebersetzt Englisch).
 *
 * Die Trocken-/Erntephase (`name === "drying"`, siehe `backend/core/seed.py`) wird
 * hier herausgefiltert, weil die Zeitlinie nur den Zeltzeitraum zeigen soll — das
 * Backend liefert die Phase weiterhin unveraendert fuer die Grow-Verwaltung.
 */
function GrowTimeline({
  dashboard,
  phases,
}: {
  dashboard: Dashboard;
  phases: Phase[] | null;
}) {
  if (!phases || phases.length === 0) return null;

  const tentPhases = phases.filter((p) => p.name !== "drying");
  if (tentPhases.length === 0) return null;

  const ordered = [...tentPhases].sort((a, b) => a.ordinal - b.ordinal);
  const FALLBACK_DAYS = 7;
  const lengths = ordered.map((p) => p.planned_days ?? FALLBACK_DAYS);
  const totalDays = lengths.reduce((sum, n) => sum + n, 0) || 1;

  const currentIndex = ordered.findIndex((p) => p.name === dashboard.phase);
  let progressPct: number | null = null;
  if (currentIndex >= 0) {
    const daysBefore = lengths.slice(0, currentIndex).reduce((sum, n) => sum + n, 0);
    const phaseLength = lengths[currentIndex] ?? FALLBACK_DAYS;
    const dayInPhase = Math.min(Math.max((dashboard.phase_day ?? 1) - 0.5, 0), phaseLength);
    progressPct = Math.min(100, Math.max(0, ((daysBefore + dayInPhase) / totalDays) * 100));
  }

  const segments = ordered.map((phase, i) => ({
    key: phase.id,
    name: phase.name,
    widthPct: ((lengths[i] ?? FALLBACK_DAYS) / totalDays) * 100,
    active: i === currentIndex,
  }));

  return (
    <section className="mp-panel mp-timeline" aria-label="Grow-Zeitlinie">
      <div className="mp-section-head">
        <h2>
          <T>Grow-Zeitlinie</T>
        </h2>
        <span className="mp-timeline-current">
          {dashboard.phase && (
            <>
              <T>{phaseLabel(dashboard.phase)}</T>
              {dashboard.phase_day !== null && (
                <>
                  {" "}
                  · <T>Tag</T> {dashboard.phase_day}
                </>
              )}
              {" · "}
            </>
          )}
          <T>Grow-Tag</T> {dashboard.grow.day}
          <span className="daynight-icon" title={dashboard.light.description}>
            <DayNightIcon lightsOn={dashboard.light.lights_on} />
          </span>
        </span>
      </div>
      <div className="mp-timeline-track">
        {segments.map((segment) => (
          <div
            key={segment.key}
            className={`mp-timeline-seg ${segment.active ? "mp-timeline-seg-active" : ""}`}
            style={{ width: `${segment.widthPct}%` }}
          >
            <span className="mp-timeline-seg-label">
              <T>{phaseLabel(segment.name)}</T>
            </span>
          </div>
        ))}
        {progressPct !== null && (
          <div className="mp-timeline-marker" style={{ left: `${progressPct}%` }}>
            <span className="mp-timeline-marker-dot">
              <NavIcon name="plant" />
            </span>
          </div>
        )}
      </div>
    </section>
  );
}
