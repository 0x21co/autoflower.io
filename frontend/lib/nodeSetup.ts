// Der Einrichtungsablauf im Browser (WP-186b, ADR-0026).
//
// **Die zweite Fassung von `backend/devices/node_setup.py`** — und das ist eine bewusst
// eingegangene Doppelung, keine übersehene. Der Grund steht in ADR-0026: ein Kunde in Form B
// hat keinen Hub, und ein Backend im Rechenzentrum erreicht kein `/dev/ttyUSB*`. Der Ablauf
// muss also dort laufen, wo das Kabel steckt.
//
// **Was die beiden Fassungen zusammenhält:**
//
// 1. Die *Grammatik* kommt aus einer Quelle — `nodeProtocol.ts` wird aus
//    `backend/devices/node_protocol.py` erzeugt und mit ihr verglichen
//    (`scripts/node_protocol_check.py`, in `check.sh`).
// 2. Die *Reihenfolge* ist hier wie dort Code — Kontrollfluss als Datei wäre
//    konfigurierbare und damit untestbare Fachlogik. Zusammengehalten wird sie von den
//    aufgezeichneten Gesprächen in `backend/tests/fixtures/node_setup_conversation.json`,
//    die **beide** Abspieler Zeile für Zeile führen müssen (`tests/nodeSetup.test.mjs`).
//
// Wer hier etwas an der Reihenfolge ändert, ohne es drüben zu tun, bekommt einen roten Test —
// und das ist der ganze Zweck der Anordnung.

import {
  ACK_VERB_OVERRIDES,
  DRAIN_TIMEOUT_MS,
  FIRST_REPLY_TIMEOUT_MS,
  MARKER_COMMENT,
  MARKER_ERR,
  MARKER_MISSING,
  MARKER_OK,
  MARKER_PROBLEM,
  MAX_LINE_BYTES,
  MAX_STRAGGLERS,
  REPLY_TIMEOUT_MS,
  RESPONSE_PREFIX,
  VALUE_SEPARATOR,
} from "./nodeProtocol.ts";

export type ReplyKind = "ok" | "err" | "value" | "missing" | "problem" | "comment";

export interface Reply {
  kind: ReplyKind;
  text: string;
  key?: string;
  value?: string;
}

/** Eine offene Leitung zum Node. Absichtlich schmal — der Test setzt sie ohne Hardware. */
export interface BoardConsole {
  readLine(timeoutMs: number): Promise<string | null>;
  writeLine(line: string): Promise<void>;
}

export interface SetupReport {
  /** Schlüssel, die der Node **zurückgelesen** hat — nicht das, was geschickt wurde. */
  applied: Record<string, string>;
  errors: string[];
  missing: string[];
  problems: string[];
  saved: boolean;
  /** Alles, was über die Leitung kam, auch die Zeilen ohne Präfix. */
  logLines: string[];
}

export class NodeSetupError extends Error {}

/**
 * Eine Zeile der seriellen Ausgabe — oder `null`, wenn sie nicht zum Protokoll gehört.
 *
 * `null` ist der Normalfall und kein Fehler: Messwerte und Log-Zeilen laufen auf derselben
 * Leitung mit und sollen den Vorgang nicht stören.
 */
export function parseReplyLine(line: string): Reply | null {
  if (!line.startsWith(RESPONSE_PREFIX)) return null;
  const rest = line.slice(RESPONSE_PREFIX.length).trim();
  if (!rest) return null;
  if (rest.startsWith(MARKER_OK)) {
    return { kind: "ok", text: rest.slice(MARKER_OK.length).trim() };
  }
  if (rest.startsWith(MARKER_ERR)) {
    return { kind: "err", text: rest.slice(MARKER_ERR.length).trim() };
  }
  if (rest.startsWith(MARKER_COMMENT)) {
    return { kind: "comment", text: rest.slice(MARKER_COMMENT.length).trim() };
  }
  // **Ein Marker ohne Text ist kein Befund, sondern Geplauder.** Die Python-Fassung prüft
  // das über `^\?\s*(.+)$` — mindestens ein Zeichen dahinter. Ohne dieselbe Bedingung
  // meldete diese Fassung ein leeres fehlendes Feld, und die Oberfläche zeigte eine leere
  // Zeile in der Mängelliste. Genau die Sorte Abweichung, die zwei Fassungen auseinander
  // laufen lässt, ohne dass etwas abstürzt.
  const befund = markerBefund(rest);
  if (befund !== null) return befund;
  const trenner = rest.indexOf(VALUE_SEPARATOR);
  if (trenner >= 0) {
    return {
      kind: "value",
      text: rest,
      key: rest.slice(0, trenner).trim(),
      value: rest.slice(trenner + VALUE_SEPARATOR.length).trim(),
    };
  }
  return { kind: "comment", text: rest };
}

/** `? feld` / `! widerspruch` — oder `null`, wenn nach dem Marker nichts steht. */
function markerBefund(rest: string): Reply | null {
  for (const [marker, kind] of [
    [MARKER_MISSING, "missing"],
    [MARKER_PROBLEM, "problem"],
  ] as const) {
    if (!rest.startsWith(marker)) continue;
    const text = rest.slice(marker.length).trim();
    return text ? { kind, text } : null;
  }
  return null;
}

