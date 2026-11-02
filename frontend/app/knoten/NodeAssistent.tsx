"use client";

/**
 * Einen neuen Knoten am USB-Kabel in Betrieb nehmen (WP-166c, ADR-0024).
 *
 * **Der Hub flasht, nicht der Browser.** Das Board haengt am Hub, diese Seite stoesst den
 * Vorgang nur an. Web Serial schied an zwei Punkten aus: es verlangt einen Secure Context
 * (die Anlage laeuft in der Vorgabe unter `http://`, ADR-0017) und haette die
 * Broker-Zugangsdaten aus der API herausgezwungen (Spec §58).
 *
 * Vier Schritte, und der letzte ist der, an dem alles haengt:
 *
 * 1. Geraet waehlen — Chip und MAC, **nie ein Geraetepfad**.
 * 2. Firmware schreiben, mit Fortschritt.
 * 3. Beschreiben, was das fuer ein Knoten ist, und einrichten.
 * 4. **Warten, bis er sich beim Hub meldet.** Vorher ist nichts bestaetigt.
 *
 * **Ausdruecklich nicht Teil davon: eine Verkabelungsfuehrung.** Kein Boardbild mit
 * markierten Stiften, keine Kabelfarben — zu viel Oberflaeche fuer zu wenig Ertrag. Die
 * Bestueckung wird als schlichtes Formular eingetragen; die Absicherung uebernimmt die
 * Firmware, die einen Analogsensor an einem unbrauchbaren Pin abweist (WP-166a).
 */

import { useEffect, useRef, useState } from "react";
import {
  api,
  type FirmwareRelease,
  type Node as NodeInfo,
  type ProvisionResult,
} from "@/lib/api";
import { usePersistentState, usePolling } from "@/lib/hooks";
import { T } from "@/lib/i18n";

/** Eine Zeile Bestueckung: Sensortyp und Pin, vorbelegt. */
interface SensorForm {
  dhtAn: boolean;
  dhtPin: string;
  /**
   * SHT3x am I2C-Bus (WP-220) — die M5Stack-Einheiten ENV II/III am Grove-Stecker.
   *
   * **Nicht dasselbe wie der DHT22, auch wenn beide dasselbe messen.** Der DHT haengt an
   * einer einzelnen Datenleitung, der SHT3x an zwei (SDA/SCL). Wer den falschen einschaltet,
   * bekommt endlos Lesefehler fuer einen Sensor, der so nicht angeschlossen ist.
   */
  shtAn: boolean;
  shtSda: string;
  shtScl: string;
  soilAn: boolean;
  soilPin: string;
  /** Wägezelle am HX711 (WP-175) — zwei Digitalpins, **kein** ADC. */
  weightAn: boolean;
  weightDout: string;
  weightSck: string;
}

interface AktorForm {
  id: string;
  art: "relay" | "pwm" | "analog10v";
  pin: string;
  ledc: string;
  rollen: string;
}

const AKTOR_VORLAGE: readonly AktorForm[] = [
  { id: "exhaust-main", art: "pwm", pin: "16", ledc: "0", rollen: "exhaust" },
  { id: "circulation-main", art: "pwm", pin: "17", ledc: "1", rollen: "circulation" },
  { id: "light-main", art: "relay", pin: "18", ledc: "-1", rollen: "light" },
  { id: "irrigation-main", art: "relay", pin: "19", ledc: "-1", rollen: "irrigation" },
];

function fehlertext(problem: unknown): string {
  return problem instanceof Error ? problem.message : String(problem);
}

/**
 * Ein Rohwert aus einer Zeile der seriellen Ausgabe.
 *
 * `was` ist das Wort, mit dem die Firmware die Zeile beginnt („Substratfeuchte", „Waage").
 * Das Vorzeichen gehört dazu: eine Waage darf unter ihren Nullpunkt gehen, und ohne
 * Vorzeichen sähe eine leicht entlastete Waage aus wie eine schwer beladene.
 */
export function rohwertAusZeile(zeile: string, was = "Substratfeuchte"): number | null {
  const treffer = new RegExp(`${was}:\\s*Rohwert\\s+(-?\\d+)`).exec(zeile);
  return treffer ? Number(treffer[1]) : null;
}

