# UX-Konzept: automatische Klimaregelung

Status: Produkt- und Dokumentationskonzept, keine Umsetzung.

## 1. Was dieser Bereich eigentlich ist

Der heutige „Regel-Assistent“ ist kein Assistent, mit dem man sich unterhält, und auch
keine Liste loser KI-Vorschläge. Er ist ein **Schalter und Kontrollbereich für einen
automatisch erzeugten Regelsatz**:

1. Er liest die laufende Wachstumsphase und die heute gültigen Zielwerte.
2. Er ordnet eingerichtete Geräte über ihre Rollen zu.
3. Er erzeugt daraus Regeln für Temperatur, Feuchte, Licht und Grundlast.
4. Er speichert diese Regeln als normale Automationsregeln.
5. Die normale Regel-Engine führt sie hinter der Safety Policy aus.

Der Bereich soll daher drei Benutzerfragen beantworten:

1. **Was versucht AutoFlower für meinen Grow zu erreichen?**
2. **Steuert AutoFlower gerade Geräte – und wenn ja, welche Aufgaben?**
3. **Muss ich etwas tun?**

Technische Namen, Synthesehinweise und interne Regeln sind erst danach relevant.

## 2. Empfohlener Name

Empfehlung: **Klima-Automatik**.

Untertitel: „AutoFlower hält Temperatur, Luftfeuchte und Licht nach den Zielwerten
deiner aktuellen Wachstumsphase.“

„Regel-Assistent“ ist missverständlich: Das Wort „Regel“ ist technisch, und
„Assistent“ klingt nach einem einmaligen Einrichtungsdialog oder Chat. „KI-Modus“ wäre
werblich eingängig, aber fachlich ungenau: Die Erzeugung dieses Regelsatzes ist
deterministische Logik und kein freies Sprachmodell. Falls „KI“ sichtbar bleiben soll,
ist **KI-gestützte Klima-Automatik** vertretbar, sofern in der Erklärung steht, dass
AutoFlower aus Phase und Anlage nachvollziehbare Regeln erzeugt.

## 3. Bedeutung der heutigen Kachel „Betriebsart“

Die Kachel soll künftig nicht abstrakt eine Betriebsart beschreiben. Sie soll den
aktuellen Betriebszustand der Klima-Automatik in einem Satz zeigen.

### Zustand: aktiv

```text
Klima-Automatik                         AKTIV

AutoFlower steuert diesen Grow nach den Zielwerten
der Phase „Blüte“, Tag 18.

Gesteuert werden:
Temperatur · Luftfeuchte · Licht · Umluft

7 Steuerungsaufgaben sind aktiv.

[Automatik ausschalten]   [Was wird gesteuert?]
```

### Zustand: vorbereitet, aber ohne Geräteaktionen

```text
Klima-Automatik                         VORSCHAU

AutoFlower hat 7 Steuerungsaufgaben vorbereitet.
Auf deiner aktuellen Automatikstufe steuern sie noch
keine Geräte.

[Automatikstufe ansehen]   [Vorbereitete Steuerung ansehen]
```

### Zustand: aus

```text
Klima-Automatik                         AUS

AutoFlower überwacht den Grow, steuert Temperatur,
Luftfeuchte und Licht aber nicht automatisch.

[Automatik einrichten]
```

### Zustand: blockiert

```text
Klima-Automatik kann noch nicht starten

Temperatur und Luftfeuchte können gemessen werden.
Für die automatische Steuerung fehlen noch:

• Abluft zuweisen                         [Gerät zuweisen]
• Sicherheitsgrenzen festlegen            [Jetzt festlegen]
```

Damit ist sofort klar, **welcher** Modus aktiv ist: nicht „irgendetwas“, sondern der
automatisch erzeugte Regelsatz dieses Grows.

## 4. Neue Reihenfolge der Statusseite

### 4.1 Zielwerte für heute

Diese Information steht oben, weil sie die Absicht der gesamten Seite erklärt.

Statt „Verwendung: geregelt/überwacht“ zeigt die Oberfläche konkrete Aussagen:

| Messgröße | Ziel für heute | Was AutoFlower damit macht |
|---|---|---|
| Temperatur | 25 °C, erlaubt 22–26 °C | Abluft und Heizung halten die Temperatur im Bereich |
| Luftfeuchte | 55 %, erlaubt 50–60 % | Abluft und Befeuchter halten die Luftfeuchte im Bereich |
| VPD | 1,2 kPa | Bestimmt zusammen mit der Temperatur das Feuchteziel |
| CO₂ | 800–1.200 ppm | Wird beobachtet; AutoFlower dosiert kein CO₂ |
| EC | 1,4–1,8 mS/cm | Wird beobachtet; AutoFlower dosiert keine Nährstoffe |