const BANNER_MAC = /^MAC\s*:\s*([0-9A-Fa-f:]{17})\s*$/;

/** Die MAC aus dem Startbanner der Firmware (`MAC    : 8c:94:df:12:b3:d4`). */
export function parseMacFromBanner(line: string): string | null {
  const mac = BANNER_MAC.exec(line.trim())?.[1];
  return mac === undefined ? null : mac.toLowerCase();
}

function expectedAckVerb(line: string): string {
  const [first = ""] = line.trim().split(" ");
  const command = first.toLowerCase();
  return ACK_VERB_OVERRIDES[command] ?? command;
}

export class NodeSetup {
  private readonly console: BoardConsole;
  private readonly replyTimeoutMs: number;
  private readonly firstReplyTimeoutMs: number;
  /**
   * **Die erste Antwort darf lange auf sich warten lassen — die folgenden nicht.**
   * Das Öffnen der Leitung setzt das Board zurück, und danach hängt die Firmware bis zu
   * 20 s im WLAN-Versuch, in denen sie nichts liest. Gemessen am 2026-09-05: Antwort auf
   * `LIST` nach 21,9 s. Mit der kurzen Frist scheiterte jeder Vorgang an echter Hardware —
   * mit „Das Board antwortet nicht", also einem Verdacht gegen eine Firmware, die nur
   * beschäftigt war.
   */
  private firstReplyPending = true;

  constructor(
    console: BoardConsole,
    options: { replyTimeoutMs?: number; firstReplyTimeoutMs?: number } = {},
  ) {
    this.console = console;
    this.replyTimeoutMs = options.replyTimeoutMs ?? REPLY_TIMEOUT_MS;
    this.firstReplyTimeoutMs = options.firstReplyTimeoutMs ?? FIRST_REPLY_TIMEOUT_MS;
  }

  /** Schickt eine Zeile und sammelt die Antwort bis zum abschliessenden OK/ERR. */
  async command(line: string, report?: SetupReport): Promise<Reply[]> {
    // **Eine zu lange Zeile überlebt die Leitung nur, wenn der Node zuhört.** Der UART-FIFO
    // fasst 128 Byte; blockiert die Firmware, geht die Mitte verloren und der Parser sieht
    // Bruchstücke, die er als unbekannte Befehle ablehnt (WP-176). Im Browser gibt es dafür
    // keine `dmesg`-Zeile — also hier prüfen, statt es zu riskieren.
    const laenge = new TextEncoder().encode(line).length;
    if (laenge > MAX_LINE_BYTES) {
      throw new NodeSetupError(
        `Die Zeile ist ${laenge} Byte lang, der Node nimmt höchstens ${MAX_LINE_BYTES}. ` +
          `Ein längerer Wert geht auf der seriellen Leitung verloren, ohne dass jemand es ` +
          `merkt — er muss anders auf den Node kommen.`,
      );
    }

    // **Erst aufräumen, dann fragen.** Was noch auf der Leitung liegt, gehört zum vorigen
    // Befehl — und ohne diesen Schritt wandert es als Antwort auf *diesen*.
    await this.drain(report);
    await this.console.writeLine(line);

    const erwartet = expectedAckVerb(line);
    const antworten: Reply[] = [];
    for (;;) {
      const geduld = this.firstReplyPending
        ? this.firstReplyTimeoutMs
        : this.replyTimeoutMs;
      const roh = await this.console.readLine(geduld);
      if (roh === null) {
        const hinweis = this.firstReplyPending
          ? ` Gewartet wurde ${Math.round(this.firstReplyTimeoutMs / 1000)} s — lange genug, ` +
            `dass ein Node den Start und seinen WLAN-Versuch hinter sich hat.`
          : "";
        throw new NodeSetupError(
          `Das Board antwortet nicht auf "${line.split(" ")[0]}". Läuft eine Firmware mit ` +
            `Einrichtungsprotokoll darauf?${hinweis}`,
        );
      }
      report?.logLines.push(roh);
      const antwort = parseReplyLine(roh);
      // **Eine Zeile ist noch keine Antwort.** Nach dem Zurücksetzen kommt erst der
      // Bootloader-Schwall. Wer die Geduld schon bei der ersten *Zeile* zurücknimmt, wartet
      // auf die eigentliche Antwort wieder nur die kurze Frist.
      if (antwort === null) continue;
      this.firstReplyPending = false;
      // Eine Quittung, die zu einem **anderen** Befehl gehört. Die Firmware schreibt das
      // Verb mit (`OK set node.id`, `OK check`, `OK save`) — genau dafür. Am 2026-09-05 las
      // `SAVE` ohne diese Prüfung das `OK check` des Vorgängers und meldete Erfolg, ohne die
      // eigene Antwort je gesehen zu haben.
      if (antwort.kind === "ok" && antwort.text.split(" ")[0] !== erwartet) continue;
      antworten.push(antwort);
      if (antwort.kind === "ok" || antwort.kind === "err") return antworten;
    }
  }