export function NodeAssistent({
  releases,
  nodes,
  onNodesChanged,
}: {
  releases: FirmwareRelease[];
  nodes: NodeInfo[];
  onNodesChanged: () => void;
}) {
  /**
   * **Gesucht wird auf Knopfdruck, nicht im Takt.**
   *
   * Jede Suche fragt jedes angesteckte Board einzeln nach Chip und MAC — das kostet
   * Sekunden und belegt den Port. Im Sekundentakt zu suchen hiesse, dem Einrichten selbst
   * die Leitung wegzunehmen. Die Stunde als Abstand ist praktisch „nie"; der Knopf unten
   * ist der eigentliche Weg.
   */
  const {
    data: gefunden,
    error: suchFehler,
    loading: suche,
    refresh: suchen,
  } = usePolling(() => api.attachedBoards(), 3_600_000);
  const boards = gefunden?.boards ?? null;
  const hint = gefunden?.hint ?? null;
  const simuliert = gefunden?.simulated ?? false;

  const [gewaehltVonHand, setGewaehltVonHand] = useState<string | null>(null);
  // **Genau ein brauchbares Board wird vorausgewählt, mehrere nicht.** Ein falsch
  // beschriebenes Board ist teurer als ein Klick. Abgeleitet statt in einem Effekt gesetzt:
  // ein `setState` im Effekt zieht einen zweiten Durchlauf nach sich, und die Regel dagegen
  // steht nicht ohne Grund im Linter.
  const einziges = boards?.length === 1 ? boards[0] : undefined;
  const gewaehlt = gewaehltVonHand ?? (einziges?.usable ? einziges.key : null);
  const setGewaehlt = setGewaehltVonHand;

  const [releaseVonHand, setReleaseVonHand] = useState<string>("");
  const [flashProzent, setFlashProzent] = useState<number | null>(null);
  const [flashFehler, setFlashFehler] = useState<string | null>(null);
  const [geflasht, setGeflasht] = useState(false);

  const [nodeId, setNodeId] = useState("");
  const [name, setName] = useState("");
  const [grow, setGrow] = useState("001");
  const [quelle, setQuelle] = useState("canopy");
  const [ssid, setSsid] = useState("");
  const [wlanPasswort, setWlanPasswort] = useState("");
  const [hubAdresse, setHubAdresse] = usePersistentState<string>(
    "motherplant.node-broker-adresse",
    "",
  );
  const [sensoren, setSensoren] = useState<SensorForm>({
    dhtAn: true,
    dhtPin: "4",
    shtAn: false,
    // Die Grove-Pins des M5Stack Atom Lite. GPIO26 ist als Analogeingang unbenutzbar
    // (ADC2), als I2C-Leitung einwandfrei.
    shtSda: "26",
    shtScl: "32",
    soilAn: false,
    soilPin: "34",
    weightAn: false,
    // Die Vorgaben sind die beiden Pins am Grove-Stecker des M5Stack Atom Lite: dort hängt
    // ein HX711-Modul ohne Löten dran.
    weightDout: "32",
    weightSck: "26",
  });
  const [aktoren, setAktoren] = useState<AktorForm[]>([]);

  const [einrichten, setEinrichten] = useState(false);
  const [ergebnis, setErgebnis] = useState<ProvisionResult | null>(null);
  const [einrichtFehler, setEinrichtFehler] = useState<string | null>(null);

  const [ausgabe, setAusgabe] = useState<string[]>([]);
  const [mitlesen, setMitlesen] = useState(false);

  const board = boards?.find((eintrag) => eintrag.key === gewaehlt) ?? null;
  const angelegt = ergebnis
    ? nodes.find((eintrag) => eintrag.id === ergebnis.node_id)
    : undefined;
  const bestaetigt = angelegt?.commissioning === "confirmed";

  /**
   * Die Kennung, für die „Zugangsdaten neu ausstellen" gilt (WP-276).
   *
   * **Zwei Quellen, weil zwei echte Fälle:** frisch über diesen Assistenten angelegt
   * (`ergebnis.node_id`, z. B. beim Umzug auf einen neuen Hub — der Knoten ist hier neu,
   * aber am Kabel derselbe) oder schon vorher auf diesem Hub bekannt
   * (`board.known_node_id`, z. B. „nur das Token ist futsch, der Rest passt noch"). Beides
   * braucht keinen zweiten Durchgang durchs ganze Formular.
   */
  const zielNodeId = ergebnis?.node_id ?? board?.known_node_id ?? null;
  const [zugangsdatenLauf, setZugangsdatenLauf] = useState(false);
  const [zugangsdatenFehler, setZugangsdatenFehler] = useState<string | null>(null);
  const [zugangsdatenErgebnis, setZugangsdatenErgebnis] = useState<string | null>(null);

  /**
   * Eigene Broker-Zugangsdaten ausstellen und **sofort** auf den Knoten schreiben (WP-276).
   *
   * Bisher entstanden `node.token`/`mqtt.user`/`mqtt.password` nur einmalig beim allerersten
   * Flash über den Browser-Weg (`/setup/node`) — ein Knoten, der schon einmal bei einem
   * anderen Hub eingerichtet war (andere Datenbank, anderes Broker-Konto) oder dessen Token
   * verloren ging, hatte hier keinen Weg zurueck ausser Backend-Shell und serieller Handarbeit.
   * `createNodeToken()` erzeugt den Klartext einmalig (ADR-0008); derselbe `provisionBoard()`,
   * den dieser Assistent für jedes andere Feld ohnehin schon aufruft, schreibt ihn direkt
   * weiter — kein zweiter Übertragungsweg, keine Zwischenspeicherung.
   */
  const zugangsdatenErneuern = () => {
    if (!gewaehlt || !zielNodeId) return;
    setZugangsdatenLauf(true);
    setZugangsdatenFehler(null);
    setZugangsdatenErgebnis(null);
    void api
      .createNodeToken(zielNodeId)
      .then((token) =>
        api.provisionBoard(gewaehlt, {
          node_id: zielNodeId,
          values: {
            "node.token": token.token,
            "mqtt.user": zielNodeId,
            "mqtt.password": token.token,
          },
        }),
      )
      .then(() => {
        setZugangsdatenErgebnis(
          "Neue Zugangsdaten erzeugt und auf den Knoten geschrieben. Der Neustart danach " +
            "übernimmt sie.",
        );
        onNodesChanged();
      })
      .catch((problem: unknown) => setZugangsdatenFehler(fehlertext(problem)))
      .finally(() => setZugangsdatenLauf(false));
  };

  // Nur Versionen, die auf ein **leeres** Board passen und zum erkannten Ziel gehoeren.
  // Ein unpassendes Image lehnt der Hub ohnehin ab; es gar nicht erst anzubieten erspart
  // den Fehlversuch.
  const passende = releases.filter(
    (release) =>
      release.has_factory_image &&
      (board?.target === null || release.target === board?.target),
  );
  const sortiert = [...passende].sort((a, b) => b.created_at.localeCompare(a.created_at));
  // Vorauswahl abgeleitet, nicht in einem Effekt gesetzt: die neueste passende Version ist
  // das, was man üblicherweise will, und eine Auswahl von Hand gewinnt.
  const releaseId = releaseVonHand || (sortiert[0]?.id ?? "");
  const setReleaseId = setReleaseVonHand;

  const flashen = () => {
    if (!gewaehlt || !releaseId) return;
    setFlashProzent(0);
    setFlashFehler(null);
    setGeflasht(false);
    void api
      .flashBoardStream(gewaehlt, releaseId, setFlashProzent)
      .then(() => {
        setFlashProzent(100);
        setGeflasht(true);
      })
      .catch((problem: unknown) => {
        setFlashFehler(fehlertext(problem));
        setFlashProzent(null);
      });
  };

  /** Die Werte des Einrichtungsprotokolls aus dem Formular (WP-166a). */
  const werte = (): Record<string, string> => {
    const werteliste: Record<string, string> = {
      "node.grow": grow.trim(),
      "node.source": quelle.trim(),
      "mqtt.host": hubAdresse.trim(),
      "sensor.dht.enabled": sensoren.dhtAn ? "1" : "0",
      "sensor.sht.enabled": sensoren.shtAn ? "1" : "0",
      "sensor.soil.enabled": sensoren.soilAn ? "1" : "0",
      "sensor.weight.enabled": sensoren.weightAn ? "1" : "0",
      "actuator.count": String(aktoren.length),
    };
    if (ssid.trim()) werteliste["wifi.ssid"] = ssid.trim();
    // **Ein leeres Passwortfeld loescht nichts.** Es heisst „unveraendert" — wie ueberall,
    // wo Geheimnisse nicht zurueckkommen (WP-173).
    if (wlanPasswort) werteliste["wifi.password"] = wlanPasswort;
    if (sensoren.dhtAn) werteliste["sensor.dht.pin"] = sensoren.dhtPin;
    // **Die Pins vor dem Einschalten**, wie beim Feuchtesensor: die Firmware prueft beim
    // Einschalten, ob beide Leitungen ausgeben koennen.
    if (sensoren.shtAn) {
      werteliste["sensor.sht.sda"] = sensoren.shtSda;
      werteliste["sensor.sht.scl"] = sensoren.shtScl;
      werteliste["sensor.sht.enabled"] = "1";
    }
    // **Der Pin vor dem Einschalten.** Die Firmware prueft beim Einschalten, ob der Pin auf
    // ADC1 liegt; andersherum scheiterte ein richtig gemeinter Wert an der eigenen Pruefung.
    if (sensoren.soilAn) {
      werteliste["sensor.soil.pin"] = sensoren.soilPin;
      werteliste["sensor.soil.enabled"] = "1";
    }
    if (sensoren.weightAn) {
      werteliste["sensor.weight.dout"] = sensoren.weightDout;
      werteliste["sensor.weight.sck"] = sensoren.weightSck;
      werteliste["sensor.weight.enabled"] = "1";
    }
    aktoren.forEach((aktor, index) => {
      werteliste[`actuator.${index}.id`] = aktor.id.trim();
      werteliste[`actuator.${index}.kind`] = aktor.art;
      werteliste[`actuator.${index}.pin`] = aktor.pin;
      werteliste[`actuator.${index}.ledc`] = aktor.ledc;
      werteliste[`actuator.${index}.roles`] = aktor.rollen.trim() || "-";
    });
    return werteliste;
  };

  const schreiben = () => {
    if (!gewaehlt || !nodeId.trim()) return;
    setEinrichten(true);
    setEinrichtFehler(null);
    void api
      .provisionBoard(gewaehlt, {
        node_id: nodeId.trim(),
        name: name.trim() || nodeId.trim(),
        values: werte(),
      })
      .then((antwort) => {
        setErgebnis(antwort);
        onNodesChanged();
      })
      .catch((problem: unknown) => setEinrichtFehler(fehlertext(problem)))
      .finally(() => setEinrichten(false));
  };

  const lesen = (sekunden = 3) => {
    if (!gewaehlt) return Promise.resolve<string[]>([]);
    setMitlesen(true);
    return api
      .boardOutput(gewaehlt, sekunden)
      .then((antwort) => {
        setAusgabe((bisher) => [...bisher, ...antwort.lines].slice(-300));
        return antwort.lines;
      })
      .catch((problem: unknown) => {
        setAusgabe((bisher) => [...bisher, `— ${fehlertext(problem)}`]);
        return [];
      })
      .finally(() => setMitlesen(false));
  };

  return (
    <section className="card">
      <h2>
        <T>Neuen Knoten einrichten</T>
      </h2>
      <p className="small muted">
        <T>
          Der Knoten wird über das USB-Kabel eingerichtet, das am Hub steckt. Danach läuft
          er selbständig — er muss nie wieder ans Kabel.
        </T>
      </p>

      {/* ── 1. Gerät wählen ─────────────────────────────────────────────────────── */}
      <h3 className="small">
        <T>1. Gerät wählen</T>
      </h3>
      {suchFehler && <p className="notice error">{suchFehler}</p>}
      {simuliert && (
        <p className="notice">
          <T>
            Die Anlage läuft im Simulationsmodus. Die Geräte unten sind nachgebildet, damit
            sich der Ablauf ohne Hardware ausprobieren lässt.
          </T>
        </p>
      )}
      {boards && boards.length > 0 ? (
        boards.map((eintrag) => (
          <label className="device" key={eintrag.key} style={{ display: "block" }}>
            <div className="line">
              <span className="name">
                <input
                  type="radio"
                  name="board"
                  checked={gewaehlt === eintrag.key}
                  disabled={!eintrag.usable}
                  onChange={() => setGewaehlt(eintrag.key)}
                />{" "}
                {eintrag.label}
              </span>
              {eintrag.target && <span className="out">{eintrag.target}</span>}
            </div>
            {eintrag.known_node_id && (
              <p className="small muted" style={{ margin: "4px 0 0" }}>
                <T>Dieses Gerät ist bereits eingerichtet als</T>{" "}
                <strong>{eintrag.known_node_id}</strong>.{" "}
                <T>Ein erneuter Durchgang überschreibt seine Einstellungen.</T>
              </p>
            )}
            {eintrag.note && (
              <p className="small muted" style={{ margin: "4px 0 0" }}>
                {eintrag.note}
              </p>
            )}
          </label>
        ))
      ) : (
        <p className="empty">{hint ?? "Kein Gerät am Hub gefunden."}</p>
      )}
      <div className="actions">
        <button onClick={suchen} disabled={suche}>
          {suche ? "Suche …" : "Neu suchen"}
        </button>
      </div>

      {zielNodeId && (
        <div className="card" style={{ marginTop: "1rem" }}>
          <h3 className="small">
            <T>Zugangsdaten für den Broker</T>
          </h3>
          <p className="small muted">
            <T>
              Für einen Knoten, der schon bei einem anderen Hub eingerichtet war oder dessen
              Zugangsdaten verloren gegangen sind — ohne WLAN, Zone oder Sensorik erneut
              einzutragen.
            </T>
          </p>
          {zugangsdatenFehler && <p className="notice error">{zugangsdatenFehler}</p>}
          {zugangsdatenErgebnis && <p className="notice">{zugangsdatenErgebnis}</p>}
          <div className="actions">
            <button onClick={zugangsdatenErneuern} disabled={zugangsdatenLauf}>
              {zugangsdatenLauf
                ? "Wird ausgestellt …"
                : `Zugangsdaten für „${zielNodeId}" neu ausstellen`}
            </button>
          </div>
        </div>
      )}

      {board && (
        <>
          {/* ── 2. Firmware schreiben ───────────────────────────────────────────── */}
          <h3 className="small">
            <T>2. Firmware schreiben</T>
          </h3>
          {sortiert.length === 0 ? (
            <p className="notice">
              <T>
                Für dieses Gerät liegt keine Version mit Erstinstallations-Abbild vor. Eine
                Version ohne dieses Abbild taugt für ein Update, aber nicht für ein leeres
                Gerät.
              </T>
            </p>
          ) : (
            <div className="form-grid">
              <label className="field">
                <span className="label">Version</span>
                <select
                  value={releaseId}
                  onChange={(event) => setReleaseId(event.target.value)}
                >
                  {sortiert.map((release) => (
                    <option key={release.id} value={release.id}>
                      {release.target} {release.version}
                    </option>
                  ))}
                </select>
                <span className="hint">
                  <T>
                    Angeboten wird nur, was zu diesem Gerät passt. Ein unpassendes Abbild
                    ergibt ein Gerät, das nicht startet.
                  </T>
                </span>
              </label>
            </div>
          )}
          {flashProzent !== null && (
            <p className="small">
              <progress value={flashProzent} max={100} /> {Math.round(flashProzent)} %
            </p>
          )}
          {flashFehler && <p className="notice error">{flashFehler}</p>}
          {geflasht && (
            <p className="notice">
              <T>
                Geschrieben. Das Gerät ist neu gestartet und wartet auf seine Einstellungen.
              </T>
            </p>
          )}
          <div className="actions">
            <button
              className="primary"
              onClick={flashen}
              disabled={!releaseId || (flashProzent !== null && !geflasht && !flashFehler)}
            >
              {flashProzent !== null && !geflasht && !flashFehler
                ? "Wird geschrieben …"
                : "Firmware schreiben"}
            </button>
          </div>

          {/* ── 3. Was ist das für ein Knoten ───────────────────────────────────── */}
          <h3 className="small">
            <T>3. Was ist das für ein Knoten?</T>
          </h3>
          <div className="form-grid">
            <label className="field">
              <span className="label">Kennung</span>
              <input
                type="text"
                value={nodeId}
                placeholder="node-zelt-a"
                onChange={(event) => setNodeId(event.target.value)}
              />
              <span className="hint">
                <T>
                  Muss sich von jedem anderen Knoten unterscheiden. Zwei Knoten mit
                  derselben Kennung überschreiben sich gegenseitig, ohne Fehlermeldung.
                </T>
              </span>
            </label>
            <label className="field">
              <span className="label">Name</span>
              <input
                type="text"
                value={name}
                placeholder="Zelt A"
                onChange={(event) => setName(event.target.value)}
              />
            </label>
            <label className="field">
              <span className="label">Grow-Nummer</span>
              <input
                type="text"
                value={grow}
                onChange={(event) => setGrow(event.target.value)}
              />
            </label>
            <label className="field">
              <span className="label">
                <T>Quelle der Messwerte</T>
              </span>
              <input
                type="text"
                value={quelle}
                onChange={(event) => setQuelle(event.target.value)}
              />
              <span className="hint">
                <T>Zone oder Name, unter dem die Messwerte erscheinen.</T>
              </span>
            </label>
            <label className="field">
              <span className="label">WLAN-Name</span>
              <input
                type="text"
                value={ssid}
                onChange={(event) => setSsid(event.target.value)}
              />
              <span className="hint">
                <T>Nur 2,4 GHz. Ein reines 5-GHz-Netz sieht der Knoten nicht.</T>
              </span>
            </label>
            <label className="field">
              <span className="label">WLAN-Passwort</span>
              <input
                type="password"
                value={wlanPasswort}
                onChange={(event) => setWlanPasswort(event.target.value)}
              />
              <span className="hint">
                <T>Leer lassen heisst „unverändert“.</T>
              </span>
            </label>
            <label className="field">
              <span className="label">
                <T>Adresse dieser Anlage im Netz</T>
              </span>
              <input
                type="text"
                value={hubAdresse}
                placeholder="192.168.1.50"
                onChange={(event) => setHubAdresse(event.target.value)}
              />
              <span className="hint">
                <T>
                  Die IP-Adresse des Rechners, auf dem die Anlage läuft — so, wie ein Knoten
                  im WLAN sie erreicht. Sie lässt sich nicht erraten: ein Knoten mit
                  falscher Adresse sieht richtig eingerichtet aus und meldet sich nie.
                </T>
              </span>
            </label>
          </div>

          <h4 className="small">
            <T>Bestückung</T>
          </h4>
          <div className="form-grid">
            <label className="field">
              <span className="label">
                <input
                  type="checkbox"
                  checked={sensoren.dhtAn}
                  onChange={(event) =>
                    setSensoren({
                      ...sensoren,
                      dhtAn: event.target.checked,
                      // Umgekehrt dasselbe wie beim SHT3x: nur einer der beiden.
                      shtAn: event.target.checked ? false : sensoren.shtAn,
                    })
                  }
                />{" "}
                <T>Temperatur und Luftfeuchte (DHT22)</T>
              </span>
              {sensoren.dhtAn && (
                <input
                  type="text"
                  value={sensoren.dhtPin}
                  onChange={(event) =>
                    setSensoren({ ...sensoren, dhtPin: event.target.value })
                  }
                />
              )}
            </label>
            <label className="field">
              <span className="label">
                <input
                  type="checkbox"
                  checked={sensoren.shtAn}
                  onChange={(event) =>
                    setSensoren({
                      ...sensoren,
                      shtAn: event.target.checked,
                      // **Beide Klimasensoren gleichzeitig lehnt die Firmware ab**: sie
                      // melden dieselben Groessen, und in der Anlage gewinnt still einer.
                      // Hier abzuwaehlen ist freundlicher als eine Fehlermeldung nach dem
                      // Schreiben.
                      dhtAn: event.target.checked ? false : sensoren.dhtAn,
                    })
                  }
                />{" "}
                <T>Temperatur und Luftfeuchte (SHT3x / M5Stack ENV II+III)</T>
              </span>
              {sensoren.shtAn && (
                <>
                  <input
                    type="text"
                    value={sensoren.shtSda}
                    onChange={(event) =>
                      setSensoren({ ...sensoren, shtSda: event.target.value })
                    }
                  />
                  <input
                    type="text"
                    value={sensoren.shtScl}
                    onChange={(event) =>
                      setSensoren({ ...sensoren, shtScl: event.target.value })
                    }
                  />
                  <span className="hint small muted">
                    <T>SDA und SCL — am Grove-Stecker des Atom Lite 26 und 32</T>
                  </span>
                </>
              )}
            </label>
            <label className="field">
              <span className="label">
                <input
                  type="checkbox"
                  checked={sensoren.soilAn}
                  onChange={(event) =>
                    setSensoren({ ...sensoren, soilAn: event.target.checked })
                  }
                />{" "}
                Substratfeuchte
              </span>
              {sensoren.soilAn && (
                <>
                  <input
                    type="text"
                    value={sensoren.soilPin}
                    onChange={(event) =>
                      setSensoren({ ...sensoren, soilPin: event.target.value })
                    }
                  />
                  <span className="hint">
                    <T>
                      Nur GPIO 32 bis 39. An anderen Anschlüssen misst der Sensor am
                      Schreibtisch und schweigt im Betrieb — der Knoten weist sie deshalb
                      ab.
                    </T>
                  </span>
                </>
              )}
            </label>
          </div>

          <div className="form-grid">
            <label className="field">
              <span className="label">
                <input
                  type="checkbox"
                  checked={sensoren.weightAn}
                  onChange={(event) =>
                    setSensoren({ ...sensoren, weightAn: event.target.checked })
                  }
                />{" "}
                <T>Gewicht (Wägezelle am HX711)</T>
              </span>
              {sensoren.weightAn && (
                <>
                  <input
                    type="text"
                    value={sensoren.weightDout}
                    onChange={(event) =>
                      setSensoren({ ...sensoren, weightDout: event.target.value })
                    }
                  />
                  <span className="hint">
                    <T>Datenleitung (DOUT) des HX711.</T>
                  </span>
                  <input
                    type="text"
                    value={sensoren.weightSck}
                    onChange={(event) =>
                      setSensoren({ ...sensoren, weightSck: event.target.value })
                    }
                  />
                  <span className="hint">
                    <T>
                      Taktleitung (SCK). Muss ein Anschluss sein, der ausgeben kann — GPIO
                      34 bis 39 können das nicht.
                    </T>
                  </span>
                  <span className="hint">
                    <T>
                      Vier 50-kg-Halbbrücken gehören zu einer vollen Brücke verschaltet.
                      Eine einzelne Zelle allein liefert keinen brauchbaren Wert.
                    </T>
                  </span>
                </>
              )}
            </label>
          </div>

          <h4 className="small">
            <T>Schaltkanäle</T>
          </h4>
          <p className="small muted">
            <T>
              Nur für Knoten, die etwas schalten. Ein reiner Messknoten hat keine — das ist
              kein Mangel.
            </T>
          </p>
          {aktoren.map((aktor, index) => (
            <div className="form-grid" key={index}>
              <label className="field">
                <span className="label">Geräte-Kennung</span>
                <input
                  type="text"
                  value={aktor.id}
                  onChange={(event) => {
                    const naechste = [...aktoren];
                    naechste[index] = { ...aktor, id: event.target.value };
                    setAktoren(naechste);
                  }}
                />
                <span className="hint">
                  <T>
                    Muss mit der Kennung des Geräts in der Anlage übereinstimmen, sonst
                    gehen die Schaltbefehle ins Leere.
                  </T>
                </span>
              </label>
              <label className="field">
                <span className="label">Anschluss</span>
                <input
                  type="text"
                  value={aktor.pin}
                  onChange={(event) => {
                    const naechste = [...aktoren];
                    naechste[index] = { ...aktor, pin: event.target.value };
                    setAktoren(naechste);
                  }}
                />
              </label>
              <div className="actions">
                <button
                  className="danger"
                  onClick={() => setAktoren(aktoren.filter((_, i) => i !== index))}
                >
                  Entfernen
                </button>
              </div>
            </div>
          ))}
          <div className="actions">
            <button
              onClick={() =>
                setAktoren([
                  ...aktoren,
                  AKTOR_VORLAGE[aktoren.length] ?? {
                    id: "",
                    art: "relay",
                    pin: "",
                    ledc: "-1",
                    rollen: "-",
                  },
                ])
              }
              disabled={aktoren.length >= 8}
            >
              <T>Schaltkanal hinzufügen</T>
            </button>
          </div>

          {einrichtFehler && <p className="notice error">{einrichtFehler}</p>}
          <div className="actions">
            <button
              className="primary"
              onClick={schreiben}
              disabled={einrichten || !nodeId.trim() || !hubAdresse.trim()}
            >
              {einrichten ? "Wird eingerichtet …" : "Einrichten"}
            </button>
          </div>
        </>
      )}

      {/* ── 4. Ergebnis und Bestätigung ─────────────────────────────────────────── */}
      {ergebnis && (
        <Ergebnis
          ergebnis={ergebnis}
          bestaetigt={bestaetigt}
          knoten={angelegt}
          ausgabe={ausgabe}
          mitlesen={mitlesen}
          onLesen={lesen}
          soilAn={sensoren.soilAn}
          weightAn={sensoren.weightAn}
          onKalibrieren={(schluessel, wert) => {
            if (!gewaehlt) return;
            void api
              .provisionBoard(gewaehlt, {
                node_id: ergebnis.node_id,
                values: { "mqtt.host": hubAdresse.trim(), [schluessel]: String(wert) },
              })
              .then(setErgebnis)
              .catch((problem: unknown) => setEinrichtFehler(fehlertext(problem)));
          }}
        />
      )}
    </section>
  );
}