„Geregelt“ wird durch die tatsächliche Konsequenz ersetzt. Diese Aussage muss aus den
vorhandenen Geräten und erzeugten Regeln abgeleitet werden, nicht aus einer festen
Frontend-Liste.

### 4.2 Klima-Automatik

Danach folgt die oben beschriebene Zustandskachel mit genau einer Hauptaktion. Ein
erfolgreicher Zustand zeigt keine allgemeine Bereitschaftsprüfung.

### 4.3 Nur wenn Handlungsbedarf besteht: Einrichtung abschließen

„Ist alles bereit? – bereit, 3 Hinweise“ entfällt. Wenn alles für den Betrieb genügt,
gibt es keine zweite grüne Bestätigungskachel. Wenn etwas den Start verhindert, zeigt
die Seite die konkreten fehlenden Schritte mit direkter Aktion.

Optionale Fähigkeiten werden nur dann gezeigt, wenn ihre Auswirkung für den aktuellen
Grow relevant ist. Beispiel:

```text
AutoFlower kann hohe Luftfeuchte mit der Abluft senken.
Zu niedrige Luftfeuchte kann die Anlage derzeit nicht erhöhen,
weil kein Befeuchter zugewiesen ist.

Das ist für deinen aktuellen Zielbereich kein akutes Problem.
[Gerät zuweisen]  [So lassen]
```

Ein neutraler Hinweis braucht einen Abschluss. „So lassen“ bedeutet nicht nur ein
optisches Wegklicken: Damit die Entscheidung nach dem nächsten Laden erhalten bleibt,
benötigt die Umsetzung ein gespeichertes Akzeptanzmodell. Bis dieses Datenmodell
definiert ist, darf die Oberfläche keine dauerhafte Bestätigung vortäuschen.

### 4.4 Was AutoFlower gerade steuert

Die heutige technische Regeltabelle wird in verständliche Aufgaben gruppiert:

```text
Temperatur stabil halten
Abluft und Heizung · Ziel 25 °C · aktiv

Luftfeuchte im Zielbereich halten
Abluft und Befeuchter · Ziel 50–60 % · aktiv

Lichtplan einhalten
06:00–00:00 Uhr · aktiv
```

Ein Klick öffnet die Details mit Schwellen, Priorität, Quelle und technischem Namen.
Die Standardansicht zeigt weder `ai:device-id:feuchte` noch rohe Prioritätswerte.

## 5. Hinweise richtig zuordnen

Die aktuellen Hinweise stehen unter „Betriebsart“, obwohl sie verschiedene Dinge
bedeuten. Sie gehören an den Ort ihrer Konsequenz:

| Heutiger Hinweis | Bedeutung | Zukünftiger Ort und Text |
|---|---|---|
| „Blatttemperatur geschätzt: Luft minus 2 K“ | Rechenannahme für das VPD-Feuchteziel | Unter Zielwert Luftfeuchte/VPD, eingeklappt als „Wie wurde dieses Ziel berechnet?“ |
| „Ausschaltschwelle für Feuchte angehoben“ | Technische Korrektur gegen zu enges Schalten | Detail der betroffenen Steuerungsaufgabe; nur prominent, wenn die Abweichung fachlich relevant ist |
| „Ohne Zuluft, Kühlung, Entfeuchter …“ | Begrenzte Wirkrichtung der vorhandenen Hardware | Nur konkrete fehlende Gegenrichtung nennen, neutral und mit Bezug zum aktuellen Ziel |
| „3 Geräte ohne Aufgabe“ | Diese Geräte werden nicht verwendet | Gerätenamen, aktueller Typ und direkte Auswahl „Rolle zuweisen“ oder gespeichertes „nicht für Klima-Automatik verwenden“ |
| „Bewässerung bleibt in Ihrer Hand“ | Bewässerung ist nicht Teil dieses Modus | Nur zeigen, wenn eine Pumpe vorhanden oder der Benutzer in diesem Bereich Bewässerung erwarten kann |

Hinweise ohne Handlung und ohne Bedeutung für das Verständnis bleiben in einem
einklappbaren Abschnitt „Technische Details“ oder entfallen.

## 6. Umgang mit Geräten ohne Aufgabe

Die reine Anzahl reicht nicht. Für jedes Gerät werden Name, aktueller Typ und mögliche
Auswirkung gezeigt:

