"use client";

import { useRef, useState } from "react";
import { api, ApiError, type Phase, type Quantity } from "@/lib/api";
import { label, unit } from "@/lib/format";
import { usePolling } from "@/lib/hooks";
import { T, useSprache } from "@/lib/i18n";
import { Field, FormStatus, Select, TextInput } from "@/components/Form";
import { bandsFrom, phaseLabel, phasePayload, type TargetBand } from "@/lib/phase-targets";

/**
 * Alle Einstellungen der Phasen eines Grows an einer Stelle (WP-536).
 *
 * Aufbau wie die Geräteübersicht (Master-Detail, WP-530): links die Phasen, rechts die
 * Konfiguration der gewählten Phase in Reitern. **Ein Entwurf pro Phase, ein Speichern für
 * alles** — vorher musste jede Karte (Dauer, Zielbereiche, Lichtplan) einzeln gespeichert
 * werden. Geändert wird nur, was vom gespeicherten Stand abweicht; die Prüfung der Werte
 * bleibt im Backend (`PhaseUpdate`).
 */

type Section = "grundlagen" | "ziele" | "licht";

type Draft = {
  name: string;
  days: string;
  start: string;
  end: string;
  bands: TargetBand[];
  on: string;
  off: string;
  ramp: string;
};

/** ISO-Zeitpunkt → Wert für `datetime-local` in Ortszeit. */
function localInput(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function draftFrom(phase: Phase): Draft {
  const plan = phase.light_schedule ?? {};
  return {
    name: phase.name,
    days: String(phase.planned_days ?? ""),
    start: localInput(phase.started_at),
    end: localInput(phase.ended_at),
    bands: bandsFrom(phase.targets),
    on: plan.on ?? "",
    off: plan.off ?? "",
    ramp: String(plan.ramp_min ?? 15),
  };
}

function minutesOfDay(value: string): number | null {
  const match = /^(\d{1,2}):(\d{2})$/.exec(value.trim());
  if (!match) return null;
  const hours = Number(match[1]);
  const minutes = Number(match[2]);
  if (hours > 23 || minutes > 59) return null;
  return hours * 60 + minutes;
}

/** Länge des Lichtfensters in Stunden. Darf über Mitternacht gehen. */
function windowHours(on: string, off: string): number | null {
  const start = minutesOfDay(on);
  const end = minutesOfDay(off);
  if (start === null || end === null) return null;
  return (end > start ? end - start : end - start + 24 * 60) / 60;
}

type Kind = "keimung" | "wachstum" | "bluete" | "reife" | "trocknung" | "weitere";

const KINDS: { key: Kind; label: string; plural: string }[] = [
  { key: "keimung", label: "Keimung", plural: "Keimung" },
  { key: "wachstum", label: "Wachstum", plural: "Wachstum" },
  { key: "bluete", label: "Blüte", plural: "Blüte" },
  { key: "reife", label: "Spätblüte", plural: "Spätblüte" },
  { key: "trocknung", label: "Trocknung", plural: "Trocknung" },
  { key: "weitere", label: "Weitere", plural: "Weitere" },
];

/**
 * Phasenart am Namen erkannt (englische Standardnamen und gängige deutsche Bezeichnungen
 * aus den Vorlagen); alles andere gehört zu „Weitere". Die Reihenfolge der Prüfungen
 * zählt: „late_flower" enthält „flower".
 */
function kindOf(name: string): Kind {
  const n = name.toLowerCase();
  if (/late|sp(ä|ae)t|reife|ripen/.test(n)) return "reife";
  if (/dry|trock|cur|ernte|harvest/.test(n)) return "trocknung";
  if (/flower|bl(ü|ue)te|bloom/.test(n)) return "bluete";
  if (/veg|wachstum|growth|streck|stretch|transition|uebergang|übergang/.test(n))
    return "wachstum";
  if (/seed|keim|saat|germ|s(ä|ae)mling/.test(n)) return "keimung";
  return "weitere";
}

/** Symbol je Phasenart. Der Status steht weiter als Punkt plus Text (Farbe allein codiert nie). */
function PhaseIcon({ kind, bare = false }: { kind: Kind; bare?: boolean }) {
  let paths: React.ReactNode;
  if (kind === "reife")
    paths = (
      <>
        <path d="M12 21V9" />
        <path d="M12 9c-3.2 0-4.5-2.4-4.5-5 3 0 4.5 2.2 4.5 5ZM12 9c3.2 0 4.5-2.4 4.5-5-3 0-4.5 2.2-4.5 5Z" />
        <path d="M12 15c-2.6 0-3.8-1.8-3.8-4M12 15c2.6 0 3.8-1.8 3.8-4" />
      </>
    );
  else if (kind === "trocknung")
    paths = (
      <>
        <path d="M3.5 5h17" />
        <path d="M8 5v6.5M16 5v6.5" />
        <path d="M5.5 11.5h5l-1 7h-3ZM13.5 11.5h5l-1 7h-3Z" />
      </>
    );
  else if (kind === "bluete")
    paths = (
      <>
        <circle cx="12" cy="12" r="2.2" />
        <path d="M12 9.8C10.6 8.4 10.6 5.2 12 3.5c1.4 1.7 1.4 4.9 0 6.3ZM14.2 12c1.4-1.4 4.6-1.4 6.3 0-1.7 1.4-4.9 1.4-6.3 0ZM12 14.2c1.4 1.4 1.4 4.6 0 6.3-1.4-1.7-1.4-4.9 0-6.3ZM9.8 12c-1.4 1.4-4.6 1.4-6.3 0 1.7-1.4 4.9-1.4 6.3 0Z" />
      </>
    );
  else if (kind === "wachstum")
    paths = (
      <>
        <path d="M12 21V8" />
        <path d="M12 12.5c-4.2 0-6-2.4-6-5.5 3.6 0 6 2.2 6 5.5ZM12 9c0-3.3 2.4-5.5 6-5.5 0 3.1-1.8 5.5-6 5.5Z" />
      </>
    );
  else if (kind === "keimung")
    paths = (
      <>
        <path d="M12 21v-7" />
        <path d="M12 14c-3.6 0-5-2-5-4.5 3 0 5 1.8 5 4.5ZM12 14c3.6 0 5-2 5-4.5-3 0-5 1.8-5 4.5Z" />
        <path d="M6 21h12" />
      </>
    );
  else
    paths = (
      <>
        <path d="M12 21V11" />
        <path d="M12 11c-3.6 0-5-2.2-5-5 3 0 5 2 5 5ZM12 11c3.6 0 5-2.2 5-5-3 0-5 2-5 5Z" />
      </>
    );
  const svg = (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      {paths}
    </svg>
  );
  return bare ? svg : <span className="device-overview-icon">{svg}</span>;
}

function statusOf(phase: Phase): "Abgeschlossen" | "Aktuell" | "Geplant" {
  if (phase.ended_at) return "Abgeschlossen";
  return phase.started_at ? "Aktuell" : "Geplant";
}

export function PhaseEditor({
  growId,
  phases,
  onDone,
  initialSection = "grundlagen",
  focusQuantity,
}: {
  growId: string;
  phases: Phase[];
  onDone: () => void;
  initialSection?: Section;
  focusQuantity?: string | null;
}) {
  const { t } = useSprache();
  const { data: types } = usePolling(() => api.quantities(), 120_000);
  const ordered = phases.slice().sort((a, b) => a.ordinal - b.ordinal);
  const [chosen, setChosen] = useState<string | null>(null);
  const [openGroup, setOpenGroup] = useState<Kind | null>(null);
  const [section, setSection] = useState<Section>(initialSection);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const detailRef = useRef<HTMLDivElement>(null);

  const kinds = KINDS.filter((kind) => ordered.some((p) => kindOf(p.name) === kind.key));
  // Mit nur einer Gruppe gibt es nichts auszuwählen — dann direkt die Liste.
  const group = openGroup ?? (kinds.length === 1 ? kinds[0]!.key : null);
  const visible = group ? ordered.filter((p) => kindOf(p.name) === group) : [];
  const selected =
    visible.find((phase) => phase.id === chosen) ??
    visible.find((phase) => phase.started_at && !phase.ended_at) ??
    visible[0];
  if (ordered.length === 0) {
    return (
      <section className="card">
        <h2>
          <T>Phasen</T>
        </h2>
        <p className="empty">
          <T>
            Lege eine Wachstumsphase an oder übernimm eine Vorlage, um Zielbereiche
            festzulegen und die Klimastabilität bewerten zu können.
          </T>
        </p>
      </section>
    );
  }

  const draftOf = (phase: Phase): Draft => drafts[phase.id] ?? draftFrom(phase);
  const changed = ordered.filter(
    (phase) => JSON.stringify(draftOf(phase)) !== JSON.stringify(draftFrom(phase)),
  );
  const edit = (phase: Phase, patch: Partial<Draft>) => {
    setDone(null);
    setDrafts((current) => ({
      ...current,
      [phase.id]: { ...(current[phase.id] ?? draftFrom(phase)), ...patch },
    }));
  };

  const save = async () => {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      // Erst alles prüfen, dann senden: ein Tippfehler in Phase 5 darf nicht dazu führen,
      // dass Phase 2 gespeichert ist und der Rest nicht.
      const requests: { phase: Phase; body: Record<string, unknown> }[] = [];
      for (const phase of changed) {
        const draft = draftOf(phase);
        const prefix = `${phaseLabel(phase.name)}: `;
        const name = draft.name.trim();
        if (!name) throw new Error(prefix + t("Der Name darf nicht leer sein."));
        const payload = phasePayload(draft.bands, draft.days);
        if (payload.error !== undefined) throw new Error(prefix + t(payload.error));
        const body: Record<string, unknown> = { ...payload.value };
        if (payload.value.planned_days === null) delete body.planned_days;
        if (name !== phase.name) body.name = name;
        const startChanged = draft.start !== localInput(phase.started_at);
        const endChanged = draft.end !== localInput(phase.ended_at);
        if (startChanged)
          body.started_at = draft.start ? new Date(draft.start).toISOString() : null;
        if (endChanged)
          body.ended_at = draft.end ? new Date(draft.end).toISOString() : null;
        if (draft.on || draft.off) {
          if (minutesOfDay(draft.on) === null || minutesOfDay(draft.off) === null)
            throw new Error(prefix + t("Lichtzeiten bitte als HH:MM angeben."));
          body.light_schedule = {
            on: draft.on.trim(),
            off: draft.off.trim(),
            ramp_min: Number(draft.ramp) || 0,
          };
        } else {
          body.light_schedule = {};
        }
        requests.push({ phase, body });
      }
      for (const { phase, body } of requests) {
        try {
          await api.updatePhase(growId, phase.id, body);
        } catch (thrown) {
          const detail = thrown instanceof ApiError ? thrown.detail : String(thrown);
          throw new Error(`${phaseLabel(phase.name)}: ${detail}`);
        }
      }
      setDrafts({});
      setDone("Gespeichert.");
      onDone();
    } catch (thrown) {
      setError(thrown instanceof Error ? thrown.message : String(thrown));
    } finally {
      setBusy(false);
    }
  };

  const saveBar = (
    <>
      <FormStatus error={error} done={done} />
      <div className="target-editor-actions">
        <button
          type="button"
          className="ghost"
          disabled={busy || changed.length === 0}
          onClick={() => {
            setDrafts({});
            setError(null);
          }}
        >
          <T>Verwerfen</T>
        </button>
        <button
          type="button"
          className="primary"
          disabled={busy || changed.length === 0}
          onClick={() => void save()}
        >
          {busy ? (
            <T>Wird gespeichert …</T>
          ) : changed.length > 1 ? (
            `${t("Alle Änderungen speichern")} (${changed.length})`
          ) : (
            t("Änderungen speichern")
          )}
        </button>
      </div>
    </>
  );

  if (!group || !selected) {
    return (
      <>
        <div className="device-role-grid">
          {kinds.map((kind) => {
            const members = ordered.filter((p) => kindOf(p.name) === kind.key);
            const running = members.some((p) => statusOf(p) === "Aktuell");
            const unsaved = members.some((p) => changed.includes(p));
            return (
              <button
                key={kind.key}
                type="button"
                className="device-role-tile"
                onClick={() => {
                  setOpenGroup(kind.key);
                  setChosen(null);
                }}
              >
                <span className="device-role-tile-icon">
                  <PhaseIcon kind={kind.key} bare />
                </span>
                <strong>
                  <T>{kind.label}</T>
                </strong>
                <span className="device-role-tile-count">
                  {members.length} {members.length === 1 ? <T>Phase</T> : <T>Phasen</T>}
                </span>
                <span className="device-role-tile-status">
                  {unsaved ? (
                    <T>Nicht gespeichert</T>
                  ) : running ? (
                    <T>Aktuell</T>
                  ) : members.every((p) => statusOf(p) === "Abgeschlossen") ? (
                    <T>Abgeschlossen</T>
                  ) : (
                    <T>Geplant</T>
                  )}
                </span>
              </button>
            );
          })}
        </div>
        {changed.length > 0 && <div style={{ marginTop: 16 }}>{saveBar}</div>}
      </>
    );
  }

  return (
    <>
      {kinds.length > 1 && (
        <div className="device-toolbar-row">
          <button
            type="button"
            className="ghost device-back-link"
            onClick={() => setOpenGroup(null)}
          >
            ← <T>Alle Phasen</T>
          </button>
        </div>
      )}
      <div className="device-md">
        <div className="device-overview-list" aria-label={t("Phasen")}>
          {visible.map((phase) => {
            const isChanged = changed.includes(phase);
            const draft = draftOf(phase);
            return (
              <article
                key={phase.id}
                className={`device-overview-item ${phase.id === selected.id ? "selected" : ""}`}
                aria-current={phase.id === selected.id ? "true" : undefined}
              >
                <div
                  className="device-overview-row"
                  role="button"
                  tabIndex={0}
                  onClick={() => {
                    setChosen(phase.id);
                    if (window.matchMedia("(max-width: 1000px)").matches)
                      detailRef.current?.scrollIntoView({
                        block: "start",
                        behavior: "smooth",
                      });
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      event.currentTarget.click();
                    }
                  }}
                >
                  <PhaseIcon kind={kindOf(phase.name)} />
                  <div className="device-overview-name">
                    <strong>
                      {phase.ordinal + 1}. {phaseLabel(draft.name)}
                    </strong>
                    <span>
                      {draft.days ? `${draft.days} ` : "– "}
                      <T>Tage</T>
                    </span>
                    {isChanged && (
                      <small>
                        <T>Nicht gespeichert</T>
                      </small>
                    )}
                  </div>
                  <div className="device-overview-state">
                    <strong>
                      <span
                        className={`dot ${statusOf(phase) === "Aktuell" ? "ok" : ""}`}
                      />
                      <T>{statusOf(phase)}</T>
                    </strong>
                  </div>
                </div>
              </article>
            );
          })}
        </div>

        <div className="device-md-detail" ref={detailRef}>
          <section className="card">
            <h2>
              {selected.ordinal + 1}. {phaseLabel(draftOf(selected).name)}
            </h2>
            <div className="template-sections" role="tablist">
              {(["grundlagen", "ziele", "licht"] as const).map((item) => (
                <button
                  key={item}
                  type="button"
                  role="tab"
                  aria-selected={section === item}
                  className={section === item ? "active" : "ghost"}
                  onClick={() => setSection(item)}
                >
                  <T>
                    {{ grundlagen: "Grundlagen", ziele: "Zielwerte", licht: "Licht" }[item]}
                  </T>
                </button>
              ))}
            </div>

            {section === "grundlagen" && (
              <BasicsTab
                phase={selected}
                draft={draftOf(selected)}
                edit={(patch) => edit(selected, patch)}
                growId={growId}
                onDone={onDone}
                hasUnsaved={changed.length > 0}
              />
            )}
            {section === "ziele" && (
              <TargetsTab
                draft={draftOf(selected)}
                types={types ?? []}
                edit={(patch) => edit(selected, patch)}
                focusQuantity={focusQuantity}
              />
            )}
            {section === "licht" && (
              <LightTab
                phase={selected}
                draft={draftOf(selected)}
                edit={(patch) => edit(selected, patch)}
              />
            )}

            {saveBar}
            <p className="small muted" style={{ marginTop: 8 }}>
              <T>
                Änderungen gelten nur für diesen Grow, an der laufenden Phase sofort beim
                nächsten Regelzyklus.
              </T>
            </p>
          </section>
        </div>
      </div>
    </>
  );
}

