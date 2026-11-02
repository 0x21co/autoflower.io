# ADR-0024 — Ein neuer Node wird vom Hub geflasht, nicht vom Browser

**Datum:** 2026-09-05 · **Status:** akzeptiert · **Spec:** §2, §49, §58, §77 · **WP:** 166


> **Nachtrag 2026-09-06 (ADR-0026):** Es gibt jetzt einen **zweiten** Weg für den
> Erstflash — über **Web Serial im Browser des Kunden**, weil ein Kunde in Form B keinen
> Hub hat und ein Backend im Rechenzentrum kein `/dev/ttyUSB*` erreicht. Dieses ADR bleibt
> im Übrigen gültig, und der Satz, der es hätte kippen können, gilt weiter: **vorgeflashte
> Nodes gibt es nicht.** Das Factory-Image ist für alle Kunden dasselbe und enthält kein
> Geheimnis; das Token entsteht im Browser und geht direkt auf den Node.
>
> **Der Titel ist damit nur noch halb richtig, und er bleibt trotzdem stehen.** Eine
> Entscheidung wird nicht besser, wenn man ihre Überschrift nachträglich glättet — wer
> „nicht vom Browser" liest und den Nachtrag überspringt, hat das Datum übersehen, und das
> ist ein kleineres Übel als ein ADR, dessen Verlauf sich nicht mehr nachlesen lässt. Was
> gilt, steht hier und in ADR-0026.

## Kontext

Einen ESP32 in Betrieb zu nehmen setzt heute einen Entwicklerrechner voraus: Repository
klonen, `include/secrets.h` und `include/node_config.h` von Hand ausfüllen, PlatformIO
installieren, `pio device list`, Bootmodus, Portwahl (Benutzerhandbuch A.7,
`docs/DEVELOPMENT.md`). Das OTA-Update **danach** ist gebaut (WP-039a/b) — es fehlt der
erste Schritt.

Die Anforderung des Betreibers ist eng gefasst und lässt wenig Spielraum: *kein Terminal,
keine Dateien hin- und herkopieren; das Gerät anschliessen, den Rest macht die
Oberfläche.*

**Die tragende Prämisse: der Benutzer kauft nackte ESP32 im Handel** (bestätigt am
2026-09-05). Ein fabrikneuer Chip ist leer — er kann kein WLAN aufmachen, weil die
Software, die das täte, noch nicht darauf ist. **Jeder Node muss also mindestens einmal
an ein Kabel**, und wenn er ohnehin dort hängt, kann er die WLAN-Zugangsdaten gleich
mitbekommen. Diese Prämisse ist der Grund, warum unten kein Access Point mit Formular
gebaut wird — sie ist zu prüfen, bevor jemand die Entscheidung übernimmt.

Drei Wege standen zur Wahl (WP-166, Kriterium 1):

1. **Web Serial im Browser** — der ESP32 hängt am Rechner des Benutzers, `esptool-js`
   flasht aus der Seite heraus.
2. **Flashen vom Hub aus** — der ESP32 hängt per USB am Hub, das Backend flasht.
3. **Vorgeflashte Nodes** mit reinem WLAN-Onboarding.

## Entscheidung

