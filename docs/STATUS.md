# STATUS
Stand: 2026-11-05 · Commit: siehe `git log -1` (Live-Stand `b612054`; danach `fc1ce19` Playbooks, deployed)

Diese Datei ist der Wiedereinstiegspunkt: wo das Projekt steht, was bekannt unfertig ist und
was als Nächstes ansteht. Die Geschichte der Änderungen steht in
[`CHANGELOG.md`](CHANGELOG.md), offene Entscheidungen in [`OPEN_QUESTIONS.md`](OPEN_QUESTIONS.md),
getroffene Entscheidungen in [`adr/`](adr/).

## Englische Dokumentation unter `docs/en/` (2026-12-06, angefangen, nicht fertig)
- Entscheidung des Benutzers: Spiegel der Struktur unter `docs/en/` (Originale bleiben), Umfang „öffentliche Kerndoku“
  ohne CHANGELOG, STATUS, REVIEW, DEVELOPMENT, CLAUDE/AGENTS, OPEN_QUESTIONS. Dateinamen bleiben identisch zu den deutschen.
- **Fertig:** `README` (jetzt das Haupt-`README.md` im Repo-Root; die deutsche Fassung liegt unter `docs/README.de.md`), `CONTRIBUTING`, `THIRD_PARTY`, `FEATURES`, `ARCHITECTURE`, `MQTT`, `CLOUD`, `SPEC`, `BETRIEB`, `ANALYSE_UND_DATENLEBENSZYKLUS`, `GROW-DELETION`, `PFLANZENINTELLIGENZ_PRODUKTKONZEPT`, `KI_VISION_HARDWAREPLAN`, `AGENTEN_KONZEPT`, `product/*` (8 Dateien; AI_CONTEXT, CURRENT_IMPLEMENTATION, PRODUCT_CONCEPT, UX_VISION waren schon englisch und sind unverändert kopiert), `design/*` (nur die Markdown-Dokumente inkl. `redesign-2026/`; die HTML-Mockups bleiben deutsche Prototypen), `adr/0001`–`0039` (alle 40 Dateien), `BENUTZERHANDBUCH` (komplett bis B.17; Anker `#grows-loeschen` und `#die-autonomiestufen-0-bis-5-im-detail` sind gesetzt).
- **Wiedereinstieg:** als Nächstes die übrigen Konzeptdokumente in `docs/` nach `docs/en/` (gleiche Dateinamen).
- **Offen:** `CAMERA_EDGE_NODE`, `GROW-COMPANION-QA`, `KLIMA_AUTOMATIK_EINFACH_ERKLAERT`, `SAATGUT_WISSENSBASIS`, `TELEGRAM-NACHRICHTEN`,
  `VISION_EDGE_SENSOR_FUSION`, `WP-245_CLOUD_NODE_SENSOR_PARITY`, `WP-246_VISION_EDGE_SENSOR_FUSION` sowie `SECURITY.md` und `DEPLOY.md`
  im Wurzelverzeichnis. Verlinkungen auf noch fehlende Dateien laufen bis dahin ins Leere; die Liste steht auch in
  `README.md` (Repo-Root) (Abschnitt „Translation status“).
- Konventionen der Übersetzung: Befehle, Shell-Variablen und Unterbefehle der Skripte (`instance.sh anlegen`, `PROJEKT`, …) bleiben
  unverändert deutsch, weil sie so ausgeführt werden; die Bedeutung steht in Klammern. Links auf nicht übersetzte Dateien zeigen auf
  das deutsche Original (`../STATUS.md`, `../DEVELOPMENT.md`, …), Links auf Code und Skripte tragen `../../`.
- Die Übersetzung ist von Hand gemacht und nicht gegengelesen. Beim Ändern der deutschen Originale gibt es keine Prüfung, die den
  englischen Stand mitzieht.

## Oberfläche: Graphit und Kopfkacheln (2026-11-07, WP-565, deployed `4939ec4`)
- Gebaut: Farbschema Graphit (Standard) und Nachtwald (alt) umschaltbar (`lib/theme.ts`, `components/Farbschema.tsx`,
  `app/graphit.css`), obere Navigationsleiste ab 861 px, Heute bleibt wie zuvor
  (Ring-, Licht-Kachel und Tagesdiagramm wurden auf Wunsch wieder entfernt). Entscheidung: `adr/0039-farbschema-graphit-umschaltbar.md`.
- Geprüft: Typecheck, ESLint, Prettier, 89 Frontend-Tests, i18n-Skript (im Container `node:22-alpine`). **Nicht** geprüft: Aussehen im
  Browser, `next build`, andere Seiten außer „Heute“ unter Graphit (Kontraste, fest eingetragene Farben in `globals.css`/`camera.css`).
