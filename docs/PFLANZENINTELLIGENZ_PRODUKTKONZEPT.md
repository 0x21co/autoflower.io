# Pflanzenintelligenz — Produktkonzept und Entscheidungsgrundlage

> **Dokumentrangfolge (2026-09-08):** Dieses Dokument ist die führende Quelle für
> Produktrolle, Nutzen und Grenzen. Der [KI-Vision-Hardwareplan](KI_VISION_HARDWAREPLAN.md)
> konkretisiert Hardware, Bilddetails und Cloud-/Edge-Datenfluss.
> Paketstatus, Zuordnung PI/WP/A–N und Abhängigkeiten stehen ausschließlich in der Aufgabenliste (GitHub Issues).
> Historische Steuerungsentwürfe begründen keine Funktionen dieses Produkts.

**Stand:** 2026-09-08 · **Status:** Produktkonzept für Management, Produktmanagement und
Umsetzung · **Geltungsbereich:** beobachtende Auswertung, keine Gerätesteuerung

## 1. Management Summary

AutoFlower entwickelt sich von einer Plattform für Messwerte, Bilder und
Einzelwarnungen zu einer **beobachtenden Pflanzenintelligenz**.

Das neue Feature verbindet vier Perspektiven:

1. **Umgebung:** Lufttemperatur, Luftfeuchte, VPD, Lichtmessung und weitere Klimadaten.
2. **Pflanzenreaktion:** Infrarot-Blatttemperatur sowie daraus abgeleitete Kennzahlen.
3. **Wasserhaushalt:** Substratfeuchte und optional das Gewicht des Pflanzgefäßes.
4. **Visuelle Entwicklung:** vergleichbare Bilder, Pflanzenfläche und Wachstumsrate.

Aus diesen Zeitreihen erkennt das Produkt Zustände, Veränderungen und ungewöhnliche
Kombinationen. Es erklärt seine Hinweise mit den zugrunde liegenden Daten und prüft später,
ob eigene Prognosen eingetreten sind.

**Das Produkt kennt und steuert keine Lüfter, Lampen, Pumpen oder sonstigen Aktoren.**
Deshalb bewertet es keine Geräteaktionen und behauptet keine Ursache-Wirkungs-Beziehung,
die es nicht beobachten kann. Unsichtbare Eingriffe eines Fremdcontrollers bleiben eine
ausdrücklich ausgewiesene Unsicherheit.

Der unmittelbare Kundennutzen:

* Veränderungen früher erkennen, als sie im Einzelwert oder mit bloßem Auge auffallen,
* Klima nicht isoliert, sondern zusammen mit der tatsächlichen Pflanzenreaktion bewerten,
* Wasserverbrauch und Wachstum über Zeit verständlich machen,
* Hinweise statt unverbundener Diagramme liefern,
* nachvollziehbar zeigen, auf welchen Daten ein Hinweis beruht,
* die Zuverlässigkeit eigener Prognosen messbar machen.

## 2. Was das Feature aus dem Gesamtprodukt macht

### Heute: Daten anzeigen

Der Betreiber sieht Messwerte, Bilder und Warnungen. Er muss selbst zusammenführen, ob ein
auffälliger Klimawert, ein Bild und eine Veränderung der Pflanze zusammengehören.

### Mit dem neuen Feature: Entwicklung verstehen

AutoFlower führt die Daten zeitlich und räumlich zusammen und beantwortet schrittweise:

1. Was ist gerade der Zustand?
2. Was verändert sich?
3. Ist diese Veränderung für diesen Grow ungewöhnlich?
4. Reagiert die Pflanze ebenfalls oder ist nur ein Umgebungssensor auffällig?
5. Welche Entwicklung ist als Nächstes wahrscheinlich?
6. Ist diese Prognose später tatsächlich eingetreten?

Damit wird das Produkt nicht zum autonomen Grow-Controller. Es wird zu einem
**nachvollziehbaren Beobachtungs- und Entscheidungssystem für den Betreiber**.

### Produktversprechen

