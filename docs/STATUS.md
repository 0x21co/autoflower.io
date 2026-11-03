# STATUS
Stand: 2026-11-02

Diese Datei ist der Wiedereinstiegspunkt: wo das Projekt steht, was bekannt unfertig ist und
was als Nächstes ansteht. Die Geschichte der Änderungen steht in
[`CHANGELOG.md`](CHANGELOG.md), offene Entscheidungen in [`OPEN_QUESTIONS.md`](OPEN_QUESTIONS.md),
getroffene Entscheidungen in [`adr/`](adr/).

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
- MCP-Server: Entscheidung in `adr/0037-mcp-server-je-instanz.md` (WP-550 bis WP-557, Reihenfolge dort).
  Beginnen mit WP-551 (API-Tokens), sobald WP-548 abgeschlossen ist.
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
