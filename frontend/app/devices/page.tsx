"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  ApiError,
  api,
  type ActuateResult,
  type AuditEntry,
  type Device,
  type DeviceStatus,
  type Driver,
  type Node,
  type Zone,
} from "@/lib/api";
import { useLiveData, usePolling } from "@/lib/hooks";
import { LiveBadge } from "@/components/Live";
import { DeleteButton } from "@/components/Delete";
import {
  EditAktionen,
  Field,
  FormStatus,
  Karte,
  Select,
  TextInput,
  useSubmit,
} from "@/components/Form";
import { ALL_ROLES, ROLE_GROUP_ORDER, roleGroup, roleLabel } from "@/lib/device-roles";
import {
  deviceStatusDotClass as statusDotClass,
  deviceStatusWord as statusWord,
} from "@/lib/device-status";
import { GrowPicker, useRoutedGrow } from "@/components/GrowPicker";
import { CreateDevice, EditDeviceForm } from "@/components/DeviceAdministration";
import { dateTime, time } from "@/lib/format";
import { alter } from "@/components/Verlauf";

import { T, useSprache } from "@/lib/i18n";
/**
 * Geraeteansicht mit Schaltmoeglichkeit (WP-322: gruppierte Alltagsuebersicht).
 *
 * Das Schalten geht ueber `POST /devices/{id}/actuate` und damit durch die Safety Policy
 * Engine (ADR-0004). Deshalb steht hier auch das Ergebnis: begrenzt oder blockiert ist
 * ein **Ergebnis**, kein Fehler, und der Benutzer soll den Grund lesen koennen, statt
 * sich zu fragen, warum das Geraet nicht auf dem eingestellten Wert steht.
 *
 * Eine Ansicht auf allen Daten: die Kartenansicht (nach Rolle gruppiert, gross
 * Zustand + Name) beantwortet "laeuft der Luefter gerade" auf einen Blick. Wer mehr
 * braucht — Treiber, Rollen, Grenzen, Verlauf, Bearbeiten, Stilllegen, Loeschen —
 * klappt die Karte des jeweiligen Geraets auf, statt in eine zweite, technische
 * Ansicht zu wechseln (WP-357: die getrennte Tabellenansicht bot am Ende keine
 * Funktion, die nicht auch aufgeklappt verfuegbar war).
 */