> AutoFlower erkennt relevante Veränderungen in Umgebung, Pflanze, Wasserhaushalt und
> Bildverlauf, erklärt die Evidenz und lernt messbar, wie zuverlässig seine eigenen
> Prognosen sind.

Dieses Versprechen ist bewusst enger als „die KI weiß, was der Pflanze fehlt“. Eine
Diagnose ohne belastbare Referenzdaten wäre fachlich und kommerziell riskant.

## 3. Was ausgewertet wird

| Datenbereich | Beispiele | Rolle im Produkt |
|---|---|---|
| Umgebung | Lufttemperatur, Luftfeuchte, VPD, Beleuchtungsstärke | Bedingungen um die Pflanze |
| Pflanzenreaktion | Blatttemperatur, Blatt-Luft-Differenz, blattbezogener VPD | direkte Reaktion der Pflanze |
| Wasserhaushalt | Substratfeuchte, optional Topfgewicht und Gewichtsverlust | Verfügbarkeit und Verbrauch von Wasser |
| Bilder | Bildqualität, Pflanzenfläche, Wachstumsrate | sichtbare Entwicklung über Zeit |
| Grow-Kontext | Phase, Sorte/Profil, Zielbereiche, Zone, manuelle Ereignisse | Bedeutung der Messwerte im konkreten Grow |
| Datenqualität | Quelle, Zeitpunkt, Einheit, Kalibrierung, Qualität | Grenze dessen, was seriös ausgesagt werden darf |

### Infrarot-Blatttemperatur ist Pflichtbestandteil

Die Blatttemperatur ist eine physische Messung und wird wie ein anderer Sensorwert
behandelt. Sie ermöglicht insbesondere:

* die Differenz zwischen Blatt- und Lufttemperatur,
* einen pflanzennäheren VPD,
* Hinweise auf veränderte Transpiration,
* das Erkennen ungewöhnlicher Erwärmung im Lichtfenster,
* den Vergleich der Pflanzenreaktion bei ähnlichem Umgebungsklima.

Die Messung benötigt eine Qualitätsbewertung. Sichtfeld, Abstand, Emissivität, Position
und die Frage, ob tatsächlich Blattfläche gemessen wurde, dürfen nicht unsichtbar bleiben.

### Topfgewicht ist ein optionaler, wertvoller Messkanal

Das Gewicht des Pflanzgefäßes kann liefern:

* Gewichtsverlust pro Stunde oder Tag,
* wahrscheinliche Bewässerungsereignisse,
* Veränderung des Wasserverbrauchs,
* Reaktion nach einer Bewässerung,
* ungewöhnliche Abweichungen vom persönlichen Verlauf.

Es ist nicht Teil des kritischen MVP-Pfads. Schläuche, Auflagepunkte, Pflanzenwachstum,
Vibration und Drift können die Messung entwerten. Deshalb beginnt Topfgewicht mit einem
technischen Pilot und einer Go/No-Go-Entscheidung, nicht sofort mit einer
Produktionsfunktion.

### Bilder werden zu vergleichbaren Beobachtungen

Der bestehende Beschreibungstext eines Bildmodells bleibt eine ergänzende Erklärung. Der
eigentliche Produktwert entsteht durch reproduzierbare Zeitreihen:

* Bildqualität und Vergleichbarkeit,
* Pflanzenfläche (`canopy_cover`),
* Wachstumsrate (`growth_rate`),
* später gegebenenfalls räumliche Temperatur-, Farb- oder Homogenitätswerte.

Bildkennzahlen sind zunächst beobachtend. Sie erzeugen Hinweise und Prognosen, aber keine
Geräteaktionen.

## 4. Wie die Auswertung funktioniert

```text
Sensoren, IR, Bilder, Grow-Kontext
                  ↓
      gemeinsame zeitliche Einordnung
                  ↓
   qualitätsgesicherte Rohbeobachtungen
                  ↓
       reproduzierbare Kennzahlen
                  ↓
 Zustand → Trend → Abweichung → Prognose
                  ↓
     Hinweis mit Evidenz und Unsicherheit
                  ↓
 spätere Prüfung: Prognose richtig oder falsch?
```

### Stufe 1 — Zustand

