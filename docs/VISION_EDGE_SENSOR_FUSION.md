# Vision Edge Sensor-Fusion — mehrere Kameras, Thermal und ein gemeinsamer Pflanzenzustand

**Stand:** 2026-09-08  
**Status:** Verbindliche Erweiterung des Kamera-/Pflanzenintelligenz-Konzepts  
**Gilt zusammen mit:** `docs/CAMERA_EDGE_NODE.md`, `docs/PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md`

> **Nachtrag (2026-09-11): der Thermal-Teil dieses Plans ist zurückgebaut**
> — dieselbe Begründung wie beim
> `KI_VISION_HARDWAREPLAN.md`-Nachtrag: die RGB-/Thermal-Kopplung blieb ohne echte
> optische Kalibrierung eine zu ungenaue Näherung. Die Mehrfach-RGB-Kamera-Teile
> dieses Plans sind davon unberührt und bleiben Ambition, kein aktueller Stand.

---

## 1. Entscheidung in einem Satz

Der Raspberry-Pi-Kamera-Edge-Node wird langfristig nicht nur als Bild-Uploader betrachtet,
sondern als **Vision Edge Node**, der mehrere visuelle Sensoren synchronisiert, lokal
qualitätsprüft und daraus eine gemeinsame, zeitlich konsistente Pflanzenbeobachtung erzeugt.

Das Zielbild unterstützt insbesondere:

- eine RGB-Hauptkamera über dem Bestand,
- optional eine zweite RGB-Kamera unter dem Bestand,
- optional ein Thermal-Array für räumliche Blatttemperatur,
- spätere weitere Kamera-Rollen wie Seitenansicht oder Makro,
- Fusion dieser visuellen Quellen mit den normalen Messwerten von AutoFlower.

Der Edge Node bleibt **beobachtend**. Er schaltet keine Geräte und verändert keine
Sollwerte.

---

## 2. Warum diese Erweiterung nötig ist

Das bisherige Camera-Edge-Konzept beginnt bewusst klein:

```text
USB-Kamera -> Raspberry Pi -> JPEG -> Cloud
```

Das ist als MVP richtig, reicht aber für die Pflanzenintelligenz nicht als Zielarchitektur.

Eine einzelne Aufnahme beantwortet nur einen Teil der relevanten Fragen:

- Die Aufsicht sieht Pflanzenfläche, Wachstum und Verteilung im Bestand.
- Eine Perspektive unter dem Blätterdach sieht untere Blätter, Stamm und Substratoberfläche.
- Ein Thermal-Sensor sieht Temperaturverteilung, aber kaum visuelle Details.
- Substratfeuchte, Luftwerte und Gewicht kommen aus anderen Sensoren.

Der Produktwert entsteht deshalb nicht aus einer einzelnen Kamera, sondern aus der
**zeitlich und räumlich zusammengeführten Evidenz**.

Die Einheit, mit der die Pflanzenintelligenz arbeitet, soll langfristig nicht mehr
`ein Bild` sein, sondern eine **Plant Observation**.

---

## 3. Hardwareentscheidung: NCIR und Thermal haben unterschiedliche Rollen

### 3.1 NCIR / MLX90614 bleibt ein sinnvoller Einstieg

Der vorhandene M5Stack NCIR mit MLX90614 bleibt für die erste Stufe der
Infrarot-Blatttemperatur sinnvoll.

Er eignet sich für:

- den Aufbau des gesamten Datenpfads für Blatttemperatur,
- erste Zeitreihen von Blatt-Luft-Differenz,
- erste pflanzenbezogene VPD-Berechnungen,
- Tests von Qualität, Zone, Kalibrierung und Pflanzenstatus,
- eine günstige minimale Hardwarekonfiguration.

Wichtig ist die begriffliche Einordnung: Der Sensor liefert **einen gemittelten
Objekttemperaturwert über sein Sichtfeld**. Er ist deshalb keine räumlich punktgenaue
Kamera und kann bei größerem Abstand gleichzeitig Blatt, Hintergrund oder andere Objekte
erfassen.