export default function DevicesPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const focusDeviceId = searchParams.get("geraet");
  const { grows, selected, select, error: growError } = useRoutedGrow();
  const { data, error, refresh, live, lastEventAt } = useLiveData(
    () => (selected ? api.deviceStatus(selected) : Promise.resolve([])),
    selected,
    { fastMs: 4_000, slowMs: 20_000 },
  );
  const { data: administration, error: administrationError } = usePolling(
    () =>
      selected
        ? Promise.all([api.zones(selected), api.drivers()]).then(([zones, drivers]) => ({
            zones,
            drivers: drivers.drivers,
          }))
        : Promise.resolve(null),
    120_000,
    selected,
  );
  const { data: records, refresh: refreshRecords } = usePolling(
    () => (selected ? api.devices({ growId: selected }) : Promise.resolve([])),
    30_000,
    selected,
  );
  const { data: nodes } = usePolling(() => api.nodes(), 120_000, "nodes");
  const [result, setResult] = useState<ActuateResult | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [view, setView] = useState<"cards" | "manage">("cards");
  const [resetSignal, setResetSignal] = useState(0);

  const showOverview = () => {
    setView("cards");
    setResetSignal((signal) => signal + 1);
    if (focusDeviceId) router.replace("/devices");
  };

  const switchTo = async (deviceId: string, output: number) => {
    setBusy(deviceId);
    setFailure(null);
    try {
      const outcome = await api.actuate(deviceId, output, "Manuell über die Oberfläche");
      setResult(outcome);
      refresh();
    } catch (thrown) {
      setFailure(thrown instanceof ApiError ? thrown.detail : String(thrown));
    } finally {
      setBusy(null);
    }
  };

  const assignRole = async (deviceId: string, role: string) => {
    setBusy(deviceId);
    setFailure(null);
    try {
      await api.updateDevice(deviceId, { role: role === "" ? null : role });
      refresh();
    } catch (thrown) {
      setFailure(thrown instanceof ApiError ? thrown.detail : String(thrown));
    } finally {
      setBusy(null);
    }
  };

  if (error && !data)
    return (
      <p className="notice error">
        <T>Geräte konnten nicht geladen werden:</T> {error}
      </p>
    );
  if (!data)
    return (
      <p className="empty">
        <T>Wird geladen …</T>
      </p>
    );

  return (
    <>
      <div className="growhead device-page-toolbar">
        <span>
          <T>Geräte</T>
        </span>
        <span className="spacer" />
        <LiveBadge status={live} lastEventAt={lastEventAt} />
        <GrowPicker grows={grows} selected={selected} onSelect={select} />
      </div>

      {/* `wide`, weil der Inhalt die Breite traegt (WP-076). Der gemeinsame
          Abstand des Containers ersetzt handgesetzte Kartenabstaende. */}
      <div className="page-col wide">
        {growError && <p className="notice error">{growError}</p>}
        {failure && <p className="notice error">{failure}</p>}
        {administrationError && <p className="notice error">{administrationError}</p>}
        {result && (
          <p className={`notice ${result.verdict === "block" ? "error" : ""}`}>
            {result.line}
          </p>
        )}

        {!selected ? (
          <p className="empty">
            <T>Wähle einen Grow aus.</T>
          </p>
        ) : (
          <>
            <div className="row device-view-tabs">
              <button
                className={view === "cards" ? "primary" : "ghost"}
                onClick={showOverview}
              >
                <T>Übersicht</T>
              </button>
              <button
                className={view === "manage" ? "primary" : "ghost"}
                onClick={() => setView("manage")}
              >
                <T>Verwalten</T>
              </button>
            </div>

            {view === "manage" && !administration ? (
              <p className="empty">
                <T>Wird geladen …</T>
              </p>
            ) : data.length === 0 && view !== "manage" ? (
              <p className="empty">
                <T>Noch kein Gerät eingerichtet.</T>
              </p>
            ) : (
              <>
                {view === "manage" && administration && (
                  <CreateDevice
                    growId={selected}
                    zones={administration.zones}
                    nodes={nodes ?? []}
                    drivers={administration.drivers}
                    onDone={() => {
                      refresh();
                      refreshRecords();
                    }}
                  />
                )}
                {data.length > 0 && (
                  <CardView
                    growId={selected}
                    devices={data}
                    zones={administration?.zones ?? []}
                    busy={busy}
                    onSwitch={switchTo}
                    onAssignRole={assignRole}
                    onDone={() => {
                      refresh();
                      refreshRecords();
                    }}
                    focusDeviceId={focusDeviceId}
                    resetSignal={resetSignal}
                    manage={
                      view === "manage" && administration
                        ? {
                            records: Object.fromEntries(
                              (records ?? []).map((device) => [device.id, device]),
                            ) as Record<string, Device>,
                            nodes: (nodes ?? []) as Node[],
                            drivers: administration.drivers as Driver[],
                          }
                        : undefined
                    }
                  />
                )}
              </>
            )}
          </>
        )}

        {view !== "manage" && selected && (
          <p className="small muted" style={{ marginTop: 14 }}>
            <T>
              Jede Geräteänderung wird auf deine Sicherheitsgrenzen geprüft und
              protokolliert. Wird eine Änderung begrenzt oder blockiert, schützt die Anlage
              damit deine festgelegten Grenzen. Den Grund findest du oben.
            </T>
          </p>
        )}
      </div>
    </>
  );
}

// ── Alltagsübersicht ─────────────────────────────────────────────────────────────

/** Gruppiert alle Geräte nach Rolle — dimmbar und schaltbar gemischt (WP-435:
 * die Rolle entscheidet die Gruppe, nicht die Fähigkeit; `DeviceCard` waehlt
 * selbst zwischen Stepper und An/Aus-Tasten je nach `capabilities.dimming`). */
/** Was der Reiter „Verwalten" zusätzlich braucht: die vollständigen Geräte-Datensätze (die
 * Statusliste kennt Treiber-Einstellungen, Nennleistung usw. nicht), Nodes und Treiber. */
type ManageContext = {
  records: Record<string, Device>;
  nodes: Node[];
  drivers: Driver[];
};

function groupByRole(list: DeviceStatus[]) {
  const groups = new Map<string, DeviceStatus[]>();
  for (const device of list) {
    const group = roleGroup(device.role);
    groups.set(group, [...(groups.get(group) ?? []), device]);
  }
  const order = [...ROLE_GROUP_ORDER].filter((group) => groups.has(group));
  return { groups, order };
}

