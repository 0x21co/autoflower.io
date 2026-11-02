"use client";

import { useState } from "react";
import { api, type EdgeCameraSetup, type EdgeCameraStatus, type Grow } from "@/lib/api";
import { FormStatus, Karte, useSubmit } from "@/components/Form";
import { usePolling } from "@/lib/hooks";
import { dateTime } from "@/lib/format";
import { T, useSprache } from "@/lib/i18n";

/**
 * Einen Camera Edge Node einrichten (WP-218).
 *
 * **Vom Benutzer gemeldet, wörtlich: „kein Bock auf sone manuell".** Vorher waren das drei
 * API-Aufrufe von Hand und danach vier Werte, die auf dem Pi abgetippt werden mussten.
 *
 * Der Reiter macht daraus ein Formular und einen Textblock zum Kopieren. **Das Entscheidende
 * ist nicht die Ersparnis, sondern dass es keine halben Zustände mehr gibt:** ein Node ohne
 * Kamera, eine Kamera ohne Zuordnung oder ein fehlendes Token sind alle stumm — der Pi
 * bekommt 403 oder 404 und hört auf zu senden, ohne dass in der Oberfläche etwas fehlt
 * aussieht. Der Endpunkt dahinter legt darum alles in **einer** Transaktion an.
 *
 * **Die Adresse kommt von hier und nicht vom Server.** Das Backend sieht seinen
 * Containernamen und den Port dahinter; unter welchem Namen ein Gerät im Internet anklopft,
 * weiss nur der Browser, der gerade über genau diese Adresse verbunden ist.
 */
