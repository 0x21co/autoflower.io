# WP-246 — Vision Edge Sensor-Fusion

**Status:** TODO  
**Abhängigkeiten:** WP-233, WP-234, WP-236, WP-237, WP-239, WP-240  
**Konzept:** `docs/VISION_EDGE_SENSOR_FUSION.md`

---

## Ziel

Den heutigen Raspberry-Pi Camera Edge Node zu einem **Vision Edge Node** erweitern, der
mehrere visuelle Quellen mit festen Rollen betreiben, zeitlich zusammenführen und als eine
gemeinsame Pflanzenbeobachtung an AutoFlower liefern kann.

Das Arbeitspaket schafft den technischen Unterbau für:

- `canopy_rgb`,
- `under_canopy_rgb`,
- `canopy_thermal`,
- gemeinsame Observation Bundles,
- spätere RGB-/Thermal-Fusion,
- eine einheitliche Einbindung in die Pflanzenintelligenz.

Die bestehende Ein-Kamera-Funktion bleibt weiterhin gültig und muss vollständig
rückwärtskompatibel bleiben.

---

## Umfang

### 1. Mehrere Kameras pro Edge Node

Der Edge Node darf nicht mehr strukturell auf genau eine Kamera festgelegt sein.

Jede Kamera besitzt mindestens:

- stabile Hardware-ID,
- logische ID,
- Rolle,
- Auflösung,
- Kameraeinstellungen,
- Health-Zustand,
- Capture-Zeitplan.

Mögliche Rollen:

```text
canopy_rgb
under_canopy_rgb
side_rgb
macro_bud
```

Für dieses WP müssen mindestens `canopy_rgb` und `under_canopy_rgb` unterstützt werden.

### 2. Thermal-Quelle als eigener visueller Sensortyp

Ein MLX90640 oder äquivalentes Thermal-Array wird als eigener Source-Typ unterstützt.

Mindestanforderungen:

- rohe Temperaturmatrix erfassen,
- Aufnahmezeitpunkt speichern,
- Quelle eindeutig identifizieren,
- Qualität/Fehlerstatus transportieren,
- Min/Max/Median und einfache Verteilungswerte lokal berechnen können.

Vorgesehene Rolle:

```text
canopy_thermal
```

### 3. NCIR bleibt separater Sensortyp

Der vorhandene NCIR/MLX90614 wird nicht als Thermalbild modelliert.

Er bleibt ein einfacher IR-Messkanal (`ir_point`) und kann weiterhin über einen normalen
Sensor Node laufen.

Die Pflanzenintelligenz muss beide Quellen unterscheiden können:

```text
ir_point
thermal_frame
```

### 4. Gemeinsamer Capture-Zyklus

Mehrere visuelle Quellen können einer gemeinsamen geplanten Observation zugeordnet
werden.

Beispiel:

```text
10:00:00 canopy_rgb
10:00:02 under_canopy_rgb
10:00:03 canopy_thermal
```

Konfigurierbare maximale Zeitabweichung entscheidet, ob die Quellen noch zur selben
Observation gehören.

### 5. Observation Bundle

Ein neues logisches Objekt verbindet die Quellen eines gemeinsamen Beobachtungszeitpunkts.

Mindestinhalt:

- `observation_id`,
- Grow-/Zonenbezug,
- nomineller Aufnahmezeitpunkt,
- vorhandene Quellen,
- fehlende Quellen,
- Quality-Zustand,
- Referenzen auf Media-/Thermaldaten,
- Referenzen auf bereits berechnete Kennzahlen.

Das Bundle soll keine bestehenden Rohdaten duplizieren, wenn stabile Referenzen genügen.

### 6. Unvollständige Observation explizit behandeln

Wenn eine Kamera oder Thermalquelle ausfällt, wird das Bundle nicht verworfen und nicht
künstlich vervollständigt.

Beispiel:

```text
canopy_rgb:       OK
under_canopy_rgb: MISSING
canopy_thermal:   OK
```

Nachgelagerte Auswertung darf nur Aussagen treffen, deren Evidenz vorhanden ist.

### 7. Quality Gates je Quelle

Bestehende Bildqualitätsprüfung wird pro Kamera angewandt.

Für Thermal mindestens:

- plausible Matrix vorhanden,
- keine überwiegenden ungültigen Werte,
- Sensor antwortet innerhalb des Aufnahmefensters,
- Temperaturbereich ist technisch plausibel.

### 8. Kamerakontinuität

Für vergleichende Bildkennzahlen muss der Edge-/Media-Pfad perspektivische Veränderungen
erkennen können.

Mindestzustände:

- vergleichbar,
- möglicherweise bewegt,
- nicht registrierbar,
- neue Referenz erforderlich.

Bei `nicht registrierbar` werden Wachstums-/Flächenvergleiche nicht als gültige neue
Messwerte veröffentlicht.

### 9. RGB-/Thermal-Registrierung vorbereiten