/**
 * Was nach dem Einrichten zu sehen ist.
 *
 * **Die Sofortkontrolle ersetzt jede Anleitung** (WP-166c): solange das Kabel noch am Hub
 * haengt, laufen die Messwerte im selben Fenster mit. Ein falsch gestecktes Kabel faellt
 * dort auf und nicht drei Tage spaeter im Zelt.
 */
function Ergebnis({
  ergebnis,
  bestaetigt,
  knoten,
  ausgabe,
  mitlesen,
  onLesen,
  soilAn,
  weightAn,
  onKalibrieren,
}: {
  ergebnis: ProvisionResult;
  bestaetigt: boolean;
  knoten: NodeInfo | undefined;
  ausgabe: string[];
  mitlesen: boolean;
  onLesen: (sekunden?: number) => Promise<string[]>;
  soilAn: boolean;
  weightAn: boolean;
  onKalibrieren: (schluessel: string, wert: number) => void;
}) {
  const [rohwert, setRohwert] = useState<number | null>(null);
  const [kalibrierHinweis, setKalibrierHinweis] = useState<string | null>(null);
  const [bekanntesGewicht, setBekanntesGewicht] = useState("10");
  const kasten = useRef<HTMLPreElement>(null);

  useEffect(() => {
    // Immer die letzte Zeile im Blick — sonst muss bei jedem neuen Wert gescrollt werden.
    if (kasten.current) kasten.current.scrollTop = kasten.current.scrollHeight;
  }, [ausgabe]);

  const messen = (schluessel: string, was: string, quelle = "Substratfeuchte") => {
    setKalibrierHinweis(null);
    void onLesen(5).then((zeilen) => {
      const werte = zeilen
        .map((zeile) => rohwertAusZeile(zeile, quelle))
        .filter((wert): wert is number => wert !== null);
      if (werte.length === 0) {
        setKalibrierHinweis(
          "Kein Rohwert in der Ausgabe. Ist der Sensor eingeschaltet und angeschlossen?",
        );
        return;
      }
      // Der Mittelwert statt des letzten Werts: der ESP32-Wandler rauscht um einige Zähler.
      const mittel = Math.round(werte.reduce((a, b) => a + b, 0) / werte.length);
      setRohwert(mittel);
      onKalibrieren(schluessel, mittel);
      setKalibrierHinweis(`${was}: ${mittel} übernommen.`);
    });
  };

  return (
    <>
      <h3 className="small">
        <T>4. Angekommen?</T>
      </h3>
      {ergebnis.errors.length > 0 && (
        <div className="notice error">
          {ergebnis.errors.map((fehler, index) => (
            <p key={index} style={{ margin: 0 }}>
              {fehler}
            </p>
          ))}
        </div>
      )}
      {ergebnis.missing.length > 0 && (
        <div className="notice">
          <p style={{ margin: 0 }}>
            <T>Der Knoten meldet, dass ihm noch etwas fehlt:</T>
          </p>
          {ergebnis.missing.map((eintrag, index) => (
            <p key={index} className="small" style={{ margin: 0 }}>
              {eintrag}
            </p>
          ))}
        </div>
      )}
      <p className="small">
        {bestaetigt ? (
          <strong>
            <T>Der Knoten hat sich bei der Anlage gemeldet. Das Kabel kann ab.</T>
          </strong>
        ) : (
          <T>
            Eingerichtet. Die Anlage wartet jetzt darauf, dass sich der Knoten über das WLAN
            meldet — erst das ist die Bestätigung. Das Kabel darf so lange stecken bleiben.
          </T>
        )}
      </p>
      {knoten?.mac_address && (
        <p className="small muted">
          {knoten.name} · <code>{knoten.mac_address}</code>
        </p>
      )}

      <h4 className="small">
        <T>Was das Gerät gerade sagt</T>
      </h4>
      <pre
        ref={kasten}
        className="small"
        style={{ maxHeight: 220, overflow: "auto", whiteSpace: "pre-wrap" }}
      >
        {ausgabe.length > 0 ? ausgabe.join("\n") : "—"}
      </pre>
      <div className="actions">
        <button onClick={() => void onLesen(3)} disabled={mitlesen}>
          {mitlesen ? "Liest mit …" : "Mitlesen"}
        </button>
      </div>

      {soilAn && (
        <>
          <h4 className="small">
            <T>Feuchtesensor abgleichen</T>
          </h4>
          <p className="small muted">
            <T>
              Solange das Kabel steckt, geht das hier — sonst braucht es dafür eine Konsole
              und einen neuen Firmware-Bau. Der Sensor wird einmal an der Luft und einmal im
              Wasser gemessen; nur bis zur Markierung eintauchen.
            </T>
          </p>
          {rohwert !== null && (
            <p className="small muted">
              <T>Zuletzt gemessen:</T> {rohwert}
            </p>
          )}
          {kalibrierHinweis && <p className="notice">{kalibrierHinweis}</p>}
          <div className="actions">
            <button onClick={() => messen("sensor.soil.raw_dry", "An der Luft")}>
              <T>An der Luft</T>
            </button>
            <button onClick={() => messen("sensor.soil.raw_wet", "Im Wasser")}>
              <T>Im Wasser</T>
            </button>
          </div>
        </>
      )}

      {weightAn && (
        <>
          <h4 className="small">
            <T>Waage abgleichen</T>
          </h4>
          <p className="small muted">
            <T>
              Zuerst die leere Waage tarieren, dann ein Gewicht auflegen, dessen Masse du
              kennst. Ohne beides veröffentlicht der Knoten nichts — eine Zahl in Kilogramm
              sieht plausibel aus, auch wenn sie es nicht ist.
            </T>
          </p>
          {kalibrierHinweis && <p className="notice">{kalibrierHinweis}</p>}
          <div className="actions">
            <button onClick={() => messen("sensor.weight.raw_zero", "Leer", "Waage")}>
              <T>Leer tarieren</T>
            </button>
          </div>
          <div className="form-grid">
            <label className="field">
              <span className="label">
                <T>Bekanntes Gewicht in kg</T>
              </span>
              <input
                type="text"
                value={bekanntesGewicht}
                onChange={(event) => setBekanntesGewicht(event.target.value)}
              />
            </label>
          </div>
          <div className="actions">
            <button
              onClick={() => {
                const kilo = Number(bekanntesGewicht.replace(",", "."));
                if (!Number.isFinite(kilo) || kilo <= 0) {
                  setKalibrierHinweis("Bitte ein Gewicht grösser als null eintragen.");
                  return;
                }
                onKalibrieren("sensor.weight.known_kg", kilo);
                messen("sensor.weight.raw_known", `Bei ${kilo} kg`, "Waage");
              }}
            >
              <T>Gewicht liegt auf</T>
            </button>
          </div>
        </>
      )}
    </>
  );
}
