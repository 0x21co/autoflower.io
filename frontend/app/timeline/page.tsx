"use client";

import { useEffect, useState } from "react";
import {
  api,
  imageUrl,
  type DeviceStatus,
  type EventSource,
  type TimelineEntry,
  type Zone,
} from "@/lib/api";
import { DeleteButton } from "@/components/Delete";
import {
  BearbeitenKnopf,
  Field,
  FormStatus,
  Select,
  TextInput,
  useSubmit,
  useKlappe,
} from "@/components/Form";
import { GrowPicker, useRoutedGrow } from "@/components/GrowPicker";
import { Tabs, useBereich, type BereichDef } from "@/components/Tabs";
import { useLiveData } from "@/lib/hooks";
import { LiveBadge } from "@/components/Live";
import { dateTime, fromDatetimeLocalValue, time, toDatetimeLocalValue } from "@/lib/format";
import { T, useSprache } from "@/lib/i18n";
import { useSearchParams } from "next/navigation";
import { usePolling } from "@/lib/hooks";

/**
 * Wer ein Ereignis ausgelöst hat, gehört in einen von zwei Reitern (Punkt 2 des
 * Benutzerauftrags vom 2026-09-13): Automation, KI-Modus und System auf der einen Seite,
 * eigenhändig eingetragene Notizen und selbst geschaltete Geräte auf der anderen. Ein
 * Sensormesswert zählt fachlich zu "automatisch" — niemand hat ihn eingetippt.
 */
type FilterBereich = "alle" | "automatisch" | "manuell";
const MANUELLE_QUELLEN: readonly EventSource[] = ["manual", "device"];

/** Einträge pro Seite (Redesign 2026, WP-531). */
const SEITE = 25;

function passtZuFilter(bereich: FilterBereich, source: EventSource): boolean {
  if (bereich === "alle") return true;
  const istManuell = MANUELLE_QUELLEN.includes(source);
  return bereich === "manuell" ? istManuell : !istManuell;
}

/**
 * Grow-Timeline (Spec §25).
 *
 * Manuelle und automatische Ereignisse zusammen, chronologisch, mit Tagesnummern —
 * genau die Darstellung aus der Spec. Eine Klimakurve ist ohne diese Ereignisse nicht
 * interpretierbar: ein Feuchtesprung um 14 Uhr sieht anders aus, wenn um 13:55
 * gegossen wurde.
 */
const EVENT_TYPES = [
  { value: "irrigation", label: "Gegossen", icon: "💧" },
  { value: "feeding", label: "Gedüngt", icon: "◈" },
  { value: "pruning", label: "Training / Schnitt", icon: "✂" },
  { value: "pest", label: "Problem entdeckt", icon: "!" },
  { value: "harvest", label: "Ernte", icon: "◇" },
  { value: "observation", label: "Pflanzen-Update", icon: "○" },
  { value: "note", label: "Notiz", icon: "·" },
  { value: "autopilot_shadow", label: "Automatik-Vorschau", icon: "◐" },
] as const;
const NOTE_TYPE = EVENT_TYPES[6];
const DEVICE_OUTPUT_TYPE = {
  value: "device_output",
  label: "Geräteschaltung",
  icon: "↯",
} as const;

type EventType = (typeof EVENT_TYPES)[number];
function eventType(value: string): EventType {
  return EVENT_TYPES.find((item) => item.value === value) ?? NOTE_TYPE;
}

function timelineEventType(value: string): EventType | typeof DEVICE_OUTPUT_TYPE {
  return value === DEVICE_OUTPUT_TYPE.value ? DEVICE_OUTPUT_TYPE : eventType(value);
}

