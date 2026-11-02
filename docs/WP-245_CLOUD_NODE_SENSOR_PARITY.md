# WP-245 — Cloud-Node-Assistent auf Sensor-Parität bringen

**Status:** TODO  
**Abhängigkeiten:** WP-186b / ADR-0026, WP-160, WP-166c, WP-175, WP-220

## Ausgangslage

Die Firmware unterstützt bereits mehrere Sensortypen und deren Laufzeitkonfiguration. Insbesondere ist die kapazitive Substratfeuchte vollständig implementiert: Pin, Aktivierung, Rohwertmessung sowie die individuelle Zweipunkt-Kalibrierung über `sensor.soil.raw_dry` und `sensor.soil.raw_wet` sind vorhanden.

Der lokale Hub-Assistent bildet diesen Stand bereits besser ab. Dort kann beim Einrichten eines Knotens Substratfeuchte ausgewählt werden. Nach der Einrichtung kann der Sensor direkt über die Oberfläche abgeglichen werden: einmal an der Luft und einmal im Wasser. Die Oberfläche liest dafür mehrere serielle Rohwerte, bildet einen Mittelwert und schreibt die beiden Kalibrierpunkte auf den Node.

Der Cloud-Assistent unter `frontend/app/setup/node/page.tsx` ist dagegen derzeit auf genau einen Klimasensor beschränkt. Das Feld `Sensor am Board` bietet nur:

- SHT3x / M5Stack ENV II/III,
- DHT22,
- keinen Sensor.

Substratfeuchte und die bereits von Firmware und lokalem Assistenten unterstützte Wägezelle/HX711 tauchen dort nicht auf. Dadurch entsteht beim Benutzer der falsche Eindruck, diese Sensoren würden in der Cloud-Betriebsart technisch nicht unterstützt.

Zusätzlich ist das heutige Dropdown konzeptionell zu eng: Ein Node kann gleichzeitig unterschiedliche Messaufgaben übernehmen, zum Beispiel Klima **und** Substratfeuchte. Eine Exklusivauswahl `Sensor am Board` bildet das Hardwaremodell deshalb nicht vollständig ab. Nur DHT22 und SHT3x müssen weiterhin gegenseitig ausgeschlossen bleiben, weil beide dieselben Messgrößen liefern.

## Ziel

Der Cloud-Einrichtungsweg soll hinsichtlich der unterstützten ESP32-Sensorik denselben Funktionsumfang wie der lokale Einrichtungsweg anbieten.

Ein Benutzer darf aus der Cloud-Oberfläche nicht wissen müssen, welche `SET sensor.*`-Schlüssel die Firmware besitzt. Er wählt die tatsächlich angeschlossenen Sensoren aus, gibt gegebenenfalls die Anschlüsse an und wird bei Sensoren mit notwendigem Abgleich direkt durch die Kalibrierung geführt.

## Umfang

### 1. Sensorauswahl nicht mehr als Einzelauswahl modellieren

Das heutige Dropdown `Sensor am Board` wird durch eine Bestückungsauswahl ersetzt.

Mindestens unterstützt werden:

- Temperatur + Luftfeuchte über SHT3x / M5Stack ENV II/III,
- Temperatur + Luftfeuchte über DHT22,
- Substratfeuchte über kapazitiven Analogsensor,
- Gewicht über Wägezelle + HX711,
- kein Sensor.

SHT3x und DHT22 bleiben gegenseitig exklusiv. Alle fachlich unabhängigen Sensoren dürfen gleichzeitig aktiviert werden, beispielsweise:

- SHT3x + Substratfeuchte,
- DHT22 + Substratfeuchte,
- SHT3x + Substratfeuchte + Waage.

### 2. Pin-Konfiguration vollständig abbilden

Die Cloud-Oberfläche schreibt dieselben Laufzeitfelder wie die Firmware bereits versteht.

Für Substratfeuchte mindestens:

- `sensor.soil.pin`
- `sensor.soil.enabled`

Dabei gilt weiterhin die Firmware-Regel: Analogsensoren müssen auf ADC1 liegen, also GPIO 32–39. Die Oberfläche soll nur gültige Anschlüsse anbieten bzw. ungültige Eingaben vor dem Schreiben verständlich ablehnen.

Für die Waage mindestens:

- `sensor.weight.dout`
- `sensor.weight.sck`
- `sensor.weight.enabled`

Die vorhandenen Firmware-Prüfungen bleiben die letzte Instanz. Die Oberfläche soll dieselben offensichtlichen Fehler aber möglichst vor dem Schreiben verhindern.

### 3. Substratfeuchte direkt im Cloud-Flow kalibrieren

Nach dem Flashen und Einrichten bleibt die serielle Web-Serial-Verbindung für einen Kalibrierungsschritt nutzbar.

Die Oberfläche führt durch zwei Messungen:

1. **An der Luft**
   - Sensor trocken und frei halten.
   - Mehrere Zeilen `Substratfeuchte: Rohwert <n>` lesen.
   - Mittelwert bilden.
   - Als `sensor.soil.raw_dry` schreiben.

2. **Im Wasser**
   - Nur den vorgesehenen Sensorbereich bis zur Markierung eintauchen.
   - Wieder mehrere Rohwerte lesen und mitteln.
   - Als `sensor.soil.raw_wet` schreiben.

Anschließend werden beide Werte gespeichert. Der Benutzer soll keine ADC-Zahlen abschreiben oder eine Konsole bedienen müssen.

Die vorhandene lokale Implementierung in `frontend/app/knoten/NodeAssistent.tsx` ist hierfür die Referenz und soll nicht als zweite, abweichende Logik neu erfunden werden. Gemeinsame Kalibrierlogik soll nach Möglichkeit in eine wiederverwendbare Komponente/Funktion gezogen werden.

