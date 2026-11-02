# AutoFlower — Konzept: Erklärbarkeit vor Daten

> **Status:** Dachkonzept. Die Rückfragen vom 16. September 2026 bestätigen die
> Grundrichtung und konkretisieren sie in zwei Detailkonzepten:
> [Klima-Automatik](REGELBETRIEB_UX_KONZEPT.md) und
> [Erfahrung](ERFAHRUNG_UX_KONZEPT.md). Bei abweichenden Details gelten die jüngeren
> Detailkonzepte.
> **Verhältnis zu anderen Docs:** `UX_VISION.md` ist die kanonische Ziel-UX (Englisch,
> Prinzipien). Dieses Dokument übersetzt diese Prinzipien konkret auf drei Bereiche,
> die der Benutzer am 2026-09-15 als verwirrend gemeldet hat: den Regel-Assistenten
> (`/ai-modus`), „Erfahrung" (`/digital-twin`) und den Automatisierungs-Wizard
> (`/automations`). Bei Konflikt gewinnt `UX_VISION.md`; dieses Dokument darf nicht
> widersprechen, nur konkretisieren.

## 0. Der Auslöser

Der Benutzer hat drei Bereiche durchgeklickt und dabei ein wiederkehrendes Muster
gemeldet — sinngemäß zusammengefasst:

- Ich weiss vorher nicht, was ein Knopf tut. Ich weiss nachher nicht, ob es
  funktioniert hat. Ich weiss nicht, was bei mehrfachem Klicken passiert.