Das Datenmodell soll diesen Messkanal ausdrücklich als Punkt-/Flächenmessung behandeln,
nicht als Thermalbild.

Vorgeschlagene Quellklasse:

```text
ir_point
```

### 3.2 MLX90640 wird der bevorzugte Zielpfad

Für die weitergehende Pflanzenintelligenz wird ein Thermal-Array wie MLX90640 bevorzugt.

Ein MLX90640 liefert eine Matrix aus 32 x 24 Temperaturpunkten. Das ist keine hochauflösende
Fotokamera, aber ausreichend, um räumliche Temperaturverteilungen im Bestand zu erfassen.

Vorgeschlagene Quellklasse:

```text
thermal_frame
```

Der entscheidende Mehrwert gegenüber einem Einzelwert ist nicht die Bildästhetik, sondern
die räumliche Statistik:

- typische Blatttemperatur statt nur eines Messpunkts,
- warme und kalte Teilflächen,
- Temperaturspreizung innerhalb des Bestands,
- Hotspot-Fläche,
- Unterschiede zwischen Pflanzen oder Teilzonen,
- Entwicklung dieser Verteilung über Zeit.

### 3.3 Produktentscheidung

Für die Produktplanung gilt damit:

> **NCIR ist die sinnvolle Einstiegs- und MVP-Hardware. Thermal ist die bevorzugte
> Zielhardware für die räumliche Pflanzenreaktion.**

NCIR wird durch Thermal nicht grundsätzlich ungültig. Beide Quellen dürfen parallel oder
alternativ existieren.

---

## 4. RGB + Thermal: die eigentliche Sensor-Fusion

Ein Thermal-Array allein weiß nicht zuverlässig, welche Temperaturpunkte tatsächlich Blatt
sind. Im Sichtfeld können ebenfalls Topf, Zeltwand, Gestänge, Substrat oder Hintergrund
liegen.

Deshalb soll der Vision Edge Node RGB und Thermal nach Möglichkeit geometrisch aufeinander
registrieren.

Zielpipeline:

```text
RGB-Aufnahme
   |
   +--> Pflanzen-/Blattsegmentierung
   |          |
   |          v
   |      Pflanzenmaske
   |          |
Thermal ------+
   |
   v
nur Temperaturwerte auf erkannter Pflanzenfläche
```

Damit entstehen nicht nur Temperaturwerte im Kamerabild, sondern qualifizierte
**Pflanzentemperatur-Kennzahlen**.

Vorgeschlagene Kennzahlen:

| Kennzahl | Bedeutung |
|---|---|
| `canopy_temp_p50` | Median der Temperatur auf erkannter Pflanzenfläche |
| `canopy_temp_p90` | Temperaturgrenze der wärmsten 10 % der Pflanzenfläche |
| `canopy_temp_p10` | Temperaturgrenze der kältesten 10 % |
| `thermal_spread` | räumliche Temperaturspreizung im Bestand |
| `hotspot_area` | Anteil ungewöhnlich warmer Pflanzenfläche |
| `coldspot_area` | Anteil ungewöhnlich kalter Pflanzenfläche |
| `leaf_air_delta` | Blatttemperatur minus Lufttemperatur |
| `leaf_vpd` | aus Blatt- und Luftzustand abgeleiteter pflanzenbezogener VPD |
| `thermal_anomaly_score` | Abweichung vom persönlichen räumlichen Thermal-Normalbild |

Alle Kennzahlen tragen Zeitpunkt, Zone, Quelle, Qualität und gegebenenfalls Pflanzenbezug.

---

## 5. Zwei RGB-Kameras sind sinnvoll — aber mit klaren Rollen

Eine zweite Kamera wird nicht eingeführt, um einfach mehr Bilder zu haben. Sie bekommt eine
andere **Beobachtungsrolle**.

### 5.1 `canopy_rgb`

Typische Position: oberhalb oder schräg oberhalb des Bestands.

Geeignet für:

- `canopy_cover`,
- Wachstumsrate,
- Verteilung des Bestands,
- Farb- und Homogenitätskennzahlen,
- große sichtbare Auffälligkeiten,
- Zuordnung zu Thermal-Flächen,
- zeitlich stabile Referenzaufnahme.

### 5.2 `under_canopy_rgb`

Typische Position: unterhalb oder seitlich unter dem Blätterdach.

Geeignet für:

- untere Blätter,
- Stamm und Verzweigungen,
- abgestorbenes Pflanzenmaterial,
- sichtbare Veränderungen im unteren Bestand,
- Blattunterseiten, soweit Blickwinkel und Auflösung reichen,
- Topf- und Substratoberfläche,
- Kondensat, Algen, Beläge oder andere sichtbare Veränderungen,
- Kontext bei Bewässerungs- oder Wartungsereignissen.

Diese Rolle heißt bewusst **nicht `root_camera`**.

Eine normale RGB-Kamera sieht keine Wurzeln im Substrat. Der eigentliche Wurzelraum wird in
AutoFlower weiterhin durch Messkanäle wie Substratfeuchte, optional Topfgewicht und
weitere zukünftige Root-Zone-Sensorik beschrieben.

### 5.3 Spätere Rollen

Das Modell muss ohne Architekturwechsel erweiterbar sein:

```text
canopy_rgb
under_canopy_rgb
side_rgb
macro_bud
canopy_thermal
```

Eine Kamera hat eine Rolle. Eine Rolle bestimmt, welche Kennzahlen und Aussagen fachlich
zulässig sind.

Beispiel: Eine `under_canopy_rgb` darf nicht allein eine Aussage zum gesamten
Bestandsschluss liefern. Eine `canopy_rgb` darf nicht behaupten, die Blattunterseiten
geprüft zu haben.

---

## 6. Der Raspberry Pi wird zum Vision Edge Node

Der bestehende `Camera Edge Node` bleibt der richtige MVP-Startpunkt. Das Zielbild wird
aber erweitert.

```text
                 RASPBERRY PI / VISION EDGE NODE

      +----------------+----------------+----------------+
      |                |                |                |
      v                v                v                v
 canopy_rgb      under_canopy_rgb  canopy_thermal   später weitere
 4K/UVC          UVC/CSI            MLX90640         Rollen
      |                |                |
      +----------------+----------------+
                       |
                       v
                Capture Coordination
                       |
                       v
                  Quality Gates
                       |
                       v
              Registrierung / Fusion
                       |
                       v
              Edge-Kennzahlen / Metadaten
                       |
                       v
                Observation Bundle
                       |
                       v
                 AutoFlower
```

### 6.1 Was weiterhin Edge-Aufgabe ist

- Hardware-Erkennung,
- stabile Kameraidentifikation,
- zeitlich koordinierte Aufnahme,
- konstante Kameraeinstellungen,
- Qualitätsprüfung,
- lokale Pufferung,
- Upload und Retry,
- einfache reproduzierbare Bild-/Thermalkennzahlen, soweit auf der Zielhardware sinnvoll.

### 6.2 Was nicht automatisch Edge-Aufgabe wird

- vollständige Pflanzenintelligenz,
- langfristige Grow-Historie,
- komplexe multivariate Interpretation,
- Nutzerfeedback und Prognosebewertung,
- Gerätesteuerung.

Die Architektur darf Kennzahlen sowohl lokal als auch zentral berechnen können. Die
fachliche Definition einer Kennzahl bleibt identisch, unabhängig vom Ausführungsort.

---

## 7. Synchronisierte Aufnahme statt zufälliger Einzelbilder

Für Sensor-Fusion müssen die Quellen einen gemeinsamen Beobachtungszeitpunkt besitzen.

Eine Plant Observation bekommt deshalb ein geplantes Zeitfenster, zum Beispiel:

```text
10:00:00 canopy_rgb
10:00:02 under_canopy_rgb
10:00:03 thermal_frame
```

Diese drei Aufnahmen gehören fachlich zu derselben Observation, sofern die maximale
Zeitabweichung eingehalten wird.