Das System beschreibt den aktuellen Zustand je Grow und Zone. Es unterscheidet Messwert,
berechnete Kennzahl und modellbasierte Aussage.

Beispiel:

> Luft 26,1 °C, Blatt 27,4 °C, Blatt-Luft-Differenz +1,3 °C. Die letzten beiden
> Vergleichszeiträume lagen zwischen −0,2 und +0,5 °C.

### Stufe 2 — Trend

Ein einzelner Wert wird gegen seine eigene Entwicklung gehalten:

* Blatttemperatur steigt bei ähnlicher Lufttemperatur,
* Pflanzenfläche wächst langsamer,
* Substrat oder Topf verliert schneller oder langsamer Wasser,
* ein Unterschied tritt wiederholt zur selben Tageszeit auf.

### Stufe 3 — multivariate Auffälligkeit

Das System verbindet Signale, ohne daraus vorschnell Kausalität zu machen:

> Seit drei Tagen sinken Wachstumsrate und Wasserverbrauch gleichzeitig. Der Luft-VPD
> blieb im persönlichen Normalbereich, die Blatttemperatur lag im Lichtfenster jedoch
> wiederholt höher als üblich.

Das ist stärker als drei Einzelalarme und ehrlicher als eine Krankheitsdiagnose.

### Stufe 4 — Prognose

Mit ausreichender Historie werden überprüfbare Aussagen möglich:

* voraussichtlicher Zeitpunkt eines Gewichts- oder Feuchtebereichs,
* wahrscheinliche Fortsetzung einer Wachstumsstagnation,
* erwarteter Verlauf von Blatt- oder Luftwerten im nächsten Zeitfenster,
* Wahrscheinlichkeit, dass eine Auffälligkeit nur ein einzelner Ausreißer war.

Jede Prognose nennt Zeitraum, Evidenz, Unsicherheit und die Bedingung, unter der sie später
als richtig oder falsch bewertet wird.

### Stufe 5 — Selbstprüfung

Das System benotet **nicht die Anlage und nicht ihre Geräteaktionen**, sondern seine
eigenen überprüfbaren Aussagen:

* Wie viele Prognosen waren auswertbar?
* Wie viele lagen innerhalb ihres angegebenen Bandes?
* Bei welchen Messgrößen ist das System zuverlässig?
* Wo fehlten Daten oder waren sie zu schlecht?
* Hat ein Modell- oder Softwarewechsel die Trefferquote verändert?

Das verhindert eine KI, die immer sicher klingt und ihre Fehler nie zählt.

## 5. Was das Feature ausdrücklich nicht kann

Zum aktuellen Produktumfang gehören nicht:

* Geräte schalten oder Sollwerte verändern,
* Lüfter-, Licht- oder Pumpenleistung kennen, solange kein Fremdsystem sie bereitstellt,
* die Wirkung einer unbekannten Geräteaktion bewerten,
* aus zeitlichem Zusammentreffen automatisch Ursache und Wirkung ableiten,
* Krankheiten zuverlässig diagnostizieren,
* fehlende Sensoren durch Vermutungen ersetzen,
* aus einem einzelnen Bild einen belastbaren Trend ableiten.

Ein externer Controller kann den beobachteten Zustand verändern, ohne dass AutoFlower
den Eingriff kennt. Aussagen verwenden deshalb Formulierungen wie „trat gleichzeitig
auf“, „folgte auf“ oder „weicht gemeinsam ab“ — nicht „wurde verursacht durch“.

## 6. Warum das wirtschaftlich wertvoll ist

### Klarer Nutzen statt zusätzlicher Diagramme

Der Betreiber erhält priorisierte Veränderungen mit Belegen. Er muss nicht täglich alle
Kurven und Bilder selbst vergleichen.

### Früheres Signal

Blatttemperatur, Wasserverbrauch und Wachstumsrate können sich verändern, bevor ein
deutlich sichtbares Problem oder ein klassischer Grenzwertalarm entsteht.

### Vertrauen als Produkteigenschaft

Jeder Hinweis zeigt Datenherkunft, Qualität und Unsicherheit. Später weist das Produkt
seine eigene Trefferquote aus. Das unterscheidet es von Assistenten, die plausible Texte
ohne messbare Verantwortung erzeugen.

