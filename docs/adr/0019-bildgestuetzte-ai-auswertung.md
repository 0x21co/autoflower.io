# ADR-0019 — Bilder werden ausgewertet wie Messwerte, nicht wie ein Chat-Anhang

**Datum:** 2026-08-29 · **Status:** akzeptiert · **Spec:** §26, §27, §55, §61, §62, §77

## Kontext

Spec §27 sieht Computer Vision als „spätere Ausbaustufe" vor und nennt dafür klassische
Bildverarbeitung: Pflanzenfläche, Wachstumsgeschwindigkeit, Farbveränderungen,
Canopy-Homogenität. Zum Zeitpunkt der Spec war das der einzige realistische Weg.

Inzwischen sind multimodale Modelle verfügbar, die ein Bild direkt beschreiben und mit
Kontext verknüpfen können. Der Benutzer will genau das: die Kamera nicht nur aufnehmen
lassen, sondern die Bilder **zusammen mit den Messwerten** auswerten und daraus Hinweise
bekommen — „wann muss ich giessen", „sieht das normal aus".

Der Anlass ist konkret. In einem typischen Setup (AC Infinity AI+ mit SANlight, siehe §77)
steuert bereits ein Hersteller-Controller Licht, Abluft und Umluft über proprietäre
Kabel. Zugriff auf diese Aktoren hat die Plattform nicht und bekommt sie auch nicht. Was
sie liefern kann, ist Wahrnehmung: Substratfeuchte, eine unabhängige Zweitmessung der
Luftwerte — und Bilder. **Bildauswertung ist damit kein Zusatz, sondern für einen grossen
Teil der Nutzer der Hauptnutzen.**

Die Frage dieses ADR ist nicht *ob*, sondern *wo* das Ergebnis landet.

**A — Bild als Anhang im Assistant-Dialog.** Der Nutzer lädt ein Bild hoch, das Modell
antwortet im Chat. Billig zu bauen. Das Ergebnis ist danach aber weg: nicht in der
Timeline, nicht im Report, nicht im Grow-Vergleich, nicht reproduzierbar. Eine Aussage über
den Grow, die nur im Gesprächsverlauf existiert, ist für §41 (Grow Report) und §42
(Vergleich) wertlos — und §56 verlangt, dass nichts stillschweigend passiert.

**B — Eigener Vision-Dienst neben der AI-Provider-Abstraktion.** Ein separater Pfad mit
eigenem Modell, eigener Konfiguration, eigener Fehlerbehandlung. Bricht ADR-0005: dann gibt
es zwei Orte, an denen ein Modell konfiguriert wird, und zwei Stellen, an denen ein
Anbieter-SDK importiert wird.

**C — Eine Bildbeobachtung ist eine persistierte Zeile wie ein Messwert.**

## Entscheidung

**C.**

### 1. Die Auswertung läuft über `AIProvider`, nicht daneben

Das Protokoll aus ADR-0005 bekommt eine bildfähige Methode. Kein zweiter Konfigurationsort,
kein Anbieter-SDK ausserhalb von `backend/ai/providers/`. Ein Provider, der keine Bilder
kann, meldet das über eine Fähigkeitsabfrage — die Funktion entfällt dann, wie Insights
ohne Provider entfallen. **Ohne konfigurierten Provider bleibt die Plattform voll
funktionsfähig**; Kamera, Bilder und Timelapse (WP-028) hängen nicht an AI.

Lokal ist die Referenz (§62): ein Vision-Modell unter Ollama. Das ist der Weg, auf dem
„Local First" auch für Bilder gilt.

> **Nachtrag 2026-09-04 (WP-155): dieser Absatz gilt nicht mehr.** Siehe „Nachtrag: die
> Bildauswertung ist Cloud-only" am Ende dieses Dokuments. Der Absatz bleibt stehen, weil
> eine geänderte Entscheidung ergänzt und nicht überschrieben wird — wer wissen will,
> warum es einmal anders war, soll es lesen können.

### 2. Das Ergebnis ist eine Beobachtung, keine Aktion

§27 sagt es bereits, und es bleibt so: eine Bildauswertung erzeugt **Beobachtungen**. Will
daraus eine Handlung werden, geht sie den Weg jeder anderen AI-Ausgabe — als
`Recommendation` (§55) mit Status `new`, die ein Mensch annimmt oder ablehnt, und danach
durch das `ActuationGateway` (ADR-0004). **Es gibt keinen Pfad vom Bild zur Hardware.**

Das ist bei Bildern wichtiger als bei Zahlen: ein Modell, das einen Lichtreflex für
Mehltau hält, würde sonst eine Anlage umsteuern.

### 3. Jede Beobachtung ist reproduzierbar oder sie zählt nicht

Gespeichert wird je Auswertung: das ausgewertete Bild (Fremdschlüssel), der Zeitpunkt, der
verwendete Provider **und die Modellkennung**, die **Version des Prompt-Templates**, der
Rohtext der Antwort und die strukturierten Felder daraus.

Der Grund ist §42. Ein Grow-Vergleich über drei Monate ist wertlos, wenn zwischendurch
still ein anderes Modell geantwortet hat und niemand es sehen kann. Prompt-Templates liegen
ohnehin versioniert im Repo (ADR-0005) — hier wird die Version mitgeschrieben.

