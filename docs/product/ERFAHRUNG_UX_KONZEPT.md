# UX-Konzept: Erfahrung und gelernte Gerätewirkungen

Status: Produkt- und Dokumentationskonzept, keine Umsetzung.

## 1. Zweck des Bereichs

„Erfahrung“ beantwortet genau eine fachliche Frage:

> Was hat AutoFlower aus vergangenen Geräteänderungen über die Wirkung meiner
> konkreten Anlage gelernt?

Beispiel: Nach mehreren vergleichbaren Änderungen kann AutoFlower feststellen, wie
stark sich die Luftfeuchte typischerweise verändert, wenn die Abluftleistung um zehn
Prozentpunkte erhöht wird. Das Ergebnis gehört immer zu diesem Grow, diesem Gerät und
dieser Messgröße.

Die Grundlage sind keine freien KI-Texte. Die Anwendung misst geeignete
Geräteaktionen vorher und nachher, speichert die Wirkung im Aktionsprotokoll und bildet
ab mindestens vier verwertbaren Aktionen einen robusten Median mit Unsicherheit.

## 2. Was die gelernten Wirkungen heute tatsächlich bewirken

Der aktuelle Laufzeitcode nutzt gelernte Wirkungen, um spätere Gerätewirkungen mit
einer grow- und gerätespezifischen Erwartung zu bewerten. Nach jeder neuen
Wirkungsmessung werden die Modelle automatisch neu berechnet.

Es existiert außerdem Code, der PID-Vorschläge vorsichtig mit einer gelernten Wirkung
mischen könnte. Dieser Adapter ist im laufenden Anwendungskontext derzeit **nicht an
den Automations-Scheduler angeschlossen**. Die Aussage in der aktuellen Oberfläche,
das „Modellgewicht“ bestimme, wie stark die Wirkung in die Regelung einfließt, beschreibt
daher nicht das derzeit aktive Laufzeitverhalten.

Bis eine bewusste Produktentscheidung und Umsetzung vorliegt, muss die Oberfläche
ehrlich sagen:

> AutoFlower nutzt diese Erfahrung derzeit zur Bewertung, ob Geräteaktionen die
> erwartete Wirkung hatten. Die laufende Klimaregelung wird dadurch noch nicht
> angepasst.

Eine Aktivierung adaptiver Regelung ist ein eigenes, sicherheitsrelevantes Feature und
kein Textfix.

## 3. Die heutigen vier Reiter

### 3.1 Überblick

**Heutiger Inhalt:** Erklärung des Lernverfahrens und Knopf „Jetzt neu lernen“.

**Tatsächlicher Zweck:** Einen manuellen Neuaufbau der Modelle aus bereits bewerteten
Audit-Einträgen auslösen. Der Vorgang sammelt keine neuen Messwerte, bewertet keine
noch nicht fällige Aktion und schaltet nichts. Normalerweise geschieht derselbe
Neuaufbau automatisch, sobald neue Wirkungen bewertet wurden.

**Problem:** Der Knopf wirkt wie der Start eines notwendigen Lernprozesses, obwohl der
Prozess bereits automatisch läuft. Nach Erfolg zeigt die Seite nicht, ob Modelle neu,
geändert, unverändert oder entfernt wurden.

**Ziel:** Die Übersicht zeigt den Lernstand und die letzte Veränderung. Der manuelle
Neuaufbau wandert in „Erweitert“ und meldet ein konkretes Ergebnis.

### 3.2 Umgebung

**Heutiger Inhalt:** Aktuelle Sensorwerte des Grows.

**Tatsächlicher Zweck im Bereich:** Keiner. Diese Werte werden zusammen mit den
gelernten Modellen aus demselben API-Endpunkt geliefert, sind aber weder die
Stichproben des Modells noch eine Erklärung seiner Berechnung. Die Seite zeigt nur eine
zweite, einfachere Messwertansicht.

**Ziel:** Reiter entfernen. Wenn bei einer gelernten Wirkung Kontext nötig ist, werden
die zugehörige Messgröße, Zeitraum und Beispielaktionen direkt an dieser Wirkung
gezeigt. Aktuelle Messwerte bleiben in der Überwachung.

### 3.3 Geräte

**Heutiger Inhalt:** Aktueller Ausgangs- und Ein-/Aus-Zustand aller Geräte des Grows.

**Tatsächlicher Zweck im Bereich:** Ebenfalls keiner. Der aktuelle Gerätezustand ist
nicht die gelernte Gerätewirkung und erklärt das Modell nicht. Es handelt sich um eine
redundante Geräteübersicht.

**Ziel:** Reiter entfernen. Die jeweilige gelernte Wirkung nennt den verständlichen
Gerätenamen. Aktuelle Bedienung und Zustand bleiben in der Geräteansicht.

### 3.4 Gelernte Wirkungen

**Heutiger Inhalt:** Die eigentliche Fachfunktion, derzeit als Tabelle mit Geräte-ID,
Wirkung pro zehn Prozentpunkten, Unsicherheit, Stichproben, Modellgewicht und Zeitraum.