### Ausbau ohne Architekturwechsel

Neue Sensoren oder Bildkennzahlen werden als weitere qualifizierte Beobachtungen
eingebunden. Analyse, Verlauf, Evidenz und Selbstprüfung müssen dafür nicht neu erfunden
werden.

### Sinnvolle Differenzierung

Der Wert liegt nicht in einem einzelnen KI-Modell. Er liegt in der persönlichen,
langfristigen und erklärbaren Zeitreihe eines konkreten Grows. Dieser Datenzusammenhang
ist schwerer austauschbar als ein Chat-Feature.

## 7. Produktprinzipien

1. **Beobachten vor Erklären.** Ohne belastbare Zeitreihe keine starke Aussage.
2. **Trend vor Einzelwert.** Veränderungen sind meist aussagekräftiger als ein
   universeller Grenzwert.
3. **Pflanzenreaktion neben Umgebung.** Klima allein beschreibt nicht, wie die Pflanze
   damit umgeht.
4. **Herkunft und Qualität bleiben sichtbar.** Gemessen, berechnet und modelliert werden
   nie vermischt.
5. **Korrelation ist keine Ursache.** Unbekannte externe Aktionen werden nicht
   hinzuerfunden.
6. **Keine Diagnose ohne Beleg.** Hinweise nennen Beobachtungen und sinnvolle
   Prüfschritte.
7. **Keine Gerätesteuerung.** Eine spätere reine Telemetrie-Integration ändert diese
   Grenze nicht automatisch.
8. **Optionale Sensorik bleibt optional.** Topfgewicht darf Nutzen erhöhen, aber den
   Kernwert des Produkts nicht blockieren.
9. **Jede Prognose muss prüfbar sein.** Nicht überprüfbare Aussagen sind Erklärtext, keine
   lernfähige Produktfunktion.
10. **Schlechte Daten führen zu Zurückhaltung.** Kein Wert ist besser als falsche
    Sicherheit.

## 8. Entscheidungen des Produktmanagements

### Bereits entschieden

| Entscheidung | Festlegung |
|---|---|
| Produktrolle | beobachtendes Analyse- und Entscheidungssystem |
| Gerätesteuerung | nicht Bestandteil |
| IR-Blatttemperatur | Pflicht; MLX90640 bevorzugt, praktische Validierung offen |
| Cloud-/Edge-Aufteilung | zentrale Plattformauswertung; Pi optionaler Vision-Knoten gemäß Hardwareplan |
| Topfgewicht | wertvoll, aber optional und pilotpflichtig |
| Bilder | werden als vergleichbare Entwicklung ausgewertet |
| KI-Ausgaben | Hinweise und Prognosen, keine autonomen Aktionen |
| Selbstbenotung | bewertet eigene Prognosen, nicht Geräteaktionen |

### Vor Umsetzung noch festzulegen

1. **MVP-Oberfläche:** eigene Pflanzenstatus-Seite oder Erweiterung des Dashboards?
2. **Thermal-Validierung:** MLX90640 ist gemäß Hardwareplan die bevorzugte Zielhardware;
   NCIR/MLX90614 bleibt alternativer Einstieg. Sichtfeld, Montage, Messqualität und
   RGB-/Thermal-Registrierung sind am realen Aufbau noch zu validieren.
3. **Zonenmodell:** ist eine IR-Messung einer Zone, einer Pflanze oder einer
   Kameraperspektive zugeordnet?
4. **Mindesthistorie:** ab wann darf das Produkt von „ungewöhnlich“ sprechen?
5. **Benachrichtigung:** welche Befunde sind nur sichtbar und welche lösen einen Alert
   aus?
6. **Cloud-Nutzung für Bilder:** bestehende ausdrückliche Freigabe bleibt; festzulegen ist,
   welche neue Auswertung lokal ohne Bildmodell möglich ist.
7. **Nutzerfeedback:** wie bestätigt oder verwirft der Betreiber einen Hinweis, ohne zur
   Datenpflege gezwungen zu werden?

