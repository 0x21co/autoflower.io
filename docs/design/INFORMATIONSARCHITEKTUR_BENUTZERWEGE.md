# Informationsarchitektur: Grow, Klima, Geräte und Verlauf

Stand: 2026-09-28. Der Entwurf wurde mit WP-519 in die Oberfläche übernommen. Die folgende Ist/Ziel-Tabelle hält den Ausgangszustand vor der Umsetzung als Vergleich fest.

## Leitentscheidung und Navigation

Der **Grow** ist der fachliche Kontext für Klima, Phasen, Ziele und Ereignisse. Die **Geräte** sind eine eigene Anlagenansicht, weil ihr Verbindungszustand und ihre sichere Bedienung auch bei einem gestörten Grow erreichbar sein müssen. Die Hauptnavigation soll `Dashboard`, `Grow`, `Geräte`, `Verlauf` und `Mehr` zeigen. `Grow` öffnet den zuletzt gewählten aktiven Grow mit den Bereichen `Überblick`, `Klima`, `Phasen & Ziele` und `Ereignisse`; bei mehreren Grows steht die Auswahl sichtbar im Kopf und in der URL. Der allgemeine Klimaüberblick erhält keinen zweiten globalen Navigationspunkt. Ein Einstieg `Alle Messwerte` unter `Mehr` darf weiterhin direkt in `Grow → Klima` führen.

Der Grow-Kopf zeigt immer Name, Status, aktuelle Phase, Phasentag und Auswahl. Deep Links tragen `growId` sowie bei Bedarf `quantity`, `sensorId`, `zoneId`, Zeitraum und Rückweg. Ein Grow-Wechsel löscht die Detailauswahl oder zeigt ausdrücklich, dass der gewählte Sensor zum anderen Grow gehört. Browser-Zurück stellt die vorige Aufgabe wieder her.

| Objekt | Bedeutung | Zugehörigkeit und Bearbeitung |
|---|---|---|
| Grow | Ein konkreter Durchlauf | Stammdaten, Messorte, Phasenfolge und Betriebspräferenzen. |
| Grow-Phase | Kopie einer Vorlagenphase im Durchlauf | Aktuelle Phase, Tages- und Nachtziele, Lichtplan und Zielwertverlauf; Änderungen gelten diesem Grow. |
| Zielbereich | Band `min/target/max` je Messgröße und Phase | Gehört zur Phase; die Tageszeit kann eine eigene Variante haben. |
| Feuchteführung | Art, wie der Grow Feuchte steuern soll | Grow-weite Regelungswahl und Tuning mit sichtbarer Vorschau des aktuell wirksamen Feuchtebands; die Feuchte-Zielwerte selbst bleiben phasenbezogen. |
| Phasenvorlage | Versionierte wiederverwendbare Phasenfolge | Beim Anwenden werden Phasen kopiert. Eine spätere Vorlagenänderung ändert laufende Grows nicht. |
| Messort | Ort einer Messung innerhalb eines Grows | Optionaler Bezug von Sensoren und Geräten; keine zweite Ebene von Grows oder Räumen. |
| Gerätegruppe | Rolle wie Licht, Umluft oder Abluft | Übersicht für Status und Navigation; keine eigene Konfigurationseinheit. |

## Zielseiten

### Dashboard

Der obere Anlagenstatus zeigt den gewählten Grow und seine kritischsten Abweichungen. Die Geräte-Zusammenfassung zeigt `an`, `aus`, `nicht erreichbar` und führt zur Geräteübersicht. Auffällige Geräte nennen den betroffenen Gerätenamen und öffnen direkt dieses Gerät. Jede Messwertkarte ist ein Link auf `Grow → Klima` mit vorausgewählter Messgröße und, soweit bekannt, Sensor und Messort. Für ein nicht zuordenbares Signal steht der fehlende Kontext sichtbar an der Karte. Die Aktion `Ereignis eintragen` öffnet das Grow-Ereignisformular mit vorausgewähltem Grow.

### Grow → Klima