Bei fehlender Quelle wird die Observation nicht erfunden. Sie wird als unvollständig
markiert:

```text
canopy_rgb:       OK
under_canopy_rgb: MISSING
thermal_frame:    OK
```

Die Pflanzenintelligenz darf anschließend nur Aussagen verwenden, deren notwendige
Evidenz tatsächlich vorhanden ist.

---

## 8. Observation Bundle als gemeinsame Einheit

Vorgeschlagenes logisches Modell:

```text
PlantObservation
  observation_id
  grow_id
  zone_id
  captured_at
  quality

  sources:
    canopy_rgb
    under_canopy_rgb
    canopy_thermal

  visual_metrics:
    canopy_cover
    growth_rate
    green_index
    leaf_angle
    necrosis_area

  thermal_metrics:
    canopy_temp_p50
    canopy_temp_p90
    thermal_spread
    hotspot_area
    leaf_air_delta
    leaf_vpd

  context_refs:
    air_temperature
    humidity
    vpd
    substrate_moisture
    pot_weight
    co2
    grow_phase
```

Das Bundle muss die Rohbilder nicht zwingend physisch in ein gemeinsames Objekt kopieren.
Es kann aus stabilen Referenzen auf vorhandene Media- und Measurement-Datensätze bestehen.

Entscheidend ist die **fachliche Zusammengehörigkeit**.

---

## 9. Verbindung mit der bestehenden Pflanzenintelligenz

Die Plant Observation ist kein paralleles KI-System. Sie wird in den bestehenden
gemeinsamen Beobachtungsvertrag eingespeist.

Zielbild:

```text
Vision Edge Observation
          +
ESP32-/M5-Sensorwerte
          +
Grow-Kontext
          |
          v
Gemeinsamer Beobachtungsvertrag
          |
          v
Zustand -> Trend -> Abweichung -> Prognose
          |
          v
Hinweis mit Evidenz und Unsicherheit
```

Damit kann ein Pflanzenstatus zum Beispiel begründet sagen:

> Seit drei Beobachtungen ist ein kleiner Teil des rechten Bestands thermisch wärmer als
> der persönliche Vergleichsbereich. Die mittlere Pflanzenfläche wächst weiter normal,
> im unteren Bestand ist keine parallele sichtbare Veränderung erkennbar. Luft-VPD und
> Substratfeuchte lagen im bisherigen Bereich.

Die Aussage bleibt beobachtend. Sie behauptet keine Ursache, die nicht belegt ist.

---

## 10. Visual Context Events

Mehrere Kameras können zusätzlich Kontext liefern, der verhindert, dass normale
menschliche Eingriffe als Pflanzenanomalie interpretiert werden.

Spätere mögliche Ereignisse:

- Kamera bewegt,
- Perspektive verändert,
- Zelt geöffnet,
- Mensch im Bild,
- Pflanze stark bewegt oder umgestellt,
- Topf versetzt,
- wahrscheinliche manuelle Bewässerung,
- Wartung am Grow.

Diese Ereignisse sind zunächst **Kontext**, keine Aktorik.

Beispiel:

```text
08:42 Mensch / Wartung erkannt
08:44 Topfgewicht +1,7 kg
08:45 Substratfeuchte steigt deutlich
```

Daraus darf das System einen Hinweis wie `wahrscheinliche Bewässerung während manueller
Arbeit` ableiten, mit entsprechender Unsicherheit.

Es darf daraus nicht behaupten, eine bestimmte Pumpe habe geschaltet.

---

## 11. Kamerakontinuität wird Pflicht

Sobald Bilder zu Messwerten werden, ist eine veränderte Perspektive ein Sensorfehler.

Der Vision Edge Node muss deshalb langfristig erkennen können:

- Kamera verschoben,
- Kamera verdreht,
- Zoom/Fokus stark verändert,
- Referenzbereich nicht mehr sichtbar,
- Bild nicht mehr mit der bisherigen Reihe registrierbar.

Bei Überschreiten einer Güteschwelle werden vergleichende Bildkennzahlen pausiert.