export default function TimelinePage() {
  const { t } = useSprache();
  const { grows, selected, select, error: growError, loading } = useRoutedGrow();
  const params = useSearchParams();
  const initialType = EVENT_TYPES.some((item) => item.value === params.get("ereignis"))
    ? (params.get("ereignis") ?? "note")
    : null;
  const { data: places } = usePolling(
    () => (selected ? api.zones(selected) : Promise.resolve([])),
    60_000,
    selected,
  );
  const { data: devices } = usePolling(
    () => (selected ? api.deviceStatus(selected) : Promise.resolve([])),
    60_000,
    selected,
  );
  const { data, error, refresh, live, lastEventAt } = useLiveData(
    () => (selected ? api.timeline(selected) : Promise.resolve(null)),
    selected,
    { fastMs: 15_000, slowMs: 60_000 },
  );
  const [filter, setFilter] = useBereich<FilterBereich>("timeline-filter", "alle");
  const [suche, setSuche] = useState("");
  const [art, setArt] = useState<string | null>(null);
  const [sichtbar, setSichtbar] = useState(SEITE);
  const automatischAnzahl =
    data?.filter((e) => !MANUELLE_QUELLEN.includes(e.source)).length ?? null;
  const manuellAnzahl =
    data?.filter((e) => MANUELLE_QUELLEN.includes(e.source)).length ?? null;
  const suchbegriff = suche.trim().toLowerCase();
  const nachBereich = data?.filter((entry) => passtZuFilter(filter, entry.source)) ?? null;
  const artZaehler = new Map<string, number>();
  for (const entry of nachBereich ?? [])
    artZaehler.set(entry.type, (artZaehler.get(entry.type) ?? 0) + 1);
  const nachArt = art
    ? (nachBereich?.filter((entry) => entry.type === art) ?? null)
    : nachBereich;
  const filterAktiv = art !== null || suchbegriff.length > 0 || filter !== "alle";
  const zuruecksetzen = () => {
    setArt(null);
    setSuche("");
    setFilter("alle");
    setSichtbar(SEITE);
  };
  const gefiltert =
    nachArt && suchbegriff.length > 0
      ? nachArt.filter(
          (entry) =>
            entry.title.toLowerCase().includes(suchbegriff) ||
            (entry.note?.toLowerCase().includes(suchbegriff) ?? false),
        )
      : nachArt;
  const bereiche: BereichDef<FilterBereich>[] = [
    { key: "alle", label: "Alle" },
    { key: "automatisch", label: "Automatisiert", badge: automatischAnzahl },
    { key: "manuell", label: "Von dir", badge: manuellAnzahl },
  ];

  return (
    <>
      <div className="page-head">
        <div>
          <h1>
            <T>Verlauf</T>
          </h1>
          <p className="sub">
            <T>
              Bewässerungen, Fotos, Beobachtungen und automatische Ereignisse an einem Ort.
            </T>
          </p>
          {selected && (
            <p className="small muted">
              {grows.find((grow) => grow.id === selected)?.name}
            </p>
          )}
        </div>
        <div className="row">
          <LiveBadge status={live} lastEventAt={lastEventAt} />
          <GrowPicker grows={grows} selected={selected} onSelect={select} />
        </div>
      </div>

      <div className="timeline-product-layout">
        {(error || growError) && <p className="notice error">{error || growError}</p>}
        {selected && (
          <QuickEvent
            key={`${selected}:${initialType}`}
            growId={selected}
            initialType={initialType}
            onDone={refresh}
          />
        )}
        {data && data.length > 0 && (
          <>
            <Tabs
              bereiche={bereiche}
              aktiv={filter}
              onWaehle={setFilter}
              label="Ereignisse der Timeline"
            />
            <input
              type="search"
              className="small"
              style={{ marginBottom: 10, maxWidth: 320 }}
              placeholder="Suche nach Titel oder Notiz …"
              value={suche}
              onChange={(event) => {
                setSuche(event.target.value);
                setSichtbar(SEITE);
              }}
            />
            <div className="row timeline-art-filter" role="group" aria-label={t("Art")}>
              {[...artZaehler.entries()].map(([wert, anzahl]) => (
                <button
                  key={wert}
                  type="button"
                  className={art === wert ? "primary small" : "ghost small"}
                  aria-pressed={art === wert}
                  onClick={() => {
                    setArt(art === wert ? null : wert);
                    setSichtbar(SEITE);
                  }}
                >
                  {t(timelineEventType(wert).label)} · {anzahl}
                </button>
              ))}
              {filterAktiv && (
                <button type="button" className="ghost small" onClick={zuruecksetzen}>
                  <T>Filter zurücksetzen</T>
                </button>
              )}
            </div>
          </>
        )}
        {!loading && !selected ? (
          <p className="empty">
            <T>Wähle einen Grow aus.</T>
          </p>
        ) : !data ? (
          <p className="empty">
            <T>Wird geladen …</T>
          </p>
        ) : data.length === 0 ? (
          <TimelineEmpty />
        ) : gefiltert && gefiltert.length === 0 ? (
          <p className="empty">
            <T>
              {suchbegriff.length > 0
                ? "Kein Ereignis passt zur Suche."
                : "Keine Ereignisse in diesem Reiter."}
            </T>
          </p>
        ) : (
          <section className="timeline-story">
            <ol>
              {[...(gefiltert ?? [])]
                .reverse()
                .slice(0, sichtbar)
                .map((entry) => (
                  <TimelineRow
                    key={entry.id}
                    entry={entry}
                    zones={places ?? []}
                    devices={devices ?? []}
                    onDone={refresh}
                  />
                ))}
            </ol>
            {(gefiltert?.length ?? 0) > sichtbar && (
              <button
                type="button"
                className="ghost"
                onClick={() => setSichtbar((n) => n + SEITE)}
              >
                <T>Weitere laden</T> ({gefiltert!.length - sichtbar})
              </button>
            )}
          </section>
        )}
      </div>
    </>
  );
}

