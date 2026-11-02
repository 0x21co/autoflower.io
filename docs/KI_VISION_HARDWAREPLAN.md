# KI-Vision-Hardwareplan

> **Einordnung:** Das [Produktkonzept](PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md)
> führt bei Produktrolle, Nutzen und Grenzen. Dieser Plan führt bei Hardwarevarianten,
> Aufnahme, Synchronisierung und Cloud-/Edge-Aufteilung; er belegt keine fertige Umsetzung.
> Die gemeinsame Paketzuordnung steht im
> Produktkonzept.

**Stand:** 2026-09-08  
**Status:** Verbindliche Planungsgrundlage für die weitere Arbeitspaket-Zerlegung  
**Gilt zusammen mit:** `docs/PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md`, `docs/CAMERA_EDGE_NODE.md`, `docs/VISION_EDGE_SENSOR_FUSION.md`

> **Nachtrag (2026-09-11): Der Thermal-Strang (MLX90640, §2/§5/§12/§13) ist
> vollständig zurückgebaut — WP-247/248/249/250/252/253/273.** Die RGB-/Thermal-
> Kopplung (§12) blieb ohne echte optische Kalibrierung (WP-248, Hardware-Spike, nie
> gebaut) eine grobe Näherung über deklarierte Sichtfeld-Winkel; der Mehrwert der
> Kennzahlen stand in keinem Verhältnis zur dauerhaften Komplexität (eigener
> Sensor-Typ, eigene Tabellen, eigener Ingest-Pfad). Benutzerentscheidung (WP-274). Dieser Plan bleibt als historische Begründung stehen,
> nicht als aktueller Zielzustand — die RGB-Kette (§10/§19 Schritt G, WP-237) und die
> `PlantObservation`-Klammer (§8/§9, WP-245) sind davon unberührt und bleiben in
> Kraft, nur mit zwei statt drei Quellenarten.

---

## 1. Ziel

AutoFlower soll aus sichtbarer Pflanzenentwicklung, räumlicher Blatttemperatur und Klima eine gemeinsame, zeitlich konsistente Pflanzenbeobachtung erzeugen.

Der Kern ist nicht „Bild an ein Sprachmodell schicken“, sondern:

```text
Rohdaten
  ↓
Qualitätsprüfung
  ↓
reproduzierbare Kennzahlen
  ↓
Trend
  ↓
Abweichung vom eigenen Verlauf
  ↓
multivariate Einordnung
  ↓
KI-Erklärung mit Evidenz und Unsicherheit
  ↓
spätere Prüfung, ob die Aussage richtig war
```

Die Pflanzenintelligenz bleibt **beobachtend**. Aus Bild-, Thermal- oder KI-Ergebnissen entsteht kein direkter Gerätesteuerungspfad.

---

## 2. Aktueller Hardwarestatus

Wichtig für Planung und Akzeptanzkriterien:

- **Logitech Brio:** vorhanden und als hochwertige RGB-Referenzkamera vorgesehen.
- **Temperatur-/Luftfeuchtesensorik:** vorhanden bzw. Bestandteil der bestehenden Sensorwelt.
- **Thermal-/Infrarotkamera MLX90640:** **bestellt, aber aktuell noch nicht vorhanden und noch nicht praktisch getestet.**
- Ein vorhandener NCIR/MLX90614 ist **nicht** die Zielhardware für das Vision-Produkt, sobald ein MLX90640 verfügbar ist.

Daraus folgt:

> Keine Arbeitspaket-Abnahme darf heute voraussetzen, dass der konkrete MLX90640-Aufbau bereits praktisch validiert wurde. Sichtfeld, Montage, Gehäuse, Temperaturqualität und RGB-/Thermal-Registrierung müssen nach Eintreffen der Hardware empirisch geprüft werden.

---

## 3. Minimale sinnvolle Vision-Hardware

Für den Vision-Kern werden nur drei Informationsarten als notwendig betrachtet:

1. **RGB-Bild** — sichtbare Entwicklung, Wachstum, Farbe, Blattstellung, sichtbare Auffälligkeiten.
2. **Thermalbild** — räumliche Pflanzen-/Blatttemperatur.
3. **Lufttemperatur + Luftfeuchtigkeit** — Umgebungskontext und VPD.

Zusätzliche Sensoren wie Substratfeuchte, Gewicht oder CO₂ können den Pflanzenstatus später deutlich verbessern, sind aber **nicht Voraussetzung für die Vision-Architektur**.