Das Datenmodell und die Edge-Schnittstellen müssen eine geometrische Zuordnung zwischen
`canopy_rgb` und `canopy_thermal` ermöglichen.

Eine vollständig produktionsreife Segmentierungs-/Registrierungs-KI ist nicht zwingend Teil
dieses Pakets. Der technische Vertrag für:

- Transformationsparameter,
- Registrierungsqualität,
- Pflanzenmaske,
- Thermal-Maske

muss jedoch vorhanden sein.

### 10. Erste Thermal-Kennzahlen

Mindestens folgende reproduzierbare Kennzahlen sollen aus einer gültigen Thermalquelle
möglich sein:

```text
canopy_temp_p50
canopy_temp_p90
thermal_spread
hotspot_area
```

`leaf_air_delta` und `leaf_vpd` dürfen erst erzeugt werden, wenn zeitlich passende
Luftwerte vorliegen.

Kennzahlen tragen Quelle, Zone, Zeitpunkt und Qualität.

### 11. Einbindung in gemeinsamen Beobachtungsvertrag

Das Observation Bundle muss mit WP-239 / dem gemeinsamen Beobachtungsvertrag kompatibel
sein.

Die Pflanzenintelligenz darf visuelle, Thermal- und klassische Sensordaten ohne separate
Sonderwelt gemeinsam lesen können.

---

## Hardware-Leitlinie

### MVP

```text
Raspberry Pi + 1 x canopy_rgb
```

### Erweiterung

```text
Raspberry Pi + canopy_rgb + MLX90640
```

### Zielbild

```text
Raspberry Pi
  + canopy_rgb
  + under_canopy_rgb
  + canopy_thermal (MLX90640)
```

Thermal direkt am Pi wird bevorzugt, sofern die Zielhardware und der Linux-Treiber einen
stabilen Betrieb erlauben.

---

## Nicht Teil dieses Arbeitspakets

- automatische Gerätesteuerung aus Bildern oder Thermalwerten,
- vollständige Krankheitsklassifikation,
- Ertragsprognose in Gramm,
- Makro-Trichom-Erkennung,
- zwingende Pflanzenidentität für Mehrpflanzen-Grows,
- Aufbau eines trainingsdatenbasierten globalen Diagnosemodells,
- vollständige Verlagerung der Pflanzenintelligenz auf den Raspberry Pi.

---

## UX-/Produktanforderungen

Die Oberfläche soll die Hardware nicht als `Kamera 1`, `Kamera 2` präsentieren, sondern
über ihre Rolle.

Beispiel:

```text
Bestandskamera            verbunden
Unterdach-Kamera          verbunden
Thermal-Sensor            verbunden
```

Ein Ausfall soll verständlich erscheinen:

> Unterdach-Kamera hat für diese Beobachtung kein Bild geliefert. Die Auswertung des
> oberen Bestands und der Thermalwerte bleibt verfügbar.

Bei bewegter Kamera:

> Die Bestandskamera wurde vermutlich bewegt. Wachstumsvergleiche sind pausiert, bis die
> Position bestätigt oder eine neue Referenz übernommen wurde.

---

## Akzeptanzkriterien

1. Ein Edge Node kann mindestens zwei UVC-/CSI-Kameras gleichzeitig stabil unterscheiden.
2. Beide Kameras besitzen explizite Rollen und getrennte Einstellungen.
3. Ein MLX90640 oder äquivalentes Thermal-Array kann als dritte Quelle betrieben werden.
4. NCIR/MLX90614 bleibt fachlich von Thermalframes getrennt.
5. Ein gemeinsamer Capture-Zyklus erzeugt eine eindeutige `observation_id`.
6. Einzelne fehlende Quellen werden explizit markiert.
7. Bestehende Ein-Kamera-Installationen funktionieren ohne Migration der Hardware weiter.
8. Mindestens `canopy_temp_p50`, `canopy_temp_p90`, `thermal_spread` und `hotspot_area`
   können aus gültigen Thermalframes erzeugt werden.
9. Vergleichende RGB-Kennzahlen werden bei erkannter Kameraverschiebung nicht blind
   weitergeführt.
10. Datenmodell und Schnittstellen erlauben spätere RGB-/Thermal-Registrierung.
11. Observation Bundles können vom gemeinsamen Beobachtungsvertrag gelesen werden.
12. Keine neue Funktion in diesem WP besitzt einen direkten Pfad zur Gerätesteuerung.

---

## Umsetzungshinweis

Dieses Paket soll nicht als Big-Bang umgesetzt werden.

Sinnvolle Reihenfolge:

```text
246a Multi-Camera-Modell + Rollen
246b synchronisierte Observation Bundles
246c Thermal-Source + Rohmatrix
246d erste Thermal-Kennzahlen
246e Kamera-Kontinuität
246f RGB-/Thermal-Registrierungsvertrag
```

Jede Stufe muss mit dem bereits vorhandenen Ein-Kamera-Edge-Setup kompatibel bleiben.