- Ich sehe Zahlen und Fachbegriffe (Unsicherheit, Modellgewicht, Wirkung bei +10 %,
  „wird von N Regeln gesteuert"), ohne dass mir klar ist, was sie für mich bedeuten.
- Hinweistexte klingen wie ein Mangel oder eine Kaufaufforderung
  („Ohne Zuluftkühlung/Entfeuchter kann der Modus …"), obwohl das System normal
  läuft — das macht unsicher statt zu helfen.
- Eine Information hilft nur, wenn sie eine der drei Fragen beantwortet: **Muss ich
  etwas tun? Ist alles normal — und warum vertraue ich dem? Was hat die Anlage
  gerade gemacht/gelernt, und warum?** Alles andere ist Kandidat zum Weglassen.

Das ist kein Einzelfall auf drei Seiten, sondern ein fehlender Wiederholungs-Check
im bisherigen Feature-Prozess: neue Bilder/Zahlen wurden gebaut, aber nie an der
Frage „hilft das dem Benutzer gerade jetzt" geprüft. `UX_VISION.md` §16/§26/§28/§34
sagt das bereits — es wurde für diese drei Bereiche nur nicht konsequent umgesetzt.

## 1. Der Test für jede Seite / jeden Knopf (ab jetzt verbindlich)

Vor dem Bau eines neuen UI-Elements — und beim Review der drei genannten Bereiche —
müssen folgende Fragen mit „ja" beantwortet werden können. Wenn nicht: Text/Bild
ändern oder weglassen, nicht implementieren und hoffen.

1. **Vorher:** Steht in einfachen Worten *neben* dem Knopf (nicht nur beim Hover),
   was beim Klick passiert?
2. **Nachher:** Sieht der Benutzer sichtbar (nicht nur durch stilles Neuladen), ob
   es funktioniert hat und was das Ergebnis war?
3. **Wiederholbarkeit:** Ist klar — oder technisch erzwungen —, was bei 2×/3×
   Klicken passiert? Ungewolltes Duplizieren ist ein Bug, keine UX-Frage, und muss
   technisch verhindert werden, nicht nur erklärt.
4. **Nutzen:** Beantwortet diese Zahl/dieser Text eine der drei Fragen aus Abschnitt
   0? Wenn nicht: raus oder hinter „Details" verstecken (`UX_VISION.md` §31, §23
   Progressive Disclosure).
5. **Ton:** Trennt der Text klar zwischen „echtes Problem" (rot, handlungsauffordernd)
   und „reine Fähigkeitsgrenze, kein Fehler" (neutral, informativ)? Kein Text darf
   Kaufdruck oder unbegründete Unsicherheit erzeugen, wenn das System normal läuft.
6. **Sprache:** Kein Fachbegriff ohne Übersetzung in Alltagssprache
   (`UX_VISION.md` §26, §28). Dieselbe Größe heißt app-weit überall gleich;
   verschiedene Größen dürfen umgekehrt nicht durch ähnlich klingende Prozentanzeigen
   gleichgesetzt werden. „Modellgewicht“ und „Sicherheit der Einschätzung“ sind dafür
   das aktuelle Negativbeispiel.

## 2. Regel-Assistent (`/ai-modus`)

**Ist-Zustand (Code, `frontend/app/ai-modus/page.tsx`, `backend/automation/ai_mode.py`):**

- Der Ein/Aus-Schalter ist real: „an" baut einen synthetisierten Regelsatz und
  speichert ihn, „aus" löscht ihn wieder — Geräte fahren dabei aber **nicht**
  zurück, das steht bisher nur im Code-Kommentar, nicht im UI.
- „Regeln neu erstellen" ruft serverseitig verlässlich `enable()` erneut auf: löscht
  den alten synthetisierten Satz und baut ihn neu — **mehrfaches Klicken ist bereits
  sicher (idempotent)**, das UI sagt das aber nirgends, der Benutzer muss es sich
  erst denken oder ausprobieren.
- Rückmeldung nach dem Klick ist nur ein Text irgendwo auf der Seite
  (z. B. „3 Regeln, aktiv"), nicht am Knopf selbst — leicht zu übersehen, fühlt sich
  an wie „irgendwas ist wohl passiert".
- Warnhinweise wie „Ohne Zuluftkühlung kann der Modus nur in eine Richtung
  gegensteuern" sind technisch korrekt, lesen sich aber wie ein Mangel/Fehler. Sie
  sind aber nur eine Fähigkeitsgrenze der aktuellen Hardware-Ausstattung — kein
  Fehler, keine Handlungsaufforderung.
- „Ist alles bereit?" zeigt „bereit, N Hinweise" — genau diese Formulierung hat beim
  Benutzer den Eindruck „ich muss noch was kaufen/einrichten" ausgelöst, obwohl das
  System normal funktioniert.
- Der separate Automatisierungs-Wizard (`/automations`, anderer Code-Pfad als
  `/ai-modus`) hat einen **echten Bug**: „N Regel(n) anlegen" legt bei jedem Klick
  neue `Automation`-Zeilen an, ohne Duplikate zu verhindern. Drei Klicks = drei
  identische Regelsätze. Das ist kein Formulierungsproblem, sondern eine fehlende
  Idempotenz-Sicherung im Backend (`POST /automation-wizard/{grow_id}/apply`).
- „Gerät X wird von N Regeln gesteuert (…)" ist der wahrscheinliche Ursprung des vom
  Benutzer nicht verstandenen „in Verwendung geregelt" — technisch richtig, aber ohne
  Übersetzung, was das für den Benutzer bedeutet (Risiko: Regeln überschreiben sich).

**Zielbild:** Das vollständige Seitenkonzept, die empfohlene neue Begrifflichkeit,
Beispieltexte, Behandlung der Hinweise und die Trennung von Phasenvorlage und
Regelbetrieb stehen in [REGELBETRIEB_UX_KONZEPT.md](REGELBETRIEB_UX_KONZEPT.md).

- Knopf und Ergebnis gehören visuell zusammen: Klick → Knopf zeigt Ladezustand →
  Ergebnis direkt am/unter dem Knopf, nicht nur irgendwo auf der Seite.
- Der Text am Knopf sagt selbst, dass er sicher wiederholbar ist, wenn das zutrifft
  („Baut deine Regeln neu auf — kannst du jederzeit wiederholen, ersetzt die alten").
- Fähigkeitsgrenzen (kein Gerät für X) werden **visuell neutral** dargestellt
  (Info-Farbe, kein Rot/Warnsymbol), echte Probleme (Sicherheitsgrenze verletzt,
  Gerät offline) bleiben rot.
- „Ist alles bereit?" wird zu einer neutralen Zustandsaussage ohne Kauf-Unterton,
  z. B. „Der Regel-Assistent läuft mit den Geräten, die du hast." statt „bereit,
  N Hinweise".
- **Bug-Fix (kein Text-Thema):** `automation-wizard/apply` braucht eine
  Idempotenz-/Dedupe-Sicherung (z. B. Knopf nach erstem Klick sperren, oder
  serverseitig prüfen, ob dieselbe vorgeschlagene Regel schon existiert), bevor an
  der Formulierung weitergearbeitet wird.
- „wird von N Regeln gesteuert" wird in eine Konsequenz übersetzt: „Zwei Regeln
  wollen dasselbe Gerät steuern — das kann zu Pendeln führen. Nur eine sollte aktiv
  sein." statt der reinen Zählung.
- Prüfen, ob `/ai-modus` und `/automations` aus Benutzersicht überhaupt zwei
  getrennte Bereiche sein müssen (`UX_VISION.md` §15 gruppiert „geführte
  Automatisierung", „erweiterte Regeln" und „KI-Regelbetrieb" bereits unter einem
  gemeinsamen „Automation"-Dach in „Mehr") — die aktuelle Aufteilung in zwei
  Seiten mit ähnlicher, aber nicht identischer Funktion trägt selbst zur Verwirrung
  bei.

## 3. Erfahrung / gelernte Wirkungen (`/digital-twin`)

**Ist-Zustand (Code, `frontend/app/digital-twin/page.tsx`, `backend/ai/digital_twin.py`):**

- „Jetzt neu lernen" hat kein sichtbares Vorher/Nachher: Klick → Button-Text ändert
  sich kurz auf „Lerne aus dem Protokoll …" → bei Erfolg passiert optisch nichts
  Erkennbares (nur ein stiller Refresh der Tabelle), bei Fehler eine Fehlermeldung.
  Der Benutzer kann nicht sehen, ob sich etwas geändert hat oder nicht.
- Der „Umgebung"-Tab zeigt aktuelle Sensorwerte ohne jede Erklärung, wozu diese
  Information hier (zusätzlich zu den Messwert-Kacheln auf der Übersicht) dient —
  faktisch eine Dopplung ohne eigenen Mehrwert an dieser Stelle.
- Die Tabelle „Gelernte Wirkungen" zeigt Spalten wie „Wirkung bei +10 %",
  „Unsicherheit", „Modellgewicht" — reine Fachsprache, für die es laut Rückmeldung
  keine Übersetzung gibt. Das zugrunde liegende „Modellgewicht" ist exakt dieselbe
  Zahl, die auf `/insights` „Sicherheit der Einschätzung" heisst — zwei Namen für
  eine Sache.
- Das angezeigte „Modellgewicht“ ist eine eigene Kennzahl aus Stichprobenzahl und
  relativer Unsicherheit. Es ist weder eine Erfolgswahrscheinlichkeit noch dieselbe
  Berechnung wie die Konfidenz eines Insights. Dass beides als Prozentzahl erscheint,
  erzeugt eine falsche Gleichsetzung.
- `UX_VISION.md` §28 sagt bereits explizit: *„Do not expose raw confidence numbers
  by default unless they genuinely help. Prefer human interpretation."* — genau das
  fehlt hier komplett, die Seite zeigt ausschliesslich Rohzahlen.

**Zielbild:** Zweck jedes heutigen Reiters, vorgeschlagene Klartextdarstellung und
die im Code festgestellte Grenze der derzeit nicht angeschlossenen adaptiven Regelung
stehen in [ERFAHRUNG_UX_KONZEPT.md](ERFAHRUNG_UX_KONZEPT.md).

- „Jetzt neu lernen" bekommt ein sichtbares Ergebnis direkt am Knopf: z. B. „3 neue
  Erkenntnisse gefunden" oder „Nichts Neues — dein Grow verhält sich wie erwartet"
  statt stillem Refresh.
- Der „Umgebung"-Tab wird entweder entfernt (Redundanz zur Übersicht) oder bekommt
  einen eigenen Zweck, der sich von der Übersicht unterscheidet (z. B. explizit als
  „das sieht die Lernfunktion gerade als Eingabe" gerahmt) — sonst raus.
- „Gelernte Wirkungen" wird nach `UX_VISION.md` §28 in Satzform übersetzt statt als
  Zahlenspalten, z. B.: *„Mehr Abluft senkt die Temperatur leicht. Dafür haben wir
  ausreichend Daten."* statt „Wirkung: −0.3 °C/10%, Unsicherheit: ±0.1,
  Modellgewicht: 62 %". Die Rohzahlen können optional hinter „Details" bleiben
  (Progressive Disclosure, §23), nicht als Standardansicht.
- „Modellgewicht" (`/digital-twin`) und „Sicherheit der Einschätzung"
  (`/insights`) nicht wie dieselbe Größe behandeln. Beide verdichten zwar eine
  Datengrundlage, haben aber unterschiedliche Berechnungen und Bedeutungen. Die
  Erfahrung braucht eigene verständliche Qualitätsstufen; siehe Detailkonzept.
- Grundfrage vor der Detailarbeit: Ist diese ganze Seite für die normale
  Zielgruppe gedacht, oder ist es ein Fortgeschrittenen-/Diagnose-Werkzeug? Laut
  `UX_VISION.md` §15/§33 ist „gelernte Wirkungen/Digital Twin" explizit als
  fortgeschrittenes Automatisierungs-Feature (P2) eingeordnet — dann darf die Seite
  auch bewusst kompakter und optionaler sein, statt für jeden Benutzer gleich
  prominent Fachdaten zu zeigen.

## 4. Alarme — „als gesehen markieren"

Guter Befund vorab: Dieser konkrete Punkt ist bereits gelöst. Der Knopf „Als
gesehen markieren" (inkl. der runden Form, die der Benutzer als hässlich empfand)
existiert seit WP-372 nicht mehr — das Feld `acknowledged_at` hatte ohnehin keine
Auswirkung auf irgendetwas und wurde komplett entfernt (Backend, Frontend, DB-Spalte).
Die Rückmeldung zu diesem Punkt bezog sich auf den Stand *vor* WP-372.

Das Prinzip bleibt trotzdem wichtig für die Zukunft: **kein UI-Element ohne erklärte,
tatsächliche Wirkung einbauen** — das war exakt der Fehler, der zum
„Als gesehen markieren"-Knopf geführt hat, und der Test aus Abschnitt 1 hätte ihn
verhindert.

## 5. Vorgeschlagenes Vorgehen

Dieses Dokument ist ein Konzept, keine Umsetzung. Bevor etwas gebaut wird:

1. Pro Bereich ein eigenes Arbeitspaket (Feature-Prozess aus
   `CLAUDE.md` §3a: Anforderungen → Texte/Verhalten konkret entwerfen → Umsetzung):
   - **WP-376 — Klima-Automatik: verständlicher Status und Handlungsführung.**
     Enthält die Informationsarchitektur aus dem Detailkonzept sowie die serverseitige
     Idempotenz von `automation-wizard/apply`; die Beschriftung allein kann den dortigen
     Duplikatfehler nicht lösen.
   - **WP-377 — Erfahrung/gelernte Wirkungen: Klartext, korrekte Wirkung und
     nachvollziehbarer Lernstatus.** Abschnitt 3 und das Detailkonzept.
   - Kein eigenes WP für Alarme nötig (bereits durch WP-372 erledigt).
2. Der Test aus Abschnitt 1 wird ab jetzt Teil der Definition-of-Done-Prüfung für
   jedes neue UI-Element mit einer Aktion (Knopf, Schalter) oder einer angezeigten
   Kennzahl — nicht nur für diese drei Bereiche.
