# Dashboard-Redesign — Mockup und Interaktionskonzept

**Stand:** 2026-09-17

**Status:** Umgesetzt (WP-422) — die echte Startseite `frontend/app/page.tsx`
folgt diesem Layout mit echten Daten. Details, Abgrenzungen und bewusste
Vereinfachungen: WP-422.

**Interaktives Mockup:** [`docs/mockups/dashboard-neues-layout.html`](../mockups/dashboard-neues-layout.html)

## 1. Ziel

Die Startseite beantwortet innerhalb weniger Sekunden:

1. Läuft der Grow insgesamt stabil?
2. Gibt es aktuell Handlungsbedarf?
3. Sind Automatik, Geräte und Sensoren funktionsfähig?
4. Welche drei Klimawerte zählen gerade?
5. Was geschah zuletzt und was passiert als Nächstes?

Die bisherige lange Ereignisliste und wiederholte Statusformulierungen werden auf
der Startseite durch verdichtete Zustände ersetzt. Technische Begründungen bleiben
über die jeweiligen Details erreichbar.

## 2. Informationshierarchie

Die Seite ist von oben nach unten priorisiert:

1. Grow, Phase und Tag
2. Gesamturteil mit Anzahl offener Hinweise
3. Temperatur, Luftfeuchtigkeit und VPD
4. Zustand des Gesamtsystems
5. automatisch priorisierter Messverlauf
6. aktive Geräte
7. zwei letzte sowie zwei kommende Ereignisse

Es gibt keinen künstlichen Gesamtscore. „Alles läuft stabil“ wird aus den bereits
vorhandenen Monitoring-, Sicherheits- und Aktualitätszuständen abgeleitet.

## 3. Automatisch priorisierter Messwert

Die große Diagrammfläche besitzt beim Laden keinen willkürlichen Standardwert. Sie
entscheidet nach dieser Reihenfolge:

1. Sicherheitsverletzung oder kritischer Alarm
2. Messwert mit empfohlener Handlung
3. Messwert mit Beobachtungshinweis
4. stärkste relevante Veränderung innerhalb des Zielbereichs
5. wenn alles stabil ist: kompakte gemeinsame Klimaübersicht ohne bevorzugten Wert

Im Mockup existiert ein Beobachtungshinweis zur steigenden Luftfeuchtigkeit. Deshalb
wird ohne Nutzerinteraktion die **Luftfeuchtigkeit** gezeigt. Die Kennzeichnung
„Automatisch gewählt“ erklärt diese Priorisierung.

Klickt der Nutzer einen anderen Kernwert an, wird dieser Wert bewusst festgehalten.
Der Knopf „Zur Automatik“ stellt die automatische Auswahl wieder her. Beim nächsten
normalen Seitenaufruf startet die Seite erneut im automatischen Modus; eine zufällige
alte Auswahl überstimmt keinen neuen Handlungsbedarf.

## 4. Klickverhalten