function BasicsTab({
  phase,
  draft,
  edit,
  growId,
  onDone,
  hasUnsaved,
}: {
  phase: Phase;
  draft: Draft;
  edit: (patch: Partial<Draft>) => void;
  growId: string;
  onDone: () => void;
  hasUnsaved: boolean;
}) {
  const { t } = useSprache();
  const [switching, setSwitching] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const running = statusOf(phase) === "Aktuell";
  return (
    <div>
      <div className="form-grid">
        <Field label="Name">
          <TextInput value={draft.name} onChange={(name) => edit({ name })} />
        </Field>
        <Field label="Geplante Tage" hint="Ohne Angabe bleibt die Dauer offen.">
          <TextInput type="number" value={draft.days} onChange={(days) => edit({ days })} />
        </Field>
        {phase.started_at && (
          <>
            <Field label="Gestartet am">
              <TextInput
                type="datetime-local"
                value={draft.start}
                onChange={(start) => edit({ start })}
              />
            </Field>
            <Field label="Beendet am" hint="Leer lassen, solange die Phase läuft.">
              <TextInput
                type="datetime-local"
                value={draft.end}
                onChange={(end) => edit({ end })}
              />
            </Field>
          </>
        )}
      </div>
      {phase.started_at && (
        <div className="actions">
          <button
            type="button"
            className="ghost"
            disabled={!draft.start && !draft.end}
            onClick={() => edit({ start: "", end: "" })}
          >
            <T>Auf „geplant“ zurücksetzen</T>
          </button>
        </div>
      )}
      {!running && (
        <>
          <FormStatus error={failure} done={null} />
          <div className="actions">
            <button
              type="button"
              disabled={switching || hasUnsaved}
              onClick={async () => {
                setSwitching(true);
                setFailure(null);
                try {
                  await api.activatePhase(growId, phase.id);
                  onDone();
                } catch (thrown) {
                  setFailure(thrown instanceof ApiError ? thrown.detail : String(thrown));
                } finally {
                  setSwitching(false);
                }
              }}
            >
              <T>Jetzt zu dieser Phase wechseln</T>
            </button>
          </div>
          <p className="small muted" style={{ marginTop: 8 }}>
            {hasUnsaved
              ? t("Speichere oder verwirf zuerst deine Änderungen.")
              : t(
                  "Beim Wechsel endet die aktuelle Phase. Die Zielbereiche der neuen Phase gelten sofort, und der Wechsel wird im Grow-Verlauf festgehalten.",
                )}
          </p>
        </>
      )}
    </div>
  );
}

