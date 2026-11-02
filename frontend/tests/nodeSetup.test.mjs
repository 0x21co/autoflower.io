// Die aufgezeichneten Einrichtungsgespräche gegen den Browser-Abspieler (WP-186b, ADR-0026).
//
// **Dieselbe Datei prüft den Python-Abspieler** (`backend/tests/test_devices_node_protocol.py`).
// Das ist der ganze Zweck: die Grammatik teilen beide über `lib/nodeProtocol.ts`, das aus
// `backend/devices/node_protocol.py` erzeugt wird — die *Reihenfolge* teilt niemand, sie steht
// zweimal als Code da. Was sie zusammenhält, ist diese Aufzeichnung.
//
// Wer die Reihenfolge auf einer Seite ändert, bekommt hier oder dort einen roten Test. Ohne
// das wäre es dieselbe Schuld wie bei der Pin-Prüfung in C++ und Python, die
// `drivers/esp32_simulation.py` im Kopf einräumt.
//
// **Die Fixture-Datei liegt im Backend und wird von hier gelesen.** Sie in den Frontend-Ordner
// zu kopieren hiesse, zwei Aufzeichnungen zu haben — also genau das Problem, das sie löst.
// Tests laufen im Repository und nicht im Image, die Ordnergrenze stört hier also nicht.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import test from "node:test";

import { NodeSetup, parseMacFromBanner, parseReplyLine } from "../lib/nodeSetup.ts";
import { expectedAckVerb, MAX_LINE_BYTES } from "../lib/nodeProtocol.ts";

const FIXTURE = fileURLToPath(
  new URL("../../backend/tests/fixtures/node_setup_conversation.json", import.meta.url),
);
const { gespraeche } = JSON.parse(readFileSync(FIXTURE, "utf8"));

/**
 * Spielt ein aufgezeichnetes Gespräch und widerspricht bei jeder Abweichung.
 *
 * Der Punkt ist nicht, Antworten zu liefern — das könnte auch ein Array. Der Punkt ist, dass
 * ein Abspieler, der die Befehle in anderer Reihenfolge oder anderer Form schickt, hier
 * scheitert statt stillschweigend etwas anderes zu prüfen.
 */
class AufgezeichneteKonsole {
  constructor(exchanges) {
    this.offen = [...exchanges];
    this.warteschlange = [];
    this.gesendet = [];
  }

  async readLine() {
    // `null` heisst „nichts liegt an" — genau das erwartet das Aufräumen der Leitung.
    return this.warteschlange.length > 0 ? this.warteschlange.shift() : null;
  }

  async writeLine(line) {
    assert.ok(this.offen.length > 0, `unerwarteter Befehl nach dem Ende des Gespraechs: ${line}`);
    const naechster = this.offen.shift();
    assert.equal(
      line,
      naechster.send,
      `Abweichung von der Aufzeichnung: erwartet ${naechster.send}, geschickt ${line}`,
    );
    this.gesendet.push(line);
    this.warteschlange.push(...naechster.reply);
  }

  get vollstaendig() {
    return this.offen.length === 0;
  }
}

for (const gespraech of gespraeche.filter((g) => g.expect)) {
  test(`aufgezeichnetes Gespraech: ${gespraech.name}`, async () => {
    const konsole = new AufgezeichneteKonsole(gespraech.exchanges);
    const bericht = await new NodeSetup(konsole).apply({ ...gespraech.values });

    // Der Bericht zuerst, die Vollständigkeit danach: bricht der Bericht, sagt die Meldung,
    // *was* anders ist; bricht nur die Vollständigkeit, fehlt ein Befehl am Ende.
    assert.deepEqual(bericht.applied, gespraech.expect.applied);
    assert.deepEqual(bericht.errors, gespraech.expect.errors);
    assert.deepEqual(bericht.missing, gespraech.expect.missing);
    assert.deepEqual(bericht.problems, gespraech.expect.problems);
    assert.equal(bericht.saved, gespraech.expect.saved);
    assert.ok(konsole.vollstaendig, "das Gespraech ist nicht bis zum Ende gefuehrt worden");
  });
}

test("UNSET wird als set quittiert", async () => {
  // Ein Abspieler, der auf `OK unset` wartet, hängt bis zur Frist und meldet danach einen
  // Node, der nicht antwortet — obwohl der Node korrekt quittiert hat.
  const gespraech = gespraeche.find((g) => g.expect_unset_ack);
  assert.equal(expectedAckVerb(gespraech.exchanges[0].send), gespraech.expect_unset_ack);

  const konsole = new AufgezeichneteKonsole(gespraech.exchanges);
  const antworten = await new NodeSetup(konsole).command(gespraech.exchanges[0].send);
  assert.deepEqual(
    antworten.map((a) => a.kind),
    ["value", "ok"],
  );
});

test("Geplauder auf der Leitung ist keine Antwort", () => {
  // Der Normalfall, und kein Fehler: Messwerte und Log-Zeilen laufen mit.
  assert.equal(parseReplyLine("Substratfeuchte: Rohwert 2013"), null);
  assert.equal(parseReplyLine("WLAN: verbunden, IP 192.168.1.77"), null);
  assert.equal(parseReplyLine(""), null);
});

test("ein Marker ohne Text ist kein Befund", () => {
  // **Die Python-Fassung verlangt mindestens ein Zeichen hinter dem Marker.** Ohne dieselbe
  // Bedingung meldete diese Fassung ein leeres fehlendes Feld — eine Abweichung, bei der
  // nichts abstuerzt und die Oberflaeche eine leere Zeile in der Maengelliste zeigt.
  assert.equal(parseReplyLine("cfg> ?").kind, "comment");
  assert.equal(parseReplyLine("cfg> !").kind, "comment");
  assert.equal(parseReplyLine("cfg> ? wifi.ssid").kind, "missing");
  assert.equal(parseReplyLine("cfg> ! GPIO16 ist doppelt belegt").kind, "problem");
});

test("die MAC aus dem Startbanner", () => {
  // Der zweite von zwei Wegen zur MAC. Dass beide dieselbe ergeben, ist der Beleg, dass das
  // gestartete Board dasselbe ist, das eben beschrieben wurde.
  assert.equal(parseMacFromBanner("MAC    : 8C:94:DF:12:B3:D4"), "8c:94:df:12:b3:d4");
  assert.equal(parseMacFromBanner("MAC: nicht gelesen"), null);
});

test("eine zu lange Zeile wird nicht geschickt", async () => {
  // Eine zu lange Zeile verliert ihre Mitte, und der Parser sieht Bruchstuecke — im Browser
  // ohne `dmesg`, also ohne jeden Hinweis. Ein Wurzelzertifikat ist der Fall, der wirklich
  // vorkommt (~1900 Byte).
  //
  // **Geprueft wird gegen die Konstante, nicht gegen eine Zahl im Test.** Hier stand `/128/`,
  // und mit WP-221 wurde die Grenze auf 192 gehoben (`SET ota.public_key` ist 149 Byte lang):
  // der Test fiel um, und **niemand hat es gesehen**, weil der Frontend-Teil des Gates
  // mangels `node_modules` gar nicht lief (WP-229). Zwei Fehler, die einander erklaeren.
  const konsole = new AufgezeichneteKonsole([]);
  await assert.rejects(
    () => new NodeSetup(konsole).command(`SET mqtt.ca ${"A".repeat(2000)}`),
    new RegExp(String(MAX_LINE_BYTES)),
  );
  assert.equal(konsole.gesendet.length, 0, "die Zeile darf die Leitung nicht erreichen");
});