Eine zweite RGB-Kamera ist ebenfalls **optional**, nicht Teil des Standard-Mindestaufbaus.

---

## 4. Thermal ersetzt die separate IR-Punktmessung

Sobald ein MLX90640-Array zuverlässig läuft, wird ein separater MLX90614/NCIR nicht mehr als notwendige Produkthardware betrachtet.

Begründung:

- NCIR liefert im Wesentlichen einen gemittelten Objekt-Temperaturwert über sein Sichtfeld.
- MLX90640 liefert eine 32 × 24 Matrix mit 768 Temperaturpunkten.
- Daraus können räumliche Kennzahlen gebildet werden, zum Beispiel:
  - `canopy_temp_p50`
  - `canopy_temp_p90`
  - `thermal_spread`
  - `hotspot_area`
  - `leaf_air_delta`
  - `leaf_vpd`
  - `thermal_anomaly_score`

Produktentscheidung:

> **MLX90640 ist die bevorzugte Zielhardware. NCIR bleibt nur als günstiger alternativer Einstieg oder Entwicklungsweg relevant.**

---

## 5. Bevorzugte Thermal-Hardware je Variante

### 5.1 Raspberry-Pi-/High-Quality-Variante

Bevorzugt:

```text
MLX90640-D55
32 × 24
ca. 55° Sichtfeld
I²C
```

Grund:

Bei nur 32 × 24 Temperaturpunkten ist ein engeres Sichtfeld für die Pflanzenanalyse wertvoll, weil mehr Thermal-Pixel tatsächlich auf der Pflanzenfläche liegen.

Das verbessert insbesondere:

- räumliche Temperaturauflösung auf dem Canopy,
- Hotspot-Erkennung,
- RGB-/Thermal-Registrierung,
- Zuordnung von Temperaturen zu einzelnen Pflanzenbereichen.

### 5.2 M5Stack-/No-Pi-Variante

Bevorzugt:

```text
M5Stack Unit Thermal U016
MLX90640
32 × 24
110° × 75°
I²C / Grove
```

Diese Unit ist für einen M5Stack/ATOM-Sensorknoten geeignet und benötigt keinen zusätzlichen eigenen ESP32.

Die `Thermal2` ist für diesen Anwendungsfall weniger attraktiv, weil sie selbst bereits einen zusätzlichen ESP32 enthält.

Einschränkung:

Das 110° × 75° Sichtfeld ist deutlich weiter als bei D55. Die Cloud-/Edge-Software muss deshalb stärker mit Crop, Kalibrierung und Registrierung arbeiten.

---

## 6. Variante A — Raspberry Pi + Logitech Brio + Thermal

### Hardware

```text
Logitech Brio 4K
      │ USB
      ▼
Raspberry Pi 4 oder neuer
      ▲
      │ I²C
MLX90640-D55

Temperatur/RH
      │
      └── zeitlich derselben Observation zugeordnet
```

### Rolle des Raspberry Pi

Der Pi ist hier **kein Local Hub für AutoFlower**, sondern ein optionaler Vision-/Camera-Edge-Knoten.

Seine Aufgaben:

1. Brio stabil erkennen.
2. Belichtung, Fokus und Weißabgleich reproduzierbar setzen.
3. RGB-Aufnahmen zeitgesteuert erzeugen.
4. Thermal-Matrix auslesen.
5. Aufnahmen zeitlich zusammenführen.
6. Qualitätsprüfung durchführen.
7. Daten bei Netzausfall lokal puffern.
8. RGB, Thermal und Metadaten an die Cloud senden.

Später optional:

- Pflanzensegmentierung lokal,
- RGB-/Thermal-Registrierung lokal,
- einfache reproduzierbare Kennzahlen lokal.

Die langfristige Pflanzenintelligenz, Grow-Historie, Nutzerfeedback und Prognosebewertung bleiben zentrale Plattformfunktionen.

### Vorteil

- beste RGB-Bildqualität,
- sehr kontrollierbare Kameraeinstellungen,
- gute Synchronisierung,
- RGB und Thermal können mechanisch fest gekoppelt werden,
- lokale Vorverarbeitung möglich.

### Nachteil

- zusätzliches Linux-Gerät beim Kunden,
- Netzteil, OS, Updates, Speicher und Installation,
- höhere Hardware- und Supportkomplexität.

Diese Variante ist daher **High Quality / Advanced Vision**, nicht zwingender Cloud-Standard.

---