Keine dieser Entscheidungen rechtfertigt eine Diagnose- oder Steuerungsfunktion im MVP.

## 9. Arbeitspakete

Die Pakete sind so geschnitten, dass jedes einen eigenständigen, prüfbaren Nutzen liefert.
Der optionale Gewichtspfad blockiert den Pflichtpfad nicht.

### PI-01 — Gemeinsamer Beobachtungsvertrag

**Ziel:** Alle Auswertungen erhalten Werte mit eindeutiger Herkunft, Zone, Zeitpunkt,
Einheit und Qualität.

**Umfang:**

* typisierte Referenz für Rohmessung, abgeleitete Kennzahl und modellbasierte Aussage,
* gemeinsamer Leseweg für aktuelle und historische Beobachtungen,
* keine Zusammenlegung von `measurement` und `derived_metric`,
* explizite Behandlung fehlender, veralteter und nicht vergleichbarer Werte,
* Migration bestehender Leser ohne Änderung des fachlichen Ergebnisses.

**Akzeptanz:**

1. Temperatur, VPD und eine simulierte neue Kennzahl werden über denselben Vertrag
   gelesen.
2. Herkunft und Zone können nicht durch Namensgleichheit verwechselt werden.
3. Fehlende oder schlechte Daten liefern einen auswertbaren Grund.
4. Bestehende Messwert- und Kennzahlansichten funktionieren unverändert.

### PI-02 — Infrarot-Blatttemperatur

**Status (2026-09-11): zurückgebaut.** Der MLX90640-Strang (WP-247/248/249/250/252/253/273)
wurde vollständig entfernt, auf Benutzerentscheidung — die RGB-/Thermal-Kopplung blieb
ohne reale Kalibrierhardware eine grobe Näherung, die die laufende Komplexität nicht
rechtfertigte. Details: WP-274. Ziel und Umfang unten bleiben als
Ambition stehen, falls das Thema mit echter Kalibrierhardware neu aufgegriffen wird —
sie sind **kein aktueller Implementierungsstand**.

**Ziel:** Blatttemperatur wird als qualitätsgesicherte physische Messgröße nutzbar.

**Umfang:**

* Sensorfähigkeit und Ingest für `leaf_temperature`; bevorzugt MLX90640 mit Rohmatrix,
  alternativ qualifizierte Punktmessung; Thermal-Aggregate bleiben abgeleitete Kennzahlen,
* Zuordnung zu Grow und Zone,
* Kalibrierungs- und Qualitätsmetadaten,
* Simulation Driver,
* Kennzahlen `leaf_air_delta` und blattbezogener VPD,
* Verlauf und grundlegende Plausibilitätsprüfung.

**Akzeptanz:**

1. Reale und simulierte Messungen erscheinen mit Einheit, Zone und Qualität.
2. Luft- und Blattwerte werden nur bei zeitlich passender Datenlage kombiniert.
3. Ein ungültiges Sichtfeld oder veralteter Wert erzeugt keine scheinpräzise Kennzahl.
4. Verlauf und Vergleich sind ohne KI-Provider nutzbar.

### PI-03 — Vergleichbare Bildkennzahlen

**Ziel:** Aus Bildern entstehen reproduzierbare Entwicklungszeitreihen.

**Umfang:**

* Gütetor und Vergleichbarkeit,
* Referenzierung und Bildregistrierung,
* `canopy_cover` und `growth_rate`,
* Zone, Berechnungsversion und Eingangsdaten als Provenienz,
* Simulation beziehungsweise feste Testbildserie,
* kein Pfad zur Hardware.

**Akzeptanz:**

1. Unbrauchbare Bilder werden mit Grund abgelehnt.
2. Beide Kennzahlen sind an einer echten Vergleichsserie reproduzierbar.
3. Ein Software- oder Parameterwechsel bleibt in der Zeitreihe nachvollziehbar.
4. Die Kennzahlen erscheinen im gemeinsamen Beobachtungsvertrag aus PI-01.

### PI-04 — Topfgewicht-Pilot

**Ziel:** Belegen, ob Topfgewicht unter realen Bedingungen ausreichend zuverlässig und
wirtschaftlich ist.