Der Kopf enthält Grow, Phase, Tag/Nacht und Aktualisierungszeit. Darunter stehen zuerst auffällige Werte, dann alle übrigen Messgrößen. Ein aus dem Dashboard gewählter Wert wird fokussiert. Seine Detailkarte zeigt Wert, Einheit, Sollband und dessen Herkunft, Messzeit, Trend, Sensorname und Messort. Darunter folgt der Zeitverlauf desselben Sensors mit wählbarem Zeitraum; bei mehreren Sensoren derselben Messgröße bleiben sie unterscheidbar. Ein Wechsel zu `Phasen & Ziele` behält Grow, Phase und Messgröße als Kontext. Fehlende oder alte Daten werden ausdrücklich als solche angezeigt. Eine Anlagenübersicht darf eine Zusammenfassung über Grows anbieten, aber keinen kontextlosen Einzelwert als „das Klima“ ausgeben.

### Grow → Phasen & Ziele

Die Seite beginnt mit einer kompakten aktuellen Phase: Name, Tag, geplanter Zeitraum, Lichtzeit und jetzt wirksame Ziele. Danach folgen drei klar benannte Bereiche: `Aktuelle Phase` (ansehen/wechseln), `Zielbereiche & Licht` (Phase wählen und die entsprechenden Ziele, Nachtwerte, Rampen und Lichtplan bearbeiten) und `Feuchteführung` (Regelungsart, abgeleitetes Feuchteband, Tuning und Folgen für Temperatur/VPD). `Vorlage auswählen` ist eine eigene Aktion mit Vorschau aller Phasen und einem deutlichen Hinweis, wenn vorhandene Grow-Phasen ersetzt werden. Eine Auswahl startet keine Phase und erzeugt keine Automationsregeln. Betriebsart, Sicherheit und Geräteverwaltung gehören nicht in diese Grow-Aufgabe.

### Phasenvorlagen

`Grow → Phasen & Ziele → Vorlagen` zeigt einen Katalog mit Filter nach Medium und Sortenart. Eine gewählte Vorlage öffnet eine eigenständige Detailansicht. Ihr Kopf zeigt Name, Version, Herkunft, Medium, Sortenart, Anzahl Phasen, ungefähre Gesamtdauer und ob sie mitgeliefert ist. Mitgelieferte Vorlagen sind lesbar und per `Als eigene Vorlage bearbeiten` kopierbar; Änderungen erzeugen eine neue Version statt eine vorhandene zu überschreiben.

Der Editor hat eine seitliche oder obere Phasenliste. Innerhalb einer Phase gibt es Abschnitte `Grundlagen` (Schlüssel, Name, Reihenfolge, Dauer, Hinweis), `Zielwerte` (Karten je Messgröße, Tag/Nacht, `min/target/max`), `Verlauf` (Rampen samt Kurve und Stützstellen) und `Licht` (Ein/Aus-Zeiten, Rampe). Auf Vorlagenebene stehen `Prioritäten` der konkurrierenden Messgrößen und optional `Sicherheitsgrenzen`; letztere dürfen bestehende Grenzen nur verschärfen. Seltene Rohdaten oder Quellenangaben liegen in einem Detailbereich. Karten zeigen Standardwerte, eigene Abweichungen und den wirksamen Wert getrennt. Eine dauerhaft erreichbare Aktionsleiste zeigt `Ungespeicherte Änderungen`, `Verwerfen` und `Neue Version speichern`; Fehler verlinken direkt auf Phase und Feld. Vor dem Anwenden auf einen Grow erscheint eine Vorschau der zu ersetzenden Phasen.

Vollständigkeit bedeutet hier: Metadaten (`key`, `name`, `description`, `medium`, `cultivar_type`, `source`), jede Phase (`key`, `name`, `ordinal`, `planned_days`, `notes`, `targets`, `light_schedule`, `ramps`), `priority` und `safety` sind abbildbar. Das aktuelle Modell speichert `notes` in der Vorlagendatei, kopiert sie aber nicht als Feld von `GrowPhase`; im Editor muss das als Vorlagenhinweis erkennbar sein. Validierungen prüfen eindeutige Schlüssel und Reihenfolge, gültige Lichtzeiten, `min ≤ target ≤ max`, Rampen innerhalb des Zielbands und die Einschränkung der Sicherheitsgrenzen. Die API kann bereits eine neue versionierte Vorlage anlegen; ein vollständiger Editor mit Kopier- und Speichernablauf fehlt derzeit.