### 4. Ausgewertet wird das Referenzbild, nicht jedes Intervallbild

Ein Grow erzeugt nach ADR-0009 rund 50 Bilder am Tag, über 90 Tage etwa 4.500. Jedes davon
an ein multimodales Modell zu geben, wäre bei einem Cloud-Anbieter teuer und bei einem
lokalen Modell auf Raspberry-Pi-Klasse schlicht nicht durchführbar.

Ausgewertet wird deshalb standardmässig **das tägliche Referenzbild** (§26) — ein Bild pro
Tag, immer zur selben Uhrzeit, damit die Reihe vergleichbar ist. Zusätzlich: manuell
ausgelöste Auswertung eines beliebigen Bildes. Alles Weitere ist Konfiguration, nicht
Vorgabe.

### 5. Bilder verlassen das Haus nur nach ausdrücklicher Freigabe

Ein Messwert ist eine Zahl. Ein Bild zeigt eine Wohnung, eine Anlage, einen Ertrag — es ist
die Datenkategorie dieses Projekts, deren Abfluss am wenigsten rückholbar ist.

Ein Cloud-Provider bekommt Bilder deshalb **nur**, wenn das ausdrücklich eingeschaltet ist
(eigener Schalter, nicht mit der allgemeinen Provider-Auswahl mitgeschaltet, Vorgabe
**aus**). Ein lokaler Provider ist davon nicht betroffen. Das Einschalten ist eine
auditierte Änderung (§56).

### 6. Bildauswertung hat eine eigene Kostenobergrenze

Analog zur S3-Obergrenze (ADR-0016) und aus demselben Grund: ein wiederkehrender
automatischer Vorgang, der Geld kostet, braucht eine Grenze, bevor er zum ersten Mal läuft
— nicht danach. Ohne gesetzte Obergrenze läuft die automatische Auswertung gegen einen
Cloud-Provider nicht an.

## Folgen

- §27 wird nicht ersetzt, sondern erweitert: klassische Bildmasse (Canopy-Fläche in
  Prozent) und Modellaussagen sind zwei Quellen derselben Beobachtungstabelle. Die
  klassische Messung ist die reproduzierbarere von beiden und bleibt vorgesehen.
- Ein Modellwechsel entwertet die Historie nicht, aber er macht sie **sichtbar
  uneinheitlich**. Das ist beabsichtigt: eine Kurve aus zwei Modellen darf nicht so
  aussehen wie eine aus einem.
- WP-028a/b (Bildablage, Kamera) sind harte Voraussetzung — ohne Bilder keine
  Bildauswertung. WP-034 (AI-Provider-Abstraktion) steht bereits.
- Der Report (§41) und der Vergleich (§42) bekommen eine neue Quelle und müssen wissen,
  dass deren Zeilen ein Modell nennen. Ein Bericht, der Modellaussagen wie Messwerte
  darstellt, wäre eine Genauigkeitsbehauptung, die niemand belegen kann.


## Nachtrag 2026-09-04 — die Bildauswertung ist Cloud-only (WP-155)

**Geändert wird Abschnitt 1: ein lokales Vision-Modell ist kein Referenzweg mehr, sondern
gar keiner.** `ai_vision_provider` bietet `ollama` nicht länger an.

**Der Grund steht im eigenen Prompt.** `ai/prompts.py` verlangt für Bilder ausdrücklich
Zurückhaltung: „Nenne nur, was du siehst — stelle keine Krankheitsdiagnose und rate keine
Ursache. Ein Reflex ist kein Befall." Genau darin sind kleine lokale Bildmodelle am
schwächsten. Sie beschreiben nicht, sie raten: braune Ränder werden zu „Nährstoffmangel",
ein Lichtreflex zu „Mehltau". Abschnitt 2 dieses Dokuments nennt diesen Fall bereits als
den gefährlichen — er ist eingetreten, nur eine Ebene früher als erwartet.

**Und es ist die einzige Fläche, die von selbst läuft.** Der Assistent wird gefragt; die
Bildauswertung läuft bis zu `ai_vision_daily_limit` mal am Tag ohne Zutun. Ein Bildmodell
braucht dabei erheblich mehr Rechenzeit als ein Textmodell — auf einem Hub, der daneben
einen Regelkreis bedient, ist das die teuerste Fläche überhaupt.

**Eine Option, von der die Dokumentation abrät, wird trotzdem gewählt.** Deshalb ist sie
entfernt und nicht mit einer Warnung versehen worden.

**Was unverändert bleibt:** `ai_vision_cloud_allowed` behält seine Bedeutung. Die
ausdrückliche Freigabe, Bilder aus dem Haus zu geben, ist weiterhin eine eigene
Entscheidung und nicht an die Anbieterwahl für Text gekoppelt (Abschnitt 5). Wer sie nicht
gibt, hat keine Bildauswertung — und das ist ein gültiger Betriebszustand, kein Fehler.

**Was „Local First" hier heisst.** Die Kernfunktion war nie von der Bildauswertung
abhängig: Kamera, Bildablage und Timelapse laufen ohne sie, und §2 bleibt gewahrt. Was
entfällt, ist eine Deutung — nicht eine Funktion der Anlage.
