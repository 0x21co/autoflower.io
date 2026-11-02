// Ein Board aus dem Browser flashen (WP-186b, ADR-0026).
//
// **Nur der dumme Teil, und das ist Absicht.** Geschrieben wird das Factory-Image aus dem
// Katalog — für jeden Kunden dasselbe, **ohne Geheimnis darin**. Vorgeflashte Nodes gibt es
// damit weiterhin nicht (ADR-0024): das Token entsteht danach im Browser und geht über die
// serielle Leitung auf den Node, nie in ein Image.
//
// **Warum `esptool-js` und nicht selbst geschrieben.** Der ROM-Bootloader des ESP32 spricht
// SLIP-gerahmte Pakete, braucht einen Stub-Loader, Kompression und eine MD5-Prüfung am Ende.
// Das nachzubauen wären einige hundert Zeilen Protokoll, die niemand hier prüfen kann — und
// die Leitlinie zu Abhängigkeiten (§5) fragt nach dem Gegenwert: hier ist er hoch. Es ist die
// Fassung von Espressif selbst, dieselbe, die hinter dem `esptool.py` auf dem Hub steht.
// Version gepinnt, Lockfile im Commit.

import { ESPLoader, Transport } from "esptool-js";

/** Adresse, an der ein Factory-Image beginnt. */
const FACTORY_OFFSET = 0x0;

/**
 * Die Rate, mit der geschrieben wird — **bewusst niedrig**.
 *
 * Am 2026-09-06 an einem NodeMCU mit CH340 (`VID 0x1a86 / PID 0x7523`) am Mac gemessen: mit
 * 921600 meldet esptool „Changed" und danach „No serial data received". Der Wechsel wird
 * abgesetzt, und ab da hoert keine Seite die andere. Der CH340 ist bei hohen Raten
 * unzuverlassig, und das ist genau der Adapter, der auf den billigen Boards sitzt.
 *
 * **Der Gewinn stuende ohnehin in keinem Verhaeltnis:** ein Factory-Image von 1,04 MB
 * komprimiert auf rund 650 KB, das sind bei 115200 gut anderthalb Minuten gegenueber etwa
 * zwanzig Sekunden. Fuer einen Vorgang, den ein Kunde **einmal je Node** durchfuehrt und bei
 * dem ein Fortschrittsbalken laeuft, ist die verlaessliche Rate die richtige. Ein Flash, der
 * bei jedem dritten Board abbricht, kostet mehr als jede Minute.
 */
const FLASH_BAUDRATE = 115200;

export interface FlashProgress {
  /** 0…1 */
  anteil: number;
  geschrieben: number;
  gesamt: number;
}

export interface FlashErgebnis {
  chip: string;
  /** Die MAC, die der ROM-Loader nennt — **vor** dem Start der Firmware. */
  mac: string | null;
  port: SerialPort;
}

/**
 * Wandelt die Rohdaten in die Form, die `esptool-js` erwartet.
 *
 * **Ein „binary string", kein Base64 und kein `Uint8Array`** — ein Zeichen je Byte. Das ist
 * die Schnittstelle der Bibliothek; wer hier `TextDecoder` benutzt, bekommt UTF-8-Ersatz-
 * zeichen und ein Image, das der Chip annimmt und das nicht startet. Genau die Sorte Fehler,
 * die aussieht wie ein kaputtes Board.
 */
function alsBinaerString(daten: Uint8Array): string {
  let ergebnis = "";
  const block = 0x8000;
  for (let i = 0; i < daten.length; i += block) {
    ergebnis += String.fromCharCode(...daten.subarray(i, i + block));
  }
  return ergebnis;
}

/**
 * Schreibt ein Factory-Image auf ein angestecktes Board.
 *
 * Der Port wird danach **freigegeben** und zurückgegeben. Die Einrichtung öffnet ihn selbst
 * wieder (`SerialConsole.oeffnenAn`) — so gehört die Leitung immer genau einer Stelle. Ihn
 * offen weiterzureichen war der erste Entwurf und der Grund, warum ein zweiter Versuch mit
 * „Failed to open serial port" scheiterte.
 */
export async function flashFactoryImage(
  image: Uint8Array,
  optionen: {
    port?: SerialPort;
    onProgress?: (fortschritt: FlashProgress) => void;
    onLog?: (zeile: string) => void;
  } = {},
): Promise<FlashErgebnis> {
  const port = optionen.port ?? (await navigator.serial.requestPort());

  // **Einen schon offenen Port zuerst schliessen.** `Transport.connect()` ruft
  // bedingungslos `device.open()`, und ein zweiter Aufruf auf einem offenen Port scheitert
  // mit „Failed to open serial port" — einer Meldung, die nach einem kaputten Board klingt
  // und einen Zustand dieser Seite beschreibt. Web Serial kennt kein `isOpen`; ein Port mit
  // `readable !== null` ist offen.
  if (port.readable !== null) {
    try {
      await port.close();
    } catch {
      // Haelt ihn ein anderes Programm (Arduino IDE, screen), hilft Schliessen ohnehin
      // nicht — dann scheitert `open()` gleich mit der Meldung, die das sagt.
    }
  }

  const transport = new Transport(port, false);
  const loader = new ESPLoader({
    transport,
    baudrate: FLASH_BAUDRATE,
    // **Der ROM-Loader spricht 115200, immer.** Eine höhere Schreibrate gilt erst, nachdem
    // der Stub läuft; wer beide gleichsetzt, bekommt beim ersten Sync ein stummes Board.
    romBaudrate: 115200,
    terminal: optionen.onLog
      ? {
          clean: () => {},
          writeLine: (daten: string) => optionen.onLog?.(daten),
          write: (daten: string) => optionen.onLog?.(daten),
        }
      : undefined,
  });

  try {
    const ergebnis = await schreiben(loader, image, port, optionen);
    // **Freigeben, bevor der Aufrufer die Leitung uebernimmt.** Er oeffnet sie selbst neu
    // fuer das Einrichtungsprotokoll; ein Port, den zwei Stellen halten, gehoert keiner.
    await leitungFreigeben(transport);
    return ergebnis;
  } catch (problem) {
    // **Die Leitung freigeben, bevor der Fehler weitergereicht wird.** Sonst bleibt der Port
    // offen, und der zweite Versuch scheitert daran, dass das Board „schon benutzt" ist —
    // eine Folgemeldung, die mit der eigentlichen Ursache nichts zu tun hat und den
    // Benutzer auf die falsche Faehrte schickt.
    try {
      await transport.disconnect();
    } catch {
      // Ein Board, das im selben Moment abgezogen wurde, ist kein Fehler dieses Vorgangs.
    }
    throw new Error(hinweisZu(problem), { cause: problem });
  }
}

