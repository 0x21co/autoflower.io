"use client";

import Link from "@/components/CompanionLink";
import { useRef, useState } from "react";
import { api, type FirmwareRelease, type Grow, type Node as NodeInfo } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { usePersistentState, usePolling } from "@/lib/hooks";
import { Tabs, useBereich, type BereichDef } from "@/components/Tabs";
import { NodeAssistent } from "./NodeAssistent";
import { EdgeKamera } from "./EdgeKamera";

import { T } from "@/lib/i18n";
function formatSize(bytes: number): string {
  return `${(bytes / 1024).toFixed(0)} KB`;
}

type KnotenBereich = "uebersicht" | "hinzufuegen" | "kamera-knoten" | "firmware";

/**
 * Bereiche der Knoten-Seite (WP-077, WP-166c, **neu geordnet in WP-200**).
 *
 * **Vorher waren es vier Reiter auf einer Seite namens „Firmware", und daneben gab es
 * einen zweiten Einstieg unter „Sensoren & Kameras".** Dieselbe Aufgabe, zwei Orte, zwei
 * Verben („einrichten“ und „anschliessen“) — und in einer Cloud-Instanz war der lokale
 * Weg trotzdem sichtbar, obwohl der Server keinen USB-Anschluss hat. Ein Weg, der nie ein
 * Board findet, sieht aus wie ein Fehler der Anlage.
 *
 * Jetzt: **ein Ort, drei Reiter, und der Weg zum Ziel wird nicht vom Benutzer gewählt.**
 *
 * * `uebersicht` ist die Vorgabe — wer hierherkommt, will meistens nachsehen, nicht
 *   einrichten.
 * * `hinzufuegen` entscheidet **selbst**, ob am Hub per Kabel oder im Browser
 *   eingerichtet wird. „USB“ und „Web Serial“ sind Transportwege und keine Frage, die
 *   ein Kunde beantworten können muss.
 * * `firmware` trägt beides, was vorher zwei Reiter waren: Version hinzufügen und die
 *   Liste. Es ist **eine** Aufgabe — Versionen verwalten —, und sie ist selten.
 */
const KNOTEN_BEREICHE: readonly BereichDef<KnotenBereich>[] = [
  { key: "uebersicht", label: "Übersicht" },
  { key: "hinzufuegen", label: "Neuen Knoten hinzufügen" },
  // **Ein eigener Reiter und kein Zweig im Assistenten** (WP-218). „Hinzufügen" richtet
  // ein ESP32-Board ein — über Kabel oder Web Serial, mit Firmware, WLAN und Bestückung.
  // Ein Raspberry Pi hat davon nichts: er bringt sein Betriebssystem mit, wird per SSH
  // installiert und braucht nur drei Angaben. Beides in einen Ablauf zu zwingen hiesse,
  // dem Benutzer zuerst eine Frage nach der Bauart zu stellen — und genau das wollte
  // WP-200 loswerden.
  { key: "kamera-knoten", label: "Kamera-Knoten (Raspberry Pi)" },
  { key: "firmware", label: "Firmware-Versionen" },
];

