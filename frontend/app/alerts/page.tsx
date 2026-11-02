"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { GrowPicker, useSelectedGrow } from "@/components/GrowPicker";
import { Tabs } from "@/components/Tabs";
import { useLiveData } from "@/lib/hooks";
import { LiveBadge } from "@/components/Live";
import { dateTime, duration } from "@/lib/format";
import { T } from "@/lib/i18n";

/**
 * Inhalt ohne Kopfzeile — früher zusätzlich als Reiter in `/analyse` eingebettet
 * (WP-109), das seit WP-314 auf diese Seite umleitet, statt einen eigenen Reiter
 * daneben zu zeigen. Der Grow kommt von aussen, für den Fall, dass diese Komponente
 * doch wieder irgendwo eingebettet wird.
 */
/**
 * Aus `failed: HTTPStatusError: Server error '502 Bad Gateway' for url …` wird
 * `HTTPStatusError: Server error '502 Bad Gateway' for url …` (WP-132).
 *
 * **Nur das Praefix faellt weg, sonst nichts.** Die Versuchung waere, den Fehlertyp
 * gleich mit zu verstecken und etwas Freundliches hinzuschreiben — aber wer eine
 * Zustellung repariert, braucht genau diese Zeichenkette, und die Anlage hat keinen
 * anderen Ort, an dem sie steht. Der Text ist bereits bereinigt (`redact_text`): bei
 * einem Webhook ist der Pfad das Geheimnis, und er steht nicht darin.
 */
function zustellfehler(outcome: string): string {
  const rest = outcome.replace(/^failed:\s*/, "").trim();
  return rest.length > 0 ? rest : "Grund nicht überliefert";
}

function AlertsContent({ growId }: { growId: string | null }) {
  const [withHistory, setWithHistory] = useState(false);
  const [suche, setSuche] = useState("");
  // Alerts sind der Fall, in dem Latenz wirklich zaehlt: eine kritische Meldung soll
  // nicht bis zur naechsten Abfrage warten.
  const { data, error, live, lastEventAt } = useLiveData(
    () => (growId ? api.alerts(growId, !withHistory) : Promise.resolve(null)),
    growId,
    { fastMs: 8_000, slowMs: 30_000, pollKey: `${growId}-${withHistory}` },
  );

  // **Nur im Verlauf.** In "Offen" ist die Liste ohnehin kurz; die Suche zahlt sich erst
  // aus, sobald Wochen oder Monate an beendeten Alarmen zusammenkommen.
  const suchbegriff = suche.trim().toLowerCase();
  const gefiltert =
    data && withHistory && suchbegriff.length > 0
      ? data.filter(
          (alert) =>
            alert.message.toLowerCase().includes(suchbegriff) ||
            alert.code.toLowerCase().includes(suchbegriff),
        )
      : data;

  return (
    <>
      <div className="small muted" style={{ display: "flex", justifyContent: "flex-end" }}>
        <LiveBadge status={live} lastEventAt={lastEventAt} />
      </div>

      <Tabs
        bereiche={[
          {
            key: "offen",
            label: "Offen",
            badge: withHistory ? null : (data?.length ?? null),
          },
          { key: "historie", label: "Mit Verlauf" },
        ]}
        aktiv={withHistory ? "historie" : "offen"}
        onWaehle={(naechster) => setWithHistory(naechster === "historie")}
        label="Bereiche der Alarme"
      />

      {/* `wide`, weil der Inhalt die Breite traegt (WP-076). */}
      <div className="page-col wide">
        {error && <p className="notice">{error}</p>}
        {withHistory && data && data.length > 0 && (
          <input
            type="search"
            className="small"
            style={{ marginBottom: 10, maxWidth: 320 }}
            placeholder="Suche nach Meldung oder Alarmtyp …"
            value={suche}
            onChange={(event) => setSuche(event.target.value)}
          />
        )}
        {!data ? (
          <p className="empty">
            <T>Wird geladen …</T>
          </p>
        ) : data.length === 0 ? (
          <p className="empty">
            {withHistory ? <T>Noch kein Alarm aufgetreten.</T> : <T>Kein offener Alarm.</T>}
          </p>
        ) : gefiltert && gefiltert.length === 0 ? (
          <p className="empty">
            <T>Kein Alarm passt zur Suche.</T>
          </p>
        ) : (
          <div className="card">
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th style={{ width: 84 }}>
                      <T>Dringlichkeit</T>
                    </th>
                    <th>
                      <T>Meldung</T>
                    </th>
                    <th className="num">
                      <T>Dauer</T>
                    </th>
                    <th>
                      <T>Seit</T>
                    </th>
                    <th>
                      <T>Zustellung</T>
                    </th>
                    <th style={{ width: 84 }} />
                  </tr>
                </thead>
                <tbody>
                  {(gefiltert ?? data).map((alert) => (
                    <tr key={alert.id} style={{ opacity: alert.resolved_at ? 0.55 : 1 }}>
                      <td>
                        <span className={`tag ${alert.severity}`}>{alert.severity}</span>
                      </td>
                      <td>
                        {alert.message}
                        <div className="small muted">{alert.code}</div>
                      </td>
                      <td className="num small">{duration(alert.duration_s)}</td>
                      <td className="small muted">{dateTime(alert.raised_at)}</td>
                      <td className="small muted">
                        {Object.entries(alert.notified_channels).map(
                          ([channel, outcome]) => (
                            <div key={channel}>
                              {channel}
                              {/* **Den Grund mitzeigen, nicht nur das Scheitern**
                                  (WP-132). Vorher stand hier „— nicht zugestellt", und
                                  der gespeicherte Text `failed: <Typ>: <Meldung>` wurde
                                  weggeworfen. Damit blieb dem Benutzer die Frage „wieso?",
                                  obwohl die Anlage die Antwort seit dem Fehlschlag in der
                                  Datenbank hat. Der Text ist bereits von `redact_text`
                                  bereinigt (alerts/engine.py) — ein Webhook-Pfad ist das
                                  Geheimnis und steht nicht darin. */}
                              {outcome.startsWith("failed") && (
                                <span style={{ color: "var(--crit)" }}>
                                  {" "}
                                  <T>— nicht zugestellt:</T> {zustellfehler(outcome)}
                                </span>
                              )}
                            </div>
                          ),
                        )}
                      </td>
                      <td className="small muted">
                        {alert.resolved_at ? <T>beendet</T> : <T>offen</T>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        <p className="small muted" style={{ marginTop: 14 }}>
          <T>
            Ein Alarm bleibt aktiv, bis die Anlage erkennt, dass die Ursache nicht mehr
            besteht.
          </T>
        </p>
      </div>
    </>
  );
}

/**
 * `/alerts` bleibt eigenstaendig erreichbar (WP-109) — derselbe Praezedenzfall wie bei
 * AI-Modus und Firmware: wer die Adresse direkt verlinkt hat, verliert nichts.
 */
export default function AlertsPage() {
  const { grows, selected, select } = useSelectedGrow();
  return (
    <>
      <div className="growhead">
        <span>
          <T>Alarme</T>
        </span>
        <span className="spacer" />
        <GrowPicker grows={grows} selected={selected} onSelect={select} />
      </div>
      <AlertsContent growId={selected} />
    </>
  );
}