function TargetsTab({
  draft,
  types,
  edit,
  focusQuantity,
}: {
  draft: Draft;
  types: Quantity[];
  edit: (patch: Partial<Draft>) => void;
  focusQuantity?: string | null;
}) {
  const { t } = useSprache();
  const quantityLabel = (quantity: string) =>
    quantity.endsWith("_night")
      ? `${label(quantity.slice(0, -6))} · ${t("Nacht")}`
      : label(quantity);
  const available = types.filter(
    (type) => !draft.bands.some((b) => b.quantity === type.id),
  );
  const update = (index: number, field: "min" | "target" | "max", value: string) =>
    edit({
      bands: draft.bands.map((band, i) =>
        i === index ? { ...band, [field]: value } : band,
      ),
    });
  return (
    <div>
      <div className="target-bands">
        {draft.bands.map((band, index) => (
          <div
            className={`target-band ${band.quantity === focusQuantity ? "target-band-focus" : ""}`}
            key={band.quantity}
          >
            <div className="target-band-name">
              <div>
                <strong>{quantityLabel(band.quantity)}</strong>
                <span>
                  {unit(
                    types.find((type) => type.id === band.quantity.replace(/_night$/, ""))
                      ?.unit ?? "",
                  )}
                </span>
              </div>
              <button
                type="button"
                className="ghost target-band-remove"
                onClick={() => edit({ bands: draft.bands.filter((_, i) => i !== index) })}
              >
                <T>Entfernen</T>
              </button>
            </div>
            <div className="target-band-values">
              {(["min", "target", "max"] as const).map((field) => {
                const fieldName =
                  field === "min" ? "Minimum" : field === "max" ? "Maximum" : "Ziel";
                return (
                  <label key={field}>
                    <span>
                      <T>{fieldName}</T>
                    </span>
                    <input
                      type="number"
                      step="any"
                      inputMode="decimal"
                      value={band[field]}
                      placeholder="—"
                      aria-label={`${quantityLabel(band.quantity)} · ${t(fieldName)}`}
                      onChange={(event) => update(index, field, event.target.value)}
                    />
                  </label>
                );
              })}
            </div>
          </div>
        ))}
      </div>
      {draft.bands.length === 0 && (
        <p className="empty">
          <T>Für diese Phase ist noch keine Messgröße mit Zielbereich festgelegt.</T>
        </p>
      )}
      <Field label="Messgröße hinzufügen">
        <Select
          value=""
          onChange={(quantity) => {
            if (quantity)
              edit({ bands: [...draft.bands, { quantity, min: "", target: "", max: "" }] });
          }}
          options={[
            { value: "", label: "auswählen …" },
            ...available.map((type) => ({
              value: type.id,
              // Berechnete Größen (VPD) brauchen keinen eigenen Sensor, nur Temperatur
              // und Feuchte in derselben Zone.
              label: type.derived
                ? `${label(type.id)} (${unit(type.unit)}) · ${t("berechnet")}`
                : `${label(type.id)} (${unit(type.unit)})`,
            })),
          ]}
        />
      </Field>
      <p className="small muted">
        <T>
          Entferne Messgrößen, die du in dieser Phase nicht überwachst. Nachtwerte gelten
          nur, wenn sie ausdrücklich gesetzt sind.
        </T>
      </p>
    </div>
  );
}