function CardView({
  growId,
  devices,
  zones,
  busy,
  onSwitch,
  onAssignRole,
  onDone,
  focusDeviceId,
  resetSignal,
  manage,
}: {
  growId: string;
  devices: DeviceStatus[];
  zones: Zone[];
  busy: string | null;
  onSwitch: (deviceId: string, output: number) => void;
  onAssignRole: (deviceId: string, role: string) => void;
  onDone: () => void;
  focusDeviceId: string | null;
  /** Erhöht sich bei jedem Klick auf "Übersicht" (WP-437) — auch wenn die
   * Ansicht schon aktiv war, damit ein Klick immer zu den Rollen-Kacheln
   * zurückführt, egal wie tief man in Rolle/Suche steckt. */
  resetSignal: number;
  /** Reiter „Verwalten": dieselbe Ansicht, aber mit dem vollständigen Bearbeiten-Formular in
   * der aufgeklappten Zeile statt der Bedienelemente. */
  manage?: ManageContext;
}) {
  const { t } = useSprache();
  const byRole = groupByRole(devices);
  const focusDevice = focusDeviceId
    ? (devices.find((device) => device.device_id === focusDeviceId) ?? null)
    : null;
  const [query, setQuery] = useState("");
  const [openGroup, setOpenGroup] = useState<string | null>(
    focusDevice ? roleGroup(focusDevice.role) : null,
  );
  const isFirstRender = useRef(true);
  useEffect(() => {
    if (isFirstRender.current) {
      isFirstRender.current = false;
      return;
    }
    setQuery("");
    setOpenGroup(null);
  }, [resetSignal]);
  const on = devices.filter(
    (device) => device.enabled && device.usable && device.state.power,
  ).length;
  const off = devices.filter(
    (device) => device.enabled && device.usable && !device.state.power,
  ).length;
  const unavailable = devices.filter((device) => device.enabled && !device.usable);
  const inactive = devices.filter((device) => !device.enabled);

  const searching = query.trim().length > 0;
  const searchMatches = searching
    ? devices.filter((device) =>
        device.name.toLowerCase().includes(query.trim().toLowerCase()),
      )
    : [];

  const showBack = searching || openGroup !== null;
  const back = () => {
    setQuery("");
    setOpenGroup(null);
  };

  const common = {
    growId,
    zones,
    busy,
    onSwitch,
    onAssignRole,
    onDone,
    manage,
    focusDeviceId,
  };

  return (
    <section className="device-overview">
      <header className="device-overview-heading">
        <h1>{manage ? <T>Geräte verwalten</T> : <T>Deine Gerätegruppen</T>}</h1>
        <p
          className="device-overview-summary"
          aria-label={t("Gerätezustände zusammengefasst")}
        >
          <strong>{on}</strong> <T>an</T> · <strong>{off}</strong> <T>aus</T>
          {unavailable.length > 0 && (
            <>
              {" "}
              · <strong>{unavailable.length}</strong> <T>nicht erreichbar</T>
            </>
          )}
          {inactive.length > 0 && (
            <>
              {" "}
              · <strong>{inactive.length}</strong> <T>nicht aktiv</T>
            </>
          )}
        </p>
      </header>

      {unavailable.length > 0 && (
        <div className="device-overview-warning" role="status">
          <DeviceGroupIcon group="Ohne Rolle" />
          <div>
            <strong>
              {unavailable.length === 1 ? (
                <T>Ein Gerät antwortet nicht</T>
              ) : (
                <T>Mehrere Geräte antworten nicht</T>
              )}
            </strong>
            <p>
              {unavailable.map((device) => device.name).join(", ")}.{" "}
              <T>Ob diese Geräte gerade an oder aus sind, ist unbekannt.</T>
            </p>
          </div>
        </div>
      )}

      <div className="device-toolbar-row">
        {showBack ? (
          <button type="button" className="ghost device-back-link" onClick={back}>
            ← <T>Alle Rollen</T>
          </button>
        ) : (
          <span />
        )}
        <div className="device-search">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="10.5" cy="10.5" r="6.5" />
            <path d="M20 20l-4.3-4.3" />
          </svg>
          <input
            type="text"
            value={query}
            onChange={(event) => {
              setQuery(event.currentTarget.value);
              setOpenGroup(null);
            }}
            placeholder={t("Gerät suchen …")}
            aria-label={t("Gerät suchen")}
          />
        </div>
      </div>

      {searching ? (
        searchMatches.length === 0 ? (
          <p className="empty">
            <T>Kein Gerät gefunden.</T>
          </p>
        ) : (
          <DeviceMasterDetail
            {...common}
            list={searchMatches}
            groupOf={(device) => roleGroup(device.role)}
            showGroupTag
          />
        )
      ) : openGroup ? (
        <DeviceMasterDetail
          {...common}
          list={byRole.groups.get(openGroup) ?? []}
          groupOf={() => openGroup}
        />
      ) : (
        <div className="device-role-grid">
          {byRole.order.map((group) => {
            const groupDevices = byRole.groups.get(group)!;
            const groupOn = groupDevices.filter(
              (device) => device.enabled && device.usable && device.state.power,
            ).length;
            const groupUnavailable = groupDevices.filter(
              (device) => device.enabled && !device.usable,
            ).length;
            return (
              <button
                key={group}
                type="button"
                className="device-role-tile"
                onClick={() => setOpenGroup(group)}
              >
                <span className="device-role-tile-icon">
                  <DeviceGroupIcon group={group} />
                </span>
                <strong>
                  <T>{group}</T>
                </strong>
                <span className="device-role-tile-count">
                  {groupDevices.length}{" "}
                  {groupDevices.length === 1 ? <T>Gerät</T> : <T>Geräte</T>}
                </span>
                <span
                  className={`device-role-tile-status ${groupUnavailable > 0 ? "attention" : ""}`}
                >
                  {groupUnavailable > 0 ? (
                    <>
                      {groupUnavailable} <T>nicht erreichbar</T>
                    </>
                  ) : groupOn > 0 ? (
                    <>
                      {groupOn} <T>an</T>
                    </>
                  ) : (
                    <T>Aus</T>
                  )}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}

/**
 * Master-Detail (Redesign 2026, WP-530): links die Liste, rechts das Detail des gewählten
 * Geräts — die Auswahl bleibt sichtbar, das Bedienen braucht keinen Aufklapp-Klick. Auf
 * schmalen Schirmen steht das Detail unter der Liste.
 */
function DeviceMasterDetail({
  list,
  groupOf,
  showGroupTag = false,
  focusDeviceId,
  busy: busyId,
  ...rest
}: {
  list: DeviceStatus[];
  groupOf: (device: DeviceStatus) => string;
  showGroupTag?: boolean;
  focusDeviceId: string | null;
  growId: string;
  zones: Zone[];
  busy: string | null;
  onSwitch: (deviceId: string, output: number) => void;
  onAssignRole: (deviceId: string, role: string) => void;
  onDone: () => void;
  manage?: ManageContext;
}) {
  const [chosen, setChosen] = useState<string | null>(focusDeviceId);
  const detailRef = useRef<HTMLDivElement>(null);
  const selected = list.find((device) => device.device_id === chosen) ?? list[0];
  if (!selected) return null;
  return (
    <div className="device-md">
      <div className="device-overview-list">
        {list.map((device) => (
          <DeviceRow
            key={device.device_id}
            group={groupOf(device)}
            device={device}
            busy={busyId === device.device_id}
            onSwitch={rest.onSwitch}
            manage={rest.manage}
            showGroupTag={showGroupTag}
            focus={device.device_id === focusDeviceId}
            selected={device.device_id === selected.device_id}
            onSelect={() => {
              setChosen(device.device_id);
              if (window.matchMedia("(max-width: 1000px)").matches)
                detailRef.current?.scrollIntoView({ block: "start", behavior: "smooth" });
            }}
          />
        ))}
      </div>
      <div className="device-md-detail" ref={detailRef}>
        <DeviceDetails
          key={selected.device_id}
          growId={rest.growId}
          device={selected}
          zones={rest.zones}
          busy={busyId === selected.device_id}
          onSwitch={rest.onSwitch}
          onAssignRole={rest.onAssignRole}
          onDone={rest.onDone}
          manage={rest.manage}
        />
      </div>
    </div>
  );
}

/** Eine Zeile der Geräteliste (Master). Auswahl öffnet rechts das Detail (Redesign 2026, WP-530). */
function DeviceRow({
  group,
  device,
  busy,
  onSwitch,
  manage,
  showGroupTag = false,
  focus = false,
  selected,
  onSelect,
}: {
  group: string;
  device: DeviceStatus;
  busy: boolean;
  onSwitch: (deviceId: string, output: number) => void;
  manage?: ManageContext;
  /** Suchergebnisse mischen Rollen — dann steht die Rolle als Etikett dabei. */
  showGroupTag?: boolean;
  /** Direktlink von der Startseite (`/devices?geraet=…`, WP-435): Zeile wird ins Bild gescrollt. */
  focus?: boolean;
  selected: boolean;
  onSelect: () => void;
}) {
  const articleRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (focus) articleRef.current?.scrollIntoView({ block: "center" });
  }, [focus]);
  const lastSeen = alter(device.health.last_seen_at).text;
  const visibleState = !device.enabled
    ? "Nicht aktiv"
    : !device.usable
      ? "Unbekannt"
      : device.state.power
        ? "An"
        : "Aus";

  return (
    <article
      ref={articleRef}
      className={`device-overview-item ${focus ? "device-overview-item-focus" : ""} ${selected ? "selected" : ""}`}
      aria-current={selected ? "true" : undefined}
    >
      <div
        className="device-overview-row"
        role="button"
        tabIndex={0}
        onClick={onSelect}
        onKeyDown={(event) => {
          if (
            event.target === event.currentTarget &&
            (event.key === "Enter" || event.key === " ")
          ) {
            event.preventDefault();
            onSelect();
          }
        }}
      >
        <span className="device-overview-icon">
          <DeviceGroupIcon group={group} />
        </span>
        <div className="device-overview-name">
          <strong>{device.name}</strong>
          {showGroupTag ? (
            <span>
              <T>{group}</T>
            </span>
          ) : (
            device.role && (
              <span>
                <T>{roleLabel(device.role)}</T>
              </span>
            )
          )}
          <small>
            {device.changed_at ? (
              <>
                <T>Letzte Änderung</T> {dateTime(device.changed_at)}
              </>
            ) : (
              <T>Noch keine Änderung protokolliert.</T>
            )}
          </small>
        </div>
        <div
          className={`device-overview-state ${!device.enabled ? "inactive" : !device.usable ? "unknown" : ""}`}
        >
          <strong>
            <span className={`dot ${statusDotClass(device)}`} />
            <T>{visibleState}</T>
            {device.usable && device.capabilities.dimming && device.state.power && (
              <> · {device.state.output.toFixed(0)} %</>
            )}
          </strong>
          <small>
            <T>{device.usable ? "Verbunden" : "Nicht verbunden"}</T> · <T>bestätigt</T>{" "}
            {lastSeen}
          </small>
        </div>
        {!manage && (
          <div className="row device-quick-actions">
            <button
              type="button"
              disabled={busy || !device.usable || !device.state.power}
              onClick={() => onSwitch(device.device_id, 0)}
            >
              <T>Aus</T>
            </button>
            {!device.capabilities.dimming && (
              <button
                type="button"
                disabled={busy || !device.usable || device.state.power}
                onClick={() => onSwitch(device.device_id, 100)}
              >
                <T>An</T>
              </button>
            )}
          </div>
        )}
      </div>
    </article>
  );
}

/** Das Detail des gewählten Geräts (Detail-Seite): Bedienen, Rolle, Verlauf, Bearbeiten. */
function DeviceDetails({
  growId,
  device,
  zones,
  busy,
  onSwitch,
  onAssignRole,
  onDone,
  manage,
}: {
  growId: string;
  device: DeviceStatus;
  zones: Zone[];
  busy: boolean;
  onSwitch: (deviceId: string, output: number) => void;
  onAssignRole: (deviceId: string, role: string) => void;
  onDone: () => void;
  manage?: ManageContext;
}) {
  const [name, setName] = useState(device.name);
  const [zoneId, setZoneId] = useState(device.zone_id ?? "");
  const [minOutput, setMinOutput] = useState(String(device.min_output));
  const [maxOutput, setMaxOutput] = useState(String(device.max_output));
  const save = useSubmit(
    () =>
      api.updateDevice(device.device_id, {
        name,
        zone_id: zoneId || null,
        min_output: Number(minOutput) || 0,
        max_output: Number(maxOutput) || 100,
      }),
    onDone,
  );
  const toggle = useSubmit(
    () => api.updateDevice(device.device_id, { enabled: !device.enabled }),
    onDone,
  );
  const zone = zones.find((item) => item.id === device.zone_id);
  const limitedByDriver = device.capabilities.max_output < device.max_output;
  const cancelEdit = () => {
    setName(device.name);
    setZoneId(device.zone_id ?? "");
    setMinOutput(String(device.min_output));
    setMaxOutput(String(device.max_output));
  };

  return (
    <div className="device-overview-details">
      <Karte titel={manage ? "Bearbeiten" : "Bedienen & Details"} startOffen>
        {manage ? (
          manage.records[device.device_id] !== undefined ? (
            <EditDeviceForm
              device={manage.records[device.device_id] as Device}
              zones={zones}
              nodes={manage.nodes}
              drivers={manage.drivers}
              onDone={onDone}
            />
          ) : (
            <p className="empty">
              <T>Wird geladen …</T>
            </p>
          )
        ) : (
          <>
            {!device.usable && (
              <p className="notice error">
                {device.driver_error ?? device.health.detail ?? device.health.status}
              </p>
            )}

            {device.capabilities.dimming ? (
              <DeviceStepper
                device={device}
                busy={busy || !device.usable}
                onSwitch={onSwitch}
              />
            ) : (
              <div className="row device-controls">
                {[0, 100].map((output) => (
                  <button
                    key={output}
                    disabled={busy || !device.usable}
                    onClick={() => onSwitch(device.device_id, output)}
                  >
                    {output === 0 ? "Aus" : "An"}
                  </button>
                ))}
              </div>
            )}

            <div className="device-card-role">
              <span className="small muted">
                <T>Rolle</T>
              </span>
              <Select
                value={device.role ?? ""}
                onChange={(value) => onAssignRole(device.device_id, value)}
                options={[
                  { value: "", label: "Keine Rolle" },
                  ...ALL_ROLES.map((role) => ({ value: role, label: roleLabel(role) })),
                ]}
              />
            </div>

            <p className="small muted device-technical-identity">
              {device.device_id} · {device.driver_type}
              {zone && <> · {zone.name}</>}
              {!device.enabled && (
                <>
                  {" "}
                  · <T>stillgelegt</T>
                </>
              )}
            </p>
            <DeviceStateBlock device={device} />
            <Karte titel="Änderungshistorie">
              <DeviceLog growId={growId} deviceId={device.device_id} />
            </Karte>

            <div className="device-card-manage">
              <FormStatus error={save.error} done={save.done} />
              <div className="form-grid">
                <Field label="Name">
                  <TextInput value={name} onChange={setName} />
                </Field>
                <Field label="Zone">
                  <Select
                    value={zoneId}
                    onChange={setZoneId}
                    options={[
                      { value: "", label: "ohne Zone" },
                      ...zones.map((item) => ({ value: item.id, label: item.name })),
                    ]}
                  />
                </Field>
                <Field label="Ausgang min %">
                  <TextInput type="number" value={minOutput} onChange={setMinOutput} />
                </Field>
                <Field
                  label="Ausgang max %"
                  hint={
                    limitedByDriver
                      ? `Der Treiber kann höchstens ${device.capabilities.max_output.toFixed(0)} % — wirksam sind ${device.effective_max_output.toFixed(0)} %.`
                      : "Technische Grenze dieses Geräts."
                  }
                >
                  <TextInput type="number" value={maxOutput} onChange={setMaxOutput} />
                </Field>
              </div>
              <EditAktionen
                save={save}
                abbrechen={cancelEdit}
                weitere={
                  <>
                    <button
                      type="button"
                      className="ghost"
                      disabled={toggle.busy}
                      onClick={() => void toggle.submit()}
                    >
                      <T>{device.enabled ? "Stilllegen" : "Wieder aktivieren"}</T>
                    </button>
                    <DeleteButton
                      label="Löschen"
                      remove={(force) => api.deleteDevice(device.device_id, force)}
                      onDone={onDone}
                    />
                  </>
                }
              />
            </div>
          </>
        )}
      </Karte>
    </div>
  );
}

/** Wie lange nach dem letzten Tap auf Plus/Minus gewartet wird, bevor der Wert
 * tatsächlich geschaltet wird (WP-352). Schnelles mehrfaches Antippen soll nicht
 * einen Schaltvorgang je Tap auslösen — bei AC Infinity zum Beispiel eine
 * Cloud-Anfrage je Zwischenwert (WP-338/339/340, und der Kollisions-Fehler aus
 * WP-351, den häufige Anfragen erst begünstigt haben). */
const STEPPER_COMMIT_DELAY_MS = 350;

/**
 * Stärke als Stepper einstellen: Minus/Plus plus antippbare Zahl (WP-352).
 *
 * **Ersetzt den vorherigen Schieberegler** (`input type="range"`, bis WP-346/348).
 * Benutzer-Feedback dazu, wörtlich: „die Farbe leuchtet viel zu sehr, es passt nicht
 * zum Layout, und die sind so klein und so schlecht zu benutzen" — ein natives
 * `range`-Element übernimmt Größe und Akzentfarbe vom Betriebssystem, nicht vom
 * eigenen Farbschema, und ist mit einem Finger auf einem kleinen Bildschirm schwer
 * präzise zu treffen. Ein Stepper mit klar begrenztem, kleinem Wertebereich (0–10 bei
 * gestuften Geräten) ist dafür das empfohlene Muster (NN/g, „Design Guidelines for
 * Input Steppers"): grosse Tippflächen, eingebautes Minimum/Maximum durch
 * deaktivierte (nicht versteckte) Randknöpfe, plus direkte Zahleneingabe für den
 * Sprung über mehrere Stufen auf einmal.
 *
 * **Bereich 0 bis `effective_max_output`, nicht die technischen Gerätegrenzen** —
 * wie beim vorherigen Regler. 0 bleibt „aus", eine konfigurierte Mindeststärke
 * oberhalb 0 clippt die Safety Policy Engine beim Schalten, nicht diese Komponente.
 *
 * **Verzögertes Schalten, sofortige Anzeige.** Jeder Tap aktualisiert den
 * angezeigten Wert augenblicklich (`pending`); der eigentliche `actuate()`-Aufruf
 * läuft erst `STEPPER_COMMIT_DELAY_MS` nach dem letzten Tap — mehrfaches schnelles
 * Antippen sendet einen Befehl, nicht einen je Tap (siehe Kommentar an der Konstante).
 */
function DeviceStepper({
  device,
  busy,
  onSwitch,
}: {
  device: DeviceStatus;
  busy: boolean;
  onSwitch: (deviceId: string, output: number) => void;
}) {
  const [pending, setPending] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const commitTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const step = device.capabilities.output_step ?? 1;
  const stepped = device.capabilities.output_step != null;
  const max = Math.floor(Math.max(0, device.effective_max_output) / step);
  const current = Math.min(max, Math.max(0, Math.round(device.state.output / step)));
  const value = pending ?? current;

  useEffect(() => {
    return () => {
      if (commitTimer.current) clearTimeout(commitTimer.current);
    };
  }, []);

  const scheduleCommit = (next: number) => {
    setPending(next);
    if (commitTimer.current) clearTimeout(commitTimer.current);
    commitTimer.current = setTimeout(() => {
      commitTimer.current = null;
      setPending(null);
      if (!busy) onSwitch(device.device_id, next * step);
    }, STEPPER_COMMIT_DELAY_MS);
  };

  const nudge = (direction: 1 | -1) => {
    const next = Math.min(max, Math.max(0, value + direction));
    if (next === value) return;
    if (stepped) navigator.vibrate?.(10);
    scheduleCommit(next);
  };

  const commitDraft = () => {
    setEditing(false);
    const parsed = Number(draft.replace(",", "."));
    if (!Number.isFinite(parsed)) return;
    const next = Math.min(max, Math.max(0, Math.round(parsed / (stepped ? 1 : step))));
    if (commitTimer.current) clearTimeout(commitTimer.current);
    commitTimer.current = null;
    setPending(null);
    if (!busy) onSwitch(device.device_id, next * step);
  };

  return (
    <div className="device-controls device-stepper">
      <button
        type="button"
        className="device-stepper-btn"
        disabled={busy || value <= 0}
        aria-label="Verringern"
        onClick={() => nudge(-1)}
      >
        −
      </button>
      {editing ? (
        <input
          className="device-stepper-input"
          type="number"
          inputMode="decimal"
          min={0}
          max={stepped ? max : device.effective_max_output}
          autoFocus
          value={draft}
          onChange={(event) => setDraft(event.currentTarget.value)}
          onBlur={commitDraft}
          onKeyDown={(event) => {
            if (event.key === "Enter") event.currentTarget.blur();
            if (event.key === "Escape") setEditing(false);
          }}
        />
      ) : (
        <button
          type="button"
          className="device-stepper-value"
          disabled={busy || max === 0}
          aria-label="Wert direkt eingeben"
          onClick={() => {
            setDraft(String(stepped ? value : value * step));
            setEditing(true);
          }}
        >
          {stepped ? `Stufe ${value}` : `${value * step} %`}
        </button>
      )}
      <button
        type="button"
        className="device-stepper-btn"
        disabled={busy || value >= max}
        aria-label="Erhöhen"
        onClick={() => nudge(1)}
      >
        +
      </button>
    </div>
  );
}

/** Ruhige, technische Gegenfarbe zum Gruen: das Symbol bezeichnet die Geraeteart,
 * der Zustand selbst bleibt Punkt plus Text. Damit codiert Farbe nie allein. */
function DeviceGroupIcon({ group }: { group: string }) {
  if (group === "Beleuchtung")
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="3.5" />
        <path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M18.7 5.3l-2.1 2.1M7.4 16.6l-2.1 2.1" />
      </svg>
    );
  if (group === "Lüftung")
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="2" />
        <path d="M12 10c-1.8-4.5.2-7 3-7 2.2 0 3.2 2.5 1.8 4.6C15.6 9.4 13.8 10 12 10ZM14 12c4.5-1.8 7 .2 7 3 0 2.2-2.5 3.2-4.6 1.8C14.6 15.6 14 13.8 14 12ZM12 14c1.8 4.5-.2 7-3 7-2.2 0-3.2-2.5-1.8-4.6C8.4 14.6 10.2 14 12 14ZM10 12c-4.5 1.8-7-.2-7-3 0-2.2 2.5-3.2 4.6-1.8C9.4 8.4 10 10.2 10 12Z" />
      </svg>
    );
  if (group === "Bewässerung")
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M12 2.8S5.8 10 5.8 15a6.2 6.2 0 0 0 12.4 0C18.2 10 12 2.8 12 2.8Z" />
        <path d="M9 16.2c.5 1.3 1.5 2 3 2.2" />
      </svg>
    );
  if (group === "Klima")
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M10 5a3 3 0 0 1 6 0v8.1a5 5 0 1 1-6 0V5Z" />
        <path d="M13 8v7" />
      </svg>
    );
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="M8 3v4M16 3v4M6 7h12v5a6 6 0 0 1-12 0V7ZM12 18v3" />
    </svg>
  );
}