**Umfang:**

* Hardware- und Montagevarianten bewerten,
* Kalibrierung, Tara, Drift, Vibration und Schlaucheinfluss testen,
* Rohgewicht und Qualitätsstatus ingestieren,
* Gewichtsrate und wahrscheinliche Bewässerungsereignisse prototypisch ableiten,
* Go/No-Go mit gemessenen Fehlergrenzen und Kosten.

**Akzeptanz:**

1. Der Pilot nennt Wiederholgenauigkeit, Drift und typische Störeinflüsse.
2. Ein Gewichtssprung wird als „wahrscheinliches Ereignis“ und nicht als Geräteaktion
   gespeichert.
3. Die Entscheidung für oder gegen Produktivierung ist mit Daten begründet.
4. Ein No-Go blockiert kein anderes Paket.

### PI-05 — Pflanzenzustand und multivariate Befunde

**Ziel:** Aus mehreren Zeitreihen entstehen verständliche, belegte Hinweise.

**Umfang:**

* Zustand je Grow und Zone,
* persönliche Baselines nach Tageszeit und Phase,
* Trend- und Abweichungserkennung,
* Verbindung von Umgebung, Blatttemperatur, Wasserhaushalt und Bildentwicklung,
* Evidenzliste, Datenqualität und Unsicherheit je Befund,
* neutrale Sprache ohne Diagnose und Kausalitätsbehauptung.

**Akzeptanz:**

1. Ein Testverlauf mit gleichzeitig sinkendem Wachstum und Wasserverbrauch erzeugt einen
   gemeinsamen Befund statt unverbundener Einzelalarme.
2. Jeder Befund verweist auf konkrete Werte und Zeiträume.
3. Ein fehlender Datenbereich reduziert sichtbar die Aussagekraft.
4. Verdeckte externe Geräteaktionen werden nicht als bekannte Ursache ausgegeben.

### PI-06 — Prognosen und Selbstbenotung

**Ziel:** Das Produkt macht wenige überprüfbare Prognosen und weist deren Qualität aus.

**Umfang:**

* zunächst eng definierte Prognosetypen,
* Prognosehorizont und Unsicherheitsband,
* automatische spätere Auswertung,
* Trefferquote, Fehler und Stichprobengröße,
* getrennte Zählung nicht auswertbarer Prognosen,
* Vergleich über Software- und Modellversionen.

**Akzeptanz:**

1. Eine absichtlich falsche Prognose verschlechtert die ausgewiesene Qualität.
2. Fehlende Folgedaten werden nicht als Erfolg oder Misserfolg gezählt.
3. Trefferquote und Stichprobengröße stehen immer zusammen.
4. Kein Textmodell kann seine eigene Bewertung überschreiben.

### PI-07 — Produktoberfläche und Nutzerfeedback

**Ziel:** Der Betreiber versteht Zustand, Veränderung, Evidenz und Unsicherheit ohne
Analysekenntnisse.

**Umfang:**

* priorisierter Pflanzenstatus,
* Verlauf hinter jedem Befund,
* klare Trennung von Messung, Berechnung und KI-Erklärung,
* einfaches Bestätigen, Verwerfen oder Kommentieren eines Hinweises,
* Darstellung der Prognosequalität,
* verständliche Zustände bei zu wenig oder schlechten Daten.

**Akzeptanz:**

1. Ein Nutzer kann von einem Hinweis zu dessen Belegen navigieren.
2. Die Oberfläche zeigt „noch nicht genug Daten“ statt einer künstlichen Bewertung.
3. Ein Hinweis ist ohne Fachbegriffe verständlich, die Details bleiben prüfbar.
4. Feedback wird mit Kontext und Version gespeichert.

## 10. Empfohlener Start und Abhängigkeiten

Die folgende Übersicht beschreibt den fachlichen Nutzenpfad. Die verbindlichen
Umsetzungsabhängigkeiten einschließlich des Thermal-Pfads stehen in der Aufgabenliste (GitHub Issues).