### Messorte

Die heutige `Zone` bezeichnet einen Ort der Messung innerhalb eines Grows: Bestand, Wurzelraum, Raum, Zu-/Abluft oder Tank. Sensoren und Geräte können auf sie verweisen; Messungen und abgeleitete Metriken behalten den Ort. VPD wird aus Werten eines Orts berechnet, und der Temperaturunterschied zwischen Orten kann ausgewertet werden. Sie ist weder eine Gerätegruppe noch ein weiterer Grow. Ohne explizite Orte bleiben Messwerte möglich; abgeleitete Werte laufen unter leerem Ort, und ein Sensor lässt sich nicht anhand seines Orts von einem zweiten gleichartigen Sensor unterscheiden. Der Seed legt für neue Grows eine Canopy-Zone an, die Oberfläche lässt sie auch entfernen.

Entscheidung: **als „Messorte“ in die Grow-Klimaeinrichtung integrieren**. Im täglichen Klimaüberblick sind sie Kontext und Filter, kein Hauptnavigationspunkt. `Messort hinzufügen` erscheint, wenn ein weiterer Sensorstandort eingerichtet wird; Schlüssel/MQTT-Bezug und Löschen liegen in `Erweiterte Einstellungen`. Der bisherige Begriff „Messzone“ ist für eine Sensorposition unnötig abstrakt. Beim Löschen muss sichtbar sein, welche Sensoren/Geräte ihren Ortsbezug verlieren. Eine Zusammenführung mit Räumen oder Gerätegruppen wäre fachlich falsch, weil eine Anlage mehrere Messorte pro Raum und mehrere Geräte pro Rolle haben kann.

### Geräte

Die Gruppenübersicht zeigt pro Rolle Zahl der Geräte, `an/aus/unbekannt`, aktuelle Störungen und das wichtigste aktive Gerät. Eine Gruppe mit mehreren Geräten erhält eine echte Übersichtsansicht mit jedem Gerät als Statuszeile; bei nur einem Gerät kann sie direkt zur Gerätedetailansicht führen. Die Gruppe ist keine eigene Entität und hat keine eigenen Regeln. Die Gerätedetailansicht zeigt oben Name, Rolle, `angemeldet/verbunden`, letzte Bestätigung, tatsächlichen Ausgang und Kommunikationsfehler. Sichere Aktionen `An`, `Aus` oder Ausgangsregler liegen unmittelbar darunter; bei unbekanntem Zustand sind sie deaktiviert und der Grund ist sichtbar. Mess-/Betriebswerte, Verlauf und Störungen folgen. Name, technische ID, Treiber, Grenzwerte und Zuordnungen liegen unter `Konfiguration`. Ein Direktlink vom Dashboard öffnet dieselbe Detailansicht und behält den Rückweg.

### Grow → Ereignisse / Hauptpunkt Verlauf

Der Hauptpunkt heißt **Verlauf**; darunter steht `Ereignisse und Änderungen deines Grows`, damit klar ist, dass dies ein gemeinsames Protokoll ist. Klimakurven bleiben im Klima-Bereich und können markierte Ereignisse einblenden, statt jeden einzelnen Messpunkt in die Ereignisliste zu mischen. Die Liste unterscheidet `Von dir` und `Automatisch` mit Text und Symbol, nicht allein mit Farbe. Das Formular `Ereignis eintragen` bietet häufige Arten wie `Gegossen` als Schnellwahl, danach Datum/Uhrzeit, optional Titel, Notiz, Foto und bei Bedarf Messort/Gerät. Der Grow ist sichtbar und vorausgewählt. Manuelle Einträge können später samt Art und Zeitpunkt korrigiert werden; automatische Ereignisse bleiben unveränderliche Systembelege. Dieselbe Eingabe ist aus Dashboard und Grow erreichbar, ohne eine zweite Implementierung des Formulars.

## Validierung der sieben Benutzerwege