/**
 * Ein Ereignis festhalten (Spec §11, §16, §25).
 *
 * Eine Notiz ist **kein eigenes Ding**, sondern ein Ereignis mit `type: note` — dieselbe
 * Tabelle, dieselbe Timeline. Darum steht das Formular hier und nicht in den
 * Einstellungen: ein Eintrag entsteht beim Betrachten des Verlaufs, nicht beim
 * Konfigurieren.
 *
 * **Erst das Ereignis, dann das Bild.** Umgekehrt geht es nicht: ein Bild braucht die
 * Ereignis-ID. Scheitert der Upload, bleibt der Eintrag bestehen — das ist gewollt. Der
 * geschriebene Text ist der Kern, das Bild die Beigabe; den Eintrag wegzuwerfen, weil das
 * Foto nicht durchging, waere der teurere Verlust.
 *
 * **Die sechs Knoepfe sind der schnelle Weg**, der siebte („Mehr") oeffnet dasselbe
 * Formular ohne Vorauswahl. Ohne Titel traegt der Eintrag den Namen seiner Art —
 * „Gegossen" ist als Eintrag brauchbar, ein leerer Titel nicht.
 */
function QuickEvent({
  growId,
  initialType,
  onDone,
}: {
  growId: string;
  initialType: string | null;
  onDone: () => void;
}) {
  const klappe = useKlappe(Boolean(initialType));
  const [title, setTitle] = useState("");
  const [note, setNote] = useState("");
  const [type, setType] = useState(initialType ?? "note");
  const [occurredAt, setOccurredAt] = useState("");
  const [zoneId, setZoneId] = useState("");
  const [deviceId, setDeviceId] = useState("");
  const { data: zones } = usePolling(() => api.zones(growId), 60_000, growId);
  const { data: devices } = usePolling(() => api.deviceStatus(growId), 60_000, growId);
  const [file, setFile] = useState<File | null>(null);
  const typeInfo = eventType(type);
  const { offen: drawerOffen, schliessen: drawerZu } = klappe;
  useEffect(() => {
    if (!drawerOffen) return;
    const taste = (event: KeyboardEvent) => {
      if (event.key === "Escape") drawerZu();
    };
    window.addEventListener("keydown", taste);
    return () => window.removeEventListener("keydown", taste);
  }, [drawerOffen, drawerZu]);

  const { submit, busy, error, done } = useSubmit(
    async () => {
      const event = await api.createNote({
        grow_id: growId,
        type,
        occurred_at: occurredAt ? fromDatetimeLocalValue(occurredAt) : undefined,
        title: title.trim() || typeInfo.label,
        note: note.trim() || null,
        zone_id: zoneId || null,
        subject_type: deviceId ? "device" : null,
        subject_id: deviceId || null,
      });
      if (file) {
        const form = new FormData();
        form.append("grow_id", growId);
        form.append("event_id", event.id);
        form.append("file", file);
        await api.uploadImage(form);
      }
    },
    () => {
      setTitle("");
      setNote("");
      setFile(null);
      setType("note");
      setOccurredAt("");
      setZoneId("");
      setDeviceId("");
      klappe.schliessen();
      onDone();
    },
    klappe,
  );

  if (!klappe.offen) {
    return (
      <div className="timeline-add-trigger-row">
        <button
          type="button"
          className="timeline-add-trigger"
          onClick={() => {
            setType("irrigation");
            klappe.umschalten();
          }}
        >
          💧 <T>Gegossen</T>
        </button>
        <button type="button" className="timeline-add-trigger" onClick={klappe.umschalten}>
          <span aria-hidden="true">＋</span>
          <T>Eintrag hinzufügen</T>
        </button>
      </div>
    );
  }

  return (
    <div className="drawer-scrim" onMouseDown={klappe.schliessen}>
      <section
        className="card timeline-event-form drawer"
        role="dialog"
        aria-modal="true"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="section-heading">
          <div>
            <span className="eyebrow">
              <T>Ereignis hinzufügen</T>
            </span>
            <h2>
              <T>{typeInfo.label}</T>
            </h2>
          </div>
          <span className="timeline-form-icon" aria-hidden="true">
            {typeInfo.icon}
          </span>
        </div>
        <FormStatus error={error} done={done} />
        <div className="form-grid">
          <Field label="Art" hint="Wähle, was passiert ist.">
            <Select
              value={type}
              onChange={setType}
              options={EVENT_TYPES.map((item) => ({
                value: item.value,
                label: item.label,
              }))}
            />
          </Field>
          <Field
            label="Titel"
            hint="Optional — sonst verwenden wir die Art des Ereignisses."
          >
            <TextInput value={title} onChange={setTitle} placeholder={typeInfo.label} />
          </Field>
          <Field label="Datum und Uhrzeit" hint="Leer lassen für jetzt.">
            <TextInput type="datetime-local" value={occurredAt} onChange={setOccurredAt} />
          </Field>
          <Field label="Messort" hint="Optional — wo ist es passiert?">
            <Select
              value={zoneId}
              onChange={setZoneId}
              options={[
                { value: "", label: "Ganzer Grow" },
                ...(zones ?? []).map((zone) => ({ value: zone.id, label: zone.name })),
              ]}
            />
          </Field>
          <Field label="Gerät" hint="Optional — falls ein Gerät betroffen ist.">
            <Select
              value={deviceId}
              onChange={setDeviceId}
              options={[
                { value: "", label: "Kein Gerät" },
                ...(devices ?? []).map((device) => ({
                  value: device.device_id,
                  label: device.name,
                })),
              ]}
            />
          </Field>
        </div>
        <Field
          label="Notiz"
          hint="Optional. Nur das festhalten, was später noch wichtig ist."
        >
          <TextInput value={note} onChange={setNote} />
        </Field>
        <Field label="Foto" hint="Optional: JPEG, PNG oder WebP.">
          <input
            type="file"
            accept="image/jpeg,image/png,image/webp"
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          />
        </Field>
        <div className="actions">
          <button className="primary" disabled={busy} onClick={() => void submit()}>
            <T>Speichern</T>
          </button>
          <button className="ghost" disabled={busy} onClick={klappe.schliessen}>
            <T>Abbrechen</T>
          </button>
        </div>
      </section>
    </div>
  );
}

