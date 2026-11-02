# Grow Companion — UX-Prüfung

Stand: 2026-09-04 · Branch: `ux/grow-companion-v1`

## Ergebnis

`npm run typecheck`, `npm run lint` und `npm run build` erfolgreich.
Behoben: doppelte Übersetzungsschlüssel, fehlende Suspense-Grenze beim Prerendering,
nicht angebundenes Companion-Wörterbuch, verdeckter Dashboard-Ladefehler,
Ersteinrichtung-Link, mobile Sprachwahl, Safe-Area-Abstand, Auswahl des neu angelegten
Grows, Validierung der Pflanzenzahl und Wiederaufnahme nach einem Onboarding-Teilfehler.
Galerie- und Datenfluss-Direktlinks berücksichtigen jetzt den Bereichsparameter.
Insights meldet fehlende oder unvollständige Auswertungen nicht mehr als ruhigen Grow.
Bestehende Backend- und Analyseimplementierungen wurden nicht geändert.

## Laufende Vorschau

Lokaler Checkout: `/path/to/code/motherplant.io`.
Der angegebene lokale Pfad `~/motherplant.io` enthält Medien, kein Repository.
Remote-Worktree: `app.motherplant.io:/home/<user>/code/grow-companion-ux`.
Docker-Projekt: `motherplant-ux`, eigene Datenbank und Volumes, Simulationsmodus.
Der Live-Checkout liegt unter `/home/<user>/code/motherplant.io` und verwendet inzwischen
`ux/grow-companion-v1`. Updates dort mit `sudo -n bash scripts/update.sh`.
Die Vorschau bleibt als separater, detached Worktree bestehen; main wird nicht verändert.

Vorschau über den eingerichteten SSH-Tunnel: http://localhost:13000
Backend des Teststacks: http://localhost:18000
Tunnel erneut öffnen:

```sh
ssh -N -L 13000:127.0.0.1:13000 -L 18000:127.0.0.1:18000 app.motherplant.io
```

Stack erneut starten (im Remote-Worktree):

```sh
sudo env POSTGRES_PORT=55432 MQTT_PORT=11883 MQTT_TLS_PORT=18884 MQTT_WS_PORT=19001 BACKEND_PORT=18000 FRONTEND_PORT=13000 docker compose -p motherplant-ux -f docker/docker-compose.yml up -d db mqtt backend frontend
```

## Browserprüfung

| Priorität | Geprüft |
| --- | --- |
| Grow Home | Desktop und mobil, Seed-Grow, unbekannte Messwerte, Timeline-Vorschau, Auswahlwechsel |
| Mobile Navigation | Fünf Ziele, 390 px und 320 px; bei 320 px kein horizontaler Überlauf; Sprache unter Mehr |
| Timeline Quick Add | Ereignis mit Titel und Notiz gespeichert und im Verlauf sichtbar |
| Insights | Leerer Datenbestand, Lernzustand, keine falsche Entwarnung, englische Texte |
| Camera | Leerzustand, echtes gespeichertes Testbild, Bildstreifen, Galerie-Direktlink |
| Onboarding | Alle sieben Schritte, ungültige Anzahl blockiert, Grow angelegt und danach ausgewählt |
| Mehr | Bestehende Funktionen verlinkt, Sprachwechsel Deutsch/Englisch, Datenfluss-Direktlink |

Testdaten liegen ausschließlich in der separaten Entwicklungsdatenbank: Seed-Grow,
`UX-Onboarding-Test`, Timeline-Testeintrag und ein mit `UX-Testbild` beschriftetes Repo-Logo.
Keine Browser-Konsolenfehler im abschließenden Abruf.

## Grenzen und weiterer Befund

Keine reale Kamera, Hardwaresteuerung oder externe KI geprüft. Der Testbestand enthält
keine langfristigen Sensormessreihen; deren fachliche Auswertung wurde nicht neu getestet.
Der zusätzliche, nicht zu den drei angeforderten npm-Checks gehörende
`scripts/i18n_check.py --strict` meldet 37 verwaiste Einträge im älteren Wörterbuch.
Der Prüfer kennt das separate Companion-Wörterbuch noch nicht; sein Bericht zu
Übersetzungslücken ist daher unvollständig. Die browsergeprüften Companion-Texte
verwenden jetzt das neue Wörterbuch über den zentralen Sprachprovider.


## UX-014 — Rückwege, Bildanalyse und Zielbereiche

Implementiert am 2026-09-04 im bestehenden lokalen Repository.

- Detailseiten erhalten einen sichtbaren Rückweg und Seitenpfad. Links behalten den
  Herkunftsbereich, verschachtelte Rückwege und Reiter in der URL. Die passende
  Hauptnavigation bleibt aktiv. Direkteinstiege erhalten ein sinnvolles Rückziel.
  Rückziele sind auf bekannte interne Seiten beschränkt und in der Länge begrenzt.
- Camera lädt ausschließlich Beobachtungen der angezeigten Bild-ID. Aufnahmezeit und
  Analysezeit sind getrennt sichtbar. Fehlende Auswertung, Laden und Fehler sind
  explizite Zustände. Der Analyse-Link öffnet exakt dieses Bild, auch außerhalb der
  zuletzt geladenen Galerie. Eine erneute Analyse wird nur auf Nutzeraktion ausgelöst.
  Bestehende automatische Backend-Abläufe wurden nicht verändert.
