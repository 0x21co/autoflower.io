## 2026-12-06 (44) — Englische Dokumentation unter `docs/en/`

- Neuer Ordner `docs/en/` mit handgemachter englischer Übersetzung der Kerndoku, gleiche Struktur und Dateinamen wie das Deutsche.
  Übersetzt: README, CONTRIBUTING, THIRD_PARTY, FEATURES, ARCHITECTURE, MQTT, CLOUD, SPEC, BETRIEB sowie das komplette Benutzerhandbuch und alle ADRs 0001–0039 (`docs/en/adr/`) sowie `docs/product/*` (`docs/en/product/`) und `docs/design/*` (`docs/en/design/`, nur Markdown; HTML-Mockups bleiben deutsch) sowie ANALYSE_UND_DATENLEBENSZYKLUS, GROW-DELETION, PFLANZENINTELLIGENZ_PRODUKTKONZEPT, KI_VISION_HARDWAREPLAN und AGENTEN_KONZEPT sowie CAMERA_EDGE_NODE, VISION_EDGE_SENSOR_FUSION, GROW-COMPANION-QA, KLIMA_AUTOMATIK_EINFACH_ERKLAERT, SAATGUT_WISSENSBASIS, TELEGRAM-NACHRICHTEN, WP-245, WP-246, SECURITY und DEPLOY (die Wurzeldateien unter `docs/en/`). Der vereinbarte Umfang ist damit vollständig; Links und Anker wurden nicht automatisch geprüft, die Übersetzungen nicht gegengelesen.
  Das Haupt-`README.md` ist jetzt englisch (deutsche Fassung: `docs/README.de.md`). Der Rest steht in `docs/STATUS.md` und `README.md` (Repo-Root).
- Die Co-Authored-By-Zeilen von Claude wurden aus der gesamten Git-Historie entfernt (Force-Push auf `main`, alle Commit-Hashes
  haben sich geändert; die Hashes in STATUS und CHANGELOG sind angepasst) und `.claude/settings.json` schaltet sie künftig ab.

## 2026-11-07 (43) — Farbschema „Graphit“ und neue Kopfkacheln (WP-565)

- Neues Standard-Farbschema **Graphit** (neutrales Dunkel, Smaragd als einzige Akzentfarbe). Das bisherige Grün bleibt als
  **Nachtwald** wählbar; der Umschalter „Graphit / Nachtwald“ sitzt neben der Sprachwahl, die Wahl merkt sich der Browser.
- Ab 861 px steht die Navigation in einer oberen Leiste statt links; am Handy bleibt die Tab-Leiste unten.
- „Heute“: Die große Grow-Zeitleiste oben bleibt unverändert. (Fortschrittsring und Licht-Kachel mit Sonnenbogen waren kurz drin und
  wurden auf Wunsch am selben Tag wieder entfernt; Vorlage bleibt Variante F im Mock-up.)
- Entscheidung: `docs/adr/0039-farbschema-graphit-umschaltbar.md`. Vorlage: `docs/design/redesign-2026/varianten/F-graphit-ring-licht.html`.
- „Heute“ ist inhaltlich unverändert (auch das kurz eingebaute Tagesdiagramm wurde auf Wunsch wieder entfernt).
- Der Farbschema-Umschalter steht am Smartphone unter „Mehr“ neben der Sprachwahl.
- Drei fest eingetragene Grau-/Grüntöne in `heute-entwurf.css` folgen jetzt den Variablen. **Deployed** am 2026-11-07 (zuletzt `4939ec4`, nach Rücknahme von Kacheln und Tagesdiagramm), am Bildschirm nicht geprüft.

## 2026-11-05 (42) — Agent-Karten einzeln abrufbar

- Jede Karte aus `karten` ist ein eigener MCP-Prompt (`karte-1-1` …, 15 Stück, Titel wie „Geht's meinen Pflanzen gut?")
  und über `playbook_get` mit `name: "karten"` und `card: "1.1"` abrufbar (Grundsätze + diese Karte). Die Kennungen
  stehen im Schema des Werkzeugs, damit auch Clients ohne Prompts sie finden. Tests in `test_mcp_task_tools.py` (34 grün).
- Hinweis: ein bereits offener Chat kennt die neue Werkzeug-/Prompt-Liste nicht, dafür einen neuen Chat öffnen.
- Noch nicht deployt.

## 2026-11-05 (41) — Agent Baustein 1: Use-Case-Karten und Notizen als Playbooks

- Neue Playbooks `karten` (alle Karten: Beruhigung, Verstehen, Unsicherheit, Aufgaben mit Anlass, Rückblick, Notfall;
  Sprachmodus, phasenabhängige Vorschläge, Einstieg ohne leeres Fenster) und `notizen` (Notiz per Satz über
  `POST /api/v1/events` mit fester Typliste, Tagebuch durchsuchen), je Deutsch und Englisch. Abrufbar wie alle
  Playbooks als Prompt, Resource und `playbook_get`. Regeln um „Direkt ausführen" ergänzt.
- Geklärt: ohne `occurred_at` setzt der Server „jetzt". Typ-Liste steht im Playbook, keine API-Validierung.
- Notizen-Suche: der Agent durchsucht `grow_history` selbst (kein Suchindex). Baustein 2 bleibt zurückgestellt.
- Deployed 2026-11-05 (`d8d788c`).

## 2026-11-04 (40) — MCP: `api_write` nimmt `body` auch als JSON-Text

- Sprachclients reichen `body` (und `query`) als JSON-Text durch; die Anlage lehnte das mit „Input should be a valid
  dictionary" ab, Schreiben ging nur im Textchat. `api/mcp.py` entpackt Strings jetzt vor dem Weiterleiten
  (`_normalise_json_arguments`); das Audit Log sieht das entpackte Objekt. Test in `tests/test_mcp_tokens.py`.
- Noch nicht deployt.

## 2026-11-03 (39) — Agenten-Zusammenarbeit: Aufgaben-Werkzeuge, Playbooks, Vorschläge, OAuth (ADR-0038)

- Neue MCP-Werkzeuge: `grow_status`, `grow_report` (auf Wunsch als Markdown), `grow_history`, `grow_diagnose`,
  `setup_checklist`, `propose_change`, `playbook_get`. Jedes Ergebnis trägt zusätzlich strukturierte Daten.
- Playbooks auf Deutsch und Englisch (Regeln, Status, Verlauf, Diagnose, Einrichtung), ausgeliefert als MCP-Prompt,
  MCP-Resource und über `playbook_get`. Sie enthalten keine Zielwerte; die kommen aus den Phasen-Templates.
- Vorschlags-Warteschlange: ein Agent kann Sicherheitsgrenzen und Autonomie-Level **vorschlagen**; ein Admin gibt in
  der Oberfläche frei (Einstellungen → System → Vorschläge von Agenten). Migration `0083`.
- OAuth 2.1 mit PKCE für Connector-Dialog und ChatGPT (`/oauth/…`, `/.well-known/oauth-…`); die Anmeldung ist die der Oberfläche.
- `MOTHERPLANT_MCP_ENABLED` (Standard an). Agenten dürfen Geräte schalten (wie in der Oberfläche, hinter der Safety Policy).
- nginx-Vorlagen und die Host-Konfiguration von `seed.autoflower.io` reichen die neuen Pfade ans Backend.
- Fehler behoben: der Backup-Zeitplan sicherte alle fünf Minuten, weil ein `migration-…`-Ordner alphabetisch als
  „neuestes Backup" galt (siehe `core/backup.py`, `scheduled()`).

## 2026-11-03 (38) — MCP-Server und API-Tokens (ADR-0037, WP-550 bis WP-556)

- Neu: jede Instanz hat einen MCP-Server unter `/mcp`. Ein KI-Agent kann damit alles lesen und, mit
  einem Schreib-Token, ändern, was die Oberfläche kann — mit den Rechten des Token-Besitzers.
  Werkzeuge: `api_search`, `api_describe`, `api_read`, `api_write` (mit Pflichtgrund).
- Neu: persönliche API-Tokens (`afl_…`), nur als Hash gespeichert, mit Umfang (`read`/`write`) und Ablauf;
  anlegen und widerrufen unter Einstellungen → System → „Agenten-Zugang (MCP)". Migration `0082`.
- Für Agenten gesperrt, unabhängig von Rolle und Umfang: Sicherheitsgrenzen, Autonomie-Level (auch über
  AI-Modus und Betriebsart), Benutzer/Passwörter/Tokens, Backup-Wiederherstellung, Firmware und Erstflash.
- Änderungen durch Agenten stehen im Audit Log als Akteur `agent` (`mcp:<Token-Name>`) mit Begründung.
- nginx-Vorlagen (Cloud-Proxy, Host-Proxy, Hub) reichen `/mcp` direkt ans Backend.
- Doku: `BETRIEB.md` Abschnitt 14.
- Deployed 64f50aa auf die Live-Instanz (2026-11-03, `update.sh`, Migration `0082` läuft beim Start).

## 2026-11-03 (38) — ADR-0037: MCP-Server je Instanz

- Entscheidung dokumentiert (noch kein Code): ein MCP-Server je Instanz unter `/mcp`, Zugang über
  persönliche API-Tokens, Sicherheitsgrenzen und Autonomie-Level für Agenten gesperrt, MCP in jedem Plan.
  Arbeitspakete WP-550 bis WP-557 stehen im ADR.

## 2026-11-03 (37) — Tägliches Referenzbild auch für Edge-Kameras

- Die Referenzstunde einer Edge-Kamera (Raspberry Pi) wurde bisher nie ausgeführt: der Hub löst entfernte
  Kameras nicht aus, und der Node kannte die Stunde nicht. Jetzt fordert der Hub zur Referenzstunde (Ortszeit,
  einmal je Tag, nicht in der Nachtruhe) ein Bild an; der Node holt die Anforderung beim nächsten Abruf, und das
  Bild wird als Referenzbild abgelegt.
- Die Einrichtung einer Edge-Kamera (`/edge-cameras`) setzt eine eingestellte Referenzstunde nicht mehr zurück.

## 2026-11-02 (36) — Sensoren beim Grow-Wechsel übernehmen

- Neue Aktion „Sensoren und Geräte aus einem früheren Grow übernehmen" (`POST /grows/{id}/adopt`):
  Konfiguration, Kalibrierung, Node-Zuordnung und Zonen bleiben erhalten, nichts muss gelöscht und neu
  angelegt werden. Bisherige Messwerte bleiben beim alten Grow.
- MQTT-Telemetrie findet den Sensor auch, wenn der Node noch unter dem Grow-Segment des alten Grows sendet,
  sofern Quelle und Größe eindeutig sind (Zähler `grow_segment_fallback`).

## 2026-11-01 (35) — WP-547: Aufnahmetakt von Edge-Kameras live aus der Cloud

- Der Aufnahmetakt einer Edge-Kamera (z. B. Raspberry-Pi-Kamera) lässt sich jetzt über die
  gewohnte Kamera-Oberfläche ändern, ohne das Gerät neu einzurichten.

## 2026-10-10 (34) — Befeuchter nach VPD, Abluft nicht mehr nach Temperatur

- Der Luftbefeuchter schaltet bei zu hohem VPD ein und zwischen Ziel und Maximum wieder aus.
- Die Abluft regelt die Temperatur erst weit über dem Ziel (Kante 28 °C) und läuft sonst auf Grundlast; bei
  zu niedrigem VPD fährt sie hoch.

## 2026-10-10 (33) — Korrektur: Abluft folgt wieder der Temperatur

- Eine Feuchteregel der Abluft ohne echte Anhebung (Boost nicht über der Grundlast) hielt die Abluft auf der
  Grundlast und verdrängte die Temperaturregelung. Solche Regeln werden nicht mehr erzeugt.

## 2026-10-10 (32) — Abluft hoch bei zu niedrigem VPD

- Fällt der VPD unter die Untergrenze der Phase (zu feuchte Luft), fährt die Abluft auf Stufe 6 und hält
  sie, bis der VPD wieder 0,1 kPa darüber liegt — auch nachts. Einstellbar je Anlage (`vpd_boost_output`, 0 = aus).

## 2026-10-10 (31) — Abluft und Befeuchter wie beim AC-Infinity-Controller

- Abluft: Grundlast 30 % (Stufe 3), Obergrenze 80 % (Stufe 8), kein Hochfahren durch die Feuchteregel,
  weitere Temperaturtoleranz (1,0 K) — wie der Controller bei weitem Zielband.
- Luftbefeuchter: neu als Schalter mit fester Stufe (50 %) statt stufenlos nachgeregelt.
- Einstellungen je Anlage in `ai_mode_config`; wirksam nach KI-Modus aus/ein.

## 2026-10-10 (30) — Umzug auf den lokalen Server

- Die Anlage läuft jetzt auf dem lokalen Server (Standardinstallation, Docker-Compose mit TLS-Profil) statt
  auf dem Hetzner-Host `<cloud-host>`. Daten (Datenbank + 435 Bilder) stammen aus einem frischen Backup des
  alten Live-Systems, Adresse unverändert `https://seed.autoflower.io`.
- Der MQTT-Broker nutzt auf einer Einzelanlage jetzt das Let's-Encrypt-Zertifikat des Proxys
  (`MQTT_TLS_DIR`), damit Sensor-Knoten mit öffentlichem Zertifikat weiter verbinden. Die Kamera-Live-Ansicht
  läuft im Container-Proxy direkt über das Backend.

## 2026-10-03 (29) — Neuer Name: AutoFlower

- Das Produkt heißt jetzt **AutoFlower** (vorher MotherPlant). In der Seitenleiste oben links
  steht „AutoFlower.io", überall sonst „AutoFlower" (Oberfläche, Texte, Doku, Manifest, Tab-Titel).
- Technische Namen bleiben bewusst unverändert, damit laufende Anlagen nicht brechen:
  `MOTHERPLANT_*`-Umgebungsvariablen, Docker-Projekt/Volumes/DB-Name, Pfade und systemd-Units,
  Python-Paketnamen `motherplant_*`, Browser-Speicherschlüssel `motherplant.*`.

## 2026-10-03 (28) — Alte Adresse abgeschaltet

- `seed.motherplant.io` ist auf Wunsch komplett stillgelegt (keine Weiterleitung mehr). Nur
  noch `https://seed.autoflower.io` ist erreichbar. Sensor-Knoten, die noch die alte Adresse
  gespeichert haben, müssen umgestellt werden.

## 2026-10-03 (27) — Neue Adresse: seed.autoflower.io

- Die Anlage ist jetzt unter `https://seed.autoflower.io` erreichbar. Die alte Adresse
  (`seed.motherplant.io`) leitete zunächst automatisch weiter, ist inzwischen aber abgeschaltet
  (siehe Eintrag oben).

## 2026-10-03 (26) — Blüte-Klimawerte korrigiert, Feuchte-Grenze 70 %

- Die Blüte-Zielwerte widersprachen sich, dadurch wäre das Temperaturband im VPD-Modus auf 22,0–22,1 °C geschrumpft. Neu: Temperatur 22–28 °C (Ziel 26), Feuchte 45–60 % (Ziel 55), VPD 1,2–1,6 kPa (Ziel 1,4). Spätblüte 14 und Trocknung 10 Tage, harte Feuchtegrenze 70 % statt 80 %, Bodenheizung schaltet bei 21/23 °C. Der Regelsatz wirkt nach KI-Modus aus/ein. Verwaiste i18n-Einträge entfernt.

## 2026-10-03 (25) — Luftbefeuchter: Mindestschaltzeit auch in Stufen

- Ein Luftbefeuchter im Prozent-Modus (z. B. an einem AC-Infinity-Port) darf nicht mehr im Minutentakt zwischen aus und Stufe 1 wechseln: neue und vorhandene Befeuchter bekommen 600 s Mindestschaltzeit, wenn keine eingestellt ist.

## 2026-10-03 (24) — Abluft: kein Dauer-Anschlag mehr, wenn mehr Leistung nichts bringt

- Ist das Zelt wärmer, als die Abluft beheben kann, hält der Temperaturregler die Abluft nach einer halben Stunde ohne Besserung bei 50 % statt bei 80 % oder mehr (im Aktionsprotokoll begründet). Wirkt nach dem nächsten Neuaufbau des Regelsatzes.

## 2026-10-03 (23) — AC Infinity: tatsächlich laufende Stufe

- Die Oberfläche zeigt bei AC-Infinity-Ports jetzt die Stufe, die der Controller wirklich fährt (alle 30 s abgefragt), nicht nur den zuletzt von AutoFlower gesetzten Wert. Läuft der Controller selbst (z. B. im AC-Infinity-KI-Modus), steht das im Gerätestatus.

## 2026-10-01 (22) — Phasen-Editor und Navigation

- Phasen werden wie Geräte bearbeitet: Liste links, Einstellungen (Grundlagen, Zielwerte, Licht) rechts, alle Änderungen mit einem Klick speichern.
- Navigation: Überblick, Verlauf, Kamera, Grow, Geräte, Mehr.

## 2026-10-01 (21) — Phasen bearbeiten

- Im Reiter „Aktuelle Phase“ lassen sich Name, geplante Tage und Startzeitpunkt jeder Phase ändern.

## 2026-09-30 (20) — Navigation am Handy unten

- Am Smartphone steht die Hauptnavigation als Tab-Leiste am unteren Bildrand; oben bleiben Suche und Sprachwahl.

## 2026-09-29 (19) — Entwurf für ein neues Erscheinungsbild

- WP-527: Neue Farbwelt „Nachtwald“ und Schriften Fraunces/Instrument Sans (Redesign 2026).
- Ein klickbarer Entwurf für eine überarbeitete Oberfläche liegt unter `docs/design/redesign-2026/`. Die Anwendung selbst ist unverändert.

## 2026-09-29 (18) — Schaltvorgang: Zustand und Protokoll gemeinsam gespeichert

- Beim Schalten eines Geräts werden Gerätezustand und Audit-Eintrag in einer gemeinsamen Datenbanktransaktion gespeichert. Ein Abbruch dazwischen hinterlässt keinen Protokolleintrag mit veraltetem Zustand mehr.

## 2026-09-29 (17) — Kamera direkt erreichbar; Backup-Fehler behoben

- Kamera ist ein eigener Punkt in der Hauptnavigation. Die Grow-Seitenüberschrift verwendet dieselbe Schrift wie die anderen Seitentitel.
- Alte Einträge der entfernten Nachtfeuchte-Funktion blockieren neue Backups nicht mehr. Unerwartete Fehler werden verständlich angezeigt; technische Details bleiben im Serverprotokoll.

## 2026-09-28 (16) — VPD im Klimaüberblick bewertet

- Der Klimaüberblick bewertet VPD aus aktuellen Temperatur- und Feuchtewerten am selben Messort. Fehlt einer der Werte, erklärt die Ansicht die Ursache, statt einen VPD-Sensor zu verlangen.
- „Temperatur und Feuchte prüfen“ führt direkt zu „Sensoren & Kameras“ des gewählten Grows.

## 2026-09-28 (15) — Einzelne Aufgabe öffnet direkt

- Benachrichtigungen und die einzelne Phasenkarte sind beim Öffnen der Seite bereits aufgeklappt.
- Die Sicherheitsgrenzen öffnen direkt, wenn daneben keine Geräteaufgaben zur Auswahl stehen. Seiten mit mehreren Karten behalten ihre Auswahl.

## 2026-09-28 (14) — Mehr Verlaufseinträge im festen Dashboard-Kasten

- Die Verlaufskarte auf dem Dashboard zeigt bis zu acht Ereignisse der letzten 24 Stunden. Weitere Einträge scrollen in der Karte; ihre Unterkante bleibt auf Höhe der Gerätekarte.
- „Gegossen eintragen“ ist aus dieser Karte entfernt. Der vollständige Verlauf bleibt erreichbar.

## 2026-09-28 (13) — Kürzerer Dashboard-Verlauf und eindeutige Navigation

- Das Dashboard zeigt die zwei jüngsten Ereignisse; die Verlaufskarte schließt unten mit der Gerätekarte ab und ihre Aktionslinks haben mehr Abstand.
- Grow öffnet direkt „Aktuelle Phase“. Der zusätzliche Überblicksreiter entfällt.
- „Mehr“ führt zu einzelnen Einstellungsaufgaben mit Rückweg. Die zusätzliche Reiterleiste innerhalb dieser Aufgaben entfällt; der Einrichtungsstatus steht direkt unter „Mehr“.

## 2026-09-28 (12) — Grow-Navigation und direkte Wege zu Klima, Geräten und Verlauf

- Grow ist ein Hauptpunkt mit eigenen Aufgaben für Phase, Ziele, Feuchteführung, Vorlagen und Messorte.
- Dashboard-Messwerte führen direkt zum passenden Klimadetail und dessen Sensor- oder Messortverlauf.
- Phasenvorlagen lassen sich vollständig bearbeiten und als neue Version speichern; das Anwenden zeigt zuvor eine Vorschau.
- Gerätegruppen zeigen Zustand und verfügbare Schaltaktionen; im Verlauf lässt sich `Gegossen` mit Datum, Messort und Gerät eintragen.

## 2026-09-28 (11) — Navigationsentwurf für Grow, Klima, Geräte und Verlauf

- Die sieben realen Benutzerwege sind mit Ist-Ablauf, Zielseite, Klicks und Kontextverlusten dokumentiert.
- Der Entwurf ordnet Klima und Phasen dem Grow zu und integriert Messzonen als Messorte in die Klimaeinrichtung. Die Oberfläche ist noch nicht umgesetzt.

## 2026-09-28 (10) — WP-517: Nachtfeuchte-Funktion entfernt

- Die Auswertung „Erwartete Nachtfeuchte" (Dashboard-Karte, Empfehlung „Abluft vor
  Lights-Off hochfahren") ist auf Wunsch komplett entfernt — Backend, Schnittstelle und
  Oberfläche.
- Alle anderen Empfehlungen, Insights und das allgemeine Prognoseband in den Charts sind
  davon nicht betroffen.

## 2026-09-28 (9) — WP-516: automatisch erzeugte Regeln jetzt bearbeitbar

- Automatisch erzeugte Regeln, die immer gelten statt auf einen Messwert zu warten
  (z. B. Abluft/Feuchte mit PID-Regler, Umluft-/Zuluft-Grundlast, Lichtplan) liessen
  sich bisher nicht bearbeiten — das Formular verlangte einen Schwellenwert, den es bei
  dieser Regelart gar nicht gibt.
- Jetzt lassen sich Name, Mindestpause, Priorität und je nach Regelart entweder der
  direkte Ausgang (z. B. die Umluft-Grundlast) oder die Ausgangsgrenzen (bei PID-Regeln)
  direkt anpassen, ohne falsche Pflichtfeld-Meldung.

## 2026-09-27 (8) — WP-515: USB-Stick jetzt auch für Kamerabilder nutzbar

- Der USB-Stick, der schon für Backups genutzt wird, lässt sich jetzt auch als
  Speicherort für Kamerabilder wählen — eine neue Auswahl auf der bestehenden
  Backup-Seite (Reiter "USB-Stick"), keine zweite Verwaltung.
- Wird der Stick knapp, warnt die Anlage über dieselben Kanäle wie jede andere Meldung
  (z. B. Telegram, unter Mehr → Benachrichtigungen).
- Steckt der gewählte Stick nicht, scheitert eine Aufnahme mit einer klaren Meldung
  statt das Bild stillschweigend woanders abzulegen.

## 2026-09-27 (7) — WP-514: "Grow verwalten" führt jetzt direkt zur vollständigen Übersicht

- "Mehr" → "Grow verwalten" landet nicht mehr auf einer Zwischenseite, sondern direkt bei
  Phasen, Zonen und Lichtplan — Name ändern, Zielbereiche und Grow abschließen/löschen
  stehen jetzt alle auf derselben Seite.
- Alte Adressen (die frühere "Grow verwalten"-Seite, "Zielbereiche") funktionieren
  weiterhin und leiten automatisch zur neuen Stelle um.

## 2026-09-27 (6) — WP-513: Timeline-Einträge lassen sich jetzt vollständig bearbeiten

- Beim Bearbeiten eines selbst eingetragenen Verlaufseintrags lassen sich jetzt auch die
  Art und der Zeitpunkt (Datum und Uhrzeit) ändern, nicht mehr nur Titel und Notiz.
- Automatisch entstandene Einträge (Regeln, Automatik, Geräteschaltungen) bleiben wie
  bisher nicht bearbeitbar — nur löschbar.

## 2026-09-27 (5) — WP-512: "Grow verwalten" wählt bei nur einem Grow automatisch aus

- Wer nur einen Grow hat, landet auf "Grow verwalten" jetzt direkt bei dessen Einstellungen
  — kein manuelles Auswählen aus einer Liste mit nur einem Eintrag mehr nötig.
- Mit mehreren Grows bleibt die Auswahl wie gewohnt manuell.

## 2026-09-27 (4) — WP-505: Neue Karte "Nachtfeuchte" auf dem Dashboard

- Wenn genug Nächte ausgewertet sind, zeigt das Dashboard jetzt, wie stark die
  Luftfeuchtigkeit nach dem Lichtausschalten typischerweise ansteigt — dieselbe
  Berechnung, die es im Hintergrund schon länger gab, jetzt sichtbar.
- Am Anfang eines Grows oder ohne Lichtplan erscheint einfach keine Karte, kein
  Fehlerzustand.

## 2026-09-27 (3) — WP-504: Drei Sicherheitslücken geschlossen

- Ein selbst angelegter Benachrichtigungskanal konnte bisher für Anfragen an interne
  Adressen missbraucht werden (SSRF) — geprüft und abgelehnt, bevor eine Verbindung
  entsteht.
- Zwei Endpunkte verlangten Admin-Rechte nicht, obwohl sie es sollten: das Mitlesen der
  seriellen Konsole beim Geräte-Einrichten (zeigte dabei ein Passwort und einen
  Signierschlüssel) und das Umschalten der Betriebsart (setzt dabei alle Grows auf
  „nur beobachten" zurück).
- Mehrere Formulare lehnen jetzt unbekannte Felder ab, statt sie stillschweigend zu
  ignorieren.
- Keine fachliche Funktion für normale Nutzung geändert — nur, wer zuvor unbeabsichtigt zu
  viele Rechte hatte, ist jetzt eingeschränkt.

## 2026-09-27 (2) — WP-503: Projektweiter Code-Review, kleine Aufräumarbeiten

- Toter Code entfernt: eine seit der Grow-Coach-Entfernung verwaiste Backend-Datei
  (`backend/ai/readiness.py`), eine Debug-Log-Ausgabe, die bei jedem Seitenwechsel in die
  Browser-Konsole schrieb.
- Veraltete Dokumentation korrigiert: `README.md` und die Entwicklerdoku beschrieben eine
  Mehrzieloptimierungs-Oberfläche (`/optimization`), die schon länger nicht mehr existiert.
- Kleine Performance-Verbesserung: das Verlaufsdiagramm berechnet die Schaltmarkierungen
  jetzt nicht mehr bei jeder Mausbewegung neu.
- Keine fachliche Funktion geändert. Ergebnis des Reviews inkl. sechs neuer, noch offener
  Arbeitspakete (u. a. zwei Sicherheitslücken, ein nicht-atomarer Schreibvorgang im
  Schaltpfad) in `docs/WORKPLAN.md` WP-504–WP-510.

## 2026-09-27 (1) — WP-501: Grow Coach entfernt

- Der Grow Coach (Menüpunkt „Grow Coach", `/coach`, Frage-Knöpfe an Warnungen/Regeln/
  Klima-Automatik) ist vollständig entfernt — Backend, Datenbanktabellen, Oberfläche und
  Dokumentation. Mit ihm geht die gesamte KI-Anbieterschicht (Ollama/OpenAI/Anthropic/
  Gemini-Auswahl in den Einstellungen), da sie ausschliesslich vom Coach genutzt wurde.
- Warnungen (`/alerts`), Automationen und die Regelprüfung funktionieren unverändert
  weiter — nur der Knopf zum Coach fällt jeweils weg.
- Bereits gesammelte Problemfälle, Änderungsvorschläge, gelerntes Anlagenwissen,
  Präventionsvorschläge und die Coach-Kostenauswertung sind beim nächsten Datenbank-Update
  unwiederbringlich gelöscht.

## 2026-09-26 (6) — WP-500, zweiter Nachtrag: Schwankungen bei „Bestätigungszyklen" behoben

- Wer „Bestätigungszyklen" (siehe Einträge 4/5) aktiv nutzt: der Regler konnte während
  des Wartens eine Abweichung aufsummieren, die beim Bestätigen mit einem viel zu
  grossen Ausschlag durchschlug — grössere Schwankungen als ohne diese Einstellung.
  Behoben.

## 2026-09-26 (5) — WP-500-Nachtrag: Fehler in „Bestätigungszyklen" behoben

- Wer „Bestätigungszyklen" (siehe Eintrag 4) bereits auf einen Wert grösser 0 gesetzt
  hatte: das Gerät konnte dauerhaft an seinem letzten Ausgang hängen bleiben, statt
  nach der eingestellten Anzahl Zyklen zu reagieren. Behoben — betrifft nur, wer diese
  neue Einstellung schon aktiv genutzt hat.

## 2026-09-26 (4) — WP-500: neue Einstellung „Bestätigungszyklen" für den Feuchteregler

- Neues Feld „Bestätigungszyklen" bei den Regler-Beiwerten (Feuchte). Für Geräte mit
  groben Schaltstufen (z. B. manche AC-Infinity-Controller in Zehner-Schritten), bei
  denen schon die kleinste Stufe die Feuchte übers Ziel hinausschiessen lassen kann und
  die Anlage dadurch alle 1–3 Minuten spürbar umschaltet. Vorgabe `0` (aus) — keine
  Änderung, solange niemand den Wert setzt.

## 2026-09-25 (3) — WP-496: Geräteaktionen-Reiter aus der Timeline entfernt

- Der Reiter „Geräteaktionen" in der Timeline ist weg — er hatte einen seltenen,
  nicht abschliessend geklärten Anzeigefehler ausgelöst (der „Eintrag
  hinzufügen"-Button vervielfachte sich). Dieselben Geräteaktionen bleiben weiterhin
  einsehbar, jetzt nur noch pro Gerät unter Geräte.
- Live-Verbindungen (WebSocket) teilen sich jetzt eine Verbindung je Grow statt einer
  je Ansicht — spart Serverlast, besonders bei mehreren gleichzeitig geöffneten
  Ansichten.

## 2026-09-25 (2) — WP-240c: NCIR/MLX90614-Punktsensor für Blatttemperatur

- Neuer Firmware-Treiber für den M5Stack-NCIR-Sensor (MLX90614) am I2C-Bus: liest die
  Blatttemperatur eines Pflanzenblatts kontaktlos und veröffentlicht sie unter dem
  eigenen Messschlüssel `leaf_temperature` (getrennt von der Luft-/Umgebungstemperatur
  von DHT22/SHT3x). Einschalten mit `sensor.ncir.enabled 1` (+ `.sda`/`.scl`).

## 2026-09-25 (1) — WP-496: Fehlerhafter Turbopack-Build behoben

- Der Produktivbau der Oberfläche verwendet jetzt Webpack statt Turbopack
  (`next build --webpack`). Turbopacks Produktivbau hatte auf der Live-Anlage dazu
  geführt, dass sich der „Eintrag hinzufügen"-Button in der Timeline mit der Zeit
  vervielfachte.

## 2026-09-24 (1) — WP-494: Schattenprotokoll für den Empfehlungs-Autopiloten

- Auf Autonomiestufe 1–3 zeigt die Anlage jetzt von selbst, was eine weiter gefasste
  Automatik (Stufe 4/5) mit den gerade offenen Empfehlungen getan hätte — als Eintrag
  in der Timeline und als kurzer Hinweis bei der Automatikstufe unter Einstellungen.
  Es wird nichts geschaltet und kein Empfehlungsstatus geändert; die Formulierung ist
  bewusst alltagssprachlich, ohne Fachbegriffe wie „Level" oder „Gerätebereich".

## 2026-09-23 (15) — WP-487: Deploy-Fehlalarm bei nginx-Kamera-Anlagen behoben

- `scripts/update.sh` und `scripts/install.sh` warten jetzt auf dem richtigen,
  tatsächlich veröffentlichten Backend-Port, auch wenn ein nginx-Kamera-Overlay
  (`scripts/instance.sh`) einen anderen Port als `BACKEND_PORT` erzwingt. Vorher
  meldete das Update auf solchen Anlagen nach 90 Sekunden fälschlich einen
  Fehlschlag, obwohl das Backend längst lief.

## 2026-09-23 (14) — WP-488: Autopilot-Nachjustierung von 60 auf 15 Minuten verkürzt

- Wenn der Autopilot (Autonomiestufe 4/5) einen Aktor kurzzeitig nachjustiert, sperrt er die
  normale Regelung jetzt nur noch 15 statt 60 Minuten dafür.

## 2026-09-23 (13) — PWA-Icon an das Markenzeichen der Oberfläche angeglichen (Nachtrag WP-486)

- Icon der Installations-Variante (Handy-Startbildschirm) zeigt jetzt denselben
  zweiblättrigen Sprössling wie oben links in der Oberfläche, statt eines schlichten Kreises.

## 2026-09-22 (12) — PWA-Grundlagen: Oberfläche auf dem Handy installierbar (WP-486)

- `manifest.json` und Icons neu, in `app/layout.tsx` verknüpft: "Zum Startbildschirm
  hinzufügen" öffnet die Oberfläche jetzt ohne Browser-Chrome, mit eigenem Icon
  (Akzentfarbe auf dunklem Grund, wie der Rest der Oberfläche).
- Bewusst kein Service Worker, kein Offline-Betrieb, keine Push-Benachrichtigungen —
  reine Installierbarkeit war der Auftrag.

## 2026-09-22 (11) — Live-Ansicht der Kamera: fehlender Deploy-Port nachgerüstet (WP-485)

- `install.sh`/`update.sh` und der Neustart-Dienst nach einem Reboot vergassen bislang den
  Port, den die Live-Ansicht der Kamera an einer Anlage hinter einem bestehenden Host-nginx
  braucht — die Live-Ansicht dürfte seit der Einrichtung dieser Anlage nie funktioniert haben,
  ohne dass es aufgefallen wäre (Fotos waren davon nicht betroffen). Jetzt automatisch dabei,
  sobald die Anlage dafür eingerichtet ist.

## 2026-09-22 (10) — PID-Regler: Root-Cause-Fix gegen dauerhaftes Hängenbleiben (WP-484)

- Ursache von WP-482 im Code behoben, nicht nur live konfiguriert: die Totzone eines
  stetigen Reglers (Temperatur, Feuchte) friert seinen internen Zustand nicht mehr ein.
  Vorher konnte ein Regler, der aus einer Sättigung (volle Leistung) direkt in die
  Totzone rutschte, für immer auf dem alten Ausgang hängen bleiben — beobachtet sowohl
  als Luftbefeuchter, der acht Stunden auf 0 % stand (WP-482), als auch als Abluft, die
  trotz erreichter Zieltemperatur auf 100 % hängen blieb.
- Der Verschleissschutz gegen unnötige Kleinstverstellungen sitzt jetzt an der
  tatsächlichen Schrittweite des Geräts statt an der Totzone der Messgrösse.
- Mit echten Messdaten beider Vorfälle geprüft (Backtest): der Fix behebt sie
  unabhängig von den WP-480/482-Konfigurationswerten.

## 2026-09-22 (9) — Feuchteregler-Stillstand behoben, Handbuch für PID-Einstellungen (WP-482)

- Live-Fehler gefunden und behoben: der Luftbefeuchter stand 8 Stunden auf 0 %, weil
  Toleranz und Totzone (WP-480) zusammen einen Ruhebereich bis 5 Punkte unter dem
  eigentlichen Feuchte-Ziel ergaben. Betraf nur diesen einen Grow mit eigener Einstellung
  (Live-Korrektur: `humidity_deadband` 2,0→0,5, `humidity_tolerance` unverändert bei 3,0).
- Neuer Handbuch-Abschnitt 12.2b: erklärt kp, ki, kd, Totzone und Toleranz ohne
  Vorwissen, mit Symptom→Ursache→Massnahme-Tabelle und diesem Vorfall als Beispiel.

## 2026-09-22 (8) — Feuchte-PID: weniger Takten am 10-%-Schritt-Befeuchter (WP-480)

- Vorgabewerte für den Feuchteregler dimmbarer Be-/Entfeuchter angehoben (Toleranz 1,0→3,0,
  Totzone 1,0→2,0), nach einem Backtest an echten Live-Daten: der bisherige Wert liess ein
  Gerät mit 10-%-Schritten im Minutentakt schalten, weil schon die kleinste Stufe die Feuchte
  übers Ziel schoss. Betrifft neue Grows bzw. Grows ohne eigene Einstellung unter „Regler-
  Beiwerte (PID)".
- Bestehende Grows mit eigener Einstellung sind davon nicht betroffen — dort trägt man die
  neuen Werte selbst über „Grow einrichten" ein.

## 2026-09-22 (7) — Simulationsmodus: mitrechnen, ohne zu schalten (WP-474b)

- Neuer Schalter „Simulationsmodus" unter „Grow einrichten": rechnet fortlaufend mit, was die
  Klima-Automatik gerade tun würde — unabhängig davon, ob sie eingeschaltet ist. Nützlich, wenn
  ein Referenzgerät (z. B. AC Infinity) die Anlage tatsächlich steuert und du vergleichen willst.
- Ergebnisse erscheinen in der Grow-Timeline, klar als „Simulation" markiert und im Konjunktiv
  formuliert („hätte … gestellt") — nicht mit einer echten Schaltung zu verwechseln.
- Läuft ab dem Einschalten vorwärts, holt keine alte Historie nach. Schaltet nichts: kein Zugriff
  auf Geräte, Safety Policy oder Treiber.
- Benutzerhandbuch erklärt den Modus und grenzt ihn vom bestehenden „Trockenlauf" ab.

## 2026-09-22 (6) — GUI für alle Regler-Beiwerte (PID), Temperatur und Feuchte (WP-479)

- Neue Karte „Regler-Beiwerte (PID)" unter „Grow einrichten": `kp`, `ki`, `kd`, Totzone und Toleranz für Temperatur und Feuchte sind
  jetzt über die Oberfläche einstellbar (`GET`/`PUT /ai-mode/{grow_id}/pid-tuning`), nicht mehr nur per direktem API-/DB-Zugriff.
  Ablehnung, wenn `kp`/`ki`/`kd` derselben Messgrösse alle drei auf `0` stünden — der Regler würde sonst nie etwas ändern.

## 2026-09-22 (5) — Neue Doku: Klima-Automatik einfach erklärt (WP-478)

- Neue Datei [`docs/KLIMA_AUTOMATIK_EINFACH_ERKLAERT.md`](KLIMA_AUTOMATIK_EINFACH_ERKLAERT.md): erklärt die gesamte automatische
  Klimaregelung ohne mathematischen oder Grow-technischen Hintergrund — Schalter- vs. Dimmer-Geräte, PID-Regler, Hysterese/Halten,
  Prioritäten, alle Sicherheitsbremsen (Mindestschaltzeit, Höchstlaufzeit, Blindflug-Sperre), Automatikstufen. Der verständliche
  Einstieg vor dem technischen Benutzerhandbuch.

## 2026-09-22 (4) — Feuchteregel: dimmbare Be-/Entfeuchter regeln jetzt stufenlos (PID) statt auf einen festen Ausschlag (WP-477)

- **Nachbesserung zu WP-476:** ein dimmbarer Be-/Entfeuchter (z. B. AC Infinity, Stufen 0–10) sprang nach WP-476 zwar nicht mehr auf
  100 %, aber immer noch fest auf 80 % — weiterhin nur ein Zwei-Zustands-Schalter mit Hysterese, kein echtes Dimmen. Jetzt regelt ein
  dimmbares Gerät stufenlos nach, genau wie die Temperatur (PID statt Hysterese+fixem Wert). Ein reines An/Aus-Gerät
  (`ControlMode.ON_OFF`, z. B. eine Steckdose) bleibt unverändert bei An/Aus.

## 2026-09-22 (3) — Feuchteregel: dimmbare Be-/Entfeuchter regeln jetzt in Prozent statt nur an/aus (WP-476)

- **Behoben:** ein dimmbarer Luftfeuchte-Aktor (z. B. AC-Infinity-Dimmer) sprang bei jeder Regelaktion auf 100 %, statt proportional
  zu regeln. Die Feuchteregel (`backend/automation/synthesis.py::_humidity_rules`) erzeugte für Be-/Entfeuchter immer `power=True`, unabhängig
  von `device.control_mode`. Dimmbare Geräte bekommen jetzt eine `output=`-Aktion (Vorgabe 80 %, `SynthesisConfig.humidity_actuator_output`),
  Relais (`ControlMode.ON_OFF`) bleiben unverändert bei `power=True`.

## 2026-09-22 (2) — Abluft fährt bei zu hoher Feuchte nicht mehr auf Anschlag (WP-475)

- Läuft die Feuchte über das Band der Phase, ging die Abluft bisher auf 90 % (bei einem
  Zehn-Stufen-Lüfter: Stufe 9). Jetzt auf 50 % — eine Stufe über der Grundlast statt fünf.
  Deutlich leiser und sparsamer, der Vorrang der Feuchte vor der Temperatur bleibt.
- **Wie oft** die Regel auslöst, ändert sich dadurch nicht — nur wie hoch sie dabei fährt.
- Wirkt erst, wenn der Regelsatz neu gebaut wird: Klima-Automatik einmal aus- und wieder
  einschalten (oder Phasenwechsel abwarten). Je Anlage weiter anhebbar.

## 2026-09-22 (1) — Regel-Backtest gegen echte Messwerte (WP-474a)

- Neu: der Klima-Regelsatz lässt sich gegen tatsächlich aufgezeichnete Temperatur-/Feuchtewerte
  nachrechnen (`backend/automation/backtest.py`) — für den Vergleich mit einem Referenzgerät
  (AC Infinity), ohne die Anlage dafür laufen zu lassen. Reine Rechnung, kein Schaltweg.
- Konkreter Befund an 48 h echten Live-Daten: die Temperaturregelung trifft die beobachtete
  AC-Infinity-Bandbreite (Stufe 4–5) bereits gut; die Feuchte-Rückfallregel der Abluft springt
  bei Feuchte übers Band dagegen hart auf Stufe 9 (90 %, 14 % der Zeit) — das erklärt das
  gemeldete „schnell wieder auf eine hohe Stufe". Tuning selbst noch offen (WP-474a/STATUS.md).
- Simulationsmodus mit Anzeige in der Grow-Timeline („Simulation" statt „Automatik") als
  WP-474b vorgemerkt, noch nicht gebaut.

## 2026-09-21 (7) — Energie & Kosten wieder sichtbar bei „nur beobachten" (WP-473)

- „Energie & Kosten" war im Menü verschwunden, wenn die Anlage auf „nur beobachten"
  (Monitoring ohne schaltbare Geräte) steht — jetzt immer sichtbar, unter „Dein Grow".

## 2026-09-21 (5) — Feuchte-Führung je Grow einstellbar (WP-471)

- Neue Einstellung unter „Grow einrichten" → „Feuchte-Führung": VPD (Standard, das Feuchteband
  wird aus dem VPD-Ziel bei der aktuellen Temperatur berechnet) oder Temperatur+Feuchte direkt
  (das eingetragene Feuchteband der Phase gilt unverändert, wie bei Referenzgeräten ohne
  VPD-Rückrechnung, z. B. AC Infinity). Wirkt sofort, wenn die Klima-Automatik läuft.
- `DEPLOY.md`/`scripts/deploy.sh` zeigten seit dem Produktivumzug noch auf die alte, inzwischen
  abgeschaltete Cloud-Instanz — korrigiert auf den tatsächlichen Live-Server.

## 2026-09-21 (6) — Eine befristete Geräte-Reservierung sperrt nur noch ihre eigene Messgrösse (WP-472)

- Eine kurzzeitig angenommene Empfehlung (z. B. „Abluft wegen hoher Feuchte kurzzeitig
  nachjustieren") reserviert das Gerät für die Dauer der Anpassung — bisher wurde dabei jede
  andere Regel auf demselben Gerät mitblockiert, auch eine fachlich unabhängige (z. B. die
  Temperaturregelung). Reservierungen sperren jetzt nur noch Regeln derselben Messgrösse.

## 2026-09-21 (4) — Grundlast für die Abluft (WP-469)

- Die Abluft-Temperaturregel hält jetzt eine Grundlast (Vorgabe 40 %, einstellbar über
  `SynthesisConfig.exhaust_base_output`), statt bei passender Temperatur auf 0 % zu fahren — sie
  tauscht auch dann Frischluft (CO₂) und führt Feuchte ab, wie bei der beobachteten AC-Infinity-
  Referenz. Gilt nur für die Abluft, nicht für Heizung/Klimagerät.
- Umgesetzt über `Constraints.min_output`, nicht über `PidConfig.minimum` — damit bleibt der
  Wächter aus WP-467/468 unverändert und meldet nicht fälschlich „Ziel unerreichbar", nur weil der
  Regler komfortabel unter der Grundlast regeln möchte.

## 2026-09-21 (3) — Auch Ein/Aus-Geräte melden sich, wenn sie nichts mehr ausrichten (WP-468)

- Läuft ein Ein/Aus-Gerät (Befeuchter, Heizung) zwei Stunden ununterbrochen, ohne seine
  Ausschaltschwelle zu erreichen, gibt es dieselbe Warnung wie bei einem stufenlosen Gerät.
  Der Befeuchter der Anlage lief so 15 Stunden durch — seine Ausschaltschwelle lag über dem,
  was gegen die laufende Abluft überhaupt erreichbar war.
- **Bewusst nicht gebaut:** eine Sperre „Befeuchter aus, wenn die Abluft läuft". Der Dauerlauf
  war grösstenteils richtig (die Feuchte lag im Zielband), und die eigentliche Ursache — die
  Abluft auf Volllast — ist mit WP-466 behoben.

## 2026-09-21 (2) — Warnung, wenn ein Gerät sein Ziel nicht erreichen kann (WP-467)

- Läuft ein stufenlos geregeltes Gerät eine halbe Stunde auf Volllast, ohne seinen Zielwert zu
  erreichen, gibt es jetzt eine Warnung (`target_unreachable`) statt gar nichts. Genau dieser
  Zustand blieb beim Vorfall aus WP-466 15 Stunden unbemerkt — es gibt in dem Fall auch keinen
  Protokolleintrag, weil sich nichts ändert.
- Der Grow Coach erklärt die Warnung: es ist die, bei der „mehr Leistung" die falsche Antwort ist.
- Abschaltbar bei den Sicherheitsgrenzen (`notify_target_unreachable`).

## 2026-09-21 (1) — Die Abluft läuft nicht mehr unnötig auf Anschlag (WP-466)

- Der Temperaturregler regelt jetzt auf ein **Toleranzband** um den Zielwert (Vorgabe 0,3 K) statt
  auf den Zielpunkt. Vorher lief die Abluft dauerhaft auf 100 %, sobald der Zielwert unter dem lag,
  was mit ihr überhaupt erreichbar ist — an der Anlage gemessen 15 Stunden am Stück, für 0,17 °C.
  Jetzt sucht sich der Regler von selbst den kleinsten Ausgang, der das Band hält (an derselben
  Anlage gerechnet: 43 % statt 100 %).
- Die Begründung einer Regelaktion nennt jetzt Zielwert **und** den Punkt, gegen den gerechnet wurde.
- **Wirkt erst nach Deploy und Regel-Neuaufbau** (KI-Modus aus/an oder Phasenwechsel), wie bei
  WP-433/445.

## 2026-09-20 (15) — Backup-Alarm (WP-465)

- Auf der Backup-Seite lässt sich einschalten, ob ein fehlgeschlagenes Backup alarmiert; der Alarm
  geht über dieselben Kanäle wie die übrigen Meldungen (Mehr → Benachrichtigungen) und löst sich
  beim nächsten gelungenen Backup auf.

## 2026-09-20 (14) — Tab-Titel zeigt die Adresse der Anlage (WP-464)

- Der Browser-Tab heisst jetzt wie die Adresse, unter der die Anlage geöffnet ist
  (z. B. `seed.motherplant.io`), statt immer „AutoFlower".

## 2026-09-20 (13) — Backup in der Oberfläche: Zeitplan, USB-Stick, Wiederherstellen (WP-463)

- Neue Seite **Mehr → System → Backup**: Zeitplan (täglich / wöchentlich / alle n Stunden / eigener
  Cron-Ausdruck), Ziel (interne Platte oder USB-Stick), wie viele Backups behalten werden, Fotos
  ja/nein (Vorgabe **nein** — vorher wurden Bilder immer mitgesichert).
- USB-Stick in der Oberfläche einrichten (FAT32, an jedem Rechner lesbar) und sicher entfernen —
  nur auf der lokalen Anlage, über den neuen Host-Dienst `scripts/usb_agent.py`.
- Backup in der Oberfläche einspielen: auf einer frischen lokalen oder Cloud-Anlage ist danach
  alles wieder da (Geräte, Regeln, Grows, Messwerte, Benutzer, Einstellungen); nur Nodes brauchen
  gegebenenfalls eine neue Zieladresse. `docs/BETRIEB.md` 7.4, 10.3, 10.4.
- **Fehler behoben:** bei eingeschalteter Verschlüsselung erkannte der Zeitplan keine
  vorhandenen Backups (sicherte alle 5 Minuten) und räumte nie auf.

## 2026-09-20 (12) — Datenbank-Backup zu Google Drive, Notfall-Runbook für Host-Ausfall (WP-462)

- Neues Skript `scripts/backup_gdrive.sh`: verschlüsseltes Datenbank-Backup ohne Bilder,
  automatisch zu einem konfigurierten Google-Drive-Ziel hochgeladen (`rclone`), alte Kopien dort
  aufgeräumt. Kein Instant-Switch auf eine Cloud-Instanz (ADR-0025 lehnt Spiegelbetrieb ab) —
  stattdessen ein dokumentiertes, manuelles Notfall-Runbook (`docs/BETRIEB.md` 10.3): Ersatzmaschine
  aufsetzen, Backup von Google Drive einspielen, Nodes umstellen.

## 2026-09-20 (11) — Dauerhaft blockierte Regeln lösen jetzt einen Alarm aus (WP-461)

- Eine Regel, deren Vorschlag seit mehreren Zyklen in Folge von der Safety Policy abgelehnt wird
  (z. B. durch das Autonomie-Level oder eine Sicherheitsgrenze), meldet sich jetzt als Alarm.
  Die dafür schon vorhandene, aber bisher wirkungslose Einstellung „blockierte Aktionen melden"
  funktioniert damit erstmals.

## 2026-09-20 (10) — Befeuchter blieb nach Neustart 10 Minuten gegen Ausschalten gesperrt (WP-460)

- Nach einem Neustart zählte die erste Abfrage des Gerätezustands als Schaltvorgang und startete
  die Schaltsperre. Dadurch konnte die Automatik einen laufenden Luftbefeuchter bei hoher
  Luftfeuchte 600 s lang nicht ausschalten. Nur noch eigene Schaltbefehle starten die Sperre.

## 2026-09-20 (9) — Stack kommt nach einem Reboot mit spätem WLAN von allein hoch (WP-459)

- Die systemd-Unit des lokalen Stacks wiederholt einen fehlgeschlagenen Start alle 15 s und gibt
  nicht mehr nach fünf Versuchen auf. Vorher blieb sie nach einem Boot, bei dem Docker vor dem
  WLAN startete, auf „failed", und die Anwendung war unten, bis jemand nachhalf.

## 2026-09-20 (8) — USB-Geräte im Produktivcontainer wieder erreichbar (WP-458)

- Der Erstflash über USB scheiterte im Produktivbetrieb nach jedem Neustart mit „Zugriff
  verweigert". Ursache: der Hub legt die Gerätedatei per `mknod` selbst an, was als Nicht-Root
  im Container ohne Capabilities nie gelingen kann, und `/dev` war dort nicht eingehängt.
  `- /dev:/dev` jetzt in `docker-compose.yml` **und** `docker-compose.prod.yml` (dort ersetzt
  `!override` die Liste). Reichweite unverändert durch `device_cgroup_rules` begrenzt.

## 2026-09-20 (7) — check.sh: doppelter pytest-Block entfernt, alle Kerne genutzt, Teilbereiche korrigiert (WP-457)

- `scripts/check.sh` hatte zwei fast identische pytest-Abschnitte; der wirksame nutzte nur die
  halbe Kernzahl. Jetzt ein Block mit allen Kernen (`CHECK_JOBS` überschreibt weiterhin). Neuer
  Bereich `check.sh infra` für die host-seitigen Konfigurationsabgleiche, die vorher unbedingt bei
  jedem Bereich mitliefen (auch bei `lint`/`types`). Reine Entwickler-Tooling-Änderung.

## 2026-09-20 (6) — Dauerhaft fehlschlagende Regeln lösen jetzt einen Alarm aus (WP-456b)

- Eine Regel, die seit mehreren Zyklen in Folge an derselben Ausnahme scheitert und darum nicht
  mehr auswertet, meldet sich als kritischer Alarm — vorher nur eine Log-Zeile.

## 2026-09-20 (5) — Regel-Logikprüfung erkennt Rollen/Geräte-Konflikte (WP-456a)

- Die Logikprüfung (`GET /automations/consistency-check`) und die Warnung beim Annehmen eines
  Regelvorschlags im Wizard melden jetzt auch, wenn eine Rollen-Regel (z. B. "Abluft") und eine
  direkt adressierte Regel dasselbe physische Gerät steuern — bisher nur für zwei Geräte-Regeln
  erkannt (WP-364).

## 2026-09-20 (4) — Handbuch: restliche Oberflächen-Abschnitte korrigiert (WP-453)

- Reine Doku-Korrektur gegen den aktuellen Quelltext: Überwachung (B.8b, grösstenteils neu geschrieben), Kosten (B.11), Vergleich (B.12), Geräteaktionen (B.13), Firmware (B.15), KI-Anbieter (B.15b), Einstellungen (B.16, u. a. Geräteverwaltung zeigt jetzt korrekt auf `/devices`, neue Betriebsart-Beschreibung), Grow löschen (B.17, ohne Befund) gegen den aktuellen Quelltext korrigiert. Kein Code geändert.

## 2026-09-20 (3) - Shelly: Schaltbefehl wurde mit dem alten Zustand bestaetigt (WP-452)

- **Fehler behoben:** Ein Shelly meldet den Status auch bei reinen Leistungsaenderungen. Traf so eine Meldung zwischen Befehl und Schalten ein, galt der Befehl als bestaetigt - mit dem alten Zustand. Folge: das Protokoll zeigte 'Ausgang 0' bei einem 'an'-Befehl, die Zeitleiste liess den Wechsel weg und zeigte weiter 'ausgeschaltet', obwohl das Geraet lief. Bestaetigt ist jetzt erst eine Meldung mit dem befohlenen Zustand.

## 2026-09-20 (2) — Weckruf der Live-Ansicht skaliert (WP-451)

- Wartende Edge Nodes halten keine Datenbankverbindung mehr und lösen keine Abfrage pro Sekunde mehr aus; Wecken über den Speicher (`StreamHub`), Nachprüfung alle 5 s.
- Die Live-Ansicht beendet sich nach 10 Minuten selbst.

## 2026-09-20 — Kamera: „Letzte Aufnahmen“ als Links

- Jede Vorschau unter Kamera → „Letzte Aufnahmen“ führt zur Galerie und wird beim Darüberfahren mit dem Rand markiert (ohne Unterstreichung, Klasse `card-link`).

## 2026-09-19 (Nacht 10) — Live-Ansicht schneller (WP-450, noch nicht deployed)

- **Neu:** `GET /api/v1/ingest/cameras/{id}/stream-wait` — der Edge Node erfährt binnen einer Sekunde, dass jemand die Live-Ansicht öffnet (statt bis zu 60 s beim Konfigurationsabruf).
- **Edge Node:** Hintergrund-Thread für den Weckruf; Live-Bild klein (Vorgabe 1280×720, 3 Warmlaufbilder) statt in der Auflösung der Stundenaufnahme; Takt 1 s, solange jemand zusieht. Neuer Konfigurationsabschnitt `live:`.
- ADR-0034. Der Pi braucht ein Update der Edge-Software, die Anlage bleibt mit alten Nodes kompatibel.

## 2026-09-19 (Nacht 9) — Handbuch B.5–B.8 korrigiert

- Reine Doku-Korrektur: Geräte-Seite (B.6), Automation (B.7: Automatisierungs-Wizard, Logikprüfung, Freigabeschwelle nachgetragen), Erfahrung/Digital Twin (B.8: vier Reiter statt vier Karten, neue Prognosen-Auswertung) und Bilder (B.5: Details) gegen den aktuellen Quelltext korrigiert. Kein Code geändert.

## 2026-09-19 (Nacht 7) — Wächter-Alarme

- **Neue Alarme:** `device_cycling` (Gerät schaltet ≥ 6-mal/Stunde), `targets_inconsistent` (Zielbereiche der Phase passen nicht zusammen), `power_data_missing` (keine Leistung bekannt, nur Info). Einstellbar bei den Sicherheitsgrenzen (`max_switches_per_hour`, `check_target_consistency`, `check_power_data`). Der Grow Coach erklärt sie (Prompt v5).
- **Geräte → Verwalten:** Überschrift „Geräte verwalten", „Gerät anlegen" oberhalb der Gerätegruppen.

## 2026-09-19 (Nacht 5) — Geräte → Verwalten im Aussehen der Übersicht

- Reiter „Verwalten" zeigt Rollen-Kacheln, Suche und aufklappbare Geräte-Zeilen wie die Übersicht; aufgeklappt steht dort das vollständige Bearbeiten-Formular. „Gerät anlegen" darunter.

## 2026-09-19 (Nacht 4) — Geräte vollständig bearbeiten; Stromkosten sinken nicht mehr

- **Geräte → Verwalten:** Liste aller Geräte, jedes mit allen Feldern des Anlegens bearbeitbar (Art, Treiber, Steuerungsart, Zone, Node, Rolle, Nennleistung, Mindestschaltzeit, Höchstlaufzeit, Beschreibung, Treiber-Einstellungen).
- **Strom:** Löschen eines Geräts nimmt seine Energiehistorie nicht mehr mit (Migration `0071`); gelöschte Geräte erscheinen als „(gelöscht)". Neustarts und fehlende Leistungsmeldungen verlieren keine Intervalle mehr.

## 2026-09-19 (Nacht 3) — Luftbefeuchter-Regelband nach Luft-VPD

- **Klima-Automatik (WP-445):** Das VPD-Ziel der Phase wird als Luft-VPD in ein Feuchteband umgerechnet (bisher mit geschätzter Blatttemperatur). Regelband und Warnung stimmen damit überein; bei 25 °C und VPD 0,7–1,0 regelt der Luftbefeuchter auf ~68–75 % statt 58–62 %. Wirkt nach Deploy und Neuaufbau der Regeln (KI-Modus aus/an).
- **Protokoll:** Wiederholte Mindestschaltzeit-Sperren sind **ein** Eintrag mit Zähler (`repeat_count`) statt einer je 10-s-Versuch; der Blockiergrund nennt keine ablaufende Sekundenzahl mehr.
- **Entwicklung:** Docker liegt auf `/home/docker-data`; `check.sh` nutzt alle Kerne; `deploy.sh` mit Vorgabe-Pfad.

## 2026-09-19 (Nacht 2) — Coach kennt die ganze Anlage; Luftbefeuchter mit Mindestschaltzeit

- **Grow Coach:** lädt bei jeder Frage vorab Anlage, Sensoren, Geräte, Zielwerte aller Phasen, Automatik und Warnungen; erklärt Zielwert-Abweichungen (z. B. VPD) mit Temperatur, Feuchte, Zielbereichen und konkret nötiger Änderung. Prompt v4.
- **Geräte:** neue Ein/Aus-Luftbefeuchter bekommen 600 s Mindestschaltzeit (änderbar, `0` = aus); Migration `0070` setzt vorhandene mit 0 auf 600 s.
- **Entwicklung:** `scripts/check.sh` verteilt pytest auf die Hälfte der Kerne (2–8).

## 2026-09-19 (Nacht) — Ein-Branch-Modell für mehrere KI-Agenten

- CLAUDE.md §3/§4/§7: nur `main`, kein Branch/PR, Übergabe-Checkliste. `scripts/agent_status.sh` prüft Fremd-Branches und Abstand zu `origin/main`.
- `scripts/deploy.sh` ruft `update.sh` per SSH auf (braucht `DEPLOY_DIR`); `DEPLOY.md` neu geschrieben.

## 2026-09-19 (spät) — Insights-API entfernt, Prognosen unter Erfahrung

- `/api/v1/energy` entfällt (Verbrauch steht in der Kostenauswertung).
- `/api/v1/insights` entfällt; Prognosen und deren Trefferquote stehen als Reiter „Prognosen" unter Mehr → Erfahrung.

## 2026-09-19 (Abend) — Saatgut, Bildauswertung und Nebenassistenten entfernt; Protokoll in Timeline; Version 1.0.0

- **Entfernt (WP-439/440):** Saatgut-Wissensbasis, Sorten-Chat, KI-Bildauswertung und alle KI-Flächen außer dem Grow Coach. Migrationen 0068/0069
  löschen die zugehörigen Tabellen und Spalten **unwiderruflich** (Downgrade nicht möglich). Einstellungen `ai_*` bleiben nur für `ai_coach_*`.
- **Protokoll → Timeline (WP-441):** Geräteaktionen stehen als Reiter „Geräte" in der Timeline; `/audit` leitet dorthin um.
- **Seitenleiste:** „local" entfällt; Anzeige `v1.0.0`, Build-Hash im Tooltip (`MOTHERPLANT_BUILD`). Sprachwahl DE/EN als Segmentschalter.

## 2026-09-19 — Grow Coach: Oberfläche, Einstiege, Korrekturen; Halten von Schwellwertregeln; Kamera-Knopf

- **Grow Coach (`/coach`) nach Mockup umgebaut (WP-430):** drei Statuskacheln (Anlage · Grow · Offen), Antwortkarte mit sichtbarer
  Aussageart (Messwert, Protokoll, Berechnet, Zusammenhang, Vermutung, Empfehlung), Kontextspalte, offene Änderungsvorschläge
  bestätigen/ablehnen. Warnungen lassen sich **akzeptieren** und wieder einblenden (WP-432). Keine Fragenschablonen mehr.
- **Coach an den Stellen, an denen man Hilfe braucht (WP-434):** „Mit dem Coach besprechen" an Regeln und Regelprüfung
  (`/automations`) sowie an Regeln und Hinweisen der Klima-Automatik (`/ai-modus`).
- **Alter KI-Assistent entfernt (WP-434/435):** Seite `/assistant`, `POST /ai/ask` und der Knopf „Frag AutoFlower dazu" an Bildern
  entfallen. Freie Fragen zur Anlage stellt man dem Grow Coach.
- **Coach-Antworten zuverlässiger:** JSON in einem Codeblock wird akzeptiert; Zahlen aus dem Gesprächsverlauf gelten als belegt; keine
  Endlos-Rückfragen; der letzte Durchlauf ist für die Antwort reserviert; Fragen zu Warnungen/Funden nennen deren Wortlaut;
  ein „in Ordnung"-Etikett steht nicht mehr hinter reinen Erklärungen.
- **Abluft pendelte zwischen 90 % und 0 % (WP-433):** Schwellwertregeln können jetzt eine **Freigabeschwelle** (`release`) haben und
  halten ihren Ausgang, bis der Wert sie erreicht. Der KI-Modus erzeugt die Abluft-Feuchteregel damit (3 Punkte unter der Grenze).
  Neues Feld im Regel-Editor. **Bestehende KI-Modus-Regeln müssen neu erzeugt werden** (KI-Modus aus/an). Handbuch 12.2a.
- **Befristete Aktionen (WP-374a/c):** Aktionen von Mensch/KI mit Dauer reservieren das Gerät (Regeln schalten es in der Zeit nicht)
  und stellen es danach zurück. Neue Tabelle `output_hold` (Migration 0067).
- **Stufenwechsel (WP-374b):** ein Wechsel über Stufe 3 gleicht die Regeln des KI-Modus an. **Feuchteempfehlungen (WP-374d)** nutzen
  Rampe und Nachtziel.
- **Automatikstufen und Löschdialog (WP-378):** die Oberfläche sagt, dass die Analyse auf jeder Stufe läuft; der Löschdialog nennt
  Beobachtungen, Prognosen, Empfehlungen, Wirkungsmodelle und Aktionsprotokoll; alle Datenarten haben lesbare Namen.
- **Kamera (WP-431):** „Jetzt aufnehmen"/„Aufnahme anfordern" beim letzten Bild und in „Bild einstellen".
- **Löschen:** die Rückfrage des Servers steht unter den Knöpfen statt daneben.
- **Code-Audit (WP-438):** Reste des früheren KI-Assistenten und des Insights-Bereichs entfernt — ungenutzte Komponenten (`MiniChart`, `SeedChat`), 14 nicht mehr
  aufgerufene API-Methoden im Frontend, 279 CSS-Regeln für nicht mehr vorkommende Klassen, 14 ungenutzte Backend-Funktionen/-Klassen (u. a. der Bildauswertungsdienst
  `VisionService`), ungenutzte Konstanten, das Insights-Konzeptdokument und ein Einmal-Skript. Was bewusst blieb, steht im WORKPLAN unter WP-438.
- **Coach:** Fragen zur nächsten Phase werden mit den Zielwerten der nächsten Phase beantwortet (vorher stillschweigend mit der laufenden); das Etikett „in Ordnung"
  entfällt.
- **Nach einem Neustart** zeigt die Oberfläche Geräte nur noch wenige Sekunden (statt ~35 s) als „nicht erreichbar": der Gerätezustand wird 3 s und 10 s
  nach dem Start zusätzlich geprüft (WP-437).
- **Handbuch (Teil B) gegen die aktuelle Oberfläche abgeglichen** (WP-436): Navigation, Überblick, Klimaverlauf, Timeline, Kamera (neu, B.4a), Alarme,
  Einstellungen und die Hinweise zu Regeln, Klima-Automatik, Kosten, Protokoll und Firmware.
- **Grow Coach als Hauptmenüpunkt**, Regelzeilen der Automationen ausgerichtet, alter KI-Assistent samt Backend entfernt (WP-435).
- **Wartung:** mypy sauber (WP-420), Wörterbuch bereinigt (WP-421), zwei zeitabhängige Tests repariert (WP-429).

## 2026-09-18 — UI: einheitliche Typografie, Eyebrows entfernt, Kamera-Ausrichtung, Grow-Zeitlinie

- Überschriften h1/h2/h3 zentral vereinheitlicht (Tokens `--h1-size` …, Ende `globals.css`).
- Kleine Zeilen über Seitentiteln (z. B. „Verwalten & vertiefen") entfernt.
- Kamera: Tab-Leiste über beide Spalten, Bild und Seitenkarte beginnen gleich hoch.
- Dashboard: „Heute · Phase · Tag" entfernt; Phasen-Tag, Grow-Tag und Tag/Nacht-Symbol stehen in der Grow-Zeitlinie.

## 2026-09-18 — WP-404b: Grow Coach — Problemfall-Bündelung, Prognosen/Beobachtungen, gelernte Gerätewirkungen

- `POST /coach/ask`: der Coach kann jetzt zusätzlich offene Problemfälle nach
  Messgrösse/Zone gebündelt lesen, Ereignisse/Geräteaktionen/Messwerte eines
  Zeitfensters zeitlich zusammengeführt lesen, und Prognosen/
  Pflanzenbeobachtungen/gelernte Gerätewirkungen als gekennzeichnete Belege
  heranziehen (nie als Ursache — bei mehreren Geräten mit gelernter Wirkung
  werden alle genannt, nie eine stillschweigend ausgewählt). Damit ist die
  Grow-Coach-Kette (WP-401–419) vollständig umgesetzt.

## 2026-09-18 — Mehrfach-Agenten-Infrastruktur nach main gemergt, WP-379: Grow-Löschpfade vereinheitlicht

- `scripts/agent_status.sh` (neu) und CLAUDE.md Abschnitt 7: bisher nur auf
  einem Feature-Branch, jetzt in `main` — lesendes Status-Skript für den
  Sitzungswechsel zwischen mehreren KI-Accounts.
- `DELETE /grows/{id}`: `force`-Parameter entfernt. Der Endpunkt löscht nur
  noch Grows ohne Historie (Messwerte/Sensoren/Bilder); mit Historie
  blockiert er jetzt ausnahmslos und verweist auf `PATCH
  {"status": "completed"/"aborted"}` gefolgt von `POST /grows/{id}/purge` —
  dem einzigen verbleibenden Weg für „Grow mit Historie dauerhaft löschen".

## 2026-09-17 — WP-428: Dimmer bei 100 % zeigt jetzt „100 %" statt „An"

- `/`: dimmbare Geräte zeigen in der Geräte-Kachel auch bei voller Leistung
  (100 %) den Prozentwert, statt fälschlich nur „An".

## 2026-09-17 — WP-427: Insights-Bereich vollständig entfernen

- `frontend/app/insights/page.tsx` gelöscht, dazu `frontend/components/
  InsightProgress.tsx` und `frontend/components/InsightAvailability.tsx`
  (nur dort verwendet).
- `frontend/components/Chrome.tsx`: Nav-Eintrag „Insights" entfernt.
- `frontend/lib/navigation.ts`: `/insights` aus `ROUTES` entfernt;
  `/assistant`, `/analyse`, `/alerts`, `/vergleich` verweisen jetzt auf `/`
  statt `/insights`.
- `frontend/app/start/page.tsx`: Insights-Erwähnung im Beschreibungstext
  entfernt.
- `frontend/lib/api.ts`: `api.insights`, `api.insightReadiness`,
  `api.insightFeedback`, `InsightReadiness` entfernt (unbenutzt nach dem
  Löschen der Seite).
- `frontend/tests/companion.test.mjs`: `returnDestination`-Erwartungen von
  `/insights` auf `/` aktualisiert.

## 2026-09-17 — WP-426: Startseite — Zeitlinie nach oben, Geräte als Kachelraster, Aktivität ans Ende

- `frontend/app/page.tsx`: neue Reihenfolge `GrowHeader` → Fehler/Safety →
  `GrowTimeline` → `CurrentMetrics` → `DevicePanel` → `ActivityPanel`, jeweils
  eigene volle-Breite-Blöcke statt der bisherigen Zweispalter-Anordnung
  (`concept-columns` entfernt).
- `DevicePanel`/`Device`: Geräte als responsives Kachel-Raster
  (`.device-grid`/`.device-card`) statt vertikaler Liste, mit
  Status-Punkt, Name, Zustand-Text und Ausgabewert je Karte.
- `ActivityPanel`: zeigt nur noch 5 statt 8 Einträge, steht am Seitenende.
- `frontend/app/heute-entwurf/heute-entwurf.css`: `.concept-columns`
  entfernt (sonst nirgends verwendet); `.concept-devices*` durch
  `.device-grid`/`.device-card` ersetzt, weiterhin mit bestehenden Tokens
  (`--off`, `--concept-green`/`--ok`, `--crit`).

## 2026-09-17 — WP-425: Dashboard-Redesign zurückgenommen, Grow-Zeitlinie ins alte Design übernommen

- `frontend/app/page.tsx` zurück auf den Stand vor WP-422 (Startseite mit
  `GrowHeader`/`CurrentMetrics`/`DevicePanel`/`ActivityPanel`); der alte
  "Insights"-Block (`TodayFocus`) ist entfernt, an seiner Stelle steht die
  aus WP-423/424 übernommene `GrowTimeline`-Komponente.
- Neue Datei `frontend/app/grow-timeline.css` (schlankes CSS nur für
  `GrowTimeline`); `frontend/app/dashboard-redesign.css` gelöscht.
- Bugfix: Phasennamen `late_flower`/`drying` waren in der Zeitlinie
  unübersetzt (Sprachmischung Deutsch/Englisch) — jetzt in
  `frontend/lib/phase-targets.ts`/`frontend/lib/i18n.tsx` ergänzt.
- Bugfix: die Ernte-/Trockenphase (`name === "drying"`) wird in der
  Zeitlinien-Darstellung herausgefiltert, das Backend liefert sie
  unverändert weiter.

## 2026-09-17 — WP-424: Startseite — Kernwerte-Kacheln getrennt, Hover-Effekte bereinigt

- `frontend/app/dashboard-redesign.css`: Temperatur/Luftfeuchte/VPD-Kacheln
  (`mp-metric`) sind wieder drei eigene Flächen mit Rahmen statt einer durch
  Trennstriche geteilten Fläche, unabhängig vom Gesamturteil-Zustand.
- Kein Hover mehr, der bei Text/Links eine Unterstreichung zeigt
  (`.mp-dashboard a:hover`); klickbare Kästen (`mp-metric`, `mp-device`,
  `mp-coach`, `mp-brief-row`) bekommen stattdessen einen einfachen
  Rahmen-Hover.

## 2026-09-17 — WP-423: Startseiten-Korrekturen nach Nutzer-Feedback + Grow-Zeitlinie

- `frontend/app/page.tsx`: „Gesamtsystem“-Karte und „Als Nächstes“-Sektion
  entfernt (`SystemCard`/`SystemRow`/`SystemIcon`/`UpcomingPanel`).
- Geräte-Kachel heisst „Geräte“; An/Aus/Fehler jetzt als Farbpunkt statt
  Stecker-Icon.
- „Zuletzt“-Kachel an die Stelle von „Gesamtsystem“ verschoben, zeigt bis zu
  6 statt 2 Einträge.
- Neue Komponente `GrowTimeline`: Keimen bis Rausnehmen, Segmente
  proportional zu `planned_days` je Phase (`api.phases()`), Positionsmarker
  aus `dashboard.phase`/`dashboard.phase_day`.
- Hover-Tooltip im Klimadiagramm (Uhrzeit + Messwert an der Mausposition).
- Kernwerte/Gesamturteil/Kachelüberschriften grösser gesetzt
  (`frontend/app/dashboard-redesign.css`).

## 2026-09-17 — WP-422: Dashboard-Redesign (WP-399) auf der Startseite umgesetzt

- `frontend/app/page.tsx` neu aufgebaut nach `docs/mockups/
  dashboard-neues-layout.html`: Gesamturteil mit Hinweiszähler,
  Temperatur/Feuchte/VPD-Kacheln, automatisch priorisiertes Diagramm
  (6 h/24 h, „Zur Automatik"), Gesamtsystem-Karte, Grow-Coach-Hinweis,
  Geräte jetzt, Zuletzt/Als Nächstes — mit echten Daten, kein neuer
  Backend-Endpunkt.
- Neues `frontend/app/dashboard-redesign.css`.
- `docs/product/DASHBOARD_REDESIGN_MOCKUP.md` auf „Umgesetzt" aktualisiert.

## 2026-09-17 — WP-418: Erfolgsmessung/Instrumentierung

- Neues `ai/metrics_models.py`: `CoachInteraction`, `ReadinessCheckLog`
  (Migration `0066_coach_metrics`).
- `api/v1/coach.py`: `/coach/ask`/`/coach/status` schreiben jetzt je eine
  Protokollzeile.
- Neues `ai/coach_metrics.py::compute_metrics()` + `GET /coach/metrics`.
- 15 neue Tests.
- Alle 18 Umsetzungs-WPs der WP-401–418-Kette (aus WP-419) sind jetzt DONE.

## 2026-09-17 — WP-417: vergleichbare frühere Fälle & Präventionsvorschläge

- Neues `ai/prevention_models.py::PreventionSuggestion` (Migration
  `0065_coach_prevention_suggestion`).
- Neues `ai/capabilities_praevention.py`: `vergleichbare_faelle_lesen`,
  `praeventionsvorschlag_erstellen` (erzwingt ≥2 echte Belegfälle),
  `praeventionsvorschlaege_lesen`.
- 6 neue Tests.

## 2026-09-17 — WP-416: strukturiertes Anlagenwissen

- Neues `ai/knowledge_models.py::KnowledgeStatement` (Migration
  `0064_coach_knowledge_statement`).
- Neues `ai/capabilities_wissen.py`: `anlagenwissen_speichern`,
  `anlagenwissen_lesen`, `verletzt_kausalverbot()`.
- Neues `api/v1/coach_knowledge.py`: auflisten, lesen, `PATCH` (Korrektur),
  `POST .../devalue`, `DELETE`.
- Neues `ai/knowledge_upkeep.py::KnowledgeUpkeep` + Hintergrund-Task
  `_knowledge_upkeep_loop` (`api/main.py`).
- 23 neue Tests.

## 2026-09-17 — WP-415: Änderungen vorbereiten (Stufe 3)

- Neues `ai/change_models.py::ChangeProposal` (Migration
  `0063_coach_change_proposal`).
- Neues `ai/capabilities_aenderungen.py`:
  `sicherheitsgrenzen_aenderung_vorschlagen` (Stufe „vorschlagen"),
  `aenderungsvorschlaege_lesen`.
- Neues `api/v1/coach_changes.py`: `GET /coach/changes`,
  `GET /coach/changes/{id}`, `POST .../confirm`, `POST .../reject`,
  `POST .../undo` — einziger Ausführungsweg, ausserhalb des
  Orchestrator-Werkzeugkatalogs.
- Fund: `PUT /safety/{grow_id}` schrieb bisher keinen Audit-Eintrag;
  `ChangeProposal` ist jetzt der erste Audit-Pfad für
  Sicherheitsgrenzen-Änderungen.
- 15 neue Tests, darunter ein katalogweiter Test, dass keine registrierte
  Fähigkeit Stufe „ändern" trägt.

## 2026-09-17 — WP-414: vertikaler Nachtfeuchte-/Klimafall Ende-zu-Ende

- `test_ai_coach_regression.py`: `_tent()` bekommt einen VPD-Sensor,
  `_make_catalog()` registriert `capabilities_alarme`/`capabilities_problemfall`,
  drei neue Pflichtfälle (`vpd_einordnung`,
  `massnahme_protokollieren_bei_grenzverletzung`,
  `nachtfeuchte_wiederkehrend`).
- Neue `tests/test_ai_nachtfeuchte_e2e.py`: komplettes Konzept-§7.3-Beispiel
  über den echten `CapabilityCatalog`.
- Keine Produktivcode-Änderung — reine Testerweiterung, da keine neue
  Fähigkeit nötig war (§4.1: dynamischer Katalog statt Pro-Grösse-Logik).

## 2026-09-17 — WP-413: Problemfall-Lebenszyklus + Maßnahmen

- Neues `ai/case_models.py::ProblemCase` (Migration `0062_coach_case`).
- Neues `ai/capabilities_problemfall.py`: `problemfall_protokollieren`,
  `problemfall_massnahme_bestaetigen`, `problemfall_lesen`,
  `offene_problemfaelle_lesen`, `wiederkehrende_probleme_lesen`.
- Neues `ai/case_followup.py::CaseFollowUp`: deterministische, automatische
  Nachkontrolle fälliger Fälle + Präventionshinweis bei Wiederkehr.
- Neuer Hintergrund-Task `_case_followup_loop` (`api/main.py`).
- 21 neue Tests.

## 2026-09-17 — WP-412: Alarm-Coach-Verschmelzung

- Neues `backend/ai/capabilities_alarme.py`: Fähigkeit `offene_warnungen_lesen`,
  liest dieselbe `Alert`-Tabelle wie `GET /alerts`.
- `GET /coach/status` liefert jetzt zusätzlich `warnungen`.
- Neuer Hook `useAskCoachHandoff` (`frontend/lib/hooks.ts`); `/coach` liest
  `?start=<token>` und stellt die übergebene Frage sofort.
- `frontend/app/alerts/page.tsx`: „Mit dem Coach besprechen"-Knopf je Zeile.
- `CoachChat.tsx`: Startansicht zeigt offene Warnungen direkt im Coach.
- 5 neue Tests (`test_ai_capabilities_alarme.py` + 1 in `test_api_coach.py`).

## 2026-09-17 — WP-411a+411b: HTTP-Einstieg + Frontend-Einstieg

- Neues `backend/api/v1/coach.py`: `POST /coach/ask` (Orchestrator +
  Fähigkeitskatalog + Kostenkontrolle, Rückfall auf §12 mit `grund`), `GET
  /coach/status` (deterministische Betriebsbereitschaft ohne
  Sprachmodellaufruf).
- Neue `backend/tests/test_api_coach.py` (5 Fälle).
- Neue Frontend-Seite `/coach` (`frontend/app/coach/page.tsx`,
  `frontend/components/CoachChat.tsx`), verlinkt unter „Mehr".
- Neues `frontend/lib/coach-findings.ts`: sprachneutrale Codes+Params aus
  WP-403 in Text/Anschlussfrage übersetzt.
- `frontend/lib/api.ts`: `api.coachStatus`, `api.askCoach` + zugehörige Typen.
- WP-411 dafür in WP-411a (Backend, DONE)/WP-411b (Frontend, DONE)
  aufgeteilt; neues WP-420 (TODO) für 7 vorbestehende, nicht zur
  Grow-Coach-Kette gehörende `mypy`-Fehler; neues WP-421 (TODO) für
  vorbestehende Prettier-/i18n-Wörterbuch-Abweichungen.
- `backend/tests/test_health.py`: seit WP-406 veraltete Erwartung (fünf statt
  sechs KI-Flächen) korrigiert.

## 2026-09-17 — WP-409+410: Kostenkontrolle + Regressionssatz

- `ai/provider.py::TokenUsage`, `HttpAIProvider.last_usage`: alle vier
  Adapter (Anthropic, OpenAI, Gemini, Ollama) lesen jetzt Tokenverbrauch aus
  ihrer jeweiligen Antwort.
- `Grow.ai_coach_cost_limit_eur`, `AIUsage.input_tokens/output_tokens/
  estimated_cost_eur` (Migration `0061_ai_coach_cost`).
- Neues `ai/coach_cost.py::CoachCostTracker` — Limitprüfung
  (`CostLimitReachedError`) + Protokollierung, optional an
  `GrowCoachOrchestrator` angebunden.
- `Settings.ai_coach_cost_limit_eur_default`,
  `ai_coach_price_eur_per_1k_{input,output}_tokens` — neue, konfigurierbare
  Einstellungen, Vorgabe `0.0`/`None` (nicht konfiguriert, nie erfunden).
- `GET /api/v1/costs/summary` liefert neu `coach_costs`; `/kosten` zeigt es.
- Neuer Regressionssatz `test_ai_coach_regression.py` gegen ein echtes
  Sprachmodell, mit Erreichbarkeitsprüfung und Skip.
- 15 neue Tests (`test_ai_coach_cost.py`) + 6 Regressionsfälle.

## 2026-09-17 — WP-402b: Lesefähigkeiten „Anlage lesen“ Teil 2

- Neues `ai/capabilities_automatik.py`: `automatik_lesen`,
  `steuerungsaufgaben_lesen`, `zielwerte_lesen`, `naechste_lichtaenderung`.
- Baut auf `automation.ai_mode.state`, `automation.target_usage.usage_for`
  und `ai.night_humidity.light_schedule_of` auf, keine Logik dupliziert.
- 8 neue Tests, `ruff`/`ruff format` grün.

## 2026-09-17 — WP-408b: bestehende Fähigkeiten auf sprachneutrale Ausgabe umbauen

- `ai/capabilities_anlage.py::letzter_geraete_ausloeser`: `"grund"`
  (deutscher Satz) durch `"code": "keine_protokollierte_ursache"` ersetzt.
- `ai/capabilities_konfiguration.py::ReadinessFinding`: Feld `message`
  entfernt, durch `params: dict[str, Any]` ersetzt — alle neun Fundstellen
  liefern jetzt `code` + strukturierte Parameter statt fertigem Satz.
- `capabilities_grow.py` durchgesehen, keine Änderung nötig.
- `.dockerignore`: `!docs/BENUTZERHANDBUCH.md`-Ausnahme ergänzt, damit
  `docker compose build` ohne vorhandenen Layer-Cache wieder gelingt.
- 27 Tests angepasst/grün, `ruff`/`ruff format` grün.

## 2026-09-17 — WP-408: Mehrsprachigkeit-Grundlage

- `ai/orchestrator.py::ConversationContext` trägt jetzt `language`
  (Vorgabe `"de"`), wird als `sprache` an jeden Modellaufruf durchgereicht.
- `ai/prompts.py::SYSTEM_PROMPTS["coach"]`: Antwortsprache folgt `sprache`,
  unabhängig von der Sprache der Zwischenergebnisse.
- Bekannte Lücke ehrlich benannt und als WP-408b abgespalten: die
  bestehenden Fähigkeiten aus WP-402a/403/404a liefern teils noch fertigen
  deutschen Fließtext statt sprachneutraler Struktur.
- 4 neue Tests, `ruff`/`mypy` grün. Keine produktive Oberfläche berührt.

## 2026-09-17 — WP-407: Antwortvertrag mit Beleg-Kennzeichnung

- `ai/orchestrator.py`: `{"antwort": "…"}` ist jetzt ein strukturiertes
  Objekt (`direkte_antwort`, `bewertung`, `begruendung` mit kategorisierten
  Aussagen, optional `naechster_schritt`/`nachkontrolle`) statt Freitext.
  Neue dritte Protokollform `{"rueckfrage": "…"}` für gezieltes Nachfragen
  statt Raten.
- Wiederverwendet `ai/zahlentreue.erfundene_zahlen` (bisher nur in
  `ai/assistant.py`) als zusätzliche Prüfung gegen erfundene Zahlen in der
  Antwort.
- `ai/prompts.py::SYSTEM_PROMPTS["coach"]` beschreibt jetzt alle drei
  Antwortformen inklusive der sechs Aussagearten.
- 13 neue Tests, bestehende WP-406-Tests ans neue Format angepasst,
  `ruff`/`mypy` grün. Keine produktive Oberfläche berührt.

## 2026-09-17 — WP-406: Orchestrator — dynamische Fähigkeitsplanung

- Neue AI-Fläche `coach` (wie `ask`, mit striktem JSON-Antwortprotokoll für
  Fähigkeitsaufrufe), vollständig verdrahtet über Settings/`.env`/GUI-API/
  Docker-Compose wie jede bestehende Fläche.
- Neues `backend/ai/orchestrator.py`: `GrowCoachOrchestrator` plant und ruft
  registrierte Fähigkeiten dynamisch statt einer festen Sechs-Intent-Liste,
  mit Gesprächskontext über Folgefragen hinweg und Obergrenze gegen
  Endlosschleifen/unbegrenzte Kosten.
- `backend/ai/assistant.py` unverändert; bestehender Assistent läuft weiter.
- 17 neue Tests gegen einen skriptierten Fake-Provider, `ruff`/`mypy` grün.
  Keine produktive Oberfläche berührt.

## 2026-09-17 — WP-405a+b: Handbuchsuche mit Quellenbeleg, plus Handbuch-Merge

- `docs/BENUTZERHANDBUCH.md`: `docs/AUTOMATIKSTUFEN.md` vollständig eingemergt
  als neuer Unterabschnitt „Die Autonomiestufen 0 bis 5 im Detail" unter B.8a
  (alle zehn Mermaid-Diagramme erhalten). Die Originaldatei ist entfernt;
  `README.md`/`docs/ARCHITECTURE.md` verweisen auf den neuen Anker.
- `docker/Dockerfile.backend` kopiert `docs/BENUTZERHANDBUCH.md` jetzt ins
  Backend-Image (dev + prod); `docker/docker-compose.yml` bekommt dafür einen
  Dev-Volume-Mount. Neues `Settings.handbook_path`.
- Neues `backend/ai/capabilities_handbuch.py`: Fähigkeit `handbuch_durchsuchen`
  durchsucht das Benutzerhandbuch und zitiert Dokument/Abschnitt/Anker; ohne
  Treffer meldet sie das ehrlich statt zu raten.
- Echte Versionierung „passend zur installierten Version" bewusst
  zurückgestellt (fehlende Infrastruktur, dafür ehrlich benannt).
- 11 neue Tests, `ruff`/`mypy` grün. Keine produktive Oberfläche berührt.

## 2026-09-17 — WP-404a: Messwerte lesen und einordnen

- Neues `backend/ai/capabilities_grow.py`: Fähigkeit `messwerte_einordnen`
  klassifiziert einen Messwertverlauf in „nicht ausreichend Daten“, „kurze
  Abweichung“, „stabiler Trend“ oder „kritische Grenzverletzung“ — nie eine
  Ursache, nur Zahlen und eine Einordnung.
- Nutzt bestehende Bausteine wieder: `MeasurementRepository.series_by_type`
  und die Sicherheitsgrenzen-Zuordnung aus `automation.consistency`.
- „Wiederkehrendes Muster“, Problemfall-Bündelung, Prognosen/Empfehlungen und
  gelernte Gerätewirkungen bewusst zurückgestellt auf WP-404b.
- 10 neue Tests, `ruff`/`mypy` grün. Keine produktive Oberfläche berührt.

## 2026-09-17 — WP-403: Fähigkeit „Konfiguration prüfen“ (Betriebsbereitschaft)

- Neues `backend/ai/capabilities_konfiguration.py`: deterministische
  Betriebsbereitschaftsprüfung mit vier Zuständen (betriebsbereit/mit
  Hinweisen/noch nicht betriebsbereit/nicht sicher beurteilbar) und
  vierstufiger Fund-Priorisierung (Konzept §5.2/§6.3).
- Nutzt die bestehende `automation.consistency.check_rules` wieder statt sie
  zu duplizieren; jeder Fund trägt einen GUI-Link für spätere Tiefenlinks.
- „Nicht abgedeckte Wirkrichtungen" und Änderungssimulation bewusst
  zurückgestellt auf WP-402b/WP-415.
- 5 neue Tests, `ruff`/`mypy` grün. Keine produktive Oberfläche berührt.

## 2026-09-17 — WP-402a: Lesefähigkeiten „Anlage lesen“, Teil 1

- Neues `backend/ai/capabilities_anlage.py`: vier registrierte Fähigkeiten —
  Anlagen-/Zonenübersicht, Geräte (Rolle/Erreichbarkeit/Zustand), Sensoren
  (Aktualität/Datenqualität), letzter bekannter Geräteauslöser.
- „Letzter Geräteauslöser" meldet ehrlich `belegbar: false`, wenn keine
  Ursache protokolliert ist — kein bestehendes Datenmodell speichert, welche
  Regel eine Schaltung ausgelöst hat.
- Restliche fünf Lesefähigkeiten aus Konzept §5.1 (Automatik,
  Steuerungsaufgaben, Zielwerte, nächste Zustandsänderung, Übersetzung) als
  WP-402b abgespalten (TODO).
- 10 neue Tests, `ruff`/`mypy` grün. Keine produktive Oberfläche berührt.

## 2026-09-17 — WP-401: Fähigkeitskatalog-Fundament im Backend

- Neues `backend/ai/capabilities.py`: `Capability`/`CapabilityCatalog`
  registrieren Fähigkeiten mit Name, Ein-/Ausgabeschema, Berechtigungsstufe
  (lesen/vorschlagen/ändern), Datenherkunft und Fehlerzuständen (Spec §33,
  ADR-0034). Unvollständige Registrierung scheitert sofort; ein nicht
  registrierter Name ist ein `KeyError`.
- Reines Backend-Fundament, keine Fachfähigkeit enthalten. `ai/tools.py` und
  `ai/assistant.py::Intent` unverändert, keine produktive Oberfläche berührt.
- 11 neue Tests, `ruff`/`mypy` grün.

## 2026-09-17 — WP-419: Grow-Coach-Konzept in Arbeitspakete zerlegt

- 18 neue `TODO`-Arbeitspakete (WP-401–WP-418) in `docs/WORKPLAN.md`: decken
  das komplette Grow-Coach-Konzept ab — Fähigkeitskatalog-Fundament,
  Lesefähigkeiten (Anlage, Konfiguration, Grow, Handbuch), dynamischer
  Orchestrator statt fester Intents, Antwortvertrag, Mehrsprachigkeit,
  Kostenkontrolle, Regressionssatz, neuer Frontend-Einstieg mit
  Mehrfach-Anlagen-Bindung, Alarm-Coach-Verschmelzung, Problemfälle/
  Maßnahmen, vertikaler Nachtfeuchte-Fall, Änderungsvorbereitung (Stufe 3),
  strukturiertes Anlagenwissen/Prävention/Erfolgsmessung (Stufe 4).
- Reine Planungsänderung; kein Code, keine Oberfläche, keine Anlage
  verändert. Kein WP `IN_PROGRESS`, nächster Schritt ist WP-401.

## 2026-09-17 — WP-400: Spec §33 und Sicherheits-ADR für den Grow Coach

- `docs/SPEC.md` §33: erweiterbarer, backend-registrierter Fähigkeitskatalog
  (Name, Ein-/Ausgabeschema, Berechtigungsstufe lesen/vorschlagen/ändern,
  Datenherkunft, Fehlerzustände, modellunabhängige Tests) statt fester Liste
  von sechs Funktionen. §34 (Safety Policy, Actuation Gateway) unverändert und
  ausdrücklich bestätigt.
- Neues `docs/adr/0034-faehigkeitskatalog-statt-sechs-werkzeuge.md`: hält
  Anlass, Entscheidung und Konsequenzen fest, benennt `backend/ai/tools.py`
  und `backend/ai/assistant.py::Intent` als jetzt veraltete, aber unverändert
  lauffähige Ist-Grenzen.
- Reine Dokumentationsänderung; kein Code, keine Oberfläche und keine Anlage
  verändert. Voraussetzung aus dem Grow-Coach-Konzept (§11.3) für dessen
  spätere Umsetzung.
- Doppelte Nummernkollision beim Zusammenführen dreier paralleler Sessions:
  zunächst WP-398, dann WP-399, jeweils bereits von anderen Sessions belegt —
  daher endgültig WP-400.

## 2026-09-17 — WP-399: Dashboard-Redesign als Mockup dokumentiert

- Neues responsives Dashboard-Mockup unter
  `docs/mockups/dashboard-neues-layout.html`, reduziert auf Gesamtzustand,
  Handlungsbedarf, drei Kernwerte und Sichtbarkeit des Gesamtsystems.
- Die große Klimaansicht zeigt ohne Klick automatisch den aktuell wichtigsten
  Messwert; im Beispiel die Luftfeuchtigkeit wegen des bestehenden Hinweises.
- Ein Klick auf Temperatur, Luftfeuchtigkeit oder VPD hält den Wert bewusst fest;
  „Zur Automatik“ aktiviert die Priorisierung wieder.
- `docs/product/DASHBOARD_REDESIGN_MOCKUP.md` dokumentiert Informationshierarchie,
  jedes Klickziel, Rückwege sowie stabile, auffällige, kritische und unbekannte
  Zustände.

## 2026-09-17 — WP-398: Interaktive Grow-Coach-Mockups

- Neues responsives Mockup `docs/mockups/grow-coach.html` im aktuellen dunklen
  AutoFlower-Design, mit Desktop-Sidebar und mobiler Navigation.
- Ausgearbeitet sind Startübersicht, Anlagencheck, Geräte- und Regelerklärung,
  akuter Nachtfeuchte-Fall, bestätigte Maßnahme, laufende Beobachtung und
  abgeschlossene Nachkontrolle.
- Freie Eingabe und dynamische Fragevorschläge bleiben sichtbar; die Beispiele
  wirken nicht wie ein abschließender Fragenkatalog.
- Das Grow-Coach-Konzept verlinkt den grafischen Entwurf direkt.

## 2026-09-17 — WP-397: Grow-Coach-Konzept

- Neues verbindliches Konzept `docs/product/GROW_COACH_KONZEPT.md`: Der Grow Coach
  verbindet Anlagenverständnis und Grow-Problemlösung in einem gemeinsamen,
  belegbaren Gesprächskontext.
- Freie Fragen werden über dynamisch kombinierbare, typisierte Fähigkeiten geplant;
  vorformulierte Fragen dienen nur als Einstieg und Testfall.
- Probleme werden künftig als Fälle von der Erkennung über Maßnahme und
  Nachkontrolle bis zum Ergebnis begleitet.
- Anlagen- und Handbuchwissen, aktuelle Daten, Verlauf und strukturiert gelernte
  Erfahrung sind als getrennte Quellen beschrieben.
- Reine Dokumentationsänderung; noch keine Änderung an Assistant, Insights,
  Automatik oder Anlage.

## 2026-09-17 — WP-396: Tag/Nacht-Symbol sitzt jetzt neben „Heute · Phase · Tag N"

- `/`: das Tag/Nacht-Symbol in der Kopfzeile steht jetzt neben „Heute · Phase ·
  Tag N" statt neben dem Grow-Namen.

## 2026-09-17 — WP-394: Kosten zeigen jetzt eine Geräte-Aufstellung bei den Stromkosten

- `/kosten`: neue aufklappbare Liste „Je Gerät" unter der Strom-Zeile in der
  „Dieser Grow"-Karte — zeigt, welches Gerät (welche Shelly-Dose) wie viel kWh
  verbraucht und welchen Anteil der Stromkosten das verursacht hat.

## 2026-09-17 — WP-393: Übersicht zeigt Alter der letzten Sensormeldung

- `/`: jede Messwert-Kachel unter „Aktuelle Messwerte" zeigt jetzt zusätzlich
  „Sensor gemeldet vor …" — sichtbar, wie frisch der zugrundeliegende Sensorwert
  wirklich ist.

## 2026-09-17 — WP-392: Strompreis je kWh jetzt in der GUI setzbar

- `/kosten`: neue Zeile „Strompreis" in der „Dieser Grow"-Karte, direkt editierbar.
  Vorher liess sich der Strompreis nur per direktem API-Aufruf setzen, obwohl die
  Kostenberechnung ihn bereits seit WP-029a nutzte.

## 2026-09-16 — WP-391: Klima-Automatik warnt vor stehengelassenen `vorschlag:`-Regeln

- "Regeln neu erstellen" warnt jetzt, wenn dabei ein Gerät entsteht, das schon eine
  ältere Regel aus dem Automatisierungs-Assistenten hat — statt beide unbemerkt
  nebeneinander laufen zu lassen. Nichts wird automatisch gelöscht.
- Live-Vorfall behoben: die PID-Regel an der Heizung (`shelly001`, WP-383) war nie
  tatsächlich korrigiert worden und pendelte weiterhin zwischen 0 % und 100 %.

## 2026-09-16 — WP-390: Camera Edge Node — Verbindung für Uploads wiederverwenden

- Der Camera Edge Node (Raspberry Pi) baut die Verbindung zur Anlage jetzt einmal auf
  und nutzt sie für Konfigurationsabrufe, Live-Bilder und Uploads weiter, statt für
  jede einzelne Anfrage neu — auf einer entfernten Instanz spürbar schneller
  (gemessen: 105 ms → 29 ms je Folgeanfrage). Bildqualität unverändert.

## 2026-09-16 — WP-389: Klima-Automatik-Begründungen verständlich, Geräte-Rückweg, Zone löschen

- `/ai-modus`: die Begründungstexte unter „Steuerungsaufgaben" sind jetzt ohne
  VPD/kPa-Fachvokabular lesbar und nennen die tatsächlich geregelte Spanne; die
  Priorität erscheint auf Deutsch (niedrig/normal/hoch/kritisch) statt roh auf Englisch.
- „Mehr" → „Schaltbare Geräte" (`/devices`) hat jetzt einen „Zurück zu Mehr"-Knopf.
- Messzonen lassen sich jetzt auch wieder entfernen (Mehr → Sensoren & Kameras →
  Messzonen) — ihre Sensoren zeigen ihre Werte danach einfach ohne Ort.

## 2026-09-16 — WP-388: Instanz-Update ohne falschen DB-Benutzer

- Die Firmware-Kataloganzeige von `instance.sh` verwendet jetzt Benutzer und
  Datenbank des laufenden DB-Containers. Migrierte Instanzen scheitern dadurch nicht
  mehr irreführend mit `role "motherplant" does not exist`, nachdem die Firmware
  bereits erfolgreich eingespielt wurde.
- Die vier nach dem Projektumzug unbeschrifteten Daten-Volumes von `site-001` wurden
  gesichert und wieder unter Compose-Verwaltung gestellt; die Startwarnungen sind
  damit beseitigt.

## 2026-09-16 — WP-387: Übersicht — Geräte-Trennung im Dashboard, „Camera" → „Kamera"

- `/`: das Geräte-Panel trennt Geräte jetzt wie schon `/devices` (WP-382) in
  „Dimmbare Geräte" und „An/Aus-Geräte".
- „Camera" heisst im Deutschen jetzt korrekt „Kamera" (Seitentitel, Navigation).

## 2026-09-16 — WP-385: Übersicht — Status-Box entfernt, Tag/Nacht-Symbol in den Kopf verschoben

- `/`: die oberste Status-Box (Farbwechsel bei Alarmen, Text „Der Anlage geht's
  gut"/Problemtext, Link zu den Messwerten) ist ersatzlos entfernt.
- Die Tag/Nacht-Anzeige steht jetzt oben neben dem Grownamen im Seitenkopf, nur noch
  als Sonne-/Mond-Symbol ohne begleitenden Text.
## 2026-09-16 — WP-383: Fix — PID-Regel an nicht-dimmbarem Gerät (`shelly001`) pendelte zwischen 0 % und 100 %

- Bugfix, Reaktion auf ein gemeldetes Live-Log: die Temperaturregel für ein
  An/Aus-Relais lief als PID-Regler, obwohl das Gerät kein „halb" kennt — der
  Treiber rundete jeden fraktionalen Sollwert auf 0/100, wodurch der Regler seinen
  eigenen Befehl nie bestätigt sah und ständig den Integrator anhielt. Ergebnis: das
  Gerät pendelte minütlich zwischen 0 % und 100 %, die Temperatur zwischen 22,7 °C
  und 28,1 °C um ein Ziel von 25 °C.
- Neue Prüfung in `backend/api/v1/automations.py`: `POST/PATCH /automations` und
  `POST /automations/preview` weisen eine PID-Regel an einem nicht-dimmbaren Gerät
  jetzt mit 422 zurück. Bisher galt diese Rücksicht nur für automatisch erzeugte
  Regeln (`automation/synthesis.py`), nicht für manuell/per API angelegte.
- Ursprung des Fehlers behoben: `frontend/components/DeviceAdministration.tsx` legte
  bisher **jedes** neue Gerät hart als „stufenlos regelbar" an — neues Feld
  „Steuerungsart" mit Vorgabe „An/Aus" ersetzt den hartcodierten Wert.
- Noch nicht auf den Produktivhost deployt; die betroffene Regel braucht nach dem
  Deploy zusätzlich einen manuellen `control_mode`-Fix auf dem Host.

## 2026-09-16 — WP-382: Geräteübersicht — dimmbare und An/Aus-Geräte visuell getrennt

- Die Geräteliste unter `/devices` zeigt dimmbare und An/Aus-Geräte jetzt in zwei
  eigenen, farblich unterschiedenen Abschnitten (dimmbar zuerst) statt gemischt
  innerhalb der bisherigen Rollengruppen.

## 2026-09-16 — WP-376b: Klima-Automatik — Seite neu gestaltet, Phasenvorlage umgezogen

- Die Seite „Regel-Assistent" heisst jetzt **Klima-Automatik** und zeigt zuerst deine
  heutigen Zielwerte, dann einen einzigen klaren Zustand (aktiv / vorbereitet / aus /
  kann noch nicht starten) mit genau einer Aktion — statt einer gemischten
  Statusliste mit zwei Knöpfen.
- Die frühere „Ist alles bereit?"-Kachel, die auch im Erfolgsfall eine zweite grüne
  Bestätigung zeigte, ist weg. Fehlende Fähigkeiten (z. B. „kein Befeuchter
  zugewiesen") erscheinen nur noch, wenn sie für deine aktuellen Zielwerte wirklich
  etwas ändern würden, mit direkter Aktion oder „So lassen" (merkt sich das nur für
  die aktuelle Ansicht, noch nicht dauerhaft).
- Was AutoFlower tatsächlich regelt, steht jetzt in Klartext bei jedem Zielwert
  („Abluft und Heizung halten Temperatur im Bereich.") statt als technisches
  „geregelt/überwacht"-Etikett.
- Die Regelliste zeigt jetzt verständliche Steuerungsaufgaben („Abluft – Temperatur
  stabil halten") statt technischer Namen wie `ai:acabluft:temperatur` — ein Klick
  öffnet die technischen Details (Priorität, Schwellen, letzter Auslöser).
- Neue Karte „Diese Geräte nutzt die Klima-Automatik nicht": Geräte ohne zugewiesene
  Aufgabe lassen sich direkt einer Rolle zuweisen oder bewusst als „nicht verwenden"
  markieren.
- Die Phasenvorlage (Wachstumsphasen aus einer Vorlage übernehmen) ist von der
  Klima-Automatik-Seite nach „Einstellungen → Grow" umgezogen — die
  Klima-Automatik-Seite verlinkt nur noch dorthin, wenn Phasen oder Zielwerte fehlen.
- Ein-/Ausschalten und „Regeln neu erstellen" zeigen ihr Ergebnis jetzt direkt am
  jeweiligen Knopf statt in einer allgemeinen Meldung am Seitenanfang.

## 2026-09-16 — WP-381: Fix — Regel-Engine stürzte bei Grundlast-Regeln komplett ab

- Bugfix, Reaktion auf einen gemeldeten Live-Vorfall: eine kontinuierliche, nicht
  schwellwert-/hysterese-/PID-basierte Regel (z. B. die Umluft-Grundlast) liess den
  **gesamten** Automationslauf für den betroffenen Grow bei jedem Zyklus abstürzen —
  nicht nur diese eine Regel blieb wirkungslos, sondern auch Licht, Temperatur und
  Feuchte wurden solange gar nicht mehr geregelt.
- `automation/engine.py`: neuer Auswertungszweig für kontinuierliche Regeln ohne
  PID/Hysterese/Schwellwert; ein Fehler in einer einzelnen Regel blockiert ab jetzt
  nicht mehr die Auswertung aller anderen Regeln desselben Grows.
- Noch nicht auf den Produktivhost deployt — die bereits erfolgte manuelle Löschung
  der auslösenden Regel hält den Betrieb bis zum Deploy stabil.

## 2026-09-16 — WP-376a: Klima-Automatik — Datenvertrag Geräterollen, idempotenter Apply

- Backend-Fundament für den kommenden „Klima-Automatik"-Redesign (WP-376b), keine
  sichtbare Änderung in dieser Runde.
- Neu: ein Gerät lässt sich ausdrücklich und dauerhaft als „nicht für
  Klima-Automatik verwenden" markieren (`PATCH /devices/{id}`) — bleibt nach einem
  Neuladen bestehen, kein reines Wegklicken. Widerspricht sich mit einer
  zugewiesenen Rolle und wird dann mit einer klaren Fehlermeldung abgelehnt.
- Neu: `GET /devices` kann gezielt nach Geräten filtern, die noch keine Rolle haben
  und nicht bewusst ausgeschlossen wurden — die Grundlage für „diese Geräte nutzt
  die Klima-Automatik nicht" in der künftigen Oberfläche.
- Neu: `GET /ai-mode/{grow_id}/target-usage` sagt für jede Messgrösse mit heutigem
  Zielwert, was AutoFlower tatsächlich tut — aus echten Geräten und aktiven Regeln
  abgeleitet, nicht aus einer festen Liste.
- `POST /automation-wizard/{grow_id}/apply` ist jetzt serverseitig idempotent: ein
  zweiter, unveränderter Aufruf legt keine doppelten Regeln mehr an.

## 2026-09-16 — WP-380c: Insights-Bereich „Konfiguration" mit Anlagen-Check-Chat

- `/insights` → Reiter „Konfiguration": ein eigener, sofort nutzbarer Chat-Einstieg
  für Fragen wie „Ist meine Anlage optimal konfiguriert?" oder „Überprüf bitte
  meine Feuchte-Regel." — kein Umweg über einen Klick in einem anderen Bereich.
  Drei vorformulierte Beispielfragen helfen beim Einstieg.
- Nutzt denselben Assistenten wie die anderen beiden Bereiche — kein neuer
  Endpunkt, kein neuer Aktorpfad. Die KI wertet vorhandene Anlagendaten aus und
  kann auf eine konkrete Regel hinweisen, ändert aber selbst nichts.
- Damit ist die im September 2026 begonnene Insights-Neuordnung (Probleme,
  Pflanze, Konfiguration) vollständig umgesetzt.

## 2026-09-16 — WP-380b: Insights-Bereich „Pflanze" mit Sorten-Chat und Verkäufer-Suche

- `/insights` → Reiter „Pflanze": eine Sorte suchen (optional mit Angabe, wo
  gekauft — grenzt mehrdeutige Treffer ein), Kandidat auswählen, Profil ansehen und
  direkt dazu chatten — alles im selben Bereich, kein Seitenwechsel mehr nötig.
- Der Chat antwortet ausschliesslich mit freigegebenen Aussagen zu dieser Sorte,
  mit Herkunft (Herstellerangabe/wissenschaftlich/vergleichbare Grows/eigene
  Pflanze) je Aussage, und benennt Widersprüche statt sie zu verschweigen. Fragen,
  die über die hinterlegte Sorte hinausgehen, beantwortet er zusätzlich mit
  allgemeinem Fachwissen — deutlich als „Allgemeines Fachwissen — nicht
  sortenspezifisch geprüft" gekennzeichnet, nie mit einer belegten Aussage
  vermischt.
- Ohne eingerichtetes Sprachmodell bleibt der Chat vollständig nutzbar: er zeigt
  dieselben freigegebenen Aussagen unformatiert an, nie einen Fehler.
- Die Saatgutzuordnung eines Grows bleibt unter „Grow verwalten" — von dort lässt
  sich eine gefundene Sorte jetzt aber auch direkt aus `/insights` zuordnen.

## 2026-09-16 — WP-380a: Insights wird ein reiner KI-Dialog über Probleme

- `/insights` hat jetzt drei Bereiche (Probleme, Pflanze, Konfiguration) — „Pflanze"
  und „Konfiguration" folgen mit WP-380b/c, „Probleme" ist bereits umgesetzt.
- Ein Problem anklicken zeigt die KI-Antwort direkt auf der Seite, kein Sprung mehr
  auf eine eigene Assistenten-Seite. Weiterchatten bleibt frei möglich.
- Der Annehmen/Ablehnen/„Freigeben & ausführen"-Weg für Empfehlungen ist entfallen —
  mögliche Regelanpassungen werden jetzt ausschliesslich im Gespräch erklärt.
- Neue „Akzeptieren"-Funktion: ein akzeptiertes Problem bleibt auf `/insights`
  sichtbar, taucht aber auf der Startseite nicht mehr rot hervorgehoben auf, solange
  sich der Zustand nicht wesentlich ändert.

## 2026-09-16 — WP-377: Erfahrung-Bereich verständlich und ehrlich dargestellt

- `/digital-twin` hat jetzt drei statt vier Reiter (Erfahrung, Details, Erweitert) —
  „Umgebung“ und „Geräte“ entfernt, diese Werte stehen unverändert in Überwachung und
  Geräteverwaltung.
- Gelernte Gerätewirkungen erscheinen als verständliche Sätze mit Gerätename und
  Richtung, dazu eine von vier sprachlichen Qualitätsstufen statt einer reinen
  Zahlentabelle. Aktionen unterhalb der Mindestzahl zeigen jetzt einen Lernfortschritt
  statt spurlos zu verschwinden.
- „Jetzt neu lernen“ heisst jetzt „Erfahrung aus Protokoll neu berechnen“, liegt unter
  „Erweitert“ und zeigt nach dem Klick ein Vorher-/Nachher-Ergebnis; ein Hinweistext
  sagt ausdrücklich, dass der Knopf normalerweise nicht gebraucht wird, weil derselbe
  Lauf automatisch nach jeder neu bewerteten Aktion geschieht.
- Klarer Hinweis ergänzt: die gelernte Erfahrung beeinflusst die laufende
  Klimaregelung derzeit nicht, sondern bewertet nur im Nachhinein, ob eine Aktion die
  erwartete Wirkung hatte.

## 2026-09-16 — WP-375: Analyse- und UX-Konzepte ergänzt

- Neue Fachdokumentation zu stufenunabhängiger Analyse, gespeicherten Ableitungen,
  Aufbewahrung sowie Abschluss und vollständiger Löschung eines Grows.
- Neue UX-Konzepte für „Klima-Automatik“ und „Erfahrung“ mit verständlicher
  Seitenhierarchie, Beispieltexten und fachlich korrekten Zuständen.
- Automatikstufen-Anleitung um Analyse-/Handlungstrennung und die Reihenfolge beim
  Einschalten ergänzt; Folgeänderungen ausschließlich als WP-376 bis WP-379 erfasst.
- Reine Dokumentationsänderung, keine Änderung an UI, Laufzeit oder Anlage.

## 2026-09-16 — WP-373: Anleitung zu Automatikstufen 0–5

- Neue ausführliche Anleitung `docs/AUTOMATIKSTUFEN.md` mit Voraussetzungen,
  Regelbedarf, Freigabe- und Autopilotabläufen, zehn Schaubildern, Sicherheitsweg
  und Fehlersuche. Aus README und Architektur verlinkt.
- Verhalten gegen den Laufzeitcode geprüft; Unterschiede zwischen Stufe, KI-Modus
  und Regelvorschlägen sowie bestehende Implementierungsgrenzen erläutert.
- Reine Dokumentationsänderung, keine Änderung an Steuerung oder Anlagenkonfiguration.

## 2026-09-15 — WP-372: Acknowledge-Funktion bei Alarmen und Insights entfernt

- `Alert.acknowledged_at` und `Insight.acknowledged_at` entfernt, ebenso die
  Endpunkte `POST /alerts/{id}/acknowledge` und `POST /insights/{id}/acknowledge`.
- Neue Migration `0058_drop_acknowledged_at` löscht beide Spalten aus der Datenbank.
- `/alerts`: kein "Als gesehen markieren"-Knopf mehr, Status-Spalte zeigt nur noch
  offen/beendet. `/insights`: der Alarm-Schritt im geführten Durchgang bestätigt
  nichts mehr, sondern fasst nur zusammen.

## 2026-09-15 — WP-371: AC Infinity liess sich nach dem Ausschalten nicht wieder einschalten

- Live-Fehler behoben: Abluft-Dimmer und Luftbefeuchter-Dimmer (AC Infinity, Port 1/4
  desselben Controllers) reagierten nach einem "Aus" nicht mehr auf "An" — ohne
  jede Fehlermeldung, weil der Controller-Betriebsmodus dabei fälschlich im eigenen
  Aus-Zustand hängen blieb (`drivers/_ac_infinity_client.py::set_speed_ai`).
- Einschalten aus dem Aus-Modus heraus wechselt jetzt korrekt in den manuellen
  An-Modus; ein echter Schedule/Auto/VPD-Modus bleibt wie bisher unangetastet.

## 2026-09-15 — WP-370: Timeline ohne Dauerleiste, dafür breiter und größer

- `/timeline`: die dauerhaft sichtbare Sechser-Knopfleiste "Schnell festhalten"
  entfernt, ersetzt durch einen kleinen "+ Eintrag hinzufügen"-Knopf.
- Liste der Einträge nutzt jetzt die volle Seitenbreite (vorher auf 900px begrenzt),
  Schriftgrößen in den Einträgen angehoben, Reiter-Menü auf dieser Seite größer.

## 2026-09-15 — WP-369: Kartenlinks unterstreichen keinen Text mehr beim Hover

- Neue globale Klasse `.card-link`: jede anklickbare Kartenfläche hebt beim Hover nur
  ihren Rahmen an, nie den Text (`frontend/app/globals.css`).
- Messwert-Kacheln auf der Überblickseite reagieren jetzt entsprechend am Rahmen statt
  ihren gesamten Inhalt zu unterstreichen.

## 2026-09-15 — WP-368: Tag/Nacht-Anzeige in der Situations-Karte der Übersicht

- `Dashboard`-Antwort (`GET /grows/{id}/dashboard`) trägt jetzt `light` (lights_on,
  source, description) — derselbe Wert, den `active_targets()` intern schon für die
  Tag/Nacht-Zielbereiche berechnet, bisher aber verworfen hat.
- Überblickseite: kleines Sonne/Mond-Symbol mit "Tag"/"Nacht" in der Situations-Karte.

## 2026-09-15 — WP-367: Gewonnene Priorität hält über mehrere Automationszyklen

- `automation.engine._resolve_conflicts`: eine Regel, die einen Konflikt um ein Gerät
  gewonnen hat, verteidigt ihren Ausgang jetzt auch dann weiter, wenn sie selbst
  nichts Neues zu befehlen hat (neuer `Skip.HELD`) — vorher konnte eine kontinuierlich
  vorschlagende Regel niedrigerer Priorität (z. B. ein PID-Regler) den Ausgang im
  nächsten Zyklus unwidersprochen zurückdrehen. Behebt die eigentliche Ursache des
  WP-364-Vorfalls am Abluft-Dimmer.

## 2026-09-15 — WP-366: Doppelte "Alle Messwerte"-Links und Datenfluss-Balken entfernt

- "Überblick" (`/`): Links "Alle Messwerte ansehen" (Situations-Karte) und "Alle
  Messwerte" (Aktuelle-Messwerte-Kasten) entfernt — zu viele redundante Wege zur
  Überwachungsseite. Messwert-Kacheln und Mehr → Alle Messwerte bleiben.
- Mehr → Sensoren: den Datenfluss-Balken aus WP-365 wieder entfernt, letzter Messwert
  mit Einheit und Messzeitpunkt bleibt.

## 2026-09-15 — WP-365: Aktuelle Werte und grüne Balken unter Mehr → Sensoren

Die vorhandene Verlauf-Komponente steht jetzt direkt bei jedem Sensor in der
Sensorverwaltung, zusammen mit letztem Messwert, Einheit und Messzeit. Veraltete
Werte werden anhand der konfigurierten Wartezeit markiert. Daten aktualisieren sich
alle 30 Sekunden; Fehler und fehlende Verläufe sind sichtbar. Bearbeiten bleibt
an derselben Stelle. Datenmodell/API unverändert.

`scripts/check.sh frontend` grün, einschließlich 31 Companion-Tests.
Noch nicht deployt oder mit echten Anlagendaten im Browser geprüft.
## 2026-09-15 — WP-364: Geräte-Konflikt-Check erweitert; Produktivumzug auf seed.motherplant.io

- Konflikt-Check `automation.consistency` erfasst jetzt **jede** Kombination aktiver
  Regeln auf demselben Gerät (vorher nur zwei schaltende Regeln) — insbesondere eine
  Schwellwertregel neben einem PID-Regler, der Produktivvorfall am Abluft-Dimmer.
- Der Automatisierungs-Wizard warnt jetzt schon bei den Vorschlägen, wenn ein Gerät
  bereits von einer anderen aktiven Automation gesteuert wird.
- Produktivhost auf WP-362 (Umbenennung) nachgezogen, Domain von `<alte-domain>` auf
  `seed.motherplant.io` umgestellt, alte Docker-Ressourcen aufgeräumt.

## 2026-09-15 — WP-363: Suche im Verlauf, Gerätename fett, Kicker-Texte entfernt

- Neues Suchfeld im Verlauf (`/timeline`): filtert nach Titel und Notiztext.
- Geräteübersicht (`/devices`): Gerätename steht jetzt fett oben, die Rolle (falls
  zugewiesen) darunter — vorher umgekehrt.
- "Überblick" (`/`): Erklärtext "Klima und Geräte arbeiten im Moment innerhalb der
  bekannten Vorgaben." im "alles gut"-Fall entfernt.
- "Überblick": kleine Kicker-Texte über den Kastenüberschriften entfernt ("Gesamtlage",
  "Gerade jetzt", "System", "Nachvollziehbar") — die Überschriften selbst bleiben.

## 2026-09-15 — WP-362: Produktumbenennung sinsemilla.io → AutoFlower

- Gesamtes Repo (Backend, Frontend, Firmware, Edge, Docker/Infra, Skripte, Doku)
  umbenannt: `sinsemilla` → `motherplant`, `Sinsemilla` → `AutoFlower`,
  `SINSEMILLA` → `MOTHERPLANT`. Neue Plattform-URL `app.motherplant.io`,
  Kundeninstanzen `seed-001.motherplant.io` … `seed-999.motherplant.io`.
- Python-Pakete/Verzeichnisse umbenannt: `libs/sinsemilla-camera` →
  `libs/motherplant-camera` (Paket `motherplant_camera`), `edge/camera-node/sinsemilla_edge`
  → `edge/camera-node/motherplant_edge`, `examples/plugins/sinsemilla-example-relay` →
  `examples/plugins/motherplant-example-relay` (Paket `motherplant_example_relay`).
- systemd-Unit `sinsemilla-camera-edge.service` → `motherplant-camera-edge.service`.
- ENV-Var-Präfix `SINSEMILLA_*` → `MOTHERPLANT_*` (u. a. `MOTHERPLANT_MODE`,
  `MOTHERPLANT_TIMEZONE`, `MOTHERPLANT_NODE_MQTT_HOST`, `MOTHERPLANT_BACKUP_S3_*`,
  `MOTHERPLANT_AI_*`). **Kein Kompatibilitäts-Fallback** — bestehende Edge-Installationen
  müssen neu deployt/konfiguriert werden.
- Docker-Compose-Servicenamen, Dockerfile-Kommentare, nginx/mosquitto-Konfiguration,
  `scripts/*.sh` entsprechend angepasst.
- GitHub-Repo-Rename `0x21co/sinsemilla.io` → `0x21co/motherplant.io` steht noch aus
  (diese Session hatte keinen Zugriff mit Repo-Admin-Rechten, nur den Deploy Key zum
  Pushen) — siehe `STATUS.md`.

## 2026-09-15 — WP-361: Messwert-Kacheln, Sidebar-Abstand, Umbenennung "Überblick"

- "Aktuelle Messwerte"-Kacheln füllen jetzt die volle Breite, auch bei weniger als vier
  konfigurierten Messwerten.
- Mehr Abstand zwischen Logo und erstem Navigationspunkt.
- Navigationseintrag "Heute" heißt jetzt "Überblick".

## 2026-09-15 — WP-360: Logo-Schriftzug "AutoFlower"

- Sidebar-Logo zeigt "AutoFlower" statt "AutoFlower", Unterzeile "Grow Companion"
  entfernt. Pflanzen-Icon unverändert. Betrifft nur das Logo, nicht Tab-Titel, KI-Stimme
  im Text oder Doku.

## 2026-09-15 — WP-359: Sichtbarer Kartenrahmen systemweit

- `--border-accent` (Rahmen aller `.card`-Kacheln, Monitor-Karten, Chat-Blasen usw.)
  war identisch mit dem allgemeinen `--border` und dadurch gegen die dunkle
  Kartenfläche fast unsichtbar — Kacheln im ganzen System wirkten flach. Zeigt jetzt
  denselben helleren Ton wie `--border-2`, der an anderen Stellen bereits sichtbar
  eingesetzt wird. Betrifft auch die Heute-Seite (`--concept-line`), die denselben
  Token wiederverwendet.

## 2026-09-15 — WP-358: Alarm-Bestätigung direkt im geführten Durchgang, Suche im Alarmverlauf

- Im geführten Insights-Durchgang bestätigt „Trifft zu" den Alarm jetzt sofort, ohne
  Umweg über `/alerts`. „Noch unklar" bietet die KI-Klärung an, statt zur selben Seite
  zu führen wie „Trifft zu".
- `/alerts`, Reiter „Mit Verlauf": Suchfeld nach Meldungstext oder Alarmtyp.

## 2026-09-15 — WP-357: Geräteverwaltung in die Übersicht integriert

- Bearbeiten, Stilllegen und Löschen eines Geräts stehen jetzt direkt in dessen
  aufklappbarer Karte in der Geräte-Übersicht, zusammen mit Schalten, Rollenzuweisung
  und Protokoll.
- Die technische Ansicht (separate Tabelle) entfällt — sie zeigte dieselben Daten nur
  anders, ohne eigene Funktion.
- „Verwalten" enthält nur noch das Anlegen neuer Geräte.

## 2026-09-15 — WP-356: Neues Heute-Dashboard mit Live-Daten

- Die freigegebene Dashboard-Hierarchie ersetzt die bisherige Startseite.
- Gesamtlage unterscheidet Entwarnung, offene Hinweise, Geräteprobleme, Abweichungen und
  unvollständige Datengrundlage.
- Aktuelle Kernwerte zeigen Zielbereich, Sechs-Stunden-Trend und Mini-Verlauf.
- Geräte und begründete Aktivitäten der letzten 6/12/24 Stunden sind direkt sichtbar.
- Der wichtigste nächste Blick führt weiter in den bestehenden Insights-Lösungsweg.

## 2026-09-15 — WP-355: Neuer Heute-Dashboard-Entwurf

- Klickbares, responsives Mockup unter `/heute-entwurf` mit klar gekennzeichneten
  Beispieldaten ergänzt.
- Gesamtlage, aktuelle Werte, Gerätestatus, begründete Systemaktivitäten und ein
  nächster sinnvoller Beobachtungspunkt in eine ruhige Lesereihenfolge gebracht.
- Produktive Heute-Seite und Steuerungslogik bleiben bis zur Freigabe unverändert.

## 2026-09-15 — WP-354: Pflanzen-Logo statt Foto in der Navigation

Das JPEG-Foto oben links in der Navigation ersetzt durch ein Icon einer kleinen
Pflanze mit zwei Blättern, gezeichnet im gleichen Stil wie die übrigen
Navigations-Icons (Strichzeichnung statt Foto).

## 2026-09-15 — WP-353: Insights führt bis zur Lösung

- `/insights` führt jedes priorisierte Thema sichtbar durch Verstehen, Prüfen und Lösen.
- Weitere offene Punkte bleiben im Hintergrund und sind über eine kompakte Übersicht
  erreichbar.
- Eine kontextbezogene KI-Fläche erklärt den aktuellen Prüfschritt und übergibt das Thema
  an den bestehenden Assistenten.
- Reale Aktionen, Recommendation-Freigaben und Safety-Pfade bleiben unverändert.
- Desktop-, Tablet- und Mobile-Layout sowie deutsche und englische Texte ergänzt.

## 2026-09-14 — WP-352: Geräte-Stärke per Stepper statt Schieberegler

Der Schieberegler auf der Geräte-Seite übernahm Größe und Farbe vom Betriebssystem
statt vom eigenen Design und war auf dem Handy schwer präzise zu treffen. Ersetzt
durch einen Stepper (Minus/Plus-Knöpfe, Zahl antippbar für direkte Eingabe) mit
eigenen Farben und großen Tippflächen.

## 2026-09-14 — WP-351: Ein Gerät nach einem Fehler kurz in Ruhe lassen

Eine Automation ohne eigenen Cooldown (stetige Regler, Spec §20) hat nach einem
gescheiterten Schreibversuch sofort beim nächsten Takt (alle 10 Sekunden) erneut
zugeschlagen — unbegrenzt. Traf das mit einer manuellen Änderung über die
Oberfläche zusammen, kollidierten beide Versuche und scheiterten abwechselnd. Ein
Gerät wird nach einem Fehler jetzt für 45 Sekunden nicht erneut angesteuert,
unabhängig davon, welche Regel oder wer als nächstes etwas ändern will.

## 2026-09-14 — WP-350: Ausschalten setzt jetzt den eigenen Aus-Modus

Beim Ausschalten eines AC-Infinity-Geräts wurde bisher nur die Stärke auf 0
gesetzt, der bisherige Betriebsmodus blieb "manuell an" — das entspricht nicht dem
tatsächlichen Protokoll. Ausschalten setzt jetzt den eigenen Aus-Modus. (Löst für
sich allein nicht die in WP-351 beschriebene Ablehnungsschleife — die lag an
kollidierenden gleichzeitigen Schreibversuchen, nicht am Modus.)

## 2026-09-14 — WP-349: PID hält bei gestuften Geräten nicht mehr fälschlich an

Ein PID-Regler auf einem Gerät mit festen Stufen (z. B. AC-Infinity-Abluft, zehn
Stufen à 10 %) erkannte die geräteseitige Rundung fälschlich als „Befehl kommt nicht
an" und hielt seinen Integrator dauerhaft an — eine bleibende Regelabweichung liess
sich dadurch nie ausregeln. Die Toleranz berücksichtigt jetzt die gemeldete
Schrittweite des Geräts.

## 2026-09-14 — WP-348: Gerätestärke rastet in den tatsächlichen Stufen ein

AC-Infinity-Geräte lassen sich auf Stufe 0–10 einstellen: sichtbare Rastpunkte,
direkt anklickbare Stufenzahlen und kurze Vibration auf unterstützten Endgeräten.
Der Treiber meldet seine Schrittweite; andere Geräte behalten ihre eigene Auflösung.
Schalten beim Ziehen weiterhin erst nach dem Loslassen, wirksame Obergrenze beachten.

## 2026-09-14 — WP-345: Regel-Vorschlag legt nicht mehr mehrfach dieselbe Regel an

Ein „Regel fehlt"-Vorschlag konnte bei jedem Annehmen erneut eine (deaktivierte)
Automation für dasselbe Gerät anlegen, weil nirgends geprüft wurde, ob schon eine
bestand. Beide Ursachen behoben: der Vorschlag entsteht nach dem Annehmen/Ausführen
nicht erneut, und das Anlegen selbst prüft jetzt vorher, ob die Regel schon existiert.

## 2026-09-14 — WP-330: Veraltete Regel-Vorschläge verschwinden automatisch

Ein Regel-Vorschlag, dessen Grund inzwischen entfallen ist — zum Beispiel weil die
fehlende Regel von Hand angelegt wurde —, bleibt nicht mehr endlos als offene Empfehlung
stehen. Der nächste Hintergrundlauf zieht ihn automatisch zurück (neuer Status
„superseded", nur intern).

## 2026-09-14 — WP-342: AC-Infinity behält den zuletzt gesetzten Wert über einen Neustart

Nach einem Neustart des Backends zeigte ein AC-Infinity-Gerät immer „aus/0 %", auch wenn
es tatsächlich weiterlief — der Treiber hatte kein Gedächtnis über einen Neustart hinweg.
Er übernimmt jetzt den zuletzt selbst gesetzten Wert aus der Datenbank. Eine Änderung
direkt in der AC-Infinity-App bleibt weiterhin unsichtbar, das lässt sich technisch
nicht lösen (die Cloud bietet keinen Weg, den tatsächlichen Zustand abzufragen).

## 2026-09-14 — WP-341: Geräte-Seite — Stärke per Schieberegler

Justierbare Geräte lassen sich jetzt frei per Schieberegler einstellen, nicht mehr nur
über die festen Sprünge 0/50/100 %. Geschaltet wird erst beim Loslassen, nicht bei jeder
kleinen Bewegung.

## 2026-09-14 — WP-340: AC-Infinity AI+ — minimales Payload statt vollständigem Einstellungssatz

Die neue Protokollierung (WP-339) zeigte den tatsächlichen Fehlercode (`999999`) und das
gesendete Formular — damit liess sich in der Community der Referenzquelle eine aktuelle,
unabhängig bestätigte Ursache finden: AC Infinitys Cloud verwirft ein zu grosses
Einstellungsformular beim Schreiben, meldet aber trotzdem HTTP 200. Der Treiber schickt
jetzt nur noch die Felder, die wirklich zur Stärkeänderung gehören.

## 2026-09-14 — WP-339: AC-Infinity-Anfragen werden bei Ablehnung protokolliert

Zwei Korrekturen am AI+-Controller-Protokoll haben eine gemeldete Ablehnung nicht
beheben können. Statt einer dritten Vermutung protokolliert das Backend jetzt bei jeder
abgelehnten AC-Infinity-Anfrage die gesendeten Felder und die volle Antwort (Passwörter
ausgenommen) — für eine Diagnose anhand echter Daten statt weiterer Annahmen.

## 2026-09-14 — WP-338-Nachbesserung: AI+-Controller erzwang fälschlich den Betriebsmodus

Der WP-338-Fix half, reichte aber nicht: der Treiber hatte beim Setzen der Lüfterstärke
den Betriebsmodus eines AI+-Controllers immer fest auf „manuell" überschrieben, statt
ihn so zu lassen, wie er in der AC-Infinity-App eingestellt ist — das führte zu einer
neuen Ablehnung durch die Cloud. Behoben: nur noch die Stärke selbst wird geändert.

## 2026-09-14 — WP-335: KI-Empfehlung für justierbare Geräte

Wenn die Luftfeuchte gerade ausserhalb des Zielbands der laufenden Phase liegt und ein
wirklich justierbares Gerät (kein reiner An/Aus-Schalter) dafür infrage kommt, schlägt
die Anlage jetzt eine befristete, proportional zur Abweichung bemessene
Stärke-Anpassung vor — wie jede andere Empfehlung über „Freigeben & ausführen"
bestätigt, keine automatische Dauerregel.

## 2026-09-14 — WP-338: AC-Infinity AI+/Outlet-AI-Controller unterstützt

Neuere AC-Infinity-Controller (AI+, Outlet AI/AI+) sprechen ein anderes Cloud-Protokoll
als die ältere 69-Pro-Baureihe und lehnten das Setzen der Lüfterstärke bisher mit einer
nichtssagenden Fehlermeldung ab. Der Treiber erkennt jetzt automatisch, welche
Controller-Generation vorliegt, und nutzt den passenden Weg — ohne dass in der
Geräteeinrichtung etwas geändert werden muss.

## 2026-09-14 — WP-337: AC-Infinity-Gerät wirklich erreichbar (zwei Verdrahtungsfehler behoben)

Trotz WP-336 blieb ein AC-Infinity-Gerät in der Praxis nicht erreichbar. Ursache waren
zwei Fehler in der internen Verdrahtung, nicht in der Cloud-Logik: der Treiber bekam
beim echten Start nie Zugriff auf die Datenbank mit dem AC-Infinity-Konto, und sein
eigener HTTP-Client wurde unbemerkt durch den allen Treibern gemeinsamen MQTT-Client
ersetzt. Beide Fehler behoben, mit Tests, die den echten Aufbauweg abdecken.

## 2026-09-14 — WP-336: AC-Infinity-Gerät nicht mehr fälschlich „nicht online"

Ein frisch eingerichtetes AC-Infinity-Gerät liess sich in der Praxis nicht justieren —
die Erreichbarkeitsprüfung verliess sich auf ein Cloud-Feld, dessen Bedeutung sich als
nicht zuverlässig bestätigt herausstellte. Ein Controller, der im AC-Infinity-Konto
gefunden wird, gilt jetzt als erreichbar, unabhängig von diesem Feld.

## 2026-09-14 — WP-332–334: AC-Infinity-Lüftersteuerung einsatzbereit

Ein zentrales AC-Infinity-Konto (E-Mail/Passwort, einmal fürs ganze System statt je
Gerät) lässt sich unter „Einstellungen" → „System" einrichten und prüfen. Ein neuer
Gerätetreiber (`driver_type = "ac_infinity"`) steuert darüber die Lüfterstärke von
Abluft, Umluft und Luftbefeuchter am AC-Infinity-Controller — Ein/Aus bleibt weiterhin
über die Steckdose. Ein Controller-Port wird wie jedes andere Gerät unter „Geräte"
angelegt; die Cloud-Controller-Liste zum Nachschlagen der nötigen Werte steht direkt im
Konto-Formular.

## 2026-09-14 — WP-331: Startseite beginnt mit den Messwerten

Der redundante Zustandssatz ("Dein Grow braucht Aufmerksamkeit"/"Alles sieht gut aus")
ist von der Startseite verschwunden — dieselbe Information zeigen die Messwert-Kacheln
bereits farbig an. Die Seite beginnt jetzt mit den Messwerten: bei mehreren Zonen steht
nur eine aufgeklappt (die mit einer Auffälligkeit, sonst die erste), der Rest lässt
sich per Klick aufklappen. Danach folgen die empfohlenen Handlungen, dann Verlauf der
letzten 24 Stunden mit Timeline, Geräten und Klimastabilität an der Seite.

## 2026-09-14 — WP-329: Dunkles Grün-Cockpit-Farbschema

Die Oberfläche verwendet jetzt die dunkle Fassung des Mockup-Farbschemas: Anthrazit-
Canvas mit aufgehellten Flächenstufen für Karten, ein einzelner Waldgrünton für Marke,
Auswahl, Handlung und positive Zustände, Ocker für Warnungen und Korallrot für
kritische Befunde. Ersetzt die zuvor kurzzeitig live gestandene, wieder
zurückgenommene helle Fassung (WP-327) und davor die Blaugrau-violette
Pastellpalette (WP-322-324).

## 2026-09-14 — WP-328: Ein-Klick „Freigeben & ausführen"

Ab Autonomie-Level 3 zeigt eine Empfehlung mit Schaltvorgang auf `/insights` jetzt
einen einzigen Knopf „Freigeben & ausführen" statt der bisher zwei getrennten Schritte
„Annehmen" und (nach Neuladen) „Ausführen".

## 2026-09-14 — WP-319: Messwert-Kacheln der Startseite hinter „Details"

Zonen ohne Auffälligkeit auf der Startseite zeigen ihre Messwert-Kacheln jetzt
standardmässig eingeklappt hinter „N Messwerte, alle im Zielbereich". Ein Wert
ausserhalb des Zielbereichs bleibt weiterhin sofort sichtbar, ohne aufzuklappen.

## 2026-09-14 — WP-326: Regelvorschlag im KI-Chat erklärbar

„Frag AutoFlower dazu" auf einer Empfehlungskarte mit Regelvorschlag stellt jetzt
gezielt die Frage, was die vorgeschlagene Regel bewirken würde — und der Assistent
bekommt den Regel-Entwurf (`proposed_rule`/`proposed_rule_line`) erstmals mit in seinen
Kontext, statt ihn nur aus der Begründung zu erahnen.

## 2026-09-14 — WP-325: Pflanzenlogo wiederhergestellt

Neben AutoFlower steht wieder das vorhandene Pflanzenlogo aus
`frontend/public/motherplant-logo.jpeg` anstelle des generischen Sprout-Symbols.

## 2026-09-14 — WP-324: Blaugrau-violettes Pastell-Cockpit

Die freigegebene Pastellpalette ersetzt die bisherige Farbgebung im Test-Branch.
Mittleres Blaugrau und helle Instrumentenflächen erhalten die Cockpit-Kontraste;
Lavendel, Petrol, Ocker und Beerenrot differenzieren Auswahl und Zustände.

## 2026-09-14 — Dunkles Insights-Cockpit und neues Sprout-Zeichen (WP-323)

Die Oberfläche nutzt jetzt Anthrazit und Schiefer als Grundfarben, Bitcoin-Orange für
Marke, Navigation und Handlungen sowie Türkis für Daten und positive Zustände. Insights
zeigt offene Punkte zuerst in kompakten Instrumenten und klar getrennten Signalkarten;
die lange Erklärung zur Datengrundlage ist aufklappbar. In der Seitenleiste ersetzt das
zweiblättrige Linien-Symbol das alte JPEG-Logo.

## 2026-09-14 — Geräteübersicht nach Variante A und neue helle Farbpalette (WP-322)

„Geräte“ ist jetzt direkt in der Hauptnavigation erreichbar. Die Standardansicht zeigt
zuerst, wie viele Geräte an, aus, nicht erreichbar oder bewusst deaktiviert sind, und
danach jedes Gerät als ruhige Zeile mit Leistung, letzter Änderung und Aktualität.
Bedienung, Rollen, technische Ansicht, Verwaltung und Protokoll bleiben erreichbar.
Die nach weiteren Mockups ausgewählte Oberfläche verwendet einen gedämpften rauchgrünen
Mittelgrund, eine dunkle Graphit-Navigation und einen deutlich abgesetzten aktiven
Menüpunkt. Ein dunkleres Grün markiert positive Zustände, Terrakotta die Warnungen.
Der Kontrast wurde nach dem Test weiter verstärkt: Der Mittelgrund ist dunkler, Karten
haben klare Konturen, und die Messwertinstrumente unter „Heute“ verwenden vollständig
getönte Grün-, Gelb- oder Rotflächen statt eines kleinen Farbpunkts allein.

## 2026-09-14 — Startseite zeigt jetzt zuerst Warnung/Empfehlung, dann erst Messwerte (WP-318)

Die Startseite begann bisher mit rohen Messwert-Kacheln; eine offene Warnung oder
Empfehlung war dort gar nicht zu sehen, nur auf "Insights". Jetzt steht direkt unter dem
Zustandssatz eine Karte mit dem jeweils dringendsten Punkt (Alarm, sonst Empfehlung,
sonst Nacht-Feuchte, sonst ein Insight), die Messwert-Kacheln folgen danach. Erster
Schritt eines grösseren geplanten Redesigns (weitere Schritte als WP-319/320/321
vorgemerkt).

## 2026-09-13 — "KI-Regelbetrieb" heisst jetzt "Regel-Assistent", "Erweiterte Regeln" jetzt "Regeln" (WP-317)

Beide Namen versprachen mehr, als die Funktion hält: "KI" täuschte Intelligenz vor, die
es nicht gibt (rein deterministisch berechnete Regeln), und "erweitert" verglich mit
etwas, das es so nicht mehr gibt (die manuelle Regelseite ist längst die einzige, keine
Zusatzstufe zu einer einfacheren). Reine Umbenennung, keine Verhaltensänderung.

## 2026-09-13 — Dashboard zeigt jetzt, welche Geräte an und welche aus sind (WP-316)

Das Dashboard hatte bisher keine Geräteübersicht — der An/Aus-Zustand stand nur auf
`/devices`. Neue Karte zeigt alle Geräte mit Zustandspunkt (grün an, grau aus, rot/gelb
bei Störung), Leistung in Prozent bei gedimmten Geräten, und einen Link zur vollen
Gerätesteuerung.

## 2026-09-13 — Logikprüfung stürzte bei einer alten Phase mit 500 ab (WP-315)

Der Knopf "Regelsatz prüfen" (Logikprüfung, WP-298) schlug fehl, wenn eine Phase einen
alten, nicht mehr lesbaren Lichtplan-Wert trug (z. B. aus der Zeit vor der heutigen
Eingabeprüfung). Behoben — eine unlesbare Angabe zählt jetzt wie überall sonst als
"kein Lichtplan", statt die Prüfung abstürzen zu lassen.

## 2026-09-13 — Menü aufgeräumt: Systemzustand weg, Benachrichtigungen eigener Reiter (WP-314)

"Systemzustand" ist weg — die einzige Zusatzinfo, die nicht schon anderswo stand
(welche Sensoren an einem Knoten hängen), steht jetzt direkt bei den Sensoren.
"Benachrichtigungen" führt jetzt auf einen Reiter, der auch so heisst, statt auf
"System" mit Passwort, Nutzern und mehr gebündelt. Neuer Menüpunkt "Alarme" führt
direkt zur Alarmliste. "Erlaubte Bereiche je Gerät" (Sicherheit) erklärt jetzt, was
die Prozentzahl bedeutet.

## 2026-09-13 — Gelöschte Nodes kamen zurück: Broker-Konto überlebte das Löschen (WP-313)

Ein gelöschter Node meldete sich wieder, wenn er physisch noch lief — sein
Broker-Konto überlebte das Löschen, weil nur die Datenbankzeile entfernt wurde. Jetzt
wird das Broker-Konto beim Löschen mit entzogen, genau wie beim expliziten
Token-Entzug.

## 2026-09-13 — Stillgelegte Thermal-Knoten identifiziert, Löschen bereit (WP-304)

Keine Code-Änderung: die vier vom Benutzer genannten Knoten (`node-Thermal-CAM`,
`node-IRC`, `node-cams3-5mp`, `node-ircam-dev`) sind reale, historische Zeilen aus
dem zurückgebauten Thermal-Feature auf `site-001`, offline und ohne angehängte
Sensoren/Geräte/Kameras — sauber löschbar über die vorhandene Knoten-Löschfunktion.
Die Ausführung wartet auf eine erneute Bestätigung, da ein Datenbank-Schreibzugriff
ohne anwesenden Benutzer blockiert wird.

## 2026-09-13 — KI-Betrieb-Seite: "Das fehlt noch" führt jetzt zur Lösung (WP-311)

Fehlt für den KI-Regelbetrieb noch ein Gerät, ein Sensor oder eine Sicherheitsgrenze,
verlinkt die Seite jetzt direkt dorthin, wo sich das beheben lässt, statt nur den
Fliesstext zu zeigen. Die Automatikstufe hat einen "ändern"-Link direkt zur richtigen
Einstellung.

## 2026-09-13 — "Grow verwalten" und "Grow einstellen" zusammengeführt (WP-305, WP-307)

Nur noch ein Menüpunkt: "Grow verwalten" (vorher zusätzlich "Grow-Einstellungen" und
"Zielbereiche bearbeiten" als eigene Einträge). Zielbereiche stehen jetzt direkt auf
der Seite, statt an zwei verschiedenen Stellen zu erscheinen; Phasen, Zonen und
Lichtplan bleiben von dort aus einen Klick entfernt.

## 2026-09-13 — Lichtplan lief gegen UTC statt Ortszeit (WP-310)

Auf Cloud-Instanzen (`scripts/instance.sh`) kam die Zeitzone bisher von der
Cloud-Maschine selbst, nicht vom Standort der Anlage — ein Lichtplan "an 18:00" griff
dadurch zwei Stunden zu spät. Behoben: Standard jetzt `Europe/Berlin`, überschreibbar.
Ausserdem: Dashboard, Prognosen, Climate Stability Score und Reports werteten "ist es
gerade hell" ebenfalls gegen die Server-Zeitzone statt gegen die konfigurierte Ortszeit
aus — die eigentliche Geräteschaltung war davon nicht betroffen, jetzt sind alle
Ansichten konsistent.

## 2026-09-13 — "Geräte" heisst jetzt "Schaltbare Geräte", "Knoten" besser erklärt (WP-308, WP-309)

Der Menüpunkt "Geräte" heisst jetzt "Schaltbare Geräte" — klarer, dass es um Dinge
geht, die man schaltet, nicht nur misst. Die Knoten-Seite erklärt jetzt ausdrücklich
den Zusammenhang zu Sensoren ("ohne Knoten kein Sensormesswert") und wieso Kameras
keinen gewöhnlichen Knoten brauchen.

## 2026-09-13 — Monitoring: verständlicherer Satz für "im Zielbereich" (WP-303)

Der Satz "2 von 3 Messgrössen liegen im Zielbereich. Eine weitere ist ohne Sensor."
zählte eine fehlende Grösse zweimal. Jetzt: "Alle 2 gemessenen Zielgrössen liegen im
Zielbereich. Für eine weitere Zielgrösse fehlt noch ein Sensor." — und ein veralteter
Messwert bekommt jetzt ebenfalls einen eigenen, klaren Satz statt stillschweigend
mitgezählt zu werden.

## 2026-09-13 — Timeline: Reiter für automatisierte und selbst hinzugefügte Ereignisse (WP-302)

Die Timeline lässt sich jetzt nach "Alle", "Automatisiert" und "Von dir" filtern —
Bewässerung und andere eigene Einträge getrennt von dem, was Regeln, der AI-Modus
oder das System ausgelöst haben.

## 2026-09-13 — Standard-Zielwerte auf Luftfeuchtigkeit, Temperatur, VPD verengt (WP-301)

Neue Grows (und neu angewendete Phasenvorlagen) bekommen standardmässig nur noch
Zielwerte für Luftfeuchtigkeit, Temperatur und VPD — Substratfeuchte, PPFD, CO2, EC
und pH kamen bisher automatisch mit, obwohl die wenigsten Anlagen die dafür nötige
Sensorik haben. Wer sie braucht, legt sie selbst unter "Zielbereiche bearbeiten" an.
Die VPD-Zielbänder je Wachstumsstufe wurden ausserdem auf reelle Werte umgestellt
(0,5–0,8 kPa für Stecklinge/Keimlinge bis 1,3–1,5 kPa in der späten Blüte).

## 2026-09-13 — Automatisierungs-Wizard: geführte Regel-Vorschläge (WP-299)

Neuer Knopf "Automatisierungs-Wizard" auf der Regelseite: schlägt anhand des
Wachstumsstadiums, seiner Zielwerte und der schon konfigurierten Geräte einen
Regelsatz mit sinnvollen Standardwerten vor (dieselbe Herleitung wie der
AI-Modus). Vorschläge lassen sich abwählen, umbenennen und bei Schwellenwert-
Regeln in den Ein-/Ausschaltwerten anpassen, bevor sie als gewöhnliche,
weiterhin frei bearbeitbare Regeln übernommen werden.

## 2026-09-13 — Logikprüfung über Regeln, Sicherheitsgrenzen und Lichtpläne (WP-298)

Neuer Knopf "Regelsatz prüfen" auf der Regelseite: prüft alle Regeln eines
Grows zusammen mit den Sicherheitsgrenzen und den Lichtplänen der Phasen —
unabhängig vom aktuellen Messwert. Meldet u. a. Regeln auf demselben Gerät, die
sich nicht zuverlässig kombinieren (die WP-296/297-Falle), Zielwerte jenseits
der Sicherheitsgrenzen und auffällig knappe Hysterese-Abstände.

## 2026-09-13 — Zweite Bedingung kann jetzt auch ODER fürs Einschalten (WP-297)

Die zweite Bedingung einer Regel lässt sich jetzt wahlweise mit UND oder mit
ODER fürs Einschalten verknüpfen (die Ausschalt-Richtung dreht sich automatisch
mit). Anlass: ein Ablüfter, der sowohl bei hoher Feuchte **als auch** bei reiner
Hitze ohne hohe Feuchte kühlen soll — mit der bisherigen UND-Verknüpfung (WP-296)
wäre er bei reiner Hitze stumm geblieben. Zwei getrennte Regeln für dasselbe
Gerät lösen das nicht zuverlässig (siehe WP-296) — deshalb bleibt es eine
Bedingung mit wählbarer Verknüpfung, nicht zwei Regeln.

## 2026-09-13 — Zwei Bedingungen in einer Regel: UND fürs Einschalten, ODER fürs Ausschalten (WP-296)

Eine Regel kann jetzt eine zweite Messgröße verlangen — z. B. "Ablüfter nur an,
wenn Luftfeuchte **und** Temperatur beide zu hoch sind". Sobald eine der beiden
wieder im grünen Bereich ist, schaltet das Gerät aus, ohne dass dafür eine zweite
Regel nötig wäre (zwei getrennte Regeln auf demselben Gerät hätten das nicht
zuverlässig geschafft — eine unveränderte Bedingung meldet sich in der bisherigen
Engine gar nicht erst).

## 2026-09-13 — Statuspunkt bedeutet jetzt überall dasselbe (WP-295)

Der grün/graue Punkt bei "Erweiterte Regeln" zeigte bisher nicht, ob ein Gerät
läuft, sondern ob die Regel gerade auslösen würde — grau auch dann, wenn das Gerät
tatsächlich lief (etwa im Cooldown nach dem Einschalten). Er zeigt jetzt denselben
echten Gerätezustand wie auf der Geräteseite; die Information "würde die Regel
jetzt greifen" steht daneben als eigene, beschriftete Zeile. Deaktivierte Regeln
sind jetzt explizit als "· deaktiviert" markiert.

## 2026-09-13 — Jedes Gerät zeigt jetzt seinen Stand und sein Schaltprotokoll (WP-294)

Auf der Geräteseite lässt sich jede Karte aufklappen und zeigt dann: den genauen
aktuellen Zustand (Ausgang, Leistung, Gesundheit, zuletzt gesehen, letzte Änderung)
sowie ein Protokoll der letzten tatsächlichen Schaltungen dieses einen Geräts — wer
oder was geschaltet hat, wann, warum, und mit welchem Ergebnis. Bisher musste man
dafür entweder das grow-weite Protokoll durchsuchen oder direkt in der Datenbank
nachsehen.

## 2026-09-13 — Shelly-Anzeige zeigt kein falsches "An" mehr, wenn das Gerät verstummt (WP-293)

Die Oberfläche konnte eine Shelly-Schaltsteckdose weiter grün ("An") zeigen, obwohl
sie tatsächlich aus bzw. nicht erreichbar war: verliert das Gerät abrupt Strom oder
Netz, meldet der Broker das oft erst mit deutlicher Verzögerung (oder gar nicht)
über das Last-Will-Topic — bis dahin galt der letzte bekannte, dann falsche Zustand
unverändert als gültig. Der Treiber fragt den tatsächlichen Zustand jetzt bei jeder
Health-Prüfung (alle 30 s) aktiv beim Gerät nach, statt sich allein auf das Last-Will
zu verlassen — ein falscher Cache-Wert korrigiert sich damit von selbst, und ein
Gerät, das gar nicht mehr antwortet, gilt jetzt zuverlässig als nicht erreichbar.
Ausgerollt und auf `site-001` live bestätigt (2026-09-13).

## 2026-09-12 — „Frag den Assistenten dazu" funktioniert jetzt wirklich (WP-291)

Der Knopf auf Insight-, Empfehlungs-, Prognose- und Bildkarten öffnete bisher nur die
leere Assistenten-Seite (bei Prognosen und Bildern gab es ihn noch gar nicht). Jetzt
übergibt er eine passende, vorbelegte Frage und einen Bezug auf genau diesen
Datensatz — der Assistent kennt damit dessen Zahlen und Belege, ohne dass man sie
selbst wiederholen muss. Ist kein Sprachmodell eingerichtet, sagt der Assistent das
jetzt auch bei einem solchen Bezug ehrlich, statt eine allgemeine Floskel zu zeigen.

## 2026-09-12 — Shelly-Steckdose lässt sich jetzt auch auf den bereits geltenden Zustand schalten (WP-290)

Ein Schaltbefehl auf eine Shelly-Steckdose scheiterte, wenn der angeforderte
Zustand bereits der aktuelle war (z. B. „aus" auf eine bereits ausgeschaltete
Steckdose) — das Gerät bestätigt einen solchen No-op nicht mit einer neuen
Statusmeldung, worauf der Treiber aber wartete. Echtes Ein-/Ausschalten war davon
nicht betroffen. Am echten Gerät auf `site-001` gefunden und behoben; noch nicht
auf `site-001` ausgerollt.

## 2026-09-12 — Shelly-Steckdose auf einer Cloud-Instanz: Workaround dokumentiert, sauberer Fix als WP-289 geplant

Eine Shelly-Steckdose, die statt an den lokalen Hub an eine Cloud-Instanz
angeschlossen wird, bleibt dort ohne Weiteres unerreichbar — Cloud-Instanzen
verlangen Broker-Zugangsdaten, die der Shelly-Treiber bisher nur für den lokalen Hub
(anonymer Zugang) vorgesehen hat. `docs/DEVELOPMENT.md` beschreibt jetzt einen
Übergangsweg über den Dienst-Account der Instanz. Ein eigener, auf das jeweilige
Gerät beschränkter Zugang folgt mit WP-289.

## 2026-09-12 — USB-Kamera funktioniert wieder im Produktionsbetrieb (WP-092)

Die Kamera kann ihre Gerätedateien nun in einem eigenen privaten Verzeichnis anlegen.
Damit funktionieren Erkennung und Aufnahmen auch nach Container-Neuerstellung ohne
root-Server. Fehlende Zugriffsrechte werden nicht mehr als „Kamera nicht gefunden“
ausgegeben. Auf dem lokalen Hub mit einer Logitech BRIO geprüft und ausgerollt.

## 2026-09-12 — Update wartet nicht mehr blind auf 127.0.0.1 (WP-287)

`install.sh` und `update.sh` warteten beim Neustart fest auf `127.0.0.1`, egal welche
`BIND_ADDRESS` in der `.env` eingetragen war. Auf Anlagen mit einer LAN-Adresse meldete
das Update deshalb garantiert „Backend antwortet nicht", obwohl es längst lief. Beide
Skripte prüfen jetzt die tatsächlich konfigurierte Adresse.

## 2026-09-12 — Geräteschaltungen erscheinen in der Grow-Timeline (WP-283)

Tatsächlich ausgeführte Ein-, Aus- und Prozent-Schaltungen stehen jetzt gemeinsam mit
Bewässerungen, Fotos und Notizen in der Timeline. Jeder Eintrag nennt das Gerät, den
bestätigten Ausgang und die Begründung beziehungsweise Automation. Fehlgeschlagene,
blockierte oder wirkungslose Schaltanforderungen bleiben im Audit-Protokoll und werden
nicht als ausgeführte Schaltung dargestellt.

## 2026-09-12 — Der leere „Geräte"-Reiter in den Einstellungen ist entfernt (WP-284)

In den Einstellungen gab es einen Reiter „Geräte", der anklickbar war, aber nie einen
Inhalt zeigte (Rest aus WP-147). Er ist jetzt entfernt — Geräte anlegen bleibt unter
„Hardware", Geräte schalten weiterhin unter `/devices`.

## 2026-09-12 — Geräte gehören jetzt zu Hardware, Betriebsart zu Grow (WP-285)

Der Menüpunkt „Sensoren & Kameras" heisst jetzt „Sensoren, Kameras & Geräte anlegen"
und sagt damit, was er schon konnte. Der Menüpunkt „Geräte" (Schalten, Rollen) ist von
„Automation" nach „Hardware" gewandert — die Regelung von Geräten bleibt weiterhin bei
„Automation". Der Schalter für „beobachtet nur / beobachtet und steuert" steht jetzt
unter „Grow-Einstellungen" statt unter „Benachrichtigungen". Der Menüpunkt „Alle
Einstellungen", der nichts zeigte, was nicht schon anderswo verlinkt war, ist entfernt.

## 2026-09-12 — Kundeninstanzen einer Cloud-Maschine kommen nach einem Neustart einzeln wieder hoch (WP-280)

Bislang war ungeprüft, ob eine Kundeninstanz einen Neustart der Cloud-Maschine
genauso sauber übersteht wie eine lokale Anlage (WP-277). Der bestehende
Wiederherstellungsweg für den Kantenproxy startet jetzt zusätzlich jede
Instanz einzeln neu, ohne dass ein Problem bei einer Instanz die anderen
aufhält.

## 2026-09-12 — Kantenproxy einer Cloud-Maschine übersteht Host-Neustart automatisch (WP-279)

Nach einem Neustart einer Cloud-Maschine kam der Kantenproxy zwar wieder hoch,
war aber für keine der darauf laufenden Kundeninstanzen mehr erreichbar. Eine
neue systemd-Unit stellt die Verbindung jetzt automatisch wieder her.

## 2026-09-12 — Knoten lassen sich über die Oberfläche auf einen anderen Hub umziehen (WP-276)

Ein Knoten, der schon an einem anderen Hub eingerichtet war, ließ sich bisher
nicht ohne technischen Eingriff wieder zum Melden bringen. Im Knoten-Assistenten
gibt es jetzt einen Knopf, der ihm frische Zugangsdaten für den Broker ausstellt
und direkt auf ihn schreibt.

## 2026-09-12 — Frisch geflashte Boards und USB-Kameras werden wieder erkannt (WP-275)

Der Hub konnte sich beim allerersten Zugriff auf ein neues Board oder eine neue
USB-Kamera nicht mehr selbst die dafür nötige Gerätedatei anlegen und meldete
„kein Zugriff", obwohl alle Berechtigungen korrekt gesetzt waren. Behoben.

## 2026-09-12 — TLS-Proxy übersteht Container-Neuerstellung ohne manuellen Neustart (WP-278)

Nach einem Update, einem Restore oder einem Host-Neustart konnte der lokale
TLS-Proxy hängen bleiben und 502 liefern, weil er die Adresse von Frontend/
Backend nur beim eigenen Start nachschlug. Er schlägt jetzt bei jeder Anfrage neu
nach, erkennt also automatisch, wenn einer der beiden Container eine neue
Adresse bekommen hat.

## 2026-09-12 — Lokale Installation startet nach einem Host-Neustart automatisch (WP-277)

Ein Neustart des Hub-Rechners (Reboot, Stromausfall, Docker-Neustart) bringt den
kompletten Stack jetzt selbstständig wieder hoch — vorher konnte er auf „beendet"
stehen bleiben, wenn Datenbank oder andere Dienste beim ersten Versuch noch nicht
bereit waren. `scripts/install.sh` richtet dafür automatisch eine systemd-Unit
ein.

## 2026-09-12 — Externe Shelly-Zustandsänderungen erreichen das Regelwerk (WP-281)

Die regelmäßige Geräteprüfung übernimmt jetzt neben dem Online-Status auch den
tatsächlichen Schaltzustand. Wird eine Shelly am Taster oder außerhalb der Anwendung
geschaltet, arbeitet eine Hysterese-Regel nicht länger mit einem veralteten Zustand und
meldet dadurch fälschlich „Zielzustand bereits erreicht“.

## 2026-09-11 — Thermal-Feature (Wärmebildkamera) vollständig entfernt (WP-274)

Die Wärmebild-Unterstützung (Thermalsensor anlegen, Rohaufnahmen, die vier
Kennzahlen `canopy_temp_p50/p90`, `thermal_spread`, `hotspot_area`, die
RGB-/Thermal-Kopplung aus WP-273) ist komplett zurückgebaut — die Kopplung blieb
ohne echte optische Kalibrierung eine zu ungenaue Näherung. Bereits angelegte
Thermalsensoren und ihre Aufnahmen werden beim nächsten Update entfernt. Ein
physisch angeschlossener Sensor bleibt unbeeinflusst, sendet aber ins Leere.

## 2026-09-11 — Thermal-Kennzahlen zählen Topf und Zeltwand nicht mehr mit, wenn eine RGB-Kamera in der Zone hängt (WP-273)

**Zurückgenommen durch den Eintrag direkt darüber (WP-274).**

`canopy_temp_p50/p90`, `thermal_spread` und `hotspot_area` rechnen jetzt nur noch über
die als Pflanze erkannte Fläche, sobald eine RGB-Kamera ein zeitlich passendes Bild
derselben Zone liefert — der bereits vorhandene Kopplungsmechanismus (WP-250) ist jetzt
angeschlossen. Ohne eine solche Kamera (reines Thermal-Setup) rechnen die Kennzahlen
unverändert über die gesamte Matrix weiter, jetzt aber nachvollziehbar als solche
markiert statt verschwiegen.

## 2026-09-11 — Kamera-Nachtruhe funktioniert jetzt zuverlässig über einen Neustart hinweg (WP-272)

Eine Kamera mit eingerichteter Nachtruhe nahm nach einem Neustart des Edge-Node-Diensts
weiter Bilder auf, auch mitten in der Nachtruhe — sie wurde nur übernommen, wenn sich
die Einstellung seit dem letzten bekannten Stand änderte, und nach einem Neustart war
der letzte bekannte Stand bereits der aktuelle. Behoben und auf dem betroffenen Gerät
ausgerollt.

## 2026-09-11 — Insights zeigen jetzt Prognosen und lassen sich bewerten (WP-244)

`/insights` zeigt jetzt auch Prognosen (WP-243) — mit Trend, Unsicherheitsband und
Zielzeitpunkt, ohne dass sie etwas vorschlagen. Insights lassen sich zudem als
„hilfreich" oder „nicht hilfreich" bewerten, mit optionalem Kommentar — getrennt vom
bisherigen „Gesehen", das nichts über den Wert eines Hinweises aussagt.

## 2026-09-11 — Prognosen und Selbstbenotung, technischer Unterbau (WP-243)

Neuer, rein rechnerischer Baustein der Pflanzenintelligenz: die Anlage sagt jetzt für
Messgrössen mit aktivem Zielband voraus, ob sie in einer Stunde ihr Band verlassen
werden, und prüft eine Stunde später automatisch, ob das stimmte. Kein Textmodell ist
an dieser Bewertung beteiligt. Noch ohne eigene Oberfläche — die kommt mit WP-244.

## 2026-09-11 — Node-Signal jetzt auch in der Überwachung (WP-270)

Auf `/ueberwachung` zeigt die „Messdetails"-Ausklappung jeder Messgrössen-Karte jetzt
zusätzlich, wann sich der liefernde Sensor zuletzt gemeldet hat, und dasselbe
24-Stunden-Balkendiagramm wie unter „Knoten" — für genau diese Grösse, nicht für den
ganzen Node.

## 2026-09-11 — KI schlägt fehlende Regeln vor (WP-265)

Die Anlage erkennt jetzt selbst, wenn für ein eingerichtetes Gerät eine sinnvolle
Regel fehlt (z. B. Abluft, die nachts nicht auf zu hohe Temperatur reagiert), und
schlägt sie unter „Verstehen statt nur messen" als Empfehlung vor — mit Vorschau, was
sie täte. Annehmen legt sie deaktiviert unter „Automation" an; erst eine bewusste
Aktivierung schaltet wirklich. Empfehlungen lassen sich dort jetzt ausserdem
tatsächlich annehmen/ablehnen/ausführen — vorher war die Seite reine Anzeige.

## 2026-09-11 — Regeln für eine ganze Rolle statt nur ein Gerät (WP-267)

Der Regel-Editor kann jetzt statt eines einzelnen Geräts auch „alle Geräte einer
Rolle" als Ziel — zwei Abluftventilatoren mit derselben Rolle lassen sich damit über
eine Regel schalten, unabhängig voneinander, und ein später hinzugefügtes drittes
Gerät wird automatisch mitgeschaltet, ohne die Regel zu ändern.

## 2026-09-11 — Regel-Editor: Automationen vollständig über die Oberfläche (WP-264)

`/automations` erlaubt jetzt, eine Schwellenregel vollständig über die Oberfläche
anzulegen, zu ändern und zu löschen — „Wenn Messgrösse in Zone einen zu hohen/
niedrigen Wert hat, schalte Gerät an/aus (oder stelle einen Prozentwert)". Eine
Vorschau zeigt vor dem Speichern, ob die Regel jetzt ausgelöst hätte; die Liste zeigt
laufend, welche Regel gerade greift und warum eine andere gerade nicht greift.

## 2026-09-11 — Überwachung für Nutzer ohne Vorwissen (WP-268)

`/ueberwachung` folgt nach der visuellen Abnahme einem vollständig neuen Kartenentwurf.
Aktueller Messwert und 24-Stunden-Anteil stehen gross im Blickfeld, der Sollbereich direkt
dazwischen. Der unbeschriftete Positionsbalken ist entfernt. Messdetails sind in normaler
Leseschrift aufklappbar. Status, Flächen, Ränder und Warnfarben verwenden ausschliesslich
das bestehende dunkle AutoFlower-Farbsystem. Fehlende Daten verhindern weiterhin eine
pauschale Entwarnung; Backend und Steuerung bleiben unverändert.

## 2026-09-11 — Geräte-Übersicht: Rollen zuweisen, auf einen Blick sehen was läuft (WP-266)

`/devices` zeigt jetzt Karten statt einer Technik-Tabelle, gruppiert nach Rolle
(Beleuchtung, Lüftung, Klima, Bewässerung) — gross sichtbar, ob ein Gerät gerade an
oder aus ist, und wofür es zuständig ist. Eine Rolle lässt sich direkt an der Karte
zuweisen, ohne die API anzusprechen. Die bisherige technische Tabelle (Treiber,
Rohausgang, Grenzen) bleibt über einen Umschalter erreichbar.

## 2026-09-11 — Shelly-Steckdosen (Plus/Gen3) per MQTT schaltbar (WP-263)

Ein Shelly Plug S/Plus/Gen3 lässt sich jetzt als Gerät mit dem Treiber `shelly`
anlegen — schaltbar über die bestehende Geräteseite, mit Rolle (z. B. „Licht")
zuordenbar, Zustand und Erreichbarkeit sichtbar wie bei jedem anderen Gerät. Meldet die
Steckdose ihre Wirkleistung, zeigt die Energie-/Kostenkarte echte statt geschätzte
Zahlen. Ohne echtes Gerät deckt der bestehende Simulationsmodus denselben Ablauf ab.

## 2026-09-11 — Status-Karte auf „Überwachung" verständlicher (WP-262)

Die Karte „Status" auf `/ueberwachung` zeigt jetzt zuerst einen Titel („Alles sieht gut
aus" o. ä., wie auf der Startseite), erst danach den Ergebnissatz. Die Phase heisst dort
und auf der Startseite jetzt „Sämling"/„Wachstum"/„Blüte" statt der englischen
Standard-Kennung aus der Ersteinrichtung — eigene, frei benannte Phasen bleiben
unverändert.

## 2026-09-10 — Live-Ansicht: Vollbild, und am echten Gerät bestätigt

Die Live-Ansicht der Kamera hat jetzt einen Vollbild-Knopf, genau wie der Zeitraffer.
Und: nach einer längeren Fehlersuche (Proxy, Zugangsdaten, ein veralteter Edge-Node)
läuft sie jetzt nachweislich am echten Gerät im Zelt.

## 2026-09-10 — Live-Ansicht: der erste Fix reichte nicht, jetzt geht es am Frontend vorbei

Der vorherige Fix (Proxy-Timeout hochsetzen) hat das Problem nicht vollständig gelöst —
Next.js' eingebauter Rewrite-Proxy kann einen nie endenden Kamerastream grundsätzlich
nicht zuverlässig weiterreichen, unabhängig vom Timeout-Wert. Die Live-Ansicht einer
Kamera an einem entfernten Raspberry Pi geht jetzt für genau diesen einen Pfad direkt
vom Kantenproxy zum Backend, am Frontend vorbei. Alles andere läuft unverändert.

## 2026-09-10 — Firmware-Katalog auffrischen konnte fehlschlagen (SeedIdentity)

`instance.sh aktualisieren` / `scripts/firmware_seed.sh` konnte beim Auffrischen des
Firmware-Katalogs mit `failed to locate a name ('SeedIdentity')` abbrechen — derselbe
Fehler, der zuvor schon einmal bei „Stammdaten einspielen" behoben wurde, nur an einer
zweiten, unabhängigen Stelle. Behoben; betrifft nur den Firmware-Katalog, keine
laufenden Instanzen oder bestehenden Daten.

## 2026-09-10 — Live-Ansicht: Bild kam nie an, wenn die Kamera an einem Pi hängt (WP-261)

Die Live-Ansicht einer Kamera an einem entfernten Raspberry-Pi-Edge-Node schlug
zuverlässig fehl („kein Live-Bild"), weil der interne Verbindungsweg der Oberfläche
zum Backend nach 30 Sekunden abbrach — kürzer als die bis zu einer Minute, die ein Pi
für sein erstes Bild braucht. Behoben; betrifft nur entfernte Kameras, eine Kamera
direkt am Hub war nie betroffen.

## 2026-09-10 — Live-Ansicht der Kamera (WP-261)

Auf `/camera` gibt es jetzt neben der stündlichen Aufnahme einen „Live ansehen"-Knopf:
ein Bild alle paar Sekunden, solange der Knopf an ist — kein Video, dafür ohne
Wartezeit auf die nächste Intervallaufnahme. Schaltet sich von selbst wieder ab, sobald
niemand mehr hinsieht.
## 2026-09-10 — Zeitraffer im Vollbild ansehen

Im Zeitraffer (`/bilder`) gibt es jetzt einen Vollbild-Knopf neben Abspielen/Pause. Bild
und Regler (Zeitschieberegler, Bilder/s) füllen den Bildschirm, `Esc` oder ein zweiter
Klick verlassen Vollbild wieder. Reine Oberflächenänderung, kein neuer Endpunkt.

## 2026-09-10 — Fehler bei der Ersteinrichtung behoben: Stammdaten scheiterten

„Stammdaten einspielen" konnte bei einer frischen Installation mit einem Fehler
abbrechen (`failed to locate a name ('SeedIdentity')`) — eine Nachwirkung der
Saatgut-Wissensbasis (WP-256). Behoben; eine frische Installation läuft jetzt wieder
vollständig durch.

## 2026-09-10 — Lokale Erstinstallation: Knoten können sich sofort verbinden (WP-259)

`scripts/install.sh` fragt bei einer frischen, lokalen Installation jetzt einmal, ob
ESP32-Knoten aus dem eigenen Netzwerk sich mit der Anlage verbinden sollen dürfen (Enter
genügt für ja) — und richtet danach den TLS-geschützten MQTT-Port automatisch fürs LAN
ein, inklusive der genauen Befehle für jeden Knoten in der Abschlussmeldung. Oberfläche,
Datenbank und Klartext-MQTT bleiben weiterhin nur lokal erreichbar. Bei einer
Installation ohne Terminal (automatisierter Aufruf) gilt „ja" automatisch — kein
manuelles Nacharbeiten mehr nötig, bevor der erste Knoten angeschlossen werden kann.

## 2026-09-10 — Saatgutprofil einem Grow zuordnen (WP-257)

Unter „Grows verwalten" gibt es jetzt eine neue Karte „Saatgutprofil": nach Züchter oder
Sorte suchen, den passenden Kandidaten bestätigen, fertig. Herstellerangaben,
wissenschaftliche Belege, Beobachtungen aus vergleichbaren Grows und eigene Beobachtungen
stehen dabei sichtbar getrennt; widersprechen sich Quellen, werden beide Angaben gezeigt
statt einer gemittelten. Ein Grow ohne zugeordnetes Saatgutprofil funktioniert genau wie
bisher — die Zuordnung ist ein optionaler Nachtrag, kein Pflichtschritt.

## 2026-09-10 — Saatgut-Wissensbasis: Backend lauffähig (WP-256)

Noch ohne eigene Oberfläche, aber die Grundlage steht: Saatgutidentitäten, Wissensaussagen
mit Quellen und Freigabestatus sowie die Zuordnung zu einem Grow lassen sich jetzt über
die API anlegen, suchen, freigeben und abfragen. Herstellerangaben, wissenschaftliche
Belege und eigene Beobachtungen bleiben dabei sichtbar getrennt; widersprüchliche Quellen
werden nie stillschweigend zusammengeführt. Die Produktoberfläche dafür folgt in WP-257.

## 2026-09-10 — Saatgutbezogene Wissensbasis: konkreter Bauplan (WP-255)

Reine Planungsarbeit, noch ohne sichtbare Änderung für Benutzer: Datenmodell,
API-Verträge, Import-/Freigabeprozess und Testfälle für die künftige Saatgut-Wissensbasis
sind jetzt konkret ausgearbeitet (`docs/SAATGUT_WISSENSBASIS.md`). Umsetzung folgt in
WP-256 (Backend), WP-257 (Oberfläche) und WP-258 (optionale KI-Erklärung).

## 2026-09-10 — Zusammenhängende Auffälligkeiten erscheinen jetzt als ein Hinweis (WP-242)

Fallen mehrere Dinge gleichzeitig auf — z. B. langsameres Wachstum und gleichzeitig
sinkende Substratfeuchte —, zeigt die Anlage das jetzt als **einen** zusammenhängenden
Hinweis statt mehrerer einzelner. Neu auch: ein eigener Hinweis, wenn die Wachstumsrate
deutlich unter dem für diesen Grow üblichen Wert liegt. Beides bleibt reine Beobachtung
ohne Ursachenbehauptung — es steuert nichts.

## 2026-09-10 — Fotos lassen sich jetzt aus der Galerie löschen (WP-254)

In der Bildergalerie steht jetzt ein Lösch-Knopf je Aufnahme, mit Rückfrage vor dem
endgültigen Löschen. Betrifft auch dazugehörige KI-Auswertungen des Bilds, die
Bestätigung sagt das.

## 2026-09-10 — Neue Kennzahl: Blatt-Luft-Differenz (WP-240a)

Wer eine Blatttemperatur-Messung angeschlossen (oder simuliert) hat, bekommt jetzt
zusätzlich zum Blatt-VPD auch die Differenz zwischen Blatt- und Lufttemperatur als
eigene Kennzahl — positiv heisst wärmer als die Luft, negativ Verdunstungskühlung.
Über den bestehenden Kennzahlen-Verlauf abrufbar, noch ohne eigenen Platz im
Verlaufsdiagramm.

## 2026-09-10 — Interne Grundlage für künftige Pflanzenauswertungen (WP-239)

Reine Architekturarbeit ohne sichtbare Änderung: Auswertungen können Messwerte und
berechnete Kennzahlen jetzt über einen gemeinsamen, internen Zugriffsweg lesen, statt
jede der beiden Ablagen einzeln anzusprechen. Betrifft nur den Code, kein
Nutzerverhalten — heutige Ansichten (Diagramme, Berichte) sind unverändert.

## 2026-09-09 — Vorschaubild für die Infrarot-Kamera

Bei jedem Thermalsensor in der Einrichtung lässt sich jetzt die letzte Aufnahme als
Wärmebild ansehen — damit lässt sich prüfen, ob die Kamera tatsächlich auf die Pflanze
zeigt.

## 2026-09-09 — Der Verlauf zeigt jetzt auch die Werte der Infrarot-Kamera

Eine Aufnahme der Wärmebildkamera wurde zwar gespeichert, aber ihre Kennzahlen (Blatt-
temperatur, Hotspot-Fläche) füllten die „Pflanzenbeobachtung"-Kurve im Verlauf (`/charts`)
bisher nicht — die Berechnung war zwar vorhanden, aber an keiner Stelle verdrahtet. Jede
neu ankommende Aufnahme löst die Berechnung jetzt automatisch aus.

## 2026-09-09 — Die Infrarot-Kamera kann jetzt Daten an die Anlage senden

Der neue Sensortyp (MLX90640-Wärmebildkamera) hat jetzt einen eigenen Übertragungsweg: die
Firmware liest die Kamera aus und schickt die Aufnahme an die Anlage, wo sie gespeichert
und in die Pflanzenbeobachtung eingeordnet wird. Am echten Sensor noch nicht geprüft.

## 2026-09-09 — Ein zweites kleines Board läuft jetzt: M5Stack AtomS3 Lite

Der Firmware-Katalog, die Board-Erkennung und der Erstflash-Weg kennen jetzt auch das
M5Stack AtomS3 Lite (einen neueren Chip als der bisherige Atom Lite). Fünf Testläufe am
echten Board, zwei Firmware-Funde und ein veraltetes Deploy-Checkout später: das Board
flasht, startet und lässt sich über den Browser-Assistenten einrichten.

## 2026-09-09 — Saatgutbezogene Wissensbasis geplant (WP-255)

Als aktuelles Planungspaket aufgenommen: Samen auswählen, belegtes Saatgutwissen lesen
und später mit eigenen Beobachtungen verbinden. Strukturierte Wissensbasis mit optionaler
LLM-Erklärung; Aktualisierung der Einträge statt ständigem Modell-Neutraining.
Noch keine neue Funktion in der Anwendung.

## 2026-09-08 — Backup-Skript konnte den MQTT-Broker versehentlich lahmlegen

`scripts/backup.sh` fehlte für Cloud-Instanzen eine Compose-Datei, wodurch ein
Backup-Lauf in seltenen Fällen den MQTT-Broker der Anlage unbeabsichtigt neu gestartet
hat — mit falscher Konfiguration. Betrifft nur den Betrieb, kein Nutzerverhalten;
behoben in `scripts/backup.sh`.

## 2026-09-08 — MQTT-Ausfall behoben: Ursache war ein Startup-Rennen, nicht Dateirechte

Der Broker auf `site-001` verweigerte zeitweise Node-Verbindungen. Ursache war ein
Wettlauf zwischen dem Broker-Start und dem Hintergrundprozess, der Zugangsdaten-Änderungen
überwacht — kein Berechtigungsproblem, wie zunächst vermutet. Behoben in
`docker/mosquitto/entrypoint.sh`; betrifft nur den Betrieb, kein Nutzerverhalten.

## 2026-09-08 — Pflanzenbeobachtung im Verlaufsdiagramm

Der Verlauf (`/charts`) zeigt jetzt eine zweite Gruppe „Pflanzenbeobachtung" neben den
Klimawerten: Pflanzenbedeckung, Wachstumsrate und vier Thermal-Kennzahlen aus der
Infrarot-Matrix, mit eigenem Diagramm. Noch ohne Daten, bis eine Kamera oder ein
Thermal-Sensor tatsächlich angeschlossen ist — dann füllt sich die Kurve von selbst.

## 2026-09-08 — Pflanzenbedeckung und Wachstumsrate werden jetzt automatisch gemessen

Jedes neu ankommende Bild — egal ob von einer Kamera direkt an der Anlage oder von einem
Edge Node — wird ab sofort automatisch auf Pflanzenbedeckung (`canopy_cover`) und
Wachstumsrate (`growth_rate`) ausgewertet, im Hintergrund und ohne die Aufnahme zu
verzögern. Ein unbrauchbares Bild (zu hell, zu dunkel) wird übersprungen statt eine
falsche Zahl zu liefern. Noch ohne eigene Ansicht in der Oberfläche — die Werte sind
über den bestehenden Kennzahlen-Verlauf abrufbar.

## 2026-09-08 — Echte Regler für die Kamera am Edge Node, und eine stille Lücke geschlossen

Eine Kamera an einem Raspberry Pi zeigte bisher nur ein freies Namen/Wert-Feld zum
Einstellen. Sie zeigt jetzt dieselben Regler mit echten Wertebereichen wie eine Kamera
direkt an der Anlage — der Node meldet sie über seinen ohnehin laufenden Heartbeat.
Eine Meldung, die älter als sechs Stunden ist, wird nicht mehr angezeigt, als wäre sie
aktuell.

**Nebenbefund:** Beim Speichern von Kameraeinstellungen wurde bisher gar kein Wert gegen
seinen erlaubten Bereich geprüft — auch nicht bei einer Kamera direkt an der Anlage. Ein
Wert ausserhalb wird jetzt für beide abgewiesen statt stillschweigend übernommen.

## 2026-09-08 — Ein Node über Firmware-Updates sieht nicht mehr abgestürzt aus

Während ein Node ein Firmware-Update herunterlädt, meldete der Broker ihn bisher als
"offline" — obwohl das Update im Hintergrund vollständig ankam. Der Node trennt die
MQTT-Verbindung jetzt sauber, bevor der Download beginnt, statt sie abreissen zu lassen.
Firmware `0.5.2` im Katalog von `site-001`; ein Update auf ein Gerät startet weiterhin nur
gezielt, nie von selbst.

## 2026-09-08 — RGB-Bild, Thermal und Klima bekommen eine gemeinsame Beobachtung

**Neu: `PlantObservation`.** Wenn ein RGB-Bild, eine Thermal-Aufnahme oder ein Klimawert
von unabhaengigen Nodes eintreffen, ordnet die Anlage sie jetzt automatisch demselben
Zeitfenster zu, statt sie als drei unverbundene Zeilen zu fuehren. Eine fehlende Quelle
wird sichtbar mit Grund benannt (`missing`, solange das Fenster offen ist: `pending`) statt
stillschweigend zu fehlen.

**Ein M5Stack CamS3-Kameraknoten braucht keinen eigenen Weg.** Der bestehende Bild-Ingest
fuer Raspberry-Pi-Kameras nimmt auch Aufnahmen von anderen Node-Arten an — die Pruefung
laeuft ueber Token und Kamerazuordnung, nie ueber die Geraeteart. Beide Wege fuehren zur
selben `canopy_rgb`-Quelle.

Noch ohne Oberflaeche: dies ist die Datengrundlage fuer die kommende Pflanzenbeobachtung
(`docs/KI_VISION_HARDWAREPLAN.md`), noch nicht sichtbar fuer den Betreiber.

## 2026-09-08 — Überholte Konzepte entfernt

Vier ältere Konzeptdateien entfernt: KI-Gesamtvision, Konvergenzentwurf, AI-Modus-Phasen
und das abgelöste Kamerakonzept. Produktkonzept und Hardwareplan bleiben die Leitdokumente.
Benötigte Bilddetails stehen jetzt in Hardwareplan §21; aktive Leseanweisungen sind
angepasst. Historische Quellenbelege verweisen auf die feste Git-Version e0e92c3.
Dokumentlinks und Diff geprüft; keine Steuerungslogik oder Hardware geändert.

## 2026-09-08 — Leitdokumente der Pflanzenintelligenz abgeglichen

Produktkonzept und KI-Vision-Hardwareplan bilden die aktive Grundlage; das Kamerakonzept
liefert untergeordnete Bilddetails. MLX90640 ist bevorzugt, praktische Validierung bleibt
offen. Der Arbeitsplan ordnet PI-01–07, WP-237/239–244 und Hardware A–N gemeinsam zu und
benennt noch nötige Zerlegung sowie die Abhängigkeit pflanzenbezogener Thermalwerte von
einer validierten Pflanzenzuordnung. Die Einstiegshinweise und der historische AI-Modus
sind entsprechend eingeordnet. Keine Funktionspakete wurden als erledigt markiert.

Validierung: Dokumentdiff, relative Markdown-Links und Paketzuordnung geprüft;
keine Laufzeitänderung, keine Hardwarevalidierung und kein Deployment.

## 2026-09-07 — Die Kamera am Raspberry Pi laesst sich jetzt aus der Oberflaeche einstellen

**Bisher fuehrte die Bildeinstellungs-Seite bei einer Kamera am Edge Node ins Leere.** Die
Werte landeten in der Datenbank, der Pi las weiter seine oertliche Datei, und dazwischen
gab es keinen Weg. Wer den Fokus verstellte, aenderte nichts — ohne Fehlermeldung. Ein
unscharfes Bild liess sich nur ueber SSH beheben.

Der Node holt seine Einstellungen jetzt ab: Bildwerte fuer Tag und Nacht, Nachtruhe, und ob
die Kamera ueberhaupt laeuft. Aenderungen wirken binnen einer Minute.

**„Jetzt aufnehmen" heisst dort „Aufnahme anfordern"** und funktioniert seitdem: der Node
nimmt beim naechsten Abruf sofort auf, statt bis zur naechsten vollen Stunde zu warten.
Der andere Name ist Absicht — der Knopf kann nicht ausloesen, nur bitten, und ein
Versprechen, das er nicht haelt, schickte den Benutzer auf Fehlersuche.

Aufnahmetakt, Aufloesung und Geraetekennung bleiben beim Node. Sie haengen an der Kamera,
die dort steckt.

## 2026-09-07 — Die Startseite wartet nicht mehr auf eine 24-Stunden-Rechnung

**Die Grow-Startseite liess bei jedem Aufbau den Climate Stability Score neu rechnen** —
und der geht ueber alle Rohmesswerte der letzten 24 Stunden, auf dieser Anlage rund 17 000
Zeilen. Nachgeladen wurde alle drei Sekunden und zusaetzlich bei jedem Live-Ereignis; die
Rule Engine machte dieselbe Rechnung alle zehn Sekunden, auch ohne offenen Browser.

Gemessen: `/dashboard` p50 478 ms, `/monitoring` p50 1107 ms — waehrend alles, was keine
Historie anfasst, unter 50 ms blieb. Weil die Rechnung im Anwendungsprozess laeuft, wurde
dabei jeder andere Aufruf mit ausgebremst, bis hin zum Gesundheitstest.

Die Zahl gilt jetzt eine Minute. Sie ist ein Anteil ueber 24 Stunden — in einer Minute kann
sie sich um hoechstens 0,07 % bewegen.

## 2026-09-07 — Eine Grenze fuer die Anlage, und der Firmware-Download hat eine eigene

**Der Firmware-Download ist seit heute ohne Anmeldung erreichbar** — ein Node soll sein
Update laden koennen, und die Sicherheit dabei ist die Signatur, nicht der Transportweg. Er
kostet aber rund ein Megabyte je Aufruf, und damit war er der teuerste offene Weg dieser
Anlage.

Jetzt begrenzt der Proxy: die Anlage insgesamt auf ein Vielfaches dessen, was ein
Seitenaufbau braucht, und den Download auf sechs Aufrufe je Minute. Wer schneller anfragt,
bekommt „zu viele Anfragen" — und nicht „Dienst nicht verfuegbar", was einem Geraet sagen
wuerde, die Anlage sei kaputt.

**Und die Regeln erreichen eine laufende Anlage jetzt auch.** Bisher wurde die
Proxy-Konfiguration einer Instanz nur beim Anlegen geschrieben; eine Aenderung daran kam
nie an, ohne dass irgendwo ein Fehler gemeldet worden waere.

## 2026-09-07 — Jeder Node hat jetzt sein eigenes Broker-Konto

**Bisher benutzten alle Nodes einer Anlage dasselbe Passwort.** Ein Node, den jemand
uebernimmt, konnte damit die Topics **jedes anderen** Nodes derselben Anlage lesen und
beschreiben — und Messwerte sind die Eingabe der Regelung und der Sicherheitsabschaltung.
Wer einem Zelt 18 Grad unterschiebt, waehrend dort 31 sind, schaltet die Abluft aus.

Jetzt weist sich jeder Node mit seiner eigenen Kennung und seinem eigenen Zugangsschluessel
aus — **demselben**, den er auch sonst benutzt; ein zweites Geheimnis je Geraet waere eines,
das beim Wechseln vergessen wird. Und er darf ausschliesslich in seinen eigenen Zweig
schreiben.

**Kein neues Flashen noetig.** Ein Node bekommt sein Konto, wenn ihm ein neuer
Zugangsschluessel erzeugt wird; Geraete aus der Zeit davor laufen bis dahin weiter. In
`/health` steht, wie viele Nodes schon ein eigenes Konto haben — solange dort nicht „alle"
steht, ist die Umstellung nicht fertig.

## 2026-09-07 — Das Broker-Zertifikat erneuert sich jetzt vollstaendig

**Bisher haette der Broker nach 90 Tagen mit einem abgelaufenen Zertifikat gearbeitet** —
certbot erneuert es, aber Mosquitto liest Zertifikate nicht neu. Alle Nodes waeren an einem
Tag gleichzeitig verstummt, an dem niemand etwas geaendert hat.

Jetzt startet ein Hook von certbot nach jeder Erneuerung genau den betroffenen Broker neu.
Andere Websites auf derselben Maschine bleiben unberuehrt — geprueft. Die Nodes verbinden
sich von selbst wieder.

**Und die Ueberwachung merkt es, wenn das doch schiefgeht:** `instance.sh pruefen` vergleicht
das Zertifikat, das der Broker ausliefert, mit dem auf der Platte. Weichen sie ab, ist das
ein Fehler und kein Hinweis.

## 2026-09-07 — Ein halbes Zertifikat laesst sich nicht mehr speichern

**Ein Node verband sich nicht mit seinem Broker, und der Fehler zeigte in die falsche
Richtung.** Auf dem Board lag ein unvollstaendiges CA-Zertifikat aus einem frueheren
Einrichtungsversuch. Es blieb dort auch nach dem Neuflashen — die Konfiguration eines Nodes
ueberlebt das absichtlich — und liess jeden TLS-Versuch scheitern. Die Meldung sah aus wie
ein Zertifikatsproblem der Anlage.

Zwei Aenderungen: ein unvollstaendiges Zertifikat wird beim Setzen **abgewiesen** statt
gespeichert. Und der Node sagt beim Start, woher er sein Vertrauen nimmt — die eingebauten
Wurzeln oder ein eigenes Zertifikat — mit dem Befehl daneben, der es zuruecksetzt.

## 2026-09-07 — Der Assistent im Browser fragt jetzt nach dem Sensor

**Ein im Browser eingerichteter Node hatte keinen Sensor** — und ein Node ohne Sensor
schickt nichts, also meldet er sich auch nicht. Das sah aus wie ein Board, das nicht
funktioniert. Neu im Formular: die **Zone**, zu der die Messwerte gehoeren, und die
**Bestueckung** (SHT3x am I2C-Bus oder DHT22 am Draht, mit den Pins).

**Und der Signierschluessel der Anlage kommt jetzt mit auf das Board.** Ohne ihn nimmt ein
Node kein Update an — das faellt erst Monate spaeter auf, wenn er als Einziger auf einer
alten Version steht. Er blieb bisher an einer Laengengrenze haengen, die aus einer Zeit
stammt, in der die Firmware lange Zeilen nicht lesen konnte.

## 2026-09-07 — Der M5Stack ENV III wird gelesen

**Die Firmware kannte bisher nur Sensoren an einer einzelnen Datenleitung.** Ein
Temperatur-Feuchte-Sensor am I2C-Bus — und das sind die verbreiteten M5Stack-Einheiten
ENV II und ENV III — liess sich gar nicht einschalten. Man konnte ihn anstecken, in der
Oberflaeche „DHT22" ankreuzen und bekam endlos Lesefehler: an einem I2C-Sensor ist kein
DHT-Protokoll zu lesen. **Keine Einstellung konnte das heilen, es fehlte der Treiber.**

Jetzt steht der Sensor im Assistenten neben dem DHT22 zur Wahl. Am M5Stack Atom Lite haengt
er ohne Loeten am Grove-Stecker.

**Was der Sensor mitbringt und jetzt auch benutzt wird: eine Pruefsumme.** Ein wackliger
Stecker oder eine zu lange Leitung ergeben damit einen erkennbaren Fehler statt einer
plausibel aussehenden falschen Zahl. Gemeldet wird auch, **welcher** von drei Faellen
vorliegt — kein Sensor angeschlossen, gestoerte Leitung, defektes Bauteil. Drei Ursachen,
drei verschiedene Handgriffe.

**DHT22 und SHT3x nicht gleichzeitig:** beide melden Temperatur und Feuchte, und in der
Anlage wuerde still einer von beiden die Kurve zeichnen. Wer den einen ankreuzt, waehlt den
anderen ab.

**Der Luftdrucksensor der ENV-III-Einheit wird noch nicht gelesen.** Temperatur und Feuchte
sind vollstaendig da; der Druck fehlt, und das steht auch im Handbuch — statt einer Zahl,
der niemand trauen kann.

## 2026-09-07 — Ein Node, der schwieg, weil ihm niemand zuhoerte

**Ein frisch eingerichteter Node bekam eine Broker-Adresse, hinter der auf dieser Art
Maschine niemand horcht.** Er lief, versuchte zu verbinden und schwieg — von einem defekten
Board nicht zu unterscheiden.

Der Weg, ueber den ein Node sendet, richtet sich jetzt danach, was die Maschine kann: wo der
eigene Kantenproxy laeuft, bleibt es MQTT ueber TLS; wo das nginx der Maschine die Kante
bildet, senden die Nodes ueber HTTPS. Vorher wurde beim Anlegen zwar gewarnt, aber nichts
gesetzt — und eine Warnung, die den Zustand nicht aendert, hinterlaesst genau das, wovor sie
warnt.

**Und die Ueberwachung prueft es mit.** `instance.sh pruefen` versucht eine echte Verbindung
zum Broker, statt nur die Weboberflaeche abzufragen. Vorher war die Anzeige gruen, waehrend
kein Node der Anlage jemals ankommen konnte.

## 2026-09-07 — Einen Kamera-Pi einrichten, ohne etwas abzutippen

**Unter „Knoten" gibt es jetzt den Reiter „Kamera-Knoten (Raspberry Pi)".** Drei Angaben,
ein Klick — danach stehen der Zugangsschluessel und der fertige Konfigurationsblock da, zum
Hineinkopieren auf den Pi.

Vorher war das Handarbeit an der Schnittstelle: drei einzelne Aufrufe und danach vier Werte
abtippen. Das war nicht nur laestig, sondern gefaehrlich — **jeder halb fertige Zustand ist
stumm.** Ein Knoten ohne Kamera, eine Kamera ohne Zuordnung, ein fehlender Schluessel: der
Pi wird jedes Mal abgewiesen, und in der Oberflaeche sieht nichts danach aus, als fehle
etwas. Jetzt entsteht alles zusammen oder gar nichts.

Zwei Dinge, die dabei absichtlich unbequem geblieben sind:

- **Ein vorhandener Zugangsschluessel wird nicht stillschweigend ersetzt.** Ein neuer macht
  den alten sofort ungueltig, und ein Pi, der gerade laeuft, hoert danach auf zu senden. Wer
  das will, muss es ankreuzen.
- **Der Schluessel steht genau einmal auf dem Bildschirm**, und der Satz dazu steht
  darueber, nicht darunter. Eine Warnung, die man erst nach dem Weiterklicken liest, ist
  keine.

Die Kamera bekommt in motherplant **keinen** Aufnahmetakt: den bestimmt der Pi. Zwei
Zeitplaene fuer dieselbe Kamera waeren zwei Wahrheiten, und die im Rechenzentrum waere die,
die nichts bewirkt.

## 2026-09-07 — Die Bilder des Pi kommen jetzt auch an

**Der Camera Edge Node hat ein Ziel bekommen.** Bisher nahm der Pi auf, puffert und
wiederholte — aber in motherplant kam nichts an; die Gegenstelle fehlte. Sie ist jetzt da.

Was das im Alltag heisst:

- **Ein Bild vom Pi sieht aus wie jedes andere Bild.** Es steht in derselben Zeitleiste,
  geht in denselben Zeitraffer, wird genauso verglichen und ausgewertet. Es gibt keine
  zweite Sorte Bild und keinen zweiten Ort, an dem man nachsehen muesste.
- **Ein Pi kann nur die Kamera bespielen, die ihm zugeordnet ist.** Wer welchen Grow
  meint, entscheidet motherplant anhand dieser Zuordnung — nicht das Geraet.
- **Dasselbe Bild wird nicht zweimal gespeichert**, auch wenn die Bestaetigung unterwegs
  verlorengeht und der Pi es erneut schickt.
- **Ist die Kamera noch keinem Grow zugeordnet, gehen keine Bilder verloren.** Sie warten
  auf dem Pi und kommen nach, sobald die Zuordnung steht.
- **Der Pi meldet seinen Zustand:** wann er zuletzt aufgenommen hat, wie viele Bilder noch
  warten, ob die Kamera steckt. Eine Kamera, die seit drei Tagen nichts liefert, ist damit
  von einer zu unterscheiden, die nichts liefern soll.
- **Ein Geraet kann die Anlage nicht mit Bildern zustellen.** Es gibt eine Obergrenze je
  Minute, und sie hat einen eigenen Vorrat — die Bilder einer Kamera gehen nicht auf Kosten
  der Messwerte desselben Geraets.

## 2026-09-07 — Eine Kamera am Zelt, auch wenn motherplant im Rechenzentrum laeuft

**Ein Raspberry Pi mit einer USB-Kamera kann jetzt Bilder an motherplant liefern.** Bisher
musste die Kamera an demselben Rechner stecken, auf dem motherplant laeuft — in einer
gehosteten Anlage ging das prinzipbedingt nicht, und damit fehlten dort Zeitraffer und
Bildauswertung. Ein kleiner Pi neben dem Zelt uebernimmt das jetzt: er nimmt nach Zeitplan
auf und schickt die Bilder hoch. Er oeffnet dabei keinen Port; jede Verbindung geht von ihm
nach aussen.

Er ist auf die Lage ausgelegt, die im Zelt normal ist und nicht die Ausnahme:

- **Das Internet faellt aus.** Aufgenommen wird trotzdem. Die Bilder warten auf dem Pi und
  gehen nach, sobald die Verbindung wieder steht — die aeltesten zuerst.
- **Sie landen mit dem richtigen Zeitpunkt in der Zeitleiste**, naemlich dem der Aufnahme
  und nicht dem des Hochladens. Ein Bild von gestern Abend liegt nachher auch bei gestern
  Abend.
- **Ein Bild wird nicht doppelt gespeichert**, auch wenn die Bestaetigung unterwegs verloren
  geht und der Pi es erneut schickt.
- **Die Kamera wird nach dem Umstecken wiedergefunden.** Sie wird an ihrer eigenen Kennung
  erkannt, nicht am Anschluss — sonst nimmt nach einem Neustart stillschweigend die falsche
  Kamera auf.
- **Wird die Kamera abgezogen, laeuft der Dienst weiter** und meldet es, statt sich zu
  beenden.
- **Der Speicher des Pi laeuft nicht voll.** Fuer die wartenden Bilder gibt es eine Grenze;
  wird sie erreicht, wird das gemeldet und nicht verschwiegen.

Installiert wird mit einem Befehl, und derselbe Befehl ist spaeter das Update: eine
vorhandene Konfiguration und ein vorhandener Zugangsschluessel werden nie ueberschrieben.
Der Dienst laeuft unter einem eigenen Benutzer ohne Sonderrechte.

**Noch nicht fertig:** die Gegenstelle in motherplant, die die Bilder annimmt. Der Pi ist
vollstaendig und getestet, aber bis die Annahmestelle steht, hat er noch kein Ziel.

## 2026-09-07 — Knoten an einer Stelle, VPD als Zielbereich, Sitzungen mit Ablauf

**Alles zum Thema Knoten liegt jetzt an einem Ort.** Vorher stand „einen neuen Knoten in
Betrieb nehmen" an drei Stellen mit zwei verschiedenen Namen — und in der Cloud-Variante war
sogar der Weg sichtbar, der dort nie ein Board findet, weil der Server keinen
USB-Anschluss hat. Jetzt gibt es einen Menüpunkt „Knoten", und die Seite entscheidet
selbst, ob per Kabel am eigenen Rechner oder im Browser eingerichtet wird. Firmware ist dort
ein Reiter, kein eigener Menüpunkt: sie ist eine Eigenschaft des Geräts.

**VPD lässt sich endlich als Zielbereich eintragen.** Es wurde nie angeboten, weil es kein
Sensor ist, sondern eine Rechnung aus Temperatur und Feuchte — die mitgelieferten
Phasenvorlagen setzen es trotzdem seit jeher. Wer eigene Werte pflegt, kam nicht heran.
Berechnete Grössen sind in der Auswahl als solche gekennzeichnet, damit klar ist, dass man
dafür keinen Sensor kaufen muss.

**Und der VPD-Zielbereich löste vorher gar keinen Alarm aus.** Er stand in der Oberfläche,
sah vollständig aus und wurde nie geprüft. Das gilt jetzt für alle berechneten Grössen —
mit einer bewussten Ausnahme: „liefert keine Werte" meldet die Anlage nur für echte
Sensoren. Ein VPD ohne Werte hat immer eine Ursache davor, und die meldet sich selbst.

**Eine Sitzung in einer öffentlichen Anlage endet nach sieben Tagen ohne Benutzung.** Wer
täglich hineinsieht, merkt nichts; ein Tablett neben dem Zelt hält sich selbst wach. Die
Höchstdauer von dreissig Tagen bleibt daneben stehen. Für eine Anlage im eigenen Netz
ändert sich nichts.

## 2026-09-06 — Installation und Betrieb nachvollziehbar dokumentiert

Die Betriebsanleitung führt jetzt von Voraussetzungen und erster Anmeldung bis zu
Updates, Backups und Wiederherstellung. Befehle nennen die betroffene Anlage und die
benötigte Konfiguration; erwartete Ergebnisse und Fehlerhilfen sind ergänzt.
Offene Einschränkungen bei direktem USB-Zugriff, Cloud-Einrichtung und Betriebsskripten
stehen bei den jeweiligen Schritten. Es handelt sich um eine Dokumentationsänderung,
nicht um die Behebung dieser Programmfehler.

## 2026-09-06 — Einen Knoten am Notebook in Betrieb nehmen

**Ein neuer Knoten wird jetzt im Browser eingerichtet.** Board ans Notebook stecken, Seite
öffnen, Firmware wählen — flashen und einrichten laufen in einem Zug, ohne ein Programm zum
Herunterladen und ohne zusätzliches Gerät. Gibt es nur bei Anlagen im Rechenzentrum; wer
seine Anlage zu Hause betreibt, behält den bisherigen Weg über sein eigenes Gerät.

Kann dein Browser das nicht, sagt die Seite **warum** — und bietet keinen Knopf an, der
nichts tut.

**Eine neue Anlage bringt ihre Firmware ab jetzt mit.** Bisher war der Katalog leer, und ein
leerer Katalog heisst seit heute: der erste Knoten lässt sich gar nicht anschliessen.

**Beim ersten echten Ausrollen kam heraus, dass Updates nur zur Hälfte ankamen** — die
Oberfläche wurde erneuert, der Anwendungsteil dahinter nicht, und die Meldung sagte trotzdem
„aktualisiert". Behoben, zusammen mit drei weiteren Stellen, an denen ein Update entweder zu
viel angefasst oder ohne Grund Fehler gemeldet hat.

**Was noch aussteht:** ob ein echtes Board darauf anspringt. Das lässt sich nur mit einem
Board am Kabel beantworten.

## 2026-09-06 — Ein Node soll sich künftig im Browser einrichten lassen

**Entschieden:** ein neuer Node wird am Notebook eingesteckt und **aus dem Browser** in
Betrieb genommen — kein Programm zum Herunterladen, kein zusätzliches Gerät. Und er schickt
seine Messwerte künftig über dieselbe verschlüsselte Verbindung wie die Oberfläche, statt
über einen eigenen Zugang mit eigener Portnummer. Was das kostet und was verworfen wurde,
steht in der Entscheidungsakte.

**Gebaut ist davon der Teil, der beide Seiten zusammenhält.** Die Sprache, in der Gerät und
Anwendung sich verständigen, stand bisher an drei Stellen getrennt geschrieben — im Gerät, im
Server und künftig im Browser. Jetzt steht sie an **einer**, und drei Prüfungen schlagen
Alarm, sobald eine der Fassungen davon abweicht. **Alle drei sind absichtlich zum Scheitern
gebracht worden**, um zu belegen, dass sie es merken.

Dazu sechs aufgezeichnete Einrichtungsverläufe, jeder mit der Notiz, welcher echte Fehler
ihn nötig gemacht hat — darunter der Fall, in dem ein Gerät früher eine Erfolgsmeldung
bekam, die es nie gegeben hatte.

**Was noch fehlt:** die Bedienung im Browser selbst. Sie braucht ein Gerät am Kabel und ist
auf einem Server im Rechenzentrum nicht prüfbar.

## 2026-09-06 — Die Kundenmaschine steht bereit, es fehlt ein Name im DNS

**Die Maschine, auf der die Kunden laufen sollen, ist vorbereitet.** Sie trägt schon die
Website und mehrere andere Anwendungen; die laufen unverändert weiter — vorher und nachher
geprüft, nicht angenommen. Der vorhandene Webserver verteilt künftig auch die
Kundenadressen: **alles über dieselbe Adresse und dieselben zwei Ports, unterschieden wird
nach dem Namen, den der Besucher eingibt.** Ein zweiter Webserver daneben wäre dafür nicht
nötig und hätte der Website ihre Ports genommen.

**Zwei Dinge im Aufsetz-Weg funktionierten auf dieser Maschine nicht**, und beide fielen
erst beim Hinsehen auf der echten Maschine auf, nicht beim Lesen:

- Das Aufsetz-Skript hätte einen zweiten Webserver gestartet und ihm die Ports der Website
  gegeben. Es wurde deshalb nicht ausgeführt, sondern nur der Teil davon, der nichts
  anfasst.
- Die Anforderung des Sicherheitszertifikats wäre gescheitert, weil diese Maschine
  Anfragen an unbekannte Adressen bewusst unbeantwortet lässt. Dafür gibt es jetzt einen
  eigenen, schmalen Eintrag, der nur die Prüfdatei ausliefert.

**Was noch fehlt, liegt nicht auf der Maschine:** die Adresse der ersten Kundeninstanz ist
im Namenssystem noch nicht eingetragen. Ohne den Eintrag kann kein Zertifikat ausgestellt
werden, und der Aufsetz-Befehl bricht absichtlich ab, statt Fehlversuche zu verbrauchen.

## 2026-09-06 — Mehrere Kunden auf einem Server, und jeder sieht nur sich

**Ein Kunde bekommt jetzt eine eigene, vollständige Anlage auf dem Server** — eigene
Datenbank, eigener Broker, eigenes Netz. Getrennt wird durch das Betriebssystem, nicht
durch eine Spalte in einer Tabelle; am Datenmodell hat sich nichts geändert. Angelegt,
aktualisiert, gesichert und gelöscht wird das mit einem Befehl, nicht mit einer Anleitung.

**Sie kosten weniger als gedacht.** Gemessen statt geschätzt: rund 250 Megabyte je Kunde
im Leerlauf, nicht ein Gigabyte.

**Ein Proxy verteilt nach Adresse.** Wer einen unbekannten Namen anfragt, bekommt keine
Antwort — nicht einmal eine Fehlerseite.

**Und eine Instanz kann die andere nicht mehr mitnehmen.** Der erste Entwurf hätte es
gekonnt: eine Anlage, die gerade nicht da ist, hätte den Proxy am Starten gehindert und
damit alle Kunden auf einmal. Jetzt gibt es eine Störmeldung für die eine Adresse, und die
Nachbarn laufen weiter.

**Der wichtigste Fund kam vom Ausprobieren, nicht vom Nachdenken:** die Absicherung für
öffentliche Anlagen, die gestern eingebaut wurde, liess sich gar nicht einschalten. Der
Schalter stand richtig in der Einstellungsdatei und kam in der Anwendung nie an. Eine
Prüfung im Testlauf hält das ab jetzt fest — sie schlägt an, sobald jemand eine
sicherheitsrelevante Einstellung hinzufügt und die eine Zeile vergisst.

**Das Handbuch sagt jetzt auf der ersten Seite, was welche Form kann.** Wer keinen eigenen
Rechner betreibt, kann keine Geräte schalten — und der Grund steht in einem Satz dabei,
statt sich hinter einer Ausstattungsliste zu verstecken.

## 2026-09-06 — Ein Node kann die Anlage nicht mehr zuschütten

**Wer zu viel schickt, bekommt eine Absage statt einer vollen Platte.** Ein Node darf 600
Messwerte je Minute einspeisen — reichlich für zwanzig Sensoren im Zehn-Sekunden-Takt, und
trotzdem eine Grenze. Darüber lehnt die Anlage den Stapel ab und sagt, an welcher Schraube
zu drehen ist. Der Node liefert später nach.

**Gezählt werden Messwerte, nicht Anfragen.** Zehntausend Werte in einer Nachricht sind
zehntausend Zeilen, egal wie viele Nachrichten es waren.

**Ein Sitzungscookie ohne HTTPS macht die Anmeldepflicht zunichte** — sobald irgendetwas
den Browser einmal auf eine unverschlüsselte Adresse schickt, geht es mit. In einer
öffentlichen Anlage ist die Absicherung des Cookies darum jetzt Pflicht, wie die Anmeldung
selbst.

**Die Datei mit allen Passwörtern gehört niemandem sonst.** Das Installationsskript legt
sie so an, dass nur ihr Besitzer sie lesen kann. Bei einer vorhandenen Datei sagt es
Bescheid, statt sie zu ändern.

**Und eine Anleitung, die einen verbreiteten Irrtum ausräumt:** eine Firewall auf der
Maschine selbst schützt einen Docker-Port nicht. Sie meldet „gesperrt", und der Port ist
offen. Die Regeln gehören vor die Maschine.

## 2026-09-06 — Eine Anlage im Internet kann nicht mehr heimlich offen sein

**Wer die Anlage öffentlich stellt, sagt es ihr — und bekommt die Pflichten dazu.** Ein
neuer Schalter `MOTHERPLANT_PUBLIC_INSTANCE` verlangt Anmeldung und Node-Tokens. Fehlt
einer von beiden, startet die Anlage gar nicht erst, mit einer Meldung, die beide fehlenden
Werte auf einmal nennt.

**Der Simulationsbetrieb gehört in dieselbe Prüfung.** Eine öffentliche Anlage mit dem
Grow-Simulator zeigt erfundene Messwerte, die von echten nicht zu unterscheiden sind. Auch
das ist jetzt ein Startfehler.

**Die bisherigen Vorgaben bleiben, wie sie sind.** Ein frischer Clone läuft weiter ohne
Anmeldung und ohne Token — genau so, wie es sein soll, denn ein sicherer Standard, der
einen frischen Clone unbrauchbar macht, wird abgeschaltet und nie wieder angeschaut. Statt
einer strengeren Vorgabe gibt es jetzt eine lautere: ein Fehler beim Start statt einer
stillen offenen Anlage.

## 2026-09-06 — Die Cloud-Architektur ist entschieden, bevor jemand sie baut

**Die Plattform bekommt einen zentralen Server mit mehreren Kunden.** Bisher war sie
ausdrücklich das Gegenteil: eine Anlage im eigenen Netz, und Spec §77.4 nannte
Mandantenfähigkeit „zurückgestellt". Das ist umgekehrt worden, und zwar schriftlich —
sonst hätte die nächste Sitzung das Gegenteil im Repo gelesen.

**Ein Kunde kann die Anlage künftig ohne Hub betreiben, und dann schaltet nichts.** Die
Nodes senden direkt in die Cloud, gemessen und ausgewertet wird wie sonst, aber es gibt
keinen Aktorpfad — nicht ausgegraut, sondern nicht vorhanden. Der Grund ist derselbe wie
immer: es gibt genau einen Weg zur Hardware, und der steht neben der Hardware, nicht am
anderen Ende einer Leitung, die ausfallen kann, während eine Pumpe läuft.

**Getrennt werden Kunden durch je eine eigene Instanz, nicht durch eine Spalte.** Das
Datenmodell bleibt unverändert. Der Preis steht dabei: rund ein Gigabyte je Kunde, und
jede Aktualisierung, jedes Backup und jede Überwachung gibt es künftig mehrfach.

**Kein Kunde geht auf den Server, bevor die Sicherheitsbasis steht.** Die Anmeldepflicht
ist heute aus, der MQTT-Broker nimmt anonyme Verbindungen, und die drei schwersten Befunde
des letzten Reviews liegen alle drei in der Rollenprüfung. Das ist als Sperrpaket
festgehalten, nicht als Ausbaustufe.

Neu: `docs/adr/0025-cloud-betrieb-und-mandanten.md`, `docs/CLOUD.md`, WP-183 bis WP-188.

## 2026-09-06 — Die Oberfläche spricht überall dieselbe Sprache

**Auf Englisch war ein Teil der Oberfläche noch deutsch.** 76 Texte konnten gar nicht
übersetzt werden — nicht auffällig, solange man auf Deutsch arbeitet, aber jede englische
Sitzung sah sie. Sie sind jetzt alle angeschlossen und übersetzt, und die Prüfung, die das
hätte melden sollen, findet solche Stellen künftig.

**Der Assistent heisst nicht mehr „KI-Assistent".** Statt „Was möchtest du die KI fragen?"
steht dort „Was möchtest du über deinen Grow wissen?", statt „KI-Chat öffnen" schlicht
„Gespräch öffnen". Wo es darum geht, *dass* eine Antwort von einem Sprachmodell kommt oder
Bilder einen externen Anbieter erreichen, steht das weiterhin ausdrücklich da — das ist
keine Beschriftung, sondern eine Auskunft.

**Camera heisst auf Deutsch auch deutsch.** „Visual Grow History" und „Deine Grow Story"
sind ersetzt.

**Ein Wort für dieselbe Sache.** „Autonomiestufe" und „Automatikstufe" standen
nebeneinander für dasselbe; es bleibt „Automatikstufe". Ebenso heisst ein veralteter
Messwert überall „nicht aktuell" statt einmal so und einmal „Messwert veraltet".

**Die Anwendung duzt durchgehend.** Ein Absatz beim Passwortwechsel siezte noch.

**Anbieter und Modell stehen nicht mehr auf der Kamera-Karte.** Wer sie braucht, findet sie
unverändert auf der Detailseite der Bildanalyse.
## 2026-09-05 — Eine Pumpe, die zu lange läuft, geht jetzt wirklich aus

**Das war ein echter Fehler, und zwar einer der unangenehmen Sorte.** Die Anlage kennt eine
Höchstlaufzeit — „diese Pumpe darf höchstens so lange am Stück laufen". Sie war eingerichtet,
sie wurde geprüft, und die Oberfläche meldete brav „blockiert", wenn die Grenze erreicht war.

**Nur ging die Pumpe nicht aus.** „Blockiert" hiess intern: *tu nichts*. Das Gerät wurde also
gar nicht angefasst — eine einmal eingeschaltete Pumpe lief weiter, und jeder folgende
Versuch wurde ebenfalls „blockiert". Die Meldung sah nach Sicherheit aus, wo keine war. Genau
der Fall, gegen den die Grenze gebaut ist: eine Regel klemmt, und der Topf läuft über.

**Jetzt gilt:**

- Erreicht ein Gerät seine Höchstlaufzeit, **wird es abgeschaltet** — nicht nur der nächste
  Einschaltwunsch abgelehnt.
- Das passiert auch, wenn **niemand etwas will**. Vorher wurde die Laufzeit nur geprüft, wenn
  ohnehin gerade ein Schaltbefehl kam. Wer eine Pumpe einschaltet und danach nichts mehr
  anfasst, hatte keine Grenze. Ein Wächter sieht jetzt regelmässig nach.
- Das gilt auch für Geräte, die **zu keinem Grow gehören**, und in Grows **ohne
  Automationsregeln**. Sicherheit hängt nicht daran, ob gerade jemand automatisiert.
- Jede solche Abschaltung steht **mit Begründung im Protokoll**: wie lange das Gerät lief,
  welche Grenze griff, und dass die Anlage selbst es war. Wer später fragt, warum die Pumpe
  aus ist, findet die Antwort.

**Was sich für dich ändert:** nichts einzustellen. Die Grenzen, die du gesetzt hast, wirken
jetzt so, wie sie immer gemeint waren.

**Noch offen:** eine Einschaltdauer, die beim Befehl mitgegeben wird („für 60 Sekunden"), wird
weiterhin nicht ausgewertet — das Gerät läuft dann dauerhaft. Das ist als eigener Punkt
vermerkt und braucht eine Änderung an der Datenbank. Die Höchstlaufzeit oben greift in diesem
Fall trotzdem.

## 2026-09-05 — Ein Knoten am Kabel: der Weg funktioniert jetzt wirklich

Bis heute war das Einrichten eines Knotens über das USB-Kabel gebaut, aber nie an einem
echten Gerät ausprobiert. Jetzt ist es das — und dabei kam einiges zum Vorschein.

**Das Wichtigste zuerst: ein Knoten galt als eingerichtet, ohne es zu sein.** Der
Signierschlüssel der Anlage kam auf dem Knoten nicht an, und die Oberfläche meldete trotzdem
Erfolg. Ein solcher Knoten hätte **nie ein Firmware-Update angenommen** — und das wäre erst
Monate später aufgefallen. Behoben, und der Hub merkt es jetzt, falls so etwas wieder
passiert.

**Der Knoten reagiert sofort statt nach zwanzig Sekunden.** Nach dem Anstecken hat er bisher
erst einmal versucht, sich ins WLAN zu hängen, und in dieser Zeit auf nichts reagiert —
obwohl auf dem Bildschirm „Einrichten" stand. Das Einrichten dauerte dadurch jedes Mal über
zwanzig Sekunden, und lange Werte gingen dabei sogar kaputt. Jetzt läuft der
Verbindungsversuch nebenher: **der Knoten antwortet nach gut einer Sekunde.**

**Ein Knoten behält seine Kennung.** Wer dasselbe Gerät ein zweites Mal einrichtet und dabei
eine andere Kennung einträgt, bekommt sie nicht — an der alten hängen Messwerte, Geräte und
die Adressen, unter denen der Knoten meldet. Die Oberfläche sagt jetzt, welche Kennung das
Gerät behält und wie man wirklich eine neue bekommt (Knoten zuerst entfernen). Der **Name**
lässt sich weiter jederzeit ändern.

**Der Knoten wird richtig benannt.** In der Geräteliste stand bisher nur ein Doppelpunkt, wo
der Name des USB-Wandlers stehen sollte — jetzt steht dort „CH340", „CP2102" oder was sonst
im Kabel steckt.

**Ein während des Schreibens gezogenes Kabel** beendet den Vorgang mit einer verständlichen
Meldung, und die Anlage läuft weiter. Geprüft, mit echtem Kabel.

**Beim Aktualisieren einer bestehenden Anlage:** das Backend muss neu gebaut werden
(`docker compose build backend`), sonst fehlt das Werkzeug zum Beschreiben der Knoten. Ein
blosses Aktualisieren der Dateien genügt nicht.

**Noch nicht geprüft:** der Weg im Browser von Anfang bis Ende, und der M5Stack Atom Lite —
am Kabel hing heute ein ESP32 NodeMCU.

## 2026-09-05 — WP-175: ein Knoten kann jetzt wiegen

Bis heute kannte die Firmware genau drei Messgrössen — Temperatur, Luftfeuchte und
Substratfeuchte —, und sie standen fest im Code. Jetzt kommt **Gewicht** dazu, gemessen mit
Wägezellen über einen HX711.

**Anschliessen:** zwei Leitungen vom HX711 zum Knoten („DOUT" und „SCK"). Beide Anschlüsse
trägst du im Assistenten ein; vorgeschlagen sind die beiden Kontakte am Grove-Stecker des
M5Stack Atom Lite. Der Knoten weist einen Anschluss ab, über den der Takt nicht ausgegeben
werden kann — dort liefert der HX711 sonst dauerhaft einen Anschlagwert, und das sieht aus
wie eine defekte Zelle.

**Die vier Zellen eines üblichen Bausatzes gehören zusammen.** Es sind Halbbrücken; einzeln
ist keine davon messbar, erst alle vier zusammen ergeben eine Waage bis rund 200 kg. Wer eine
einzelne anschliesst, bekommt einen Anschlagwert — und der Knoten sagt genau das, statt eine
Zahl zu erfinden.

**Abgleichen mit zwei Knöpfen:** „Leer tarieren", dann ein Gegenstand mit bekanntem Gewicht
darauf und „Gewicht liegt auf". **Bis beides gemacht ist, meldet der Knoten nichts.** Eine
Zahl in Kilogramm sieht plausibel aus, auch wenn sie es nicht ist — Schweigen ist hier die
ehrlichere Antwort.

**Vorher prüfen, ob die Verdrahtung stimmt:** solange das Kabel am Hub steckt, laufen die
Rohwerte im Fenster mit. Drei Dinge müssen stimmen — der Wert liegt nicht am Anschlag, er ist
ruhig, und er ändert sich deutlich, wenn du auf die Zellen drückst.

Das Gewicht erscheint danach wie jeder andere Messwert; die Anlage kennt „Gewicht" in
Kilogramm längst als Sensortyp.

**Nicht geprüft:** die Hardware selbst. Der Bausatz war beim Bauen noch nicht angeschlossen.

## 2026-09-05 — WP-166c/d: der Knoten wird in der Oberfläche eingerichtet

Der letzte Schritt: was bisher API-Aufrufe waren, ist jetzt ein Ablauf auf der Seite
**Firmware**, Bereich **„Neuen Knoten einrichten"**.

1. **Gerät wählen** — angezeigt werden Chip und MAC-Adresse, kein Gerätepfad. Hängt nur
   eines dran, ist es vorausgewählt. Ist es schon als Knoten eingerichtet, steht das dabei.
2. **Firmware schreiben** — mit Fortschrittsbalken. Angeboten wird nur, was zu diesem Gerät
   passt; ein unpassendes Abbild wird verweigert statt geschrieben.
3. **Beschreiben, was das für ein Knoten ist** — Kennung, WLAN, die Adresse der Anlage, und
   welche Sensoren dranhängen. Ein leeres Passwortfeld heisst „unverändert".
4. **Angekommen?** — die serielle Ausgabe läuft im Fenster mit, und der Knoten gilt erst als
   bestätigt, wenn er sich über das WLAN meldet. „Eingerichtet" ist nicht dasselbe.

**Zugabe, solange das Kabel steckt:** ist ein Substratfeuchte-Sensor eingeschaltet, laufen
seine Rohwerte mit, und zwei Knöpfe („An der Luft", „Im Wasser") gleichen ihn ab. Das
verlangte bisher eine serielle Konsole und einen neuen Firmware-Bau.

**Das Benutzerhandbuch fängt nicht mehr bei „Repository klonen" an.** Abschnitt A.7 ist jetzt
der kurze Weg: Kabel anstecken, sechs Schritte, fertig. Der alte Abschnitt heisst A.7b und
sagt im ersten Satz, dass ihn nur braucht, wer die Firmware selbst ändert.

**Drei Hinweise stehen dort, weil sie wirklich passieren:** ein reines Ladekabel ohne
Datenadern, ein reines 5-GHz-Netz, und eine geratene Adresse der Anlage — bei der der Knoten
richtig eingerichtet aussieht und sich nie meldet.

**Was fehlt:** die im Paket verlangten Bildschirmfotos. Die Seite ist nicht im Browser
angesehen worden, und Bilder aus einem ungeprüften Zustand wären erfunden.

## 2026-09-05 — WP-166b: der Hub nimmt einen ESP32 in Betrieb

Ein neuer Node brauchte bisher einen Entwicklerrechner: Repository klonen, zwei Kopfdateien
ausfüllen, PlatformIO installieren, Port suchen. Nach WP-166a lag die Konfiguration im Gerät;
jetzt kann der Hub sie auch dorthin schreiben.

**Der Ablauf am Kabel**, vollständig über die API:

1. Board anstecken — der Hub listet es mit **Chip und MAC-Adresse**, nicht mit einem
   Gerätepfad. Niemand muss `/dev/ttyUSB0` erraten oder aufschreiben.
2. Factory-Image schreiben. Das ist ein zweites Bild je Firmware-Version, das auch auf ein
   **leeres, frisch ausgepacktes** Board passt — das gewöhnliche Update-Image tut das nicht.
3. Einrichten: WLAN, Broker, Kennungen, Sensoren. **Den Signierschlüssel dieser Anlage und
   die Broker-Zugangsdaten legt der Hub von sich aus dazu** — genau die Werte, die man von
   Hand vergisst.
4. Mitlesen, was das Board sagt, solange das Kabel noch hängt.

**„Eingerichtet" heisst nicht „angekommen".** Der Node gilt erst als bestätigt, wenn er sich
beim Hub gemeldet hat — nicht weil auf der seriellen Leitung etwas Gutes stand. Ein
Flash-Vorgang ohne Rückmeldung lässt den Benutzer im Dunkeln, und genau dort bricht es ab.

**Das falsche Image wird verweigert.** Der Atom Lite und das NodeMCU brauchen verschiedene
Bilder; der Chip sagt, welches. Wo das nicht sicher zu erkennen ist, wird **nicht geraten** —
dann geht es durch, und die Antwort sagt, dass nicht geprüft werden konnte.

**Eine Angabe muss man selbst machen: die Adresse des Hubs im eigenen Netz.** Der Hub kennt
sie nicht verlässlich, und sie zu erfinden hiesse, einen Node auszuliefern, der richtig
konfiguriert aussieht und sich nie meldet.

**Ein Firmware-Release trägt jetzt zwei Dateien.** Beide heissen `.bin` und beginnen gleich —
verwechselt man sie, startet das Board danach nicht mehr. Der Katalog prüft deshalb beide
Richtungen und sagt in der Fehlermeldung, welche Datei gemeint war.

**Alles davon läuft auch ohne Hardware.** Im Simulationsmodus antwortet ein nachgebautes
Board, das sich finden, beschreiben und einrichten lässt — der ganze Ablauf ist damit im
automatischen Test geprüft und nicht nur am Schreibtisch.

Geprüft: 49 neue Tests, ruff und mypy über 328 Dateien grün, beide Firmware-Ziele gebaut.
**Nicht geprüft: der Weg an echter Hardware** — beim Bauen hing kein Board am Kabel.

## 2026-09-05 — WP-166a: die Firmware holt ihre Konfiguration aus dem NVS

Ein ESP32 war bisher **ein eigener Build je Node**: WLAN, Broker, Kennungen, Verdrahtung und
Kalibrierung standen in zwei Kopfdateien, die vor dem Übersetzen ausgefüllt werden mussten.
Damit gab es kein Binary, das sich generisch auf ein beliebiges Board schreiben liesse — und
ohne das ist „einen Node ohne Kommandozeile in Betrieb nehmen" gar nicht erst zu bauen.

**Ab jetzt steht die Konfiguration im Node selbst** (NVS) und wird über dasselbe USB-Kabel
gesetzt, über das er geflasht wurde. Serielle Konsole, 115200, `HELP`:

```
SET node.id node-zelt-a
SET wifi.ssid Grow 2G
SET wifi.password ein langes passwort
SET mqtt.host 192.168.1.50
SET ota.public_key <public_key_hex vom Hub>
CHECK
SAVE
REBOOT
```

`LIST` zeigt alles, `CHECK` sagt, was fehlt, `ERASE` stellt den Auslieferungszustand her.
Die beiden Kopfdateien bleiben — als **Vorbelegung** für den Entwicklerweg, und beide sind
jetzt optional.

**Der Node sagt beim Start, was ihm fehlt**, statt zu schweigen: zuerst seine MAC-Adresse
(die Kennung, mit der der Hub ihn später vorab anlegt), dann seine Einstellungen, dann jede
Lücke einzeln. Ein Board ohne Konfiguration läuft trotzdem an — ein stilles Board ist von
einem defekten nicht zu unterscheiden.

**Vier Fehler fängt die Firmware jetzt beim Eintragen ab, die vorher wie kaputte Hardware
ausgesehen hätten:** ein Analogsensor an einem ADC2-Pin (misst am Schreibtisch, schweigt im
Betrieb), ein Relais an GPIO34–39 (reine Eingänge, schaltet nie), zwei Kanäle auf demselben
PWM-Kanal (ein Gerät springt scheinbar von selbst um), und eine widersprüchliche
Konfiguration überhaupt zu speichern.

**Der Signierschlüssel für Firmware-Updates gehört dazu und ist der leicht zu übersehende
Teil:** er ist pro Anlage verschieden, ein generisch gebautes Binary kann ihn nicht
mitbringen. Fehlt er, lehnt der Node ein Update jetzt **ausdrücklich ab** und sagt es auf der
Konsole — vorher hätte ein Rollout, der einen Node überspringt, nach einem Netzproblem
ausgesehen.

**TLS lässt sich ohne Neubau umschalten**, samt Root-CA über die serielle Leitung
(Zeilenumbrüche als `\n`). Das kostet Platz: der Flash-Verbrauch steigt von 60,8 % auf
76,9 %, weil der TLS-Client jetzt immer mitgelinkt wird. Bewusst bezahlt — für einen Node,
der nie an einem Entwicklerrechner hängt, war TLS vorher schlicht unerreichbar.

Geprüft: 29 neue native Testfälle, `scripts/check.sh firmware` grün, und **beide Build-Wege
übersetzt und gelinkt** — einmal ohne jede Kopfdatei (das generische Binary), einmal mit
Vorbelegung.

## 2026-09-05 — WP-173: Telegram-Kanäle vollständig bearbeiten

Ein eingerichteter Kanal lässt sich jetzt ändern, ohne ihn zu löschen und neu anzulegen:
**Name**, **ab welcher Dringlichkeit** gemeldet wird und die Zugangsdaten stehen in einer
Karte. Sichtbare Werte wie die Chat-ID sind vorbelegt — man sieht, was eingestellt ist,
bevor man es ändert. Der Bot-Token bleibt leer und heisst „unverändert", solange nichts
darin steht (§58).

**Ein Fehler dabei gefunden und behoben:** `PATCH /notifications/channels/{id}` hat die
Konfiguration **ersetzt** statt zusammengeführt. Weil Geheimnisse nicht wieder aus der API
herauskommen, kann die Oberfläche sie gar nicht mitschicken — wer die Chat-ID korrigierte,
löschte damit den Bot-Token. Die Zustellung hörte auf, die Anlage meldete „gespeichert",
und aufgefallen wäre es erst beim nächsten Alarm. `config` wird jetzt eingefügt; ein Feld
ausdrücklich auf `null` zu setzen entfernt es.

Zwei Prüfungen dazu: `min_severity` nimmt nur noch `info`, `warning`, `critical` — bei
einem unbekannten Wert fiel `_severe_enough` still auf `0` zurück, aus einem Tippfehler
wurde also „ab Info" und der Kanal meldete plötzlich alles. Und Konfigurationsschlüssel,
die die Kanalart nicht kennt, werden zurückgewiesen statt für immer in der Zeile zu
stehen.

Geprüft: acht neue Tests in `tests/test_notifications.py`, 26 Tests der Datei grün, ruff
und mypy grün, Frontend-Gates und i18n-Wörterbuch grün.

## 2026-09-04 — WP-171: „es ist nicht Gemini" — und der Benutzer hatte recht

Gemeldet als „es scheint, als wenn Gemini nicht mehr im Chat antwortet". In `ai_usage`
standen vier von vier Antworten des Abends als **verworfen**: Gemini hatte geantwortet,
und die Zahlentreue-Prüfung aus WP-154 hatte jede Antwort weggeworfen.

Die verworfenen Zahlen waren `35.48`, `38.99`, `35.5` — der Kontext trug
`substrate_moisture: 35.4897`. Das Modell hatte die Stellen **abgeschnitten**, die Prüfung
kannte aber nur Rundung: 35,4897 ergibt kaufmännisch 35,49, nie 35,48. Eine korrekt
übernommene Zahl galt damit als Erfindung, und weil ein Fehlalarm die ganze Antwort
kostet, blieb nur der regelbasierte Text übrig.

Getroffen hat es genau die neue Grösse: der kapazitive Substratfeuchte-Sensor liefert vier
Nachkommastellen. Bei `24.4 °C` gibt es nichts abzuschneiden. Rundung **und** Abschneiden
gelten jetzt als dieselbe Zahl mit weniger Stellen — die Nachsicht bleibt sonst eng, `38.99`
ist weiterhin eine Erfindung.

**Dabei kam ein zweiter Grund heraus, und der ist unangenehmer:** der hinterlegte
Gemini-Schlüssel ist keiner, Google antwortet mit `400 API_KEY_INVALID` — und nirgends in
der Oberfläche steht das. Einstellungen sagen „Schlüssel gesetzt: ja", `/health` sagt
`ai: ok`, und ein gescheiterter Aufruf hinterlässt nicht einmal eine Zeile in der
Nutzungszählung. Der stille Rückfall auf den Regelweg ist gewollt; dass er unsichtbar
bleibt, nicht. Steht als **WP-172** im Workplan.

## 2026-09-04 — WP-170: jeder sichtbare Text ist übersetzbar

Gemeldet als „Wurzelraum bleibt in einer englischen Sitzung deutsch" — dahinter lagen zwei
Lücken.

`scripts/i18n_check.py` sieht nur JSX-Text. „Wurzelraum" stand in einem Objektliteral und
wurde von keinem der vier Befunde erfasst; das Skript meldete grün. Die Vorschlagsnamen der
Messzonen laufen jetzt durch `t()`. Ein einmal angelegter Zonenname bleibt unübersetzt — er
ist Inhalt des Benutzers, keine Beschriftung.

Sechs Seiten importierten `@/lib/i18n` überhaupt nicht: KI-Regelbetrieb, Erfahrung,
Firmware, Energie & Kosten, Geräte und Erweiterte Regeln. 35 Texte standen dort als freier
JSX-Text. Sie hängen jetzt alle in `<T>`/`t()`, mit 46 neuen Wörterbucheinträgen.

Das Prüfskript meldet in allen vier Kategorien nichts mehr. Offen bleibt, dass `--strict`
an „Nicht angeschlossen" weiterhin nicht scheitert — das scharf zu schalten betrifft jeden
künftigen Beitrag und gehört als eigene Entscheidung dokumentiert.
## 2026-09-04 — WP-168/169: Knoten entfernen, und sieben rote Tests

**„Lösch mal alle offline knoten" — es gab keinen Weg.** `nodes.py` konnte lesen, ein
Token setzen und ein Token entfernen; einen Node loswerden konnte niemand. Ein Node, der
einmal gesprochen hat, stand für immer in der Liste: Testboards, vertippte Kennungen, die
beiden Nodes des Beispiel-Grows — genau die haben in WP-167 wochenlang jeden Seed-Lauf zum
Scheitern gebracht.

Jetzt gibt es `DELETE /nodes/{id}` und einen Knopf je Zeile. Löschen ist dabei **keine
Aussage über die Hardware**: was entdeckt wird, wird auch wieder entdeckt — meldet sich der
Node erneut, ist er wieder da, mit derselben Kennung. Abgelehnt wird zweierlei: ein Node
mit Sensoren, Geräten oder Kameras (die Meldung nennt die Zahlen — er ist ihre
Herkunftsangabe) und ein Node, der gerade online ist (er wäre in Sekunden wieder da, und
ein Löschen, das nichts löscht, sieht aus wie ein Fehler). Die Node-Zeile zeigt jetzt auch
Zustand, letzte Meldung und Sensorzahl — ohne das ist „offline" nicht zu sehen.

**Dabei ist ein Fehler passiert, und er steht hier, weil er lehrreich ist.** Nach dem
Löschen der vier Offline-Nodes legte der nächste Seed-Lauf den Beispiel-Grow neu an: der
Schutz aus WP-167 hing an den Nodes `node-01`/`node-02`, und die waren gerade weg. Eine
Spur, die man aufräumen kann, ist keine. Der Vermerk steht jetzt in `app_setting` und wird
auch dann gesetzt, wenn der Seed den Grow bloss überspringt.

**Der erste vollständige Prüflauf seit Wochen war rot, an zwei Stellen** — und keine davon
lag am laufenden Arbeitspaket. Sieben Tests aus WP-152 (ein Testdoppelgänger ohne
`daily_limit`, eine Health-Zeile mit vier statt fünf KI-Flächen) und sechzehn
`mypy`-Fehler aus dem Grow-Companion-Merge (fehlende Rückgabetypen in zwei Testdateien,
darunter ein ungeprüftes `session.get`, das `None` sein kann). Alles korrigiert (WP-169).
Die Lehre: `check.sh fast`, einzelne Testdateien und `mypy <datei>` können sämtlich grün
sein, während das Gate rot ist.

## 2026-09-04 — WP-164/165 + UX-026: Messwerte nach Ort, Bänder ausgeliefert, Grow umbenennbar

**Die Startseite zeigte drei fest verdrahtete Grössen.** Temperatur, Luftfeuchte, VPD —
die Seite kannte keine Sensoren, nur diese Liste. Der am Vortag angeschlossene
Substratfeuchte-Sensor lieferte saubere Werte, war unter „Alle Messwerte" und im
Klimaverlauf zu sehen und auf der Seite, die zuerst aufgeht, unsichtbar.

Jetzt stehen die Kacheln **nach Ort gruppiert**, mit dem Namen der Zone darüber: „Canopy:
24,3 °C · 58 % · 1,2 kPa", darunter „Wurzelraum: 42 %". Es gibt keine feste Liste mehr —
angezeigt wird, was gemessen wird. Eine vierte Kachel neben die drei alten zu setzen wäre
die kleine Lösung gewesen und die falsche: sie vermischt Klima über dem Bestand mit dem
Wurzelraum, genau die Vermischung, vor der §8 des Produktkonzepts warnt.

Dazu drei Dinge, die daran hängen: **VPD steht jetzt am Ort seiner Eingangswerte** (die
Engine rechnet es je Zone, das flache `metrics` verlor die Zone und bei zwei Zonen
überschrieb dort eine die andere); **Sensoren ohne Zone bekommen eine eigene Gruppe**, die
so heisst und auf die Zuordnung verlinkt, statt in die Canopy geraten zu werden; und was
**ohne Sensor** bleibt, steht als Zeile darunter — eine Gruppierung nach Ort kann diesen
Zustand nicht zeigen, denn ein fehlender Sensor hat keinen Ort.

**Die Substratfeuchte-Bänder aus WP-162 hatten keine laufende Anlage erreicht.** Der Seed
ist idempotent über Schlüssel **und** Version: die geänderte Vorlage behielt Version 1,
also übersprang er sie bei jedem Update weiter. Beide Vorlagen tragen jetzt Version 2, und
eine Migration trägt die Bänder in die Phasen nach, die in einem bestehenden Grow schon
liegen — nur wo noch keins steht, und nur in Phasen, die nicht beendet sind. Einem
beendeten Abschnitt nachträglich einen Zielbereich zu geben, ändert seine Beurteilung.

**Ein Grow liess sich nicht umbenennen.** `PATCH /grows/{id}` konnte es immer, nur fragte
ihn keine Seite danach; wer sich beim Anlegen vertippt hatte, lebte damit bis zum Ende.
Eine Karte „Name" unter „Grows verwalten". Nur der Name — die Nummer und die Id bleiben,
denn an ihnen hängen Messwerte, Bilder, Timeline, Sensoren und die MQTT-Topics der Nodes.

**Beim Ausliefern kam ein dritter Befund heraus: der Seed war auf der Anlage kaputt.**
`python -m core.seed` scheiterte an einer Node-Id, die eine vollständige Grow-Löschung
überlebt hatte — Hardware bleibt dabei absichtlich stehen (UX-021). Weil alle vier
Seed-Schritte in einer Transaktion liefen, rollten Sensortypen und Phasenvorlagen mit
zurück: ein Update konnte gar keine neue Vorlage ausliefern, und niemandem fiel es auf,
weil die Vorlage im Repository richtig war. Der Beispiel-Grow wird jetzt nicht mehr
wiederbelebt, und jeder Schritt hat seine eigene Transaktion (WP-167).

**Neu als TODO:** WP-166 — einen ESP32 ohne Kommandozeile in Betrieb nehmen. Das
OTA-Update danach ist gebaut; es ist der erste Schritt, der einen Entwicklerrechner
voraussetzt.

## 2026-09-04 — WP-161/162/163: Messwerte sichtbar, Substratfeuchte beurteilbar, Zonen anlegbar

Drei Befunde aus dem Anschliessen eines Substratfeuchte-Sensors.

**„Alle Messwerte" zeigte nicht alle Messwerte.** Die Liste unter `/ueberwachung` lief
allein über die Zielbereiche der laufenden Phase; ein Sensor, der sauber liefert, war
unsichtbar, solange für seine Messgrösse kein Zielbereich hinterlegt war — genau in dem
Moment, in dem jemand nachsehen will, ob der neue Sensor funktioniert. Jetzt gibt es einen
zweiten Abschnitt „Weitere Messwerte". Getrennt und nicht in derselben Liste: ein Wert mit
Zielbereich kann „zu hoch" sein, einer ohne kann das nicht. Die Zusammenfassung zählt gegen
die beurteilbaren Grössen, sonst läse sich „3 von 5 im Zielbereich" wie zwei Probleme.

**Die Phasenvorlagen kannten keine Substratfeuchte.** Beide haben jetzt Bänder — absichtlich
breite. Die Prozentzahl eines kapazitiven Sensors ist keine physikalische Grösse, sondern
eine Lage zwischen zwei selbst gemessenen Stützstellen (0 % = Luft, 100 % = freies Wasser);
zwei Sensoren oder zwei Substrate liefern bei gleichem Zustand verschiedene Zahlen. Feucht
in der Keimung, später trockener. Trocknung und Fermentation bekommen kein Band: dort steht
keine Pflanze mehr im Topf.

**Zonen liessen sich nicht anlegen.** `POST /grows/{id}/zones` gibt es seit WP-019, und
`createZone` steht in `lib/api.ts` — aufgerufen hat es keine Seite. Ein neuer Grow bekommt
eine Zone, und dabei blieb es. §8 des Produktkonzepts macht die Zone zum tragenden Begriff:
21,4 °C im Raum und 25,2 °C im Bestand sind zur selben Zeit beide richtig. Neue Karte
„Messzonen" unter Grow, mit den sechs Kernzonen aus §8 zur Auswahl.

Sechs neue Tests, 19 Wörterbucheinträge.

## 2026-09-04 — WP-160a: ein Node ohne Netz läuft und meldet sich

Beim ersten Flash auf echte Hardware aufgefallen: der Node schwieg vollständig. Kein Banner,
keine Messung, keine Fehlermeldung.

`ConnectWiFi()` und `ConnectMqtt()` waren Endlosschleifen in `setup()`, die den Watchdog von
innen zurücksetzten. Ein falsches WLAN-Passwort, ein 5-GHz-Netz oder ein nicht laufender
Broker hielten den Node fest, bevor `loop()` je erreicht war — kein Neustart, keine Ausgabe,
kein Unterschied zu einem toten Board.

Damit wurde auch der Fail-Safe nie erreicht: die Rückfallebene für „kein Hub" (Spec §36)
sitzt in `loop()`. Der Ausfall, gegen den sie schützt, verhinderte ihre Aktivierung. Und die
Kalibrierung des Feuchtesensors war nicht durchführbar, weil der Rohwert erst nach dem
Verbindungsaufbau ausgegeben wurde — kalibriert wird aber am Schreibtisch, ohne Hub.

Jetzt: ein Banner vor jedem Netzversuch mit Node-ID, aktiven Sensoren, Pins und dem Hinweis
auf eine fehlende Kalibrierung. WLAN mit 20-Sekunden-Grenze und einer Meldung, die die
beiden häufigen Ursachen nennt. MQTT mit einem Versuch je Aufruf und dem Fehlercode des
Brokers. Der Node läuft in jedem Fall los und versucht die Verbindung alle 15 Sekunden
erneut.

## 2026-09-04 — WP-160: kapazitiver Substratfeuchte-Sensor am Node

Der ESP32-Node las bisher genau einen Sensor: einen DHT22 an einem festen Pin. Kein
Analogeingang, keine Kalibrierung. Der Sensortyp `substrate_moisture` gibt es im Backend
längst, und der Simulator erzeugt ihn vollständig — es fehlte allein die Firmware.

`core/soil_moisture.h` rechnet den Rohwert in Prozent, nativ geprüft. Ein kapazitiver
Sensor misst verkehrt herum: trocken ist der Rohwert hoch. Deshalb zwei gemessene
Stützstellen statt einer Skala — welcher Wert grösser ist, entscheidet die Kalibrierung,
nicht der Code. Ein eigener Test hält das fest, denn die Verwechslung baut eine Anlage, die
beim Giessen trockener wird.

Unkalibriert veröffentlicht der Node **nichts**: die Vorgabe sind zwei gleiche Stützstellen,
und ohne Spanne gibt es keine Umrechnung. Die beiden ADC-Anschläge gelten als
Verdrahtungsfehler statt als Messwert — ein offener Eingang oder ein Kurzschluss landet
dort, ein echter Sensor nie.

`GM_DHT_ENABLED` und `GM_SOIL_ENABLED` schalten die Sensoren einzeln. Ausgelöst hat das ein
zweiter Node, an dem nur der Bodenfeuchtesensor hängt: ohne Schalter hätte er im Messtakt
DHT-Lesefehler gemeldet. Damit einher ging eine Korrektur — ein DHT-Lesefehler beendete
bisher die ganze Veröffentlichung, was mit einem Sensor richtig war und mit zweien die
Substratfeuchte mit verstummen liesse.

Der Rohwert geht immer auf die serielle Konsole, auch wenn er nicht veröffentlicht wird: er
ist das Werkzeug zur Kalibrierung und die einzige Möglichkeit, eine falsche Verdrahtung zu
erkennen, bevor jemand einer Prozentzahl glaubt.

Acht native Tests; der Hardware-Build übersetzt in beiden Konfigurationen. Anleitung zur
Verkabelung und Kalibrierung in `docs/DEVELOPMENT.md`.

## 2026-09-04 — WP-159: Messskript für die lokale Modellwahl

`scripts/modelle_messen.py` misst Kandidaten gegen die echten Aufgaben der Anlage: den
`ask`-Prompt gegen einen Zustand und den `explain`-Prompt gegen eine Empfehlung. Erfasst
werden Latenz, Antwortlänge und der Anteil der Antworten mit einer Zahl ohne Deckung —
dieselbe Prüfung, die im Betrieb eine Antwort verwirft (WP-154).

Gemessen wird **je Fläche**, nicht je Modell: ein Modell, das an `ask` scheitert, kann
`explain` einwandfrei erledigen. Das Ergebnis ist eine Belegungstabelle, keine Rangliste.

Die Kandidatenliste trennt Ursachen statt eine Reihenfolge zu erzeugen. Gemma 3 4B und 12B
sind dasselbe Modell in zwei Grössen — unterscheiden sie sich, liegt es an der Grösse, und
daraus folgt eine Hardwareaussage; unterscheiden sie sich nicht, hilft mehr Hardware nicht.
Mistral Small ist die Kontrolle gegen die Familie und die lizenzreine Alternative.
`llama3.2:3b` läuft als Nullpunkt mit.

Das Skript fährt Ollama nicht selbst hoch, sondern sagt, wie es geht: das Compose-Profil
`ai` ist bewusst nicht Teil von `compose up`.

**Gelaufen ist die Messung nicht.** Sie braucht ein laufendes Ollama und rund 25 GB Modelle;
diese Maschine hat 3,8 GB RAM. `ollama_model` bleibt deshalb auf `llama3.2:3b` — den
Standardwert ohne Messung zu ändern hiesse, eine Vermutung als Ergebnis auszugeben, und
genau davor soll dieses Paket schützen. `docs/DEVELOPMENT.md` erklärt den Ablauf.

## 2026-09-04 — WP-157/158: sichtbar, wo die KI mitschreibt

Die KI-Karte unter Einstellungen zeigte bisher Anbieter, Modell und Schlüsselfelder — die
Umsetzung, nicht die Wirkung. Und **eine** Einstellung für alles, obwohl der Assistent
Zahlen bekommt und die Bildanalyse Fotos.

Jetzt steht dort je Fläche (Chat, Empfehlungs-Begründung, Insight-Deutung, Zusammenfassung,
Bildanalyse): der tatsächliche Zustand — nicht die Einstellung, sondern was daraus folgt —,
was die Anlage an dieser Stelle verlässt, was ohne KI dort stünde, und wie oft sie heute
gefragt hat. Jede Fläche ist einzeln abschaltbar. Die Bildanalyse bietet kein lokales Modell
mehr an (WP-155).

**Der Textvergleich steht an der Karte, nicht in den Einstellungen.** Das Arbeitspaket sah
eine Vorher/Nachher-Vorschau in den Einstellungen vor; bei der Umsetzung ist sie dorthin
gewandert, wo der Vergleich echt ist. Die Assistentenantwort und die Empfehlungs-Begründung
tragen beide „Dieselbe Antwort ohne KI" bei sich, aufklappbar. Eine zweite Vorschau in den
Einstellungen hätte dasselbe an einer Stelle gezeigt, an der niemand arbeitet — und einen
zusätzlichen Modellaufruf gekostet.

Die Empfehlungskarte holt ihre ausformulierte Begründung beim Aufklappen von „Warum sehe ich
das?" — einmal je Karte, nicht beim Laden der Seite. Bleibt sie aus, steht die Karte
unverändert da: ein Fehler der KI ist kein Fehler der Anlage.

Erzeugter Text ist gekennzeichnet, aber nicht als Warnung: eine andere Herkunft ist keine
schlechtere Auskunft. Zahlen stammen weiterhin aus der Berechnung, auch wenn der Satz
darum herum erzeugt ist.

31 neue Wörterbucheinträge; Typecheck, ESLint, Prettier und der Wörterbuchtest grün.

## 2026-09-04 — WP-156: der Coordinator bekommt seinen ersten Aufrufer

WP-022 hatte Tools und Coordinator gebaut, geprüft und dokumentiert — und
`AICoordinator.run()` wurde nirgends aufgerufen. Vier von fünf System-Prompts liefen nie.
`explain` läuft jetzt.

`POST /recommendations/{id}/erklaerung` formuliert eine fertige Empfehlung aus. Ausgelöst
wird das vom Aufklappen der Begründung, **nicht** vom Erzeugen der Empfehlung: Empfehlungen
entstehen alle zehn Minuten für jeden aktiven Grow, und für Texte zu zahlen, die niemand
liest, wäre die teuerste Art, dieses Paket zu bauen. `POST` und nicht `GET`, weil der erste
Aufruf etwas erzeugt, Geld kostet und gespeichert wird.

`explain` ist die risikoärmste der vier Aufgaben: die Aussage steht fest, das Modell liefert
nur Sprache. Der Prompt sagt das jetzt auch — er war ein Satz und ist eine Anweisung, die
das Umformulieren von der Aussage trennt. `PROMPT_VERSION` steht deshalb auf `v2`.

Die Erklärung wird an der Empfehlung gespeichert (Migration 0038) und beim nächsten
Aufklappen wiederverwendet. Ihre Herkunft trägt `basis` — die deterministische Fassung, aus
der sie entstand. Ändern sich die Zahlen der Empfehlung, stimmt die Basis nicht mehr und die
Erklärung wird neu erzeugt: ein Text zu Zahlen, die es nicht mehr gibt, wäre schlimmer als
keiner.

Der Endpunkt antwortet **immer**. Ohne Modell, bei abgeschalteter Fläche, erreichter
Tagesgrenze oder verworfener Antwort kommt die deterministische Fassung; die Herkunft sagt,
welcher Fall vorliegt. Die Zahlenprüfung aus WP-154 gilt auch hier — sie wiegt sogar
schwerer, weil die Erklärung neben den Zahlen steht, aus denen sie stammen soll.

Es entsteht kein Weg zur Hardware: der Coordinator schaltet nichts, `ai/tools.py` kennt
weder Treiber noch Gateway, und dieses Modul schreibt einen Text.

`analyze` und `summarize` bleiben bewusst ohne Aufrufer. Acht neue Tests; drei bestehende
Tests hatten die Prompt-Version fest verdrahtet und prüfen jetzt die Konstante.

## 2026-09-04 — WP-155: die Bildauswertung ist Cloud-only

**Umkehrung einer getroffenen Entscheidung** — ADR-0019 §1 nannte ein lokales Vision-Modell
unter Ollama den Referenzweg. Der Nachtrag im ADR hält die Änderung und ihren Grund fest;
der alte Absatz bleibt lesbar stehen.

Der Grund steht im eigenen Prompt: für Bilder wird ausdrücklich Zurückhaltung verlangt
(„nenne nur, was du siehst, keine Diagnose, ein Reflex ist kein Befall"). Genau darin sind
kleine lokale Bildmodelle am schwächsten — sie beschreiben nicht, sie raten. Dazu kommt,
dass die Bildauswertung die einzige Fläche ist, die von selbst läuft, und ein Bildmodell
deutlich mehr Rechenzeit braucht als ein Textmodell.

`ai_vision_provider` bietet `ollama` nicht mehr an, und der Rückfall auf `ai_provider`
liefert ihn auch nicht mehr: wer für Text ein lokales Modell fährt, hat keine
Bildauswertung. Das ist ein gültiger Betriebszustand, kein Fehler — die Kernfunktion hing
nie daran.

Eine bestehende Installation mit lokalem Bildmodell hält die Anlage nicht an: der Wert wird
beim Start auf „aus" gesetzt und **gemeldet**. Ein Startabbruch wäre die falsche Antwort —
eine Anlage misst und regelt weiter, auch wenn sie keine Bilder mehr deutet.

`ai_vision_cloud_allowed` behält seine Bedeutung unverändert. Die Freigabe gilt jetzt
ausnahmslos; bisher war `ollama` davon ausgenommen.

Zwei bestehende Tests hielten die alte Entscheidung fest und sind mit umgeschrieben; vier
neue kommen dazu.

## 2026-09-04 — WP-154: Zahlentreue wird geprüft, nicht erbeten

Der `ask`-Prompt verlangt „erfinde keinen Messwert". Das war eine Bitte; ein kleines Modell
erfindet trotzdem, und eine erfundene Zahl ist in einer Anlage, die Nachvollziehbarkeit
verspricht, der teuerste Fehler — der Betreiber handelt danach.

`ai/zahlentreue.py` prüft jede Zahl der Antwort gegen den übergebenen Zustand. Herleitbar
ist ein Wert auch gerundet (22,4 für 22,43) und aus Texten im Zustand (Alarmmeldungen
tragen Zahlen); Zahlen aus der Frage gelten ebenfalls. Punkt und Komma zählen beide als
Dezimaltrenner, weil das Modell gern englisch formatiert, auch wenn es deutsch antwortet.
Findet die Prüfung eine Zahl ohne Deckung, wird die Antwort verworfen und der regelbasierte
Weg antwortet — dieselbe Behandlung wie bei einem Anbieterfehler.

Bewusste Nachsicht in die ungefährlichere Richtung: ganze Zahlen bis 31 werden
durchgelassen. „In den letzten 7 Tagen" ist eine Zählung und steht selten im Zustand; eine
erfundene 7 kostet nichts, eine erfundene 78,4 % eine Fehlentscheidung. Messwerte tragen
fast immer Nachkommastellen.

**Schema-Zwang ist dabei verworfen worden**, obwohl das Arbeitspaket ihn vorsah: erzwungene
Ausgabe legt die Struktur fest, nicht die Werte. Sie hätte vier Adapter berührt und an der
Zusage nichts geändert.

Verworfene Antworten stehen mit in `ai_usage` (neue Spalte `rejected`, Migration 0037): der
Aufruf hat gekostet und gehört in dieselbe Rechnung, und eine Fläche, deren Modell dauernd
erfindet, soll sichtbar sein statt still schlechter zu werden.

14 neue Tests.

## 2026-09-04 — WP-153: eine einheitliche Herkunft für jede KI-Ausgabe

Die Angabe „wer hat das geschrieben" gab es zweimal in zwei Formen: `generated_by` als
Textfeld am Assistenten, Anbieter/Modell/Prompt-Version als Spalten an der Bildaussage.
Jetzt tragen beide dieselbe `Herkunft` — Erzeuger, Prompt-Stand, Kontextverweis, Zeitpunkt
und die deterministische Fassung.

`PROMPT_VERSION` wird erstmals mitgeschrieben. `ai/prompts.py` versioniert die
System-Prompts ausdrücklich, damit ein geändertes Antwortverhalten zurückführbar ist —
gespeichert wurde die Version bisher nirgends.

Der tragende Teil ist `basis`: die deterministische Fassung entsteht jetzt **immer**, auch
wenn ein Modell antwortet. Der Assistent rechnet seine Regelantwort vor dem Modellaufruf
und gibt sie mit hinaus. Damit ist „wie ist das Ergebnis mit KI anders" keine Beschreibung
mehr, sondern zwei Texte nebeneinander — die Grundlage für Vorschau (WP-157) und
Kennzeichnung (WP-158). Nebeneffekt: die Ersatzantwort steht bereit, bevor das Modell
gefragt wird.

`generated_by` bleibt, ist aber abgeleitet statt doppelt gepflegt; die Oberfläche liest es
unverändert. Die Bildaussage leitet ihre Herkunft aus den vorhandenen Spalten ab — keine
Migration, keine zweite Wahrheit. `basis` bleibt dort leer: zu einem Foto gibt es ohne
Modell nichts zu sagen.

Sieben neue Tests.

## 2026-09-04 — WP-152 nachgezogen: die Flächenschalter sind erreichbar

Das Paket war nach innen fertig und nach aussen nicht angeschlossen: die Registry wertete
die Einstellungen je Fläche korrekt aus, aber es gab keinen Weg, sie zu setzen.
`api/v1/ai_settings.py` hat eine ausdrückliche Feldliste, in der die neuen Schlüssel
fehlten, und `docker/docker-compose.yml` reicht nur die dort aufgezählten
Umgebungsvariablen an den Container weiter — eine Zeile in der `.env` wäre nie angekommen.

`GET /settings/ai` liefert jetzt zu jeder Fläche beides: die Einstellung und das, was
daraus folgt (`effective_provider`, `effective_model`, `effective_daily_limit`) sowie die
Modellaufrufe der letzten 24 Stunden. Beides zusammen, weil nur die zweite Hälfte die
Frage beantwortet, die der Betreiber wirklich hat — läuft hier gerade ein Modell, und
welches. Die Bildauswertung steht mit in der Liste, obwohl sie technisch keine der fünf
Textaufgaben ist.

`PUT /settings/ai` nimmt Änderungen je Fläche entgegen. Ein weggelassenes Feld bleibt
unverändert, ein ausdrückliches `null` setzt die Abweichung zurück auf „erbt" — ohne diese
Trennung liesse sich eine einmal gesetzte Abweichung nur ersetzen, nie aufgeben. Die
Bildauswertung lehnt `null` als Tagesgrenze ab: sie hat keine Grenze, von der sie erben
könnte, und `0` sperrt dort.

Compose reicht alle 16 neuen Variablen durch. `ai_vision_daily_limit` ist zusätzlich über
die Oberfläche änderbar; bisher war es das einzige Vision-Feld, das nur in der `.env` stand.

16 weitere Tests (33 insgesamt in `test_ai_surfaces.py`). Darunter der Fall, an dem eine
frische Installation sonst beim Start gescheitert wäre: Compose gibt eine nicht gesetzte
Variable als leeren Text weiter, und die Zahlenfelder müssen das als „nicht gesetzt" lesen.

## 2026-09-04 — WP-152: KI je Fläche schaltbar, mit eigenem Modell

Die KI war eine einzige Entscheidung: `ai_provider` galt für alles. Jetzt ist jede Fläche
einzeln einstellbar — Assistent, Empfehlungs-Wortlaut, Insight-Deutung, Zusammenfassung
und Bildauswertung. Die Anbieterwahl je Fläche ist dreiwertig: leer erbt vom gemeinsamen
Anbieter, `none` schaltet genau diese Fläche ab, ein Anbietername sticht. Vorher fielen
„nicht gesetzt" und „aus" zusammen, womit sich eine einzelne Fläche nicht abschalten liess.

Neu ist ausserdem ein Modell je Fläche (`ai_<flaeche>_model`). Bisher leitete die Registry
das Modell aus dem Anbieternamen ab, sodass zwei Flächen auf demselben Anbieter dasselbe
Modell benutzen mussten. Die Flächen sind aber unterschiedlich schwer: eine fertige
Empfehlung umzuformulieren kann ein kleines Modell, aus einem grossen Zustand die richtigen
Zahlen zu suchen nicht. Auf begrenzter Hardware ist das der Unterschied zwischen lokal
brauchbar und unbrauchbar.

Modellaufrufe werden in `ai_usage` mitgeschrieben — Fläche, Anbieter, Modell, Zeitpunkt und
ob ein Mensch oder die Anlage gefragt hat. Kein Inhalt: weder Frage noch Antwort noch
Kontext. Daraus speist sich eine Tagesgrenze je Fläche (`0` heisst unbegrenzt) und der
Zähler für die Einstellungsseite. Die Zeilen überleben eine Grow-Löschung mit
`grow_id = NULL`: der Aufruf hat gekostet, und andernfalls liesse sich eine Tagesgrenze
durch Löschen eines Grows zurücksetzen.

Alle neuen Schlüssel sind über die Oberfläche änderbar und wirken ohne Neustart.
17 neue Tests; Lint, Typen und die betroffenen Testdateien grün.
## 2026-09-04 — UX-025: Proton-Pass-Attribut an Formular-Karten tolerieren

Der gemeldete Hydration-Unterschied betrifft ausschließlich das extern eingefügte
Attribut data-protonpass-form am statischen section-Wrapper der Komponente Karte.
Dort wird suppressHydrationWarning gezielt gesetzt. Die interaktiven Kinder werden
weiter normal hydriert und geprüft; keine globale Unterdrückung, kein SSR-Abschalten.
Frontend-Typecheck, Lint, Formatierung, Regressionstests und Build geprüft.
Die Proton-Pass-Erweiterung selbst ist in der verfügbaren Testumgebung nicht installiert;
der konkrete Auslöser ist durch Screenshot und Abgleich mit dem Quellcode belegt.

## 2026-09-04 — UX-024: Grow direkt von der Startseite verwalten

Im Kopf der Grow-Startseite steht neben Status und Auswahl „Grow verwalten“.
Der Link übergibt die ID des angezeigten Grows; die Verwaltung wählt ihn sofort aus.
Der vorhandene Rückweg führt zur Grow-Startseite. Der Einstieg unter Mehr bleibt.
Handbuch und englische Übersetzung ergänzt. Frontend-Gates und Browserablauf geprüft.

## 2026-09-04 — UX-023: Änderungen auf main zusammengeführt

Auf ausdrücklichen Benutzerwunsch UX-019 bis UX-022 in den aktuellen main-Stand
integriert. Bestehende Review-Korrekturen bleiben erhalten, einschließlich entfernter
/ki-Route und gemeinsamem Übersetzungswörterbuch. Konflikte in Dokumentation und
Übersetzungen zusammengeführt. Typecheck, Lint, Formatierung, acht Frontend-Tests
und Build grün; Insights-Readiness und Grow-Purge als Backend-Integration geprüft.
Live-Checkout wird auf main umgestellt. Weitere Installationen auf main erhalten
die Änderungen mit dem regulären scripts/update.sh.

## 2026-09-04 — UX-022: Anfängeranleitung für Grow-Löschung

Benutzerhandbuch B.17 erklärt Abschluss, Abbruch und endgültige Löschung, die genaue
Namensbestätigung, Löschumfang, erhaltene Hardware und externe Sicherungen. Enthält
eine Schrittfolge zur Sensor-Wiederverwendung mit Beispiel, Begriffserklärungen und
Hilfe bei typischen Problemen. Direkte Verweise am Handbuchanfang, in B.1 und B.16.10.
Anleitung mit aktuellen UI-Bezeichnungen und implementiertem Ablauf abgeglichen;
Markdown-Diff geprüft. Reine Dokumentation, keine neuen Anwendungstests erforderlich.

## 2026-09-04 — UX-021: Vollständige Grow-Löschung und Sensor-Wiederverwendung

Unter Mehr → Grows verwalten können abgeschlossene/abgebrochene Grows nach Eingabe
ihres Namens vollständig gelöscht werden. Der Dialog zeigt betroffene Datensätze.
Die Admin-API entfernt auch FK-lose Historie (Audit, Alarme, Roh-/Rechenwerte,
Geräteverlauf), Bildanalysen und die sechs Timescale-Materialisierungen. Echte Dateien
werden nach dem Datenbank-Commit entfernt; ein persistenter Auftrag wiederholt
fehlgeschlagene Dateilöschungen im Hintergrund und nach Neustarts.
Sensoren/Kameras/Geräte bleiben deaktiviert ohne Grow-/Zonenzuordnung erhalten;
laufende Geräte blockieren die Löschung, ohne einen direkten Hardware-Schaltpfad.
Unter Hardware lässt sich ein unzugeordneter Sensor auswählen und dem neuen Grow
zuweisen; IDs, Node-Verbindung und Kalibrierung bleiben gleich.

Validierung: 76 Backend-Tests grün; sechs neue Löschtests zusätzlich mit tatsächlich
komprimierten Rohdaten und Aggregaten grün. Typecheck, Lint, Formatierung, acht
Frontend-Regressionstests und Build grün. Browser: Namensschutz, Löscherfolg,
Sensorübernahme, Grow-Abschluss und mobile Darstellung bei 390px geprüft.
Nur eigene Vorschau-Testdaten verwendet und anschließend entfernt. Ein unterbrochener
SSH-Tunnel wurde wiederhergestellt. Der zusätzliche Mypy-Lauf wurde vom System mit
Exit 137 beendet; hierfür wird kein erfolgreicher Check behauptet.
Details, technische Grenzen und Betriebsablauf: GROW-DELETION.md.

## 2026-09-04 — UX-020: Doppelte React-Keys in Insights behoben

Die beiden statischen Komponenten InsightProgress und InsightAvailability hatten
dieselbe Grow-ID als Key. Diese unnötigen Child-Keys sind entfernt; der bestehende
Key am gemeinsamen InsightsContent setzt den Zustand beim Grow-Wechsel zurück.
Beide gemeldeten Fehler hatten dieselbe Ursache. Keine Analysefunktion entfernt.

Typecheck, ESLint, Formatierung, acht Regressionstests und Produktionsbuild grün.
Browserprüfung in der laufenden Vorschau: beide Bereiche ohne aktuelle Hinweise,
Wechsel #001 → #002 → #001 mit passenden Daten; Next.js-Dev-Tools ohne Issue-Eintrag.
Die frühere Browserprüfung hatte die Key-Warnung übersehen; statische Checks erfassen
solche React-Laufzeitwarnungen nicht. Bereitstellung über das reguläre Updateskript
auf ux/grow-companion-v1; main bleibt unverändert.

## 2026-09-04 — UX-019: Lesbare Telegram-Alarme mit Kontext

Telegram erhält ein eigenes HTML-Layout mit Markenname, Schweregrad, Grow/Phase,
Messgröße, Einheit, Grenzwert, Abweichung, Dauer, lokalem Zeitstempel und passendem
Prüfhinweis. Kontext kommt aus den bestehenden Stammdaten, ohne neue Alarmregeln.
Sensor-Ausfallwerte bleiben Zeitangaben; fehlende Daten werden nicht erfunden.
HTML-Escaping und Feldgrenzen verhindern Formatfehler. Webhook-Payload unverändert.

Bestehende Telegram-, SMTP-, Alert- und Notification-Tests sowie zusätzliche Format-
und Metadaten-Tests geprüft. Ruff grün. Kein realer Telegram-Testversand.
Vorlage und Beispiel: `TELEGRAM-NACHRICHTEN.md`. Push und reguläres Live-Update
auf `ux/grow-companion-v1`, main unverändert.

## 2026-09-04 — Technisches Review des Grow-Companion-Umbaus

Der UX-Zweig `ux/grow-companion-v1` ist gegen `main` gelesen und an neun Stellen
korrigiert worden. Die drei, die Betrieb kosten:

**Der geführte Grow-Start schaltete nebenbei die ganze Anlage um.** Schritt 5 („Was soll
AutoFlower tun?") stand fest auf „nur überwachen" und schrieb diese Antwort beim
Abschluss immer nach `POST /settings/betriebsart`. Der Endpunkt setzt beim Abschalten
**jeden** Grow auf Autonomiestufe 0 (WP-147, ausdrücklich so gebaut). Wer seinen zweiten
Grow anlegte und die empfohlene Vorgabe stehen liess, hielt damit die Automatik der
Anlage an — ohne Frage, ohne Meldung. Jetzt folgt die Vorauswahl dem, was die Anlage
heute tut, geschrieben wird nur bei einer Änderung, und ein Abschalten sagt vorher, was
es kostet.

**„Ich weiss es nicht" führte in eine Sackgasse.** Ohne Sortentyp gab es keine
Phasenvorlage, ohne Vorlage keine Phasen, ohne Phasen keine Zielbereiche und damit keine
Alarme — und die Oberfläche hat für einen bestehenden Grow keinen Weg, Phasen
nachzutragen: der Vorlagen-Import liegt unter „KI-Regelbetrieb" und ist ohne
Gerätesteuerung ausgeblendet. Der Assistent fragt jetzt an dieser Stelle nach einer
Vorlage, statt den Grow leer anzulegen.

**Beispielfragen taten im Heimnetz nichts.** `crypto.randomUUID()` gibt es nur im
„secure context"; unter `http://192.168.x.x:3000` — dem dokumentierten Normalfall
(BENUTZERHANDBUCH A.5) — ist es `undefined`, der Aufruf warf, der Knopf blieb stumm. Auf
`localhost` fällt das nie auf.

Dazu: das zweite Wörterbuch `GROW_COMPANION_EN` lief an `scripts/i18n_check.py` vorbei
(26 doppelte Schlüssel mit stillem Gewinner, 24 Waisen, jeder neue Text galt als
unübersetzt) — beide Dateien sind zu einer vereinigt, das Prüfskript kennt „Doppelt" als
vierten Befund und lässt `--strict` daran scheitern. `/ki` gab es nach dem Umbau doppelt
(als `/assistant` und `/bildanalyse`) und ist entfernt — ohne Weiterleitung, auf
ausdrückliche Entscheidung des Benutzers. Die
Warteschleife der Bildauswertung lief nach dem Verlassen der Seite bis zu zwei Minuten
weiter. Eine fehlende Messreihe legte die Klimavorschau auf Grow Home dauerhaft auf
„Wird geladen" (`Promise.all` statt `allSettled`). `/insights/readiness` hat ein
Antwortmodell statt `dict[str, Any]` und wird alle fünf statt jede Minute abgefragt —
die Abfrage gruppiert das ganze Vergleichsfenster.

Gelöschte Begründungen in `Chart.tsx`, `layout.tsx`, `timeline/page.tsx` und beim
Herauslösen von `PhaseTargets` sind wiederhergestellt.

Offen als eigenes Paket: **WP-151** — Vorschaubilder. Camera und Galerie laden heute
Originale, auch für 120 Pixel breite Vorschauen.

Validierung: Frontend-Typecheck, ESLint, Prettier, acht Regressionstests, Wörterbuch
(`--strict`, keine Waisen, keine Dubletten), Backend ruff/ruff format/mypy grün.

## 2026-09-04 — UX-018: Erste Insights anhand realer Messhistorie einordnen

Unter „Noch keine aktuellen Hinweise“ stehen nun Grow-Alter, Dauer seit der ersten
gültigen Messung, belegte Stundenintervalle und eine bedingte früheste Auswertungszeit.
Die neue rein lesende API `/insights/readiness` zählt dieselben gültigen Stunden-Buckets
wie der Ratenvergleich. Fehlende oder veraltete Daten ergeben keinen erfundenen Termin.
Die Hochrechnung setzt lückenlose neue Stunden voraus und berücksichtigt aus dem
Sieben-Tage-Fenster herausfallende Messungen. Auswertbarkeit verspricht keine Anomalie.
Für Nachtfeuchte werden echte auswertbare Nächte mit der bestehenden Analysefunktion
gezählt; fehlender Lichtplan und noch benötigte Nächte sind sichtbar.

Zielbereiche haben außerdem eine eigene Adresse `/zielbereiche` und einen eindeutigen
Einstieg unter Mehr. Dort ist das gemeinsame Phasenformular direkt erreichbar; die
bestehende Einbettung unter Einstellungen bleibt kompatibel. Der Live-Checkout und
Container-Mount wurden geprüft, eine abweichende alte Ansicht war nicht reproduzierbar.

Validierung: Frontend-Typecheck, ESLint, Formatierung, acht Regressionstests und Build
grün; sechs Backend-Tests für Leerstand, Teilhistorie, veraltete Daten, ausreichende
Daten, rollierende Fenster und API inklusive unbekanntem Grow grün. Ruff grün.
Browser: reale Leerhistorie unter Insights, direkter Mehr→Zielbereiche-Einstieg.
Push und reguläres Live-Update nur auf UX-Branch, main bleibt unverändert.

## 2026-09-04 — UX-017: Markenname AutoFlower

Sichtbare Produkttexte in Grow Home, Onboarding, Camera, Insights und KI-Chat sowie
DE/EN-Wörterbuch und Alarm-E-Mail-Betreff auf `AutoFlower` vereinheitlicht.
Technische Kennungen, Speicher-Keys, Dateinamen und Konfiguration bleiben unverändert.
Frontend-Typecheck, Lint, Formatierung, acht Regressionstests und Build grün;
neun bestehende SMTP-/E-Mail-Tests im isolierten Entwicklungscontainer grün.
Push auf UX-Branch und Live-Update über `scripts/update.sh`; main unverändert.

## 2026-09-04 — UX-016: KI-Chat und direkte Beispielfragen

Insights benennt den KI-Assistenten ausdrücklich. `/assistant` ist eine eigene Chatseite
statt eines Redirects auf den zuletzt gemerkten KI-Reiter. Alle Frage-Links aus Insights
führen dorthin; die bestehende KI-Seite verwendet dieselbe Chatkomponente weiter.
Beispielfragen werden im aktuellen Grow direkt gesendet. Eine einmalige Übergabe in
sessionStorage verhindert Wiederholungen durch Reload oder React Strict Mode und hält
Fragetext aus der URL. Abweichende Grow-ID und ungültige Übergaben werden verworfen.

Typecheck, ESLint, Formatierung, acht Regressionstests und Build grün. Im Browser:
Insights-Beispielfrage als Chatnachricht plus strukturierte Antwort sichtbar; Rückweg
zu Insights erhalten. Backend und Bildanalyse unverändert. Push/Update ausschließlich
auf `ux/grow-companion-v1`, kein Merge nach main.

## 2026-09-04 — UX-015: Bildanalyse direkt, Sensor-Insights erklärt, Phasenformular

- `/bildanalyse` öffnet unabhängig vom gemerkten KI-Reiter direkt die Bildauswertung.
  Camera, Galerie und Mehr verlinken dorthin; bestehende KI-Bereichslinks bleiben gültig.
  Die Bildkomponenten sind geteilt, die Auswertungslogik bleibt erhalten.
- Insights ersetzt den pauschalen Lernzustand und die unbelegten Häkchen durch aktuelle
  Messreihen/Stand sowie konkrete Voraussetzungen. Backend geprüft: aktive Grows alle
  600 Sekunden; Ratenvergleich mindestens 32 belegte Stundenintervalle in sieben Tagen,
  Sensorvergleich mindestens zwei Sensoren mit fünf gültigen Messungen in einer Stunde,
  Nachtfeuchte Lichtplan plus drei auswertbare Nächte in zehn Tagen. Empfehlungen ab
  Autonomiestufe 2; Gerätewirkung benötigt Aktionen. Keine Erkennung wurde geändert.
- Audit erklärt seinen tatsächlichen Umfang: Geräteaktionen, keine Rohmessungen.
  Leerzustand verweist auf Klimaverlauf und Timeline; Wirkungs-Hinweis nur bei Einträgen.
- Zielbereiche: Phasenauswahl plus ein direkt editierbares Formular. Keine verteilten
  Bearbeiten-Buttons. Aktuelle Phase als Vorgabe, Entwurfsschutz beim Phasenwechsel,
  Speichern/Abbrechen, klare Einheiten auch bei Nachtwerten, konsistente Eingaben.
- Typecheck, Lint, Formatierung, sieben Regressionstests und Produktionsbuild geprüft.
  Browser-QA: vorheriger Chat → Camera → Bildanalyse, exakte Aufnahme; Editor bei
  1280/320px, Phasenwechsel, Save, Validierungsfokus, Abbrechen. Testwert in isolierter
  Simulation wiederhergestellt. Keine kostenpflichtige KI-Abfrage ausgelöst.
- Weiterarbeit im bestehenden lokalen Repo, Push nur UX-Branch, Live-Update über
  `scripts/update.sh` im bestehenden Server-Checkout. main unverändert.

## 2026-09-04 — UX-014: Zusammenhängende Detailnavigation und eindeutige Bildanalyse

Kontextabhängige Rückwege und Seitenpfade verbinden Companion und Detailseiten.
Camera zeigt nur die Analyse der aktuellen Bild-ID, mit Aufnahme-/Analysezeit und
gezieltem manuellem Aufruf. Zielbereiche erhalten ein konsistentes responsives Formular
mit Validierung und zuverlässiger Speicherrückmeldung. Backend unverändert.
Typecheck, Lint, Formatierung, sechs Regressionstests und Build grün; Browserprüfung
inklusive 320px und verschachtelter Rückwege. Details: `GROW-COMPANION-QA.md`.
Deployment: bestehender Live-Checkout auf UX-Branch, Push und `scripts/update.sh`;
main bleibt unberührt.

## 2026-09-04 — UX-012: Grow Companion stabilisiert

Frontend-Typecheck, Lint und Build repariert; mobile Navigation, Übersetzungen,
Onboarding und Bereichslinks korrigiert. Sieben UX-Bereiche gegen separaten
Docker-Simulationsstack geprüft. Details: `GROW-COMPANION-QA.md`.

# Changelog

## 2026-09-03 — WP-149: was nie eine Uebersetzung hatte

### Fuer Benutzer
- **Die Reiter innerhalb der Seiten sind jetzt uebersetzt.** „Galerie", „Assistent",
  „Regeln", „Offen", „Zwei Tage" — sie standen in einer englischen Sitzung deutsch da,
  obwohl sie die Navigation *innerhalb* einer Seite sind. Dazu die Vorleser-Beschriftungen
  der Reiterleisten.
- **Ebenfalls neu uebersetzt:** das komplette Kostenformular, das Notizformular im
  Grow-Verlauf, die Bildauswahl (Tagesbilder, Vergleichstag) und die Karte „Betriebsart"
  aus WP-147.
- **Zehn Stellen liefen gar nicht durch die Uebersetzung** und tun es jetzt — darunter das
  leere Diagramm und vier Absaetze in den Einstellungen, bei denen nur die Haelfte des
  Satzes verpackt war.
- **Weiterhin deutsch:** die sechs Geraete-Seiten (KI-Regelbetrieb, Automation, Kosten,
  Erfahrung, Geraete, Firmware). Die sind nie uebersetzt worden — notiert als WP-150.

### Fuer Entwickler
- `scripts/i18n_check.py` kennt jetzt drei Befunde. Neu: **„nicht angeschlossen"** —
  deutscher JSX-Text ohne `<T>`/`t()`, der nie uebersetzt werden kann. Genau die Sorte,
  die in WP-148 von Hand gefunden wurde.
- `braucht_uebersetzung()` sortiert aus, was in jeder Sprache gleich lautet (Zahlen,
  Uhrzeiten, Bezeichner, Abkuerzungen, Eigennamen); Einzelfaelle stehen in
  `OHNE_UEBERSETZUNG_NOETIG`. Aus 92 gemeldeten Luecken wurden 67 echte — und die sind
  jetzt zu.
- 449 Woerterbucheintraege, keine Waise, keine Luecke, keine Dublette.

## 2026-09-03 — WP-148: das Woerterbuch zeigte 78-mal ins Leere

### Fuer Benutzer
- **In einer englischen Sitzung stand jeder fuenfte uebersetzte Text wieder deutsch da.**
  Grund: bei der Textueberarbeitung wurden die deutschen Saetze neu formuliert, und der
  deutsche Text *ist* der Uebersetzungsschluessel — die englischen Werte hingen danach an
  Saetzen, die es nicht mehr gab. 64 Uebersetzungen sind jetzt wieder angeschlossen und neu
  formuliert (im gleichen „du"-Ton wie das deutsche Original), 15 abgeschaffte Stellen
  geloescht.
- **Drei Texte im Passwort-Formular** liefen gar nicht mehr durch die Uebersetzung und tun
  es wieder.
- **Was weiterhin deutsch bleibt:** 92 Stellen hatten nie eine Uebersetzung — vor allem
  Reiterbeschriftungen und das Kostenformular. Das ist als WP-149 notiert.

### Fuer Entwickler
- Neu: `scripts/i18n_check.py` — prueft `frontend/lib/i18n.tsx` gegen die Texte im Code und
  meldet **Waisen** (Uebersetzung ohne Text) und **Luecken** (Text ohne Uebersetzung).
  Reines Python, kein Node, kein Docker.
- In `scripts/check.sh frontend` als letzter Schritt verdrahtet (`--strict`), und damit der
  einzige Pruefschritt, der auf dem Host laeuft. Fehlt dort Python, wird er uebersprungen.

## 2026-09-03 — „Einstellungen" statt „Einrichtung", neues Zeichen fuer KI

### Fuer Benutzer
- **Der Menuepunkt „Einrichtung" heisst jetzt „Einstellungen"** (englisch „Settings").
  Eingerichtet wird eine Anlage einmal; geaendert werden ihre Einstellungen dauernd — und
  genau dafuer geht man auf diese Seite. Adresse (`/setup`), Reiter und Inhalte sind
  unveraendert. Alle Hinweistexte, die auf die Seite verweisen, nennen den neuen Namen,
  ebenso das Benutzerhandbuch.
- **Der Menuepunkt „KI" hat ein neues Zeichen:** den vierzackigen Funken statt der
  Sprechblase. Unter „KI" liegt nicht nur der Chat, sondern auch die Bildanalyse — davon
  sagte eine Sprechblase nichts.

### Fuer Entwickler
- `Icons.tsx`: `chat` entfaellt, `sparkle` kommt (dieselbe Strichstaerke, 24x24-Raster).
- Der deutsche Text ist der i18n-Schluessel — die geaenderten Schluessel und ihre englischen
  Werte in `lib/i18n.tsx` sind mitgezogen (`Settings`, `Settings → Safety`,
  `Settings sections`).
- Auch drei Meldungen des Backends (`automation/ai_mode.py`, `api/v1/grows.py`) verweisen
  auf den Menuepunkt und sind angepasst; `tests/test_experiment.py` prueft den neuen Namen.

## 2026-09-03 — WP-147: Betriebsart — beobachten, oder beobachten und steuern?

### Fuer Benutzer
- **Neu unter Einrichtung → System: die Betriebsart.** Du entscheidest jetzt selbst, ob
  diese Anlage schaltbare Geraete betreibt. Vorgabe ist **nur beobachten** — messen,
  auswerten, warnen, nichts anfassen.
- **Bei „nur beobachten" verschwindet alles Geraetespezifische:** die Menuepunkte
  KI-Regelbetrieb, Automation, Kosten und Erfahrung, der Reiter „Geraete" auf Dashboard und
  in der Einrichtung, das Anlegen schaltbarer Geraete, die erlaubten Bereiche je Geraet und
  die Automatikstufe. **Ganz weg statt durchgestrichen** — bisher standen vier Punkte
  dauerhaft durchgestrichen am Rand, fuer jeden, ohne dass man daran etwas aendern konnte.
- **Was bleibt:** Sensoren, Kameras, Phasen, Zielbereiche, Lichtplan, Alarme, Bilder,
  KI-Assistent, Ueberwachung, Verlauf, Vergleich, Export — und ausdruecklich die
  **Sicherheitsgrenzen**: die warnen auch ohne ein einziges schaltbares Geraet.
- **Wer Geraete anschliesst, schaltet die Steuerung ein** und bekommt alles zurueck.
- **Beim Zurueckstellen hoert jede Automation auf zu handeln** — jeder Grow geht auf
  Automatikstufe 0, und die Anlage sagt dir, wie viele das betraf. Angelegte Geraete
  bleiben mitsamt ihrem Verlauf erhalten.

### Fuer Entwickler
- Neue Einstellung `geraetesteuerung` (anlagenweit, `app_setting`, Vorgabe `false`), neuer
  Endpunkt `GET/PUT /api/v1/settings/betriebsart`.
- `useGeraetesteuerung()` in `lib/hooks.ts` beantwortet die Frage an einer Stelle; die
  hartcodierte Liste `GESPERRT` in `components/Chrome.tsx` ist entfallen.
- `tests/test_api_betriebsart.py`: fuenf Tests, darunter „Abschalten stoppt jede
  Automation" und „Abschalten behaelt die Geraete".

## 2026-09-03 — WP-146: Der Lichtplan sagt jetzt, wofuer man ihn braucht

### Fuer Benutzer
- **Der Lichtplan erklaert sich neu.** Bisher stand dort nur, dass man eine
  Automationsregel braucht, damit eine Lampe dem Plan folgt — also ausgerechnet der eine
  Zweck, den diese Anwendung nicht verfolgt. Jetzt steht vor den Feldern, was er wirklich
  tut: **Er schaltet nichts.** Er sagt der Anlage, wann bei dir Tag und wann Nacht ist.
  Daran haengen die Nacht-Zielbereiche, die erwartete Nachtfeuchte auf dem Dashboard und
  die getrennte Auswertung von hell und dunkel im Grow-Bericht.
- **Die Karte sagt dir, ob es bei dir etwas bewirkt:** hat die laufende Phase eigene
  Nachtwerte, stehen sie da; hat sie keine, steht da, dass die Tageswerte rund um die Uhr
  geprueft werden.
- **Neu angelegte Grows bekommen Nacht-Zielbereiche.** Bisher brachte das Haekchen „Phasen
  anlegen" nur Tageswerte mit, waehrend die mitgelieferten Vorlagen laengst Nachtwerte
  fuehrten — fuer solche Grows war der Lichtplan bei den Zielbereichen folgenlos.
  Bestehende Grows aendert das nicht.

### Fuer Entwickler
- `app/setup/page.tsx`: `PHASE_TEMPLATE` fuehrt `temperature_night` (Werte aus
  `photoperiod-soil-standard.yaml`); `LightScheduleForm` erklaert den Zweck vor den
  Feldern und meldet, ob die Phase `_night`-Baender hat.
- **Offen (WP-146c):** Nachtbaender lassen sich in der Oberflaeche weiterhin nicht
  anlegen — „Messgroesse hinzufuegen" zeigt nur Groessen mit Sensortyp.

## 2026-09-03 — WP-144: Das Dashboard sagt oben, ob gerade alles stimmt

### Fuer Benutzer
- **Neu ganz oben auf dem Dashboard: ein Zustandsband.** Es beantwortet in einem Satz, ob
  die Messwerte im Zielbereich der laufenden Phase liegen — ohne dass man einen Reiter
  waehlen oder Werte selbst zusammenrechnen muss. Gedacht fuer den kurzen Blick zwischendurch.
- **Es ist ruhig, solange alles stimmt**, und bekommt Farbe und Flaeche, wenn nicht:
  gelb, sobald eine Messgroesse ausserhalb ihres Zielbereichs liegt (mit Namen), rot bei
  einer verletzten Sicherheitsgrenze. Von dort fuehrt ein Klick zur Ueberwachung
  bzw. zu den Alarmen.
- **Ist der Zustand nicht abrufbar, steht das da** — statt eines „wird geprueft", das nie
  aufhoert.
- Der bisherige eigene Kasten „Sicherheitsgrenze: …" ist im Band aufgegangen: **ein** Ort
  fuer den Zustand statt zwei uebereinander.
- Der zusammenfassende Satz ist jetzt ein ganzer Satz statt einer Zaehlnotiz — aus
  „3 ausserhalb des Zielbereichs: …" wird „Temperatur und Luftfeuchte liegen ausserhalb
  des Zielbereichs."

### Fuer Entwickler
- `app/page.tsx`: neue Komponente `Zustandsband` zwischen Kopfzeile und Reitern, gespeist
  aus `GET /monitoring/{grow}` (30 s). Das Urteil wird **geholt, nicht zweitgerechnet** —
  es entsteht seit WP-089 an genau einer Stelle.
- `api/v1/monitoring.py`: `summary` neu formuliert (ganzer Satz, Anrede des Produkts).
  `overall` unveraendert.
- `tests/test_api_monitoring.py`: neuer Test haelt die **Form** des Satzes fest (ganzer
  Satz, keine Bezeichner, keine Paragrafen), nicht den Wortlaut.
- `app/globals.css`: `.zustandsband` mit vier Stufen, gleiche Hoehe in allen — kein
  Layoutsprung, wenn das Urteil eintrifft.

## 2026-09-03 — WP-128: Karten der Einrichtung sind standardmaessig zugeklappt

### Fuer Benutzer
- **Einrichtung und Kosten:** alle bisher immer offenen Karten (Grow anlegen,
  Sicherheitsgrenzen, Erlaubte Bereiche je Geraet, Benutzer, Alarm-Zustellung,
  Autonomie-Level, Phase, Lichtplan, Experiment, KI-Anbieter, Passwort aendern, Kosten
  erfassen) sind jetzt einklappbar und starten zugeklappt. Ein Klick auf den Titel oeffnet
  sie; Speichern klappt sie wieder zu.
- **Zwei Ausnahmen bleiben nach dem Speichern offen:** eine neu angelegte Alarm-Zustellung
  (damit „Probemeldung" gleich greifbar ist) und das Passwortformular nach einem Wechsel
  (damit „Zur Anmeldung" sichtbar bleibt).
- Der allererste Grow einer neuen Anlage steht weiterhin offen da — vor ihm gibt es
  nichts anderes zu tun.

### Fuer Entwickler
- `components/Form.tsx`: neue Komponente `Karte` (eigene Klappe, `startOffen`-Vorgabe
  `false`) reicht ihre Klappe ueber `KlappeContext` an jedes `useSubmit` im Inneren.
  `useSubmit`s dritter Parameter ist jetzt `Klappe | null | undefined`: weggelassen nimmt
  den Kontext, eine explizite `Klappe` ueberschreibt ihn (Detailpanels je Eintrag), `null`
  schaltet das Schliessen ausdruecklich ab.
- `app/globals.css`: `.karte-kopf`, `.karte-pfeil`, `.karte-inhalt` fuer den klickbaren
  Kartenkopf.

## 2026-09-03 — WP-143: sechs gemeldete Ecken der Oberflaeche

### Fuer Benutzer
- **Dashboard:** „Analyse" steht ganz rechts, direkt neben „Klima" und „Geraete";
  „Hinweise" steht vorne.
- **Analyse:** der gesperrte Reiter „Protokoll" ist entfernt. Die Seite `/audit` bleibt
  erreichbar.
- **Grow anlegen:** die Zahl der Pflanzen steht auf 1 statt auf 4.
- **Bilder:** wer mit der Maus ueber eine Aufnahme faehrt, sieht Datum und Uhrzeit der
  Aufnahme eingeblendet — auch bei Tastaturfokus.
- **Einrichtung auf Englisch:** Feldbeschriftungen, Hinweise, Auswahllisten und die
  erlaeuternden Absaetze sprechen jetzt Englisch, wenn die Oberflaeche auf Englisch steht.
- **Bearbeiten ist eindeutig:** ein offenes Formular hat genau zwei Ausgaenge —
  „Speichern" uebernimmt und schliesst, „Abbrechen" verwirft und schliesst. Der dritte
  Knopf („Schliessen" oben, der die Eingaben ohne Rueckfrage wegwarf) ist weg.

### Fuer Entwickler
- `components/Form.tsx`: `Field`, `TextInput`, `Select` und `Checkbox` uebersetzen ihre
  Beschriftungen selbst. Neue Karten brauchen dafuer nichts zu tun.
- Neu: `BearbeitenKnopf` und `EditAktionen` als gemeinsame Bauteile der Bearbeiten-Fuehrung.
- Rund 180 neue Eintraege im Woerterbuch (`lib/i18n.tsx`).


## 2026-09-03 — WP-142: eine Datenbank-Engine je Testlauf

### Fuer Entwickler
- **Die Testreihe baut ihre Engine einmal**, nicht einmal je Test — und die App bekommt
  dieselbe mitgereicht. `Database`, `build_context` und `create_app` nehmen dafuer eine
  fertige Engine entgegen; im Betrieb aendert sich nichts.
- Hintergrund: der Testlauf wurde mehrfach vom OOM-Killer beendet (~2,3 GB auf einer
  Maschine mit 3,8 GB ohne Swap). Der Speicher wuchs mit der Zahl der aufgebauten Engines.
- **Noch nicht gemessen:** Gesamtlaufzeit und Speicherverlauf eines vollstaendigen
  `scripts/check.sh`. Geprueft sind bisher ruff, mypy und die zwei datenbanklastigsten
  API-Testdateien.


## 2026-09-03 — WP-141: das Qualitaetsgate aufgeraeumt

### Fuer Entwickler
- **`scripts/check.sh fast`** — alles ausser dem Testlauf, ohne Datenbank, rund drei
  Minuten. Dazu echte Teilbereiche: `lint`, `types`, `test`, `frontend`, `firmware`.
  Bisher galt der Schalter nur fuer die Backend-Schritte, und `check.sh lint` fuhr die
  Oberflaechen- und Firmware-Pruefungen trotzdem mit.
- **Der Testlauf laeuft parallel** (`pytest-xdist`, Vorgabe zwei Prozesse, steuerbar ueber
  `CHECK_JOBS`). Jede Testreihe baut sich ihre eigene Datenbank `motherplant_test_gw<N>`.
- **Zwei gleichzeitige Laeufe werden abgewiesen.** Ohne diese Sperre baut der zweite die
  Testdatenbank neu auf, waehrend der erste darin arbeitet — die Fehler sehen dann aus wie
  Fehler im Code.
- **Die Ausgabe erscheint laufend** statt am Stueck (`PYTHONUNBUFFERED`), der Lauf nennt
  die zwanzig langsamsten Tests und seine Gesamtdauer, und er laeuft mit `nice`, damit er
  die Produktivinstanz auf derselben Maschine nicht ausbremst.
- **Klarere Fehlermeldung**, wenn nur die Berechtigung auf den Docker-Socket fehlt — das
  war bisher als „Docker laeuft nicht" gemeldet.
- Entfernt: zwei tote Zweige aus der Zeit vor WP-017/WP-027 und das nie benutzte
  `pytest-cov`.


## 2026-09-03 — WP-139, WP-140: der Assistent als Gespraech, Zielbereiche editierbar

### Geaendert
- **Der Assistent ist ein Chat.** Fragen und Antworten bleiben untereinander stehen,
  **Enter schickt ab**, Umschalt+Enter macht eine neue Zeile. Der bisherige Verlauf geht
  an das Sprachmodell mit — eine Rueckfrage wie „und warum?" bezieht sich damit auf das
  zuletzt Besprochene. Ohne Sprachmodell antwortet die Anlage weiter aus ihren Daten; der
  Zusammenhang wird dort nicht ausgewertet, und die Antwort sagt das.
- **Der Verlauf wird nicht gespeichert.** Er lebt in der geoeffneten Seite; ein Wechsel des
  Grows oder das Verlassen der Seite beginnt ein neues Gespraech.
- **Unter jeder Antwort steht, woher sie kommt** — „aus Ihren Daten gebaut" oder der Name
  des Modells.

### Hinzugefuegt
- **Zielbereiche der Phasen sind in der Oberflaeche aenderbar** — Einrichtung → Grow →
  „Zielbereiche". Je Phase min, Ziel und max pro Groesse sowie die geplanten Tage; auch fuer
  die laufende Phase, die Aenderung gilt sofort. Vorher ging das nur ueber die API oder eine
  Vorlagendatei im Repository.
- Eine Groesse laesst sich hinzufuegen (nur aus den bekannten Sensortypen) und wieder
  entfernen: bleiben alle drei Felder leer, faellt sie aus den Zielbereichen. **Ein leeres
  Feld wird nicht als 0 gespeichert.**

### Wichtig zu wissen
- **Die Phasen eines Grows sind Kopien der Vorlage.** Eine Aenderung hier laesst die Vorlage
  unberuehrt — und eine geaenderte Vorlage erreicht einen laufenden Grow nicht.
- **Widerspruechliche Zielbereiche werden abgewiesen** (`min 60 / max 50`, oder ein Ziel
  ausserhalb seiner eigenen Grenzen). Sie waeren kein Zielbereich, sondern ein Alarm, der
  sofort steht und nie wieder weggeht.


## 2026-09-03 — WP-124, WP-125: oeffentlich erreichbar, und ein Passwortwechsel, der wirkte

### Sicherheit
- **`POST /auth/password` hat das Passwort nie geaendert.** Die Anlage antwortete „geaendert",
  beendete alle Sitzungen — und das alte Passwort galt weiter. Zu bemerken war das kaum: wer
  sich danach anmeldet, benutzt ja das Passwort, das er kennt. **Wer sein Passwort in der
  Annahme gewechselt hat, jemanden auszusperren, sollte es jetzt erneut tun.**
- **Die Oberflaeche ist unter `https://` erreichbar**, mit einem oeffentlich vertrauten
  Zertifikat: `sudo bash scripts/tls.sh <domain> <e-mail>`. `http://` leitet dorthin um, das
  Sitzungscookie geht nur noch verschluesselt hinaus, und das Zertifikat erneuert sich selbst.
- **Datenbank, Broker und API sind nicht mehr aus dem Netz erreichbar.** Sie hingen an
  `0.0.0.0` — auf einem Heimnetz-Rechner folgenlos, auf einem Server mit oeffentlicher
  Adresse nicht. Jetzt `127.0.0.1`, einstellbar ueber `BIND_ADDRESS`.
- **Das Einrichten legt einen Zugang mit eigenem Zufallspasswort an** und nennt ihn einmal.
  Vorher wurde Owner, wer die Adresse als Erster aufrief.

### Hinzugefuegt
- **`scripts/update.sh`** bringt eine laufende Anlage auf den Stand des Repositories:
  sichern, holen, bauen, neu starten, warten. **Und es nennt die Einstellungen, die seit
  der Installation dazugekommen sind** — eine bestehende `.env` erfaehrt davon sonst nie
  und laeuft stillschweigend mit den eingebauten Vorgaben. `--check` zeigt alles, ohne
  etwas zu aendern.
- **Passwort jederzeit aendern** — Einrichtung → System. Der Weg dorthin fehlte bisher ganz.
- Beim ersten Anmelden mit dem Passwort aus der Installation verlangt die Anlage ein eigenes;
  bis dahin beantwortet sie nichts anderes.

### Hinzugefuegt
- **Analyse → Datenfluss: sehen, dass die Knoten wirklich senden.** Je Knoten, wie lange
  der letzte Messwert her ist, wie viele in 24 Stunden kamen und welche Sensoren beteiligt
  waren — als Balkenreihe, in der eine Sendepause als Luecke sichtbar wird. Ein Knoten, der
  sich meldet, aber keine Werte schickt, wird ausdruecklich benannt: das deutet auf die
  Sensoren, nicht auf das Netz.

### Hinzugefuegt (Fortsetzung)
- **Englisch.** Unten in der Seitenleiste laesst sich zwischen Deutsch und Englisch
  umschalten; die Wahl bleibt in diesem Browser gemerkt. Uebersetzt sind bisher der Rahmen
  der Anwendung, die Anmeldung und der Passwortwechsel — die Seiteninhalte folgen. Was noch
  nicht uebersetzt ist, bleibt deutsch und funktioniert.

### Geaendert
- **Timeline steht in der Navigation weiter unten**, bei Analyse und Vergleich. Sie ist ein
  Rueckblick und stand bisher zwischen den Momentaufnahmen.
- **Die KI-Einrichtung ist in zwei Blöcke getrennt** — einen für den Assistenten, einen
  für die Bildauswertung. Jeder zeigt nur die Felder, die zu seiner Wahl gehören. Und die
  Freigabe „Bilder an diesen Anbieter senden" erscheint nur noch, wenn Bilder tatsächlich
  das Haus verlassen würden — vorher kam sie auch, wenn nur der Text in der Wolke lief.
- **„Protokoll" ist ausgegraut.** Es haelt geschaltete Aenderungen fest — ohne eigene
  schaltbare Geraete gibt es nichts festzuhalten, und die Seite blieb leer.
- **„Erfahrung" steht jetzt bei den ausgegrauten Menuepunkten.** Die Seite wertet aus, wie
  sich geschaltete Geraete auf das Klima ausgewirkt haben — ohne solche Geraete bleibt sie
  leer. Erreichbar bleibt sie.
- **`scripts/update.sh` braucht kein sudo**, wenn man in der Gruppe `docker` ist. Das ist
  auch der bessere Weg: als root angelegte Dateien im Arbeitsverzeichnis sperren einen aus
  dem eigenen Checkout aus.

### Behoben
- **Der Testlauf legte Knoten in der echten Datenbank an.** Die MQTT-Tests sprachen mit dem
  echten Broker unter demselben Topic-Praefix wie die laufende Anlage — `node-it` und
  `node-neu` stammen daher. Sie haben jetzt einen eigenen Raum.
- **„Nicht zugestellt" sagt jetzt, warum.** Der Grund stand seit jeher in der Datenbank,
  die Alert-Liste warf ihn weg.
- **Die Tagesnummer sprang um zwei Uhr morgens statt um Mitternacht.** Ein Ereignis um
  00:02 trug noch die Nummer des Vortags — im Verlauf, an den Timelapse-Bildern und an der
  Tagesanzeige des Grows.
- Ein Grow, der nach Mitternacht angelegt wurde, bekam den Vortag als Startdatum.
- **Unter der oeffentlichen Adresse fragte die Anlage nicht nach dem Passwort.** Die Seite
  baute sich vollstaendig auf und reagierte auf nichts — die Oberflaeche laedt ihre eigenen
  Dateien nur von Adressen, die sie kennt, und die neue kannte sie nicht.
- **Die Sicherung scheiterte ausgerechnet waehrend eines Updates.** Sie stieg in den
  laufenden Dienst ein, statt sich einen eigenen zu starten — und der war in dem Moment,
  auf den es ankam, gerade der wackligste Teil der Anlage.
- **Die Anlage sicherte sich nicht.** Auf einer Installation mit `BACKEND_TARGET=prod`
  scheiterte jede automatische Sicherung an fehlenden Schreibrechten — und die
  Zustandsanzeige meldete trotzdem „in Ordnung", weil sie nur das Alter der letzten
  Sicherung misst. Neue Installationen sind ab sofort richtig eingerichtet, bestehende
  repariert `scripts/update.sh` beim Lauf.
- **Der Broker startete nach einer Installation nach Anleitung nie.** Ein doppelter
  Eintrag in seiner Konfiguration liess ihn in einer Absturzschleife enden — sichtbar nur
  daran, dass keine Messwerte ankamen.
- Das Installationsskript funktioniert jetzt auch auf Ubuntu (Dockers Paketquelle war fest
  auf Debian verdrahtet).
- `.env.example` nannte `MQTT_TLS=1`; der Wert ist eine Portnummer. Wer der Vorlage folgte,
  schickte den Hub auf Port 1.

### Fuer Entwickler
- `scripts/check.sh` haengt nicht mehr an der `.env` des Betreibers. Auf einer abgesicherten
  Anlage fielen 443 Tests durch, an Code, den niemand angefasst hatte.
- Der Testlauf scheiterte auf frisch installierten Umgebungen schon beim Einsammeln
  (`anyio`-Deprecation ueber `fastapi.testclient`).

## 2026-09-03 — WP-122, WP-123: Zeitzone und eine .env, die nie gelesen wurde

### Behoben
- **Die `.env` im Projektordner wurde von Docker Compose gar nicht gelesen.** Es galten
  stumm die eingebauten Vorgaben. Für eine frische Installation hiess das:
  Standard-Datenbankpasswort, keine Anmeldepflicht, keine Node-Tokens — obwohl das
  Installationsskript zufällige Passwörter erzeugt und beides einschaltet.
- Die Anlage warnt beim Start, wenn sie in UTC rechnet, der Rechner aber in einer anderen
  Zeitzone steht. Nachtruhe, Referenzstunde und Lichtplan gelten sonst versetzt — und es
  sieht aus wie ein Fehler der Kamera.

## 2026-09-03 — WP-117: Der Assistent benutzt Ihr Sprachmodell

### Hinzugefügt
- **Der Assistent antwortet mit dem eingestellten Sprachmodell** — welcher Anbieter unter
  Einrichtung → System steht, wird benutzt. Ohne Modell antwortet die Anlage wie bisher
  aus ihren Daten.
- **Sie müssen Ihren Zustand nicht mehr erklären.** Phase, Tag, alle Messwerte mit ihren
  Zielbereichen, Kennzahlen, offene Alarme und die letzten Ereignisse gehen automatisch
  mit der Frage mit.
- Unter jeder Antwort steht, **woher sie kommt** — aus Ihren Daten zusammengestellt oder
  von einem Modell beantwortet.

### Behoben
- Die Vorgabe für Gemini (`gemini-2.5-flash`) antwortete neuen Konten mit 404: „no longer
  available to new users". Auf `gemini-3.5-flash` gesetzt, gegen die echte API geprüft.
- Die Zeitzone der Anlage stand auf UTC. „Nachtruhe 08:00–16:00" wurde damit als
  10:00–18:00 Ortszeit ausgewertet — Aufnahmen kamen zur scheinbar falschen Zeit.

## 2026-09-03 — WP-118 bis WP-121

### Hinzugefügt
- **KI-Anbieter lassen sich in der Oberfläche einstellen** (Einrichtung → System). Bisher
  ging das nur über die `.env` und einen Neustart — für einen Kunden ohne Serverzugang gar
  nicht. Änderungen wirken sofort. Schlüssel gehen nach dem Speichern nie wieder heraus,
  und die Freigabe, Bilder an einen Cloud-Anbieter zu senden, ist ein eigener Schalter.

### Geändert
- **Formulare schliessen sich nach dem Speichern** — überall, nicht nur bei der Kamera.
  Ein Bereich, der offen bleibt, sieht aus wie einer, bei dem nichts passiert ist.
- **Die Oberfläche ist auf dem Handy brauchbar.** Kein waagerechtes Scrollen der Seite
  mehr, einspaltige Formulare, daumengerechte Schaltflächen.

### Entfernt
- **Die Kurzfrist-Prognose (15/30/60 Minuten) ist raus.** Sie war an echter Hardware
  messbar schlechter als die Faustregel „es bleibt, wie es ist" — in einem geschlossenen
  Zelt ändert sich das Klima zu langsam, als dass ein Trend etwas beitragen könnte.
  Entfernt wurden Rechenmodul, Endpunkt, Tabelle, Dashboard-Karte und das gestrichelte
  Band im Verlauf.
- **Die erwartete Nachtfeuchte bleibt** und hat jetzt eine eigene Karte („Nach dem
  Lichtaus"). Sie rechnet nicht aus dem jüngsten Verlauf, sondern aus der Vorgeschichte
  derselben Tageszeit — der Feuchtesprung nach Lichtaus steht in keiner aktuellen Kurve.

### Behoben
- **Die Bildauswertung meldete „Internal Server Error", obwohl sie funktioniert hatte.**
  Das Modell braucht etwa 36 Sekunden, der Proxy brach vorher ab — die Aussage stand
  bereits in der Datenbank. Die Ansicht wartet jetzt, statt einen Fehler zu behaupten.
- Der **Sensor-Timeout** ist mit fünf Minuten vorbelegt. Leer bedeutete: keine
  Ausfallwarnung — und ein stiller Sensor sieht auf dem Dashboard aus wie ein stabiles
  Klima.

## 2026-09-03 — WP-116: KI-Bereich

### Geändert
- **Assistent und Bildanalyse liegen jetzt zusammen** unter dem neuen Menüpunkt **KI**.
  Dashboard und Timeline zeigen, was gerade ist; wer auswerten oder nachfragen will,
  geht hierher.
- **Bild, Knopf und Ergebnis an einer Stelle.** Vorher sass „Auswerten" in der Galerie
  und die Aussage stand auf einem anderen Reiter — man musste wissen, dass man dorthin
  wechseln muss.
- **Galerie, Zeitraffer und Zwei-Tage-Vergleich bleiben unter „Bilder".** Umgezogen ist
  allein die Analyse; die Galerie nennt am Fuss den Weg dorthin.
- Der gesperrte Eintrag **„AI-Modus" heisst jetzt „KI-Regelbetrieb"** — er ist der
  Betrieb, in dem die KI selbst schaltet, und das ist etwas anderes als der neue Bereich
  direkt darüber.
- `/assistant` leitet auf `/ki` um.

## 2026-09-02 — WP-115: Kamerabild einstellbar

### Hinzugefügt
- **Bildeinstellungen je Kamera** — Belichtung, Verstärkung, Fokus, Weissabgleich und
  was das Gerät sonst meldet. Die Regler kommen aus der Kamera; eine feste Liste wäre
  auf genau einem Modell richtig.
- **„Automatisch einmessen"** probiert mehrere Belichtungen durch, misst jede und
  schlägt die beste vor. Wer vom Growing keine Ahnung hat, weiss auch nicht, wie ein
  richtig belichtetes Blatt aussieht.
- **Probebild mit Sofortwirkung** — Regler schieben, Bild ansehen. Es wird nicht
  abgelegt: zwanzig Fehlversuche im Timelapse will niemand sehen.
- **Getrennte Einstellungen für Tag und Nacht**, gesteuert vom vorhandenen Nachtfenster.
- Die Anlage kann jetzt selbst messen, ob ein Bild überbelichtet oder unscharf ist —
  bisher konnte das nur das Sprachmodell, und das ist der teuerste denkbare Weg dorthin.

### Behoben
- **Die Bilder aus dem Zelt waren überbelichtet und unscharf.** Ursache waren zwei
  eingeschaltete Automatiken: die Belichtungsautomatik mittelt über die dunkle Zeltfolie
  und brennt die Blätter aus, der Autofokus findet auf bewegtem Blattwerk keinen Anker.
  Der Treiber setzte bisher überhaupt keine Bildeinstellung.

## 2026-09-03 — WP-114 Nachtrag: VPD blieb im Verlauf unsichtbar

### Behoben
- **„Ganzer Grow" zeigte genau einen VPD-Punkt** — und aus einem Punkt wird keine Linie.
  Der Kennzahlen-Endpunkt rechnete sein Zeitfenster selbst und nahm ein Jahr an, statt
  den Grow nach seinem Startdatum zu fragen. Beide Endpunkte benutzen jetzt dieselbe
  Rechnung, damit die Kurven im Diagramm dasselbe Raster haben.
- In der 30-Tage-Ansicht fehlten nach dem Nachrechnen Punkte an den Rändern: das
  Auffrischen deckte angeschnittene Stundenbuckets nicht ab.

## 2026-09-02 — WP-114: VPD im Verlauf

### Hinzugefügt
- **VPD, Taupunkt und absolute Feuchte werden berechnet und gespeichert** — beim
  Eintreffen der Messwerte, mit deren Zeitstempel. Vorher rief die Berechnung niemand
  auf: die Tabelle war leer, obwohl Temperatur und Feuchte lückenlos hereinkamen.
- Drei Verdichtungsstufen für abgeleitete Kennzahlen (Migration 0031). Eine
  30-Tage-Ansicht liest damit 720 Zeilen statt eine Viertelmillion.

### Behoben
- **Der Verlauf fragte abgeleitete Grössen an der falschen Stelle ab** und konnte sie
  deshalb nie finden. Sie gehen jetzt an ihren eigenen Endpunkt.
- Wer den Verlauf einer Kennzahl abruft, ohne eine Zone zu nennen, bekommt die Zone, in
  der es Werte gibt — und die Antwort sagt, welche es war. Der frühere Vorgabewert traf
  nur grow-weite Kennzahlen und damit nie einen VPD.
- **Eine Grösse ohne Werte verschwand still aus dem Diagramm.** Sie wird jetzt benannt.
  Dieses Verschlucken ist der Grund, warum die drei Fehler darüber unentdeckt blieben.
- Nachgerechnete Kennzahlen blieben in Ansichten ab 24 Stunden unsichtbar: sie fallen in
  einen bereits verdichteten Bereich, den die Datenbank nicht von selbst neu rechnet.
  Das Nachrechnen frischt die Verdichtung jetzt mit auf.

## 2026-09-02 — WP-113: Überwachungstests hingen an der Uhrzeit

### Behoben
- Drei Tests in `tests/test_api_monitoring.py` waren tagsüber grün und nach 20 Uhr rot.
  Sie prüften 24 °C gegen den Zielbereich, ohne den Lichtzustand festzulegen — und nachts
  gilt ein anderes Band (19–23 statt 22–27). Sie setzen jetzt einen PPFD-Messwert, der
  den Lichtplan schlägt, und sagen damit ausdrücklich, dass sie den Tagfall meinen.

## 2026-09-02 — WP-112: Zustellkanäle lassen sich bearbeiten

### Behoben
- Ein eingerichteter Kanal liess sich nur ein-/ausschalten oder löschen. Wer die
  Zeitgrenze ändern wollte, musste ihn samt Bot-Token neu anlegen. Der Knopf
  **„bearbeiten"** fehlte schlicht — das Backend konnte es längst.
- Leere Felder ändern beim Bearbeiten nichts. Wichtig für Bot-Token und Webhook-URL: die
  kommen vom Server nie zurück, und ein leeres Feld darf sie nicht löschen.

## 2026-09-02 — WP-111: Telegram als Alarmkanal, Kanalformular aus dem Plugin

### Hinzugefügt
- **Telegram** als Zustellkanal — Bot-Token und Chat-ID eintragen, fertig. Der Token
  wird nach dem Speichern nicht mehr angezeigt.

### Behoben
- **Die Oberfläche konnte bisher nur Webhooks anlegen.** Das Formular war fest auf
  `webhook` verdrahtet; E-Mail liess sich trotz vorhandenem Treiber (WP-090) gar nicht
  einrichten. Es baut sich jetzt aus dem `config_schema` des jeweiligen Kanals — jeder
  künftige Kanal erscheint ohne Frontend-Änderung.
- Telegram meldet Fehler wie eine unbekannte Chat-ID mit HTTP 200 und `ok: false`. Der
  Kanal prüft das und scheitert lautstark, statt eine Zustellung vorzutäuschen.

### Entfernt
- **Webhook steht nicht mehr zur Auswahl.** Er ist ein Entwicklerwerkzeug, kein
  Kundenkanal. Er blieb so lange stehen, bis eine Telegram-Probemeldung nachweislich
  ankam. Ein bereits eingerichteter Webhook bleibt sichtbar und bearbeitbar — es
  verschwindet nur der Weg, einen neuen anzulegen.

## 2026-09-02 — WP-110: Meldungen für Kunden, Installationsskript

### Geändert
- **Keine API-Pfade, Paragrafen oder Code-Bezeichner mehr in Meldungen an den Benutzer.**
  Statt „Über `PUT /api/v1/safety/{uuid}` setzen" ein Verweis auf *Einrichtung*; statt
  „keine Rolle 'exhaust' besetzt" nun „Kein eingeschaltetes Gerät für Abluft vorhanden".
  Betrifft Dashboard, Automation und die neun Meldungen der AI-Modus-Vorabprüfung.
- Der Assistent steht in der Seitenleiste jetzt weit oben, direkt über Erfahrung.

### Hinzugefügt
- `scripts/install.sh` — setzt AutoFlower auf einem nackten Debian komplett auf:
  Docker, Repository, `.env` mit zufälligen Passwörtern und sicheren Vorgaben,
  Zertifikate, Build, Start, Stammdaten. Öffnet bewusst nichts ins Internet.

## 2026-09-02 — WP-109: Navigation von 17 auf 10 Menuepunkte

### Geändert
- **Automation** und **Kosten** stehen jetzt wie AI-Modus ganz unten, grün
  durchgestrichen, nicht anklickbar — beide brauchen eigene schaltbare Geräte. Adressen
  bleiben erreichbar.
- **Geräte** (das Schaltpanel, `/devices`) ist ein gesperrter Reiter unter Einrichtung —
  dafür kann die geteilte `Tabs`-Komponente jetzt auch nicht anklickbare Reiter
  darstellen. Nicht zu verwechseln mit dem Reiter „Hardware", wo Sensoren und Geräte
  weiter normal angelegt werden.
- **Firmware** ist ein normaler, benutzbarer Reiter unter Einrichtung. `/firmware`
  funktioniert weiterhin direkt.
- **Alerts** und **Protokoll** sind zu **„Analyse"** (`/analyse`) zusammengelegt, zwei
  Reiter derselben Seite mit einem gemeinsamen Grow-Auswähler. `/alerts` und `/audit`
  funktionieren weiterhin direkt.

### Behoben
- `backend/core/registry.py` importierte nach dem Löschen von Optimierung (WP-108) noch
  `ai.optimization` — der Sammelimport aller ORM-Modelle für Alembic. Ohne diese Zeile
  scheiterte jeder Start.

## 2026-09-02 — WP-108: Optimierung gelöscht, AI-Modus aus der Navigation gesperrt

### Entfernt
- **Optimierung** ist vollständig gelöscht — Backend-Modul, Endpunkt, Seite, Tabelle
  (Migration `0030`). Sie griff nur ein, wenn AI-Modus bereits einen Schaltvorschlag
  gemacht hatte; ohne eigene Geräte hatte sie nie etwas zu tun.

### Geändert
- **AI-Modus** steht nicht mehr in der normalen Seitenleiste — er ist ans Ende gerutscht,
  grün durchgestrichen und nicht mehr anklickbar. Grund: ohne eigene Geräte ist er von
  der Überwachung nicht zu unterscheiden. Die Seite bleibt unter `/ai-modus` erreichbar.
- **Erfahrung** steht jetzt bei den übrigen Auswertungen, direkt vor Alerts — nicht mehr
  in einer „KI"-Gruppe mit AI-Modus.

## 2026-09-02 — WP-107: Ausgrau-Sperre entfernt, KI-Menügruppe

### Entfernt
- Die Sperre aus WP-104/106 (Automation, Erfahrung, AI-Modus, Optimierung, Kosten wurden
  ohne eigene Geräte gedämpft und mit einer Begründung versehen) ist komplett zurückgebaut
  — auf Wunsch des Benutzers, nachdem sich zeigte, dass sie mehr Verwirrung stiftete als
  half. Jede Seite zeigt wieder ihren gewöhnlichen leeren Zustand.

### Geändert
- Die Seitenleiste ist neu gruppiert: **AI-Modus, Erfahrung, Optimierung, Assistent**
  stehen jetzt unter der Überschrift „KI" zusammen. `Automation` bleibt bei den übrigen
  Seiten.

## 2026-09-02 — WP-106: Phasen-Vorlagen mit VPD-Zielwerten wieder erreichbar

### Behoben
- **WP-104 hatte zu grob gesperrt.** `/ai-modus` war komplett hinter der
  Aktoren-Sperre verschwunden — auch der Reiter „Phasen-Vorlage", der nur Zielwerte an
  der Phase setzt und keine eigenen Geräte braucht. Jetzt sind nur „Zustand" und
  „Regelsatz" gesperrt; „Phasen-Vorlage" ist immer erreichbar.

## 2026-09-02 — WP-105: Nachtruhe je Kamera

### Hinzugefügt
- **In der Dunkelphase wird nicht mehr aufgenommen**, wenn man es einschaltet: Schalter
  plus „von" und „bis" in Ortszeit, im Kameraformular unter *Einrichtung → Hardware*.
  Eine Kamera ohne Infrarot liefert nachts sonst ein schwarzes Bild — Platz, ein Loch im
  Zeitraffer, ein schlechterer Tagesvergleich.
- Das Fenster darf über Mitternacht gehen (22:00–06:00), und das ist der Normalfall.
  Beginn zählt dazu, Ende nicht.
- Unterdrückt werden Intervallbild **und** Referenzbild. Liegt die Referenzstunde in der
  Nachtruhe, weist der Endpunkt das beim Speichern ab — sonst entstünde nie ein
  Referenzbild und man merkte es erst nach Tagen.
- „Jetzt aufnehmen" bleibt unberührt: manuell heisst manuell.
- Migration `0029_camera_night_window`.

## 2026-09-02 — WP-104: Was ohne eigene Geräte nichts zeigen kann, ist ausgegraut

### Geändert
- **Automation, Erfahrung, AI-Modus, Optimierung und Kosten** sind im Menü gedämpft,
  solange kein eigenes schaltbares Gerät angelegt ist. Ein Klick führt weiterhin auf die
  Seite — dort steht, was fehlt und warum, statt einer leeren Liste.
- Die Bedingung wird gefragt (`GET /devices/status`), nicht eingestellt: die Sperre löst
  sich von selbst, sobald das erste Gerät da ist.

## 2026-09-02 — WP-103: Der Menüpunkt „Lernen" heisst jetzt „Erfahrung"

### Geändert
- Das Etikett versprach mehr, als die Seite tut: dort wird kein Modell trainiert, sondern
  der Median über vergangene, nachgemessene Schaltvorgänge gebildet — mit Stichproben,
  Unsicherheit und Zeitraum. Die Route bleibt `/digital-twin`.
- Handbuch B.8 sagt jetzt ausserdem, dass die Seite **eigene** Aktoren braucht: gelernt
  wird nur aus dem Audit-Log dieser Anlage.

## 2026-09-02 — Review-Zweig verschmolzen (WP-078b, WP-094 bis WP-100)

### Hinzugefügt
- **Ein Fehlerformat für die ganze API** — `HTTPException` und die Eingabeprüfung
  antworten jetzt in derselben Form wie die Fehlerhierarchie (`code`, `message`,
  `details`, `correlation_id`); `detail` bleibt übergangsweise daneben stehen
  ([ADR-0021](adr/0021-ein-fehlerformat.md)).
- **Rollenprüfung an Pfadmustern, Unbekanntes wird verweigert** — ein Pfad ausserhalb von
  `/api/v1`, den die Tabelle nicht kennt, verlangt `owner`
  ([ADR-0022](adr/0022-berechtigungspruefung-an-pfadmustern.md)).
- Der Ingest-Pfad eines Nodes geht nur mit **mitgeschicktem** `X-Node-Token` ohne Sitzung
  durch.
- Passwortprüfung im Thread-Pool, Sitzungs-Hashes nachschlagbar, abgelaufene Sitzungen
  werden aufgeräumt, Fehlversuche gezählt.
- `Decimal` statt `float` für Geldbeträge (Migration `0028`), Index `(grow_id, time)` auf
  `measurement` (Migration `0027`).
- WebSocket-Handshake prüft die Sitzung mit derselben Funktion wie die Middleware.

### Beim Zusammenführen geändert
- Die zwei Migrationen des Zweigs hängen als `0027`/`0028` am Kettenende (ihre Nummern
  waren belegt), seine Berechtigungs-Entscheidung ist **ADR-0022** (nicht 0020), und seine
  Folgepakete heissen **WP-094 bis WP-100** (die Nummern 079–085 waren doppelt vergeben).

## 2026-09-02 — WP-102: Die Markenfarbe ist jetzt das Grün des Logos

### Geändert
- **Kupfer `#cc9166` → Logo-Grün `#57c99c`** in der ganzen Oberfläche: Kartenränder,
  Kategorie-Labels, Verweise, aktiver Menüpunkt, Fokusringe. Der Wert ist aus
  `motherplant-logo.jpeg` gemessen (oberes Helligkeitsviertel seiner Grüntöne), nicht
  geschätzt.
- **Der Canvas ist eine Stufe heller** (`#08080a` → `#101317`, im kühlen Ton des
  Logogrunds). Alle Flächenstufen sind mitgewandert; die Karte bleibt tiefer als der
  Canvas.
- Platzhaltergrau auf `#828593` angehoben — auf dem helleren Panel wäre der alte Wert
  unter 4,5:1 gefallen.

### Behoben
- Zwei Fokusringe (`select:focus`, `textarea:focus`) hatten Kupfer als rohes `rgba()` im
  Stylesheet stehen und wären als einzige Kupferreste übrig geblieben. Sie laufen jetzt
  über `--primary`.

## 2026-09-02 — WP-101: Ein Neustart repariert das Schema, statt daran zu scheitern

### Behoben
- **Nach jedem Update war die Anlage bis zu einem Handgriff tot.** Neuer Code erwartete
  eine Spalte, die es in der Datenbank noch nicht gab; `lifespan` brach ab, und **jede**
  Anfrage bekam 500 — auch nach einem Neustart, denn ein Neustart migrierte nichts. An
  einem Tag dreimal aufgetreten (`device.role`, `cost.amount`).

### Geändert
- `docker/backend-entrypoint.sh`: `alembic upgrade head` läuft **vor** dem Server, danach
  übernimmt der CMD. Nur beim Serverstart — `ruff`, `mypy` und `pytest` starten ohne
  Datenbank und dürfen nicht migrieren.
- Handbuch, README und DEVELOPMENT.md: die Migration ist kein eigener Schritt mehr.
- **Die Projektregel ist damit umgedreht** und das ist eine Entscheidung, kein Versehen:
  [ADR-0023](adr/0023-migrationen-beim-start.md).

## 2026-09-02 — WP-091: Kamera wird erkannt, egal an welchem Port

### Behoben
- **Der Container sah kein Videogerät.** `docker/docker-compose.yml` reichte keines
  durch — `v4l-utils` war im Image, die Gruppe `video` im Dockerfile, aber das Gerät kam
  nie an. Eine angeschlossene Webcam war damit unbenutzbar.
- **Ein gespeicherter Gerätepfad überlebte keinen Portwechsel.** `/dev/video0` ist keine
  Eigenschaft der Kamera, sondern eine Reihenfolge: der Kernel vergibt die Nummer beim
  Anstecken. Nach einem Umstecken zeigte die eingerichtete Kamera auf nichts.

### Hinzugefügt
- `device_cgroup_rules: "c 81:* rmw"` in `docker-compose.yml` — **eine Zugriffsregel
  statt einer Geräteliste.** Der Hub liest die angeschlossenen Kameras aus
  `/sys/class/video4linux` (in jedem Container ohne Zutun sichtbar) und legt sich die
  Gerätedatei selbst an. Kein Pfad in der `.env`, kein Overlay, jeder Port.
- `CameraPlugin.discover` als optionaler Vertrag plus `DiscoveredCamera`
  (`media/camera.py`).
- Erkennung im V4L2-Treiber: Kameras werden über ihre **Identität** geführt
  (`046d:085e:7AC013F9:0` — Hersteller, Modell, Seriennummer, Knoten), der Pfad wird bei
  jeder Verbindung neu gesucht. Jeder Knoten wird auf MJPG geprüft; die unbrauchbaren
  werden mit Grund genannt (eine UVC-Webcam belegt mehrere Knoten, nur einer liefert
  Bilder).
- `GET /api/v1/cameras/available` — gefundene Kameras mit Vorschlagskonfiguration, dazu
  ein `hint`, wenn nichts gefunden wurde: eine leere Liste ist meist eine Aussage über
  den Container, nicht über die Kamera. Schon eingerichtete sind markiert.
- Oberfläche: das Kameraformular sucht beim Öffnen und zeigt eine Auswahlliste mit
  Klarnamen („Logitech BRIO"). Das Feld für den Gerätepfad entfällt.

### Entfernt
- `docker/docker-compose.camera.yml` — das Overlay reichte einen festen Pfad durch und
  ist von der Zugriffsregel abgelöst.

### Bekannt
- Im **prod**-Build (`BACKEND_TARGET=prod`, Benutzer `motherplant`) fehlt das Recht, die
  Gerätedatei anzulegen; die Suche sagt das und bietet keine Kamera an. Der dev-Build
  (Vorgabe) ist nicht betroffen. Behebung als WP-092 geschnitten.

## 2026-09-02 — WP-088 bis WP-090: Überwachung, Nacht-Zielbereiche, E-Mail

### Behoben
- **Nacht-Zielbereiche galten in der ganzen Auswertung nicht.** `temperature_night` fand
  nie einen Messwert und wurde still übersprungen, während der **Tagbereich rund um die
  Uhr** geprüft wurde. In der Blüte löste damit 21 °C — der Nacht-Zielwert — nachts einen
  Alarm „zu kalt" aus, und 26 °C blieben unbemerkt. Betroffen waren Alarme, Dashboard,
  Climate Stability Score, Grow Report und die Rule Engine.
- `automation.engine.lights_from` konnte **„kein Lichtgerät" nicht von „Licht aus"**
  unterscheiden. In einem Aufbau, in dem die Lampe einem Hersteller-Controller gehört
  (Spec §77), hätten damit rund um die Uhr die Nacht-Zielbereiche gegolten, und eine Regel
  mit `lights: on` hätte nie gegriffen. Ohne Lampe fragt die Engine jetzt Lichtsensor und
  Lichtplan.
- `automation.engine.lights_from` konnte **„kein Lichtgerät" nicht von „Licht aus"**
  unterscheiden. In einem Aufbau, in dem die Lampe einem Hersteller-Controller gehört
  (Spec §77), hätten damit rund um die Uhr die Nacht-Zielbereiche gegolten, und eine Regel
  mit `lights: on` hätte nie gegriffen. Ohne Lampe fragt die Engine jetzt Lichtsensor und
  Lichtplan.
- `grow.phase_template_id` wurde beim Anwenden einer Vorlage nie gesetzt. Damit griff die
  Prioritätenliste aus der Vorlage nie.

### Hinzugefügt
- `grow.queries.active_targets` — **eine** Stelle für „welcher Zielbereich gilt jetzt",
  mit Rampe und Tag/Nacht. Dazu `light_state` (Sensor, sonst Lichtplan, sonst dunkel —
  mit Herkunftsangabe) und `merge_night_targets`.
- `sensors.metrics.stability_percent_by_light` — Anteil im Zielbereich über einen
  Zeitraum, Tag und Nacht je gegen ihren eigenen, gewichtet nach Messwertzahl.
- **Überwachungsansicht** `GET /api/v1/monitoring/{grow_id}` und die Seite
  `/ueberwachung`: Ampel, Phase mit Vorlage und Sortenart, Lichtzustand, und je
  Messgrösse Wert, geltender Zielbereich, Abweichung, Lage im Bereich, Anteil der letzten
  24 h im Bereich und Trend. Eigene Karte für **Zielwerte ohne Sensor**.
- **E-Mail als Zustellkanal** (`drivers/notifier_email.py`, `alerts.channels.EmailChannel`)
  mit STARTTLS, SSL oder unverschlüsselt. Der Versand läuft in einem Thread, damit ein
  hängender Server die Alarmverarbeitung nicht anhält.
- `ppfd` in den Sensor-Typen der Tests — er fehlte dort, obwohl der Seed ihn hat.

### Geändert
- Der Climate Stability Score rechnet Tag und Nacht getrennt. Vorher hätte er nach der
  Umstellung bei jedem Lichtwechsel gesprungen.

## 2026-09-01 — WP-083 bis WP-085: AI-Modus vollständig

### Hinzugefügt
- **Geräterollen** (WP-083): `device.role` als geschlossene Liste (`exhaust`, `intake`,
  `circulation`, `heater`, `cooler`, `humidifier`, `dehumidifier`, `light`, `pump`,
  `co2`), Migration `0025_device_role`, `devices/roles.py`, Endpunkt
  `GET /devices/roles/{grow_id}`. Rolle geht mit Geräte-Export und -Import.
- **Regelsynthese** (WP-084): `automation/synthesis.py` — `(Phase, Tag, Geräte,
  Konfiguration) → list[Rule]` als reine Funktion, mit der VPD-Kaskade aus dem Entwurf
  §6.2.1.
- **AI-Modus als Betriebsart** (WP-085): `grow.ai_mode_enabled`, `phase_template_id`,
  `ai_mode_config` + Migration `0026_ai_mode`, `automation/ai_mode.py`, fünf Endpunkte
  unter `/api/v1/ai-mode` (Zustand, Preflight, Vorschau, Ein-/Ausschalten, Neubau),
  Rolle `admin`. Regelsatz wird beim Phasenwechsel neu gebaut.
- **Oberfläche** `/ai-modus` mit drei Reitern: Zustand (Betriebsart, Startprüfung,
  Zielwerte für heute), Regelsatz im Klartext, Phasen-Vorlage anwenden.

### Geändert
- **Regelsprache**: ein Trigger mit `continuous` darf jetzt einen festen `output`
  setzen — die Grundlast der Umluft, die nichts regelt, sondern laufen muss.
  `continuous` mit `delta` bleibt verboten (würde den Ausgang unbegrenzt hochtreiben).
- `POST /grows/{id}/phases/activate` baut den Regelsatz des Modus neu und wirft den
  Reglerzustand weg.
- Mitgelieferte Templates: die Temperaturrampe der späten Blüte endet eine Stufe über
  dem Bandminimum. Sie endete genau darauf — damit war keine Hysterese mehr möglich und
  die Heizung bekam am letzten Tag der Phase keine Regel.

### Behoben
- Der Neubau beim Phasenwechsel baute den Regelsatz der **alten** Phase: die Session
  läuft mit `autoflush=False`, und die Abfrage nach der laufenden Phase sah die noch
  nicht geschriebene Änderung nicht. Der Fehler sah nach Erfolg aus.
- Die VPD-Kaskade setzte den Feuchte-Zielwert in der Blüte auf 45,04 % bei einer
  Einschaltschwelle von 45 % — formal zwei Schwellen, praktisch die eine, die §19
  verbietet. Der Zielwert wird jetzt um den Mindestabstand weggeschoben und das gemeldet.
- Die Rule Engine las die Zielwerte der laufenden Phase **ohne Rampe**. Damit stand der
  Sollwert eines PID-Reglers anders als die Schaltschwellen, die die Synthese aus
  derselben Rampe rechnet — in der späten Blüte 22 °C gegen 25 °C, ohne Fehlermeldung.
  `RuleEngine.collect_state` wendet die Rampe jetzt an; `phase_day` steht als eine
  Funktion in `grow/queries.py`.

### Nicht enthalten
- Bewässerung im AI-Modus (WP-087, setzt WP-079 voraus) — der Modus sagt es beim
  Einschalten.
- Adaptive Zielwerte über den Digital Twin (WP-086).

## 2026-09-01 — WP-082: Phasen-Template-Bibliothek

### Hinzugefügt
- Tabelle `phase_template` mit `key`/`version`, mitgelieferten Templates (`is_system`)
  und Herkunftsangabe (`source`) — Migration `0024_phase_template`.
- Spalten `grow_phase.ramps` (Verlauf der Zielwerte über den Phasentag) und
  `grow_phase.template_key` (Herkunft, bewusst kein Fremdschlüssel).
- `grow/phase_templates.py` — Format, Prüfung, lineare Rampen-Interpolation, Anwenden,
  YAML-Import/-Export, Prüfung „Template darf Sicherheitsgrenzen nur enger setzen".
- Zwei mitgelieferte Templates als YAML in `backend/grow/templates/`:
  `photoperiod-soil-standard` (neun Phasen) und `autoflower-standard` (sieben, durchgehend
  18/6). Recherchierte Werte, Belege in `https://github.com/0x21co/autoflower.io/blob/main/docs/design/AI-MODUS-PHASEN.md` §9.
- Endpunkte unter `/api/v1/phase-templates`: auflisten, einzeln, anlegen, importieren,
  exportieren, löschen, auf einen Grow anwenden. Rolle `admin` (§57).
- `core.seed.seed_phase_templates` — idempotent über `(key, version)`.
- [ADR-0020](adr/0020-phasen-templates-eigene-tabelle.md) — eigene Tabelle statt
  `ProfileKind.PHASES`, mit der Begründung und dem Rückweg.

### Geändert
- `grow/profiles.py`: der quotierende YAML-Schreiber heisst jetzt öffentlich `Dumper` und
  wird von den Phasen-Templates importiert statt kopiert. Er ist die Antwort auf einen
  Datenverlust (`off: 18:00` wird von YAML 1.1 als 1080 gelesen); eine Kopie wäre der
  vierte Anlauf derselben Falle gewesen.

### Bekannt
- Keine Oberfläche für den Katalog — sie kommt mit WP-085 zusammen mit der Ansicht
  „was tut der AI-Modus gerade".

## 2026-09-01 — Entwurf: AI-Modus mit Phasen-Templates (WP-082…087)

### Hinzugefügt
- `https://github.com/0x21co/autoflower.io/blob/main/docs/design/AI-MODUS-PHASEN.md` — Entwurf für einen AI-Modus, der einen Grow anhand
  seiner Wachstumsphase selbst auf den Zielwerten hält. Enthält neun recherchierte Phasen
  (Keimung bis Fermentation) mit Temperatur Tag/Nacht, rF, VPD, PPFD, DLI, CO₂, EC und pH,
  eine Autoflower-Variante, das Datenmodell, das YAML-Format der Templates, den Regelkreis
  und die Quellen.
- `docs/WORKPLAN.md`: WP-082 (Phasen-Template-Bibliothek), WP-083 (Geräterollen),
  WP-084 (Regelsynthese Klima), WP-085 (AI-Modus als Betriebsart), WP-086 (adaptive
  Zielwerte), WP-087 (Bewässerung im AI-Modus, hängt an WP-079).

### Geändert
- `docs/WORKPLAN.md`: Übersichtstabelle bis WP-087 nachgezogen — sie endete bei 076b,
  obwohl die Detailabschnitte bis 081 existieren.

### Noch kein Code
Dieser Eintrag ist reine Planung. WP-082 steht auf `IN_PROGRESS`, der Wiedereinstiegspunkt
steht in `docs/STATUS.md`.

## 2026-09-01 — WP-078: Code-Review der ganzen Codebasis, Befunde ausgerollt

**Sicherheit**

- **Der gesamte Router lag ein zweites Mal ohne `/api/v1`-Prefix.** Jeder Endpunkt war
  unter zwei Adressen erreichbar; die Rollentabelle prüft aber Präfixe mit `/api/v1`. Über
  die kurze Adresse verlangte `PUT /safety/{grow}` nur `operator` statt `admin` — wer
  Geräte schalten darf, konnte damit die Grenzen verschieben, innerhalb derer geschaltet
  wird (§34). Ohne Prefix liegt jetzt nur noch `/health`, wofür es die zweite Adresse gibt.
- **`POST /api/v1/nodes/{id}/token` war ohne Anmeldung erreichbar.** Der Eintrag
  `OPEN_PREFIXES = ("/api/v1/nodes/",)` sollte den Ingest-Pfad eines Nodes offenhalten und
  öffnete stattdessen dessen Verwaltung: wer das Netz erreichte, konnte sich ein gültiges
  Ingest-Token ausstellen. Die beiden Token-Endpunkte prüfen jetzt zusätzlich die Rolle.
- **Eine Anmeldung mit unbekanntem Namen antwortete sofort**, eine mit falschem Passwort
  erst nach dem Hash (57 ms bis 0,5 s, ADR-0013). Die Laufzeit verriet, was der Text
  verschweigt. Es wird jetzt immer ein Hash gerechnet.
- `set_role` prüfte erst „gibt es einen zweiten Owner?" und dann die Berechtigung — eine
  Auskunft über die Kontenlage an jemanden, der sie nicht bekommen soll.

**Behoben**

- **Kein Node konnte einspeisen, sobald die Anmeldung eingeschaltet war.** Der Ingest-Pfad
  ist `POST /api/v1/measurements` und stand auf keiner Ausnahmeliste — jeder Node bekam
  401. Die Ausnahme steht jetzt als Methode-Pfad-Paar; `GET /measurements/…` bleibt
  geschlossen.
- **Ein `operator` konnte kein Gerät schalten.** Die Regel dafür stand als Präfix
  `/api/v1/devices/actuate`, der echte Pfad ist `/api/v1/devices/{id}/actuate` — jedes
  Schalten fiel auf die Einrichtungsregel zurück und verlangte `admin`.
- **Das Fail-Safe (§36) liess sich von der Schaltsperre abweisen.** Ein Gerät, das gerade
  erst geschaltet hatte, lehnte den Notlauf für die volle Sperrzeit ab. `system` ist jetzt
  ausgenommen: ein Relais ist ersetzbar, ein Zelt bei 40 °C nicht.
- **`max_watering_ml` griff bei Automationsregeln nie.** Der Scheduler liess `duration_s`
  weg, und ohne Dauer lässt sich keine Wassermenge rechnen — die Grenze meldete sich in
  jedem Zyklus als *ungeprüft*.
- **Die Oberfläche schickte rund 250 Anfragen je Sekunde**, wo „einmal laden" gemeint war:
  `usePolling(..., 0)` wurde zu `setInterval(run, 0)`. Betroffen waren die Anmeldemaske,
  die Benutzerliste und die Melderarten. `intervalMs <= 0` heisst jetzt „einmal laden".
- **Ein Grow-Wechsel auf `/setup` liess die Formulare stehen.** Die Sicherheitsgrenzen von
  Grow A blieben in den Feldern und wurden mit einem Klick nach Grow B geschrieben.

**Offen, als WP notiert**

- WP-079: `max_pump_runtime_s`/`max_runtime_s` **blockieren nur den nächsten Wunsch**, sie
  schalten keine laufende Pumpe ab. Ebenso läuft ein Gerät nach Ablauf von `duration_s`
  weiter.
- WP-080: ein Node-Token darf Messwerte für **jeden** Sensor schreiben, nicht nur für die
  seines Nodes.
- WP-081: OTA-Download und Signierschlüssel hängen hinter der Anmeldepflicht — ein Node hat
  keine Sitzung.
## 2026-09-01 — WP-078b: Vollstaendiger Code-Review, Befunde P0 bis P2 umgesetzt

Der ganze Bericht steht in [`docs/REVIEW.md`](REVIEW.md). Hier, was sich geaendert hat.

### Sicherheit

- **Der API-Router hing zweimal in der Anwendung** — einmal unter `/api/v1`, einmal ohne
  Praefix. Alle Rollenregeln sind auf `/api/v1/...` formuliert und trafen dort keine
  einzige; uebrig blieb die Grobregel `operator`. `PUT /safety/{id}` verlangte damit
  `operator` statt `admin`. Ohne Praefix haengt jetzt nur noch `/health`.
- **Ein Pfad, den die Rollentabelle nicht kennt, verlangt jetzt `owner`.** Vorher fiel er
  auf die schwaechste Regel. Das ist der eigentliche Fix: ein zweiter Zugang waere damit
  eine verschlossene Tuer statt eines Lochs.
- **Die Ausnahme fuer Sensorknoten galt der falschen Stelle.** `/api/v1/nodes/` war ohne
  Anmeldung erreichbar — darunter liegt das Erzeugen eines Node-Tokens **mit
  Klartext-Rueckgabe**, das Loeschen eines Tokens und das Ausloesen eines
  Firmware-Updates. Der echte Einspeisepfad (`POST /measurements`) war nicht ausgenommen
  und funktionierte mit eingeschalteter Anmeldepflicht gar nicht. Die Ausnahme haengt
  jetzt am mitgeschickten `X-Node-Token`.
- **Der WebSocket lief an der Anmeldepflicht vorbei.** Starlette reicht jeden Scope
  weiter, dessen Typ nicht `http` ist — fuer `/api/v1/ws` lief weder die
  Sitzungspruefung noch das Zugriffsprotokoll noch die Korrelations-ID, und der Endpunkt
  pruefte nichts. Wer den Port erreichte, bekam ohne Anmeldung jeden Messwert, jeden
  Alarm und jede Schalthandlung samt Audit-ID.
- **Wiederholte Anmeldeversuche werden gezaehlt** (fuenf frei, danach waechst die
  Antwortzeit, gedeckelt auf eine Minute). Gewartet, nicht abgelehnt — eine eigene
  Meldung verriete, dass es den Namen gibt.

### Korrektheit

- **Ein `operator` konnte kein Geraet schalten.** Die Regel lautete
  `/api/v1/devices/actuate`, der Endpunkt ist `/devices/{id}/actuate` — die Geraete-ID
  steht zwischen den Segmenten, `startswith` traf nie. Muster werden jetzt auf
  Segmentgrenzen verglichen, `*` steht fuer genau ein Segment.
- **Kostenbetraege sind `Decimal` statt `float`.** `2,38 + 37,27 + 20,79 + 8,80` war als
  `float` `69.24000000000001`. Mengen und gerechnete Stromkosten bleiben `float` — eine
  Messung ist kein Betrag.
- **Berechtigung abgelehnt heisst 403, nicht 422.** „Eingabe ungueltig" war von einem
  Tippfehler im Feld nicht zu unterscheiden.

### Geschwindigkeit

- **Ein fehlender Index im Schaltpfad.** Bei jeder Aktion wurde der juengste Messwert des
  Grows gesucht, ohne dass ein Index das beantworten konnte. Gemessen an 1,8 Mio. Zeilen:
  **72,3 ms auf 0,01 ms**, 19 335 Puffer auf 4, 900 000 verworfene Zeilen auf keine.
- **Jede Anfrage mit Cookie war eine Schreibtransaktion** und kostete einen Scan ueber
  alle offenen Sitzungen: der gespeicherte Hash war gesalzen und damit nicht
  nachschlagbar, der dafuer angelegte Index nie benutzbar. Jetzt ein Punkt-Zugriff.
  Bestehende Sitzungen bleiben gueltig.
- **Der Passwort-Hash blockierte den Prozess.** 600 000 Runden PBKDF2 liefen synchron; auf
  einem Raspberry Pi sind das 0,3–0,5 s, in denen kein Automationszyklus lief. Jetzt in
  einem Arbeitsthread.
- **Der Fail-Safe schaltet die Geraete nebeneinander.** Vorher nacheinander, jedes mit bis
  zu fuenf Sekunden Wartezeit auf den Treiber — acht Geraete an einem toten Broker waren
  vierzig Sekunden bis zum letzten sicheren Zustand.
- **Alarme gehen an alle Kanaele gleichzeitig** statt nacheinander.

### Aufraeumen

- **Ein Fehlerformat statt drei.** Jede Antwort traegt `code`, `message`, `details` und
  `correlation_id` — auch die aus `HTTPException` und der Eingabepruefung. `detail` bleibt
  uebergangsweise daneben stehen (ADR-0021).
- **Abgelaufene Sitzungen werden aufgeraeumt.** `prune_sessions` gab es seit WP-031a und
  niemand rief es auf ausser der Testreihe.

### Dokumentation

- **Die README brachte niemanden zum Laufen:** `docker compose up` allein startet das
  Backend nicht, weil Migrationen von Hand laufen. Steht jetzt dort, gegen eine leere
  Datenbank durchgespielt.
- `.env.example` dokumentierte `MOTHERPLANT_REQUIRE_NODE_TOKEN` ueber zwoelf Zeilen und
  `MOTHERPLANT_REQUIRE_AUTH` gar nicht — den Schalter, an dem die gesamte Rollenpruefung
  haengt.
- ADR-0013 behauptete „eine Sitzungsabfrage kostet einen indizierten Zugriff". Das war
  zwei Monate lang falsch und ist es seit diesem Paket nicht mehr.
- Neu: **ADR-0022** (Berechtigungspruefung an Pfadmustern), **ADR-0021** (ein
  Fehlerformat), Abschnitt **„Kanonische Muster"** in `ARCHITECTURE.md`.

## 2026-08-31 — WP-076: Ein Seitenaufbau fuer die ganze Anwendung

- **Ein Titelmass ueberall** (`--page-title-size`). Vorher gab es drei: 44px auf dem
  Dashboard, 32px auf den meisten Seiten, 26px auf Assistent, Digital Twin, Firmware und
  Optimierung — beim Wechsel zwischen zwei Menuepunkten sprang die Ueberschrift.
- **Alle 14 Ansichten liegen jetzt in einer gemeinsamen Inhaltsspalte** mit einheitlichem
  Abstand; die handgesetzten Kartenabstaende entfallen. Inhalte, die Breite brauchen
  (Tabellen, Diagramme, Galerien), bekommen `page-col wide`.
- Das **Dashboard bleibt bewusst ausgenommen** und behaelt sein zweispaltiges Raster
  (WP-055) — es ist ein Statusbild, kein Formularstapel.
- Die `setup-*`-Klassen heissen jetzt `page-*`/`tabs`, weil sie nicht mehr nur der
  Einrichtung gehoeren.
- Die Entwurfsregeln stehen **einmal zentral** in `docs/DEVELOPMENT.md`, Abschnitt
  „Entwurf der Oberflaeche" — samt der Faelle, in denen sie ausdruecklich *nicht* gelten.

## 2026-08-31 — WP-075: Einrichtung neu geordnet

- **Die Seite `/setup` ist in fünf Bereiche geteilt** (Reiter: Überblick, Grow, Hardware,
  Sicherheit, System) statt siebzehn Karten gleichzeitig zu zeigen. Der zuletzt gewählte
  Bereich bleibt bis zum nächsten Aufruf gemerkt; am Reiter „Überblick" steht die Zahl der
  offenen Pflichtschritte.
- **Der Überblick ist bedienbar:** Jeder offene Pflichtschritt hat einen Knopf, der in den
  Bereich führt, in dem er erledigt wird. Neu daneben „Anlage auf einen Blick" — Sensoren,
  Geräte, Kameras, Autonomie-Level mit Sprungzielen.
- **Sensoren, Geräte und Kameras haben je eine Karte statt zwei:** Liste oben, Formular
  „… hinzufügen" eingeklappt darunter. Die drei leeren Platzhalter-Karten entfallen.
- **Was noch nicht geht, steht gesperrt mit Begründung da**, statt zu fehlen oder scheinbar
  zu funktionieren — Sicherheitsgrenzen ohne Sensor, erlaubte Bereiche ohne Gerät,
  Autonomie-Level ohne Grenzen, Lichtplan ohne Phase.
- **Die Seite wächst nicht mehr mit der Anlage:** eine Inhaltsspalte fester Breite, und
  Listen ab acht Einträgen bekommen einen eigenen Scrollbereich.
- Ohne angelegten Grow erscheinen keine Reiter, nur das Formular „Grow anlegen".
- Keine Änderung am Backend, alle Endpunkte unverändert.

## 2026-08-31 — WP-073/074: Grow-Name im Dashboard, Absturz bei abgelehnter Eingabe

- **Bug behoben (betraf jedes Formular):** Eine vom Backend abgelehnte Eingabe (HTTP 422)
  liess die komplette Seite abstuerzen — `api.ts` reichte die Fehlerliste als Objekt in
  die Anzeige, wo React sie nicht darstellen kann. Fehlermeldungen erscheinen jetzt als
  lesbarer Text (`interval_minutes: Input should be greater than 0`).
- `0` im Intervallfeld einer Kamera schaltet die Intervallaufnahme ab, statt in eine
  Ablehnung zu laufen. Fuer "Referenzbild um ... Uhr" gilt das nicht — 0 Uhr ist gueltig.
- **Dashboard zeigt den Grow-Namen**, nicht mehr nur die laufende Nummer `GROW #001`; die
  Nummer steht als `#001` in der Unterzeile. Der Name wurde dort seit WP-017 nirgends
  angezeigt.

## 2026-08-31 — WP-072: Schwarzes Bild bei Intervallaufnahmen

- Bug behoben: Die erste Aufnahme nach dem Öffnen der Webcam konnte schwarz sein
  (gemessen: mittlere Helligkeit 0.0 von 255, höchster Pixelwert 1) — die automatische
  Belichtung war noch nicht eingeregelt. Bei stündlichem Intervall ist der Sensor jedes
  Mal kalt, der Fehler trat einmal unter vier Aufnahmen auf.
- `drivers/camera_v4l2.py` verwirft jetzt Vorlaufbilder (`--stream-skip`); neues
  Konfigurationsfeld `warmup_frames`, Vorgabe 15 (Mehrkosten gemessen: 0,47 s je
  Aufnahme).
- Bewusst **kein** Verwerfen zu dunkler Bilder: in einem Zelt ist die Dunkelphase echt,
  ein Nachtbild soll fast schwarz sein.
- Neuer Test prüft, dass der Vorlauf beim Gerät ankommt — mit Gegenprobe verifiziert
  (ohne Fix schlägt er fehl).

## 2026-08-31 — WP-070: Dashboard stürzte bei jedem frischen Grow ab

- Bug behoben: `ReportCard` auf dem Dashboard rief `.toFixed(2)` auf `grow_cost_total`
  auf, ohne den `null`-Fall abzufangen — das Backend liefert dort `null`, solange kein
  Strompreis gesetzt und kein Kostenposten erfasst ist, also **bei jedem neu angelegten
  Grow**. Statt der Seite erschien ein Laufzeitfehler.
- Ursache war ein falscher Typ im handgeschriebenen API-Client: `grow_cost_total` stand
  dort als `number` statt `number | null` (Backend: `float | None`) — dadurch konnte der
  Typecheck den fehlenden Null-Fall nicht bemängeln. Beides korrigiert; `null` wird jetzt
  als „nicht erfasst" ausgegeben, wie bei `water_litres`.
- Alle 43 `.toFixed(`-Aufrufe im Frontend gegen die Nullbarkeit des jeweiligen
  Backend-Feldes geprüft — keine weiteren Treffer.
- Der Fehler stammt aus WP-030a und wurde erst jetzt sichtbar, weil im Browser bis WP-067
  überhaupt kein JavaScript lief.

## 2026-08-31 — WP-069: Kamera-Formular schickte nie eine Treiberkonfiguration mit

- Bug behoben: `NewCamera` und die Kamera-Bearbeiten-Ansicht (`app/setup/page.tsx`)
  schickten `driver_config` nie mit — jede Kamera mit einem Treiber, der ein Pflichtfeld
  hat (z. B. `v4l2`: `device`), liess sich zwar anlegen, aber nie erfolgreich auslösen.
  Betraf ausschliesslich die Oberfläche; die API unterstützte `driver_config` bereits
  vollständig.
- Beide Formulare nutzen jetzt dieselben schema-getriebenen Felder wie `NewDevice`
  (`driver.config_schema`, Helfer `fieldHint`/`buildConfig`) — keine Dopplung.
- Bestehende Kamera des Benutzers direkt per API repariert, ohne auf den Fix zu warten.

## 2026-08-31 — WP-068: USB-Kameratreiber (V4L2)

- Neuer Kameratreiber `drivers/camera_v4l2.py` für UVC-Webcams über Video4Linux2
  (`v4l2-ctl`, Systempaket `v4l-utils`) — bislang gab es nur den Simulationstreiber.
  Konfiguration: `device` (Pflicht, z. B. `/dev/video0`), `width`/`height` (Vorgabe
  1920×1080).
- `docker/docker-compose.camera.yml`: optionales Overlay für die Geräte-Durchreichung —
  bewusst nicht in der Haupt-Compose-Datei, damit eine Installation ohne Kamera weiter
  ohne Hardware startet. Start mit Kamera:
  `docker compose -f docker/docker-compose.yml -f docker/docker-compose.camera.yml up -d`
- `docker/Dockerfile.backend`: `v4l-utils` installiert (4,3 MB), Produktiv-Nutzer in die
  Gruppe `video`.
- `docs/BENUTZERHANDBUCH.md` B.16.16: Treiberwahl und Einrichtung in vier Schritten.
- An echter Hardware (Logitech BRIO) end-to-end verifiziert: Treiber automatisch erkannt,
  über die Anwendungs-API eine Aufnahme ausgelöst, gespeichertes Bild als echtes
  1920×1080-JPEG bestätigt. Sechs neue Tests in `backend/tests/test_camera_v4l2.py`.

## 2026-08-31 — WP-067: Oberfläche im Heimnetz war ohne Funktion (kein JavaScript)

- **Bug behoben, der die Anlage über jede andere Adresse als `localhost` unbedienbar
  machte:** Next.js blockiert seit v15 das Ausliefern seiner eigenen JS-Dateien an
  Adressen, die nicht in `allowedDevOrigins` stehen. Die Seite wurde weiterhin
  serverseitig gerendert und sah vollständig aus — aber React startete im Browser nie:
  Formularknöpfe blieben dauerhaft ausgegraut, keine Liste lud nach. Die Warnung stand
  ausschliesslich im Container-Log.
- `frontend/next.config.ts` gibt jetzt die privaten Netzbereiche (RFC 1918) und `*.local`
  vor — der vom Handbuch (A.5) beschriebene Normalfall: Zugriff vom Handy oder Tablet auf
  den Hub. Weitere Adressen über `MOTHERPLANT_DEV_ORIGINS`, keine hardcodierte IP.
- Betraf jede Installation, die nicht direkt auf dem Hub-Rechner bedient wird.
- War die tatsächliche Ursache hinter WP-065 und WP-066; beide hatten am Symptom vorbei
  repariert.

## 2026-08-31 — WP-066: Grow-Liste aktualisierte sich nie von selbst

- Bug behoben: `useSelectedGrow()` (`components/GrowPicker.tsx`) lud die Grow-Liste per
  einmaligem `useEffect` beim Mounten statt per Polling — auf einer lang offenen Seite
  blieb sie für immer auf dem Stand des ersten Aufrufs stehen, egal wie viele Grows
  danach angelegt wurden. Löst vermutlich auch den in WP-065 offen gelassenen Fall des
  scheinbar blockierten "Grow anlegen"-Knopfs auf: der Knopf funktionierte wohl, nur die
  Liste zeigte den Erfolg nie an.
- `useSelectedGrow()` nutzt jetzt `usePolling` (30s) wie jede andere Liste im Frontend,
  inklusive Fehleranzeige und einer `refresh()`-Funktion; `/setup` ruft sie nach jedem
  Anlegen sofort auf.
- Zwei während der WP-065-Untersuchung versehentlich in der Datenbank des Benutzers
  angelegte Test-Grows wieder gelöscht.

## 2026-08-31 — WP-065: Setup-Seite zeigte "kein Grow" trotz vorhandenem Grow; Handbuch korrigiert

- Bug behoben: `/setup` zeigte „Noch kein Grow angelegt", wenn `api.grows()` fehlschlug,
  statt den Fehler zu nennen — derselbe Fehlerklasse wie WP-060, an einer Stelle, die dort
  nicht erfasst war (`useSelectedGrow()` führt ihr `error`-Feld separat).
  `frontend/app/setup/page.tsx` zeigt jetzt den tatsächlichen Ladefehler an.
- Doku-Korrektur: `docs/BENUTZERHANDBUCH.md` A.6.1 nannte die automatische Anmeldemaske
  beim Erstzugriff ohne die Bedingung "nur wenn Login aktiviert ist"
  (`MOTHERPLANT_REQUIRE_AUTH=true`) — Vorgabe ist aus, die Maske erscheint dann nicht.
  Kein Code-Fehler, nur die Handbuchzeile war unvollständig.
- Ein dritter gemeldeter Fehler (Knopf "Grow anlegen" liess sich nicht anklicken) liess
  sich bei der Untersuchung nicht reproduzieren; wahrscheinliche Ursache und Prüfschritte
  für einen Wiederauftritt stehen im WP-065-Eintrag in `WORKPLAN.md`.

## 2026-08-31 — WP-064: Frontend startete bei frischem Docker-Volume nicht

- Bug behoben: `docker compose up` liess den `frontend`-Container bei einem frisch
  angelegten Volume (jede Neuinstallation) endlos neu starten (`next: not found`), weil
  die Prüfung „ist `npm ci` nötig?" gegen das leere `node_modules`-Verzeichnis lief statt
  gegen einen Marker der letzten erfolgreichen Installation.
- `docker/docker-compose.yml`: Prüfung läuft jetzt gegen
  `node_modules/.package-lock.json` (schreibt `npm` erst nach abgeschlossenem Install).
- Betraf jede Neuinstallation nach Handbuch, nicht nur einzelne Konfigurationen.
## 2026-08-30 — WP-063a: Dokumentation gegen den tatsächlichen Stand geprüft

- **Handbuch A.3 korrigiert:** `cd grow-platform` schlug nach einem Klon fehl (das
  Repository heisst `AutoFlower`); Platzhalter-URL durch die echte Adresse ersetzt.
- `SPEC.md` §48: Nachtrag, dass der Name des Wurzelverzeichnisses nicht normativ ist —
  der Vision-Text selbst bleibt unangetastet.
- `WORKPLAN.md`: Statusspalte für sieben Elternpakete nachgezogen (020, 021, 023, 029,
  030, 031 vollständig fertig; 033 teilweise), Legende um den Hinweis ergänzt, dass der
  Detailabschnitt die Wahrheit ist.
- `backend/api/v1/router.py`: Kommentar „noch offen" für `/devices` und `/recommendations`
  entfernt — beide existieren längst.
- Gegenprobe: keine Zeile behauptet `DONE`, wo ein Unterpaket `TODO` ist.

## 2026-08-30 — WP-063: Grössere Schrift und Kupferrahmen am aktiven Menüpunkt

- Typografie-Skala eine Stufe höher; Fliesstext von 14px auf **16px**, wie `DESIGN.md` es
  ohnehin vorgibt (WP-061 hatte die eigene Vorlage an dieser Stelle unterschritten).
- Zehn Seiten überschrieben ihren Titel inline mit `fontSize: 20` — dadurch kam die in
  WP-061 eingeführte 32px-Serife dort nie an. Überschreibungen entfernt.
- Aktiver Menüpunkt trägt denselben warmen Kupferrand wie eine Karte, Symbol in Kupfer.
  Der Rand liegt transparent auf jedem Eintrag, damit die Liste beim Wechsel nicht springt.

## 2026-08-30 — WP-062: Kartentitel und Kartenrand in Kupfer

- Kachel-Überschriften in Kupfer statt Weiss — `DESIGN.md` nennt Kategorie-Labels als den
  vorgesehenen Ort für die Akzentfarbe.
- Neue Tokens `--border-accent` (jede Karte) und `--border-accent-strong` (Hover, voller
  Kupferton wie an der hervorgehobenen Kachel im Mockup).
- Kontraste an der laufenden Anlage gemessen: Rand 3,04:1 gegen den Canvas (erster Versuch
  lag bei 1,9:1 und war zu schwach), Überschrift 7,62:1.

## 2026-08-30 — WP-061: Slash-Design (dunkel)

- Erscheinungsbild vom hellen motherplant.io-Look (WP-054) auf das dunkle Slash-System
  umgestellt — Vorgabe: `DESIGN.md` plus ein projektspezifisches Dashboard-Mockup.
- Flächenstufen statt Schatten (`#08080a` → `#040406` → `#121317` → `#1c1d22`), Kupfer
  `#cc9166` als einzige chromatische Markenfarbe, Fliesstext auf Bone statt Weiss.
- Zwei Schriften: Inter für UI, Playfair Display (Ersatz für Ivy Presto) für Marke,
  Seitentitel und Kartentitel — weiter selbst gehostet, keine Laufzeitanfrage an Google.
- Schatten-Tokens **entfernt** statt auf `none` gesetzt; auf dunklem Grund trägt ein
  Schlagschatten nichts, und ein leeres Token täuscht einen Schalter vor.
- Diagrammpalette als `--series-1..6`; gegen die echte Kartenfläche validiert
  (Farbfehlsichtigkeit, Kontrast, Helligkeitsband — alle Prüfungen bestanden).
- Nicht übernommen: die Mehr-Grow-Struktur des Mockups (drei Zelt-Kacheln,
  Kennzahlenleiste) — das Datenmodell kennt einen Grow.

## 2026-08-30 — WP-060: Ladefehler blenden Karten aus, statt sie zu melden

- Fünf Karten (`/bilder`, `/setup`) blendeten sich bei einem Ladefehler wortlos aus, weil sie
  nur `data` prüften — `null` heisst dort aber sowohl „noch nichts da" als auch „gescheitert".
- Aufgefallen im echten Betrieb: die neue Bildauswertungs-Karte war unsichtbar, weil Migration
  0023 fehlte und der Endpunkt 500 lieferte. Die Oberfläche sagte dazu nichts.
- „Alle Aufnahmen" zeigte im Fehlerfall dauerhaft „Lade …" — eine Falschaussage, es lud nichts.
- In `frontend/app` wertet jetzt jede `usePolling`/`useLiveData`-Verwendung ihren Fehler aus.

## 2026-08-30 — WP-059b: Bildauswertung (Referenzbild-Automatik und Oberfläche)

- Das tägliche Referenzbild wird im bestehenden Kamera-Zyklus automatisch ausgewertet —
  und **nur** dieses: Intervallaufnahmen sind mehrere tausend je Grow (ADR-0019 §4).
- Ein Anbieterfehler entwertet die Aufnahme nicht; das Bild ist geschrieben, bevor das
  Modell gefragt wird. Zwei Tests in `test_capture.py` halten beides fest.
- `/bilder`: neue Karte „Was die Bilder zeigen" (Reihe über die Zeit, mit Anbieter, Modell
  und Prompt-Stand an jeder Zeile) und ein Knopf „Auswerten" je Aufnahme in der Galerie.
- `frontend/lib/api.ts`: `ImageObservation`, `observations()`, `imageObservations()`,
  `observeImage()`.
- Benutzerhandbuch B.5 um beide Bereiche ergänzt.

## 2026-08-29 — WP-059a: Bildauswertung (Beobachtung, Provider-Vertrag, Endpunkte)

- Spec §77 (Nachtrag) und [ADR-0019](adr/0019-bildgestuetzte-ai-auswertung.md): Anlass ist
  ein reales Setup, in dem ein Hersteller-Controller alle Aktoren besitzt — Wahrnehmung ist
  herstellerunabhaengig, Schalten ist es nicht.
- Neues Modell `ImageObservation` (`backend/media/vision.py`) mit Provider, Modellkennung
  und Prompt-Version an jeder Zeile; Migration `0023_image_observation`.
- `ai.provider.VisionProvider` als **eigenes** Protokoll neben `AIProvider`, plus
  `supports_vision()`. Alle vier Adapter (Ollama, OpenAI, Anthropic, Gemini) kennen jetzt
  das Bildformat ihres Anbieters.
- **Bilder gehen nur mit ausdruecklicher Freigabe in die Cloud**
  (`MOTHERPLANT_AI_VISION_CLOUD_ALLOWED`, Vorgabe aus) — bewusst getrennt von der
  Provider-Auswahl fuer Text. Eigenes Vision-Modell (`MOTHERPLANT_AI_VISION_MODEL`) und eine
  Tagesgrenze fuer automatische Auswertungen (`MOTHERPLANT_AI_VISION_DAILY_LIMIT`).
- Endpunkte: `POST /images/{id}/observations` (mit `force`), `GET /images/{id}/observations`,
  `GET /images/observations?grow_id=`. „Nicht ausgewertet" ist 409 mit dem Weg heraus, nicht
  500.
- Kein Weg vom Bild zur Hardware: eine Auswertung ist eine Beobachtung nach Spec §27.
- `.env.example`, `docker-compose.yml`, `README.md`, `ARCHITECTURE.md` und das
  Benutzerhandbuch (neuer Abschnitt „Bildauswertung") nachgezogen.

## 2026-08-29 — WP-058: Firmware-Rollout in der Oberfläche auslösbar

- `/firmware`: je Node ein aufklappbares Rollout-Formular (Release, Grow, Hub-Adresse) —
  der Endpunkt `POST /nodes/{id}/ota` war seit WP-039b da, hatte aber keinen Knopf.
- Release-Auswahl auf den Node-Typ gefiltert und auf das verfügbare Update vorausgewählt;
  Hub-Adresse aus `window.location` vorgeschlagen und in `localStorage` gemerkt.
- Veralteten Hinweistext korrigiert („kein Node wird dadurch geflasht" stimmte seit
  WP-039b nicht mehr) und die harte Grenze ergänzt: der allererste Flash geht nur per USB.
- `frontend/lib/api.ts`: `triggerOta()` und `OtaTrigger`-Typ.
- Kein Backend-Code betroffen.

## 2026-08-29 — WP-057: Handbuch-Abschnitt „Hardware-Einkaufsliste"

- Neuer Abschnitt A.12 in `docs/BENUTZERHANDBUCH.md`: konkrete Einkaufsliste in vier
  Stufen (Hub, Minimum, empfohlen, Vollausbau) mit Menge, Zweck und Anbindungsweg.
- Dokumentiert die drei Anbindungswege: eigener ESP32-Node, fertiges MQTT-Gerät
  (Tasmota/ESPHome), direkter HTTP-Ingest.
- Hält fest, dass der DHT22 der einzige von der mitgelieferten Firmware direkt
  unterstützte Sensor ist — alles andere braucht Firmware-Erweiterung oder ein
  MQTT-fähiges Gerät.
- Sicherheitshinweis zu geschalteter Netzspannung ergänzt.
- Unterabschnitt „Muss ich löten?": welche Bauteilvariante ohne Lötkolben auskommt
  (ESP32 mit verlöteten Headern, DHT22 als 3-poliges Modul, Relais-Modul) und wie ein
  Dauerbetrieb ohne Steckbrett aussieht.
- Reine Dokumentationsänderung, kein Code betroffen.

## 2026-08-29 — WP-056: Handbuch-Abschnitt „Was ist elementar, was ist Kür?"

- Neuer Abschnitt A.11 in `docs/BENUTZERHANDBUCH.md`: elementare vs. optionale Sensoren,
  Aktoren und Software-Funktionen für ein sicheres, funktionierendes Grow-Ergebnis.
- Beantwortet nebenbei: Topfgewicht wird unterstützt (Sensor-Typ `weight`), zählt aber
  zu den optionalen Sensoren (Spec §7).
- Reine Dokumentationsänderung, kein Code betroffen.

## 2026-08-29 — WP-055: Feste Dashboard-Spalten statt zufällig wirkendem Grid

- Neue `.dashboard-layout`/`.dashboard-main`/`.dashboard-side`-Klassen (feste zwei
  Spalten: breit für Inhalt, schmal für Abgeleitet/Geräte/Status) ersetzen das
  `auto-fit`-Grid auf dem Dashboard — behebt eine uneinheitlich wirkende Kachel-Anordnung.
  `.grid` bleibt für die anderen sechs Seiten unverändert.
- Keine Backend-Änderung — voller Gate-Lauf unverändert grün.

## 2026-08-29 — WP-054: Identisches Layout und identische Farben wie AutoFlower

- Setzt WP-053 (farbige Kategorie-Akzente) per `git revert` zurück — auf ausdrücklichen
  Wunsch des Benutzers, keine Korrektur.
- Komplette Farbpalette durch die an `https://www.motherplant.io/#dashboard` gemessenen
  Werte ersetzt: Canvas `#f4f4f4`, Karten `#ffffff` mit weichem Schatten
  (`rgba(36,36,36,0.05) 0 4px 8px`) statt Rand-Elevation, Radius `12px`, Text `#242424`,
  Grün `#168a5b` als einzige chromatische Akzentfarbe.
- Schriftart zurück auf Geist (`frontend/app/layout.tsx`, `next/font/google`, selbst
  gehostet).
- Buttons neu geordnet: Standardknopf ist die weisse Ghost-Form (Rand statt Fläche),
  `.primary` ist die schwarze Fläche (`#101010`) — wie auf der echten Seite. Alle
  interaktiven Radien auf `9999px` (Pill) vereinheitlicht.
- Verbliebene Google-Blau-Reste (Fokusringe, ein Farbverlauf) auf Grün umgestellt.
- Funktionsfarben (`--ok`/`--warn`/`--crit`) bewusst eigenständig gehalten — die echte
  Seite kommt ohne Rot/Orange aus, dieses Betriebs-Dashboard braucht sie.
- Sidebar-Struktur unverändert, nur farblich mitgezogen.
- Keine Backend-Änderung — voller Gate-Lauf unverändert grün.

## 2026-08-29 — WP-052: Kontrast der Karten, Markenname und echtes Logo

- Karten-/Feld-Hintergrund (`--surface`) von `#ffffff` auf `#eef2f6` gedunkelt — auf dem
  `#f8fafd`-Canvas kaum unterscheidbar; abhängige Tonstufen proportional angepasst.
- Markenname in der Sidebar „motherplant" → „AutoFlower".
- Das handgezeichnete SVG-Logo durch das echte Logo von AutoFlower ersetzt
  (`frontend/public/motherplant-logo.jpeg`).
- Keine Backend-Änderung — voller Gate-Lauf unverändert grün.

## 2026-08-29 — WP-051: Modernes Google Material Design 3 / Workspace & Nest UI-Design

- Modernes Google Material Design 3 / Material You Designsystem für das Frontend (`frontend/app/globals.css`):
  - Ausgewogene, augenfreundliche Tonal Palette: Weicher Google-Canvas (`#f8fafd`), weiße
    M3-Karten mit feinen Konturen (`#e0e3e7`) und dezentem Elevations-Schatten (`0 1px 3px rgba(60,64,67,0.08)`).
  - Material 3 Navigation Drawer: Pill-Navigationsindikatoren (`#c2e7ff` / `#001d35`), Google Nest
    Status-Pille (`● local · v0.1.0`), Google Account Profilbereich mit Initialen-Avatar.
  - Google M3 Primary Blue (`#0b57d0`) als klarer Interaktionsanker, kombiniert mit harmonischem
    Botanical Forest Green (`#137333`) für natürliche Pflanzen-/Wachstums-Akzente.
  - Google Cloud Monitoring Farbpalette für Zeitreihendiagramme (`#e37400` Orange, `#1a73e8` Blau,
    `#9334e6` Lila, `#188038` Grün, `#12b5cb` Cyan) in `frontend/app/charts/page.tsx`.
  - Material Symbols Icon-Set (`frontend/components/Icons.tsx`) mit abgerundeter 1.75px-Geometrie.
- Schriftbild auf **Inter** umgestellt (`frontend/app/layout.tsx`), passend zu Google Sans / Roboto,
  weiterhin vollständig selbst gehostet über `next/font/google` (Local First, ADR-0001).
- `viewport.themeColor` auf `#f8fafd` aktualisiert.
- Keine Backend-Änderung — voller Gate-Lauf unverändert grün.

## 2026-08-29 — WP-050: Design der realen motherplant.io-Seite (ersetzt WP-049)

- Farbpalette von dunkel auf **hell** gedreht (`frontend/app/globals.css`), gemessen an
  der echten motherplant.io-Marketingseite: Canvas `#f4f4f4`, Karten weiss mit weichem
  Schatten (`0 4px 8px rgba(36,36,36,.05)`) statt Rand-Elevation, Grün `#168a5b` als
  einzige Akzentfarbe, schwarze (`#101010`) Pill-Buttons.
- Karten-Radius auf 12px, Navigations-Radius auf 8px angepasst (gemessene Werte).
- Schrift von Inter+Playfair Display auf **Geist** umgestellt (`frontend/app/layout.tsx`)
  — eine Schrift für Fliesstext und grosse Titel, kein Schriftartenwechsel mehr.
- `viewport.themeColor` auf `#f4f4f4`.
- Funktionsfarben (ok/warn/crit) neu abgestimmt auf die helle Palette; `--ok` fällt jetzt
  mit dem Marken-Grün zusammen.
- Sidebar-Struktur aus WP-049 unverändert übernommen — die reale Seite bietet dafür kein
  Vorbild.
- Keine Backend-Änderung — voller Gate-Lauf unverändert grün.

## 2026-08-29 — WP-049: Slash-Designsystem für die Oberfläche (ersetzt, siehe WP-050)

- Kopfzeilen-Navigation durch eine linke Sidebar ersetzt (`frontend/components/Chrome.tsx`):
  Markenblock, 15 Icon-Nav-Links (neu: `frontend/components/Icons.tsx`), Systemstatuszeile,
  Konto-Fusszeile mit Avatar und Abmelden-Knopf.
- Neue Farbpalette, Typografie und Formsprache (`frontend/app/globals.css`): Obsidian/Onyx-
  Oberflächen, Kupfer als einzige Akzentfarbe, keine Drop-Shadows, Pill-Form (9999px) für
  Buttons/Eingaben/Tags, 10px für Karten, 2px für Navigationselemente.
- Inter (UI) und Playfair Display (grosse Überschriften, freier Ersatz für die lizenzierte
  Ivy Presto) — selbst gehostet über `next/font/google`, kein Laufzeitaufruf an Google.
- Grow-Kopfzeile (`frontend/app/page.tsx`) auf `.page-head`/`<h1>`/`.sub`-Muster
  umgestellt; die übrigen 14 Seiten bekommen dieselbe Serifenschrift im Titel über eine
  `.growhead > span:first-child`-Regel, ohne dass jede Seite einzeln geändert wurde.
- Fix: `var(--bad)`/`var(--line)` waren nie definierte CSS-Variablen (`Delete.tsx`,
  `setup/page.tsx`) — korrigiert auf `var(--crit)`/`var(--border)`.
- Keine Backend-Änderung — voller Gate-Lauf unverändert grün.

## 2026-08-29 — WP-048: Umbenennung Growmatix → AutoFlower

- **Breaking Change:** Umgebungsvariablen-Präfix `GROWMATIX_*` → `MOTHERPLANT_*` — jede
  bestehende `.env`-Datei muss manuell angepasst werden, sonst greifen stillschweigend die
  Vorgabewerte.
- **Breaking Change:** Docker-Compose-Projektname `growmatix` → `motherplant` — neue,
  leere Docker-Volumes; bestehende `growmatix_*`-Volumes werden nicht automatisch
  übernommen und müssen bei Bedarf manuell migriert werden.
- **Breaking Change:** Plugin-Entry-Point-Schema `growmatix.drivers`/`.cameras`/
  `.notifiers`/`.sensor_types` → `motherplant.*` — Fremd-Plugins müssen ihre
  `pyproject.toml` anpassen.
- Fehler-Basisklasse `GrowmatixError` → `AutoFlowerError`.
- Beispiel-Plugin umbenannt: `examples/plugins/growmatix-example-relay` →
  `motherplant-example-relay` (inkl. Python-Paket `motherplant_example_relay`).
- npm-Paketname `growmatix-frontend` → `motherplant-frontend`, Seitentitel/Markenname in
  der Oberfläche auf „AutoFlower" geändert.
- GitHub-Repository umbenannt: `0x21co/Growmatix` → `0x21co/motherplant.io`.
- Keine Verhaltensänderung sonst — reine Umbenennung, voller Gate-Lauf danach unverändert
  grün (1682 Backend-Tests, 25 native Firmware-Tests, Frontend-Prüfungen).

## 2026-08-28 — WP-046: Endnutzer-Handbuch

- Neu: `docs/BENUTZERHANDBUCH.md` — vollständige Installations- und Bedienungsanleitung für
  den Anlagenbetreiber (kein Entwicklerdokument): Voraussetzungen, Docker-Erststart,
  Absicherung (Login/MQTT-Passwort/TLS), physischen ESP32-Node einrichten, Backup, laufende
  Wartung, alle Konfigurationsvariablen.
- Referenz jeder Oberflächen-Seite einzeln: jedes Feld, jeder Knopf, jede Fehlermeldung,
  jede Abhängigkeit zwischen Formularen.
- `docs/WORKPLAN.md`: WP-047 (Konfigurations-Assistent/Setup-Wizard) als TODO aufgenommen —
  vom Benutzer für später gewünscht, noch nicht spezifiziert.

## 2026-08-28 — WP-039b: Signiertes Firmware-Rollout über MQTT (ADR-0018)

- Firmware-Releases werden beim Registrieren mit ECDSA (P-256, `cryptography`) signiert —
  `scripts/firmware_key.sh` erzeugt ein eigenes Schlüsselpaar, getrennt von der TLS-CA. Ohne
  Schlüssel entsteht kein Release (503, kein Ausnahme-Schalter).
- Neuer Endpunkt `POST /nodes/{node_id}/ota` stösst den Rollout per MQTT
  (`grow/{grow}/node/{node_id}/ota`) an — Vertrag in `docs/MQTT.md`.
- Neue Endpunkte `GET /firmware/releases/{id}/binary` (unauthentifiziert, die Signatur ist
  die Sicherheitsgarantie) und `GET /firmware/signing-key` (öffentlicher Schlüssel als Hex
  und PEM).
- `firmware/esp32/src/ota.cpp`: prüft die Signatur, bevor die Datei geladen wird, streamt
  den Download mit laufender SHA-256-Prüfung, lässt jeden Fehlerpfad die laufende Firmware
  unangetastet (`Update.abort()`, nie `Update.end()` vor bestandener Prüfung).
- `ParseOtaCommand` (`core/mqtt_codec.cpp`) nativ getestet, 4 neue Fälle.
- Bündelt WP-038d (signierte Firmware-Updates).

## 2026-08-28 — WP-035: Home-Assistant-Integration über MQTT Discovery

- `HomeAssistantBridge`: Discovery für Sensoren (`sensor`) und Geräte (`number`/`switch`,
  gruppiert je Grow), eigener Themenbaum `motherplant/ha/...`.
- Schaltbefehle aus Home Assistant laufen ausschliesslich über `ActuationGateway.apply()` —
  derselbe Weg wie die eigene Oberfläche (ADR-0004), live per Audit-Eintrag verifiziert.
- Sensoren nutzen Home Assistants `expire_after` (aus `Sensor.stale_after_s`); Geräte eine
  eigene Verfügbarkeitsmeldung aus `DeviceHealthChanged`.
- Vorgegeben aus (`MOTHERPLANT_HOME_ASSISTANT_ENABLED=false`), wie bei Ollama.
- Beantwortet die in WP-033d offen gelassene „wo hängt eine Integration sich ein"-Frage
  konkret, mit einem echten Konsumenten statt einer vorgezogenen Abstraktion.

## 2026-08-28 — WP-038c2: TLS für die Oberfläche (ADR-0017)

- nginx als opt-in Reverse Proxy (`docker compose --profile tls up proxy`) terminiert TLS
  vor dem Frontend — dieselbe CA wie MQTT-TLS (WP-038c1).
- Zertifikat-Dateien entscheiden, nicht eine Variable, wie beim MQTT-Listener.
- WebSocket-Upgrade explizit durchgereicht — live geprüft, dass die Realtime-Schicht
  (WP-016a/b) durch den Proxy weiter funktioniert.
- Caddy verworfen: automatisches ACME-HTTPS wäre unerwünschtes Standardverhalten ohne
  öffentliche Domain (ADR-0001).

## 2026-08-28 — WP-037c2: Entferntes Backup-Ziel S3 (ADR-0016)

- Eigener, schlanker S3-Client mit AWS-SigV4-Signierung über `httpx` — kein `boto3`
  (32 MB gemessen, für drei gebrauchte HTTP-Methoden der falsche Handel).
- Signatur gegen die AWS-Dokumentation geprüft (unabhängige Referenzrechnung in den Tests),
  dabei zwei echte Fehler gefunden und behoben (Header-Grossschreibung, sync-Datei-Handle an
  einen Async-Client).
- Nur verschlüsselte Backups werden hochgeladen; keine Ausnahme.
- Monatliche Kostenobergrenze ist Pflicht, sobald ein Bucket konfiguriert ist — gegen die
  tatsächliche Bucket-Grösse geprüft, nicht gegen einen Zähler im Prozess.
- `GET /health` zeigt immer, was mit dem entfernten Ziel passiert ist.
- `backup_cli.py fetch-s3` für den Restore-Pfad.

## 2026-08-28 — WP-036c: Grow Report als PDF

- `analytics/report_pdf.py` (reportlab, 8,7 MB im Image, Teil des Basis-Images — gemessen
  gegen WeasyPrint/Browser-im-Container wie bei ffmpeg/pyarrow).
- `GET /export/{id}/report.pdf`: fester Stand des §41-Reports zum Downloadzeitpunkt.
- Kennzahlen, Durchschnittswerte, Klimastabilität je Phase, Eingriffe, `missing`-Gründe.
- Download-Link auf der Dashboard-Report-Karte.

## 2026-08-28 — WP-040: Umlaute in Docstrings und Kommentaren

- `scripts/fix_umlauts.py`: ersetzt ASCII-Umschriften (ae/oe/ue) ausschliesslich in
  Kommentaren und Docstrings, nie in Laufzeit-Strings — token-basiert, mit einer geprüften
  106-Wort-Ausschlussliste (bauen, Quelle, Dauer, steuern, bequem, Parquet, aktuell, Request,
  True, ValueError u. a. enthalten die Buchstabenfolge, ohne Umschrift zu sein).
- ~885 Fundstellen im Backend korrigiert, alle von Hand geprüft, keine pauschale Ersetzung.
- Fünf vorbestehende ss-statt-ß-Stellen nebenbei gefunden und korrigiert (u. a. zwei in
  tatsächlichen Nutzermeldungen).

## 2026-08-28 — WP-039c: Plattform-Update-Pfad (ADR-0015)

- Widerspruch zwischen Spec §59 („Migrationen automatisch") und der bestehenden
  Design-Entscheidung gegen unbeaufsichtigte Migrationen aufgelöst: „automatisch" heisst ein
  einziger dokumentierter Befehl, ausgelöst von einem Menschen.
- Update- und Downgrade-Pfad in `docs/DEVELOPMENT.md` dokumentiert.
- Alle 21 Migrationen gegen eine isolierte Wegwerf-Datenbank durchgetestet: hoch, runter,
  wieder hoch — ohne Fehler.

## 2026-08-28 — WP-039a: Firmware-Release-Katalog und Update-Anzeige

- `FirmwareRelease`-Katalog je Node-Typ (`target`), Binärdatei in der Datenbank.
- `Node.available_firmware` (nie geschrieben, seit WP-019 tot) entfernt und durch einen
  Live-Vergleich zwischen `Node.firmware_version` und dem Katalog ersetzt.
- Versionsvergleich gibt `None` statt zu raten, wenn eine Version nicht rein numerisch ist.
- `POST/GET/DELETE /firmware/releases`, admin-pflichtig, ESP32-Magic-Byte am Inhalt geprüft.
- Neue Oberfläche `/firmware`: Nodes mit Firmware-Stand, „Update verfügbar", Release-Verwaltung.
- `api.deps.require_admin` zentralisiert (vorher nur in `grows.py`).

## 2026-08-28 — WP-027b: Sensor-Publish, Aktor-Kanäle, MQTT-TLS für den Grow Node

- MQTT-Nutzlasten-Codec (`core/mqtt_codec.h/.cpp`) nativ testbar wie die Fail-Safe-Logik:
  Messwert-/Status-/Gerätezustands-Payload bauen, alle drei Schaltbefehl-Formen parsen.
- HAL-Anbindung (`src/`, `include/*.h.example`): WiFi, MQTT optional über TLS, DHT22-Sensor,
  GPIO/PWM/0–10-V-Aktor-Kanäle, `esp_task_wdt` als Hardware-Watchdog.
- Realer PlatformIO-Build für `esp32dev` gemessen: Flash 60,8 %, RAM 13,8 % — kein blosses
  „sollte kompilieren".
- WP-027 damit vollständig DONE (027a und 027b).

## 2026-08-28 — WP-027a: Fail-Safe-Kernlogik für den Grow Node

- ADR-0014: PlatformIO/C++17, Fail-Safe-Kernlogik strikt von der Hardware-Anbindung getrennt.
- `FailSafeController` aktiviert nach 60 s ohne Hub-Heartbeat das Fallback-Profil aus §36.
- `LocalLightTimer` für den lokalen Lichtplan im Fallback-Fall, auch über Mitternacht hinweg.
- Neun native Tests ohne Zielhardware, eingebunden in `scripts/check.sh` über ein gepinntes
  Docker-Image.
- WP-027 dafür in 027a (diese Kernlogik) und 027b (Sensor-/Aktor-/MQTT-TLS-Anbindung) geteilt.

## 2026-08-28 — WP-026: gewichtete Mehrzieloptimierung

- Persistentes, opt-in Optimierungsprofil je Grow mit vier Gewichten, deren Summe 100 % ist.
- Kandidatenbewertung für Klimastabilität, Energie, relativen Lärm und Geräteverschleiss.
- Fehlende Energiegrundlage wird aus der Bewertung entfernt und sichtbar ausgewiesen.
- Optimierung schwächt nur bestehende PID-/Twin-Vorschläge ab; Safety und Gateway bleiben.
- Neue Oberfläche `/optimization` mit Quellen, Energiebasis und validierter Gewichtung.

## 2026-08-28 — WP-025: grow-spezifischer Digital Twin

- Robustes Wirkungsmodell je Grow, Gerät und Temperatur/Feuchte/VPD aus dem Audit Log.
- Strukturierte Memory mit Stichproben, Streuung, Unsicherheit, Zeitraum und Modellversion.
- Neue Aktionen werden gegen die gelernte Erwartung statt nur gegen die Faustregel bewertet.
- Adaptive PID-Vorschläge als begrenzter Feed-forward vor dem bestehenden Safety-/Gateway-Pfad.
- `/digital-twin` zeigt aktuellen Zustand und gelernte Wirkungen; Simulatornachweis enthalten.

## 2026-08-28 — WP-024: belegbarer Grow-Assistent

- /api/v1/ai/ask beantwortet die sechs Fragen aus Spec §32 aus strukturierten Daten.
- Jede Antwort enthält Quellenreferenzen, Zeitpunkte und die tatsächlich verwendeten Werte.
- Auswertungen für Gerätebegründung, Änderungen, Nachtprobleme, Stabilität, Energie und VPD.
- Neue Oberfläche /assistant mit Beispiel-Fragen und aufklappbaren Belegen.
- Fragen gelten im Rollenmodell als Lesezugriff; Viewer dürfen sie stellen.

## 2026-08-28 — WP-022: begrenzte AI-Werkzeuge und Coordinator

- Exakt sechs strukturierte Werkzeuge aus Spec §33 mit geschlossenen Eingabeschemas.
- Aktuelle Umgebung, Historie, Geraetezustand und Grow-Ereignisse als Lesezugriffe.
- Empfehlung und Geraeteaenderung werden nur als offene Vorschlaege persistiert.
- Schreib-Tools respektieren Autonomie-Level 0–1 und haben keinen Treiber-/Gateway-Zugriff.
- Coordinator verbindet offene Insights, statistische Prognosen und Assistant-Kontext;
  Betrieb ohne LLM bleibt gueltig.

## 2026-08-28 — WP-034: AI-Provider und lokale Vorgabe

- Anbieterunabhaengiger `AIProvider` mit `analyze`, `recommend`, `explain`, `summarize`.
- HTTP-Adapter fuer Ollama, OpenAI, Anthropic und Gemini ohne zusaetzliche Provider-SDKs.
- Provider je Aufgabe konfigurierbar; versionierte Prompts im Repository.
- Ollama als Vorgabe und optionaler Compose-Dienst im Profil `ai`; Plattformstart ohne
  Provider bleibt voll funktionsfaehig.
- `/health` nennt jede aktive Anbieterzuordnung und warnt bei fehlendem Cloud-API-Key.

Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/),
Versionierung nach [SemVer](https://semver.org/lang/de/).

## [Unreleased]

### Hinzugefügt
- WP-038c1: **MQTT über TLS** (Spec §58, Entscheidung F-007) — `scripts/certs.sh` erzeugt eine
  eigene kleine CA plus Serverzertifikat mit den passenden Namen (`HOSTS=` für feste Adressen).
  Eine CA und nicht ein Einzelzertifikat, weil sonst jedes Gerät bei jedem Ablauf wieder
  angefasst werden muss.
- WP-038c1: Der Broker bietet **8883 zusätzlich zu 1883** an, sobald Zertifikate in `certs/`
  liegen — nicht anstelle. Ein Broker, der nur noch TLS annimmt, lässt jeden Node verstummen,
  der die CA noch nicht kennt, und das sieht aus wie ein Ausfall statt wie eine Umstellung.
  1883 zu schliessen ist eine Entscheidung des Betreibers.
- WP-038c1: Der Hub wird mit **einer** Variable umgestellt (`MQTT_TLS=8883` — der Wert *ist*
  der Port), damit Port und Zertifikat nicht auseinanderlaufen. `GET /health` schreibt `· TLS`
  dazu und warnt umgekehrt, wenn Zugangsdaten **ohne** TLS benutzt werden: die gehen dann im
  Klartext über das Netz.
- WP-038c1: `MOTHERPLANT_MQTT_TLS_INSECURE` für eine Adresse, die nicht im Zertifikat steht —
  verschlüsselt, aber ungeprüft, mit welchem Server. Wird bei **jedem** Verbindungsaufbau
  protokolliert, weil das der Schalter ist, den man nach dem Debuggen vergisst.
- WP-037c1: **Backups verschlüsseln** (Spec §65, Entscheidung F-006) — GnuPG als Systempaket
  (27 Pakete, 22 MB im Image), zwei Betriebsarten: öffentlicher Schlüssel (die Anlage kann ihre
  Backups dann **nicht** prüfen und sagt das) oder Passphrase (vollständig prüfbar, Schlüssel
  liegt daneben). Beide gleichzeitig ist ein Fehler mit Text.
- WP-037c1: **Ein unverschlüsseltes Manifest neben der Datei** trägt deren Prüfsumme — damit
  ist Beschädigung ohne Schlüssel erkennbar, der häufigste Fall von „unlesbar". Es verrät
  Metadaten, keinen Inhalt, und sagt das selbst.
- WP-037c1: Reihenfolge **schreiben → prüfen → verschlüsseln** (die Prüfung liest die
  Klartextdateien). Scheitert das Verschlüsseln, bleibt das Klartext-Backup stehen und der
  Fehler steht in `/health`.
- WP-037c1: `GET /health` schreibt bei jedem Aufruf dazu, wie gesichert wird. Zwei neue
  CLI-Kommandos: `encrypt` und `check-encrypted`.
- WP-033c: **Sensor-Typen als Plugin** (Spec §7, §60) — ein Plugin bringt Zeilen mit, keinen
  Code; angelegt wird beim Start, was fehlt. Migration 0017 (`sensor_type.source`).
- WP-033c: **Ein Plugin schlägt vor, es setzt nicht durch.** Was schon da ist, bleibt — sonst
  setzt ein Update eine Anpassung still zurück, die jemand für seinen Sensor gemacht hat.
  Konflikte zwischen zwei Plugins stehen im Log und in `GET /plugins`.
- WP-033c: `GET /plugins` zeigt jetzt **vier** gebaute Arten (Gerät, Kamera, Zustellkanal,
  Sensor-Typen); die ziehende Sensor-Quelle ist als WP-033e abgetrennt.
- WP-038b: **MQTT-Zugangsdaten** (Spec §58) — `MQTT_PASSWORD` setzen, und der Broker legt eine
  Passwortdatei an und lehnt anonyme Verbindungen ab; der Hub meldet sich mit denselben Werten
  an. Vorgegeben bleibt es anonym, damit eine frische Installation läuft — und `/health` sagt
  es. **TLS fehlt weiterhin** (WP-038c): die Zugangsdaten gehen im Klartext über das Netz.
- WP-033b: **Zustellkanäle als Plugin** (Spec §38, §60) — Kanäle melden sich über denselben
  Plugin-Kern an wie Geräte- und Kameratreiber. Migration 0016, fünf Endpunkte unter
  `/notifications`, ein mitgelieferter Webhook-Kanal, Filter nach `min_severity`.
- WP-033b: **`POST /notifications/channels/{id}/test`** — ein Zustellweg, der nie ausprobiert
  wurde, ist eine Vermutung. Erfolg und Fehler landen an denselben Feldern, die auch ein
  echter Alarm füllt.
- WP-033b: **Geheimnisse gehen nicht wieder hinaus**, auch nicht gekürzt (§58). Fehlertexte
  werden redigiert — bei einem Slack-Webhook ist der Pfad das Geheimnis.
- WP-033b: Kanäle stehen in einer **eigenen Tabelle**, nicht in den Sicherheitsgrenzen. Der
  bestehende Weg über `alerts.webhook_url` bleibt gültig.
- WP-044: **Aufbewahrung von Bildern** (Spec §26, §41, ADR-0009) — `GET`/`POST
  /images/retention` (Vorschau und Vollzug aus derselben Rechnung), ein Lauf viermal am Tag,
  und `bilder` in `GET /health` mit Platzbedarf und Frist.
- WP-044: **Die Vorgabe löscht nichts** (`MOTHERPLANT_IMAGE_RETENTION_DAYS=0`). Mit Frist bleiben
  trotzdem: Referenzbilder, Handaufnahmen, alles an einem Ereignis — und **ein Bild je
  Kalendertag und Kamera**, damit ein Timelapse nicht leer wird. Der Kalendertag ist Ortszeit.
- WP-044: **Erst die Zeile, dann die Datei.** Von zwei unvollständigen Zuständen ist der
  harmlosere zu wählen: eine Datei ohne Zeile kostet Platz und ist auffindbar, eine Zeile ohne
  Datei ist ein kaputtes Bild.
- WP-031b: **Rollen je Endpunkt** (§57) — Sicherheitsgrenzen und Einrichtung verlangen
  `admin`, der Alltag bleibt beim `operator`. Der Autonomie-Level wird im Endpunkt geprüft,
  weil sein Pfad auch den Namen eines Grows ändert.
- WP-031b: **Anmeldemaske in der Oberfläche** — sie ersetzt die Seite statt darüberzuliegen,
  legt beim ersten Mal den Owner an und nennt fehlendes HTTPS dort, wo das Passwort
  eingegeben wird. Kopfzeile mit Name, Rolle und Abmelden; Benutzerverwaltung in der
  Einrichtung, nur für einen Owner.
- WP-031a: **Lokale Anmeldung** (Spec §57, §58, ADR-0013) — Benutzer mit vier Rollen,
  Anmeldung, Abmeldung, Passwortwechsel, Benutzerverwaltung. Migration 0015, neun Endpunkte
  unter `/auth`. **Vorgegeben abgeschaltet** (`MOTHERPLANT_REQUIRE_AUTH`), wie die Node-Tokens;
  ein falsches Sitzungstoken wird trotzdem immer abgelehnt.
- WP-031a: **PBKDF2 mit 600 000 Runden** aus der Standardbibliothek, keine neue Abhängigkeit.
  Gemessen: 57 ms im Container. Warum nicht argon2 und was der Verzicht kostet: ADR-0013.
- WP-031a: **Sitzungen in der Datenbank, kein JWT** — „abmelden" muss bei einer Anlage, die
  Lampen und Pumpen schaltet, sofort wirken. `logout-everywhere` für verlorene Geräte; ein
  Passwortwechsel beendet ebenfalls alle Sitzungen.
- WP-031a: **Der erste Benutzer wird ohne Anmeldung angelegt und ist `owner`** — sonst käme
  niemand hinein, und ein Standardpasswort im Repository verbietet §58.
- WP-031a: `/health` und `/auth/status` weisen aus, ob eine Anmeldung verlangt ist. Der
  gefährlichste Fall ist nicht eine offene Anlage, sondern eine, die man für geschlossen hält.
- WP-023c: **Autonomie-Level 4 und 5** (Spec §3) — `autopilot()` führt offene Empfehlungen
  selbst aus, Aktor `ai`, im Takt der Insight-Analyse. Dazu ein Formular für die erlaubten
  Bereiche je Gerät in der Einrichtung.
- WP-023c: **Ohne gesetzten Bereich handelt die Anlage auf Level 4 nicht.** §3 nennt
  „innerhalb definierter Wertebereiche" — das Wort *definiert* ist die Bedingung, sonst wäre
  die Stufe ohne Inhalt. Auf Level 5 reichen die allgemeinen Grenzen (§10, §34).
- WP-023c: **Eine Aktion, die begrenzt werden müsste, wird nicht ausgeführt** — begrenzt
  schaltet sie etwas anderes, als die Empfehlung sagt.
- WP-023c: **Eine Empfehlung, die niemand ansieht, wird nicht nachträglich ausgeführt.** Es
  gilt die Frist der Aktion; danach entsteht beim nächsten Lauf eine neue, wenn die Lage noch
  dieselbe ist.
- WP-023c: `ALLOWED_TRANSITIONS` sagt, was möglich ist, `user_transitions` was ein **Mensch**
  wählen darf. `new` → `executed` ist dem Autopiloten vorbehalten — als Knopf angeboten wäre
  es ein 409.
- WP-023b: **Autonomie-Level 3** (Spec §3) — aus einer angenommenen Empfehlung wird eine
  Aktion: `POST /recommendations/{id}/execute`, ausgeführt **ausschliesslich** über das
  Actuation Gateway (ADR-0004), dazu „Freigeben & ausführen" in der Karte. Migration 0014.
- WP-023b: **Der Aktor im Protokoll ist `user`** — wer freigibt, hat entschieden; die Anlage
  hat vorbereitet (§56). Damit gilt dieselbe Sicherheitsprüfung wie für jeden Handgriff.
- WP-023b: **Die Aktion hat eine eigene Frist** (`valid_until`). Die Blindflug-Sperre nimmt
  Menschen aus (§35) — hier gibt der Mensch aber eine Zahl frei, die er nicht selbst gerechnet
  hat. Abgelaufen wird nicht geschaltet.
- WP-023b: **`successful` wird gemessen, nicht behauptet** (§55, §51): die Wirkungsmessung
  bewertet den Audit-Eintrag, `settle` überträgt das Urteil. `low` bleibt beim Menschen.
- WP-023a: **Empfehlungen** (Spec §55, §31, §3 Level 2) — die Anlage schlägt Handlungen vor:
  `GET`/`POST /recommendations`, `accept`, `reject`, `outcome`, `levels`, dazu eine
  Dashboard-Karte und ein Lauf alle zehn Minuten nach der Insight-Analyse. Migration 0013.
- WP-023a: **Ohne Sprachmodell.** Das Beispiel, mit dem §31 die Empfehlung erklärt, ist aus
  Nacht-Feuchte (§30) und Wirkungsmessung (§51) herleitbar — live geprüft: aus sechs gemessenen
  Nächten entsteht wörtlich „Abluft 15 Minuten vor Lights-Off hochfahren", mit Zielbereich,
  erwartetem Peak, Risiko und gerechneter Konfidenz.
- WP-023a: **Der Statusfluss aus §55 wird durchgesetzt** — ein Sprung von `new` auf
  `successful` ist ein 409 mit den möglichen Zielen im Text. Ein Erfolg ohne Ausführung wäre in
  der Auswertung nicht von einem echten zu unterscheiden. `next_states` geht mit hinaus, damit
  die Oberfläche die Regel nicht nachbaut.
- WP-023a: **Level 0 und 1 erzeugen keine Empfehlungen** (§3), als Bedingung an der Quelle.
  `GET /recommendations/levels` erklärt die dann leere Antwort.
- WP-021c: **Prognose in der Oberfläche** (Spec §30, §55) — Prognoseband im Verlauf
  (gestrichelt rechts einer Trennlinie, Band = gemessener Fehler, mit dem Horizont breiter)
  und eine Karte auf dem Dashboard mit Nacht-Feuchte.
- WP-021c: **„Güte nicht gemessen" statt „± 0"** — ohne Backtest zeigt die Karte den Satz und
  einen Knopf, der ihn anstösst; im Chart fehlt das Band. Ein Band der Höhe null sähe aus wie
  Fehlerfreiheit.
- WP-021b: **Erwartete Nachtfeuchte** (Spec §30, §31) — `GET /forecast/night-humidity`.
  Bewusst kein Trendverfahren: der Sprung nach Lights-Off steht in keiner Vorgeschichte der
  letzten zwanzig Minuten. Gerechnet wird mit der Vorgeschichte **derselben Tageszeit**, der
  Anstieg je Nacht über Median und MAD. §31 nennt die Form wörtlich, also ist der Anstieg die
  Aussage und der absolute Wert daraus abgeleitet.
- WP-021b: **Erwartete Geräteausgabe** — `GET /forecast/expected-output`. Die Regeln werden
  gegen die prognostizierte Lage durchgerechnet; **nichts wird geschaltet und kein
  Reglerzustand geschrieben**. Was die Vorschau nicht kann, steht als `limits` in jeder
  Antwort: die Kette der Eingriffe wird nicht fortgerechnet, dafür gibt es die Simulation (§43).
- WP-021a: **Prognose** (Spec §30) für Temperatur, Feuchte, CO2 und VPD auf 15/30/60 min.
  `GET /forecast`, `POST /forecast/backtest`. Jede Prognose geht mit ihrer **gemessenen**
  Güte hinaus — oder mit dem Hinweis, dass noch keine gemessen ist.
- WP-021a: Der Maßstab ist **Persistenz** („der Wert bleibt, wie er ist"). Skill
  `1 - mae/baseline_mae` steht in der Antwort, dazu `better_than_baseline`: ein Verfahren mit
  negativem Skill hat nichts beigetragen.
- WP-021a: **Der Gewinn liegt im geglätteten Stand, nicht im Trend** — gemessen, nicht
  erwartet. Persistenz wiederholt den letzten Rohwert samt Rauschen; die Ausgleichsgerade
  nicht. Der gemessene Trend fliesst nur zu einem Viertel und gedämpft ein, weil seine
  lineare Verlängerung auf allen Horizonten schlechter ist als Persistenz.
- WP-021a: `forecast_metric` (Migration 0012) hält die gemessene Güte je Grow, Messgrösse und
  Horizont — der Weg, `DAMPING` und `TREND_GAIN` mit den Daten einer echten Anlage
  nachzurechnen statt mit Simulationsdaten.
- WP-021a: Ein **Lichtwechsel im Horizont** wird genannt, nicht herausgerechnet.
- WP-020b: **Insights aus Wirkung und Energie** (Spec §29, §51) — damit sind alle vier Muster
  aus §29 gebaut. Ein Gerät, das schaltet, ohne dass sich etwas ändert, und ein Verbrauch, der
  seit drei Tagen über dem üblichen liegt.
- WP-020b: Der Wirkungs-Detektor **rechnet nichts nach** — er zählt am Audit Log, was die
  Wirkungsmessung (§51) dort bewertet hat. Zwei Stellen, die „hat das gewirkt?" beantworten,
  widersprechen sich irgendwann. `counterproductive` zählt mit und wird eigens genannt: die
  Messgrösse ging in die *falsche* Richtung, das ist der interessanteste Fall.
- WP-020b: Der Energie-Detektor vergleicht **Tagesdurchschnitte** (3 Tage gegen 14), nicht
  Summen. Schwelle Faktor 1,3 — darunter ist es Wetter. Untergrenze 0,05 kWh, weil von 0,01
  auf 0,02 eine Verdoppelung und keine Nachricht ist. Geschätzte Energie zählt mit und sagt
  es: gemessen ist dann die Laufzeit, nicht der Verbrauch.
- WP-020b: Ein **Phasenbeginn im Vergleichszeitraum** wird genannt, nicht herausgerechnet —
  sonst wäre nach jedem Wechsel zwei Wochen Stille, genau in der Zeit, in der sich am meisten
  ändert.
- WP-020a: **Insights** (Spec §29) — die Anlage bemerkt ungewöhnliche Muster: eine
  Messgrösse, die sich schneller ändert als in diesem Grow üblich, und zwei Sensoren
  derselben Grösse, die auseinanderlaufen. `GET /insights`,
  `POST /insights/analyse`, `POST /insights/{id}/acknowledge`, dazu die Dashboard-Karte
  „Aufgefallen" und ein Lauf alle zehn Minuten.
- WP-020a: **Ein Insight handelt nicht.** Er ist eine Beobachtung auf Autonomie-Level 1
  (§3); der Weg zur Aktion führt über Empfehlungen (§31) und die Autonomie-Level.
- WP-020a: Was „normal" ist, ist die Vorgeschichte **dieses** Grows — **Median und MAD**
  statt Mittelwert und Standardabweichung, weil letztere von genau den Spitzen aufgebläht
  wird, die gesucht werden. Ohne Streuung in der Vorgeschichte gilt eine Faktor-Regel, und
  ohne jede Bewegung gibt es **keine Aussage**.
- WP-020a: Jeder Insight trägt seine **Belege** (§55): aktuelle Rate, das Übliche, die
  Streuung, die angewandte Regel, die Zahl der Vergleichswerte. „Feuchte steigt ungewöhnlich
  schnell" ohne Zahlen ist eine Behauptung.
- WP-020a: Ein anhaltender Zustand ist **ein** Insight (`occurrences`, `first_seen_at`) — die
  Lehre aus WP-042, diesmal von Anfang an. Was nicht mehr auffällt, wird geschlossen, nicht
  gelöscht.

### Behoben
- WP-038c1: Eine falsche Zertifikatsangabe schaltet **nicht** die Anlage ab (Local First, §2):
  der Hub startet ohne MQTT weiter, und der Grund steht in `/health` statt alle paar Sekunden
  im Reconnect-Loop. Ohne das hätte ein Tippfehler in einem Pfad Oberfläche, HTTP-Ingest und
  Steuerung mitgenommen.
- **Eine doppelte Spalte, gefunden im Frischtest:** `sensor_type.source` (Migration 0017) sagte
  dasselbe wie `is_builtin` und `plugin`, die es seit dem ersten Datenmodell gibt. Migration
  0018 nimmt sie zurück.
- **Ein Start ohne Migrationen sagt jetzt, was zu tun ist** (`SchemaMissingError`) statt einen
  sechzig Zeilen langen Traceback zu werfen.
- **Der lokale Alarmkanal war seit WP-014 kaputt.** `log.info("Alert", extra={"message": …})`
  — `message` ist in `LogRecord` reserviert, und `logging` wirft dort. Jede Zustellung
  scheiterte still; sichtbar war es nur in `notified_channels` als „failed: KeyError".
  Derselbe Fehler hatte in WP-023a den Fehlerbehandler getroffen.
- **Der Riegel liegt jetzt im Logger selbst** (`core.logging._SafeLogger`): ein reservierter
  Feldname wird umbenannt statt zu werfen, für jeden Aufrufer. `safe_extra()` gab es vorher
  schon — es hat nichts genützt, weil man daran denken muss.
- **Die Anmeldepflicht sperrte den ersten Benutzer aus.** Der Endpunkt lässt ihn ohne
  Anmeldung anlegen, die Middleware wies den Aufruf aber vorher mit 401 ab — eine frisch
  aufgesetzte Anlage war nach dem Einschalten der Pflicht nicht mehr erreichbar. Die Bedingung
  steht jetzt an einer Stelle und gilt für beide Schichten.
- **Die Tabellenliste im Testaufräumen war handgeschrieben und veraltet** (`recommendation`,
  `forecast_metric` fehlten). Daten aus einem Test standen im nächsten. Sie kommt jetzt aus
  `Base.metadata`.
- **Das Sicherheitsformular hätte die Gerätebereiche still gelöscht.** `PUT /safety/{grow}`
  ersetzt vollständig (bewusst, §35), das Formular sendete nur seine eigenen Felder — nach
  einem Klick auf „Übernehmen" wären `device_ranges` und das Notfall-Halten weg gewesen.
- **Zwei Quellen für den aktuellen Geräteausgang.** Der Vorschlag las `device_output` (die
  Zeitreihe für Charts) und nannte 60 %, während das Gerät auf 35 % stand; das Gateway liest
  `device_state`. Jetzt beide dieselbe Quelle.
- **Ein Test, der vom Kalender abhing.** Die HTTP-Tests aus WP-023a verankerten ihre Daten an
  einer festen Uhr, die App rechnet mit der echten — am Folgetag fehlte eine Nacht im Fenster
  und die Tests wurden rot, ohne Codeänderung.
- **Jeder Domain-Fehler wurde zu einem 500 ohne Text.** Der Fehlerbehandler in `api/main.py`
  gab `exc.to_dict()` als `extra` an den Logger, und `message` ist ein reservierter Name in
  `LogRecord` — `logging` wirft dort `KeyError`, *im Behandler*. Der Behandler war damit seit
  seiner Entstehung toter Code; aufgefallen, als WP-023a als erster Endpunkt einen
  `AutoFlowerError` durch die HTTP-Schicht warf (alle 409er davor waren `HTTPException`).
- **Markdown-Sternchen in Benutzertexten** (Insight-Meldung aus WP-020b, Empfehlungstext aus
  WP-023a). Die Felder gehen unverändert auf einen Bildschirm.

### Geändert
- WP-021b: `baseline_of` nimmt jetzt `minimum` — die Untergrenze gehört zur **Bedeutung** der
  Werte, nicht zur Rechnung: 30 Stundenmittel sind eine Vorgeschichte, 30 Nächte wären ein
  Monat Wartezeit. Vorher lieferte die Nacht-Feuchte still `None`.
- WP-021b: Der Lichtplan wird in **Ortszeit** gelesen, nicht in UTC (zwei Stunden Unterschied
  in Mitteleuropa im Sommer), und „welche Phase läuft" entscheidet `grow.queries.current_phase`
  statt einer zweiten, fast gleichen Abfrage.
- WP-020b: `MEASUREMENT_KINDS` heisst `CHECKED_KINDS` — der alte Name behauptete, es gehe nur
  um Messwerte. Ein Test hält die Menge mit `set(InsightKind)` gleich: eine Art, die dort
  fehlt, würde von keinem Lauf geschlossen und blieb ewig offen.
- **WP-020a: der Grow-Report rechnet die Durchschnittswerte aus den Rohdaten** statt aus
  `measurement_1h`. Eine Aggregation materialisiert bis zu einem Wasserzeichen, und
  nachträglich eingefügte Zeilen davor sind unsichtbar, bis der nächste Refresh läuft — in
  der Testreihe fand ein Test dadurch seine eigenen Messwerte nicht mehr. Gemessen: 145 ms
  für 518.000 Zeilen. Für den festen Stand eines Grows zählt Richtigkeit mehr als 140 ms.

### Hinzugefügt
- WP-036b: **Der ganze Grow in einer Datei** — `GET /export/{grow}/archive.zip` mit Manifest,
  allen Tabellen und den **Bildern**. Das ist §75 wörtlich genommen; vorher waren es sechs
  Downloads und die Bilder gar nicht. Das Archiv entsteht über einen nicht rückspulbaren
  Strom, Texte komprimiert, Bilder nicht (PNG und JPEG sind es schon).
- WP-036b: **Parquet, optional wie ffmpeg** — `GET /export/{grow}/{tabelle}.parquet`.
  Gemessen kostet `pyarrow` 197 MB im Image (Basis 148 MB); ist es da, erscheint der Knopf,
  ist es nicht da, sagt der Endpunkt warum (503). Das Schema kommt aus den **Spaltentypen**,
  damit eine Spalte, die im ersten Block nur `null` enthält, ihren Typ behält.

### Behoben
- **WP-036b: zwei Fallen im Puffer, der die ZIP-Bytes weitergibt.** `__len__` machte den
  leeren Puffer *falsy*, und `zipfile` prüft `if not self.fp` — das Archiv scheiterte mit
  „already closed", bevor ein Byte geschrieben war. Und `tell()` muss **alle je
  geschriebenen** Bytes zählen: mit der Puffergrösse zeigten nach dem ersten `drain()` alle
  Offsets auf den Anfang, die Datei war 38 KB gross, `testzip()` sagte „in Ordnung" und
  `namelist()` war leer.

### Hinzugefügt
- WP-037b: **Die Anlage sichert sich selbst, zyklisch** (Spec §65, §1) — Standard an, alle
  24 h, sieben Backups behalten. Ein Backup, das jemand von Hand starten muss, ist auf einem
  Gerät ohne Betreuung keins.
- WP-037b: **`GET /health` nennt das Alter des letzten Backups.** Ein Zeitplan, der still
  ausgefallen ist, sieht genau wie einer aus, der läuft — ohne diese Zeile wäre §65 nur zur
  Hälfte erfüllt. Älter als zweimal das Intervall heisst `degraded`.
- WP-037b: Aufbewahrung (`MOTHERPLANT_BACKUP_KEEP`, Standard 7). `keep = 0` wird als 1
  behandelt: eine Konfiguration, die alle Backups löscht, wäre schlimmer als eine volle
  Platte. Ein Ordner ohne Manifest zählt nicht als Backup und verdrängt kein echtes.
- WP-037b: **Platzprüfung vor dem Schreiben** (`MOTHERPLANT_BACKUP_MIN_FREE_GB`, Standard 2).
  Ein Backup, das die Platte füllt, nimmt die Anlage mit — der einzige Fall, in dem eine
  Schutzfunktion den Schaden anrichtet.
- WP-037b: `backup_cli.py restore` spielt in die **laufende** Installation zurück — ohne
  `--force` nennt es nur, wie viele Zeilen ersetzt würden und wie viele davon **nach** dem
  Backup entstanden sind. Dieselbe Haltung wie beim Löschen mit Historie (WP-043).

### Hinzugefügt
- WP-037a: Backup und Wiederherstellung (Spec §65) — `scripts/backup.sh` schreibt,
  **prüft und spielt zurück**. Ein Backup gilt erst als Backup, wenn es zurückgespielt
  wurde; ohne diesen Schritt ist es eine Vermutung.
- WP-037a: **ADR-0012 — die Anlage sichert sich selbst, ohne `pg_dump`.** Gemessen:
  `postgresql-client` kostet 85 MB im Image und liefert Version 17.11 gegen einen Server
  16.6; das passende `pg_dump` im Datenbank-Container wäre nur über den Docker-Socket
  erreichbar. Stattdessen Tabellen als NDJSON, Bilder als Dateien, **Schema aus den
  Migrationen**.
- WP-037a: Die Tabellenliste kommt aus `Base.metadata.sorted_tables` — jede neue Tabelle ist
  automatisch im Backup, und die Reihenfolge stimmt. Ein Test prüft die Vollständigkeit.
- WP-037a: Das Manifest nennt die **Schema-Version** und Prüfsummen je Tabelle. Ein Backup
  ohne Schema-Version lässt genau die Frage offen, die beim Restore zählt.
- WP-037a: Eigenes Volume `backup-data` — damit ein Backup einen Neubau des Images
  überlebt. Genau das ist dem Medien-Volume in WP-028a einmal passiert.

### Behoben
- **WP-037a: der erste Dump war vollständig, hatte richtige Prüfsummen und liess sich nicht
  laden.** Zeitstempel standen als Text in der Datei, und asyncpg will `datetime`. Die
  Umkehrfunktion wird jetzt aus dem **Spaltentyp** hergeleitet (Zeitstempel, Datum, Enum,
  Binärdaten). Gefunden hat es nur der Rückspiel-Test — der Dump sah perfekt aus.

### Hinzugefügt
- WP-036a: Datenexport (Spec §64, §75) — `GET /export/{grow}/manifest` und je Tabelle
  `.csv` und `.ndjson`, **streamend**. Dazu die Karte „Daten exportieren" in `/setup`.
  §64 („alle Daten gehören dem Benutzer") war bisher eine Haltung ohne Endpunkt.
- WP-036a: Das **Manifest** sagt vor dem Download, was drin ist — Tabellen, Spalten,
  Zeilenzahlen — und **was nicht**: Bilder liegen als Dateien (ADR-0009), Stromkosten sind
  gerechnet, Anlagenkosten gehören keinem Grow (ADR-0011). Der Grow-Report steckt darin,
  weil er sonst bei jedem Aufruf neu gerechnet wird (WP-030a) und der Export der feste
  Stand ist.
- WP-036a: Ein leerer Export erklärt sich selbst. „0 Zeilen" ohne Erklärung sieht aus wie
  ein Fehler des Exports.

### Geändert
- **WP-036a: jeder Strom öffnet seine eigene Datenbank-Session.** Eine
  `StreamingResponse` wird nach der Endpunktfunktion abgearbeitet; mit der Session der
  Dependency bricht der Export mitten in der Datei ab — nach einem `200 OK`, und der
  Empfänger hat eine abgeschnittene Datei, die aussieht wie ein Export.
- WP-036a: CSV wird mit `csv.writer` geschrieben, nicht per `join`. Ein Komma oder
  Zeilenumbruch in einer Notiz zerstört sonst die Datei — und genau solche Texte stehen in
  `events.note`. Ein Test liest die Ausgabe zurück.
- WP-036a: NDJSON statt JSON-Array, mit eigenem Medientyp. Ein Array müsste der Empfänger
  ganz im Speicher halten, womit das Streaming umsonst wäre.
- WP-036a: `report_to_out` ist aus dem Grow-Endpunkt herausgezogen — Export und `GET
  /grows/{id}/report` liefern dieselbe Form, und zwei Umwandlungen wären zwei Wahrheiten.

### Hinzugefügt
- WP-033a: **Plugin-Kern** (`core/plugins.py`, Spec §60) — Fund im Paket `drivers/`, Fund
  über Entry-Points, Manifest, Fehler melden statt durchwerfen. `devices/registry.py` und
  `media/camera.py` stehen jetzt darauf; §60 verlangt einen einheitlichen Mechanismus, und
  es gab ihn zweimal.
- WP-033a: `GET /plugins` — je Art, was geladen ist und **was nicht geladen werden
  konnte**, dazu die Arten aus §60, die noch keinen Vertrag haben. Wer nach „Notification
  Provider" sucht und nichts findet, weiss sonst nicht, ob er falsch gesucht hat.
- WP-033a: `examples/plugins/motherplant-example-relay` — ein vollständiges Plugin als
  eigenes Paket, installierbar und schaltbar. Der Weg, den §60 meint: Erweiterung **ohne
  Änderung am Kern**.

### Behoben
- **WP-033a: der Umbau auf den gemeinsamen Kern hat die Ausnahme aus WP-028b verloren** —
  `GET /plugins` meldete `drivers.camera_simulation` wieder als „kein PLUGIN definiert". In
  `drivers/` liegen alle Plugin-Arten zusammen; ein Modul, das sich unter dem Namen einer
  anderen bekannten Art anmeldet, ist kein kaputter Treiber. `KNOWN_ATTRIBUTES` hält die
  Liste, ein Test hält sie vollständig. Gefunden hat es der Test aus WP-028b.
- WP-033a: `CameraRegistry.errors` war eine Eigenschaft, `DriverRegistry.errors()` eine
  Methode. Beim Vereinheitlichen fiel auf, dass `if registry.errors:` an einer Stelle
  **immer** wahr war — mypy hat es gemeldet, sobald beide gleich hiessen.

### Hinzugefügt
- WP-030c: Experiment-Framework (Spec §43) — `GET /grows/{id}/experiment`, die Karte
  „Experiment" in `/setup` und das Ergebnis auf dem Dashboard. Die vier Felder lagen seit
  WP-003 im Modell und waren nur speicherbar; jetzt werden sie ausgewertet.
- WP-030c: **Eine Primary Metric muss messbar sein, sonst ist sie Beschriftung.** Zehn
  Schlüssel sind auswertbar, jeder verweist auf eine Zeile des Vergleichs (§42) — ein Test
  hält das fest. Freier Text bleibt erlaubt und wird als nicht messbar benannt: „RH peaks
  after lights-off" aus §43 braucht Lichtplan und Spitzenerkennung.
- WP-030c: `baseline_grow_id` lässt sich per `PATCH` setzen. Bisher ging das nur beim
  Anlegen — die falsche Reihenfolge: erst läuft ein Grow, dann fällt jemandem der Vergleich
  ein. `extra="forbid"` hat den Versuch mit 422 abgelehnt und die Lücke sichtbar gemacht.

### Geändert
- **WP-030c: ein Lauf je Bedingung ist ein Hinweis, kein Beweis** — und der Urteilssatz sagt
  das. Vier Fälle: fehlender Wert („keine Aussage"), Kennzahl ohne Richtung (nur der
  Unterschied), Unterschied unter 5 % („kein nennenswerter Unterschied"), sonst
  besser/schlechter mit Verweis auf die Einschränkungen. Der Satz kommt vom Server, damit
  eine Aussage über ein Experiment nicht davon abhängt, wo man sie liest.

### Hinzugefügt
- WP-030b: Grow-Vergleich (Spec §42) — `GET /grows/compare?ids=a,b` und die Seite
  `/vergleich`. Jede Mengenkennzahl steht **absolut und je Tag**: ein Grow, der 60 Tage
  lief, verbraucht weniger als einer mit 104 Tagen, ohne sparsamer zu sein.
- WP-030b: **Kein Sieger.** Die Antwort markiert keine Spalte als besser und nennt eine
  Richtung nur dort, wo sie eindeutig ist — bei manuellen Eingriffen gibt es keine: wenige
  können eine gut eingestellte Anlage bedeuten oder einen Grow, um den sich niemand
  gekümmert hat.
- WP-030b: `caveats` benennt, was den Vergleich einschränkt (unterschiedliche Dauer,
  laufende Grows, fehlende Wassermenge, geschätzte Energie, unterschiedliche Phasenzahl) —
  und immer zuletzt, dass ein Unterschied keine Ursache ist. Die Frage aus §42 beantwortet
  das Experiment-Framework (§43).

### Behoben
- **WP-030b: ein Grow ohne Geräte stand mit „0.0 kWh" da und sah aus wie der sparsamere.**
  `energy_recorded` unterscheidet jetzt „nicht erfasst" von „nichts verbraucht"; dasselbe
  für Kosten ohne jeden Posten. Im Vergleich steht dort `null`.
- WP-030b: `/grows/compare` wurde von `/grows/{grow_id}` abgefangen — FastAPI prüft in
  Deklarationsreihenfolge, und die Antwort war „Grow unbekannt". Ein Test hält die
  Reihenfolge jetzt fest.

### Hinzugefügt
- WP-030a: Grow-Report (Spec §41) — `GET /grows/{id}/report` und die Dashboard-Karte:
  Dauer, Energie, Wasser, Kosten, Durchschnittswerte, Klimastabilität und Eingriffe je
  Akteur, in der Darstellung aus §41.
- WP-030a: **Klimastabilität wird je Phase gegen deren Zielbereiche gerechnet** und
  gewichtet zusammengefasst; die Einzelwerte stehen daneben. Eine einzige Zahl gegen die
  Ziele der aktuellen Phase hätte ein Blütenziel auf Sämlingsdaten gelegt.
- WP-030a: `missing` nennt, was nicht gerechnet werden konnte — fehlende Wassermenge,
  fehlender Strompreis, geschätzter Energieanteil, fehlende Messwerte. „Water 0.0 L"
  behauptet, es sei nicht gegossen worden.

### Behoben
- **WP-030a: eine Phase ohne Startzeitpunkt wurde bewertet.** Der erste Entwurf setzte
  ersatzweise den Grow-Start ein; am laufenden Stack bekamen dadurch zwei Phasen dieselben
  20 Messwerte und dieselben 91,7 %, und die Blüte erhielt eine Bewertung, obwohl sie noch
  nicht begonnen hatte. Eine geplante Phase ist kein Ergebnis.
- **WP-045: die Charts zeigten die neuesten Messwerte nicht.** Die Continuous Aggregates
  aus WP-004 waren `materialized_only = true` (Standard ab TimescaleDB 2.13) und lasen
  darum nur den materialisierten Teil. Gemessen: ein Messwert mit Zeitstempel `now()` fehlt
  in `measurement_1m` und `measurement_5m` vollständig. Betroffen war der rechte Rand jedes
  Charts ab 6 h — bis ~2 min (6 h), ~10 min (24 h, 7 d), ~1,5 h (30 d). Auf einer
  Oberfläche, die in WP-016 mit 959 ms von der MQTT-Veröffentlichung bis zum Wert auf dem
  Schirm gemessen wurde, war das ein Widerspruch. Migration 0010 schaltet die
  Echtzeit-Aggregation ein.

### Hinzugefügt
- WP-029b: Kostenerfassung (Spec §40) — `GET/POST/PATCH/DELETE /costs`,
  `GET /costs/summary` und die Seite `/kosten`. Posten mit Kategorie, Betrag, Datum sowie
  **Menge und Einheit**, weil §41 „Water 81.2 L" als Menge zeigt.
- WP-029b: **ADR-0011 — Hardware gehört der Anlage, nicht dem Grow.** `grow_id = null`
  heisst „gehört der Anlage". Die Auswertung antwortet mit **zwei getrennten Summen und
  keiner gemeinsamen**: eine Lampe für 200 EUR läuft durch viele Grows, und ein Vergleich
  zweier Grows (§42) soll nicht zeigen, wann jemand eingekauft hat. Eine Abschreibung über
  eine geratene Lebensdauer wurde verworfen.
- WP-029b: `MOTHERPLANT_CURRENCY` (Standard `EUR`) — eine Währung je Installation. Mehrere
  brauchen Kurse, und Local First heisst, dass keine Kernfunktion an einem Kursdienst
  hängt.

### Geändert
- **WP-029b: Strom lässt sich nicht als Kostenposten eintragen** (422 mit Begründung, auch
  für `strom` und `power`). Er wird gerechnet (§39); ein Posten daneben wären zwei
  Wahrheiten über dieselbe Sache. Die Meldung sagt, wo die Zahl herkommt — „Input should be
  'water', …" wäre formal korrekt und nutzlos.
- WP-029b: Eine Mengenangabe erscheint in der Kategoriesumme nur, wenn **jeder** Posten
  eine hat und alle dieselbe Einheit. Sonst ist es ein Teilbetrag, der wie die ganze Menge
  aussieht — beim Prüfen am laufenden Stack stand „Verbrauchsmaterial 43,40 EUR, 50 l" da,
  obwohl 24,50 EUR davon ohne Menge waren.
- WP-029b: `grow_id` lässt sich per `PATCH` nicht ändern. Einen Posten von der Anlage auf
  einen Grow zu verschieben ändert die Bedeutung jeder Auswertung, die ihn schon enthalten
  hat; neu anlegen ist sichtbar.

### Hinzugefügt
- WP-029a: Energie und Stromkosten (Spec §39) — `GET /energy/today`, `/energy/summary`,
  `/energy/range` und die Dashboard-Karte „Energie heute" in der Darstellung aus §39.
- WP-029a: **Jede Zahl sagt, woher sie kommt.** `device_output.energy_estimated`
  unterscheidet gemessene von geschätzter Energie; jede Antwort weist beide Anteile aus.
  30 EUR gemessen und 30 EUR geschätzt sind nicht dieselbe Aussage.
- WP-029a: Geräte, deren Verbrauch **gar nicht** erfasst wird (keine Messung, keine
  Nennleistung), werden beim Namen genannt (`without_power_data`). Ihr Verbrauch fehlt in
  der Summe vollständig — der gefährlichste der drei Fälle, weil die Zahl vollständig
  aussieht.
- WP-029a: `device_output.on_seconds` hält die Betriebsdauer des abgelaufenen Intervalls,
  daraus die Betriebsstunden je Gerät.

### Behoben
- **WP-029a: Betriebsstunden aus der Zahl der Stichproben gerechnet ergaben 15,83 Stunden
  an einem Tag, der erst 13,4 Stunden alt war.** Geschrieben wird nicht nur im festen
  Abstand, sondern auch bei jeder Änderung, und eine Lichtrampe erzeugt viele Punkte. Jetzt
  wird die tatsächliche Intervalldauer summiert.
- **WP-029a: ein Continuous Aggregate für Energie hätte nachträglich eingefügte Daten
  verschwiegen.** Eine Aggregation materialisiert bis zu einem Wasserzeichen; alles davor
  kommt danach aus der Materialisierung. Gemessen: 3.121 eingefügte Wattstunden, 241
  zurückbekommen — Faktor 13, und die Zahl sah plausibel aus. Gelesen wird jetzt die
  Rohtabelle: bei 207.609 Zeilen kostet die Summe über einen ganzen Grow 40 ms.

### Geändert
- WP-029a: **Ohne Strompreis gibt es keine Kosten** (`cost: null`) statt eines geratenen
  Standardpreises. Eine Zahl, die aussieht wie eine Rechnung und keine ist, prüft niemand
  nach (Spec §6).

### Hinzugefügt
- WP-028c: Timelapse und Tagesvergleich (Spec §26) — `GET /images/timelapse` (Bildfolge),
  `GET /images/timelapse/video` (MP4, wenn ffmpeg da ist), `GET /images/compare`. Dazu die
  Seite `/bilder` mit Spieler, Vergleich und Galerie.
- WP-028c: **ADR-0010** — das Timelapse läuft im Browser, ffmpeg ist optional. Gemessen
  wächst das Image mit ffmpeg von 148 MB auf 567 MB; auf einer Box in Raspberry-Pi-Klasse
  ist das für eine selten gebrauchte Funktion kein Detail. Ohne ffmpeg antwortet der
  Export mit **503 und dem Grund**, und die Oberfläche zeigt den Knopf gar nicht.
- WP-028c: `GET /health` weist unter `kameras` die Kameratreiber und aus, ob ein
  Videoexport möglich ist — sonst merkt man das Fehlen von ffmpeg erst, wenn jemand ein
  Video will, und es sieht wie ein Fehler aus statt wie eine Entscheidung.
- WP-028c: Eine **Bildergalerie** auf `/bilder`. Intervallaufnahmen haben kein Ereignis und
  tauchten darum nirgends auf — eine Funktion, deren Ergebnis niemand ansieht, ist keine.
- WP-028c: `hour=` wählt je Tag die Aufnahme, die dieser **Ortszeit**-Stunde am nächsten
  liegt. Damit entsteht aus Intervallbildern nachträglich eine Reihe zur gleichen
  Tageszeit — der Unterschied zwischen sichtbarem Wachstum und flackerndem Licht.

### Geändert
- **WP-028c: in ein Timelapse gehen standardmässig nur Referenzbilder.** Aus allen Bildern
  zeigt es vor allem das Licht an- und ausgehen. `kind=all` ist die ausdrückliche Wahl.
- WP-028c: Der Tagesvergleich nimmt das Referenzbild des Tages und sagt es, wenn er
  stattdessen eine Intervallaufnahme nehmen musste. Ein Vergleich zwischen 03:00 und 12:00
  zeigt das Licht, nicht das Wachstum — verschweigen hiesse, eine falsche Aussage zu
  stützen.
- WP-028c: `simulations/fill_images.py` ist idempotent — zweimal „14 Tage" ergibt 14
  Bilder, nicht 28. Doppelte Referenzbilder eines Tages sahen im Timelapse wie ein Fehler
  des Timelapse aus.

### Hinzugefügt
- WP-028b: Kameras (Spec §26) — `GET/POST/PATCH/DELETE /cameras`,
  `POST /cameras/{id}/capture` (manuelle Aufnahme), `GET /cameras/drivers`. Dazu die
  Intervallaufnahme („Capture every 10 minutes") und das tägliche Referenzbild („Daily
  reference 12:00", Ortszeit), gefahren von einem eigenen Scheduler.
- WP-028b: **Eine Kamera ist eine Quelle, kein Aktor.** Eigener Treibervertrag
  (`media/camera.py`), eigene Tabelle, eigenes Register — und kein Weg durch das
  Actuation Gateway (ADR-0004): eine Kamera hat nichts zu schalten, und der
  sicherheitskritischste Pfad des Projekts soll keine Aufrufe ohne Wirkung auf die Anlage
  tragen. Treiber liegen weiterhin ausschliesslich in `drivers/` (ADR-0003) und melden
  sich als `CAMERA` an statt als `PLUGIN`.
- WP-028b: Simulationskamera (§49) — Pflicht, nicht Beigabe. Die grüne Fläche **wächst
  über die Tage**, damit Computer Vision (§27) später etwas zu messen hat, und die
  Helligkeit folgt der Tageszeit, damit ein Timelapse nicht wie ein Standbild aussieht.
- WP-028b: `image.camera_id` ist jetzt ein **Fremdschlüssel** (`SET NULL`). Vorher war es
  freier Text, und „Bilder dieser Kamera" konnte auf etwas zeigen, das es nicht gibt. Wird
  eine Kamera abgebaut, bleiben ihre Aufnahmen — sie sind Historie (§41).
- WP-028b: Kameraliste in `/setup` mit der **letzten Aufnahme als Bild** und „Jetzt
  aufnehmen". Eine Kameraliste ohne Bild sagt nur, dass jemand etwas eingetragen hat.

### Geändert
- **WP-028b: der Aufnahme-Zustand steht in der Datenbank, nicht im Speicher.** Wann
  zuletzt aufgenommen wurde, leitet sich aus der Bildtabelle ab. Darum nimmt ein Neustart
  nicht sofort wieder auf, und ein Referenzbild, das ein Stromausfall um 11:59 verhindert
  hat, wird nachgeholt.
- WP-028b: `DELETE /cameras/{id}/schedule` schaltet Intervall und/oder Referenzbild ab —
  in einem `PATCH` wäre `null` von „nicht mitgesendet" nicht zu unterscheiden, und ein
  leeres Formularfeld hätte still die Aufnahme abgeschaltet.
- WP-028b: `POST /cameras/{id}/capture` antwortet auch bei einer gescheiterten Aufnahme
  mit 200 und dem Grund in `last_error`. Der erste Fehlversuch erzeugt **ein** Ereignis in
  der Timeline, nicht eines je Zyklus (die Lehre aus WP-042).
- WP-028b: `simulations/fill_images.py` benutzt den Generator der Simulationskamera statt
  eines zweiten — zwei Generatoren für dasselbe Bild wären zwei Wahrheiten.

### Hinzugefügt
- WP-028a: Bildablage (Spec §26) — `POST /images`, `GET /images`,
  `GET /images/{id}/file`, `DELETE /images/{id}`, `GET /images/orphans`. Bilder gehören
  zu einem Grow und können zu einem Ereignis gehören; die Timeline zeigt sie neben der
  Notiz, zu der sie aufgenommen wurden.
- WP-028a: **ADR-0009** — Bilder liegen als Dateien in einem Volume, nicht als Blobs.
  4–9 GB je Grow machen `pg_dump` sonst zu einer Sicherung, die auf einer Box in
  Raspberry-Pi-Klasse niemand mehr macht, und ffmpeg liest Bildfolgen für ein Timelapse
  als Dateien. Der Preis — Datenbank und Volume können auseinanderlaufen — wird bezahlt:
  feste Reihenfolge beim Schreiben und Löschen, und `GET /images/orphans` **benennt**
  Abweichungen in beiden Richtungen.
- WP-028a: Format- und Grössenprüfung **am Inhalt der Datei**, nicht an ihrer Endung
  (JPEG, PNG, WebP; `MOTHERPLANT_MAX_IMAGE_MB`, Standard 10). Ein mitgeschickter Dateiname
  wird zur Beschriftung, nie zum Pfad.
- WP-028a: `simulations/fill_images.py` erzeugt Referenz- und Intervallbilder ohne
  Kamera (Spec §49) — mit wachsender „Canopy-Fläche", damit sichtbar ist, was Computer
  Vision (§27) später messen soll.
- WP-028a: „Grow löschen" zählt Bilder in der Prüfung aus WP-043 mit — sonst nimmt es
  still Gigabyte an Aufnahmen mit.

### Geändert
- **WP-028a: fehlt die Bilddatei bei vorhandener Zeile, antwortet der Abruf mit 410**
  statt 404. „War da, ist weg" statt „gab es nie" — 404 wäre eine Falschaussage, die den
  Fehler versteckt. Die Oberfläche sagt an der Stelle des Bildes, dass es nicht lesbar
  ist, statt das kaputte Bildsymbol des Browsers stehen zu lassen.

### Hinzugefügt
- WP-041c: Notizen am Grow (Spec §11, §16, §25) — anlegen, ändern und entfernen, in der
  Timeline neben den automatischen Ereignissen. Eine Notiz **ist** ein Ereignis mit
  `type: note`; es gibt keine neue Tabelle. Das Formular steht auf der Timeline, weil
  eine Notiz beim Betrachten des Verlaufs entsteht, nicht beim Konfigurieren.
- WP-041c: `PATCH /events/{id}` ändert die Felder, die ein Mensch geschrieben hat.
  `type`, `occurred_at` und `grow_id` bleiben aussen vor — sie sind die Identität des
  Ereignisses, und die Zuordnung „Feuchtesprung um 14 Uhr, gegossen um 13:55" hängt am
  unverschobenen Zeitpunkt.
- WP-041c: `TimelineEntry` enthält die `id` des Ereignisses. Ohne sie war die Timeline
  eine Ansicht, aus der heraus man nichts tun konnte.

### Geändert
- **WP-041c: automatische Ereignisse sind nicht änderbar (409 mit Begründung).** Sie sind
  der Beleg dafür, was das System getan hat; „Licht aus wegen Übertemperatur" liesse sich
  sonst in „Licht aus wie geplant" verwandeln, ohne dass es jemand sieht. Löschen bleibt
  möglich (§64) — es ist sichtbar, Ändern wäre es nicht. Die Oberfläche zeigt „Bearbeiten"
  darum nur an manuellen Einträgen.

### Hinzugefügt
- WP-041b: Grow-Profile (Spec §13) — festhalten, anwenden, als YAML exportieren und
  importieren. `POST /profiles/from-grow/{id}` ist der wichtigste Weg: „der lief gut,
  mach mir daraus ein Rezept". Ein Profil ist ein **Rezept, keine Anlagenbeschreibung**:
  Geräte gehen nicht mit, und die gerätebezogenen Sicherheitsgrenzen auch nicht.
  `GrowProfile` lag seit WP-003 unbenutzt in der Datenbank.
- WP-041b: Ein Import überschreibt nicht, sondern erzeugt eine neue **Version** — die
  Tabelle ist seit WP-003 auf `(name, version)` eindeutig. Anwenden auf einen Grow mit
  Phasen wird ohne `replace` abgelehnt und antwortet mit 200 und Bericht statt mit einem
  Fehlercode.

### Behoben
- **WP-041b: `yaml.safe_dump` schrieb Uhrzeiten unquotiert, und YAML 1.1 liest `18:00`
  als Sexagesimalzahl 1080.** Betroffen war jede Zeit ab 10:00 — also gerade die üblichen
  Lichtpläne („18/6"). Ein exportiertes Profil wäre beim Einlesen still kaputt gewesen.
  Der Dumper quotiert jetzt genau dann, wenn ein Text sich unquotiert nicht als derselbe
  Text zurücklesen lässt. Dieselbe Falle traf das Projekt schon zweimal bei den
  **Schlüsseln** `on:`/`off:`; hier waren es die **Werte**.

### Hinzugefügt
- WP-041a: Verwaltungslisten für Sensoren und Geräte in `/setup`. Jede Zeile klappt zu
  einem Formular auf; **Stilllegen steht vor Löschen**, und die Rückfrage beim Löschen
  kommt als 409 vom Server, im Wortlaut angezeigt.
- WP-041a: `GET /devices/status` und `GET /devices/{id}` geben die **konfigurierten**
  Grenzen (`min_output`, `max_output`) aus, nicht nur die Treiberfähigkeiten.

### Behoben
- **WP-041a: das Geräteformular füllte sich aus den Treiberfähigkeiten.** Bei einem
  Gerät mit `max_output = 80` an einem Treiber, der 100 kann, zeigte es 100 — und
  Speichern hob die Grenze still auf 100. Ein angezeigter Wert, der nicht der bearbeitete
  ist, ist schlimmer als ein fehlender.
- **WP-041a: die 409-Meldungen aus WP-043 waren API-Sprache.** „PATCH mit
  `{"enabled": false}`" stand in der Oberfläche neben einem Knopf, der genau das tut.
  Die Meldungen nennen jetzt Handlungen; sie lesen sich im Terminal und in der
  Oberfläche gleich richtig.
- **WP-043: Löschen zerstörte stillschweigend die Historie, und zwei Docstrings
  behaupteten das Gegenteil.** `DELETE /sensors/{id}` sagte „Seine Messwerte bleiben
  stehen — eine Zeitreihe ist ein Beleg"; tatsächlich ist
  `measurement.sensor_id ON DELETE CASCADE` (empirisch geprüft: 3 vorher, 0 nachher).
  `DELETE /grows/{id}` sagte dasselbe — richtig für `measurement.grow_id`, falsch über
  die Kette `sensor.grow_id` → `measurement` (2 vorher, 0 nachher).
  `DELETE /devices/{id}` sagte nichts und löschte `device_output`, die Grundlage der
  Energie- und Laufzeitrechnung.
  Alle drei antworten jetzt mit **409**, nennen die Zahl der betroffenen Zeilen und den
  Weg, der sie behält (`enabled: false` bzw. `status: completed`). Mit `?force=true`
  wird gelöscht, und das wird geloggt. Das Audit Log überlebt in jedem Fall (§56).

### Hinzugefügt
- WP-038a: Node-Tokens (Spec §58). `POST /nodes/{id}/token` erzeugt eines, der Klartext
  kommt **einmal** zurück, gespeichert ist nur ein Hash. Ein mitgeschicktes Token wird
  **immer** geprüft; ob eines verlangt wird, entscheidet
  `MOTHERPLANT_REQUIRE_NODE_TOKEN` (Standard `false`) — unabhängig vom Betriebsmodus.
  Begründung in ADR-0008.
- WP-038a: `GET /health` weist `require_node_token` aus und weist bei `true`
  ausdrücklich darauf hin, dass **MQTT offen bleibt**. Der gefährlichste Fall ist nicht
  eine offene Anlage, sondern eine, die man für geschlossen hält.
- WP-038a: ADR-0008 hält fest, warum Tokens optional sind und warum die Prüfung
  trotzdem immer läuft.

### Behoben
- **WP-038a: eine fehlgeschlagene Webhook-Zustellung speicherte die volle URL.**
  `str(httpx.HTTPStatusError)` enthält sie, und bei einem Slack- oder Discord-Webhook
  **ist der Pfad das Geheimnis**. Die Zeichenkette landete in
  `alert.notified_channels` — also in der Datenbank und in `GET /alerts`.
- **WP-038a: die Redaktion im Log griff nur auf oberster Ebene und nur bei exakten
  Namen.** `node_token`, `mqtt_password` und ein `extra={"config": {"token": …}}` gingen
  unredigiert durch. Jetzt rekursiv, in Listen, als Teilzeichenkette und mit URLs in
  freiem Text — im Formatter, der einzigen Stelle, durch die jede Logzeile geht.
- **WP-038a: die Test-Settings erbten die Container-Umgebung.** `_env_file=None`
  schaltet nur die `.env`-Datei ab; Umgebungsvariablen gelten weiter. Mit
  `MOTHERPLANT_REQUIRE_NODE_TOKEN=true` in der Umgebung fielen fünf Tests um, die mit
  Tokens nichts zu tun hatten. Verhaltensrelevante Schalter stehen jetzt ausdrücklich
  in der Fixture.
- `docker/mosquitto/mosquitto.conf`: der anonyme Zugang ist als Entscheidung
  dokumentiert, mit der Grenze und dem Verweis auf WP-038b — nicht als Randnotiz.

### Hinzugefügt
- WP-016b: Echtzeit in der Oberfläche. `useLiveData` verbindet Abfrage und Socket: eine
  Benachrichtigung löst ein sofortiges Nachladen aus, die Abfrage bleibt als Rückfall
  und läuft langsamer, solange der Socket steht. Gemessen von `mosquitto_pub` bis zum
  Wert im DOM: **959 ms** — vorher bis zu 3 s, bei gleichzeitig einem Siebtel der
  Abfragen.
- WP-016b: Verbindungszustand in jeder Ansicht (`LiveBadge`). Eine Ansicht, die
  stillschweigend alte Werte zeigt, ist schlimmer als eine, die „nicht verbunden" sagt.
  Bei Verbindungsverlust bleibt der letzte Wert stehen, die Abfrage läuft weiter, und
  der Socket verbindet mit wachsender Wartezeit neu.
- WP-016b: Benachrichtigungen werden in einem 250-ms-Fenster gebündelt — ein
  Regelzyklus erzeugt drei Meldungen und darf nicht drei Ladevorgänge auslösen.

### Behoben
- **WP-042: derselbe Vorgang füllte das Audit Log.** Ein Regelkreis, der 100 % will, wo
  85 % erlaubt sind, schrieb in jedem Zyklus dieselbe Zeile — gemessen 108 identische
  `CLAMPED`-Einträge in 20 Minuten, rund 7.800 am Tag für ein Gerät. Aufeinanderfolgende
  identische Vorgänge sind jetzt **ein** Eintrag mit `repeat_count` und
  `last_repeated_at` (Migration `0005`). `occurred_at` bleibt der Zeitpunkt der ersten,
  damit die Wirkungsmessung (§51) weiter richtig rechnet. Fehler werden nie
  zusammengefasst. Gefunden über den WebSocket aus WP-016a — im Protokoll wären 108
  gleiche Zeilen nicht aufgefallen.

### Hinzugefügt
- WP-016a: `WS /api/v1/ws` — Benachrichtigungen in Echtzeit (Spec §44). Über den Socket
  gehen **Benachrichtigungen, kein Zustand**; die Begründung steht in ADR-0007. Mit
  Heartbeat, Filter je Grow, Überlaufmeldung und sauberem Abmelden beim Schliessen.
- WP-016a: `AlertRaised` / `AlertResolved` aus der Alert-Engine und `ActionExecuted` aus
  dem Actuation Gateway auf dem Event-Bus. Beide schrieben bisher nur in die Datenbank
  und waren damit erst beim nächsten Abfragen sichtbar. `ActionExecuted` kommt **auch
  für blockierte Aktionen** — „warum passiert nichts" ist die häufigste Frage an eine
  Automation, und die Blockade ist die Antwort.
- WP-016a: ADR-0007 hält fest, warum der Socket keinen Zustand überträgt.
- WP-011c: Lichtplan pro Phase mit Auf- und Abblende (Spec §12, §20).
  `GrowPhase.light_schedule` gab es seit dem ersten Datenmodell und der Seed füllte ihn
  — **gelesen hat ihn nichts**. Jetzt wird daraus ein Sollwert, den die Engine als
  Vorschlag ausgibt und das Actuation Gateway ausführt (ADR-0004).
- WP-011c: `MOTHERPLANT_TIMEZONE` — Zeitzone der Anlage als IANA-Name. Zeitstempel
  bleiben UTC; die Angabe gilt nur für Tageszeiten.
- WP-011c: `PATCH /grows/{id}/phases/{phase_id}` — Zielbereiche und Lichtplan einer
  Phase ändern, auch der laufenden. Bisher liessen sie sich nur beim Anlegen setzen.
- WP-011c: `source: clock` als dritte Trigger-Form (kein Messwert) und `action.light`
  als fünfte Aktionsform.
- WP-011c: Lichtplan in der Einrichtungsseite, mit der gerechneten Tageslänge und dem
  Hinweis, dass ein Plan ohne passende Automation nichts schaltet.
- WP-011c: Szenarienpaar `light_ramp` / `light_hard_switch`. Die Rampe drittelt die
  grösste Abweichung um Lights-On (0,56 K gegen 1,81 K); am Mittel ändert sie
  praktisch nichts.

### Behoben
- **`conditions.time_between` rechnete in UTC.** „Nur zwischen 22:00 und 06:00" ist
  Ortszeit gemeint — in Mitteleuropa lag die Bedingung im Sommer zwei Stunden falsch.
  Der Fehler steckte seit WP-010 drin und fiel erst auf, als der Lichtplan dasselbe
  Problem hatte.
- Ein Lichtplan wird von der Blindflug-Sperre (`sensor_stale_timeout_s`, Spec §35)
  nicht mehr geblockt: er hängt an der Uhr, nicht an einem Sensor. Vorher stellte ein
  stiller Temperaturfühler die Pflanze ins Dunkel. Alle anderen Grenzen gelten
  unverändert.
- `PhaseIn.light_schedule` wird beim Anlegen geprüft, nicht erst beim Schalten. Vorher
  landete ein Tippfehler in der Datenbank und fiel auf, wenn das Licht ausblieb.

### Hinzugefügt
- WP-011b: PID-Regler nach Spec §20 — Kp/Ki/Kd, Sample-Intervall, Ausgangsgrenzen,
  Totzone. Als vierte Aktionsform in der Regelsprache (`action.pid`), zusammen mit
  einem Trigger ohne Schwelle (`trigger.continuous`).
- WP-011b: Der Zielwert kommt aus der laufenden **Phase** (Spec §12), nicht aus der
  Regel. Ohne Zielwert regelt nichts, und der Probelauf sagt `no_target` — einen
  Zielwert zu erfinden wäre genau das, was §12 verbietet.
- WP-011b: `automation.controller_state` (Migration `0004`) — Integrator, letzter
  Messwert und verstrichene Zeit überleben einen Neustart. Ohne das springt der
  Ausgang nach jedem Deployment.
- WP-011b: Zwei Simulationsszenarien, `temperature_pid` und `temperature_threshold`,
  die sich nur im `setpoint` der Abluft unterscheiden, dazu die Setpoint-Modi
  `pid` und `hysteresis` und ein `evaluate`-Block, der die Regelabweichung als
  Vergleichskennzahl ausweist. Ergebnis: mittlere Abweichung 0,022 K gegen 0,394 K.
- WP-019: Einrichtungsseite `/setup` — eine Installation lässt sich vollständig über
  die Oberfläche aufsetzen: Grow mit Zonen und Phasen, Sensoren, Geräte,
  Sicherheitsgrenzen, Autonomie-Level, Phasenwechsel. Bis hierher ging das nur mit
  `curl`.
- WP-019: Die Gerätefelder entstehen aus dem `config_schema` des Treibers (Spec §60) —
  ein neuer Treiber bringt seine Felder mit, ohne dass das Formular sich ändert.
- WP-019: Eine Checkliste oben zeigt, was der Installation noch fehlt, und warum es
  fehlt („Level 0 heisst: keine Steuerung").
- WP-019: `GET /nodes` und `GET /nodes/{id}` mit Status, Firmware-Stand und der Zahl
  der angehängten Sensoren. Nodes entstehen nur durch MQTT-Discovery — ohne diesen
  Endpunkt konnte die Oberfläche sie nicht kennen, und das Node-Feld musste ein
  Freitextfeld bleiben, in dem jeder Tippfehler einen stummen Sensor erzeugt.

### Behoben
- `POST`/`PATCH /sensors` und `POST`/`PATCH /devices` prüfen `grow_id`, `zone_id`,
  `node_id` — bei Sensoren zusätzlich die Eindeutigkeit von
  `(node_id, external_key)` — selbst. Vorher liefen alle Fälle in den Fremdschlüssel
  bzw. den Unique-Index der Datenbank und kamen als **500** mit einer Postgres-Meldung
  zurück; im Formular eine Sackgasse. Die gemeinsame Prüfung steht in
  `backend/api/references.py`.
- Das Dashboard behauptete bei fehlender Klimastabilität immer „braucht eine Phase mit
  Zielbereichen", auch wenn die Phase Zielbereiche hatte und nur die Messwerte
  fehlten. Der Grund wird jetzt aus den Daten abgeleitet.
- Karten in einer Zeile streckten sich auf die Höhe der höchsten Nachbarkarte
  (`align-items: start`).
- `GET /devices/status` akzeptiert `grow_id` — vorher lieferte es immer alle Geräte
  der Anlage.

### Hinzugefügt
- WP-018: Verlaufsansicht mit Zeitraumauswahl nach Spec §24 (1 h bis ganzer Grow),
  mehreren Größen übereinander, `min`/`max` als Band und Schaltvorgängen als Marker.
  Handgezeichnetes SVG, keine Chart-Bibliothek.
- WP-018: Timeline-Ansicht nach Spec §25 mit Tagesnummern; manuelle und automatische
  Ereignisse gemeinsam.
- WP-018: `usePersistentState` — Einstellungen überleben das Neuladen, umgesetzt mit
  `useSyncExternalStore` statt `useState` plus Effekt.

### Behoben
- Der Simulations-Runner legte den Grow mit dem **heutigen** Datum an, während die
  Messwerte am virtuellen Startzeitpunkt des Szenarios lagen. Eine Abfrage über den
  „ganzen Grow" fand dadurch nichts, obwohl 8640 Werte in der Datenbank standen.
- WP-017: Oberfläche (Next.js 16, React 19) mit fünf Ansichten — Dashboard nach
  Spec §23, Geräte mit Schaltmöglichkeit, Automation, Alerts, Protokoll.
- WP-017: Typisierter API-Client und einheitliche Zahlenformatierung; Zielbereiche
  werden als Balken dargestellt, damit man sieht, **wo** im Bereich ein Wert liegt.
- WP-017: `frontend`-Dienst im Compose-Stack; `scripts/check.sh` prüft Typecheck,
  Lint und Formatierung der Oberfläche mit.
- WP-017: Deutsche Umlaute in allen benutzersichtbaren Texten des Backends
  (vorher ASCII-Umschrift). Docstrings und Kommentare folgen mit WP-040.

### Behoben
- Das Dashboard listete **alle** Geräte der Anlage, auch die anderer Grows.
  `DeviceManager.snapshots()` filtert jetzt nach Grow.
- `next` von 15.1.6 auf 16.3.3 — 15.1.6 hatte eine gemeldete Sicherheitslücke
  (CVE-2025-66478), und erst 16.x löst auch die transitiven postcss-Meldungen auf.
  `npm audit --omit=dev` meldet nun keine Lücken.
- WP-015: Grow-Endpunkte — CRUD, Zonen, Phasen mit Zielbereichen, Phasenwechsel;
  die laufende Nummer wird automatisch vergeben, ein neuer Grow bekommt eine
  Canopy-Zone.
- WP-015: `GET /grows/{id}/dashboard` — die Ansicht aus Spec §23 in **einem** Aufruf,
  inklusive Zielabweichung je Messgröße, Kennzahlen, Gerätezuständen und offenen Alerts.
- WP-015: Ereignis-Endpunkte und `GET /events/timeline/{grow_id}` nach Spec §25.
- WP-015: Sensor-CRUD und `POST /sensors/types` — neue Messgrößen ohne Codeänderung
  (Spec §7).
- WP-015: `backend/grow/queries.py` mit **einer** Definition von „laufende Phase".

### Behoben
- Die laufende Phase wurde nur über „kein Enddatum" bestimmt. Bei absteigender
  Sortierung gewann dadurch die letzte **geplante** Phase: ein Grow wurde von Tag eins
  an gegen die Zielwerte der Blütephase gemessen — still und falsch, in Stability
  Score, Alerts und Regeln. Die Abfrage stand in vier Modulen; jetzt an einer Stelle.
- WP-014: Alerting nach Spec §38 — zwei Stufen (Zielbereich verlassen = `WARNING`,
  Sicherheitsgrenze überschritten = `CRITICAL`), Mindestdauer gegen Alarme durch
  einzelne Ausreisser, ein anhaltender Zustand als **ein** Alert.
- WP-014: Alerts für ausgefallene Geräte und stumme Sensoren.
- WP-014: Kanäle lokal und Webhook; ein fehlgeschlagener Versand wird in
  `notified_channels` vermerkt, damit er nicht als „kein Alarm" durchgeht.
- WP-014: `GET /alerts`, `POST /alerts/{id}/acknowledge`, `POST /alerts/evaluate`;
  `/health` meldet offene Alerts als `degraded`.
- WP-013: Wirkungsmessung nach Spec §51 — ein Hintergrundtask trägt für jede
  ausgeführte Aktion nach, wie sich die auslösende Größe im Bewertungsfenster
  verändert hat, und ordnet das ein (`high`/`medium`/`low`/`none`/
  `counterproductive`).
- WP-013: `GET /audit/{id}/explanation` — ein Eintrag im Format aus Spec §2, als
  Felder und als fertiger Textblock.
- WP-012: **Safety Policy Engine** (Spec §34, §35) — Ausgangsgrenzen, erlaubte
  Bereiche je Gerät, Mindestschaltzeit, Höchstlaufzeit, Wassermengen je Vorgang und
  je Tag, Blindflug-Sperre bei veralteten Sensoren, Notfall-Halten bei überschrittenen
  Umgebungsgrenzen. Dreiwertiges Ergebnis: `allow`, `clamp`, `block` — jeweils mit
  Begründung.
- WP-012: **Progressive Autonomy** (Spec §3) wird durchgesetzt: Level 0 erlaubt keine
  Automation, AI darf erst ab Level 4 schalten, Fail-Safe immer.
- WP-012: **Actuation Gateway** — der einzige Codepfad zur Hardware (ADR-0004).
  Jede Aktion erzeugt einen Audit-Eintrag, auch eine blockierte oder fehlgeschlagene.
- WP-012: Automations-Scheduler — Regeln laufen zyklisch und gehen durch das Gateway.
  Der Cooldown wird erst nach der Ausführung gesetzt.
- WP-012: `POST /devices/{id}/actuate` mit Pflichtfeld `reason`,
  `GET`/`PUT /safety/{grow_id}`, `POST /safety/{grow_id}/fail-safe`, `GET /audit`.
- WP-012: Migration `0003` — `grow.safety_limits`.
- WP-010: Regelsprache nach Spec §18 — Trigger, Conditions, Action, Constraints,
  Cooldown, Priority; Trigger auf Sensorwerte **und** abgeleitete Kennzahlen.
- WP-010: **Hysterese ist für schaltende Regeln Pflicht** (Spec §19). Eine einzige
  Schwelle wird abgelehnt, ebenso ein Band unter 1,0 Einheiten Abstand.
- WP-010: Rule Engine — deterministisch, ohne AI; erzeugt Vorschläge statt Aktionen.
- WP-010: Konfliktauflösung bei mehreren Regeln auf einem Gerät: Priorität, dann die
  stärkere Anforderung; die Verlierer werden mit Grund gemeldet.
- WP-010: `POST /automations/evaluate` liefert die nicht angewandten Regeln **mit
  Grund** — „warum passiert nichts" ohne Logsuche.
- WP-010: `POST /automations/preview` rechnet eine ungespeicherte Regel durch.
- WP-010: `initial_output` im Simulationstreiber — ein simuliertes Gerät hat kein
  Gedächtnis, der Startzustand kommt aus der Konfiguration.
- WP-010: `DeviceManager.ensure_loaded()` — Geräte, die nach dem Start dazukommen,
  werden nachgeladen.
- WP-009: Derived Metrics Engine — VPD, Blatt-VPD, absolute Feuchte, Taupunkt,
  Temperaturgradient zwischen Zonen, Trends in Änderung pro 10 Minuten,
  Climate Stability Score je Metrik und gesamt.
- WP-009: Trends per Ausgleichsgerade über ein 20-Minuten-Fenster statt per
  Differenz zweier Punkte — robust gegen Sensorrauschen.
- WP-009: Jede Kennzahl trägt ihre Eingangswerte mit (`inputs`), damit eine
  Automation später begründen kann, warum sie gehandelt hat.
- WP-009: `GET /metrics/current`, `GET /metrics/series`, `POST /metrics/recompute`.

### Geändert
- Psychrometrie liegt jetzt in `backend/core/psychrometrics.py` statt unter
  `simulation/` — Simulator und Metrik-Engine rechnen mit denselben Formeln.
- Tests benutzen kanonische Sensor-Typen aus `tests/conftest.ensure_sensor_types`.
  Vorher legte jede Testdatei ihre Typen selbst an, mal mit und mal ohne
  Plausibilitätsgrenzen — das Verhalten hing davon ab, welcher Test zuerst lief.
- WP-008: `DeviceManager` — Treiberinstanzen, Zustands-Cache, Health-Befunde,
  periodische Prüfung; ein Gerät mit fehlerhafter Konfiguration bleibt sichtbar und
  begründet unbenutzbar, statt den Start zu verhindern.
- WP-008: Zeitreihe `device_output` wird gefüllt — bei jeder Änderung und sonst im
  Abstand von fünf Minuten; Energie je Intervall mit der Leistung, die während des
  Intervalls floss.
- WP-008: Prüfung der `driver_config` gegen das `config_schema` des Treibers
  (`devices/config_check.py`), inklusive Vorgabewerten und Tippfehler-Hinweis.
- WP-008: Geräte-CRUD, `GET /devices/status`, `POST /devices/{id}/health`,
  YAML-Import und -Export im Format aus Spec §10.
- WP-008: Events `DeviceStateChanged` und `DeviceHealthChanged`.
- WP-008: `/health` mit Geräteübersicht.
- WP-007: `docs/MQTT.md` — verbindliches Topic- und Nutzlastformat, QoS und
  Retained-Regeln, Verfügbarkeit und Heartbeat.
- WP-007: MQTT-Client für den ganzen Hub mit Reconnect und
  Subscription-Wiederherstellung; `MqttConnection` als Protokoll für Treiber.
- WP-007: `drivers/mqtt.py` — schaltet Geräte und wartet auf die Bestätigung des
  Nodes; liest den Zustand aus dem Retained-Topic.
- WP-007: Telemetrie-Brücke mit Pufferung, Zuordnung über Node-ID **oder**
  Zonen-Schlüssel, Node-Discovery, Heartbeat- und Verfügbarkeitsverfolgung.
- WP-007: Node-Watchdog als Hintergrundtask (Spec §37).
- WP-007: `MOTHERPLANT_MQTT_ENABLED` — MQTT ist eine Option, keine Voraussetzung.
- WP-007: `/health` mit echter MQTT-Prüfung inklusive nicht zugeordneter Messwerte.
- WP-006: Physikalisches Modell einer Growbox (`backend/simulation/model.py`) —
  Wärme-, Feuchte-, CO₂- und Substratbilanz, thermische Trägheit, Kondensation.
- WP-006: `backend/simulation/psychrometrics.py` mit Sättigungsdampfdruck, absoluter
  und relativer Feuchte, VPD, Blatt-VPD, Taupunkt — gegen Tabellenwerte getestet.
- WP-006: Szenarien als YAML (`simulations/scenarios/`) mit Lichtplan, Gerätevorgaben
  und Startbedingungen; drei mitgelieferte Szenarien.
- WP-006: `SimulationRunner` — schaltet Geräte über ihre Treiber, schreibt Messwerte
  über den normalen Ingest-Pfad, misst den Feuchtigkeitspeak nach Lights-Off.
- WP-006: `simulations/run_scenario.py` mit Verlaufsanzeige, Szenariovergleich und
  `--ingest`.

### Behoben
- Die App importierte nicht alle ORM-Modelle; Abfragen über Relationships zwischen
  Paketen (`Sensor.node`) scheiterten zur Laufzeit. `api/main.py` importiert jetzt
  `core.registry`, ein Test prüft `configure_mappers()`.
- WP-005: `DeviceDriver`-Protokoll nach Spec §9 mit `BaseDriver` als Grundlage
  (Verbindungsverwaltung, Begrenzung auf die Capabilities, Latenzmessung).
- WP-005: `DeviceState`, `DeviceCapabilities`, `DeviceHealth` als validierte Modelle —
  unmöglicher Zustand (aus, aber 60 % Ausgang) wird abgelehnt.
- WP-005: `DriverRegistry` mit Discovery über das Paket `drivers/` und den
  Entry-Point `motherplant.drivers`; ein defektes Plugin wird gemeldet und
  übersprungen, statt den Hub zu stoppen.
- WP-005: Erster Treiber `drivers/simulation.py` — Stack läuft ohne Hardware.
- WP-005: `GET /api/v1/devices/drivers` inklusive Ladefehlern; `/health` meldet
  Treiberzahl und -fehler.
- WP-005: `core.logging.safe_extra()` und `RESERVED_LOG_FIELDS` gegen Kollisionen mit
  `LogRecord`-Feldern.
- WP-004: Telemetrie-Ingest mit Kalibrierung, Plausibilitätsprüfung, Batch-Insert
  und Deduplizierung; Sensoren adressierbar über `sensor_id` oder `node_id` + Typ.
- WP-004: Migration `0002` mit drei Continuous Aggregates (1 min / 5 min / 1 h)
  inklusive Refresh- und Kompressionsrichtlinien.
- WP-004: `MeasurementRepository` mit automatischer Wahl von Bucket und Datenquelle
  für die Zeiträume aus Spec §24; `min`/`max` bleiben beim Verdichten erhalten.
- WP-004: Endpunkte `POST /measurements`, `GET /measurements/series`,
  `GET /measurements/current`, `GET /sensors`, `/sensors/types`, `/sensors/stale`,
  `/sensors/{id}`.
- WP-004: Events `MeasurementRecorded`, `MeasurementsIngested`, `ImplausibleValue`,
  `SensorWentStale`.
- WP-004: Lasttest `simulations/load_telemetry.py` — 864 000 Messwerte,
  28 000 Zeilen/s, Chart-Abfragen unter 11 ms.
- WP-003: Datenmodell mit 16 Tabellen — Grow, Zone, Phase, Profile, Event,
  SensorType, Sensor, Measurement, DerivedMetric, Node, Device, DeviceState,
  DeviceOutput, Automation, AuditEntry, Alert.
- WP-003: Alembic-Migration `0001_initial` mit drei TimescaleDB-Hypertables
  (`measurement`, `device_output`, `derived_metric`), Kompression und Retention.
- WP-003: Seed mit 21 Sensor-Typen und Beispiel-Grow (idempotent).
- WP-003: `/health` prüft die Datenbankverbindung tatsächlich.
- WP-002: FastAPI-Grundgerüst mit `/health`, OpenAPI, Korrelations-ID, Zugriffslog.
- WP-002: Konfiguration über Pydantic Settings, Default `MODE=SIMULATION`.
- WP-002: JSON-Logging mit Redaktion sensibler Felder.
- WP-002: Zeit-Abstraktion (System / Simulation-Zeitraffer / Frozen für Tests).
- WP-002: Prozessinterner Event-Bus, tolerant gegenüber fehlerhaften Abonnenten.
- WP-002: Docker-Compose-Stack (TimescaleDB, Mosquitto, Backend), `scripts/check.sh`
  mit ruff, ruff format, mypy strict und pytest.
- WP-002: `docs/DEVELOPMENT.md`, ADR-0006 (Docker als einzige Laufzeit).
- WP-001: Repository-Struktur nach Spec §48.
- WP-001: Dokumentationssystem für sessionübergreifende Entwicklung
  (`CLAUDE.md`, `docs/STATUS.md`, `docs/WORKPLAN.md`, `docs/JOURNAL.md`,
  `docs/OPEN_QUESTIONS.md`).
- WP-001: Fachliche Spezifikation `docs/SPEC.md` (§1–§55).
- WP-001: `docs/ARCHITECTURE.md` mit Schichtenmodell und verbindlichen Regeln.
- WP-001: ADR-0001 bis ADR-0004.
- WP-001: README mit Projektübersicht und Einstieg für Mitarbeitende.
## 2026-09-12 — Hardware und Überwachung aufgeräumt, Bild-KI entfernt (WP-288)

Nicht verwendete Zielgrößen lassen sich jetzt mit einem eigenen Knopf aus jeder Phase
entfernen. „Geräte“ vereint Übersicht, Schalten, Rollen und die vollständige Verwaltung;
„Sensoren & Kameras“ bleibt als eigener Hardware-Einstieg. Die modellbasierte Bildanalyse
und ihre automatische Referenzbild-Auswertung sind entfernt. Aufnahmen, Camera, Galerie,
Zeitraffer und Tagesvergleich bleiben bestehen. Löschbestätigungen behalten ihre kompakte
Knopfform.
## 2026-09-14 — Geführter Insights-Durchgang

- Insights zeigt jeweils nur das wichtigste offene Thema vollständig und führt mit
  „Nächstes Thema" bis zu einem klaren Tagesabschluss.
- „Alle Themen ansehen" ist jetzt eine bedienbare Übersicht; „Später ansehen" blendet
  einen Punkt nur für den aktuellen Durchgang aus.
- Angenommene Empfehlungen bleiben bis zur Ausführung sichtbar. Nach einer Entscheidung
  wird ihr Ergebnis gezeigt, bevor es weitergeht.
- Assistent, Wochenwerte und weiterführende Links liegen in einer geschlossenen
  Zusatzfläche.
## 2026-09-16 — WP-384: Live-Ansicht bleibt nach Kamerawechsel sichtbar

- „Live ansehen“ hängt jetzt an der aktuell eingerichteten Kamera des Grows und nicht
  mehr an der Kamera-ID des neuesten historischen Bilds.
- Nach Löschen/Neueinrichten einer Kamera, gelöschten neuen Bildern oder einer noch
  leeren Galerie bleibt die Live-Ansicht verfügbar.
- Stillgelegte Kameras werden nicht als Live-Kamera angeboten; bei mehreren aktiven
  Kameras bleibt die zuletzt verwendete Kamera bevorzugt.