## 7. Variante B — reine Cloud-Variante ohne Raspberry Pi

Die Cloud-Variante soll dem ursprünglichen motherplant.io-Prinzip folgen:

> Kleine internetfähige Nodes beim Kunden, zentrale Intelligenz in der Cloud.

### RGB-Kamera

Bevorzugte M5Stack-Kamera:

```text
M5Stack Unit CamS3-5MP
ESP32-S3
5 MP
Wi-Fi
```

Wichtig:

> Die CamS3-5MP ist kein passives Kameramodul, das an einen ATOM angeschlossen werden muss. Sie ist selbst ein vollständiger ESP32-S3-Kameranode und soll ihr JPEG direkt per HTTPS an AutoFlower senden.

Alternative kompakte Ein-Gerät-Lösung:

```text
M5Stack AtomS3R-M12
ESP32-S3
3 MP OV3660
Wi-Fi
Grove
```

Für die reine Bildqualität bleibt die CamS3-5MP die bevorzugte M5Stack-Referenz.

### Thermal + Klima

Separater kleiner Sensorknoten:

```text
ATOM Lite / AtomS3
      │
      ├── M5Stack Unit Thermal U016 / MLX90640
      └── ENV-IV / SHT40 Temperatur + RH
```

Falls mehrere Grove-I²C-Geräte am selben ATOM betrieben werden, kann ein Grove-/Unit-Hub verwendet werden, sofern Adressen und elektrische Randbedingungen passen.

### Datenfluss

```text
CamS3-5MP ───────────────┐
JPEG + Zeitstempel       │
                         │
ATOM + Thermal ──────────┤
32×24 Matrix             │
                         ├── Internet ──▶ motherplant Cloud
ATOM + Temp/RH ──────────┤                  │
Messwerte                │                  ▼
                         │           Plant Observation
                         └──────────────▶ Sensor Fusion
```

Kein Raspberry Pi ist notwendig.

---

## 8. Hardwareunabhängiger gemeinsamer Vertrag

Beide Varianten müssen dieselbe logische Beobachtung erzeugen. `PlantObservation` ist
eine zeitlich zugeordnete Zusammenstellung typisierter Quellen aus PI-01/WP-239,
keine neue gemeinsame Tabelle für Rohmessungen und Kennzahlen. Jede Quelle behält
Referenz, eigenen Aufnahmezeitpunkt, Einheit, Herkunft, Version und Qualitätsgrund.
Das folgende Schema ist eine fachliche Skizze; der vollständige Vertrag wird in WP-239
festgelegt. Fehlende Quellen bleiben zulässig und sichtbar.

```text
PlantObservation
  observation_id
  grow_id
  zone_id
  captured_at

  sources:
    canopy_rgb
    canopy_thermal
    climate

  visual_metrics:
    canopy_cover
    growth_rate
    green_index
    leaf_angle

  thermal_metrics:
    canopy_temp_p50
    canopy_temp_p90
    thermal_spread
    hotspot_area
    leaf_air_delta
    leaf_vpd

  quality:
    rgb_quality
    thermal_quality
    registration_quality
```

Ob die Daten über:

```text
Brio -> Raspberry Pi -> Cloud
```

oder:

```text
CamS3 -> Cloud
ATOM Thermal -> Cloud
ATOM Klima -> Cloud
```

kommen, darf für nachgelagerte Pflanzenintelligenz keine Rolle spielen.

Der Raspberry Pi ist damit **eine optionale Ausführungsvariante**, keine Architekturvoraussetzung.

---

## 9. Synchronisierung

### Raspberry-Pi-Variante

Der Pi kann RGB und Thermal direkt in einem gemeinsamen Capture-Zyklus erfassen.

Beispiel:

```text
10:00:00 RGB
10:00:01 Thermal
10:00:02 Klima
```

### No-Pi-Cloud-Variante

Mehrere Nodes synchronisieren ihre Uhr und liefern exakte Zeitstempel.

Beispiel:

```text
09:59:58 Klima
10:00:01 Thermal
10:00:03 RGB
```

Die Cloud ordnet sie innerhalb eines definierten Zeitfensters derselben `PlantObservation` zu.

Fehlende Quellen bleiben sichtbar:

```text
RGB      OK
Thermal  OK
Klima    MISSING
```

Es werden keine Werte erfunden oder still ersetzt.

---

## 10. RGB-Auswertung

Die RGB-Kamera wird fachlich als Sensor behandelt.

Erste Zielkennzahlen:

- `canopy_cover`
- `growth_rate`
- `green_index`
- `color_uniformity`
- `leaf_angle`
- später `anomaly_score`

Der Trend ist wichtiger als ein universeller Absolutwert.

Beispiel:

Nicht:

> Green Index 0,68 ist schlecht.

Sondern:

> Green Index ist innerhalb von vier Tagen von 0,74 auf 0,68 gefallen.

---

## 11. Thermal-Auswertung

Thermal wird nicht primär als sichtbares „Wärmebild-Feature“ behandelt, sondern als Messkanal.

Zielkennzahlen:

- `canopy_temp_p50`
- `canopy_temp_p90`
- `thermal_spread`
- `hotspot_area`
- `leaf_air_delta`
- `leaf_vpd`
- `thermal_anomaly_score`

Die absoluten Thermalwerte werden immer mit Quelle, Qualität und zeitlich passendem Luftzustand bewertet.

---

## 12. RGB-/Thermal-Fusion

Zielpipeline:

```text
RGB
 │
 ▼
Pflanzensegmentierung
 │
 ▼
Pflanzenmaske
 │
 ├─────────────┐
 │             │
 │          Thermal
 │             │
 └──────┬──────┘
        ▼
Temperatur nur auf erkannter Pflanzenfläche
```

Dadurch sollen Topf, Zeltwand, Gestänge und Substrat die Pflanzen-/Blatttemperatur nicht unbemerkt verfälschen.

Bei der D55-Variante ist diese Kopplung geometrisch einfacher. Beim M5Stack U016 muss das weitere Sichtfeld in der Kalibrierung berücksichtigt werden.

---

## 13. Gehäuse- und Montageplan für Thermal

### 13.1 Aktueller Stand

Die Thermal-Hardware ist **noch nicht vorhanden**. Deshalb wird aktuell **kein endgültiges Gehäuse festgelegt oder gekauft**.

Der erste reale Hardwaretest erfolgt zunächst offen bzw. mit einer einfachen provisorischen Halterung.

### 13.2 Warum später ein Gehäuse sinnvoll ist

Für Dauerbetrieb im Grow-Zelt sollen geschützt werden:

- Platine,
- Lötstellen,
- Steckverbinder,
- Kabelzug,
- Elektronik gegen Staub und hohe Luftfeuchtigkeit,
- Elektronik gegen unbeabsichtigtes Berühren oder Anstoßen.

### 13.3 IR-Optik darf nicht hinter normales transparentes Material

Die Sensoröffnung darf nicht einfach hinter normales Glas, Acryl oder beliebigen transparenten Kunststoff gelegt werden.

Das Gehäuse soll daher entweder:

- die Thermal-Optik offen lassen,
- oder später nur ein ausdrücklich für den relevanten langwelligen IR-Bereich geeignetes Fenster verwenden.

Für den Prototyp gilt:

> **Sensoroptik frei, Elektronik geschützt.**

Eine kurze mechanische Blende darf das definierte Sichtfeld nicht abschneiden.

### 13.4 Testreihenfolge nach Eintreffen

1. Modul elektrisch in Betrieb nehmen.
2. Rohmatrix auslesen und Plausibilität prüfen.
3. Praktisches Sichtfeld im realen Zelt messen.
4. Sinnvollen Abstand zur Pflanze bestimmen.
5. Prüfen, wie viel Pflanzenfläche gegenüber Hintergrund erfasst wird.
6. Temperaturverteilung mit Lufttemperatur plausibilisieren.
7. RGB-/Thermal-Ausrichtung mit der Referenzkamera testen.
8. Erst danach endgültige Halterung und Gehäuse dimensionieren.

### 13.5 Ziel für die Raspberry-Pi-/Brio-Variante

Langfristig wird ein gemeinsamer mechanischer Kamerakopf bevorzugt:

```text
┌─────────────────────────────────┐
│      motherplant Vision Head     │
│                                 │
│   [ RGB / Brio ]   [ Thermal ]  │
│                        ◉        │
└─────────────────────────────────┘
             │
          Halterung
```

Ziel:

- definierter Abstand zwischen RGB und Thermal,
- definierter Winkel,
- reproduzierbare Montage,
- einfachere RGB-/Thermal-Registrierung,
- Kunde richtet nur einen gemeinsamen Kopf auf die Pflanze.

Das Gehäuse ist damit langfristig nicht nur Schutz, sondern Teil der **Kalibrierungsgeometrie**.

---

