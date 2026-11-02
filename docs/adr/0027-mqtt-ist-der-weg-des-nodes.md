# ADR-0027 — MQTT ist der Weg des Nodes, HTTPS die begründete Ausnahme

**Datum:** 2026-09-07 · **Status:** akzeptiert · **Spec:** §6, §45, §58
· **WP:** 210, 211, 219, 222 · **Entschieden vom Benutzer am 2026-09-07**

> „Dann macht ihr jetzt aus, ob MQTT oder die API genutzt wird."

## Kontext

**Diese Frage hat innerhalb von zwei Tagen dreimal die Antwort gewechselt**, und jeder
Wechsel war für sich begründet:

| | Entscheidung | Grund |
|---|---|---|
| 2026-09-06 | ADR-0026: **HTTPS** | Der MQTT-Weg war auf der Kundenmaschine tot, der HTTPS-Ingest längst gebaut |
| 2026-09-07 | WP-211: **MQTT**, Vorgabe | Vom Benutzer verlangt; über HTTPS gibt es keinen Weg **zum** Node |
| 2026-09-07 | WP-219: **HTTPS** an der Host-Kante | Auf 8883 horchte dort nichts — ein Node bekam eine Adresse ohne Gegenstelle |
| 2026-09-07 | WP-222: **MQTT**, an beiden Kanten | Der Broker veröffentlicht seinen Port; live geprüft |

**Der Schaden lag nicht in der Wahl, sondern in ihrer Beweglichkeit.** Ein halber Tag ging
dafür weg, dass ein richtig eingerichteter Node schwieg: er hatte die Broker-Adresse einer
Anlage, deren Broker von aussen nicht erreichbar war. Zwei gleichwertige Wege heissen, dass
bei jedem Fehler zuerst zu klären ist, welcher gerade gilt — und dass jede Prüfung, jedes
Handbuch und jeder Assistent beide Fälle tragen muss.

## Entscheidung

**MQTT über TLS ist der Weg, über den ein Node mit seiner Anlage spricht.** Vorgabe für
jede neue Instanz, an jeder Kante, ohne Fallunterscheidung im Einrichtungsweg.

Belegt am 2026-09-07 auf `site-001.motherplant.io` (WP-222):

```text
ss -tlnp                     → LISTEN 0.0.0.0:8883
openssl s_client -tls1_2     → TLSv1.2, CN=site-001.motherplant.io, Verification: OK
Kette                        → YE1 → Root YE → ISRG Root X2  (X2 liegt in src/trust_roots.h)
mosquitto_pub über 8883/TLS  → CONNACK (0), PUBLISH
instance.sh pruefen          → „Broker auf 8883 erreichbar"
```

**Warum MQTT und nicht HTTPS**, obwohl ADR-0026 andersherum entschied:

1. **Es gibt einen Weg zum Node.** Verfügbarkeit (`/available`, retained), Aktorbefehle
   (`.../set`) und der OTA-Auftrag (`.../ota`) sind Zustellungen **an** das Gerät. Über
   HTTPS müsste der Node fragen — das ist ein eigener Entwurf, kein Feld mehr (WP-210,
   Punkt 3).
2. **Der Status ist im Protokoll enthalten** und retained. Über HTTPS fehlte er ganz, und
   ein Node lieferte Messwerte, während die Anlage „Firmware noch nicht gemeldet" anzeigte
   (WP-209, Befund 1).
3. **Die Argumente von ADR-0026 waren Zustandsbeschreibungen, keine Eigenschaften** — das
   hat die Bewertung in WP-211 nachgeprüft: der Broker war tot, weil ihn niemand erreichbar
   gemacht hatte, nicht weil es nicht ging.

## Was mit dem HTTPS-Weg passiert

**Er bleibt, und zwar als benannte Ausnahme mit einem Anwendungsfall** — nicht als zweiter
gleichwertiger Weg:

* **`MOTHERPLANT_NODE_TRANSPORT=API`** ist für Netze, aus denen 8883 nicht hinausgeht
  (Firmennetze, Gäste-WLAN mit Portfilter). Wer ihn setzt, tut es bewusst und weiss, dass
  er damit auf Aktorbefehle und OTA verzichtet.
* **`POST /api/v1/measurements` bleibt offen.** Es abzuschalten würde nichts gewinnen und
  jeden bereits eingerichteten Node stumm machen; der Endpunkt ist geprüft, begrenzt und
  tokengebunden (ADR-0008, WP-183b).
* **Der Ingest-Pfad der Edge-Kameras (`/api/v1/ingest/...`) ist davon unberührt.** Ein
  Raspberry Pi lädt Bilder hoch; das ist kein Node-Transport und war nie einer.

**Was nicht mehr passiert:** eine kantenabhängige Vorgabe. `node_transport_vorgabe()` aus
WP-219 ist mit WP-222 wieder weg — sie war die Antwort auf eine fehlende Infrastruktur, und
solche Antworten gehören in die Infrastruktur, nicht in eine Verzweigung im Skript.

## Konsequenzen

* **Ein Port je Instanz an der Host-Kante** (8883, 8884, …). An der Container-Kante bleibt
  es bei einem Port für alle (SNI, WP-211). Der Stream-Router für die Host-Kante ist
  WP-206 und wird erst mit der zweiten Instanz auf einer Maschine fällig.
* **`instance.sh pruefen` prüft den Weg der Nodes mit** — mit einer echten Verbindung, nicht
  mit einer Annahme. Das ist die Lehre aus diesem Tag: die Prüfung war grün, während kein
  Node ankommen konnte.
* **Alle Nodes einer Instanz teilen ein Broker-Passwort.** Das ist die offene Flanke
  (WP-213, Punkt 3 aus WP-211) und der einzige Punkt, in dem der HTTPS-Weg besser ist: dort
  gehört jedes Token einem Node (ADR-0008). Es ist ein eigenes ADR, und es ändert diese
  Entscheidung nicht — es macht sie vollständig.
* **Zertifikatserneuerung bleibt eine bekannte Lücke:** Mosquitto liest Zertifikate nicht
  neu, `instance.sh zertifikate` startet die Broker neu, und der Cronjob dafür steht in
  `docs/CLOUD.md` (WP-212).

## Verworfen

* **Den HTTPS-Weg entfernen.** Er kostet nichts, solange er nicht die Vorgabe ist, und er
  ist der Ausweg für ein Netz, das 8883 nicht hinauslässt. Code zu löschen, der genau eine
  benannte Aufgabe hat, ist kein Aufräumen.
* **Beide Wege gleichwertig lassen.** Das war der Zustand, der diesen halben Tag gekostet
  hat.
