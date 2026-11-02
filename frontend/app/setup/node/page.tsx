"use client";

// Einen Node im Browser in Betrieb nehmen (WP-186b, ADR-0026).
//
// **Nur in der Cloud-Variante.** In einer lokalen Anlage gibt es den Hub-Weg
// (`/setup`, WP-166): dort steckt das Board am selben Rechner wie das Backend, und der
// Erstflash laeuft ueber `drivers/esp32_serial.py`. Diese Seite ist fuer den anderen Fall —
// ein Kunde in Form B hat keinen Hub, und ein Backend im Rechenzentrum erreicht kein
// `/dev/ttyUSB*`. Zwei Wege fuer dieselbe Sache waeren sonst zwei Wege, die man beide pflegen
// und beide erklaeren muss.

import Link from "@/components/CompanionLink";
import { useCallback, useState, useSyncExternalStore } from "react";

import { api } from "@/lib/api";
import { usePolling } from "@/lib/hooks";
import { flashFactoryImage, type FlashProgress } from "@/lib/nodeFlash";
import { NodeSetup, parseMacFromBanner, reportOk, type SetupReport } from "@/lib/nodeSetup";
import { SerialConsole, serialSupportStabil, type SerialSupport } from "@/lib/webserial";

type Phase = "bereit" | "flasht" | "richtet-ein" | "fertig";

/** Punktgetrennte Versionen zahlenweise vergleichen — `1.10.0` ist neuer als `1.9.0`. */
function vergleicheVersionen(a: string, b: string): number {
  const teileA = a.split(".").map((n) => Number.parseInt(n, 10) || 0);
  const teileB = b.split(".").map((n) => Number.parseInt(n, 10) || 0);
  for (let i = 0; i < Math.max(teileA.length, teileB.length); i += 1) {
    const unterschied = (teileA[i] ?? 0) - (teileB[i] ?? 0);
    if (unterschied !== 0) return unterschied;
  }
  return 0;
}

/** Welcher Klimasensor am Board haengt. **Keine Mehrfachauswahl** (WP-220): DHT22 und
 *  SHT3x melden beide `temperature` und `humidity`, und in der Anlage gewinnt still einer
 *  von beiden. Die Firmware weist die Kombination ab. */
type Klimasensor = "keiner" | "sht3x" | "dht22";

interface Felder {
  nodeId: string;
  grow: string;
  /** `node.source` — die Zone oder Node-ID, unter der die Messwerte stehen.
   *
   *  **Sie fehlte hier** (WP-221). Der Node nennt sie beim Start unter „fehlt"; gelesen hat
   *  das niemand, weil die serielle Leitung nach dem Einrichten niemand mehr aufmacht. */
  quelle: string;
  wifiSsid: string;
  wifiPass: string;
  sensor: Klimasensor;
  /** SDA/SCL des I2C-Busses bzw. die Datenleitung des DHT22 — Vorgaben: der Grove-Stecker
   *  des M5Stack Atom Lite (26/32) und GPIO4 am NodeMCU. */
  shtSda: string;
  shtScl: string;
  dhtPin: string;
  /** Der M5Stack-NCIR-Sensor (MLX90614, Blatttemperatur) — **kein `Klimasensor`**: er
   *  meldet `leaf_temperature`, nicht `temperature`/`humidity`, und steht darum neben
   *  SHT3x/DHT22, nicht in derselben Auswahl (core/node_config.cpp erlaubt genau das). Auf
   *  demselben I2C-Bus wie SHT3x muss er dieselben zwei Pins nehmen — deshalb dieselbe
   *  Vorgabe 26/32. */
  ncirEnabled: boolean;
  ncirSda: string;
  ncirScl: string;
}