## 14. Zweite RGB-Kamera

Eine zweite RGB-Kamera ist nicht Teil des Standard-Mindestaufbaus.

Priorität:

```text
1. eine gute RGB-Kamera
2. Thermal
3. saubere RGB-/Thermal-Fusion
4. erst danach Nutzen einer zweiten RGB-Perspektive validieren
```

Eine spätere `under_canopy_rgb` kann unteren Bestand, Stamm und Substratoberfläche ergänzen, darf aber nur eingeführt werden, wenn ein realer zusätzlicher Produktnutzen gegenüber Kosten und Installationsaufwand nachgewiesen ist.

---

## 15. Qualitätsprüfung vor KI

Vor jeder vergleichenden Analyse stehen technische Quality Gates.

RGB mindestens:

- Helligkeit plausibel,
- keine starke Über-/Unterbelichtung,
- ausreichende Schärfe,
- Kamera nicht verdeckt,
- Perspektive weiterhin vergleichbar.

Thermal mindestens:

- vollständige plausible 32×24 Matrix,
- ausreichend gültige Pixel,
- technisch plausibler Wertebereich,
- Sensor antwortet innerhalb des Capture-Fensters,
- Registrierungsqualität ausreichend, wenn RGB-/Thermal-Fusion verwendet wird.

Bei bewegter Kamera werden vergleichende Bildkennzahlen pausiert, statt falsche Wachstumswerte zu erzeugen.

---

## 16. Pflanzenintelligenz

Die zentrale Auswertung verbindet:

```text
RGB-Verlauf
   +
Thermal-Verlauf
   +
Lufttemperatur / RH / VPD
   +
Grow-Phase und Historie
   ↓
Zustand
   ↓
Trend
   ↓
Abweichung
   ↓
multivariater Befund
   ↓
KI-Erklärung mit Evidenz und Unsicherheit
```

Beispiel:

> Seit drei Beobachtungen ist ein Teil des rechten Bestands thermisch wärmer als im persönlichen Vergleichsbereich. Gleichzeitig hat sich die Blattstellung verändert. Lufttemperatur und Luftfeuchtigkeit lagen im bisherigen Bereich. Eine Ursache ist daraus nicht belegt; prüfe zunächst Wasserverfügbarkeit, Lichtabstand und Messposition.

Keine unbelegte Krankheitsdiagnose und kein direkter Geräteeingriff.

---

## 17. Persönliche Baseline

Die primäre Referenz ist der konkrete Grow, nicht ein universeller Grenzwert.

Das System lernt beispielsweise:

- typische Blatttemperatur bei vergleichbarem Klima,
- typischen Temperaturunterschied Blatt zu Luft,
- normale Wachstumsrate je Phase,
- normale Blattstellung je Tageszeit,
- normale Thermal-Verteilung innerhalb des Bestands.

Dadurch kann früh „ungewöhnlich für diese Pflanze/diesen Grow“ erkannt werden, bevor eine Diagnose versucht wird.

---

## 18. Feedback und Selbstprüfung

Relevante Hinweise sollen später bestätigt oder verworfen werden können.

Damit werden messbar:

- Bestätigungsquote,
- Fehlalarme,
- Vorlaufzeit,
- Prognosequalität,
- Nutzen je Befundtyp.

Die Plattform soll langfristig ihre eigenen überprüfbaren Aussagen bewerten können.

---

## 19. Empfohlene Arbeitspaket-Reihenfolge

A–N benennen technische Teilschritte, keine zweite Reihe eigenständiger Arbeitspakete.
Die Zuordnung zu PI und WP
ist die gemeinsame Planungsübersicht. Die Reihenfolge ist keine starre Abhängigkeitskette:
Der Hardwaretest E kann nach Eintreffen parallel starten. Pflanzenbezogene Thermalwerte H
setzen eine validierte Pflanzenzuordnung voraus; bei RGB-Masken ist dafür I erforderlich.
Unmaskierte Matrixstatistiken dürfen nur als Szenentemperaturen bezeichnet werden.

### A — Hardwareunabhängiger Observation-Vertrag

RGB, Thermal, Klima, Zeitpunkt, Grow, Zone, Quelle und Qualität gemeinsam modellieren.

### B — Cloud-Observation-Synchronisierung

Unabhängige Nodes anhand von Zeitfenster bzw. Observation-ID zusammenführen.

### C — RGB-Source-Pfad

Brio/Pi und CamS3 als zwei Quellenvarianten auf denselben Cloud-Vertrag bringen.

