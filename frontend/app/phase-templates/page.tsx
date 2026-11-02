"use client";

import { useState } from "react";
import Link from "@/components/CompanionLink";
import { api, type PhaseTemplate, type TemplatePhase } from "@/lib/api";
import { usePolling } from "@/lib/hooks";
import { Field, TextInput } from "@/components/Form";
import { T } from "@/lib/i18n";
import { useSearchParams } from "next/navigation";
import "./templates.css";

const QUANTITIES = [
  ["temperature", "Temperatur"],
  ["humidity", "Luftfeuchte"],
  ["vpd", "VPD"],
  ["co2", "CO₂"],
  ["ppfd", "PPFD"],
  ["substrate_moisture", "Substratfeuchte"],
  ["ec", "EC"],
  ["ph", "pH"],
] as const;
const SAFETY = [
  "max_temperature",
  "min_temperature",
  "max_humidity",
  "max_device_output",
  "sensor_stale_timeout_s",
];
type Section = "grundlagen" | "ziele" | "verlauf" | "licht";

function numberValue(value: string): number | undefined {
  return value.trim() === "" ? undefined : Number(value);
}

export default function PhaseTemplatesPage() {
  const params = useSearchParams();
  const { data, error, refresh } = usePolling(() => api.phaseTemplates(), 0);
  const [selected, setSelected] = useState<string | null>(null);
  const [medium, setMedium] = useState("");
  const [cultivarType, setCultivarType] = useState("");
  const requested = params.get("vorlage");
  const media = [
    ...new Set(
      data?.map((item) => item.medium).filter((value): value is string => !!value) ?? [],
    ),
  ];
  const cultivarTypes = [
    ...new Set(
      data?.map((item) => item.cultivar_type).filter((value): value is string => !!value) ??
        [],
    ),
  ];
  const catalog = data?.filter(
    (item) =>
      (!medium || item.medium === medium) &&
      (!cultivarType || item.cultivar_type === cultivarType),
  );
  const template =
    catalog?.find(
      (item) => item.id === selected || (!selected && item.key === requested),
    ) ?? catalog?.[0];
  return (
    <div className="page-col wide template-page">
      <header className="page-head">
        <div>
          <h1>
            <T>Phasenvorlagen</T>
          </h1>
          <p className="sub">
            <T>Phasen, Zielwerte und Lichtpläne als wiederverwendbare Vorlage.</T>
          </p>
        </div>
        <Link href="/setup?bereich=grow&aufgabe=vorlagen">
          ← <T>Zum Grow</T>
        </Link>
      </header>
      {error && <p className="notice error">{error}</p>}
      {!data && !error && (
        <p className="empty">
          <T>Wird geladen …</T>
        </p>
      )}
      {data && data.length === 0 && (
        <p className="empty">
          <T>Keine Vorlagen vorhanden.</T>
        </p>
      )}
      {data && data.length > 0 && (
        <div className="row template-filters">
          <label>
            <T>Medium filtern</T>{" "}
            <select value={medium} onChange={(event) => setMedium(event.target.value)}>
              <option value="">
                <T>Alle</T>
              </option>
              {media.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
          <label>
            <T>Sortenart filtern</T>{" "}
            <select
              value={cultivarType}
              onChange={(event) => setCultivarType(event.target.value)}
            >
              <option value="">
                <T>Alle</T>
              </option>
              {cultivarTypes.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      {catalog?.length === 0 && data && data.length > 0 && (
        <p className="empty">
          <T>Keine passende Vorlage gefunden.</T>
        </p>
      )}
      {template && (
        <>
          <label className="template-picker">
            <span>
              <T>Vorlage auswählen</T>
            </span>
            <select
              value={template.id}
              onChange={(event) => setSelected(event.target.value)}
            >
              {catalog?.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name} · v{item.version}
                </option>
              ))}
            </select>
          </label>
          <TemplateEditor
            key={template.id}
            template={template}
            onSaved={(id) => {
              setSelected(id);
              refresh();
            }}
          />
        </>
      )}
    </div>
  );
}

function TemplateEditor({
  template,
  onSaved,
}: {
  template: PhaseTemplate;
  onSaved: (id: string) => void;
}) {
  const [draft, setDraft] = useState(() => structuredClone(template));
  const [phaseIndex, setPhaseIndex] = useState(0);
  const [section, setSection] = useState<Section>("grundlagen");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const phases = draft.data.phases ?? [];
  const phase = phases[phaseIndex];
  const originalPhase = template.data.phases?.[phaseIndex];
  const changed = JSON.stringify(draft) !== JSON.stringify(template);
  const meta = (patch: Partial<PhaseTemplate>) =>
    setDraft((current) => ({ ...current, ...patch }));
  const data = (patch: Partial<PhaseTemplate["data"]>) =>
    setDraft((current) => ({ ...current, data: { ...current.data, ...patch } }));
  const editPhase = (patch: Partial<TemplatePhase>) =>
    setDraft((current) => ({
      ...current,
      data: {
        ...current.data,
        phases: (current.data.phases ?? []).map((item, index) =>
          index === phaseIndex ? { ...item, ...patch } : item,
        ),
      },
    }));
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const result = await api.createPhaseTemplate({
        key: draft.is_system ? `${draft.key}-custom` : draft.key,
        name: draft.name,
        description: draft.description,
        medium: draft.medium,
        cultivar_type: draft.cultivar_type,
        source: draft.source,
        data: draft.data,
      });
      setSaved(`${result.name} · v${result.version}`);
      onSaved(result.id);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <section className="card template-summary">
        <div>
          <span className="eyebrow">
            <T>{template.is_system ? "Mitgelieferte Vorlage" : "Eigene Vorlage"}</T> · v
            {template.version}
          </span>
          <h2>{draft.name}</h2>
          <p>{draft.description}</p>
          <p className="small muted">
            {phases.length} <T>Phasen</T> · <T>{draft.medium || "Medium offen"}</T> ·{" "}
            <T>{draft.cultivar_type || "Sortenart offen"}</T>
          </p>
          {template.is_system && (
            <p className="notice">
              <T>
                Änderungen werden als eigene Kopie gespeichert. Laufende Grows bleiben
                unverändert.
              </T>
            </p>
          )}
        </div>
      </section>
      <section className="card template-meta">
        <h2>
          <T>Vorlage</T>
        </h2>
        <div className="form-grid">
          <Field label="Name">
            <TextInput value={draft.name} onChange={(value) => meta({ name: value })} />
          </Field>
          <Field label="Medium">
            <TextInput
              value={draft.medium ?? ""}
              onChange={(value) => meta({ medium: value || null })}
            />
          </Field>
          <Field label="Sortenart">
            <TextInput
              value={draft.cultivar_type ?? ""}
              onChange={(value) => meta({ cultivar_type: value || null })}
            />
          </Field>
          <Field label="Quelle">
            <TextInput
              value={draft.source ?? ""}
              onChange={(value) => meta({ source: value || null })}
            />
          </Field>
        </div>
        <Field label="Beschreibung">
          <textarea
            value={draft.description ?? ""}
            onChange={(event) => meta({ description: event.target.value || null })}
          />
        </Field>
      </section>
      <div className="template-workspace">
        <nav className="card template-phase-list" aria-label="Phasen der Vorlage">
          <h2>
            <T>Phasen</T>
          </h2>
          {phases.map((item, index) => (
            <button
              key={`${item.key}-${index}`}
              type="button"
              className={index === phaseIndex ? "active" : ""}
              onClick={() => setPhaseIndex(index)}
            >
              {index + 1}. {item.name}{" "}
              <small>
                {item.planned_days ?? "–"} <T>Tage</T>
              </small>
              {JSON.stringify(item) !== JSON.stringify(template.data.phases?.[index]) && (
                <small>
                  <T>Abweichung</T>
                </small>
              )}
            </button>
          ))}
          <button
            type="button"
            className="ghost"
            onClick={() => {
              data({
                phases: [
                  ...phases,
                  {
                    key: `phase-${phases.length + 1}`,
                    name: "Neue Phase",
                    ordinal: phases.length,
                    planned_days: 7,
                    targets: {},
                  },
                ],
              });
              setPhaseIndex(phases.length);
            }}
          >
            <T>Phase hinzufügen</T>
          </button>
        </nav>
        {phase && (
          <div className="card template-phase-editor">
            <header className="section-heading">
              <h2>{phase.name}</h2>
              <span>
                {phaseIndex + 1}/{phases.length}
              </span>
            </header>
            <div
              className="template-sections"
              role="tablist"
              aria-label="Eigenschaften der Phase"
            >
              {(["grundlagen", "ziele", "verlauf", "licht"] as const).map((item) => (
                <button
                  key={item}
                  type="button"
                  role="tab"
                  aria-selected={section === item}
                  className={section === item ? "active" : ""}
                  onClick={() => setSection(item)}
                >
                  <T>
                    {
                      {
                        grundlagen: "Grundlagen",
                        ziele: "Zielwerte",
                        verlauf: "Verlauf",
                        licht: "Licht",
                      }[item]
                    }
                  </T>
                </button>
              ))}
            </div>
            {section === "grundlagen" && (
              <div>
                <div className="form-grid">
                  <Field label="Name">
                    <TextInput
                      value={phase.name}
                      onChange={(value) => editPhase({ name: value })}
                    />
                  </Field>
                  <Field label="Schlüssel">
                    <TextInput
                      value={phase.key}
                      onChange={(value) => editPhase({ key: value })}
                    />
                  </Field>
                  <Field label="Geplante Tage">
                    <TextInput
                      type="number"
                      value={String(phase.planned_days ?? "")}
                      onChange={(value) => editPhase({ planned_days: numberValue(value) })}
                    />
                  </Field>
                  <Field label="Reihenfolge">
                    <TextInput
                      type="number"
                      value={String(phase.ordinal)}
                      onChange={(value) => editPhase({ ordinal: Number(value) })}
                    />
                  </Field>
                </div>
                <Field label="Hinweis">
                  <textarea
                    value={phase.notes ?? ""}
                    onChange={(event) => editPhase({ notes: event.target.value })}
                  />
                </Field>
                <button
                  type="button"
                  className="ghost"
                  disabled={phases.length < 2}
                  onClick={() => {
                    data({
                      phases: phases
                        .filter((_, index) => index !== phaseIndex)
                        .map((item, index) => ({ ...item, ordinal: index })),
                    });
                    setPhaseIndex(Math.max(0, phaseIndex - 1));
                  }}
                >
                  <T>Phase entfernen</T>
                </button>
              </div>
            )}
            {section === "ziele" && (
              <div>
                <p className="small muted">
                  <T>
                    Jeder Zielbereich enthält Minimum, Zielwert und Maximum. Nachtwerte
                    gelten nur, wenn sie ausdrücklich gesetzt sind.
                  </T>
                </p>
                <div className="template-target-grid">
                  {Object.entries(phase.targets ?? {}).map(([quantity, band]) => (
                    <div className="card" key={quantity}>
                      <strong>
                        {QUANTITIES.find(([key]) => key === quantity)?.[1] ?? quantity}
                      </strong>
                      {JSON.stringify(band) !==
                        JSON.stringify(originalPhase?.targets?.[quantity]) && (
                        <small className="muted">
                          <T>Abweichung vom gespeicherten Wert</T>
                          {originalPhase?.targets?.[quantity]?.target !== undefined
                            ? ` · Ziel ${originalPhase.targets[quantity].target}`
                            : ""}
                        </small>
                      )}
                      <div className="form-grid">
                        {(["min", "target", "max"] as const).map((field) => (
                          <Field key={field} label={field}>
                            <TextInput
                              type="number"
                              value={String(band[field] ?? "")}
                              onChange={(value) => {
                                const next = { ...band };
                                const parsed = numberValue(value);
                                if (parsed === undefined) delete next[field];
                                else next[field] = parsed;
                                editPhase({
                                  targets: { ...phase.targets, [quantity]: next },
                                });
                              }}
                            />
                          </Field>
                        ))}
                      </div>
                      <button
                        type="button"
                        className="ghost"
                        onClick={() => {
                          const next = { ...phase.targets };
                          delete next[quantity];
                          editPhase({ targets: next });
                        }}
                      >
                        <T>Zielwert entfernen</T>
                      </button>
                    </div>
                  ))}
                </div>
                <label>
                  <T>Messgröße hinzufügen</T>{" "}
                  <select
                    defaultValue=""
                    onChange={(event) => {
                      if (!event.target.value) return;
                      editPhase({
                        targets: { ...phase.targets, [event.target.value]: {} },
                      });
                      event.target.value = "";
                    }}
                  >
                    <option value="">
                      <T>— auswählen —</T>
                    </option>
                    {QUANTITIES.flatMap(([key, name]) =>
                      [key, `${key}_night`]
                        .filter((item) => !phase.targets?.[item])
                        .map((item) => (
                          <option key={item} value={item}>
                            {name}
                            {item.endsWith("_night") ? " · Nacht" : ""}
                          </option>
                        )),
                    )}
                  </select>
                </label>
              </div>
            )}
            {section === "verlauf" && (
              <div>
                <p className="small muted">
                  <T>
                    Rampen ändern nur den Zielwert innerhalb einer Phase. Die Bandgrenzen
                    bleiben fest.
                  </T>
                </p>
                {Object.entries(phase.ramps ?? {}).map(([quantity, points]) => (
                  <section key={quantity} className="template-ramp">
                    <h3>{quantity}</h3>
                    {points.map((point, index) => (
                      <div className="row" key={index}>
                        <Field label="Tag">
                          <TextInput
                            type="number"
                            value={String(point.day)}
                            onChange={(value) =>
                              editPhase({
                                ramps: {
                                  ...phase.ramps,
                                  [quantity]: points.map((item, at) =>
                                    at === index ? { ...item, day: Number(value) } : item,
                                  ),
                                },
                              })
                            }
                          />
                        </Field>
                        <Field label="Zielwert">
                          <TextInput
                            type="number"
                            value={String(point.target)}
                            onChange={(value) =>
                              editPhase({
                                ramps: {
                                  ...phase.ramps,
                                  [quantity]: points.map((item, at) =>
                                    at === index
                                      ? { ...item, target: Number(value) }
                                      : item,
                                  ),
                                },
                              })
                            }
                          />
                        </Field>
                        <button
                          type="button"
                          className="ghost"
                          onClick={() =>
                            editPhase({
                              ramps: {
                                ...phase.ramps,
                                [quantity]: points.filter((_, at) => at !== index),
                              },
                            })
                          }
                        >
                          ×
                        </button>
                      </div>
                    ))}
                    <button
                      type="button"
                      className="ghost"
                      onClick={() =>
                        editPhase({
                          ramps: {
                            ...phase.ramps,
                            [quantity]: [
                              ...points,
                              {
                                day: phase.planned_days ?? 1,
                                target: points.at(-1)?.target ?? 0,
                              },
                            ],
                          },
                        })
                      }
                    >
                      <T>Stützstelle hinzufügen</T>
                    </button>
                  </section>
                ))}
                <label>
                  <T>Rampe hinzufügen</T>{" "}
                  <select
                    defaultValue=""
                    onChange={(event) => {
                      const quantity = event.target.value;
                      if (!quantity) return;
                      const target = phase.targets?.[quantity]?.target ?? 0;
                      editPhase({
                        ramps: {
                          ...phase.ramps,
                          [quantity]: [
                            { day: 0, target },
                            { day: phase.planned_days ?? 1, target },
                          ],
                        },
                      });
                      event.target.value = "";
                    }}
                  >
                    <option value="">— auswählen —</option>
                    {Object.keys(phase.targets ?? {})
                      .filter((key) => !phase.ramps?.[key])
                      .map((key) => (
                        <option key={key} value={key}>
                          {key}
                        </option>
                      ))}
                  </select>
                </label>
              </div>
            )}
            {section === "licht" && (
              <div className="form-grid">
                <Field label="Licht an">
                  <TextInput
                    type="time"
                    value={phase.light_schedule?.on ?? ""}
                    onChange={(value) =>
                      editPhase({ light_schedule: { ...phase.light_schedule, on: value } })
                    }
                  />
                </Field>
                <Field label="Licht aus">
                  <TextInput
                    type="time"
                    value={phase.light_schedule?.off ?? ""}
                    onChange={(value) =>
                      editPhase({ light_schedule: { ...phase.light_schedule, off: value } })
                    }
                  />
                </Field>
                <Field label="Rampe in Minuten">
                  <TextInput
                    type="number"
                    value={String(phase.light_schedule?.ramp_min ?? 0)}
                    onChange={(value) =>
                      editPhase({
                        light_schedule: {
                          ...phase.light_schedule,
                          ramp_min: Number(value),
                        },
                      })
                    }
                  />
                </Field>
              </div>
            )}
          </div>
        )}
      </div>
      <details className="card template-advanced">
        <summary>
          <T>Prioritäten und Sicherheitsgrenzen</T>
        </summary>
        <p className="small muted">
          <T>
            Bei widersprüchlichen Zielwerten entscheidet die Reihenfolge. Sicherheitsgrenzen
            dürfen bestehende Grenzen nur verschärfen.
          </T>
        </p>
        {Object.entries(draft.data.priority ?? { default: [] }).map(([scope, order]) => (
          <Field key={scope} label={`Priorität ${scope}`}>
            <TextInput
              value={order.join(", ")}
              onChange={(value) =>
                data({
                  priority: {
                    ...draft.data.priority,
                    [scope]: value
                      .split(",")
                      .map((item) => item.trim())
                      .filter(Boolean),
                  },
                })
              }
            />
          </Field>
        ))}
        <div className="form-grid">
          {SAFETY.map((key) => (
            <Field key={key} label={key}>
              <TextInput
                type="number"
                value={String(draft.data.safety?.[key] ?? "")}
                onChange={(value) => {
                  const next = { ...draft.data.safety };
                  const parsed = numberValue(value);
                  if (parsed === undefined) delete next[key];
                  else next[key] = parsed;
                  data({ safety: next });
                }}
              />
            </Field>
          ))}
        </div>
      </details>
      <div className="template-actions" role="status">
        <strong>
          <T>{changed ? "Ungespeicherte Änderungen" : "Keine Änderungen"}</T>
        </strong>
        <button
          type="button"
          className="ghost"
          disabled={!changed || busy}
          onClick={() => setDraft(structuredClone(template))}
        >
          <T>Verwerfen</T>
        </button>
        <button
          type="button"
          className="primary"
          disabled={!changed || busy}
          onClick={() => void save()}
        >
          <T>Neue Version speichern</T>
        </button>
        {error && <span className="notice error">{error}</span>}
        {saved && <span className="notice ok">{saved} gespeichert</span>}
      </div>
    </>
  );
}
