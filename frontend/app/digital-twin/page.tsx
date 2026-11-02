"use client";

import { useState } from "react";
import { GrowPicker, useSelectedGrow } from "@/components/GrowPicker";
import { Tabs, useBereich, type BereichDef } from "@/components/Tabs";
import {
  api,
  type DigitalTwin,
  type Forecast,
  type ForecastQuality,
  type TwinCandidate,
  type TwinEffectModel,
} from "@/lib/api";
import {
  QUALITY_LABEL,
  UNITS,
  directionSentence,
  effectSentence,
  learnSummary,
  quality,
} from "@/lib/digital-twin";
import { dateTime } from "@/lib/format";
import { usePolling } from "@/lib/hooks";

import { T } from "@/lib/i18n";

type TwinBereich = "erfahrung" | "prognosen" | "details" | "erweitert";

/**
 * Drei Reiter statt vier (WP-377): "Umgebung" und "Geräte" sind mit den bestehenden
 * Fachansichten (Überwachung, Geräteverwaltung) redundant und erklären das gelernte
 * Modell nicht — reine Zweitanzeige derselben Werte. Übrig bleibt, was diesen Bereich
 * tatsächlich ausmacht: was gelernt wurde, in welchem Detail, und der seltene manuelle
 * Eingriff.
 */
const TWIN_BEREICHE: readonly BereichDef<TwinBereich>[] = [
  { key: "erfahrung", label: "Erfahrung" },
  { key: "prognosen", label: "Prognosen" },
  { key: "details", label: "Details" },
  { key: "erweitert", label: "Erweitert" },
];

export default function DigitalTwinPage() {
  const [bereich, merkeBereich] = useBereich<TwinBereich>(
    "motherplant.twin.bereich",
    "erfahrung",
  );
  const { grows, selected, select, error: growError } = useSelectedGrow();
  const { data, error, loading, refresh } = usePolling(
    () => (selected ? api.digitalTwin(selected) : Promise.resolve(null)),
    60_000,
    selected,
  );
  const [busy, setBusy] = useState(false);
  const [learnError, setLearnError] = useState<string | null>(null);
  const [learnResult, setLearnResult] = useState<{
    new: string[];
    changed: string[];
    unchanged: string[];
    removed: string[];
  } | null>(null);

  const relearn = () => {
    if (!selected) return;
    setBusy(true);
    setLearnError(null);
    void api
      .learnDigitalTwin(selected)
      .then((result) => {
        setLearnResult(result);
        return refresh();
      })
      .catch((problem: unknown) =>
        setLearnError(
          problem instanceof Error ? problem.message : "Lernlauf fehlgeschlagen",
        ),
      )
      .finally(() => setBusy(false));
  };

  if (growError)
    return (
      <p className="notice error">
        <T>Grows konnten nicht geladen werden:</T> {growError}
      </p>
    );

  const models = data?.models ?? [];
  const candidates = data?.candidates ?? [];
  const minimumSamples = data?.minimum_samples ?? 4;
  const totalActions =
    models.reduce((sum, m) => sum + m.samples, 0) +
    candidates.reduce((sum, c) => sum + c.samples, 0);

  return (
    <>
      <div className="growhead">
        <span className="number">Erfahrung</span>
        <GrowPicker grows={grows} selected={selected} onSelect={select} />
      </div>

      {(error || learnError) && (
        <p className="notice error">
          {learnError ?? "Digital Twin nicht abrufbar: " + error}
        </p>
      )}

      <Tabs
        bereiche={TWIN_BEREICHE}
        aktiv={bereich}
        onWaehle={merkeBereich}
        label="Bereiche der Erfahrung"
      />

      <div className="page-col">
        {bereich === "erfahrung" && (
          <ErfahrungReiter
            loading={loading}
            data={data}
            models={models}
            candidates={candidates}
            minimumSamples={minimumSamples}
            totalActions={totalActions}
          />
        )}
        {bereich === "prognosen" && <PrognosenReiter growId={selected} />}
        {bereich === "details" && (
          <DetailsReiter models={models} minimumSamples={minimumSamples} />
        )}
        {bereich === "erweitert" && (
          <ErweitertReiter
            selected={selected}
            busy={busy}
            relearn={relearn}
            learnResult={learnResult}
          />
        )}
      </div>
    </>
  );
}