Die Klickzahlen zählen bewusste Navigations- und Aktionsklicks ab dem genannten Ausgangspunkt; Eingaben in Formularfeldern sind separat beschrieben. Der Ist-Weg bezieht sich auf den Code am 2026-09-28. Diese Prüfung ist ein Szenario-Durchlauf des Entwurfs, noch kein Browser-Usability-Test.

| # | Ausgangspunkt und Absicht | Ist-Weg und Bruch | Ziel-Weg: Klicks/Entscheidungen, Ziel und Kontext | Abkürzung und Sackgasse |
|---|---|---|---|---|
| 1 | Dashboard; Gerätezustand verstehen und betroffenes Gerät öffnen | `Alle Geräte` → `/devices` → Rolle → Karte öffnen (3); ein konkretes Dashboard-Gerät nutzt bereits `/devices?geraet=…` (1). Die Gruppen zeigen Zahlen, aber die eigentliche Bedienung ist in einer Klappkarte. | Zusammenfassung → `Geräte` (1), Rolle → Gruppenübersicht (2), Gerät → Detail (3); auffälliger Gerätezustand → Detail (1). Gruppe zeigt Fehler und jedes Gerät, Detail zeigt Verbindung und Aktion zuerst. | Direktlink spart zwei Klicks. Keine Sackgasse: Gruppe, Detail und Dashboard sind per Rückweg erreichbar. |
| 2 | Dashboard; auffälligen Sensorwert und Verlauf prüfen | Messwertkarte → `/ueberwachung` (1), dort Grow-Auswahl aus lokalem Zustand, Messdetail aufklappen und Klimaverlauf unten suchen; Sensor und Messort sind nicht durch den Link vorgewählt. | Karte → `Grow → Klima` mit fokussierter Messgröße/Sensor/Ort (1). Kopf, Sollband, Messzeit, Sensor und Kurve stehen zusammen; Zeitraum ist eine zusätzliche Entscheidung. | Direkter Wertlink. Falls Sensorzuordnung fehlt, zeigt die Zielkarte dies und bietet `Sensor prüfen`, statt still einen anderen Sensorverlauf zu zeigen. |
| 3 | `Grow verwalten`; Feuchte, Ziele und Phase bearbeiten | `/setup?bereich=grow` (1) zeigt eine lange Folge von Karten, darunter Phase, Ziele, führende Messgröße und Vorlage; weitere Regelungsdetails sind dazwischen. | `Grow` → `Phasen & Ziele` (2), dort `Aktuelle Phase`, `Zielbereiche & Licht` oder `Feuchteführung` (eine klare Inhaltswahl). Gewählter Grow und Phase bleiben im Kopf. | Dashboard-Phase/Zielabweichung kann direkt in den passenden Abschnitt führen (1). Keine leere Einstellungsseite ohne Grow-Kontext. |
| 4 | Ausgewählte Phasenvorlage vollständig bearbeiten | Heute: Vorlagenkarte im Grow-Reiter → Auswahl zeigt nur Beschreibung/Phasenliste → `Vorlage anwenden`; keine Editor-Aktion in der Oberfläche. | `Grow → Phasen & Ziele → Vorlagen` (3), Vorlage wählen (4), bei Systemvorlage `Als eigene Vorlage bearbeiten` (5), Phase/Abschnitt wählen und `Neue Version speichern`. Kopf und Phasenliste halten den Zusammenhang. | Katalog direkt aus der Vorlagenkarte. Fehlt ein editierbares Feld oder eine Validierung, ist der Weg noch nicht fertig. |
| 5 | Sensor an einem weiteren Ort einrichten | `Einstellungen → Grow → Messzonen` und Sensoranlage unter Hardware; die Ortsentscheidung ist räumlich getrennt. | `Grow → Klima → Messorte & Sensoren` (2–3), `Messort hinzufügen`, Sensor zuordnen; danach Wert im Klimaüberblick mit Ort prüfen. | Aus einer Sensorwarnung direkt dorthin. Ohne zusätzliche Orte bleibt der Ein-Sensor-Fall nutzbar. |
| 6 | Über Gerätegruppe zu einem Gerät, prüfen und schalten | `/devices` → Rolle → Gerät/Karte öffnen (3); Bedienung, Rolle, technische Daten, Historie und Konfiguration stehen in derselben Klappkarte. | `Geräte` → Rolle (2) → Gerät (3), Status und sichere Aktion ohne weiteren Aufklappschritt. Verlauf/Konfiguration je ein weiterer Klick. | Dashboard-Gerät → Detail (1). Unbekannte Verbindung verhindert eine blinde Schaltaktion und erklärt den Grund. |
| 7 | Verlauf öffnen und `Gegossen` eintragen | `Verlauf` → `Eintrag hinzufügen` → Art `Gegossen` → speichern (4); Grow-Auswahl beruht auf der zuletzt gespeicherten Auswahl. Manuelle Einträge sind später bearbeitbar. | `Verlauf` (1) → `Gegossen` (2) → sichtbaren Grow/Datum prüfen → `Speichern` (3), oder Dashboard/Grow → `Ereignis eintragen` → `Gegossen` → Speichern. Ziel ist die Grow-Ereignisliste mit markiertem neuen Eintrag. | Vorgewählter Grow spart Auswahl, wird aber immer angezeigt. Bei mehreren aktiven Grows muss eine falsche Zuordnung vor dem Speichern korrigierbar sein. |