### D — Thermal-Source-Pfad

MLX90640-Rohmatrix transportieren, speichern und qualitätsprüfen.

### E — Hardware-Spike nach Eintreffen des bestellten Thermal-Moduls

Praktisch validieren:

- Treiber,
- Sichtfeld,
- Montageabstand,
- Messstabilität,
- Drift/Noise,
- benötigte Sampling-/Mittelungslogik,
- Gehäuseanforderungen,
- RGB-/Thermal-Ausrichtung.

### F — RGB Quality Gate

Schärfe, Belichtung, Verdeckung und Kameraverschiebung erkennen.

### G — erste RGB-Kennzahlen

`canopy_cover` und `growth_rate` zuerst, danach Farbe und Blattstellung.

### H — erste Thermal-Kennzahlen

`canopy_temp_p50`, `canopy_temp_p90`, `thermal_spread`, `hotspot_area`.

### I — RGB-/Thermal-Registrierung

Pflanzenmaske aus RGB mit Thermal koppeln.

### J — Blatt-/Klima-Kennzahlen

`leaf_air_delta` und `leaf_vpd` aus zeitlich passender Plant Observation.

### K — persönliche Baseline

Eigene Historie nach Phase und Tageszeit als primäre Vergleichsbasis.

### L — multivariate Befunde

RGB, Thermal und Klima gemeinsam bewerten.

### M — Pflanzenstatus-Oberfläche

Priorisierte Aussagen mit Evidenz statt separater unverbundener Sensordarstellung.

### N — Nutzerfeedback und Selbstprüfung

Hinweise bestätigen/verwerfen und Prognosequalität messen.

---

## 20. Architektur-Leitsatz

> **Die Pflanzenintelligenz ist hardwareunabhängig. Raspberry Pi und reine M5Stack-Cloud-Nodes sind zwei gleichwertige Wege, dieselben qualifizierten Plant Observations zu liefern.**

Der Raspberry Pi darf kein Zwang für die Cloud-Version werden.

Der Hardwareaufwand beim Kunden soll nur wachsen, wenn ein zusätzlicher Sensor nachweisbar neue Information liefert.


## 21. Bilddetails für WP-237

Die gültigen Details des entfernten Kamerakonzepts werden hier weitergeführt:

- Reproduzierbare Belichtung, Weißabgleich und Fokus; Qualitätsprüfung vor jeder Analyse.
- Eine Referenzkarte mit Farb-/Graufeldern und bekannter Strecke ist die Empfehlung für
  Farb- und Maßstabsbezug. Die Entscheidung und der Einrichtungsschritt gehören vor
  Umsetzung in WP-236/237; ohne geeigneten Bezug keine belastbaren Farb- oder Längenwerte.
- Zeitliche Bildregistrierung anhand unbeweglicher Referenzen. Bei unzureichender Güte
  werden Vergleichskennzahlen mit Grund ausgesetzt, nicht als Wachstum ausgegeben.
- Zuerst `canopy_cover` (%) und `growth_rate` (%/Tag), je Zone und Perspektive, mit
  Eingangsbildern, Berechnungsversion und Qualitätsstatus als Herkunft. Die genaue
  Ratendefinition muss vor Implementierung feststehen; Prozentpunkte und relative
  Prozentänderung dürfen nicht vermischt werden.
- Bildflächenstagnation allein beweist kein Problem: Phase, Verdeckung, Bestandsschluss
  und Aufnahmequalität berücksichtigen. Weitere Farb-/Formkennzahlen folgen erst nach
  Validierung; eine Aufsicht verspricht keine Blattunterseiten- oder Makrobeurteilung.
- Auffälligkeiten mit Ort, Beginn, Verlauf und Ende führen; wiederholte Beobachtungen
  desselben Zustands dürfen nicht unkontrolliert neue Meldungen erzeugen.
- Hinweise verweisen auf Bildausschnitt, Zeitreihe und Zonenwerte. Bestätigung oder
  Ablehnung bewertet ihren Nutzen, liefert aber keine gesicherte Krankheitsdiagnose.
- Für WP-237 eine feste Vergleichsbildserie beziehungsweise Simulation bereitstellen.
  Modelltext erklärt Beobachtungen; er ersetzt keine reproduzierbare Kennzahl.

Produktgrenzen, Prognosebewertung und Erfolgskriterien stehen im
[Produktkonzept](PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md), konkrete Abnahme und Status im
Produktkonzept.