**Der Hub flasht (Weg 2).** Der ESP32 wird per USB an den Hub gesteckt; die Oberfläche
stösst den Vorgang nur an. Weg 3 verlagert die Aufgabe in die Beschaffung und beantwortet
sie nicht. Weg 1 bleibt möglich und wird durch diese Entscheidung nicht verbaut (siehe
„Konsequenzen"), ist aber nicht der erste Ausbau.

Ausschlaggebend waren drei Punkte, keiner davon Bequemlichkeit.

**Web Serial verlangt einen Secure Context.** `navigator.serial` gibt es nur unter HTTPS
oder auf `localhost`. Die Anlage läuft in der Vorgabe unter `http://<lokale-IP>:3000`; das
TLS-Profil ist opt-in und setzt einen öffentlichen Hostnamen voraus (ADR-0017). Weg 1
hätte damit **TLS zur Voraussetzung für das Anschliessen eines Sensors** gemacht — und
für eine Anlage ohne Domain heisst das entweder ein selbstsigniertes Zertifikat mit
Browserwarnung oder gar kein Weg. Das ist die Umkehrung von „Local First" (§2, ADR-0001):
ein Kernvorgang der Einrichtung würde von einer Internet-Zertifizierungsstelle abhängen.

**Weg 1 hätte ein Geheimnis aus der API herausgezwungen.** Der Node braucht die
Broker-Zugangsdaten. Flasht der Browser, muss der Hub sie ihm geben — ein bewusster Bruch
mit §58, der in diesem Repo sonst kompromisslos gilt (`api/v1/notifications.py` maskiert
nicht einmal die ersten vier Zeichen eines Tokens). Flasht der Hub, verlassen die
Zugangsdaten den Server nie. Dasselbe gilt für den privaten Teil der Firmware-Signierung
und für das Binary selbst.

**„Remote" fällt zugunsten des Hubs aus, nicht gegen ihn.** Bei Weg 1 hängt der ESP32 an
dem Rechner, auf dem der Browser läuft — Fernwartung ist ausgeschlossen, jemand vor Ort
muss die Oberfläche bedienen. Bei Weg 2 genügt es, dass irgendwer das Kabel einsteckt; der
Vorgang lässt sich vom Handy oder aus der Ferne auslösen. Für die spätere Unterstützung
einer Kundenanlage ist das der einzige brauchbare Weg.

## Der USB-Durchgriff ist kein neues Problem

Die naheliegende Sorge bei Weg 2 — ein Gerät, das erst nach dem Containerstart
eingesteckt wird — ist in dieser Anlage bereits gelöst, für die USB-Kameras
(`docker/docker-compose.yml`, WP-042):

```yaml
device_cgroup_rules:
  - "c 81:* rmw"
```

Eine Zugriffsregel für die **Geräteklasse** statt einer Geräteliste. Die Begründung dort
gilt hier wörtlich: `/dev/ttyUSB0` ist keine Eigenschaft des Geräts, sondern eine
Reihenfolge — nach einem Portwechsel zeigt ein fester `devices:`-Eintrag ins Leere, und er
muss ausserdem **vor** dem Start feststehen. Für serielle Adapter sind es zwei weitere
Nummern:

| Major | Geräte | Typische Hardware |
|---|---|---|
| 188 | `/dev/ttyUSB*` | ESP32 mit CP2102 oder CH340 |
| 166 | `/dev/ttyACM*` | ESP32-S3/C3 mit nativem USB |

Beide Regeln erlauben **nur** serielle Geräte; andere Klassen bleiben gesperrt. Die
Kernel-Module (`cp210x`, `ch341`, `cdc_acm`) liegen auf dem Host, nicht im Container —
Debian bringt sie mit, aber das gehört geprüft und nicht angenommen.

## Grenzen, ausdrücklich benannt

- **Der Benutzer muss mit dem Gerät zum Hub.** Steht der Hub unzugänglich, ist das ein
  Gang je Node. Das ist der Preis, und er ist bewusst gezahlt.
- **Ein Node lässt sich nicht ohne Hub in Betrieb nehmen.** Wer einen ESP32 am
  Schreibtisch vorbereiten will, geht weiter über A.7. Der Entwicklerweg bleibt.
- **Das Firmware-Binary muss auf der Anlage liegen.** Eine frische Installation ohne
  Internet kann keinen Node einrichten, wenn `install.sh` kein Factory-Image mitbringt.
  Das ist eine offene Frage an die Auslieferung, keine dieses ADRs — sie ist in WP-166b
  vermerkt.
- **Nur ein Gerät zur Zeit.** Hängen zwei ESP32 am Hub, muss der Benutzer wählen; die
  Oberfläche zeigt dazu Chip-Typ und MAC, nicht den Gerätepfad.

## Konsequenzen

- **Weg 1 bleibt nachrüstbar, und zwar billig.** Der grosse Teil von WP-166 ist die
  Firmware: alle Kennungen zur Laufzeit aus dem NVS statt aus `secrets.h` und
  `node_config.h` (WP-166a), dazu ein Factory-Image im Release-Katalog (WP-166b). Beides
  ist für Weg 1 und Weg 2 identisch. Ein späterer Browser-Assistent kostet nur seinen
  eigenen Frontend-Teil — falls sich HTTPS auf Kundenanlagen ohnehin durchsetzt.
- **Der Signierschlüssel gehört in die Provisionierung.** `GM_FIRMWARE_PUBLIC_KEY` steht
  heute in `node_config.h` und ist **pro Anlage verschieden**. Ein generisch gebautes
  Binary ohne diesen Wert im NVS nähme später kein einziges OTA-Update dieser Anlage an —
  der Node wäre nach dem ersten Update-Versuch stumm, und es sähe nicht nach einem
  Konfigurationsfehler aus.
- **Wenn die Prämisse fällt, fällt dieser Punkt mit.** Sollten Nodes eines Tages
  **vorgeflasht ausgeliefert** werden — verkauft oder verschickt, statt vom Kunden im
  Handel gekauft —, war ein solches Gerät nie am Hub des Kunden und kann es nicht
  gewesen sein. Dann braucht es einen kabellosen Weg ins WLAN, und ein Access Point mit
  Formular wird von einem überflüssigen Umweg zur Pflicht. Diese Entscheidung ist dann
  neu zu treffen, nicht auszubauen. Die Vorarbeit (WP-166a: Konfiguration im NVS statt in
  Kopfdateien) trägt beide Fälle.
- **Kein Access Point, kein Captive Portal.** WP-166 nannte als Anschlusspunkt „den
  Provisioning-Pfad aus WP-160a (Access Point, Portal)" — den gibt es nicht; WP-160a hat
  robusteres Verbinden gebaut, kein Portal. Er wird auch nicht gebraucht: der Draht, über
  den geflasht wurde, trägt anschliessend die Konfiguration und die Rückmeldungen des
  Nodes.
- **Der Simulation Driver ist Pflicht, nicht Kür** (§49, CLAUDE.md §3a). Ein
  vorgetäuschter serieller Port, der sich wie ein ESP32 im Bootmodus verhält, hält den
  Vorgang ohne Hardware testbar. Über einen Pseudo-Terminal ist das im Backend deutlich
  einfacher als ein nachgebauter `navigator.serial` im Browser — ein weiterer Punkt für
  Weg 2.