- Ebenfalls gebaut: Farbschema-Umschalter unter „Mehr“ (für das Smartphone). Die fest eingetragenen Farben außerhalb des Token-Blocks sind fast nur Schwarz-/Weißtöne für Kamera
  und Overlays (unkritisch); drei Töne in `heute-entwurf.css` wurden auf Variablen umgestellt. Die Quellenfarben (Violett/Blau) in den
  Ereignissen und die Diagrammreihen (`--series-*`) bleiben bewusst mehrfarbig.
- **Wiedereinstieg:** `cd frontend && npm run dev`, alle Seiten in beiden Schemata ansehen (Kontrast, Abstände der oberen Leiste bei
  schmalen Tablets 861–1100 px, Diagramm mit echten Daten); danach deployen, wenn der Benutzer es verlangt.
- **Live-Ordner neu aufgebaut (2026-11-07):** Beim Aufräumen von `.updates` wurde `/home/thomas/motherplant.io` bis auf Reste gelöscht
  (Reste in `/home/thomas/motherplant.io.rest-20261107`, bei Bedarf löschen). Neu geklont aus `origin`; die `.env` wurde aus den laufenden
  Containern rekonstruiert (Konfig-Hashes aller vier Container stimmten danach exakt). `docker/.env` ist wieder der Verweis auf `../.env`.
  Nicht wiederhergestellt: alte Update-Sicherungen in `.updates`, `certs/` (war ohne TLS-Proxy leer). Datenbank-Passwort stand in einer
  Chat-Ausgabe: bei Gelegenheit ändern.
- Falle: Der Frontend-Bau lädt Google Fonts (`next/font`) aus dem Netz; ein Lauf scheiterte einmal daran (`Module not found …font/google/font`),
  der zweite ging durch. Nach einem Fehlschlag `update.sh` einfach wiederholen; die laufenden Container bleiben dabei unberührt.
- Falle: `tests/automation-levels` und `nodeSetup` lesen `../backend/tests/fixtures` und brauchen das Container-Layout
  (`/frontend`, `/backend`); im Einzelordner-Mount schlagen sie fehl, das ist kein Fehler im Code.

## Agent Baustein 1 (2026-11-05, `fc1ce19`, deployed)
- Playbooks `karten` (alle Use-Case-Karten, Sprachmodus, phasenabhängige Vorschläge, Einstieg) und `notizen` (Notiz per Satz,
  Tagebuch-Suche), DE/EN, in `backend/api/mcp_playbooks/`; Regeln um „Direkt ausführen" ergänzt.
- **Offen:** `tests/test_mcp_task_tools.py` lief auf dem Entwicklungsrechner nicht (pytest fehlt) — nur per Skript geprüft; vor dem
  Deploy mit Docker-Check laufen lassen. Lint-/mypy-Fehler in `api/mcp.py:477`, `api/v1/grows.py:805` bestanden schon vorher (WP-549).
- **Zurückgestellt:** Notizen-Suche per Index (WP 7.2), API-Validierung der Notiz-Typen, Baustein 2 (Hintergrundhandeln).
- Karten sind reine Prompts: ob echte Clients (Sprachmodus) sie gut nutzen, ist ungetestet.

## Übergabe 2026-11-03: MCP und Agenten-Zusammenarbeit (WP-550 bis WP-564)

**Ausgerollt auf `seed.autoflower.io`** (Live-Stack `/home/thomas/motherplant.io`, Update mit
`sudo -n bash scripts/update.sh`). Entscheidungen: [`adr/0037-mcp-server-je-instanz.md`](adr/0037-mcp-server-je-instanz.md),
[`adr/0038-agenten-zusammenarbeit.md`](adr/0038-agenten-zusammenarbeit.md); Gesamtbild:
[`AGENTEN_KONZEPT.md`](AGENTEN_KONZEPT.md); Bedienung: [`BETRIEB.md`](BETRIEB.md) §14.

**Was gebaut ist** (alles in `backend/api/`, getestet in `backend/tests/`):
- `mcp.py`: MCP-Server `POST /mcp` (Streamable HTTP, zustandslos, ohne SDK). Werkzeuge `api_search`, `api_describe`,
  `api_read`, `api_write` plus Aufgaben-Werkzeuge in `mcp_tools.py` (`grow_status`, `grow_report` mit `format: markdown`,
  `grow_history`, `grow_diagnose`, `setup_checklist`, `propose_change`), `playbook_get`, MCP-Prompts und -Resources.