function LightTab({
  phase,
  draft,
  edit,
}: {
  phase: Phase;
  draft: Draft;
  edit: (patch: Partial<Draft>) => void;
}) {
  const hours = draft.on && draft.off ? windowHours(draft.on, draft.off) : null;
  const nightBands = draft.bands.filter((band) => band.quantity.endsWith("_night"));
  return (
    <div>
      {/* Wofür der Plan gebraucht wird, steht vor den Feldern (WP-146): er schaltet
          nichts, er sagt der Anlage, wann bei dir Tag und wann Nacht ist. */}
      <p className="small">
        <T>
          Der Plan schaltet nichts — deine Zeitschaltuhr bleibt, wie sie ist. Er sagt der
          Anlage, wann bei dir Tag und wann Nacht ist. Das braucht sie, weil nachts andere
          Werte richtig sind: für die Nacht können eigene Zielbereiche gelten, und der
          Grow-Bericht wertet hell und dunkel getrennt aus. Ohne Plan gilt die Phase
          durchgehend als dunkel.
        </T>
      </p>
      {nightBands.length === 0 && (
        <p className="small muted">
          <T>
            Für diese Phase sind bisher keine eigenen Nacht-Zielbereiche hinterlegt — die
            Tageswerte werden also rund um die Uhr geprüft.
          </T>
        </p>
      )}
      <div className="form-grid" key={phase.id}>
        <Field label="An (Ortszeit)" hint="HH:MM">
          <TextInput value={draft.on} onChange={(on) => edit({ on })} placeholder="06:00" />
        </Field>
        <Field label="Aus (Ortszeit)" hint="HH:MM">
          <TextInput
            value={draft.off}
            onChange={(off) => edit({ off })}
            placeholder="00:00"
          />
        </Field>
        <Field
          label="Übergang (min)"
          hint="Bei 0 wird das Licht sofort umgeschaltet, ohne sanften Übergang."
        >
          <TextInput type="number" value={draft.ramp} onChange={(ramp) => edit({ ramp })} />
        </Field>
      </div>
      {hours !== null && (
        <p className="small muted">
          <T>Das sind</T> <strong>{hours.toFixed(1)} h</strong> <T>Licht pro Tag.</T>
        </p>
      )}
      <div className="actions">
        <button
          type="button"
          className="ghost"
          disabled={!draft.on && !draft.off}
          onClick={() => edit({ on: "", off: "" })}
        >
          <T>Plan entfernen</T>
        </button>
      </div>
      <p className="small muted">
        <T>
          Die Uhrzeiten sind Ortszeit der Anlage. Misst ein Lichtsensor mit, gilt seine
          Messung und nicht dieser Plan — gemessen schlägt angenommen.
        </T>
      </p>
    </div>
  );
}