## Umsetzungsvoraussetzungen

1. URL-fähigen Grow-Kontext und fokussierte Links für Messgröße, Sensor, Ort und Gerät festlegen; lokale Auswahl allein reicht für Direktlinks nicht.
2. Klima-API/Darstellung prüfen: Die heutige Messwertkarte kennt `sensor_id`, der Graph lädt eine Messgrößenserie. Für mehrere gleichartige Sensoren muss die Serie explizit nach Sensor/Ort gefiltert oder als klar beschriftete Mehrfachkurve geliefert werden.
3. Vorlagen-Editor und UI-Ablauf zum Speichern einer neuen Version auf der bestehenden Anlegen-API aufbauen; Systemvorlagen bleiben unveränderlich. Vor dem Ersetzen laufender Phasen braucht es eine ausdrückliche Vorschau und Bestätigung.
4. Ereignisformular auf einen gemeinsamen, kontextfähigen Baustein umstellen. Ein optionaler Messort/Gerätebezug braucht API- und Datenmodellprüfung; der aktuelle Schnell-Eintrag übergibt nur `grow_id`, Art, Titel und Notiz.
5. Geräteansicht in Gruppenübersicht, primären Gerätestatus/Bedienung und sekundäre Konfiguration gliedern, ohne die vorhandenen Sicherheits- und Verfügbarkeitsprüfungen zu umgehen.

Akzeptanz für die Oberfläche: Alle sieben Wege im Browser mit einem Grow und mit mehreren Grows durchspielen, einschließlich zweier Sensoren derselben Messgröße, eines nicht erreichbaren Geräts und einer mitgelieferten Vorlage. Dabei Klickzahl, Kontext im Seitenkopf, Fokus nach Navigation, Rückweg, Mobilansicht und Tastaturbedienung prüfen.

## Umsetzungsstand (WP-519)

Grow ist Hauptpunkt mit URL-fähiger Auswahl und Aufgabenreitern. Dashboard-Messwerte öffnen ein fokussiertes Klima-Detail; dessen Kurve lädt nach Sensor oder Messort getrennt. Vorlagen besitzen einen Editor mit Phasen, Zielbändern, Rampen, Lichtplan, Priorität und Sicherheitsgrenzen sowie versioniertem Speichern. Messorte sind Teil der Grow-Einrichtung. Geräte zeigen Gruppen, Zustand und verfügbare direkte Aktionen. Im Verlauf öffnet `Gegossen` ein vorausgewähltes Formular mit optionalem Messort und Gerät. Der lokale Browserdurchlauf prüfte die Hauptwege und eine mitgelieferte Vorlage mit Testdaten; die lokale Anlage hatte keine Messsensoren. Die Kombination aus mehreren Grows, zwei gleichen Sensoren, getrennten Messorten sowie Mobil- und Tastaturbedienung bleibt als eigene Abnahme mit passenden Daten offen.
