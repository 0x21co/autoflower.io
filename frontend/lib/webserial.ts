// Die serielle Leitung im Browser (WP-186b, ADR-0026).
//
// **Nur der Transport.** Was über die Leitung gesprochen wird, steht in `nodeSetup.ts`; was
// die Zeilen bedeuten, in `nodeProtocol.ts`. Diese Trennung ist der Grund, warum der
// Abspieler ohne Hardware prüfbar ist: der Test setzt eine eigene `BoardConsole` ein.
//
// **Web Serial gibt es nur in Chromium-Browsern und nur über HTTPS** (`localhost`
// ausgenommen). Das ist keine Einschränkung, die man wegprogrammieren kann — sie gehört
// gesagt, nicht versteckt hinter einem Knopf, der nichts tut.

import type { BoardConsole } from "./nodeSetup.ts";

export type SerialSupport =
  | { supported: true }
  | { supported: false; grund: string; hinweis: string };

/**
 * Kann dieser Browser überhaupt eine serielle Leitung öffnen?
 *
 * **Getrennt nach Grund, nicht als ein `false`.** „Geht nicht" schickt den Benutzer auf die
 * Suche; „dein Browser kann es nicht, nimm Chrome oder Edge" beendet sie.
 */
let gemerkt: SerialSupport | null = null;

/**
 * Dasselbe Ergebnis, immer dasselbe Objekt.
 *
 * **Die Stabilitaet ist keine Optimierung, sondern Bedingung.** `useSyncExternalStore`
 * vergleicht Schnappschuesse mit `Object.is`; ein bei jedem Aufruf neu gebautes Objekt
 * ergaebe eine Endlosschleife aus Neuzeichnungen. Und aendern kann sich die Antwort
 * innerhalb einer Sitzung ohnehin nicht — ein Browser bekommt Web Serial nicht zur Laufzeit.
 */
export function serialSupportStabil(): SerialSupport {
  gemerkt ??= serialSupport();
  return gemerkt;
}

export function serialSupport(): SerialSupport {
  if (typeof navigator === "undefined" || !("serial" in navigator)) {
    const sicher =
      typeof window !== "undefined" &&
      (window.isSecureContext ||
        window.location.hostname === "localhost" ||
        window.location.hostname === "127.0.0.1");
    if (!sicher) {
      return {
        supported: false,
        grund: "Diese Seite läuft nicht über eine gesicherte Verbindung.",
        hinweis:
          "Web Serial gibt es nur über HTTPS. Ruf die Anlage über ihre https-Adresse auf.",
      };
    }
    return {
      supported: false,
      grund: "Dieser Browser kann keine serielle Verbindung öffnen.",
      hinweis:
        "Web Serial gibt es in Chrome, Edge und anderen Chromium-Browsern am Rechner — " +
        "nicht in Firefox, nicht in Safari und auf keinem Telefon.",
    };
  }
  return { supported: true };
}

/**
 * Eine offene Leitung, die Zeilen liest und schreibt.
 *
 * **Zeilenweise, nicht byteweise** — weil das Protokoll zeilenweise ist. Ein halber
 * Zeilenrest bleibt im Puffer stehen, bis der Rest kommt; ohne das zerschnitte jeder
 * Lesevorgang eine Antwort an einer beliebigen Stelle.
 */
export class SerialConsole implements BoardConsole {
  private readonly port: SerialPort;
  private reader: ReadableStreamDefaultReader<Uint8Array> | null = null;
  private writer: WritableStreamDefaultWriter<Uint8Array> | null = null;
  private puffer = "";
  private readonly zeilen: string[] = [];
  private readonly decoder = new TextDecoder();
  private readonly encoder = new TextEncoder();

  constructor(port: SerialPort) {
    this.port = port;
  }

  static async oeffnen(baudRate = 115200): Promise<SerialConsole> {
    const port = await navigator.serial.requestPort();
    await port.open({ baudRate });
    return new SerialConsole(port);
  }

  /**
   * Die Leitung an einem bekannten Port öffnen — der Weg nach dem Flashen.
   *
   * **Öffnen, nicht anhängen.** `esptool-js` gibt die Leitung nach dem Schreiben frei
   * (`leitungFreigeben`), damit sie nicht zwei Stellen zugleich gehört. Ein zweites
   * `requestPort()` würde den Benutzer noch einmal fragen — an einer Stelle, an der er
   * nicht versteht, warum.
   */
  static async oeffnenAn(port: SerialPort, baudRate = 115200): Promise<SerialConsole> {
    if (port.readable === null) {
      await port.open({ baudRate });
    }
    return new SerialConsole(port);
  }

  async readLine(timeoutMs: number): Promise<string | null> {
    const ende = Date.now() + timeoutMs;
    for (;;) {
      const fertig = this.zeilen.shift();
      if (fertig !== undefined) return fertig;

      const rest = ende - Date.now();
      // **`null` heisst „nichts liegt an", nicht „Fehler".** Der Abspieler räumt damit die
      // Leitung auf und erkennt einen stummen Node — beides braucht diese Unterscheidung.
      if (rest <= 0) return null;

      const stueck = await this.lesenMitFrist(rest);
      if (stueck === null) return null;
      this.puffer += this.decoder.decode(stueck, { stream: true });
      const teile = this.puffer.split(/\r?\n/);
      // Das letzte Stück ist der angefangene Rest — er bleibt stehen.
      this.puffer = teile.pop() ?? "";
      this.zeilen.push(...teile);
    }
  }