Produktzustand:

> Kamera wurde vermutlich bewegt. Wachstumsvergleich pausiert, bis die Position bestätigt
> oder eine neue Referenz übernommen wurde.

Das verhindert scheinpräzise Wachstums- oder Flächenänderungen, die nur durch eine
veränderte Perspektive entstanden sind.

---

## 12. Pflanzenidentität als spätere Erweiterung

Für mehrere Pflanzen innerhalb derselben Kameraperspektive reicht `zone_id` langfristig
nicht immer aus.

Optionales Zielmodell:

```text
plant_id
```

Eine Plant Observation kann dann Kennzahlen sowohl für die gesamte Zone als auch für
einzelne Pflanzen enthalten.

Beispiel:

```text
Zone canopy:      growth_rate 3,1 %/Tag
Pflanze A:        growth_rate 4,0 %/Tag
Pflanze B:        growth_rate 3,6 %/Tag
Pflanze C:        growth_rate 0,8 %/Tag
```

Gerade das Zurückfallen einer einzelnen Pflanze kann früher auffallen als eine
Veränderung des Gesamtbestands.

Diese Funktion ist nicht Voraussetzung für den ersten Vision-Edge-Ausbau.

---

## 13. Hardware-Zielbild

### Minimale Konfiguration

```text
Raspberry Pi + canopy_rgb
```

Nutzen:

- Bilder,
- Timelapse,
- Pflanzenfläche,
- Wachstumsrate,
- Bildanomalien.

### Erweiterte Konfiguration

```text
Raspberry Pi
  + canopy_rgb
  + MLX90640
```

Zusätzlich:

- räumliche Blatttemperatur,
- Thermal-Verteilung,
- Blatt-Luft-Differenz,
- pflanzenbezogener VPD.

### Empfohlenes Zielbild

```text
Raspberry Pi
  + canopy_rgb (hochwertige 4K-UVC-Kamera, z. B. BRIO)
  + under_canopy_rgb
  + canopy_thermal (MLX90640)
```

Optional bleiben zusätzlich normale ESP32-/M5-Sensor-Nodes für Klima, Substrat,
CO2 und andere Messgrößen.

---

## 14. Thermal direkt am Pi bevorzugen

Wenn der Raspberry Pi ohnehin der Sensor-Fusion-Node ist, soll ein Thermal-Array nach
Möglichkeit direkt von ihm gelesen werden.

Das vermeidet unnötige Zwischenkomponenten und erleichtert:

- gemeinsame Zeitstempel,
- deterministische Aufnahme,
- Zugriff auf die rohe Temperaturmatrix,
- RGB-/Thermal-Registrierung,
- einheitliche Qualitätsbewertung.

Ein Thermal-Modul mit eigenem Mikrocontroller bleibt technisch zulässig. Es ist aber nicht
die bevorzugte Zielarchitektur, wenn der Pi die Thermal-Matrix direkt lesen kann.

---

## 15. Edge-Rechenlast und Raspberry Pi 4

Die Architektur darf nicht voraussetzen, dass jede zukünftige KI lokal auf einem Pi 4 in
Echtzeit läuft.

Der Vision Edge Node soll deshalb drei Klassen unterscheiden:

### Pflicht lokal

- Capture,
- Zeitkoordination,
- Hardware-Health,
- Offline-Spool,
- grundlegendes Quality Gate.

### Bevorzugt lokal, wenn performant genug

- Registrierung,
- Pflanzenmaske,
- Thermal-Maske,
- einfache Bild- und Thermal-Kennzahlen,
- Änderungen gegenüber der letzten Referenz.

### Darf zentral laufen

- schwerere Bildmodelle,
- komplexe multivariate Pflanzenintelligenz,
- langfristige persönliche Baseline,
- Sprachmodell-Erklärung,
- Prognose und Selbstbewertung.

Die konkrete Trennung wird durch Benchmarks mit echter Zielhardware entschieden, nicht
durch eine Architekturannahme.

---