function TimelineEmpty() {
  return (
    <section className="empty-state card timeline-empty">
      <span className="eyebrow">
        <T>Dein Grow-Verlauf beginnt hier</T>
      </span>
      <h1>
        <T>Noch nichts festgehalten.</T>
      </h1>
      <p>
        <T>
          Bewässerungen, Beobachtungen und wichtige Änderungen helfen später dabei,
          Klimakurven und Pflanzenentwicklung richtig einzuordnen.
        </T>
      </p>
    </section>
  );
}

/**
 * Eine Zeile der Timeline.
 *
 * **Nur manuelle Eintraege lassen sich aendern.** Ein automatisches Ereignis ist der Beleg
 * dafuer, was das System getan hat — es zu bearbeiten hiesse, den Beleg zu bearbeiten.
 * Loeschen bleibt moeglich (die Daten gehoeren dem Benutzer, §64) und ist als Loeschen
 * sichtbar; Aendern waere unsichtbar, und das ist der Unterschied.
 *
 * **Art, Datum und Uhrzeit sind seit WP-513 Teil davon** (direkter Benutzerauftrag) —
 * vorher liess sich nur Titel und Notiz ändern, `occurred_at` galt als Identität des
 * Ereignisses. Ein nachgetragener Eintrag hat aber oft das falsche Datum, weil er erst
 * später eingetippt wurde.
 */
