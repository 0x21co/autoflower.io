"use client";

import Link from "@/components/CompanionLink";

import { useState } from "react";
import { GrowPicker, useSelectedGrow } from "@/components/GrowPicker";
import { Select } from "@/components/Form";
import { Tabs, useBereich, type BereichDef } from "@/components/Tabs";
import { api, type AiModeReport, type DeviceRole, type TargetBand } from "@/lib/api";
import {
  associateNote,
  groupRules,
  priorityLabel,
  relevantCapabilityGaps,
  toDisplayRule,
} from "@/lib/ai-mode-ui";
import { ALL_ROLES, roleLabel } from "@/lib/device-roles";
import { label as quantityLabel } from "@/lib/format";
import { usePolling } from "@/lib/hooks";
import { T } from "@/lib/i18n";

/**
 * Klima-Automatik: was sie gerade tut, ob sie starten kann, und wie man sie schaltet.
 *
 * Redesign WP-376b nach `docs/product/REGELBETRIEB_UX_KONZEPT.md` — die tragende
 * Entscheidung dahinter steht weiterhin in
 * `https://github.com/0x21co/autoflower.io/blob/main/docs/design/AI-MODUS-PHASEN.md`
 * §2: die Automatik erzeugt **Regeln, keine Schaltbefehle**. Neu gegenüber der
 * Vorgängerversion: der neue Name, eine Zustandskachel mit genau einer Hauptaktion
 * statt einer gemischten `<dl>`, keine generische Bereitschafts-Kachel mehr im
 * Erfolgsfall, verständliche Steuerungsaufgaben statt roher Regelnamen, und die
 * Phasenvorlage ist nach `/setup` (Grow einrichten) umgezogen.
 */

type ModusBereich = "uebersicht" | "aufgaben" | "erweitert";

const BEREICHE: readonly BereichDef<ModusBereich>[] = [
  { key: "uebersicht", label: "Übersicht" },
  { key: "aufgaben", label: "Steuerungsaufgaben" },
  { key: "erweitert", label: "Erweitert" },
];

const EINHEITEN: Record<string, string> = {
  temperature: "°C",
  temperature_night: "°C",
  humidity: "%",
  vpd: "kPa",
  ppfd: "µmol/m²s",
  co2: "ppm",
  ec: "mS/cm",
  ph: "",
};

const NAMEN: Record<string, string> = {
  temperature: "Temperatur (Tag)",
  temperature_night: "Temperatur (Nacht)",
  humidity: "Luftfeuchte",
  vpd: "VPD",
  ppfd: "Lichtstärke",
  co2: "CO₂",
  ec: "Nährstoffe (EC)",
  ph: "pH",
};

function band(werte: TargetBand, einheit: string): string {
  const zahl = (value: number | undefined) =>
    value === undefined ? "–" : value.toLocaleString("de-DE", { maximumFractionDigits: 2 });
  const spanne = `${zahl(werte.min)} – ${zahl(werte.max)}`;
  return werte.target === undefined
    ? `${spanne} ${einheit}`.trim()
    : `${zahl(werte.target)} ${einheit} (${spanne})`.trim();
}

/**
 * Grobe Zuordnung einer Geräterolle zu der Messgrösse, die ein Synthesehinweis mit
 * Geräte-Präfix wahrscheinlich meint (Konzept Abschnitt 5) — für Abluft/Zuluft bleibt es
 * mehrdeutig (beide Richtungen möglich), dort assoziiert die Oberfläche bewusst nicht,
 * statt zu raten.
 */
function deviceQuantityGuess(role: DeviceRole | null): string | null {
  if (role === "heater" || role === "cooler") return "temperature";
  if (role === "humidifier" || role === "dehumidifier") return "humidity";
  return null;
}