- `mcp_playbooks/*.md` + `mcp_playbook_store.py`: Playbooks Deutsch/Englisch (`rules`, `status`, `history`, `diagnose`, `setup`), ohne Zielwerte.
- `auth_guard.py`: Bearer-Token (`afl_…`), Umfang `read`/`write`, Sperrliste `AGENT_BLOCKED` (Sicherheitsgrenzen, Autonomie-Level,
  Benutzer/Tokens, Backup-Restore, Firmware), `agent_refusal()`; Autonomie-Level im Body von `PATCH/POST /grows` über `deps.refuse_agent`.
  **Agenten dürfen Geräte schalten** (bewusst, Entscheidung des Benutzers; Safety Policy greift weiter).
- `v1/auth.py` (`/auth/tokens`), `auth/models.py` (`ApiToken`, `OAuthClient`, `OAuthFlow`, `AgentProposal`), Migrationen `0082`, `0083`.
- `oauth.py`: OAuth 2.1 mit PKCE (S256), dynamische Registrierung, Anmelde- und Freigabeseite, Refresh. Endpunkte `/oauth/*`, `/.well-known/oauth-*`.
- `v1/agent_proposals.py`: Agent schlägt Sicherheitsgrenzen/Autonomie-Level vor, nur `admin` gibt frei (`approve`/`reject` für Agenten gesperrt).
- Frontend: Einstellungen → System → „Agenten-Zugang (MCP)" (`components/AgentTokens.tsx`) und „Vorschläge von Agenten" (`components/AgentProposals.tsx`).
- `MOTHERPLANT_MCP_ENABLED` (Standard an). nginx-Vorlagen in `docker/proxy/`, `docker/nginx/`.
- Behoben: Backup-Zeitplan sicherte alle 5 Minuten (`migration-…`-Ordner galt als „neuestes"), jetzt `core/backup.py: scheduled()`.

**Nicht erledigt / offen:**
1. **Noch nie mit einem echten Client geprüft:** Claude-Desktop-Connector per OAuth gegen `https://seed.autoflower.io/mcp`, ChatGPT (Developer Mode).
   Die Aussagen zu ChatGPT stützen sich auf Dritt-Quellen (nur Werkzeuge, OAuth/keine Anmeldung, nur entfernte HTTPS-Server); vor dem Verlass die OpenAI-Doku prüfen.
2. **F-008** in `OPEN_QUESTIONS.md`: braucht jede Kundeninstanz ein eigenes Zertifikat für MCP (Wildcard oder je Instanz), und wie ist es bei Instanzen ohne öffentlichen Namen.
3. **Kundeninstanzen (`update.sh --cloud`) sind nicht aktualisiert**; nginx-Vorlagen auf einer Kundenmaschine nicht erprobt.
4. Zurückgestellt: Fotos als Bildinhalt, PDF-Download-Link (siehe `AGENTEN_KONZEPT.md`, Ausgabeformate).
5. Lokal ohne `REQUIRE_AUTH` ist MCP nur über API-Login + Token nutzbar (curl-Beispiel in `BETRIEB.md` §14.1); die Oberfläche selbst dort nicht geprüft.
6. Der volle Backend-Testlauf zeigte zuletzt nur einen (inzwischen behobenen) Fehler; die Ergebniszeile wurde nicht mitgeschrieben. `mypy` meldet 2 alte Fehler in `api/v1/grows.py:805`.

**Falle: Rechner und Test-Umgebung.**
- Der Entwicklungs-/Live-Rechner hat 3,8 GB RAM (Swap jetzt 4 GB, `swappiness=10`) und `/` ist knapp (um 90 %). `pytest -n 8` zusammen mit `npm ci` hat ihn in den OOM getrieben:
  Backend-Tests mit `-n 2`, Frontend-Prüfung nacheinander. Aufräumen lohnt: `/home/thomas/motherplant.io/.updates` (11 GB), Volume `motherplant_backup-data` (nach der Korrektur
  schrumpft es selbst), `docker image prune -a`, `docker builder prune`.
- Tests laufen im Compose-Projekt `aftest` (eigene `.env` im Klon mit Ports 25432/21883/…; **nie** das Projekt `motherplant`, das ist die Live-Instanz).
  Reste von mir: Volumes `aftest_*` (db-data ~330 MB, frontend-modules ~520 MB), Container `aftest-*` (gestoppt).
- **Arbeitsordner:** `/home/thomas/autoflower.io-public` (Klon des öffentlichen Repos). `/home/thomas/autoflower.io` ist das eingefrorene Archiv (alte Historie, alte
  E-Mail, `origin` zeigt trotzdem aufs öffentliche Repo: dort nie pushen). Git-Identität nur `0x21 <mail@0x21.co>` (global gesetzt).
- **Host-nginx** von `seed.autoflower.io`: `/etc/nginx/sites-available/seed.autoflower.io` (Sicherung `….bak-mcp-20261103T220248Z`), enthält den `/mcp`/`/oauth`-Block;
  geändert mit `sudo -n`, `nginx -t`, `systemctl reload nginx`. Backend `127.0.0.1:3102`, Frontend `3101`.
- **Aufräumen, wenn gewünscht:** OAuth-Test-Client „smoke" in Tabelle `oauth_client`; der Token `claude` (Präfix `afl_-8Uf`, `write`) wurde im Chat offengelegt und sollte
  in der Oberfläche widerrufen werden. Auf dem Mac des Benutzers steht ein alter `mcpServers`-Eintrag mit festem Token in `claude_desktop_config.json`.

## Aktuelles Arbeitspaket
WP-548 — PTZ-Fernsteuerung für die OBSBOT Tail Air · Status: IN_PROGRESS

## Was an WP-548 steht
- Backend: `CameraPlugin.ptz`, Migration `0081`, Treiber `obsbot_tail_air_srt`,
  `POST /api/v1/cameras/{id}/ptz`, `GET /api/v1/cameras/drivers` liefert `ptz`.
- Edge-Dienst (`edge/camera-node`): PTZ per VISCA über IP (`ptz.py`), Config-Feld
  `remote_camera_id`, das die entfernte Kamera von der lokalen trennt.
- Frontend: PTZ-Bedienelemente und Node-Feld im Kamera-Formular.
- **SRT-Live-Video ist verworfen.** Es blieb auf einem instabilen Heimanschluss auch mit
  Relay-Fix und 4 s Latenzpuffer unzuverlässig. Das Video läuft wieder über den USB/UVC-Pfad
  (`camera_edge`-Treiber); MediaMTX, `srt-relay`, `/hls/`, `srt_forward.py`, der
  `watch`-Endpunkt und `hls.js` sind entfernt. Die Entscheidungsgeschichte steht in
  `docs/adr/0036-srt-statt-rtsp-fuer-ptz-kameras.md` und `docs/CAMERA_EDGE_NODE.md`.

## Bekannte Grenzen
- **VISCA-Bytefolgen für PTZ sind nicht an echter Hardware verifiziert** (Modulkopf
  `edge/camera-node/motherplant_edge/ptz.py`). Falls eine Bewegung ausbleibt, hilft ein
  Paketmitschnitt auf UDP 52381 während eines Klicks.
- Der Treibername `obsbot_tail_air_srt` ist historisch geblieben. Eine Umbenennung würde
  bestehende Kamera-Zeilen verwaisen lassen.

## Nächste Schritte
- MCP (ADR-0037, ADR-0038) ist gebaut und ausgerollt: Tokens, `/mcp`, Aufgaben-Werkzeuge, Playbooks DE/EN,
  Vorschlags-Warteschlange, OAuth, nginx, `BETRIEB.md` §14. **Offen:** ein Test mit einem echten Client
  (Claude-Desktop-Connector per OAuth gegen `https://seed.autoflower.io/mcp`, ChatGPT); Fotos als Bildinhalt und PDF-Link
  (zurückgestellt); die Aussagen zu ChatGPT stützen sich auf Dritt-Quellen, vor dem Verlass die OpenAI-Doku prüfen.
- **Falle (Testlauf):** der Entwicklungsrechner hat 3,8 GB RAM. `pytest -n 8` zusammen mit `npm ci`
  hat ihn in den OOM getrieben; Backend-Tests mit `-n 2` und Frontend-Prüfung nacheinander fahren.
- WP-549: Backend-Tests, Lint und `edge/camera-node` auf einer frischen Arbeitskopie
  lauffähig machen; ein Teil der bekannten Fehlschläge ist dort eingetragen.
- Die PTZ-Bytefolgen mit echter Hardware gegenprüfen.

## Hinweise für Betreiber
- Anleitung zu Installation, Updates und Backups: [`BETRIEB.md`](BETRIEB.md) und
  [`../DEPLOY.md`](../DEPLOY.md).
- `scripts/check.sh` startet Datenbank und Broker über Docker Compose. Läuft auf demselben
  Rechner bereits eine Produktivinstanz, eine eigene Compose-Projekt-ID und eigene Ports
  verwenden (`COMPOSE_PROJECT_NAME`, `POSTGRES_PORT`, `MQTT_PORT`, `MQTT_TLS_PORT`,
  `MQTT_WS_PORT`), damit die Tests die Produktions-Datenbank nicht berühren.
- Ein Edge-Knoten mit mehreren Kamera-Zeilen braucht je Zeile eine eigene Fernkonfig;
  `remote_camera_id` trennt die lokale von der entfernten Kamera (`_fern_entfernt` in
  `main.py`). Beim nächsten ähnlichen Feature früh prüfen, welche Kamera-Zeile ein Signal
  betrifft.
