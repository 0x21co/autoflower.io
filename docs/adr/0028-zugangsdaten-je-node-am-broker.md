# ADR-0028 — Zugangsdaten je Node am Broker: das Node-Token ist das Passwort

**Datum:** 2026-09-07 · **Status:** akzeptiert · **Spec:** §58 · **WP:** 213
· **ADR:** 0008 (Node-Token), 0027 (MQTT ist der Weg)

## Kontext

**Alle Nodes einer Instanz benutzen heute dasselbe Broker-Passwort** (`MQTT_PASSWORD`).
Ein übernommener Node kann damit die Topics jedes anderen Nodes derselben Anlage lesen
**und beschreiben** — und Messwerte sind die Eingabe der Regelung *und* der Safety Policy
Engine. Wer `grow/001/node/node-zelt-a` mit 18 °C beschreibt, während dort 31 °C sind,
schaltet die Abluft aus.

Das ist der Punkt, den WP-211 als „Punkt 3, nicht gebaut" offen gelassen hat, und die
einzige Stelle, an der der HTTPS-Weg besser ist: dort gehört jedes Token einem Node
(ADR-0008). ADR-0027 hat MQTT zum Weg des Nodes gemacht — **damit ist diese Flanke keine
Fussnote mehr.**

Heute gibt es ausserdem **gar keine ACL**: `mosquitto.conf` kennt nur `allow_anonymous`
und (seit WP-038b) eine Passwortdatei mit einem Benutzer.

## Entscheidung 1: Die Identität ist die Node-ID, das Passwort ist das Node-Token

Kein zweites Geheimnis. Der Node hat seit ADR-0008 genau eines — das Token, das
`POST /nodes/{id}/token` einmal im Klartext herausgibt —, und es wird jetzt **beides**:
`X-Node-Token` am HTTPS-Weg und `mqtt.password` am Broker, mit `mqtt.user = <node_id>`.

**Warum das der Kern der Entscheidung ist:** ein zweites Geheimnis je Node hätte einen
zweiten Lebenszyklus (erzeugen, ausrollen, rotieren, widerrufen), und der zweite ist der,
den man beim Rotieren vergisst. Ein Node, dessen Broker-Passwort noch gilt, während sein
Token widerrufen ist, ist genau der Zustand, den niemand sieht.

**Und es kostet keine Firmware-Änderung.** `mqtt.user` und `mqtt.password` gibt es seit
WP-166a; ein Node mit `0.3.0` auf dem Tisch kann ab sofort eigene Zugangsdaten bekommen.
Das ist kein Zufallsvorteil, sondern das Kriterium, an dem die Alternativen gescheitert
sind — jede Lösung, die ein neues Feld gebraucht hätte, hätte jedes Board erneut ans Kabel
geholt.

## Entscheidung 2: Passwortdatei, erzeugt aus der Datenbank

Der Broker bekommt eine `password_file` und eine `acl_file` in einem Volume, das das
Backend beschreibt. Beim Erzeugen eines Tokens rechnet das Backend den Mosquitto-Hash
(`$7$` = PBKDF2-SHA512, 101 Runden, 12 Byte Salt — **am Bauteil verifiziert**, nicht
angenommen: `mosquitto_passwd` und die eigene Implementierung ergeben denselben Wert) und
legt ihn in `Node.mqtt_password_hash`.

**Die Datei ist abgeleitet, nicht die Wahrheit.** Sie wird aus der Datenbank neu
geschrieben, wenn ein Token entsteht oder verschwindet — und beim Start des Backends. Das
ist die Invalidierungsregel, die §1 verlangt: eine Kopie ohne benannte Regel ist ein
künftiger Bug.

**Was das für ein Restore bedeutet, und es ist keine Fussnote:** die Datenbank trägt nur
Hashes. Ein Restore stellt sie wieder her, die Datei entsteht daraus neu — der Klartext
wird nirgends gebraucht. Wer dagegen nur das Volume zurückspielt und nicht die Datenbank,
hat Zugangsdaten ohne Nodes; die Datei wird beim nächsten Start überschrieben. **Die
Datenbank gewinnt immer.**

## Entscheidung 3: Der Broker liest neu, weil er selbst nachsieht

Mosquitto liest `password_file` und `acl_file` bei `SIGHUP` neu. Das Backend kann kein
Signal in einen anderen Container schicken — und soll es nicht können: ein Docker-Socket im
Backend wäre der Zugang zur ganzen Maschine (dieselbe Überlegung wie in WP-212).