```text
Diese Geräte nutzt die Klima-Automatik nicht:

„Shelly links“ · Steckdose
AutoFlower weiß noch nicht, was dieses Gerät bewirkt.
[Als Heizung] [Als Befeuchter] [Andere Aufgabe] [Nicht verwenden]
```

Die Zuordnung verändert Steuerungsverhalten und darf deshalb nicht blind vorgeschlagen
werden. Eine automatische Analyse darf anhand vorhandener Historie erklären, welche
Wirkung beobachtet wurde, aber die Rolle nur nach ausdrücklicher Bestätigung ändern.

## 7. Regelnamen und technische Details

Interne Namen wie `ai:acabluft:feuchte` bleiben als stabile technische Kennung in der
Datenbank. Die Benutzeroberfläche erzeugt daraus einen Anzeigenamen:

| Intern | Anzeigename |
|---|---|
| `ai:acabluft:temperatur` | Abluft – Temperatur stabil halten |
| `ai:acabluft:feuchte` | Abluft – hohe Luftfeuchte senken |
| `ai:umluft:grundlast` | Umluft – gleichmäßig bewegen |
| `ai:licht:plan` | Licht – Phasenplan einhalten |

Geräte-ID, Regel-ID, Priorität und Rohdefinition bleiben in „Technische Details“ und
im fortgeschrittenen Regeleditor verfügbar.

## 8. Phasenvorlage gehört nicht in diesen Bereich

Beim Anwenden einer Phasenvorlage werden Phasen, Zielbereiche, Lichtpläne,
Werteverläufe und phasenabhängige Prioritäten in den Grow kopiert. Dabei werden
**keine Automationsregeln erzeugt** und keine Phase automatisch gestartet.

Erst wenn eine Phase läuft und die Klima-Automatik eingeschaltet oder neu aufgebaut
wird, entstehen daraus Regeln. Bei einem späteren Phasenwechsel baut eine bereits
eingeschaltete Klima-Automatik ihren Regelsatz automatisch neu.

Die Phasenvorlage gehört deshalb nach „Grow einrichten → Phasen und Ziele“. Die
Klima-Automatik darf dorthin verlinken, wenn Ziele fehlen, soll die Vorlage aber nicht
als eigenen Tab enthalten.

```mermaid
flowchart LR
    A[Phasenvorlage auswählen] --> B[Phasen, Ziele, Rampen und Lichtpläne kopieren]
    B --> C[Phase ausdrücklich starten]
    C --> D[Klima-Automatik einschalten oder neu aufbauen]
    D --> E[Regeln für die laufende Phase erzeugen]
```

## 9. Reihenfolge beim erstmaligen Einschalten

Der sichere und verständliche Benutzerweg ist:

1. Hardware, Rollen, Phase, Ziele und Sicherheitsgrenzen einrichten.
2. Die gewünschte Automatikstufe festlegen.
3. Danach die Klima-Automatik einschalten.
4. Die zusammengefassten Steuerungsaufgaben prüfen.

Technischer Grund: Beim Einschalten werden die Regeln sofort erzeugt und abhängig von
der **zu diesem Zeitpunkt** gesetzten Stufe aktiv oder deaktiviert gespeichert. Auf
Stufe 0–2 entstehen deaktivierte Regeln; ab Stufe 3 aktive Regeln.

Wird die Stufe erst später von 0–2 auf 3–5 erhöht, aktiviert der Stufenwechsel diese
bereits gespeicherten Regeln derzeit nicht automatisch. Dann ist ein Neuaufbau oder ein
Aus-/Einschalten des Modus nötig. Diese Lücke gehört zu WP-374 und muss in der UI bis
zur technischen Lösung ausdrücklich sichtbar sein.

Für Stufe 5 lautet der aktuelle zuverlässige Ablauf daher:

```text
Automatikstufe 5 festlegen → Klima-Automatik einschalten → erzeugte Aufgaben prüfen
```

## 10. Vorgeschlagene Seitenstruktur

Die drei heutigen Tabs werden ersetzt:

1. **Übersicht** – Ziele heute, Zustand, Handlungsbedarf, gesteuerte Aufgaben.
2. **Steuerungsaufgaben** – verständliche Gruppen mit aufklappbaren technischen Details.
3. **Erweitert** – Neuaufbau, Rohregeln, Synthesehinweise und Verlinkung zum Regeleditor.

„Phasenvorlage“ zieht in die Grow-Einrichtung um. Ein separater „Status“-Tab ist nicht
nötig; die Übersicht ist der Status.