### 4. Waagen-Kalibrierung ebenfalls angleichen

Wenn die Wägezelle im Cloud-Assistenten angeboten wird, muss auch ihr vorhandener Abgleich erreichbar sein:

- leer tarieren,
- bekanntes Gewicht eingeben,
- Rohwert mit Gewicht erfassen,
- Kalibrierwerte speichern.

Auch hier ist der lokale Assistent die Referenz.

### 5. Abschlusszustand eindeutig machen

Der Cloud-Assistent zeigt nach der Einrichtung je ausgewähltem Sensor mindestens einen der Zustände:

- eingerichtet und liefert Werte,
- eingerichtet, aber noch zu kalibrieren,
- keine Rohwerte empfangen / Anschluss prüfen,
- ungültige Konfiguration von der Firmware abgelehnt.

Ein Node darf nicht als vollständig eingerichtet erscheinen, wenn ein aktivierter Sensor wegen fehlender Pflichtkalibrierung noch keine fachlichen Messwerte veröffentlichen kann.

## UX-Vorgabe

Die Oberfläche beschreibt die Hardware aus Sicht des Benutzers, nicht über Firmware-Schlüssel.

Beispiel für Substratfeuchte:

1. `Substratfeuchte` aktivieren.
2. Anschluss auswählen.
3. Board flashen und einrichten.
4. `Sensor kalibrieren`.
5. `An der Luft messen`.
6. `Im Wasser messen`.
7. Bestätigung: `Kalibrierung gespeichert` und aktueller Prozentwert, sobald verfügbar.

Keine manuelle Eingabe von `raw_dry`, `raw_wet` oder seriellen Befehlen im normalen Produktweg.

## Technische Leitplanken

- Die Firmware bleibt die Quelle der Wahrheit für zulässige Konfigurationen.
- Keine festen universellen Trocken-/Nasswerte: Die Kalibrierung gehört zum einzelnen Sensor.
- Ein unkalibrierter Substratfeuchte-Sensor veröffentlicht weiterhin keinen erfundenen Prozentwert.
- Rohwerte dürfen für Diagnose und Kalibrierung sichtbar sein, sind aber kein normaler Messwert der Produktoberfläche.
- Der Cloud-Weg verwendet den bestehenden Web-Serial-Transport; kein zusätzlicher Transportweg nur für Kalibrierung.
- Lokaler und Cloud-Assistent sollen für Sensor-Konfiguration und Kalibrierung möglichst dieselben UI-/Protokollbausteine verwenden, damit die beiden Betriebsarten nicht erneut auseinanderlaufen.

## Akzeptanzkriterien

1. In der Cloud-Oberfläche kann ein neuer Node mit Substratfeuchte eingerichtet werden, ohne Konsole oder manuelle `SET`-Befehle.
2. Klima und Substratfeuchte können gleichzeitig auf demselben Node aktiviert werden.
3. SHT3x und DHT22 können nicht gleichzeitig aktiviert werden.
4. Für Substratfeuchte werden ausschließlich ADC1-Pins zugelassen bzw. verständlich abgelehnt.
5. Nach dem Flashen kann `An der Luft` gemessen und als `sensor.soil.raw_dry` gespeichert werden.
6. Danach kann `Im Wasser` gemessen und als `sensor.soil.raw_wet` gespeichert werden.
7. Für beide Kalibrierpunkte wird nicht nur ein Einzelwert, sondern ein Mittelwert mehrerer serieller Rohwerte verwendet.
8. Nach vollständiger Kalibrierung veröffentlicht der Node `substrate_moisture` in Prozent; ohne vollständige Kalibrierung weiterhin nicht.
9. Eine Wägezelle/HX711 kann im Cloud-Assistenten ausgewählt und über den vorhandenen Zwei-Punkt-Abgleich kalibriert werden.
10. Der lokale Hub-Assistent behält seine bisherigen Fähigkeiten.
11. Gemeinsame Sensor-/Kalibrierlogik ist nicht als zwei voneinander unabhängige Implementierungen dupliziert.
12. Automatisierte Frontend-Tests decken mindestens Mehrfachsensorauswahl, Ausschluss DHT22/SHT3x, Substratfeuchte-Konfigurationswerte und die Übernahme beider Kalibrierpunkte ab.

## Nicht Teil dieses Arbeitspakets

- neue Sensortypen in der Firmware entwickeln,
- automatische fachliche Bestimmung eines optimalen Bewässerungszeitpunkts,
- Änderung der Prozentformel der Substratfeuchte,
- drahtlose Neukalibrierung eines bereits abgebauten Nodes ohne seriellen Zugriff,
- Hardware-Erkennung durch automatische elektrische Identifikation angeschlossener Sensoren.

## Relevante bestehende Implementierung

- `firmware/esp32/core/soil_moisture.h`
- `firmware/esp32/core/node_config.cpp`
- `firmware/esp32/src/main.cpp`
- `frontend/app/knoten/NodeAssistent.tsx`
- `frontend/app/setup/node/page.tsx`
- `frontend/lib/nodeSetup.ts`
- `frontend/lib/webserial.ts`

## Hintergrund des Befunds

Der Befund entstand beim realen Cloud-Onboarding: Unter `Neuen Knoten hinzufügen` erscheint bei `Sensor am Board` nur Temperatur/Luftfeuchte, obwohl derselbe Firmware-Stand Substratfeuchte bereits unterstützt und der lokale Assistent diese Fähigkeit anbietet. Das Arbeitspaket schließt deshalb keine Firmware-Lücke, sondern eine Produkt- und Oberflächenlücke zwischen den beiden Einrichtungswegen.
