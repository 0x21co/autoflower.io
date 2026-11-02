# ADR-0029 — Der Edge Node holt seine Einstellungen, die Anlage schickt sie nicht

**Datum:** 2026-09-07 · **Status:** akzeptiert · **Spec:** §9.4, §20, §24, §26 · **WP:** 233

## Kontext

Eine Kamera an einem Camera Edge Node liess sich aus der Oberfläche nicht einstellen. Die
Anlage hatte die Werte (`Camera.controls`, `controls_night`, Nachtfenster), der Pi las
seine eigene Datei, und dazwischen gab es nichts. Wer den Fokus verstellte, änderte nichts
— ohne Fehlermeldung. Am 2026-09-07 hat das einen Abend Fehlersuche über SSH gekostet, und
es betrifft jeden ausgelieferten Pi gleichermassen: alle starten mit demselben Fokuswert
aus `config.example.yaml`, der an einem anderen Aufbau gemessen wurde.

Drei Möglichkeiten:

**A — Die Anlage schickt.** Der Hub ruft den Pi an, wenn sich etwas ändert. Sofort wirksam,
kein Abfragetakt, kein unnötiger Verkehr. Der Preis: der Pi braucht einen erreichbaren
Port. Das widerspricht §20 („kein offener Port am Node") und §24, und es macht den Betrieb
hinter einem gewöhnlichen Router zu einer Portfreigabe-Übung. Bei einem Kunden, der einen
Pi ins Zelt stellt, ist das der Punkt, an dem die Einrichtung endet.

**B — Der Node fragt.** Er spricht die Anlage ohnehin regelmässig an (Upload, Heartbeat).
Ein weiterer Abruf kostet eine HTTPS-Anfrage je Minute. Der Preis: eine Änderung wirkt
nicht sofort, sondern binnen einer Minute.

**C — Eine dauerhafte Verbindung (WebSocket, MQTT).** Sofort wirksam **und** ohne offenen
Port. Der Preis: eine gehaltene Verbindung, die abreisst und wieder aufgebaut werden muss,
ein zweiter Transportweg neben HTTPS (ADR-0026 hat den gerade für den Ingest entschieden),
und ein Zustand mehr, der falsch sein kann. Für eine Einstellung, die sich selten ändert,
ist das viel Maschinerie.

## Entscheidung

**B.** Der Node ruft `GET /api/v1/ingest/cameras/{id}/config` ab, höchstens alle 60
Sekunden, mit demselben Node-Token und derselben Prüfkette wie beim Bild-Ingest.

**Die Grenze zwischen den beiden Seiten ist inhaltlich, nicht technisch:**

| Die Anlage bestimmt | Der Node bestimmt |
|---|---|
| Bildeinstellungen (`controls`, `controls_night`) | Gerätekennung (`device_key`) |
| Nachtfenster | Auflösung, Warmlaufbilder |
| Ob die Kamera läuft (`enabled`) | Aufnahmetakt (WP-218) |
| Ob ein Testfoto ansteht | Zeitgrenzen, Warteschlange |

Was jemand am Bild sieht und beurteilt, gehört dorthin, wo er es sieht. Was an dem Gerät
hängt, das dort steckt, bleibt dort — niemand in einem Browser kann eine Auflösung
richtiger wissen als die Kamera.

**Ein angefordertes Testfoto ist ein Zeitstempel, kein Schalter.** Ein `bool` müsste der
Node nach der Aufnahme zurücksetzen; ein Node ohne Verbindung nähme dann in jeder Runde
erneut auf. Geschrieben wird nur von der Anlage; welchen Stand er erledigt hat, merkt sich
der Node bei sich. Damit hat der schreibende Weg genau eine Richtung.

**Der letzte bekannte Stand überlebt.** Er liegt als Datei neben der Warteschlange. Ein
Netzausfall darf die Kamera nicht auf Werkseinstellung zurückwerfen — Local First (§1)
heisst, dass der Node ohne die Anlage weiterarbeitet, mit dem, was zuletzt galt.

## Konsequenzen

**Eine Änderung wirkt binnen einer Minute, nicht sofort.** Das ist die Wartezeit, die ein
Kunde beim Scharfstellen spürt, und der Grund, warum der Knopf dort „Aufnahme anfordern"
heisst und nicht „Jetzt aufnehmen". Wird sie beim Einrichten als zu lang empfunden, ist
der kürzere Takt eine Zahl und keine Architekturänderung — die Richtung bleibt.

**Die Anlage kann den Node nicht befragen.** Welche Steuerungen die Kamera kennt und
welche Auflösungen sie kann, weiss nur er. Die Oberfläche bietet für eine entfernte Kamera
darum vorerst ein freies Namen/Wert-Formular statt echter Regler. Der Rückweg dafür ist
der Heartbeat (WP-234) — dieselbe Richtung, dieselbe Entscheidung.

**Der Weg gilt für jede entfernte Kamera, nicht nur für den Pi.** Deshalb steht die
Eigenschaft als `CameraPlugin.remote` am Treiber und nicht als Abfrage auf einen
Treibernamen im Endpunkt.

## Was damit hinfällig ist

Der Kommentar in `drivers/camera_edge.py`, wonach Werte in der Datenbank „eine zweite
Fassung wären, die niemand liest". Das war zutreffend und ist jetzt umgekehrt: die
Datenbank ist die massgebliche Fassung, der Node holt sie ab.