export default function NodeSetupPage() {
  // **`intervalMs = 0` heisst „einmal laden".** Beides aendert sich innerhalb einer
  // Einrichtung nicht, und `setState` im Effekt verbietet der Linter zu Recht.
  const { data: health } = usePolling(() => api.health(), 0);
  const { data: alleReleases } = usePolling(() => api.firmwareReleases(), 0);
  // **Was aufs Board gehört, sagt die Anlage** (WP-211) — MQTT oder API, und die Adresse
  // dazu. Der Browser kennt nur die Adresse der Oberfläche, und die ist nicht immer
  // dieselbe.
  const { data: transport } = usePolling(() => api.nodeTransport(), 0);

  const [gewaehlteRelease, setGewaehlteRelease] = useState("");
  const [phase, setPhase] = useState<Phase>("bereit");
  const [fortschritt, setFortschritt] = useState<FlashProgress | null>(null);
  const [protokoll, setProtokoll] = useState<string[]>([]);
  const [fehler, setFehler] = useState<string | null>(null);
  const [bericht, setBericht] = useState<SetupReport | null>(null);
  const [macs, setMacs] = useState<{ rom: string | null; banner: string | null } | null>(
    null,
  );
  const [angemeldet, setAngemeldet] = useState<{
    nodeId: string;
    kennungBeibehalten: boolean;
  } | null>(null);
  const [felder, setFelder] = useState<Felder>({
    nodeId: "",
    grow: "001",
    quelle: "canopy",
    wifiSsid: "",
    wifiPass: "",
    // **Vorgabe SHT3x**, nicht DHT22: die M5Stack-Einheiten ENV II/III sind das, was an
    // einem Atom Lite ohne Loeten steckt, und dieser Weg richtet ueberwiegend Atoms ein.
    sensor: "sht3x",
    shtSda: "26",
    shtScl: "32",
    dhtPin: "4",
    ncirEnabled: false,
    ncirSda: "26",
    ncirScl: "32",
  });

  // **Abgeleitet, nicht als Zustand gehalten.** Beides waere sonst eine Kopie, die veraltet,
  // sobald sich die Quelle aendert — und der Linter verbietet genau dafuer `setState` im
  // Effekt (`react-hooks/set-state-in-effect`).
  // **Die neueste zuerst.** Der Endpunkt sortiert aufsteigend (`order_by(target, version)`),
  // und die Seite waehlt den ersten Eintrag vor — ohne diese Umkehr staende dort die
  // **aelteste** Firmware. Man flasht, alles laeuft durch, und nichts wird besser.
  //
  // Verglichen wird zahlenweise, nicht als Text: sonst stuende `1.9.0` hinter `1.10.0`.
  // Dieselbe Ordnung benutzt der Node, um zu entscheiden, ob ein Release ein Update ist.
  const releases = (alleReleases ?? [])
    .filter((r) => r.has_factory_image)
    .sort((a, b) => vergleicheVersionen(b.version, a.version));
  const releaseId = gewaehlteRelease !== "" ? gewaehlteRelease : (releases[0]?.id ?? "");

  // **Ein externer Wert, kein Zustand** — und darum `useSyncExternalStore` statt eines
  // Effekts. Auf dem Server gibt es kein `navigator`; der Schnappschuss dort ist `null`, und
  // die Seite entscheidet erst im Browser, ob sie „geht nicht" sagt. Ein Effekt mit
  // `setState` waere hier das, was der Linter zu Recht ablehnt, und eine Auswertung waehrend
  // des Renderns ergaebe einen Hydrations-Unterschied.
  const support = useSyncExternalStore<SerialSupport | null>(
    () => () => {},
    serialSupportStabil,
    () => null,
  );

  const log = useCallback((zeile: string) => {
    setProtokoll((bisher) => [...bisher.slice(-200), zeile]);
  }, []);

  const starten = useCallback(async () => {
    setFehler(null);
    setBericht(null);
    setMacs(null);
    setAngemeldet(null);
    setAngemeldet(null);
    setProtokoll([]);

    const release = releases.find((r) => r.id === releaseId);
    if (release === undefined) {
      setFehler("Keine Firmware mit Factory-Image ausgewaehlt.");
      return;
    }
    // **Abbrechen, bevor geflasht wird, nicht danach** (WP-211). Fehlt der Anlage die
    // Adresse, unter der ein Node sie erreicht, käme ein Board heraus, das läuft, in kein
    // Netz redet und nichts meldet — schlimmer als ein Board, das noch leer ist.
    if (transport === null) {
      setFehler("Die Anlage hat noch nicht gesagt, wie ein Node sie erreicht.");
      return;
    }
    if (transport.problem !== null) {
      setFehler(transport.problem);
      return;
    }

    let konsole: SerialConsole | null = null;
    try {
      setPhase("flasht");
      log(`Factory-Image holen: ${release.target} ${release.version}`);
      const image = await api.firmwareFactoryImage(release.id);
      log(`${image.length} Byte geladen. Board auswaehlen …`);

      const ergebnis = await flashFactoryImage(image, {
        onProgress: setFortschritt,
        onLog: log,
      });
      log(`Chip: ${ergebnis.chip}${ergebnis.mac ? `, MAC ${ergebnis.mac}` : ""}`);

      // **Denselben Port wieder öffnen.** Das Flashen hat ihn freigegeben; ein zweites
      // `requestPort()` fragte den Benutzer noch einmal — an einer Stelle, an der er nicht
      // versteht, warum.
      setPhase("richtet-ein");
      konsole = await SerialConsole.oeffnenAn(ergebnis.port);

      // **In die Anwendung starten, nicht in den Bootloader.** Nach dem Schreiben haengt es
      // an der Endlage von DTR/RTS, was der Chip tut; esptool hinterlaesst sie nicht
      // zwangslaeufig so, wie die Anwendung sie braucht.
      await konsole.starteAnwendung();
      log("Board zurueckgesetzt, warte auf die Firmware …");

      const setup = new NodeSetup(konsole);
      // **Erst lesen, dann schreiben.** `LIST` ist der Beleg, dass die frisch geschriebene
      // Firmware laeuft und das Einrichtungsprotokoll spricht — und es faengt die lange
      // Frist ab, in der der Node nach dem Start im WLAN-Versuch haengt.
      //
      // Der Bericht wird mitgegeben, damit **jede** Zeile im Protokoll steht: bleibt die
      // Antwort aus, ist der Unterschied zwischen „nichts kam" und „das Falsche kam" der
      // einzige, der weiterhilft.
      const start: SetupReport = {
        applied: {},
        errors: [],
        missing: [],
        problems: [],
        saved: false,
        logLines: [],
      };
      try {
        const vorher = await setup.readAll(start);
        log(`Node meldet sich, ${Object.keys(vorher).length} Felder gelesen.`);
      } finally {
        for (const zeile of start.logLines) log(`< ${zeile}`);
      }

      const werte: Record<string, string> = {
        "node.id": felder.nodeId.trim(),
        "node.grow": felder.grow.trim(),
        "wifi.ssid": felder.wifiSsid,
        // **`wifi.password`, nicht `wifi.pass`.** Die Firmware kennt nur den langen Namen
        // (`core/node_config.cpp`); der kurze `wifi.pw` ist der NVS-Schluessel und nicht
        // Teil des Protokolls. Mit dem falschen Namen antwortete der Node mit ERR, `SAVE`
        // lief trotzdem durch, und der Node stand mit SSID und **ohne Passwort** da — er
        // kam in kein WPA-Netz und meldete „kein WLAN" (2026-09-06).
        "wifi.password": felder.wifiPass,
        // **`node.source` gehoert dazu** (WP-221): ohne sie weiss die Anlage nicht, welcher
        // Zone die Werte dieses Nodes gehoeren.
        "node.source": felder.quelle.trim(),
        // **Was die Anlage über sich weiß, kommt von der Anlage** (WP-211).
        //
        // Hier stand `"api.host": window.location.hostname` fest verdrahtet. Das war unter
        // ADR-0026 richtig, weil es genau einen Weg gab; mit dem Schalter MQTT/API wären es
        // zwei Fassungen derselben Frage geworden — und der Browser kennt nur die Adresse
        // der Oberfläche. In Form A ist das nicht der Broker, und hinter einem Reverse
        // Proxy ist es auch nicht der API-Port.
        ...(transport?.settings ?? {}),
        // **Der Sensor zuletzt, und die Pins vor dem Einschalten.** Die Firmware prueft beim
        // Einschalten, ob die Leitungen taugen; andersherum scheiterte ein richtig gemeinter
        // Wert an der eigenen Pruefung (dieselbe Reihenfolge wie im Hub-Assistenten).
        ...(felder.sensor === "sht3x"
          ? {
              "sensor.sht.sda": felder.shtSda,
              "sensor.sht.scl": felder.shtScl,
              "sensor.sht.enabled": "1",
            }
          : {}),
        ...(felder.sensor === "dht22"
          ? { "sensor.dht.pin": felder.dhtPin, "sensor.dht.enabled": "1" }
          : {}),
        ...(felder.ncirEnabled
          ? {
              "sensor.ncir.sda": felder.ncirSda,
              "sensor.ncir.scl": felder.ncirScl,
              "sensor.ncir.enabled": "1",
            }
          : {}),
      };
      const gesetzt = Object.fromEntries(
        Object.entries(werte).filter(([, wert]) => wert !== ""),
      );
      const ergebnisBericht = await setup.apply(gesetzt);
      setBericht(ergebnisBericht);

      const bannerMac = ergebnisBericht.logLines
        .map(parseMacFromBanner)
        .find((m): m is string => m !== null);
      setMacs({ rom: ergebnis.mac, banner: bannerMac ?? null });

      // **Anmelden erst nach dem Speichern.** Ein Eintrag fuer ein Board, dessen
      // Konfiguration nicht angekommen ist, hiesse „beschrieben, wartet auf Meldung" — und
      // es wartete nie. Scheitert das Anmelden, bleibt der Node trotzdem eingerichtet; das
      // sagt die Bilanz, statt den ganzen Vorgang als gescheitert auszugeben.
      if (ergebnisBericht.saved) {
        try {
          const antwort = await api.registerNode({
            node_id: felder.nodeId.trim(),
            mac_address: bannerMac ?? ergebnis.mac ?? undefined,
            // **Das Build-Ziel des Images, das wir gerade geschrieben haben** (WP-209).
            // Ohne es bliebe `Node.kind` auf `esp32` stehen, waehrend die Releases ihr
            // echtes Ziel tragen — und dann passt zu diesem Node nie eine Version.
            target: releases.find((r) => r.id === releaseId)?.target,
          });
          setAngemeldet({
            nodeId: antwort.node_id,
            kennungBeibehalten: antwort.kennung_beibehalten,
          });
          log(`In dieser Anlage angemeldet als ${antwort.node_id}.`);

          // **Das Token entsteht erst jetzt und geht sofort auf den Node.**
          //
          // Erst jetzt, weil es einen Node braucht, den es vorher nicht gab. Und in einem
          // zweiten Schreibvorgang, weil die Reihenfolge sonst nicht ehrlich wäre: der
          // Server merkt sich nur den Hash, den Klartext gibt es **einmal**. Wer ihn hier
          // verliert, erzeugt ein neues — der Node bekäme sonst ein Geheimnis, das die
          // Anlage nicht kennt, und läge auf `401`, ohne dass es jemandem auffiele.
          const token = await api.createNodeToken(antwort.node_id);
          // **Dasselbe Geheimnis, zwei Wege** (WP-213, ADR-0028). Am Broker heisst der Node
          // wie seine Kennung und weist sich mit seinem Token aus; über HTTPS steht es im
          // Kopf `X-Node-Token`. Kein zweites Geheimnis je Node — ein zweites hätte einen
          // zweiten Lebenszyklus, und der zweite ist der, den man beim Rotieren vergisst.
          //
          // **Nach den Werten der Anlage**, nicht davor: dort steht das **gemeinsame**
          // Konto (`/provisioning/node-transport`), und diese Zeilen sollen es ersetzen.
          const tokenBericht = await setup.apply({
            "node.token": token.token,
            "mqtt.user": antwort.node_id,
            "mqtt.password": token.token,
          });
          if (tokenBericht.saved) {
            log("Zugangsdaten auf den Node geschrieben.");
          } else {
            log(
              `Das Token konnte nicht gespeichert werden: ${tokenBericht.errors.join("; ")}`,
            );
          }

          // **Erst der Neustart macht die Einrichtung wirksam.** Die Firmware quittiert mit
          // „OK gespeichert — REBOOT uebernimmt sie": die Werte stehen im NVS, der laufende
          // Node arbeitet weiter mit denen im Speicher. Ohne diesen Schritt lief die
          // Einrichtung sauber durch, und der Node meldete danach „kein WLAN" — mit den
          // Werkswerten, die er nie abgelegt hatte (2026-09-06). Der Hub-Weg startet ihn
          // seit jeher neu; im Browser fehlte es.
          const nachStart: SetupReport = {
            applied: {},
            errors: [],
            missing: [],
            problems: [],
            saved: false,
            logLines: [],
          };
          const neueMac = await setup.rebootAndReadMac(15000, nachStart);
          for (const zeile of nachStart.logLines) log(`< ${zeile}`);
          log(
            neueMac !== null
              ? `Neu gestartet, meldet sich als ${neueMac}.`
              : "Neu gestartet — der Banner kam nicht innerhalb von 15 s.",
          );
        } catch (problem) {
          log(
            `Anmelden in der Anlage fehlgeschlagen: ` +
              `${problem instanceof Error ? problem.message : String(problem)}`,
          );
        }
      }
      setPhase("fertig");
    } catch (problem) {
      setFehler(problem instanceof Error ? problem.message : String(problem));
      setPhase("bereit");
    } finally {
      // **Die Leitung wieder freigeben.** Ein Port mit gehaltenem Reader laesst sich nicht
      // erneut oeffnen, und fuer den Benutzer sieht das aus, als sei das Board verschwunden.
      if (konsole !== null) {
        try {
          await konsole.schliessen();
        } catch {
          // Ein Board, das im selben Moment abgezogen wird, ist kein Fehler dieses Vorgangs.
        }
      }
    }
  }, [felder, log, releaseId, releases, transport]);

  // ── Was diese Seite nicht kann, sagt sie, statt einen Knopf anzubieten ──────────

  if (health !== null && !health.public_instance) {
    return (
      <main className="card">
        <h1>Node einrichten</h1>
        <p className="notice">
          Diese Anlage laeuft lokal. Ein Board wird hier ueber den Hub eingerichtet — er
          steht im selben Netz und hat die USB-Buchse.
        </p>
        <p className="small muted">
          Der Weg im Browser ist fuer Anlagen im Rechenzentrum gebaut, wo es keine
          USB-Buchse gibt (ADR-0026). Ihn hier zusaetzlich anzubieten hiesse, zwei Wege fuer
          dieselbe Sache zu pflegen.
        </p>
        <p className="actions">
          <Link className="primary" href="/setup">
            Zur Einrichtung
          </Link>
        </p>
      </main>
    );
  }

  if (support !== null && !support.supported) {
    return (
      <main className="card">
        <h1>Node einrichten</h1>
        <p className="notice error">{support.grund}</p>
        <p className="small muted">{support.hinweis}</p>
      </main>
    );
  }

  const laeuft = phase === "flasht" || phase === "richtet-ein";

  return (
    <main className="card">
      <h1>Node einrichten</h1>
      <p className="small muted">
        Steck das Board mit einem <strong>Datenkabel</strong> an — ein reines Ladekabel
        laedt, uebertraegt aber nichts, und das Board leuchtet dabei genauso.
      </p>

      {releases.length === 0 ? (
        <p className="notice">
          Im Katalog liegt keine Firmware mit Factory-Image. Ein Update-Image genuegt hier
          nicht: ein leeres Board braucht Bootloader und Partitionstabelle mit.
        </p>
      ) : (
        <div className="form-grid">
          <label>
            Firmware
            <select
              value={releaseId}
              onChange={(e) => setGewaehlteRelease(e.target.value)}
              disabled={laeuft}
            >
              {releases.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.target} {r.version}
                </option>
              ))}
            </select>
          </label>
          <label>
            Kennung des Nodes <span className="small muted">(nötig)</span>
            <input
              value={felder.nodeId}
              onChange={(e) => setFelder({ ...felder, nodeId: e.target.value })}
              placeholder="node-zelt-a"
              disabled={laeuft}
            />
          </label>
          <label>
            Grow
            <input
              value={felder.grow}
              onChange={(e) => setFelder({ ...felder, grow: e.target.value })}
              disabled={laeuft}
            />
          </label>
          <label>
            Zone der Messwerte
            <input
              value={felder.quelle}
              onChange={(e) => setFelder({ ...felder, quelle: e.target.value })}
              placeholder="canopy"
              disabled={laeuft}
            />
          </label>
          <label>
            Sensor am Board
            <select
              value={felder.sensor}
              onChange={(e) =>
                setFelder({ ...felder, sensor: e.target.value as Klimasensor })
              }
              disabled={laeuft}
            >
              <option value="sht3x">
                Temperatur + Feuchte am I²C-Bus (SHT3x, M5Stack ENV II/III)
              </option>
              <option value="dht22">Temperatur + Feuchte am Draht (DHT22)</option>
              <option value="keiner">noch keiner</option>
            </select>
          </label>
          {felder.sensor === "sht3x" && (
            <label>
              SDA und SCL{" "}
              <span className="small muted">(Grove am Atom Lite: 26 und 32)</span>
              <span className="row">
                <input
                  value={felder.shtSda}
                  onChange={(e) => setFelder({ ...felder, shtSda: e.target.value })}
                  disabled={laeuft}
                />
                <input
                  value={felder.shtScl}
                  onChange={(e) => setFelder({ ...felder, shtScl: e.target.value })}
                  disabled={laeuft}
                />
              </span>
            </label>
          )}
          {felder.sensor === "dht22" && (
            <label>
              Datenleitung des DHT22
              <input
                value={felder.dhtPin}
                onChange={(e) => setFelder({ ...felder, dhtPin: e.target.value })}
                disabled={laeuft}
              />
            </label>
          )}
          <label>
            <input
              type="checkbox"
              checked={felder.ncirEnabled}
              onChange={(e) => setFelder({ ...felder, ncirEnabled: e.target.checked })}
              disabled={laeuft}
            />{" "}
            Blatttemperatur (M5Stack NCIR, MLX90614)
          </label>
          {felder.ncirEnabled && (
            <label>
              SDA und SCL{" "}
              <span className="small muted">
                (Grove am Atom Lite: 26 und 32 — am selben I²C-Bus wie SHT3x, darum
                dieselben zwei Pins)
              </span>
              <span className="row">
                <input
                  value={felder.ncirSda}
                  onChange={(e) => setFelder({ ...felder, ncirSda: e.target.value })}
                  disabled={laeuft}
                />
                <input
                  value={felder.ncirScl}
                  onChange={(e) => setFelder({ ...felder, ncirScl: e.target.value })}
                  disabled={laeuft}
                />
              </span>
            </label>
          )}
          <label>
            WLAN-Name <span className="small muted">(nötig, 2,4 GHz)</span>
            <input
              value={felder.wifiSsid}
              onChange={(e) => setFelder({ ...felder, wifiSsid: e.target.value })}
              disabled={laeuft}
            />
          </label>
          <label>
            WLAN-Passwort
            <input
              type="password"
              value={felder.wifiPass}
              onChange={(e) => setFelder({ ...felder, wifiPass: e.target.value })}
              disabled={laeuft}
            />
          </label>
        </div>
      )}

      {/* **Der Node weiss es und niemand sieht es.** Er schreibt „ein reines 5-GHz-Netz
          sieht der ESP32 nicht" auf die serielle Leitung — genau die liest ein Kunde nie.
          Der Hinweis gehoert dorthin, wo der Name eingetippt wird, nicht dorthin, wo der
          Fehler auffaellt. */}
      <p className="small muted">
        Der Node funkt nur auf <strong>2,4 GHz</strong>. Die meisten Router senden beide
        Bänder unter einem Namen — dann passt es. Heißen sie getrennt (etwa
        <em>WLAN</em> und <em>WLAN-5G</em>), nimm den <strong>ohne</strong> 5G. Ein
        verstecktes Netz und ein Netz, das ausschließlich WPA3 spricht, findet er ebenfalls
        nicht.
      </p>

      <p className="actions">
        <button
          className="primary"
          onClick={() => void starten()}
          disabled={
            laeuft ||
            releases.length === 0 ||
            felder.nodeId.trim() === "" ||
            felder.wifiSsid.trim() === ""
          }
        >
          {phase === "flasht"
            ? "Schreibt …"
            : phase === "richtet-ein"
              ? "Richtet ein …"
              : "Board flashen und einrichten"}
        </button>
      </p>

      {fortschritt !== null && phase === "flasht" && (
        <p className="small">
          {Math.round(fortschritt.anteil * 100)} % — {fortschritt.geschrieben} von{" "}
          {fortschritt.gesamt} Byte
        </p>
      )}

      {fehler !== null && <p className="notice error">{fehler}</p>}

      {bericht !== null && (
        <section>
          <h2>Ergebnis</h2>
          {/* **Gespeichert **und** ohne abgelehnte Werte.** Nur `saved` zu prüfen war eine
              Erfolgsmeldung ohne Deckung: ein falsch benannter Schlüssel wird vom Node mit
              ERR quittiert, der Vorgang läuft weiter, `SAVE` gelingt — und die Kopfzeile
              stand auf Grün, während dem Node das WLAN-Passwort fehlte (2026-09-06). */}
          <p className={reportOk(bericht) ? "notice" : "notice error"}>
            {reportOk(bericht)
              ? "Gespeichert. Der Node startet mit dieser Konfiguration."
              : bericht.saved
                ? "Gespeichert — aber nicht vollständig: der Node hat Werte abgelehnt."
                : "Nicht gespeichert."}
          </p>

          {/* **Was der Node jetzt kann — und was nicht.**
              „Gespeichert" allein war eine Erfolgsmeldung ohne Deckung: sie stand auch
              dann da, wenn der Node diese Anlage gar nicht erreichen kann. Wer eine
              Einrichtung abschliesst, muss lesen koennen, was noch fehlt, ohne dafuer ein
              Arbeitspaket zu kennen. */}
          {bericht.saved && (
            <>
              <h3>Was der Node jetzt kann</h3>
              <ul className="small">
                <li>✓ Kennung: {angemeldet?.nodeId ?? felder.nodeId.trim()}</li>
                <li>✓ WLAN: {felder.wifiSsid.trim()}</li>
                <li>
                  {angemeldet !== null
                    ? "✓ In dieser Anlage angemeldet — er taucht in der Knotenliste auf."
                    : "✗ In dieser Anlage nicht angemeldet. Er ist eingerichtet und für die " +
                      "Anlage unsichtbar; das Protokoll nennt den Grund."}
                </li>
                <li>
                  {angemeldet !== null
                    ? "✓ Zugangsdaten geschrieben — er meldet sich verschlüsselt bei dieser " +
                      "Anlage und liefert seine Messwerte dorthin."
                    : "✗ Ohne Anmeldung in der Anlage gibt es auch keine Zugangsdaten — er " +
                      "würde abgewiesen."}
                </li>
                <li>
                  Bis der erste Wert ankommt, vergeht ein Messtakt (Vorgabe: zehn Sekunden)
                  — und der Node sendet erst, wenn seine Uhr über das Netz steht. Bleibt die
                  Liste danach leer, sagt seine eigene Ausgabe warum: er schreibt jeden
                  abgewiesenen Versuch auf die serielle Leitung.
                </li>
              </ul>
            </>
          )}

          {angemeldet?.kennungBeibehalten === true && (
            <p className="notice error">
              Dieses Board war der Anlage schon als <strong>{angemeldet.nodeId}</strong>{" "}
              bekannt und behält diese Kennung — „{felder.nodeId.trim()}“ wurde nicht
              übernommen. An einer Kennung hängen Messwerte, Aktoren und Topics; wer
              wirklich eine neue will, entfernt den Node zuerst.
            </p>
          )}
          {macs !== null && macs.rom !== null && macs.banner !== null && (
            <p className="small muted">
              {macs.rom === macs.banner
                ? `MAC ${macs.rom} — vor und nach dem Schreiben dieselbe.`
                : `Achtung: der Chip nannte ${macs.rom}, gestartet ist ${macs.banner}. ` +
                  `Haengen mehrere Boards am Rechner?`}
            </p>
          )}
          {bericht.errors.length > 0 && (
            <ul className="small">
              {bericht.errors.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          )}
          {bericht.missing.length > 0 && (
            <>
              <p className="small muted">Der Node vermisst noch:</p>
              <ul className="small">
                {bericht.missing.map((m) => (
                  <li key={m}>{m}</li>
                ))}
              </ul>
            </>
          )}
          {bericht.problems.length > 0 && (
            <>
              <p className="small muted">
                Widersprueche, die das Speichern verhindert haben:
              </p>
              <ul className="small">
                {bericht.problems.map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </ul>
            </>
          )}
        </section>
      )}

      {protokoll.length > 0 && (
        <details>
          <summary className="small muted">Protokoll ({protokoll.length} Zeilen)</summary>
          <pre className="small">{protokoll.join("\n")}</pre>
        </details>
      )}
    </main>
  );
}