function ErfahrungReiter({
  loading,
  data,
  models,
  candidates,
  minimumSamples,
  totalActions,
}: {
  loading: boolean;
  data: DigitalTwin | null | undefined;
  models: TwinEffectModel[];
  candidates: TwinCandidate[];
  minimumSamples: number;
  totalActions: number;
}) {
  if (loading && !data) {
    return (
      <section className="card">
        <p className="empty">
          <T>Wird geladen …</T>
        </p>
      </section>
    );
  }

  const belastbar = models.filter(
    (model) => quality(model, minimumSamples) === "belastbar",
  ).length;

  return (
    <>
      <section className="card">
        <h2>
          <T>Erfahrung deiner Anlage</T>
        </h2>
        <p className="small muted">
          <T>
            AutoFlower nutzt diese Erfahrung derzeit zur Bewertung, ob Geräteaktionen die
            erwartete Wirkung hatten. Die laufende Klimaregelung wird dadurch noch nicht
            angepasst.
          </T>
        </p>
        {models.length === 0 && candidates.length === 0 ? (
          <p className="empty">
            <T>
              AutoFlower hat noch keine bewerteten Geräteaktionen für diesen Grow. Sobald
              Regeln oder manuelle Schaltungen wirken und ihre Wirkung gemessen wird,
              sammelt sich hier Erfahrung — von selbst, ohne dass du etwas tun musst.
            </T>
          </p>
        ) : (
          <p>
            <T>AutoFlower hat aus</T> {totalActions} <T>bewerteten Geräteaktionen</T>{" "}
            {belastbar} <T>belastbare Zusammenhänge gelernt.</T>
          </p>
        )}
      </section>

      {models.length > 0 && (
        <section className="card">
          <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
            {models.map((model) => {
              const q = quality(model, minimumSamples);
              return (
                <div key={model.id}>
                  <p style={{ fontWeight: 600, margin: "0 0 2px" }}>
                    {directionSentence(model)}
                  </p>
                  <p style={{ margin: "0 0 4px" }}>{effectSentence(model)}</p>
                  <p className="small muted" style={{ margin: 0 }}>
                    <T>Grundlage:</T> {model.samples} <T>Aktionen</T> · {QUALITY_LABEL[q]}
                  </p>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {candidates.length > 0 && (
        <section className="card">
          <h2>
            <T>AutoFlower sammelt noch Erfahrung</T>
          </h2>
          <p className="small muted">
            <T>
              Für eine belastbare Aussage braucht AutoFlower mindestens vier bewertbare
              Änderungen desselben Geräts mit derselben Messgröße. Das geschieht automatisch
              im laufenden Betrieb.
            </T>
          </p>
          <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
            {candidates.map((candidate) => (
              <div
                key={`${candidate.device_id}-${candidate.quantity}`}
                style={{ display: "flex", justifyContent: "space-between", gap: "12px" }}
              >
                <span>
                  {candidate.device_name} → {candidate.quantity_label}
                </span>
                <span className="small muted">
                  {candidate.samples} <T>von mindestens</T> {candidate.needed}{" "}
                  <T>Aktionen</T>
                </span>
              </div>
            ))}
          </div>
          <p className="small muted" style={{ marginTop: "10px" }}>
            <T>Du musst nichts auslösen.</T>
          </p>
        </section>
      )}
    </>
  );
}

function DetailsReiter({
  models,
  minimumSamples,
}: {
  models: TwinEffectModel[];
  minimumSamples: number;
}) {
  return (
    <section className="card">
      <h2>
        <T>Details je gelernter Wirkung</T>
      </h2>
      {models.length === 0 ? (
        <p className="empty">
          <T>
            Noch keine gelernte Wirkung — siehe Reiter „Erfahrung“ für den Lernfortschritt.
          </T>
        </p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>
                  <T>Gerät</T>
                </th>
                <th>
                  <T>Messgröße</T>
                </th>
                <th>
                  <T>Wirkung bei +10 %</T>
                </th>
                <th>
                  <T>Unsicherheit</T>
                </th>
                <th>
                  <T>Messungen</T>
                </th>
                <th>
                  <T>Einschätzung</T>
                </th>
                <th>
                  <T>Modellgewicht</T>
                </th>
                <th>
                  <T>Zeitraum</T>
                </th>
                <th>
                  <T>Verfahren</T>
                </th>
              </tr>
            </thead>
            <tbody>
              {models.map((model) => (
                <tr key={model.id}>
                  <td>{model.device_name}</td>
                  <td>{model.quantity_label}</td>
                  <td className="num">
                    {model.effect_per_10_output >= 0 ? "+" : ""}
                    {model.effect_per_10_output.toFixed(2)} {UNITS[model.quantity] ?? ""}
                  </td>
                  <td className="num">± {model.uncertainty_per_10_output.toFixed(2)}</td>
                  <td className="num">{model.samples}</td>
                  <td>{QUALITY_LABEL[quality(model, minimumSamples)]}</td>
                  <td className="num">{Math.round(model.confidence * 100)} %</td>
                  <td className="small">
                    {dateTime(model.window_from)} – {dateTime(model.window_to)}
                  </td>
                  <td className="small">{model.method}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="small muted" style={{ marginTop: "10px" }}>
        <T>
          Modellgewicht ist keine Erfolgswahrscheinlichkeit, sondern eine Mischgröße aus
          Anzahl der Messungen und relativer Unsicherheit. Die laufende Klimaregelung nutzt
          diesen Wert derzeit nicht — das Modell bewertet Aktionen im Nachhinein,
          beeinflusst aber noch keine Steuerung.
        </T>
      </p>
    </section>
  );
}

function ErweitertReiter({
  selected,
  busy,
  relearn,
  learnResult,
}: {
  selected: string | null;
  busy: boolean;
  relearn: () => void;
  learnResult: {
    new: string[];
    changed: string[];
    unchanged: string[];
    removed: string[];
  } | null;
}) {
  return (
    <section className="card">
      <h2>
        <T>Erfahrung aus Protokoll neu berechnen</T>
      </h2>
      <p className="small muted">
        <T>
          AutoFlower berechnet gelernte Wirkungen automatisch neu, sobald eine neue
          Geräteaktion bewertet wurde. Diesen Knopf brauchst du normalerweise nicht — er ist
          für die gezielte Diagnose gedacht, z. B. nach einem manuellen Eingriff im
          Aktionsprotokoll.
        </T>
      </p>
      <button onClick={relearn} disabled={!selected || busy}>
        {busy ? "Berechne aus dem Protokoll …" : "Erfahrung aus Protokoll neu berechnen"}
      </button>
      {learnResult && (
        <div style={{ marginTop: "14px" }}>
          <p style={{ fontWeight: 600 }}>{learnSummary(learnResult)}</p>
          {learnResult.new.length > 0 && (
            <p className="small">
              <T>Neu:</T> {learnResult.new.join(", ")}
            </p>
          )}
          {learnResult.changed.length > 0 && (
            <p className="small">
              <T>Verändert:</T> {learnResult.changed.join(", ")}
            </p>
          )}
          {learnResult.removed.length > 0 && (
            <p className="small">
              <T>Entfernt:</T> {learnResult.removed.join(", ")}
            </p>
          )}
        </div>
      )}
    </section>
  );
}

const QUANTITY_LABEL: Record<string, string> = {
  temperature: "Temperatur",
  humidity: "Luftfeuchte",
  vpd: "VPD",
};

const RESOLUTION_LABEL: Record<Forecast["resolution"], string> = {
  pending: "offen",
  hit: "zutreffend",
  miss: "daneben",
  no_data: "nicht prüfbar",
};

function PrognosenReiter({ growId }: { growId: string | null }) {
  const { data: forecasts, loading } = usePolling<Forecast[] | null>(
    () => (growId ? api.forecasts(growId) : Promise.resolve(null)),
    60_000,
    growId,
  );
  const { data: qualities } = usePolling<ForecastQuality[] | null>(
    () => (growId ? api.forecastQuality(growId) : Promise.resolve(null)),
    60_000,
    growId,
  );

  if (loading && !forecasts) {
    return (
      <section className="card">
        <p className="empty">
          <T>Wird geladen …</T>
        </p>
      </section>
    );
  }
  return (
    <>
      <section className="card">
        <h2>
          <T>Wie gut sind die Prognosen?</T>
        </h2>
        {(qualities ?? []).length === 0 ? (
          <p className="empty">
            <T>Noch keine ausgewertete Prognose.</T>
          </p>
        ) : (
          <ul className="list">
            {(qualities ?? []).map((item) => (
              <li key={`${item.method_version}-${item.quantity}`}>
                <strong>{QUANTITY_LABEL[item.quantity] ?? item.quantity}</strong>{" "}
                {item.hit_rate === null
                  ? "—"
                  : `${Math.round(item.hit_rate * 100)} % zutreffend`}{" "}
                ({item.hits} <T>zutreffend</T>, {item.misses} <T>daneben</T>, {item.no_data}{" "}
                <T>nicht prüfbar</T>)
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className="card">
        <h2>
          <T>Prognosen</T>
        </h2>
        <p className="hint">
          <T>
            Eine Prognose sagt voraus, ob ein Wert das Zielband verlässt. Sie schaltet
            nichts und wird später daran gemessen, ob sie stimmte.
          </T>
        </p>
        {(forecasts ?? []).length === 0 ? (
          <p className="empty">
            <T>Noch keine Prognosen.</T>
          </p>
        ) : (
          <ul className="list">
            {(forecasts ?? []).map((item) => (
              <li key={item.id}>
                <strong>{QUANTITY_LABEL[item.quantity] ?? item.quantity}</strong>:{" "}
                {item.predicted_exit ? (
                  <T>Verlässt das Zielband</T>
                ) : (
                  <T>Bleibt im Zielband</T>
                )}{" "}
                — {dateTime(item.target_at)} ({item.predicted_value.toFixed(1)}{" "}
                {UNITS[item.quantity] === "Prozentpunkte"
                  ? "%"
                  : (UNITS[item.quantity] ?? "")}
                ) · <T>{RESOLUTION_LABEL[item.resolution]}</T>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