  /**
   * Liest höchstens `ms` lang — und **wirft dabei nichts weg**.
   *
   * Die erste Fassung liess `reader.read()` beim Ablauf der Frist einfach fallen. Das ist
   * kein Aufräumen, sondern Datenverlust: der Lesevorgang läuft weiter, seine Bytes kommen
   * an, und niemand nimmt sie entgegen. Bei einem Node, der zwischen zwei Antworten in
   * einem WLAN- oder MQTT-Versuch hängt, trifft das **genau die Antwort**, auf die gewartet
   * wird — und der Aufrufer meldet „das Board antwortet nicht", während das Board geantwortet
   * hat. Eine Frist, die Daten verschluckt, ist schlimmer als gar keine.
   *
   * Darum bleibt ein noch nicht erfüllter Lesevorgang stehen und wird beim nächsten Aufruf
   * weiterverwendet.
   */
  private pendingRead: Promise<ReadableStreamReadResult<Uint8Array>> | null = null;

  private async lesenMitFrist(ms: number): Promise<Uint8Array | null> {
    if (this.reader === null) {
      if (this.port.readable === null) return null;
      this.reader = this.port.readable.getReader();
    }
    this.pendingRead ??= this.reader.read();
    const laufend = this.pendingRead;

    let uhr: ReturnType<typeof setTimeout> | undefined;
    const frist = new Promise<"frist">((aufloesen) => {
      uhr = setTimeout(() => aufloesen("frist"), ms);
    });
    try {
      const ergebnis = await Promise.race([laufend, frist]);
      // **Die Frist gewinnt: der Lesevorgang bleibt stehen.** Beim nächsten Aufruf wird
      // derselbe weiterverwendet, und seine Bytes gehen nicht verloren.
      if (ergebnis === "frist") return null;
      this.pendingRead = null;
      if (ergebnis.done) return null;
      return ergebnis.value ?? null;
    } finally {
      if (uhr !== undefined) clearTimeout(uhr);
    }
  }

  async writeLine(line: string): Promise<void> {
    if (this.writer === null) {
      if (this.port.writable === null) {
        throw new Error("Die serielle Leitung lässt sich nicht beschreiben.");
      }
      this.writer = this.port.writable.getWriter();
    }
    await this.writer.write(this.encoder.encode(`${line}\n`));
  }

  /**
   * Startet das Board in die **Anwendung** — nicht in den Download-Modus.
   *
   * **Die Endlage der beiden Leitungen entscheidet, was der Chip tut.** Auf dem üblichen
   * Auto-Reset-Schaltbild (zwei Transistoren, NodeMCU und Verwandte) gilt:
   *
   *     EN   wird low bei  DTR=0, RTS=1     → Reset
   *     GPIO0 wird low bei DTR=1, RTS=0     → Download-Modus
   *
   * Die vorherige Fassung endete auf `DTR=1, RTS=0` — also genau auf der Kombination, die
   * den Chip in den Bootloader schickt. Er startet dann, sagt nichts, und für den Benutzer
   * sieht das aus wie „das Board antwortet nicht auf LIST". Am 2026-09-06 an einem
   * ESP32-D0WD-V3 mit CH340 genau so aufgetreten, unmittelbar nach einem erfolgreichen
   * Flash.
   *
   * Richtig ist: **beide am Ende deaktiviert.** Dann ist GPIO0 hoch, während EN wieder
   * freigegeben wird — der Chip startet die Anwendung.
   */
  async starteAnwendung(): Promise<void> {
    // Erst beide freigeben, damit die folgende Flanke definiert ist und nicht von der
    // Lage abhängt, in der esptool die Leitungen hinterlassen hat.
    await this.port.setSignals({ dataTerminalReady: false, requestToSend: false });
    await new Promise((r) => setTimeout(r, 50));
    // EN auf Masse: Reset.
    await this.port.setSignals({ dataTerminalReady: false, requestToSend: true });
    await new Promise((r) => setTimeout(r, 100));
    // EN wieder frei, GPIO0 bleibt hoch → Anwendung statt Bootloader.
    await this.port.setSignals({ dataTerminalReady: false, requestToSend: false });
  }

  async schliessen(): Promise<void> {
    // **Erst die Sperren lösen, dann schliessen.** Ein Port mit einem gehaltenen Reader
    // lässt sich nicht schliessen, und der nächste `requestPort()` findet ihn belegt — für
    // den Benutzer sieht das aus, als sei das Board verschwunden.
    this.pendingRead = null;
    if (this.reader !== null) {
      try {
        await this.reader.cancel();
      } finally {
        this.reader.releaseLock();
        this.reader = null;
      }
    }
    if (this.writer !== null) {
      try {
        await this.writer.close();
      } catch {
        // Ein bereits geschlossener Writer ist kein Fehler, den jemand behandeln könnte.
      } finally {
        this.writer = null;
      }
    }
    await this.port.close();
  }

  get rohPort(): SerialPort {
    return this.port;
  }
}