function KnotenContent() {
  const [bereich, merkeBereich] = useBereich<KnotenBereich>(
    "motherplant.knoten.bereich",
    "uebersicht",
  );
  /**
   * **Welcher Einrichtungsweg gilt hier** (WP-200).
   *
   * `public_instance` heisst: die Anlage läuft im Rechenzentrum (ADR-0025). Dort hat das
   * Backend keinen USB-Anschluss, und der Weg über den Hub kann grundsätzlich kein Board
   * finden. Die Unterscheidung gehört darum hierher und nicht in die Hände des Kunden.
   */
  const { data: health } = usePolling(() => api.health(), 0);
  const imBrowser = health?.public_instance === true;
  const {
    data: nodes,
    error: nodesError,
    loading: nodesLoading,
    refresh: refreshNodes,
  } = usePolling(() => api.nodes(), 15_000);
  const {
    data: releases,
    error: releasesError,
    loading: releasesLoading,
    refresh: refreshReleases,
  } = usePolling(() => api.firmwareReleases(), 15_000);
  const { data: grows } = usePolling(() => api.grows(), 300_000);

  const [target, setTarget] = useState("esp32");
  const [version, setVersion] = useState("");
  const [notes, setNotes] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  /**
   * Adresse des Hubs, wie ein **Node** sie erreicht.
   *
   * Gemerkt, weil sie sich nicht ändert und niemand sie bei jedem Rollout neu tippen
   * soll. Vorgeschlagen wird die Adresse, unter der gerade diese Seite läuft, mit dem
   * Backend-Port — das stimmt in der Standard-Installation, ist aber eine Vermutung:
   * hinter einem Reverse Proxy oder bei getrennten Hosts sieht ein Node etwas anderes.
   * Darum überschreibbar.
   */
  const [hubUrl, setHubUrl] = usePersistentState<string>("motherplant.hub-url", "");
  //
  // **Hinter einem Proxy ist die Adresse die dieser Seite — ohne Port** (WP-224). Der
  // Vorschlag lautete immer `…:8000`, und auf einer Cloud-Instanz ist das die Adresse, die
  // es von aussen **nicht** gibt: 8000 hoert nur im Docker-Netz. Der Node haette den
  // Update-Befehl bekommen, die Signatur geprueft und waere dann in ein Timeout gelaufen —
  // an einer Zahl, die niemand hinterfragt, weil sie in der Standard-Installation stimmt.
  //
  // Die Unterscheidung ist der **Port in der Adresse dieser Seite**: fehlt er, laeuft die
  // Seite auf 80/443, und dann steht ein Proxy davor, der Oberflaeche und API unter
  // derselben Adresse ausliefert. Steht einer da (`:3000` im Entwicklungsstand), ist es
  // der direkte Weg, und das Backend hoert auf 8000.
  const guessedHub =
    typeof window === "undefined"
      ? ""
      : window.location.port === ""
        ? window.location.origin
        : `${window.location.protocol}//${window.location.hostname}:8000`;

  const upload = () => {
    if (!file || !version.trim()) return;
    setBusy(true);
    setUploadError(null);
    const form = new FormData();
    form.append("target", target);
    form.append("version", version.trim());
    if (notes.trim()) form.append("notes", notes.trim());
    form.append("file", file);
    void api
      .uploadFirmwareRelease(form)
      .then(() => {
        setVersion("");
        setNotes("");
        setFile(null);
        if (fileInput.current) fileInput.current.value = "";
        refreshReleases();
      })
      .catch((problem: unknown) =>
        setUploadError(
          problem instanceof Error ? problem.message : "Hochladen fehlgeschlagen",
        ),
      )
      .finally(() => setBusy(false));
  };

  const remove = (releaseId: string) => {
    void api.deleteFirmwareRelease(releaseId).then(() => refreshReleases());
  };

  return (
    <>
      <p className="small muted" style={{ marginBottom: 18 }}>
        <T>
          Ein Knoten ist die kleine Platine, an die deine Sensoren angeschlossen werden —
          ohne Knoten kein Sensormesswert. Er meldet sich von selbst, sobald er im Netz ist
          und Werte schickt. Updates lädt er selbst — jede Version ist signiert, und er
          prüft die Signatur, bevor er sie herunterlädt. Kameras brauchen dafür keinen
          gewöhnlichen Knoten: sie laufen entweder direkt per USB am Server oder über einen
          eigenen, viel einfacheren Kamera-Knoten (Reiter „Kamera-Knoten” unten) — beides
          ohne die Sensor-Firmware, die diese Seite sonst betrifft.
        </T>
      </p>

      <Tabs
        bereiche={KNOTEN_BEREICHE}
        aktiv={bereich}
        onWaehle={merkeBereich}
        label="Bereiche der Firmware"
      />

      <div className="page-col">
        {bereich === "hinzufuegen" && imBrowser && <KnotenImBrowser />}
        {bereich === "hinzufuegen" && !imBrowser && (
          <NodeAssistent
            releases={releases ?? []}
            nodes={nodes ?? []}
            onNodesChanged={refreshNodes}
          />
        )}
        {bereich === "kamera-knoten" && <EdgeKamera grows={grows ?? []} />}
        {bereich === "uebersicht" && (
          <>
            <section className="card">
              <h2>
                <T>Knoten</T>
              </h2>
              {nodesError && (
                <p className="notice error">
                  <T>Knoten konnten nicht geladen werden:</T> {nodesError}
                </p>
              )}
              {nodesLoading && !nodes ? (
                <p className="empty">
                  <T>Wird geladen …</T>
                </p>
              ) : nodes && nodes.length > 0 ? (
                nodes.map((node: NodeInfo) => (
                  <NodeRow
                    key={node.id}
                    node={node}
                    releases={releases ?? []}
                    grows={grows ?? []}
                    hubUrl={hubUrl}
                    guessedHub={guessedHub}
                    onHubUrl={setHubUrl}
                    onDone={refreshNodes}
                  />
                ))
              ) : (
                <p className="empty">
                  <T>Noch kein Knoten verbunden.</T>
                </p>
              )}
            </section>
          </>
        )}
        {bereich === "firmware" && (
          <>
            <section className="card">
              <h2>
                <T>Version hinzufügen</T>
              </h2>
              <div className="form-grid">
                <label className="field">
                  <span className="label">Knotentyp</span>
                  <input
                    type="text"
                    value={target}
                    onChange={(event) => setTarget(event.target.value)}
                  />
                  <span className="hint">
                    <T>
                      Das Build-Ziel, zum Beispiel „esp32dev“ oder „m5stack-atom“. Es
                      entscheidet, welchem Gerät diese Version angeboten wird.
                    </T>
                  </span>
                </label>
                <label className="field">
                  <span className="label">Version</span>
                  <input
                    type="text"
                    value={version}
                    onChange={(event) => setVersion(event.target.value)}
                    placeholder="1.5.0"
                  />
                  <span className="hint">
                    <T>
                      Verwende nur Zahlen mit Punkten dazwischen, damit die Versionen
                      vergleichbar bleiben.
                    </T>
                  </span>
                </label>
                <label className="field">
                  <span className="label">Notizen</span>
                  <textarea
                    value={notes}
                    onChange={(event) => setNotes(event.target.value)}
                    rows={2}
                  />
                </label>
                <label className="field">
                  <span className="label">Datei</span>
                  <input
                    ref={fileInput}
                    type="file"
                    onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                  />
                </label>
              </div>
              {uploadError && <p className="notice error">{uploadError}</p>}
              <div className="actions">
                <button
                  className="primary"
                  onClick={upload}
                  disabled={busy || !file || !version.trim()}
                >
                  {busy ? "Lade hoch …" : "Registrieren"}
                </button>
              </div>
            </section>
          </>
        )}
        {bereich === "firmware" && (
          <>
            <section className="card">
              <h2>
                <T>Verfügbare Versionen</T>
              </h2>
              {releasesError && (
                <p className="notice error">
                  <T>Versionen konnten nicht geladen werden:</T> {releasesError}
                </p>
              )}
              {releasesLoading && !releases ? (
                <p className="empty">
                  <T>Wird geladen …</T>
                </p>
              ) : releases && releases.length > 0 ? (
                releases.map((release: FirmwareRelease) => (
                  <div className="device" key={release.id}>
                    <div className="line">
                      <span className="name">
                        {release.target} {release.version}
                      </span>
                      <span className="out">{formatSize(release.size_bytes)}</span>
                    </div>
                    <p className="small muted" style={{ margin: "4px 0 0" }}>
                      {release.filename} ·{" "}
                      <code>{release.checksum_sha256.slice(0, 12)}…</code>
                      {release.notes ? ` · ${release.notes}` : ""}
                    </p>
                    <div className="actions">
                      <button className="danger" onClick={() => remove(release.id)}>
                        Entfernen
                      </button>
                    </div>
                  </div>
                ))
              ) : (
                <p className="empty">
                  <T>Noch keine Version hinzugefügt.</T>
                </p>
              )}
            </section>
          </>
        )}
      </div>
    </>
  );
}