/**
 * Die Meldung von esptool, ergänzt um das, was der Benutzer tun kann.
 *
 * **Der Originaltext bleibt stehen.** „No serial data received" ist die Wahrheit, nur eben
 * keine Handlungsanweisung — und eine Meldung, die den Grund verschweigt, schickt den
 * Benutzer zum Kabel, wenn es am Board liegt, oder umgekehrt.
 */
function hinweisZu(problem: unknown): string {
  const text = problem instanceof Error ? problem.message : String(problem);
  if (/no serial data received/i.test(text)) {
    return (
      `${text} — das Board hat den Chip erkannt und dann aufgehört zu antworten. ` +
      `Das ist fast immer die Verbindung: Datenkabel statt Ladekabel, direkt am Rechner ` +
      `statt am Hub, und bei einem CH340-Adapter hilft ein anderer USB-Anschluss. ` +
      `Zieh das Board einmal ab und stecke es neu an, bevor du es noch einmal versuchst.`
    );
  }
  // **Auch „Failed to open serial port".** Das ist die Meldung, die Chrome tatsächlich
  // liefert, wenn ein anderes Programm den Port hält — mein erstes Muster suchte nach
  // „already open" und traf sie nicht. Am 2026-09-06 lief jemand genau hinein: `screen` war
  // im Terminal offen, und die Seite sagte nur, dass etwas nicht ging.
  if (/already open|in use|locked|failed to open/i.test(text)) {
    return (
      `${text} — die serielle Leitung ist belegt. Der häufigste Grund ist ein anderes ` +
      `Programm: ein offenes \`screen\` im Terminal (beenden mit Strg-A, dann K, dann y), ` +
      `der Serial-Monitor der Arduino IDE oder PlatformIO. Zwei Programme können den Port ` +
      `nicht gleichzeitig haben. Hilft das nicht, lade die Seite neu.`
    );
  }
  return text;
}

async function schreiben(
  loader: ESPLoader,
  image: Uint8Array,
  port: SerialPort,
  optionen: { onProgress?: (fortschritt: FlashProgress) => void },
): Promise<FlashErgebnis> {
  const chip = await loader.main();
  const mac = await leseMac(loader);

  await loader.writeFlash({
    fileArray: [{ data: alsBinaerString(image), address: FACTORY_OFFSET }],
    flashSize: "keep",
    flashMode: "keep",
    flashFreq: "keep",
    // **Nicht löschen.** Ein Factory-Image bringt Bootloader, Partitionstabelle und
    // Anwendung mit; ein vollständiges Löschen kostet Minuten und nimmt obendrein das NVS
    // mit — also die Kennung, die ein zweites Einrichten desselben Boards behalten soll
    // (WP-177).
    eraseAll: false,
    compress: true,
    reportProgress: (_datei, geschrieben, gesamt) =>
      optionen.onProgress?.({
        anteil: gesamt > 0 ? geschrieben / gesamt : 0,
        geschrieben,
        gesamt,
      }),
  });

  // Zurücksetzen, damit die frisch geschriebene Firmware startet — danach spricht sie das
  // Einrichtungsprotokoll.
  await loader.after("hard_reset");
  return { chip, mac, port };
}

/**
 * Gibt die Leitung frei, die `esptool-js` haelt.
 *
 * **Ohne das ist der naechste Versuch verloren.** Der Transport haelt Reader und Writer und
 * laesst den Port offen; die Einrichtung danach bekaeme keinen eigenen Reader
 * (`readable.locked`), und ein zweiter Flash scheiterte an „Failed to open serial port".
 * Beides sieht nach einem Fehler am Board aus und ist einer dieser Seite.
 */
export async function leitungFreigeben(transport: Transport): Promise<void> {
  await transport.disconnect();
}

/**
 * Die MAC vom ROM-Loader.
 *
 * **Der erste von zwei Wegen zur MAC.** Der zweite ist das Startbanner der Firmware
 * (`parseMacFromBanner`). Dass beide dieselbe ergeben, ist der Beleg, dass das Board, das
 * gerade gestartet ist, dasselbe ist, das eben beschrieben wurde — bei mehreren angesteckten
 * Boards ist das keine Selbstverständlichkeit.
 *
 * Schlägt das Lesen fehl, ist das **kein** Grund, das Flashen abzubrechen: die MAC ist eine
 * Zusatzprüfung, kein Teil des Schreibvorgangs. Der Aufrufer bekommt `null` und weiss, dass
 * er sie nicht vergleichen kann.
 */
async function leseMac(loader: ESPLoader): Promise<string | null> {
  try {
    const roh: unknown = await loader.chip.readMac(loader);
    return typeof roh === "string" ? roh.toLowerCase() : null;
  } catch {
    return null;
  }
}