Also sieht der Broker selbst nach: `entrypoint.sh` startet neben Mosquitto eine Schleife,
die die Änderungszeit der beiden Dateien beobachtet und bei einer Änderung `SIGHUP`
schickt. Zehn Zeilen Shell, keine neue Abhängigkeit, kein Socket.

**Verworfen: ein Auth-Plugin** (`mosquitto-go-auth` o. ä.), das die API fragt. Es wäre die
sauberere Architektur — ein Ort für Tokens — und bringt zwei Dinge mit, die schwerer wiegen:
eine fremde Abhängigkeit im Broker (§5: Abhängigkeiten sind Angriffsfläche) und einen
Ausfallpfad, den es heute nicht gibt — **Backend weg, kein Node kommt mehr durch.** Heute
liefert ein Node weiter in den Broker, wenn das Backend neu startet.

**Verworfen: das Dynamic-Security-Plugin von Mosquitto.** Es ist mitgeliefert, also keine
fremde Abhängigkeit, hält seinen Zustand aber in einer eigenen `dynamic-security.json` —
eine zweite Wahrheit über dieselben Nodes, gepflegt über Steuer-Topics. Der Vorteil
gegenüber einer abgeleiteten Datei wäre gering, der Zustand doppelt.

## Entscheidung 4: Die ACL erlaubt einem Node seinen eigenen Zweig, sonst nichts

```text
# Der Dienst selbst (die Brücke im Backend, MQTT_USERNAME): alles.
user <MQTT_USERNAME>
topic readwrite #

# Jeder Node: nur sein eigener Zweig, und der Hub-Zustand zum Mitlesen.
pattern write   grow/+/node/%u
pattern write   grow/+/node/%u/#
pattern read    grow/+/node/%u/#
pattern read    grow/+/hub/#
```

`%u` ist der Benutzername, also die Node-ID — **eine Regel für alle Nodes**, keine Zeile je
Node. Eine Datei, die mit der Nodezahl wächst, ist eine Datei, die irgendwann nicht mehr
stimmt.

**Die Aktor-Topics fehlen bewusst.** Ein Aktorkanal veröffentlicht unter
`grow/+/device/<device_id>/…`, und welches Gerät zu welchem Node gehört, lässt sich mit
`%u` nicht ausdrücken — das wären wieder Zeilen je Node. Es fehlt heute nichts: **in Form B
gibt es keinen Aktorpfad** (WP-186e, offen), und der Hub-Weg in Form A läuft im Heimnetz
ohne diese ACL. Wenn der Aktorpfad kommt, kommt er mit seinen ACL-Zeilen — und dann ist es
eine Entscheidung mit einem Anwendungsfall, keine Vorbereitung auf einen gedachten.

## Entscheidung 5: Erst verteilen, dann umstellen

Das gemeinsame Konto bleibt, und es bleibt **absichtlich** offen:

* Die Brücke im Backend braucht es (sie ist kein Node).
* Ein Node, der noch damit läuft, verstummt sonst in dem Moment, in dem diese Änderung
  ausgerollt wird — dieselbe Falle wie bei der TLS-Umstellung (WP-038c1).

**Damit ist der Schutz erst vollständig, wenn kein Node mehr das gemeinsame Konto
benutzt.** Das ist keine halbe Lösung, sondern die Reihenfolge: `/health` zählt, wie viele
Nodes eigene Zugangsdaten haben und wie viele nicht, und das gemeinsame Konto für Nodes zu
schliessen ist danach ein Handgriff des Betreibers. **Ein Zustand, der gezählt wird, ist
kein vergessener Zustand.**

## Konsequenzen

* **Ein Token neu erzeugen macht den Node stumm, bis er es hat** — am Broker wie am
  HTTPS-Weg. Das war schon so (ADR-0008) und gilt jetzt für beide Wege.
* **`Node.mqtt_password_hash` ist ein Geheimnis-Derivat in der Datenbank.** Es gehört zu
  den Feldern, die ein Export nicht mitnimmt, und es steht in keinem Log.
* **Migration:** eine Spalte, nullable. Nodes ohne Hash haben kein eigenes Konto und laufen
  über das gemeinsame weiter, bis ihr Token erneuert wird.
* **Der Broker hat ab jetzt eine ACL.** Fehlt die Datei, startet er wie bisher — ein Broker,
  der wegen einer fehlenden ACL nicht startet, wäre ein Ausfall aus Vorsicht.