| Element | Verhalten nach dem Klick | Rückweg / Zustand |
|---|---|---|
| Temperatur, Luftfeuchtigkeit oder VPD | Zeigt diesen Wert im großen Diagramm und behält Zeitraum sowie Zielbereich bei. | „Zur Automatik“ aktiviert wieder die Priorisierung. |
| „Automatisch gewählt“ / „Zur Automatik“ | Wählt den aktuell wichtigsten Messwert; bei vollständig stabilem Grow die gemeinsame Klimaübersicht. | Bleibt aktiv, bis ein Messwert bewusst gewählt wird. |
| 6 h / 24 h | Wechselt ausschließlich den Zeitraum des sichtbaren Diagramms. | Auswahl bleibt beim Wechsel des Messwerts erhalten. |
| „1 Hinweis“ | Öffnet die Liste relevanter Hinweise, mit dem Feuchtehinweis zuerst. | Zurück führt wieder zur unveränderten Dashboard-Position. |
| „Grow verwalten“ | Öffnet die Grow-Konfiguration für Phase, Zielwerte, Zeitplan und Stammdaten. | Zurück führt auf dieselbe Startseite. |
| Gesamtsystem „Details“ | Öffnet eine Statusübersicht für Automatik, Geräte, Sensoren und Sicherheitsgrenzen. | Der dort gewählte Unterbereich kann weiter geöffnet werden. |
| Klima-Automatik | Öffnet den Status und die verständlichen Steuerungsaufgaben der Klima-Automatik. | Keine direkte Regeländerung auf dem Dashboard. |
| Geräte | Öffnet die Geräteübersicht mit Erreichbarkeit und Bedienung. | Direkte Steuerung bleibt in der Geräteansicht. |
| Sensoren | Öffnet Sensoren und Messorte, einschließlich Aktualität und Datenqualität. | Veraltete Sensoren bleiben als Problem markiert. |
| Sicherheit | Öffnet Sicherheitsgrenzen und den letzten Safety-Status. | Änderungen verwenden die bestehende Bestätigung und Validierung. |
| einzelne Gerätekachel | Öffnet das betreffende Gerät mit aktuellem Ausgang, Ursache und letzter Änderung. | Die Kachel selbst schaltet kein Gerät. |
| „Alle“ bei Geräte jetzt | Öffnet die vollständige Geräteübersicht. | Rückweg führt zur bisherigen Scrollposition. |
| „Verlauf“ | Öffnet den vollständigen Verlauf um den zuletzt gezeigten Zeitpunkt. | Filter und Zeitraum werden aus dem Dashboard übernommen. |
| letztes Ereignis | Öffnet den konkreten Audit-/Verlaufseintrag mit verständlicher Begründung. | Technische Rohdaten liegen eine Ebene tiefer. |
| nächstes Ereignis | Öffnet den verursachenden Lichtplan oder die betreffende Steuerungsaufgabe. | Änderungen erfolgen erst in der Zielansicht. |
| Navigation | Wechselt in den bekannten Hauptbereich. | Desktop-Sidebar und mobile Bottom-Navigation sind funktional gleichwertig. |

## 5. Was bewusst nicht klickbar ist

- „Alles läuft stabil“ ist eine Zustandsaussage, kein großer versteckter Knopf.
- Grüne Punkte und Statuswörter lösen keine Aktion aus.
- Das Dashboard schaltet kein Gerät direkt.
- Ein aktueller Messwert öffnet nur seine Analyse; Änderungen an Zielwerten gehören
  in „Grow verwalten“ oder die Klima-Automatik.

Damit bleiben Aktionen vorhersehbar und es entstehen keine versehentlichen
Geräteänderungen durch großflächig klickbare Statuskarten.

## 6. Zustände außerhalb des dargestellten Beispiels

### Alles stabil

- Gesamturteil bleibt grün.
- Es erscheint kein Hinweiszähler.
- Die große Klimafläche zeigt alle drei Werte gleichberechtigt in einer kompakten
  Übersicht; erst ein Klick öffnet einen einzelnen Verlauf.

### Beobachtung notwendig

- Gesamturteil bleibt grundsätzlich positiv, nennt aber einen Hinweis.
- Der betroffene Messwert wird automatisch im Diagramm priorisiert.

### Handlung empfohlen

- Das Gesamturteil wechselt zu „Eingreifen empfohlen“.
- Die notwendige Handlung steht vor Klima- und Gerätesdetails.
- Das relevante Diagramm öffnet sich direkt.

### Kritischer oder unsicherer Zustand

- Sicherheitsverletzungen haben Vorrang vor allen weicheren Zuständen.
- Bei fehlenden oder veralteten Daten lautet das Urteil „Noch keine sichere
  Aussage“ statt „stabil“.
- Betroffene Sensoren und abhängige Werte werden sichtbar als unvollständig
  gekennzeichnet.

## 7. Desktop und Mobile

Auf Desktop bleibt die Seitenleiste bestehen. Unterhalb von 880 Pixeln wird sie
durch die Bottom-Navigation ersetzt. Status, Werte und Handlungen bleiben in
derselben Reihenfolge; Spalten werden lediglich untereinander angeordnet.

Auf kleinen Displays werden die drei Klimawerte zu kompakten Zeilen. Das automatisch
priorisierte Diagramm bleibt nach dem Gesamtzustand und dem Gesamtsystem sichtbar.
Keine Kerninformation setzt Hover voraus.

## 8. Abgrenzung

Das Mockup definiert Layout, Priorisierung und Navigation. Es entscheidet noch
nicht über neue API-Felder. Vor einer Umsetzung muss geprüft werden, welche
vorhandenen Dashboard-, Monitoring-, Geräte- und Audit-Verträge die benötigten
Zustände bereits liefern und wo ein ergänzender Datenvertrag erforderlich ist.