**Tatsächlicher Zweck:** Zeigen, welche wiederholbare Wirkung aus bewerteten Aktionen
abgeleitet wurde und wie belastbar die Datengrundlage ist.

**Problem:** Die Standardansicht zeigt technische Rohwerte statt der Bedeutung.
„Modellgewicht“ ist keine Erfolgswahrscheinlichkeit und beeinflusst die laufende
Regelung derzeit nicht. Geräte-IDs statt Namen und unkommentierte Vorzeichen verlangen
technisches Vorwissen.

**Ziel:** Dies wird der zentrale Inhalt der Seite.

## 4. Vorgeschlagene neue Darstellung

### Übersicht mit vorhandener Erfahrung

```text
Erfahrung deiner Anlage

AutoFlower hat aus 23 bewerteten Geräteaktionen
3 belastbare Zusammenhänge gelernt.

Abluft senkt die Luftfeuchte
Wenn die Abluft um 10 Prozentpunkte erhöht wurde,
sank die Luftfeuchte typischerweise um 1,4 Punkte.
Grundlage: 9 Aktionen · Einschätzung belastbar
[Beispiele und Berechnung]

Heizung erhöht die Temperatur
Bei +10 Prozentpunkten stieg die Temperatur meist
um 0,3 °C. Die Ergebnisse streuen noch deutlich.
Grundlage: 5 Aktionen · weitere Daten nötig
[Beispiele und Berechnung]
```

### Noch nicht genug Erfahrung

```text
AutoFlower sammelt noch Erfahrung

Für eine belastbare Aussage braucht AutoFlower mindestens
vier bewertbare Änderungen desselben Geräts mit derselben
Messgröße. Das geschieht automatisch im laufenden Betrieb.

Abluft → Luftfeuchte       3 von mindestens 4 Aktionen
Heizung → Temperatur       1 von mindestens 4 Aktionen

Du musst nichts auslösen.
```

Die Fortschrittsanzeige setzt voraus, dass das Backend auch noch nicht modellfähige
Gruppen samt Stichprobenzahl bereitstellt. Das ist eine Datenvertragsänderung und wird
im Work Package festgehalten.

## 5. Verständliche Qualitätsstufen

Rohwerte bleiben in den Details. Die Standardansicht verwendet sprachliche Kategorien,
die aus Stichprobenzahl und relativer Unsicherheit transparent abgeleitet werden:

| Anzeige | Bedeutung |
|---|---|
| Erste Tendenz | Mindestzahl gerade erreicht oder hohe Streuung |
| Wird belastbarer | Mehrere wiederholte Aktionen, aber noch merkliche Unsicherheit |
| Belastbare Erfahrung | Genügend wiederholte Aktionen und geringe relative Unsicherheit |
| Widersprüchliche Wirkung | Vorzeichen oder Ergebnisse passen nicht stabil zusammen; nicht zur Steuerungsanpassung verwenden |

Die Kategorien dürfen nicht „Sicherheit“ oder „Wahrscheinlichkeit“ heißen, wenn die
Zahl lediglich ein Mischgewicht aus Stichprobenzahl und Unsicherheit ist.

## 6. Ergebnis des manuellen Neuaufbaus

Falls der Knopf als Diagnosefunktion erhalten bleibt, lautet er „Erfahrung aus
Protokoll neu berechnen“ und befindet sich unter „Erweitert“. Das Ergebnis steht direkt
daneben:

- „3 Wirkungsmodelle neu berechnet; 1 davon hat sich geändert.“
- „Keine neue bewertete Geräteaktion – Erfahrung ist unverändert.“
- „1 frühere Einschätzung entfernt, weil ihre Datengrundlage nicht mehr ausreicht.“

Dafür muss der Endpunkt Vorher-/Nachher-Differenzen liefern. Der heutige Endpunkt gibt
nur den anschließend aktuellen Schnappschuss zurück.

## 7. Vorgeschlagene Seitenstruktur

1. **Erfahrung** – Klartextkarten der gelernten Wirkungen und Lernfortschritt.
2. **Details** – Stichproben, Zeitraum, Unsicherheit, Methode und Beispielaktionen.
3. **Erweitert** – manueller Neuaufbau und technische Diagnose.

Die Reiter „Umgebung“ und „Geräte“ entfallen. Beide Informationen existieren an ihren
fachlich richtigen Stellen bereits.

## 8. Verbindung zur Automatik

Die Seite zeigt ausdrücklich eine der folgenden Produktzustände:

- **Nur zur Bewertung aktiv:** Gelernte Erfahrung bewertet Gerätewirkungen, ändert die
  Regelung aber nicht. Das ist der aktuelle Zustand.
- **Adaptive Regelung freigegeben:** Erfahrung darf unter klar benannten Grenzen einen
  Regelvorschlag beeinflussen. Dieser Zustand existiert erst nach Umsetzung und muss
  mit Ein-/Ausschalter, Grenzen, Audit-Erklärung und Rückfall auf den statischen Regler
  sichtbar sein.

Eine gelernte Wirkung darf nie stillschweigend zur Steuerung werden, nur weil genügend
Stichproben vorhanden sind.