```text
PI-01 Gemeinsamer Beobachtungsvertrag
   ├── PI-02 Infrarot-Blatttemperatur
   ├── PI-03 Bildkennzahlen
   └── PI-04 Topfgewicht-Pilot (optional)

PI-01 + PI-02 ──→ PI-05 Pflanzenzustand und Befunde
PI-03 ──────────→ erweitert PI-05, blockiert dessen ersten Nutzen aber nicht
PI-05 ──────────→ PI-06 Prognosen und Selbstbenotung
PI-05 + PI-06 ──→ PI-07 vollständige Produktoberfläche
```

**Der erste Umsetzungsschritt ist PI-01.** Parallel können die Managemententscheidungen
aus §8 sowie die Hardwareklärung für PI-02 und PI-04 erfolgen. PI-03 kann auf dem
vorhandenen Kamera-Unterbau aufsetzen.

## 11. Messbarer Produkterfolg

Für die erste Produktstufe werden keine Ertragsversprechen verwendet. Sinnvolle
Erfolgskennzahlen sind:

* Anteil technisch brauchbarer Blattmessungen,
* Anteil vergleichbarer Referenzbilder,
* Zeit bis zur Erkennung eines vorbereiteten Testfalls,
* Anteil der Befunde mit vollständiger Evidenz,
* Anteil bestätigter beziehungsweise als hilfreich bewerteter Hinweise,
* Zahl und Gründe nicht auswertbarer Prognosen,
* Prognosefehler und Kalibrierung bei ausreichender Stichprobe,
* Nutzung des Verlaufs hinter einem Befund.

## 12. Zukunftsausbau

### Mehr Beobachtungsqualität

Mehrere IR-Punkte, Wärmebilder, bessere räumliche Bildkennzahlen, zusätzliche
Wasser- oder Lichtmessung und robustere persönliche Baselines.

### Read-only-Kontext aus Fremdsystemen

Optional können später Zustände eines vorhandenen Controllers, Smart Plugs oder
Home-Assistant-Installationen **nur gelesen** werden. Das verbessert die Einordnung,
führt aber nicht automatisch zu Steuerungsrechten. Gemeldete, gemessene und vermutete
Zustände bleiben unterscheidbar.

### Bessere Vorhersagen

Mit wachsender Historie können Modelle Tageszeit, Phase, Sorte und Jahreszeit genauer
berücksichtigen. Neue Modelle laufen zunächst im Schattenbetrieb und werden gegen
vorhandene Verfahren ausgewertet.

### Lernen über mehrere Grows

Persönliche Vergleiche innerhalb einer Anlage kommen zuerst. Anlagenübergreifendes Lernen
benötigt Einwilligung, Datenschutzkonzept, Datenkompatibilität und Schutz vor
Scheingenauigkeit. Es ist kein Bestandteil der ersten Produktstufe.

### Eine mögliche spätere Steuerungsentscheidung

Falls das Produkt irgendwann Geräte steuern soll, ist das eine neue Produkt- und
Sicherheitsentscheidung mit eigener Architektur. Sie wird nicht als schleichende
Erweiterung dieses Features behandelt.

## 13. Entscheidender Abnahmesatz

Das Feature ist als erste Produktstufe gelungen, wenn ein Betreiber nicht nur einen
auffälligen Wert sieht, sondern eine Aussage dieser Art erhält:

> „Seit drei Tagen wachsen Pflanzenfläche und Wasserverbrauch langsamer als in der
> bisherigen Phase. Die Luftwerte blieben überwiegend im persönlichen Normalbereich, die
> Blatttemperatur lag im Lichtfenster jedoch häufiger darüber. Die Aussage stützt sich auf
> 72 Blattmessungen und drei vergleichbare Referenzbilder. Eine Ursache ist daraus nicht
> belegt; prüfe zuerst Messposition, Bewässerung und Lichtabstand.“

Dieser Befund beschreibt einen vergangenen Verlauf und ist noch keine Prognose.
Für die Prognoseabnahme kommt eine gesonderte Aussage mit Zielgröße, Horizont,
Unsicherheitsband und vorab gespeichertem Bewertungskriterium hinzu. Das System
weist später aus, ob sie eingetreten oder wegen fehlender Folgedaten nicht auswertbar war.