export function EdgeKamera({ grows }: { grows: Grow[] }) {
  const { t } = useSprache();
  const [nodeId, setNodeId] = useState("edge-zelt-01");
  const [nodeName, setNodeName] = useState("");
  const [cameraId, setCameraId] = useState("cam-canopy");
  const [cameraName, setCameraName] = useState("");
  const [growId, setGrowId] = useState("");
  const [ersetzen, setErsetzen] = useState(false);
  // **Der Takt und die Nachtruhe des Pi** (WP-227). Sie standen bisher nirgends: die Anlage
  // kennt das Nachtfenster, der Pi kennt es — und dieses Formular fuellte es nicht. Wer in
  // der Oberflaeche eine Nachtruhe einstellte, bekam sie am Edge Node nicht, und er nahm die
  // ganze Nacht auf, mit Licht aus.
  const [intervall, setIntervall] = useState("60");
  // **Der Takt der Zustandsmeldung, und die Frist der Anlage haengt daran** (WP-228). Fuenf
  // Minuten ist die Vorgabe der Edge-Runtime; wer sie hier aendert, muss sie auch dort
  // aendern — der Block sagt es darum mit.
  const [herzschlag, setHerzschlag] = useState("5");
  const [nachtruhe, setNachtruhe] = useState(false);
  const [nachtVon, setNachtVon] = useState("22:00");
  const [nachtBis, setNachtBis] = useState("06:00");
  const [ergebnis, setErgebnis] = useState<EdgeCameraSetup | null>(null);

  const { data: vorhandene, refresh } = usePolling(() => api.edgeCameras(), 30_000);

  /**
   * Die Adresse, unter der **der Pi** diese Anlage erreicht.
   *
   * `window.location.origin` und nicht der Hub-Port wie beim ESP32-Assistenten: ein Edge
   * Node spricht HTTPS über den Reverse Proxy, nicht Port 8000 im Containernetz.
   */
  const cloudUrl = typeof window === "undefined" ? "" : window.location.origin;

  const { submit, busy, error, done } = useSubmit(
    () =>
      api.setupEdgeCamera({
        node_id: nodeId.trim(),
        node_name: nodeName.trim() || null,
        camera_id: cameraId.trim(),
        camera_name: cameraName.trim() || null,
        grow_id: growId || null,
        replace_token: ersetzen,
        cloud_url: cloudUrl,
        interval_minutes: Number.parseInt(intervall, 10) || 60,
        heartbeat_interval_minutes: Number.parseInt(herzschlag, 10) || 5,
        night_skip_enabled: nachtruhe,
        // **Nur mitschicken, wenn die Nachtruhe an ist.** Ein Fenster ohne Ruhe waere ein
        // Wert, der irgendwann wirkt, ohne dass jemand ihn eingeschaltet hat.
        night_start: nachtruhe ? nachtVon : null,
        night_end: nachtruhe ? nachtBis : null,
      }),
    (antwort) => {
      setErgebnis(antwort);
      setErsetzen(false);
      refresh();
    },
    // **Nicht zuklappen** (WP-205, `form_klappe_check.py`): das Ergebnis ist der Zweck des
    // Formulars. Der Token steht genau einmal auf dem Bildschirm und ist danach nicht mehr
    // zu bekommen — eine Karte, die ihn beim Speichern wegklappt, wäre der Datenverlust,
    // den das Zuklappen sonst verhindert.
    null,
  );

  return (
    <>
      <Karte titel="Kamera-Knoten einrichten" startOffen>
        <p className="hint">
          <T>
            Für einen Raspberry Pi mit USB-Kamera. Legt Knoten und Kamera an, verbindet
            beide und erzeugt den Zugangsschlüssel — in einem Schritt, damit kein halb
            eingerichteter Zustand entstehen kann.
          </T>
        </p>

        <div className="form-grid">
          <label className="field">
            <span className="label">
              <T>Kennung des Knotens</T>
            </span>
            <input
              type="text"
              value={nodeId}
              onChange={(event) => setNodeId(event.target.value)}
              placeholder="edge-zelt-01"
            />
            <span className="hint">
              <T>
                Kleinbuchstaben, Ziffern und Bindestriche. Lässt sich später nicht ändern.
              </T>
            </span>
          </label>

          <label className="field">
            <span className="label">
              <T>Name des Knotens</T>
            </span>
            <input
              type="text"
              value={nodeName}
              onChange={(event) => setNodeName(event.target.value)}
              placeholder={t("Pi im Zelt")}
            />
          </label>

          <label className="field">
            <span className="label">
              <T>Kennung der Kamera</T>
            </span>
            <input
              type="text"
              value={cameraId}
              onChange={(event) => setCameraId(event.target.value)}
              placeholder="cam-canopy"
            />
          </label>

          <label className="field">
            <span className="label">
              <T>Name der Kamera</T>
            </span>
            <input
              type="text"
              value={cameraName}
              onChange={(event) => setCameraName(event.target.value)}
              placeholder={t("Kamera im Zelt")}
            />
          </label>

          <label className="field">
            <span className="label">
              <T>Grow</T>
            </span>
            <select value={growId} onChange={(event) => setGrowId(event.target.value)}>
              <option value="">{t("noch keiner")}</option>
              {grows.map((grow) => (
                <option key={grow.id} value={grow.id}>
                  #{grow.number} {grow.name}
                </option>
              ))}
            </select>
            <span className="hint">
              <T>
                Ohne Grow gehen keine Bilder verloren: der Knoten sammelt sie und liefert
                nach, sobald die Zuordnung steht.
              </T>
            </span>
          </label>
          <label className="field">
            <span className="label">
              <T>Aufnahme alle … Minuten</T>
            </span>
            <input
              value={intervall}
              onChange={(event) => setIntervall(event.target.value)}
              inputMode="numeric"
            />
            <span className="hint">
              <T>
                Den Takt bestimmt der Pi — die Anlage kann eine Kamera, die an einem anderen
                Rechner hängt, nicht auslösen. Diese Zahl geht in seine Konfiguration.
              </T>
            </span>
          </label>

          <label className="field">
            <span className="label">
              <T>Zustandsmeldung alle … Minuten</T>
            </span>
            <input
              value={herzschlag}
              onChange={(event) => setHerzschlag(event.target.value)}
              inputMode="numeric"
            />
            <span className="hint">
              <T>
                Daraus ergibt sich, wann die Anlage den Knoten als offline führt — zwei
                verpasste Meldungen plus eine Minute. Dieselbe Zahl muss auf dem Pi stehen.
              </T>
            </span>
          </label>

          <label className="field">
            <span className="label">
              <input
                type="checkbox"
                checked={nachtruhe}
                onChange={(event) => setNachtruhe(event.target.checked)}
              />{" "}
              <T>Nachts nicht aufnehmen</T>
            </span>
            {nachtruhe && (
              <>
                <span className="row">
                  <input
                    type="time"
                    value={nachtVon}
                    onChange={(event) => setNachtVon(event.target.value)}
                  />
                  <input
                    type="time"
                    value={nachtBis}
                    onChange={(event) => setNachtBis(event.target.value)}
                  />
                </span>
                <span className="hint">
                  <T>
                    Von … bis, in Ortszeit. Über Mitternacht ist erlaubt (22:00 bis 06:00).
                    Bei Licht aus entstehen sonst schwarze Bilder, die Platz und
                    Bildauswertung kosten.
                  </T>
                </span>
              </>
            )}
          </label>
        </div>

        <p className="hint">
          <T>Der Knoten wird auf diese Adresse zeigen:</T> <code>{cloudUrl}</code>
        </p>

        <label className="field">
          <span className="label">
            <input
              type="checkbox"
              checked={ersetzen}
              onChange={(event) => setErsetzen(event.target.checked)}
            />{" "}
            <T>Vorhandenen Zugangsschlüssel ersetzen</T>
          </span>
        </label>
        <p className="hint">
          <T>
            Nur ankreuzen, wenn der Knoten neu eingerichtet wird. Ein neuer Schlüssel macht
            den alten sofort ungültig — ein Pi, der gerade läuft, hört danach auf zu senden.
          </T>
        </p>

        <button type="button" className="primary" onClick={submit} disabled={busy}>
          {busy ? <T>Wird eingerichtet …</T> : <T>Einrichten</T>}
        </button>
        <FormStatus error={error} done={done} />
      </Karte>

      {ergebnis && <Ergebnis daten={ergebnis} />}

      <Karte titel="Eingerichtete Kamera-Knoten" startOffen>
        {vorhandene && vorhandene.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>
                  <T>Kamera</T>
                </th>
                <th>
                  <T>Knoten</T>
                </th>
                <th>
                  <T>Zustand</T>
                </th>
                <th>
                  <T>Wartende Bilder</T>
                </th>
              </tr>
            </thead>
            <tbody>
              {vorhandene.map((eintrag: EdgeCameraStatus) => (
                <tr key={eintrag.camera_id}>
                  <td>
                    {eintrag.camera_name} <code>{eintrag.camera_id}</code>
                  </td>
                  <td>
                    <code>{eintrag.node_id}</code>
                  </td>
                  <td>
                    {eintrag.last_seen_at ? (
                      <>
                        {t(eintrag.node_status ?? "")} · {dateTime(eintrag.last_seen_at)}
                      </>
                    ) : (
                      <T>hat sich noch nie gemeldet</T>
                    )}
                  </td>
                  <td>
                    {typeof eintrag.edge?.queued_images === "number" ? (
                      String(eintrag.edge.queued_images)
                    ) : (
                      <T>—</T>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="empty">
            <T>Noch kein Kamera-Knoten eingerichtet.</T>
          </p>
        )}
      </Karte>
    </>
  );
}

/**
 * Was nach dem Einrichten zu tun ist — in der Reihenfolge, in der man es tut.
 *
 * **Der Zugangsschlüssel steht hier zum einzigen Mal.** Er ist nicht gespeichert (in der
 * Datenbank liegt nur ein Hash, ADR-0008) und nicht noch einmal abrufbar. Der Satz steht
 * darum **über** dem Feld und nicht darunter: eine Warnung, die man erst nach dem
 * Weiterklicken liest, ist keine.
 */
function Ergebnis({ daten }: { daten: EdgeCameraSetup }) {
  return (
    <section className="card">
      <h2>
        <T>Fertig — jetzt auf den Pi übertragen</T>
      </h2>

      <p className="notice error">
        <T>
          Der Zugangsschlüssel steht nur hier und lässt sich nicht noch einmal anzeigen.
          Jetzt kopieren — wer ihn verliert, richtet den Knoten neu ein und macht den alten
          damit ungültig.
        </T>
      </p>

      <h3>
        <T>1. Zugangsschlüssel auf dem Pi ablegen</T>
      </h3>
      <pre className="small" style={{ whiteSpace: "pre-wrap" }}>
        {`sudo install -m 0600 -o motherplant-edge -g motherplant-edge /dev/stdin \\
  /etc/motherplant-camera-edge/node-token <<'EOF'
${daten.token}
EOF`}
      </pre>

      <h3>
        <T>2. In die Konfiguration eintragen</T>
      </h3>
      <p className="hint">
        <T>
          Nach /etc/motherplant-camera-edge/config.yaml übernehmen. Die Gerätekennung der
          Kamera zeigt motherplant-camera-edge --cameras.
        </T>
      </p>
      <pre className="small" style={{ whiteSpace: "pre-wrap" }}>
        {daten.config_yaml}
      </pre>

      <h3>
        <T>3. Prüfen und starten</T>
      </h3>
      <pre className="small" style={{ whiteSpace: "pre-wrap" }}>
        {`sudo -u motherplant-edge /opt/motherplant-camera-edge/venv/bin/motherplant-camera-edge --once
sudo systemctl start motherplant-camera-edge`}
      </pre>
      <p className="hint">
        <T>
          Läuft der erste Aufruf durch, steht das Bild in der Zeitleiste. Erst dann den
          Dienst dauerhaft starten.
        </T>
      </p>
    </section>
  );
}