/** Der aktuelle, vom Manager vorgehaltene Zustand (Spec §9) — dieselben Daten wie
 * Zustandswort/Punkt oben in der Karte, hier nur vollständig und mit Zeitstempeln,
 * damit sich Frage "stimmt die Anzeige gerade?" ohne Umweg über das Protokoll
 * beantworten lässt. */
function DeviceStateBlock({ device }: { device: DeviceStatus }) {
  return (
    <div className="table-wrap" style={{ marginBottom: 14 }}>
      <table>
        <tbody>
          <tr>
            <td className="small muted" style={{ width: 150 }}>
              <T>Zustand</T>
            </td>
            <td className="small">
              {statusWord(device)}
              {device.state.power && ` · ${device.state.output.toFixed(0)} %`}
            </td>
          </tr>
          {device.state.power_w !== null && (
            <tr>
              <td className="small muted">
                <T>Leistung</T>
              </td>
              <td className="small">{device.state.power_w.toFixed(1)} W</td>
            </tr>
          )}
          <tr>
            <td className="small muted">
              <T>Gesundheit</T>
            </td>
            <td className="small">
              {device.health.status}
              {device.health.detail && ` — ${device.health.detail}`}
            </td>
          </tr>
          <tr>
            <td className="small muted">
              <T>Zuletzt gesehen</T>
            </td>
            <td className="small">
              {device.health.last_seen_at ? dateTime(device.health.last_seen_at) : "—"}
            </td>
          </tr>
          <tr>
            <td className="small muted">
              <T>Letzte Änderung</T>
            </td>
            <td className="small">
              {device.changed_at ? dateTime(device.changed_at) : "—"}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

/** Protokoll der Schaltungen dieses Geräts (Spec §2, §56) — dieselbe Quelle wie
 * `/audit`, hier auf `subject_id` gefiltert statt auf den ganzen Grow. Lädt erst,
 * wenn die Karte aufgeklappt wird (`Karte` rendert ihre Kinder nur dann) — ein
 * Dutzend Geräte sollen nicht ein Dutzend Protokolle im Hintergrund abfragen. */
function DeviceLog({ growId, deviceId }: { growId: string; deviceId: string }) {
  const [entries, setEntries] = useState<AuditEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .audit(growId, 20, deviceId)
      .then((data) => {
        if (!cancelled) setEntries(data);
      })
      .catch((thrown) => {
        if (!cancelled)
          setError(thrown instanceof ApiError ? thrown.detail : String(thrown));
      });
    return () => {
      cancelled = true;
    };
  }, [growId, deviceId]);

  if (error) return <p className="notice error">{error}</p>;
  if (!entries)
    return (
      <p className="empty">
        <T>Wird geladen …</T>
      </p>
    );
  if (entries.length === 0)
    return (
      <p className="empty">
        <T>Noch keine Schaltung protokolliert.</T>
      </p>
    );

  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>
              <T>Zeit</T>
            </th>
            <th>
              <T>Ausgelöst durch</T>
            </th>
            <th className="num">
              <T>Änderung</T>
            </th>
            <th>
              <T>Grund</T>
            </th>
            <th style={{ width: 84 }}>
              <T>Ergebnis</T>
            </th>
          </tr>
        </thead>
        <tbody>
          {entries.map((entry) => (
            <tr key={entry.id}>
              <td className="small muted num">{dateTime(entry.occurred_at)}</td>
              <td className="small">
                {entry.actor_type}
                {entry.automation_name && (
                  <div className="muted">{entry.automation_name}</div>
                )}
              </td>
              <td className="num small">
                {entry.value_before.output !== undefined &&
                entry.value_after.output !== undefined ? (
                  <>
                    {entry.value_before.output.toFixed(0)} →{" "}
                    {entry.value_after.output.toFixed(0)} %
                  </>
                ) : (
                  "—"
                )}
              </td>
              <td className="small">
                {entry.reason}
                {entry.blocked_reason && (
                  <div className="muted">{entry.blocked_reason}</div>
                )}
              </td>
              <td>
                <span className={`tag ${entry.outcome}`}>{entry.outcome}</span>
                {entry.repeat_count > 1 && (
                  <div className="muted small">
                    ×{entry.repeat_count}
                    {entry.last_repeated_at && ` bis ${time(entry.last_repeated_at)}`}
                  </div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