/**
 * Ein Node mit Firmware-Stand und Rollout-Formular.
 *
 * Das Formular klappt erst auf Klick auf — ein Rollout ist eine bewusste Handlung, und
 * drei Eingabefelder je Node ständig sichtbar zu haben, macht aus einer Übersicht ein
 * Formularfeld-Dickicht.
 */
function NodeRow({
  node,
  releases,
  grows,
  hubUrl,
  guessedHub,
  onHubUrl,
  onDone,
}: {
  node: NodeInfo;
  releases: FirmwareRelease[];
  grows: Grow[];
  hubUrl: string;
  guessedHub: string;
  onHubUrl: (next: string) => void;
  onDone: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const [entfernen, setEntfernen] = useState(false);

  // Nur Releases für **diesen** Node-Typ: der Server lehnt einen fremden Typ ohnehin mit
  // 422 ab, aber ihn erst gar nicht anzubieten erspart den Fehlversuch.
  const passend = releases.filter((release) => release.target === node.kind);
  // Neueste zuerst, damit die Vorauswahl das ist, was man üblicherweise will.
  const sortiert = [...passend].sort((a, b) => b.created_at.localeCompare(a.created_at));
  const vorauswahl =
    sortiert.find((release) => release.version === node.available_firmware) ?? sortiert[0];

  const [releaseId, setReleaseId] = useState(vorauswahl?.id ?? "");
  const [grow, setGrow] = useState("");

  const effectiveGrow = grow || (grows[0] ? String(grows[0].number).padStart(3, "0") : "");
  const effectiveHub = hubUrl.trim() || guessedHub;
  const gewaehlt = passend.find((release) => release.id === releaseId) ?? vorauswahl;

  const rollout = () => {
    if (!gewaehlt || !effectiveGrow || !effectiveHub) return;
    setBusy(true);
    setError(null);
    setResult(null);
    void api
      .triggerOta(node.id, gewaehlt.id, effectiveGrow, effectiveHub)
      .then((trigger) => {
        setResult(
          `Befehl auf ${trigger.topic} veröffentlicht — Version ${trigger.payload.version}. ` +
            "Der Node lädt und flasht jetzt selbst; die neue Version erscheint hier, sobald er sich wieder meldet.",
        );
        onDone();
      })
      .catch((problem: unknown) =>
        setError(problem instanceof Error ? problem.message : "Rollout fehlgeschlagen"),
      )
      .finally(() => setBusy(false));
  };

  /**
   * Einen Node aus der Liste nehmen (WP-168).
   *
   * **Zwei Klicks, aber keine Namensbestätigung.** Der Schritt ist ungefährlich: meldet
   * sich der Node wieder, ist er wieder da. Die Rückfrage steht trotzdem da, weil der
   * Knopf neben dem Rollout-Knopf sitzt.
   *
   * Lehnt der Server ab (Node online, oder es hängen noch Einträge daran), wird seine
   * Meldung im Wortlaut gezeigt — sie nennt die Zahlen, ein selbstgebauter Text nicht.
   */
  const remove = () => {
    setBusy(true);
    setError(null);
    setResult(null);
    void api
      .deleteNode(node.id)
      .then(onDone)
      .catch((problem: unknown) =>
        setError(problem instanceof Error ? problem.message : "Entfernen fehlgeschlagen"),
      )
      .finally(() => {
        setBusy(false);
        setEntfernen(false);
      });
  };

  return (
    <div className="device">
      <div className="line">
        <span className="name">
          {node.name} <code>{node.id}</code>
        </span>
        <span className="out">
          {/*
            **„Firmware unbekannt", nicht „noch nicht gemeldet"** (WP-209). Der kuerzere
            Text sagte nicht, *was* nicht gemeldet wurde — und stand direkt ueber der Zeile
            „Online · zuletzt gemeldet 08:46". Zwei Saetze ueber zwei verschiedene Dinge,
            die einander zu widersprechen schienen; vom Benutzer am 2026-09-07 genau so
            gemeldet.

            **Der Satz galt fuer Form B und gilt dort nicht mehr** (WP-210, ADR-0027):
            `PublishStatus()` kehrte ohne MQTT-Verbindung sofort zurueck, und in der Cloud
            gab es keine. Seit WP-222 ist MQTT auch dort der Weg, und der HTTPS-Weg hat
            seinen eigenen Statusaufruf. **„Firmware unbekannt" heisst jetzt wieder, was es
            sagt:** der Node hat sich noch nicht gemeldet — nicht, dass er es nicht kann.
          */}
          {node.firmware_version
            ? `Firmware ${node.firmware_version}`
            : "Firmware unbekannt"}
        </span>
      </div>
      <p className="small muted" style={{ margin: "2px 0 0" }}>
        {node.status === "online"
          ? "Online"
          : node.status === "fallback"
            ? "Im Notbetrieb"
            : "Offline"}
        {node.last_seen_at
          ? ` · zuletzt gemeldet ${dateTime(node.last_seen_at)}`
          : " · noch nie gemeldet"}
        {node.sensor_count > 0 &&
          ` · ${node.sensor_count} ${node.sensor_count === 1 ? "Sensor" : "Sensoren"}`}
      </p>

      {node.available_firmware && (
        <p className="notice ok" style={{ margin: "4px 0 0" }}>
          <T>Update verfügbar:</T> {node.available_firmware}
        </p>
      )}

      {passend.length === 0 && (
        <p className="small muted" style={{ margin: "4px 0 0" }}>
          <T>Für den Typ</T> <code>{node.kind}</code>{" "}
          <T>ist noch keine Version verfügbar. Füge zuerst eine passende Version hinzu.</T>
        </p>
      )}

      <div className="actions">
        {passend.length > 0 && (
          <button className={open ? "ghost" : ""} onClick={() => setOpen(!open)}>
            {open
              ? "Schliessen"
              : node.available_firmware
                ? "Update ausrollen"
                : "Firmware ausrollen"}
          </button>
        )}
        {node.status !== "online" &&
          (entfernen ? (
            <button
              disabled={busy}
              style={{ borderColor: "var(--crit)", color: "var(--crit)" }}
              onClick={remove}
            >
              <T>Wirklich entfernen</T>
            </button>
          ) : (
            <button className="ghost" disabled={busy} onClick={() => setEntfernen(true)}>
              <T>Knoten entfernen</T>
            </button>
          ))}
      </div>
      {node.status !== "online" && entfernen && (
        <p className="small muted" style={{ margin: "4px 0 0" }}>
          <T>
            Nimmt den Knoten nur aus dieser Liste. Meldet er sich wieder, erscheint er
            erneut — mit derselben Kennung.
          </T>
        </p>
      )}

      {open && (
        <div style={{ marginTop: 10 }}>
          <div className="form-grid">
            <label className="field">
              <span className="label">Version</span>
              <select
                value={gewaehlt?.id ?? ""}
                onChange={(event) => setReleaseId(event.target.value)}
              >
                {sortiert.map((release) => (
                  <option key={release.id} value={release.id}>
                    {release.version}
                    {release.version === node.firmware_version ? " (läuft bereits)" : ""}
                  </option>
                ))}
              </select>
            </label>

            <label className="field">
              <span className="label">Grow</span>
              <select
                value={effectiveGrow}
                onChange={(event) => setGrow(event.target.value)}
              >
                {grows.map((item) => {
                  const nummer = String(item.number).padStart(3, "0");
                  return (
                    <option key={item.id} value={nummer}>
                      #{nummer} {item.name}
                    </option>
                  );
                })}
              </select>
              <span className="hint">
                <T>Muss zu</T> <code>GM_GROW_ID</code>{" "}
                <T>
                  in der Firmware des Knotens passen, damit der Update-Befehl den richtigen
                  Knoten erreicht.
                </T>
              </span>
            </label>

            <label className="field">
              <span className="label">Hub-Adresse</span>
              <input
                type="text"
                value={hubUrl}
                placeholder={guessedHub}
                onChange={(event) => onHubUrl(event.target.value)}
              />
              <span className="hint">
                <T>Verwende die Adresse, über die der</T>{" "}
                <strong>
                  <T>Knoten</T>
                </strong>{" "}
                <T>
                  den Hub erreicht. Diese kann von der Adresse in deinem Browser abweichen.
                  Wenn du das Feld leer lässt, gilt der Vorschlag oben.
                </T>
              </span>
            </label>
          </div>

          {error && <p className="notice error">{error}</p>}
          {result && <p className="notice ok">{result}</p>}

          <div className="actions">
            <button
              className="primary"
              onClick={rollout}
              disabled={busy || !gewaehlt || !effectiveGrow || !effectiveHub}
            >
              {busy ? "Sende …" : "Jetzt ausrollen"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

/**
 * `/knoten` ist seit WP-200 die eine Adresse fuer alles, was mit Knoten zu tun hat.
 * `/firmware` leitet hierher um — wer die alte Adresse verlinkt oder als Lesezeichen hat,
 * verliert nichts (derselbe Praezedenzfall wie AI-Modus in WP-108).
 */
export default function KnotenPage() {
  return (
    <>
      <div className="growhead">
        <span className="number">Knoten</span>
      </div>
      <KnotenContent />
    </>
  );
}

/**
 * Der Einstieg in den Erstflash im Browser — **nur in der Cloud-Variante** (ADR-0026).
 *
 * Stand bis WP-200 als eigene Karte unter „Sensoren & Kameras“ und war damit der zweite
 * Einstieg fuer dieselbe Aufgabe. Jetzt steht er dort, wo auch der andere steht, und der
 * Benutzer sieht immer nur den, der bei ihm funktioniert.
 */
function KnotenImBrowser() {
  return (
    <section className="card">
      <h2>
        <T>Neuen Knoten hinzufügen</T>
      </h2>
      <p className="small muted">
        <T>
          Steck das Board mit einem USB-Kabel an den Rechner, an dem du gerade sitzt. Der
          Rest passiert hier im Browser — kein Programm zum Herunterladen, keine
          Kommandozeile. Braucht Chrome oder Edge.
        </T>
      </p>
      <p className="actions">
        <Link className="primary" href="/setup/node">
          <T>Einrichtung starten</T>
        </Link>
      </p>
    </section>
  );
}