export default function AiModusPage() {
  const [bereich, merkeBereich] = useBereich<ModusBereich>(
    "motherplant.aimodus.bereich",
    "uebersicht",
  );
  const { grows, selected, select, error: growError } = useSelectedGrow();

  const { data, error, loading, refresh } = usePolling(
    () => (selected ? api.aiMode(selected) : Promise.resolve(null)),
    30_000,
    selected,
  );
  const { data: preflight, refresh: refreshPreflight } = usePolling(
    () => (selected ? api.aiModePreflight(selected) : Promise.resolve(null)),
    60_000,
    selected,
  );
  const { data: usage, refresh: refreshUsage } = usePolling(
    () => (selected ? api.aiModeTargetUsage(selected) : Promise.resolve(null)),
    60_000,
    selected,
  );
  const { data: devices, refresh: refreshDevices } = usePolling(
    () => (selected ? api.devices({ growId: selected }) : Promise.resolve(null)),
    60_000,
    selected,
  );

  const [modeBusy, setModeBusy] = useState(false);
  const [modeResult, setModeResult] = useState<AiModeReport | null>(null);
  const [modeFehler, setModeFehler] = useState<string | null>(null);

  const [rebuildBusy, setRebuildBusy] = useState(false);
  const [rebuildResult, setRebuildResult] = useState<AiModeReport | null>(null);
  const [rebuildFehler, setRebuildFehler] = useState<string | null>(null);

  const [deviceBusy, setDeviceBusy] = useState<string | null>(null);
  const [deviceFehler, setDeviceFehler] = useState<string | null>(null);

  /** "So lassen" (Konzept 4.3) — nur für diese Seitenansicht, kein gespeichertes
   * Akzeptanzmodell (WP-376a hat keins gebaut). Kommt nach einem Neuladen zurück. */
  const [verworfeneLuecken, setVerworfeneLuecken] = useState<Set<string>>(new Set());

  const refreshAlles = () => {
    refresh();
    refreshPreflight();
    refreshUsage();
    refreshDevices();
  };

  const schalteModus = (enabled: boolean) => {
    if (!selected) return;
    setModeBusy(true);
    setModeFehler(null);
    setModeResult(null);
    void api
      .setAiMode(selected, enabled)
      .then((ergebnis) => {
        setModeResult(ergebnis);
        refreshAlles();
      })
      .catch((problem: unknown) =>
        setModeFehler(problem instanceof Error ? problem.message : "Aktion fehlgeschlagen"),
      )
      .finally(() => setModeBusy(false));
  };

  const baueNeu = () => {
    if (!selected) return;
    setRebuildBusy(true);
    setRebuildFehler(null);
    setRebuildResult(null);
    void api
      .rebuildAiMode(selected)
      .then((ergebnis) => {
        setRebuildResult(ergebnis);
        refreshAlles();
      })
      .catch((problem: unknown) =>
        setRebuildFehler(
          problem instanceof Error ? problem.message : "Aktion fehlgeschlagen",
        ),
      )
      .finally(() => setRebuildBusy(false));
  };

  const weiseRolleZu = (deviceId: string, role: string) => {
    setDeviceBusy(deviceId);
    setDeviceFehler(null);
    void api
      .updateDevice(deviceId, { role: role === "" ? null : role })
      .then(() => refreshDevices())
      .catch((problem: unknown) =>
        setDeviceFehler(
          problem instanceof Error ? problem.message : "Konnte nicht speichern",
        ),
      )
      .finally(() => setDeviceBusy(null));
  };

  const nichtVerwenden = (deviceId: string) => {
    setDeviceBusy(deviceId);
    setDeviceFehler(null);
    void api
      .updateDevice(deviceId, { excluded_from_automation: true })
      .then(() => refreshDevices())
      .catch((problem: unknown) =>
        setDeviceFehler(
          problem instanceof Error ? problem.message : "Konnte nicht speichern",
        ),
      )
      .finally(() => setDeviceBusy(null));
  };

  if (growError)
    return (
      <p className="notice error">
        <T>Grows konnten nicht geladen werden:</T> {growError}
      </p>
    );

  const zielwerte = Object.entries(data?.targets ?? {});
  const usageByQuantity = new Map((usage ?? []).map((row) => [row.quantity, row]));
  const roleOf = (deviceId: string): DeviceRole | null =>
    devices?.find((device) => device.id === deviceId)?.role ?? null;
  const nameOf = (deviceId: string): string | null =>
    devices?.find((device) => device.id === deviceId)?.name ?? null;

  const notesByQuantity = new Map<string, string[]>();
  const restNotes: string[] = [];
  for (const note of data?.notes ?? []) {
    const quantity = associateNote(note, (deviceId) =>
      deviceQuantityGuess(roleOf(deviceId)),
    );
    if (quantity && zielwerte.some(([groesse]) => groesse === quantity)) {
      notesByQuantity.set(quantity, [...(notesByQuantity.get(quantity) ?? []), note]);
    } else {
      restNotes.push(note);
    }
  }

  const unzugeordnet = (devices ?? []).filter(
    (device) => device.role === null && !device.excluded_from_automation,
  );

  const luecken = usage
    ? relevantCapabilityGaps(usage).filter((row) => !verworfeneLuecken.has(row.quantity))
    : [];

  const brauchtVorlage =
    data !== null && data !== undefined && (data.phase === null || zielwerte.length === 0);

  // Zustand der Zustandskachel (Konzept Abschnitt 3).
  const zustand: "blockiert" | "aus" | "vorbereitet" | "aktiv" | "laedt" =
    !data || !selected
      ? "laedt"
      : !data.enabled && preflight && !preflight.ok
        ? "blockiert"
        : !data.enabled
          ? "aus"
          : data.dry_run
            ? "vorbereitet"
            : "aktiv";

  return (
    <>
      <div className="growhead">
        <span className="number">
          <T>Klima-Automatik</T>
        </span>
        <GrowPicker grows={grows} selected={selected} onSelect={select} />
      </div>
      <p className="small muted" style={{ marginTop: -8 }}>
        <T>
          AutoFlower hält Temperatur, Luftfeuchte und Licht nach den Zielwerten deiner
          aktuellen Wachstumsphase.
        </T>
      </p>

      {error && (
        <p className="notice error">
          <T>Status konnte nicht geladen werden:</T> {error}
        </p>
      )}

      <Tabs
        bereiche={BEREICHE}
        aktiv={bereich}
        onWaehle={merkeBereich}
        label="Bereiche der Klima-Automatik"
      />

      <div className="page-col">
        {bereich === "uebersicht" && (
          <>
            {loading && !data ? (
              <p className="empty">
                <T>Wird geladen …</T>
              </p>
            ) : !data ? (
              <p className="empty">
                <T>Wähle einen Grow aus.</T>
              </p>
            ) : (
              <>
                {zielwerte.length > 0 && (
                  <section className="card">
                    <h2>
                      <T>Zielwerte für heute</T>
                    </h2>
                    <p>
                      <T>
                        Die Zielwerte passen sich schrittweise an den aktuellen Tag der
                        Wachstumsphase an.
                      </T>
                    </p>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Messgröße</th>
                            <th>
                              <T>Zielwert (Bereich)</T>
                            </th>
                            <th>
                              <T>Was AutoFlower damit macht</T>
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {zielwerte.map(([groesse, werte]) => {
                            const zeile = usageByQuantity.get(groesse);
                            const notizen = notesByQuantity.get(groesse) ?? [];
                            return (
                              <tr key={groesse}>
                                <td>{NAMEN[groesse] ?? quantityLabel(groesse)}</td>
                                <td>{band(werte, EINHEITEN[groesse] ?? "")}</td>
                                <td className="muted">
                                  {zeile?.explanation ?? "—"}
                                  {notizen.length > 0 && (
                                    <details>
                                      <summary className="small">
                                        <T>Wie wurde dieses Ziel berechnet?</T>
                                      </summary>
                                      <ul>
                                        {notizen.map((notiz) => (
                                          <li key={notiz} className="small">
                                            {notiz}
                                          </li>
                                        ))}
                                      </ul>
                                    </details>
                                  )}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </section>
                )}

                <section className="card">
                  <h2>
                    <T>Klima-Automatik</T>
                  </h2>

                  {zustand === "blockiert" && preflight && (
                    <>
                      <p className="notice error">
                        <T>Klima-Automatik kann noch nicht starten.</T>
                      </p>
                      <ul>
                        {preflight.phase === null && (
                          <li>
                            <T>Keine laufende Wachstumsphase.</T>{" "}
                            <Link href="/setup?bereich=grow">
                              <T>Phase starten</T>
                            </Link>
                          </li>
                        )}
                        {preflight.missing_roles.length > 0 && (
                          <li>
                            <T>Gerät zuweisen für:</T>{" "}
                            {preflight.missing_roles
                              .map((role) => roleLabel(role as DeviceRole))
                              .join(", ")}{" "}
                            <Link href="/devices">
                              <T>Schaltbare Geräte</T>
                            </Link>
                          </li>
                        )}
                        {preflight.missing_sensor_types.length > 0 && (
                          <li>
                            <T>Sensor einrichten für</T>{" "}
                            {preflight.missing_sensor_types
                              .map((quantity) => quantityLabel(quantity))
                              .join(", ")}{" "}
                            <Link href="/setup?bereich=hardware">
                              <T>Sensoren & Kameras</T>
                            </Link>
                          </li>
                        )}
                        {preflight.safety_missing && (
                          <li>
                            <T>Sicherheitsgrenzen festlegen.</T>{" "}
                            <Link href="/setup?bereich=safety">
                              <T>Jetzt festlegen</T>
                            </Link>
                          </li>
                        )}
                      </ul>
                    </>
                  )}

                  {zustand === "aus" && (
                    <>
                      <p>
                        <T>
                          AutoFlower überwacht diesen Grow, steuert Temperatur, Luftfeuchte
                          und Licht aber nicht automatisch.
                        </T>
                      </p>
                      <div className="actions">
                        <button
                          className="primary"
                          disabled={modeBusy}
                          onClick={() => schalteModus(true)}
                        >
                          {modeBusy ? "Arbeite …" : "Automatik einschalten"}
                        </button>
                      </div>
                    </>
                  )}

                  {zustand === "vorbereitet" && (
                    <>
                      <p>
                        <T>
                          AutoFlower hat Steuerungsaufgaben vorbereitet. Auf deiner
                          aktuellen Automatikstufe steuern sie noch keine Geräte.
                        </T>
                      </p>
                      <div className="actions">
                        <Link className="primary" href="/setup?bereich=safety">
                          <T>Automatikstufe ansehen</T>
                        </Link>
                        <button onClick={() => merkeBereich("aufgaben")}>
                          <T>Vorbereitete Steuerung ansehen</T>
                        </button>
                        <button disabled={modeBusy} onClick={() => schalteModus(false)}>
                          {modeBusy ? "Arbeite …" : "Automatik ausschalten"}
                        </button>
                      </div>
                    </>
                  )}

                  {zustand === "aktiv" && (
                    <>
                      <p>
                        <T>AutoFlower steuert diesen Grow nach den Zielwerten der Phase</T>{" "}
                        <strong>{data.phase}</strong>
                        {data.phase_day !== null && (
                          <>
                            , <T>Tag</T> {data.phase_day}
                          </>
                        )}
                        .
                      </p>
                      <div className="actions">
                        <button
                          className="primary"
                          disabled={modeBusy}
                          onClick={() => schalteModus(false)}
                        >
                          {modeBusy ? "Arbeite …" : "Automatik ausschalten"}
                        </button>
                        <button onClick={() => merkeBereich("aufgaben")}>
                          <T>Was wird gesteuert?</T>
                        </button>
                      </div>
                    </>
                  )}

                  {(zustand === "aktiv" || zustand === "vorbereitet") && (
                    <p className="small muted">
                      <T>
                        Wenn du die Klima-Automatik ausschaltest, behalten die Geräte ihren
                        aktuellen Zustand. Sie werden nicht automatisch zurückgestellt.
                      </T>
                    </p>
                  )}

                  {modeFehler && <p className="notice error">{modeFehler}</p>}
                  {modeResult && (
                    <p className={`notice ${modeResult.ok ? "ok" : "error"}`}>
                      {modeResult.ok ? modeResult.summary : modeResult.problems.join(" · ")}
                    </p>
                  )}

                  {data.advance_due && data.advance_hint && (
                    <p className="notice">{data.advance_hint}</p>
                  )}
                </section>

                {zustand !== "blockiert" && luecken.length > 0 && (
                  <section className="card">
                    <h2>
                      <T>Einrichtung abschließen</T>
                    </h2>
                    {luecken.map((luecke) => (
                      <div key={luecke.quantity} className="notice">
                        <p>{usageByQuantity.get(luecke.quantity)?.explanation}</p>
                        <p className="small muted">
                          <T>
                            Das ist für deinen aktuellen Zielbereich möglicherweise
                            relevant.
                          </T>
                        </p>
                        <div className="actions">
                          <Link href="/devices">
                            <T>Gerät zuweisen</T>
                          </Link>
                          <button
                            onClick={() =>
                              setVerworfeneLuecken(
                                (bisher) => new Set([...bisher, luecke.quantity]),
                              )
                            }
                          >
                            <T>So lassen</T>
                          </button>
                        </div>
                        <p className="small muted">
                          <T>
                            „So lassen“ merkt sich das nur für diese Ansicht — nach einem
                            Neuladen erscheint der Hinweis wieder.
                          </T>
                        </p>
                      </div>
                    ))}
                  </section>
                )}

                <section className="card">
                  <h2>
                    <T>Diese Geräte nutzt die Klima-Automatik nicht</T>
                  </h2>
                  {deviceFehler && <p className="notice error">{deviceFehler}</p>}
                  {unzugeordnet.length === 0 ? (
                    <p className="empty">
                      <T>
                        Jedes eingerichtete Gerät hat eine Rolle oder ist bewusst
                        ausgeschlossen.
                      </T>
                    </p>
                  ) : (
                    <ul className="unstyled">
                      {unzugeordnet.map((device) => (
                        <li key={device.id} style={{ marginBottom: 12 }}>
                          <p style={{ marginBottom: 4 }}>
                            <strong>{device.name}</strong> ·{" "}
                            <span className="small muted">
                              {device.type} · {device.id}
                            </span>
                          </p>
                          <div className="actions">
                            <Select
                              value=""
                              onChange={(role) => weiseRolleZu(device.id, role)}
                              options={[
                                { value: "", label: "Rolle wählen …" },
                                ...ALL_ROLES.map((role) => ({
                                  value: role,
                                  label: roleLabel(role),
                                })),
                              ]}
                            />
                            <button
                              disabled={deviceBusy === device.id}
                              onClick={() => nichtVerwenden(device.id)}
                            >
                              <T>Nicht verwenden</T>
                            </button>
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                {brauchtVorlage && (
                  <p className="notice">
                    <T>
                      Für diesen Grow läuft keine Wachstumsphase oder es fehlen Zielwerte.
                    </T>{" "}
                    <Link href="/setup?bereich=grow">
                      <T>Phasenvorlage übernehmen</T>
                    </Link>
                  </p>
                )}
              </>
            )}
          </>
        )}

        {bereich === "aufgaben" && (
          <section className="card">
            <h2>
              <T>Steuerungsaufgaben</T>
            </h2>
            <p>
              <T>
                Verständlich gruppiert. Ein Klick zeigt Schwellen, Priorität und Quelle.
              </T>
            </p>
            {data && data.rules.length > 0 ? (
              groupRules(data.rules, (rule) => toDisplayRule(rule, roleOf, nameOf)).map(
                (gruppe) => (
                  <div key={gruppe.key} style={{ marginBottom: 16 }}>
                    <h3>
                      {gruppe.label}{" "}
                      <span className={`small ${gruppe.anyActive ? "" : "muted"}`}>
                        {gruppe.anyActive ? "· aktiv" : "· deaktiviert"}
                      </span>
                    </h3>
                    <ul className="unstyled">
                      {gruppe.rules.map((eintrag) => (
                        <li key={eintrag.rule.name}>
                          <details>
                            <summary>
                              {eintrag.displayName}
                              {!eintrag.rule.enabled && (
                                <span className="muted small"> (deaktiviert)</span>
                              )}
                            </summary>
                            <dl className="kv">
                              <div>
                                <dt>
                                  <T>Technischer Name</T>
                                </dt>
                                <dd>
                                  <code>{eintrag.rule.name}</code>
                                </dd>
                              </div>
                              <div>
                                <dt>
                                  <T>Quelle der Grenzwerte</T>
                                </dt>
                                <dd>{eintrag.rule.description ?? "—"}</dd>
                              </div>
                              <div>
                                <dt>
                                  <T>Priorität</T>
                                </dt>
                                <dd>
                                  <T>{priorityLabel(eintrag.rule.priority)}</T>
                                </dd>
                              </div>
                              <div>
                                <dt>
                                  <T>Zuletzt ausgelöst</T>
                                </dt>
                                <dd>
                                  {eintrag.rule.last_triggered_at
                                    ? new Date(
                                        eintrag.rule.last_triggered_at,
                                      ).toLocaleString("de-DE")
                                    : "noch nie"}
                                </dd>
                              </div>
                            </dl>
                          </details>
                        </li>
                      ))}
                    </ul>
                  </div>
                ),
              )
            ) : (
              <p className="empty">
                <T>
                  Aktuell sind keine Steuerungsaufgaben vorhanden. Die Klima-Automatik ist
                  ausgeschaltet oder es läuft noch keine Wachstumsphase.
                </T>
              </p>
            )}
            <p className="small muted">
              <T>Alle Regeln findest du mit weiteren Details auch unter</T>{" "}
              <Link href="/automations">Automation</Link>.
            </p>
          </section>
        )}

        {bereich === "erweitert" && (
          <>
            <section className="card">
              <h2>
                <T>Regelsatz neu aufbauen</T>
              </h2>
              <p>
                <T>
                  Baut den Regelsatz aus Phase, Zielwerten und Geräten neu — z. B. nach
                  einer Rollenänderung. Vorhandene, unveränderte Regeln bleiben erhalten
                  (WP-376a: ein zweiter Aufruf mit gleichem Zustand erzeugt keine doppelten
                  Regeln).
                </T>
              </p>
              <div className="actions">
                <button
                  disabled={!selected || rebuildBusy || !data?.enabled}
                  onClick={baueNeu}
                >
                  {rebuildBusy ? "Arbeite …" : "Regeln neu erstellen"}
                </button>
              </div>
              {rebuildFehler && <p className="notice error">{rebuildFehler}</p>}
              {rebuildResult && (
                <p className={`notice ${rebuildResult.ok ? "ok" : "error"}`}>
                  {rebuildResult.ok
                    ? rebuildResult.summary
                    : rebuildResult.problems.join(" · ")}
                </p>
              )}
              {rebuildResult?.ok && rebuildResult.warnings.length > 0 && (
                <ul className="notice">
                  {rebuildResult.warnings.map((warnung) => (
                    <li key={warnung}>{warnung}</li>
                  ))}
                </ul>
              )}
            </section>

            {restNotes.length > 0 && (
              <section className="card">
                <h2>
                  <T>Technische Details</T>
                </h2>
                <ul>
                  {restNotes.map((notiz) => (
                    <li key={notiz} className="small muted">
                      {notiz}
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </>
        )}
      </div>
    </>
  );
}