## 16. Produktgrenze bleibt unverändert

Die neue Sensor-Fusion erweitert die Beobachtungsqualität, nicht die Steuerungsrechte.

Es gilt weiterhin:

```text
sehen
  -> messen
  -> vergleichen
  -> Auffälligkeit erkennen
  -> Evidenz zusammenführen
  -> erklären
  -> Mensch entscheidet
```

Nicht Bestandteil dieses Konzepts:

```text
Kamera erkennt Stress
  -> Licht automatisch dimmen
```

Sollte AutoFlower später selbst Geräte steuern, benötigt das weiterhin eine gesonderte
Produkt-, Sicherheits- und Architekturentscheidung.

---

## 17. Auswirkungen auf bestehende Dokumente und Arbeitspakete

### `CAMERA_EDGE_NODE.md`

Bleibt als MVP-Grundlage gültig. Die heutige Ein-Kamera-Runtime ist Stufe 1 des Vision
Edge Node.

Der spätere Ausbau muss die bisherige Annahme `eine Kamera je Edge Node` aufheben.

### `KI_VISION_HARDWAREPLAN.md`

Der Hardwareplan führt bei Quellenvarianten, Bildkennzahlen, Registrierung und Quality
Gates. Dieses Dokument ergänzt die technischen Edge-Details innerhalb dieses Rahmens.

Thermal ist nicht mehr nur ein unbestimmter späterer Ausbau, sondern der bevorzugte
Zielpfad für räumliche Pflanzenreaktion.

### `PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md`

Die dortige Pflichtfunktion `Infrarot-Blatttemperatur` bleibt bestehen.

Die Hardwarestrategie wird präzisiert:

1. NCIR/MLX90614 als einfacher erster Messkanal,
2. Thermal-Array als bevorzugte räumliche Ausbaustufe,
3. RGB-/Thermal-Fusion als hochwertigste Beobachtungsform.

### Arbeitspakete

Der Umbau des Edge-Modells wird als eigenes Arbeitspaket geführt. Bestehende Kamera- und
Pflanzenintelligenz-Pakete bleiben fachliche Voraussetzungen.

---

## 18. Akzeptanz des Zielbilds

Das Konzept ist technisch umgesetzt, wenn mindestens folgende Aussagen wahr sind:

1. Ein Vision Edge Node kann mehr als eine Kamera stabil identifizieren und betreiben.
2. Jede visuelle Quelle besitzt eine explizite Rolle.
3. Mehrere Quellen können einer gemeinsamen Plant Observation zugeordnet werden.
4. Fehlende Quellen führen zu einer sichtbar unvollständigen Observation und nicht zu
   erfundener Evidenz.
5. Ein MLX90640 oder äquivalentes Thermal-Array kann seine rohe Temperaturmatrix liefern.
6. RGB- und Thermalquelle können geometrisch gemeinsam ausgewertet werden oder melden
   transparent, wenn die Registrierung nicht belastbar ist.
7. Thermal-Kennzahlen verwenden nach Möglichkeit nur erkannte Pflanzenfläche.
8. Kamera-Verschiebungen können vergleichende Kennzahlen sperren.
9. Sensorwerte aus anderen Nodes können zeitlich derselben Observation als Kontext
   zugeordnet werden.
10. Keine der neuen Beobachtungen löst direkt Gerätesteuerung aus.

---

## 19. Kerngedanke

Der Raspberry Pi ist künftig nicht einfach der Rechner, an dem eine Webcam steckt.

Er wird zum **Sensor-Fusion-Node der Pflanze**.

Er sieht den Bestand von oben, optional von unten und räumlich im Infrarot. Er erzeugt
daraus eine qualitätsgesicherte, zeitlich zusammengehörige Beobachtung. Erst diese
Beobachtung wird mit Klima, Wasserhaushalt, Grow-Phase und Historie zusammengeführt.

Damit wird aus mehreren Kameras und Sensoren kein Sammelsurium einzelner Features, sondern
ein einheitlicher Blick auf den Zustand und die Entwicklung der Pflanze.