  /** Liest weg, was noch aussteht. Begrenzt, damit ein schwatzender Node nicht hängt. */
  private async drain(report?: SetupReport): Promise<void> {
    for (let i = 0; i < MAX_STRAGGLERS; i += 1) {
      const roh = await this.console.readLine(DRAIN_TIMEOUT_MS);
      if (roh === null) return;
      report?.logLines.push(roh);
    }
  }

  /**
   * Setzt alle Werte, prüft und speichert.
   *
   * **Ein abgelehnter Wert bricht den Vorgang nicht ab.** Er wird vermerkt, und der Rest
   * läuft weiter: sonst hinge das Ergebnis von der Reihenfolge der Schlüssel ab, und ein
   * einzelner Tippfehler liesse einen Node halb eingerichtet zurück, ohne dass jemand sieht,
   * was noch fehlt.
   */
  async apply(
    values: Record<string, string>,
    options: { save?: boolean } = {},
  ): Promise<SetupReport> {
    const save = options.save ?? true;
    const report: SetupReport = {
      applied: {},
      errors: [],
      missing: [],
      problems: [],
      saved: false,
      logLines: [],
    };

    for (const [key, value] of Object.entries(values)) {
      for (const antwort of await this.command(`SET ${key} ${value}`, report)) {
        if (antwort.kind === "err") report.errors.push(antwort.text);
        else if (antwort.kind === "value" && antwort.key !== undefined) {
          report.applied[antwort.key] = antwort.value ?? "";
        }
      }
    }

    for (const antwort of await this.command("CHECK", report)) {
      if (antwort.kind === "missing") report.missing.push(antwort.text);
      else if (antwort.kind === "problem") report.problems.push(antwort.text);
    }

    if (!save) return report;
    if (report.problems.length > 0) {
      // **Nicht speichern, was der Node selbst für widersprüchlich hält.** Er würde es
      // ohnehin ablehnen; das hier vorwegzunehmen spart eine Fehlermeldung, die wie ein
      // Fehler der Anwendung aussähe.
      report.errors.push(
        "nicht gespeichert — der Node meldet Widersprueche: " + report.problems.join("; "),
      );
      return report;
    }
    for (const antwort of await this.command("SAVE", report)) {
      if (antwort.kind === "ok") report.saved = true;
      else if (antwort.kind === "err") report.errors.push(antwort.text);
    }
    return report;
  }

  /**
   * Die vollständige Konfiguration des Nodes (`LIST`). Geheimnisse gibt die Firmware nicht
   * heraus.
   *
   * **`report` ist optional und trotzdem wichtig.** Ohne ihn verschwindet alles, was über
   * die Leitung kam — und `LIST` ist der erste Befehl nach dem Flashen, also die Stelle, an
   * der man sehen will, ob überhaupt Bytes ankommen. Am 2026-09-06 stand dort „Das Board
   * antwortet nicht", und niemand konnte unterscheiden, ob nichts kam oder das Falsche.
   */
  async readAll(report?: SetupReport): Promise<Record<string, string>> {
    const werte: Record<string, string> = {};
    for (const antwort of await this.command("LIST", report)) {
      if (antwort.kind === "value" && antwort.key !== undefined) {
        werte[antwort.key] = antwort.value ?? "";
      }
    }
    return werte;
  }

  /**
   * Startet den Node neu und liest die MAC aus seinem Banner.
   *
   * **Ohne diesen Schritt ist die Einrichtung nicht wirksam.** Die Firmware quittiert mit
   * „OK gespeichert — REBOOT uebernimmt sie": die Werte stehen im NVS, der laufende Node
   * arbeitet aber weiter mit denen im Speicher. Am 2026-09-06 lief genau das auf: gespeichert,
   * angemeldet, Token geschrieben — und der Node meldete „kein WLAN", weil er noch mit
   * `wifi.ssid=changeme` lief. Der Hub-Weg (`node_setup.py`) startet ihn seit jeher neu; im
   * Browser fehlte es.
   *
   * **Gezählt werden Sekunden, keine Zeilen.** Nach `REBOOT` kommt erst `cfg> OK reboot`,
   * dann der Bootloader-Schwall, und die MAC steht dahinter — eine Zeilenschranke wäre bei
   * einem schnell redenden Node in Sekundenbruchteilen aufgebraucht.
   */
  async rebootAndReadMac(timeoutMs = 15000, report?: SetupReport): Promise<string | null> {
    await this.console.writeLine("REBOOT");
    const ende = Date.now() + timeoutMs;
    while (Date.now() < ende) {
      const roh = await this.console.readLine(Math.max(0, ende - Date.now()));
      if (roh === null) continue;
      report?.logLines.push(roh);
      const mac = parseMacFromBanner(roh);
      if (mac !== null) return mac;
    }
    return null;
  }
}

export function reportOk(report: SetupReport): boolean {
  return report.saved && report.errors.length === 0;
}