function TimelineRow({
  entry,
  zones,
  devices,
  onDone,
}: {
  entry: TimelineEntry;
  zones: Zone[];
  devices: DeviceStatus[];
  onDone: () => void;
}) {
  const klappe = useKlappe();
  const [title, setTitle] = useState(entry.title);
  const [note, setNote] = useState(entry.note ?? "");
  const [type, setType] = useState(entry.type);
  const [occurredAt, setOccurredAt] = useState(toDatetimeLocalValue(entry.occurred_at));
  const [zoneId, setZoneId] = useState(entry.zone_id ?? "");
  const [deviceId, setDeviceId] = useState(
    entry.subject_type === "device" ? (entry.subject_id ?? "") : "",
  );
  const manual = entry.source === "manual";
  const typeInfo = timelineEventType(entry.type);

  const save = useSubmit(
    () =>
      api.updateEvent(entry.id, {
        type,
        occurred_at: fromDatetimeLocalValue(occurredAt),
        title,
        note: note || null,
        zone_id: zoneId || null,
        subject_type: deviceId ? "device" : null,
        subject_id: deviceId || null,
      }),
    () => {
      klappe.schliessen();
      onDone();
    },
    klappe,
  );

  return (
    <li className="timeline-story-row">
      <div className="timeline-story-time">
        <strong>{time(entry.occurred_at)}</strong>
        <span>
          <T>Tag</T> {entry.day}
        </span>
      </div>
      <div className="timeline-story-marker">
        <span>{typeInfo.icon}</span>
      </div>
      <div className="timeline-story-content">
        <div className="timeline-story-head">
          <div>
            <strong>{entry.title}</strong>
            <span>
              {dateTime(entry.occurred_at)}
              {manual ? " · manuell" : ""}
              {entry.zone_id &&
                ` · ${zones.find((zone) => zone.id === entry.zone_id)?.name ?? "Messort"}`}
              {entry.subject_type === "device" &&
                entry.subject_id &&
                ` · ${devices.find((device) => device.device_id === entry.subject_id)?.name ?? "Gerät"}`}
            </span>
          </div>
          {manual && <BearbeitenKnopf klappe={klappe} />}
        </div>
        {entry.note && !klappe.offen && <p>{entry.note}</p>}
        {entry.image_ids.length > 0 && (
          <div className="timeline-photo-row">
            {entry.image_ids.map((imageId) => (
              <Thumb key={imageId} imageId={imageId} />
            ))}
          </div>
        )}
        {klappe.offen && (
          <div className="timeline-edit">
            <FormStatus error={save.error} done={save.done} />
            <div className="form-grid">
              <Field label="Art">
                <Select
                  value={type}
                  onChange={setType}
                  options={EVENT_TYPES.map((item) => ({
                    value: item.value,
                    label: item.label,
                  }))}
                />
              </Field>
              <Field label="Titel">
                <TextInput value={title} onChange={setTitle} />
              </Field>
            </div>
            <Field label="Datum und Uhrzeit">
              <TextInput
                type="datetime-local"
                value={occurredAt}
                onChange={setOccurredAt}
              />
            </Field>
            <Field label="Notiz">
              <TextInput value={note} onChange={setNote} />
            </Field>
            <div className="form-grid">
              <Field label="Messort">
                <Select
                  value={zoneId}
                  onChange={setZoneId}
                  options={[
                    { value: "", label: "Ganzer Grow" },
                    ...zones.map((zone) => ({ value: zone.id, label: zone.name })),
                  ]}
                />
              </Field>
              <Field label="Gerät">
                <Select
                  value={deviceId}
                  onChange={setDeviceId}
                  options={[
                    { value: "", label: "Kein Gerät" },
                    ...devices.map((device) => ({
                      value: device.device_id,
                      label: device.name,
                    })),
                  ]}
                />
              </Field>
            </div>
            <div className="actions">
              <button
                type="button"
                className="primary"
                disabled={save.busy}
                onClick={() => void save.submit()}
              >
                <T>Speichern</T>
              </button>
              <button
                type="button"
                className="ghost"
                disabled={save.busy}
                onClick={() => {
                  setTitle(entry.title);
                  setNote(entry.note ?? "");
                  setType(entry.type);
                  setOccurredAt(toDatetimeLocalValue(entry.occurred_at));
                  setZoneId(entry.zone_id ?? "");
                  setDeviceId(
                    entry.subject_type === "device" ? (entry.subject_id ?? "") : "",
                  );
                  klappe.schliessen();
                }}
              >
                <T>Abbrechen</T>
              </button>
              <span className="spacer" />
              <DeleteButton
                label="Löschen"
                remove={() => api.deleteEvent(entry.id)}
                onDone={onDone}
              />
            </div>
          </div>
        )}
      </div>
    </li>
  );
}

function Thumb({ imageId }: { imageId: string }) {
  const [broken, setBroken] = useState(false);
  if (broken)
    return (
      <span className="thumb-broken small muted">
        <T>Das Bild kann nicht angezeigt werden. Die Datei fehlt oder ist beschädigt.</T>
      </span>
    );
  return (
    <a href={imageUrl(imageId)} target="_blank" rel="noreferrer">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={imageUrl(imageId)}
        alt="Aufnahme zu diesem Ereignis"
        onError={() => setBroken(true)}
      />
    </a>
  );
}