- Galerie-Beschriftungen und Bildanalyse-Links sind dauerhaft sichtbar, auch mobil.
- Zielbereiche haben einheitlich ausgerichtete Phasenzeilen, Status und Editieraktionen.
  Ein Editor gleichzeitig, beschriftete Minimum/Ziel/Maximum-Felder, Einheiten,
  Validierung, Abbrechen und Speichermeldung. Leere Werte bleiben unbestimmt; Nullwerte
  und Nachtwerte bleiben erhalten. Beim Grow-Wechsel werden Entwürfe verworfen.
  Direktes Wiederöffnen zeigt die gespeicherte Serverantwort statt alter Pollingdaten.

### Verifikation

- `npm test`: Typecheck, ESLint ohne Warnungen, Prettier und sechs Regressionstests grün.
- `npm run build`: alle 24 Routen erfolgreich gebaut.
- Browser: Camera → Galerie → ausgewählte Bildanalyse → Galerie → Camera, einschließlich
  Reload und Erhalt des Galerie-Reiters.
- Browser: ältere Analyse plus neuere Aufnahme in separater Simulationsdatenbank:
  Camera zeigt korrekt „noch nicht analysiert“, nicht den älteren Analyse-Text.
- Zielbereiche bei 1280, 390 und 320 Pixeln visuell geprüft; bei 320 Pixeln kein
  horizontaler Seitenüberlauf. Ungültige Grenzen blockiert, Abbrechen verwirft Entwurf,
  erfolgreicher Speichervorgang und sofortiges Wiederöffnen geprüft. Testwert danach
  auf ursprüngliche 24 °C zurückgesetzt.
- Kein echter kostenpflichtiger Modellaufruf für diese Prüfung. Analyse-Zuordnung
  zusätzlich mit isolierten Regressionstests abgesichert.
- Live-Update erfolgt nach Push aus dem tatsächlichen Live-Checkout über
  `scripts/update.sh`, einschließlich regulärem Backup und Healthcheck. Funktionale
  Schreibtests bleiben im Simulationsstack; die Live-Ansicht verlangt Anmeldung.
- Backend und Analysefunktionen bleiben vollständig erhalten. Kein Merge nach main.

Der bekannte Übersetzungs-Audit (UX-013) bleibt ein separates Arbeitspaket.


## UX-015 — Prüfung vom 2026-09-04 morgens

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


Der vom Benutzer gezeigte Screenshot enthält den alten Listen-Editor. Beide Server-
Checkouts standen beim Beginn auf `5c87f7f`; der Live-Container bindet tatsächlich
`/home/<user>/code/motherplant.io/frontend` ein. Die genaue Herkunft des alten Screenshots
ist damit nicht belegt. Der neue Editor wurde durch frisches Öffnen der Vorschau geprüft.
Live-Seiten nach dem Update neu laden, damit bereits geladener Client-Code ersetzt wird.

Die im UI genannten Auswertungsbedingungen stammen aus `backend/api/main.py`,
`backend/ai/insights.py`, `backend/ai/night_humidity.py` und
`backend/ai/recommendations.py`. Eine fehlende Erkenntnis bedeutet weder automatisch
„zu wenig Daten“ noch „Grow unauffällig“. Deshalb wird kein Lernfortschritt erfunden.
Die Live-Schreibprüfung bleibt wegen der erforderlichen Anmeldung ausgeschlossen;
Editor-Schreibtests verwenden ausschließlich die separate Simulationsdatenbank.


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


---

## Technisches Review nach dem Umbau (2026-09-04)

Gelesen wurde `main..ux/grow-companion-v1` als Ganzes. Neun Korrekturen, Begründungen im
JOURNAL-Eintrag desselben Tages. Die Reihenfolge ist die nach Betriebswirkung:

| Befund | Wirkung | Behoben in |
| --- | --- | --- |
| Grow-Assistent schrieb die Betriebsart immer | Zweiter Grow schaltete die Gerätesteuerung der **Anlage** ab, alle Grows auf Autonomie 0 | `app/start/page.tsx` |
| „Ich weiss es nicht" ergab einen Grow ohne Phasen | Keine Zielbereiche, keine Alarme — in der Oberfläche nicht nachtragbar | `app/start/page.tsx` |
| `crypto.randomUUID()` in den Beispielfragen | Wirft ausserhalb `localhost`/HTTPS; Knopf ohne Funktion im Heimnetz | `lib/assistant-entry.ts` |
| Zweites Wörterbuch ungeprüft | 26 stille Dubletten, 24 Waisen, neue Texte galten als unübersetzt | `lib/i18n.tsx`, `scripts/i18n_check.py` |
| `/ki` doppelt zu `/assistant` + `/bildanalyse` | Zwei Wege zu derselben Sache, einer ohne Pflege | Seite entfernt, keine Weiterleitung |
| Warteschleife der Bildauswertung ohne Abbruch | Bis zu zwei Minuten Anfragen nach dem Verlassen der Seite | `components/ImageAnalysis.tsx` |
| `Promise.all` für drei Messreihen | Eine fehlende Reihe blockiert die Klimavorschau dauerhaft | `app/page.tsx` |
| `/insights/readiness` ohne Antwortmodell, Abfrage jede Minute | Kein OpenAPI-Schema; teure Abfrage 60-mal je Stunde | `api/v1/insights.py`, `components/InsightProgress.tsx` |
| Camera lud 120 Datensätze für zwölf Bilder | Unnötige Last auf dem Hub | `app/camera/page.tsx` |

**Nicht behoben, als eigenes Paket vermerkt:** WP-151 — es gibt keinen Vorschau-Endpunkt
für Bilder. Camera-Startseite und Galerie liefern Originale, auch für Vorschauen von
120 Pixeln Breite.

**Nicht geprüft:** Browser. Diese Sitzung hat gelesen und korrigiert; die Prüfliste oben
stammt aus UX-012 bis UX-018 und ist nach diesen Änderungen nicht wiederholt worden.
