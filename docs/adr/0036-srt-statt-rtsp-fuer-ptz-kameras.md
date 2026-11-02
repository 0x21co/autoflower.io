# ADR-0036 — SRT statt RTSP für eine PTZ-Kamera hinter NAT, PTZ kein Aktor

**Datum:** 2026-11-01 · **Status:** teilweise verworfen (siehe Nachtrag vom selben Tag
ganz unten — der SRT-Video-Teil wurde noch am Einführungstag zurückgenommen, der
PTZ-Teil gilt weiter) · **Spec:** §26 · **ADR:** 0030/0031 (bisherige Live-Ansicht),
0004 (Actuation Gateway) · **WP:** 548

## Kontext

Eine OBSBOT Tail Air (PTZ-Kamera mit RTSP- und SRT-Ausgang) soll als Kamerasource
eingebunden werden. Das Hauptsystem läuft bei Hetzner, die Kamera zuhause hinter
NAT/CGNAT. Zusätzlich soll sich die Kamera per Zoom/Pan/Tilt aus der Oberfläche
fernsteuern lassen, unabhängig von der OBSBOT-App.

Die bisherige Live-Ansicht (ADR-0030/0031) ist ein rollierender Einzelbild-Strom
(`multipart/x-mixed-replace`), kein echtes Video — dafür war sie nie gedacht, und die
Latenz/Bildrate einer PTZ-Kamera braucht mehr.

## Entscheidung 1: SRT im Caller-Modus statt RTSP

RTSP ist pull-basiert: ein Client verbindet sich *in* die Kamera hinein. Hinter NAT
bräuchte das Port-Forwarding am Heimrouter des Benutzers — unschön, unsicher, und ohne
Fehlerkorrektur für Paketverlust über das freie Internet (RTSP ist für LAN gedacht).

SRT kennt einen **Caller-Modus**: die Kamera verbindet sich *ausgehend* zu einem
SRT-Listener bei Hetzner. Kein Port-Forward nötig — dieselbe Eigenschaft, die den Camera
Edge Node (§20, ADR-0029) hinter jedem Router ohne Portfreigabe betreibbar macht, nur
für Video statt Standbilder. Dazu Verschlüsselung und ARQ/FEC gegen Paketverlust.

**Server-seitig:** MediaMTX als SRT-Listener/HLS-Gateway (`docker/mediamtx/`), als
eigener, austauschbarer Dienst neben dem Backend — das Backend sieht die Videobytes nie,
nur den Pfadnamen (`Camera.driver_config.srt_path`). Die Live-Ansicht der Oberfläche geht
wie beim bisherigen Kamerastrom (ADR-0031) am Next.js-Rewrite vorbei, direkt durch den
Kantenproxy zu MediaMTX (`/hls/`).

## Entscheidung 2: PTZ per VISCA-over-IP, relayed über den Camera Edge Node

RTSP/SRT tragen keinen Steuerkanal. Die Tail Air unterstützt VISCA-over-IP (von OBSBOT
offiziell dokumentiert, https://www.obsbot.com/explore/obsbot-tail-air/visca-over-ip),
das Erreichbarkeit im selben LAN wie die Kamera braucht.

Ein Raspberry Pi im selben LAN übernimmt das Relais: die Anlage legt einen PTZ-Wunsch
ab (`POST /api/v1/cameras/{id}/ptz`), der Pi holt ihn über denselben Fernkonfig-Kanal ab,
den WP-547 für den Aufnahmetakt etabliert hat (`GET /api/v1/ingest/cameras/{id}/config`,
additiv um `ptz_command`/`ptz_command_requested_at`), und setzt ihn lokal per
VISCA-over-IP (UDP) um (`edge/camera-node/motherplant_edge/ptz.py`).

**Kein neuer Weckruf-Mechanismus.** Wer eine Kamera schwenkt, sieht praktisch immer
gleichzeitig zu — der bestehende Live-Ansicht-Zustand (`stream_requested_until`) ist
schon das richtige Signal. Der Node fragt während der Live-Ansicht alle
`fernkonfig.ABRUF_S_DRINGEND` (2 s) statt alle `ABRUF_S` (60 s) ab, statt einen zweiten
Mechanismus parallel zum Weckruf aus WP-450/ADR-0034 zu bauen.

**Bekannte Latenz-Grenze, bewusst in Kauf genommen:** der Pi hat keinen eingehenden Port
(§20) — er fragt nach, statt angesprochen zu werden. PTZ ist damit Schrittsteuerung im
Sekundentakt, kein Joystick mit Sub-Sekunden-Gefühl. Das ist eine Grenze der
bestehenden Sicherheitsarchitektur, kein Implementierungsdetail, das man später "schnell
nachbessert".

## Entscheidung 3: PTZ ist kein Aktor im Sinn von ADR-0004

Eine Kamera ist laut `media/camera.py` eine Quelle, kein Aktor — sie hat nichts zu
schalten, das auf die Anlage wirkt. Eine PTZ-Bewegung bewegt Hardware (Motoren in der
Kamera), aber **nicht** Klima oder Pflanze. Sie läuft deshalb **nicht** durch das
Actuation Gateway/die Safety Policy Engine, sondern über einen eigenen, schlanken Pfad
analog zu `capture()` bzw. `capture_requested_at`.

## Konsequenzen

- Neuer Treibertyp `obsbot_tail_air_srt` (`drivers/camera_obsbot_tail_air_srt.py`):
  `remote=True` (wie `camera_edge`, der Hub fragt nie `capture()` ab) und `ptz=True`
  (neue `CameraPlugin`-Eigenschaft).
- Zwei neue, nullable Spalten an `Camera`: `ptz_command`, `ptz_command_requested_at`
  (Migration `0081_camera_ptz_command.py`) — dasselbe Zeitstempel-statt-Zustand-Muster
  wie `capture_requested_at`, keine Warteschlange.
- MediaMTX als neuer, optionaler Dienst (`docker-compose.yml`, Profil `srt-camera`) —
  startet nicht mit dem normalen Stack, weil die meisten Installationen keine solche
  Kamera haben.
- Die VISCA-Bytefolgen in `ptz.py` sind **nicht an echter Hardware verifiziert** — zwei
  kursierende UDP-Kapselungsvarianten gefunden, keine verbindliche Spezifikation. Vor
  dem ersten echten Einsatz gegenprüfen (Modulkopf `ptz.py`).
- Diese Entscheidung ist **nicht** auf das Multi-Tenant-Overlay (`docker-compose.
  instance.yml`, ADR-0025) übertragen — MediaMTX ist bisher ein Host-Singleton, kein
  Dienst je Instanz. Eine zweite PTZ-Kamera auf einem Cloud-Host braucht eine eigene
  Entscheidung.

## Nachtrag (01.11., mit echter Hardware verifiziert): SRT-Relay vor MediaMTX

An der echten Tail Air bestätigt: im SRT-Caller-Modus schickt sie als SRT-Stream-ID
immer den konfigurierten **Host-Namen** (`seed.autoflower.io`), unabhängig davon, was im
„Stream ID"-Feld der App eingetragen ist — eine Firmware-Eigenheit, mehrfach
nachgestellt (App/Kamera-Neustart, Feld neu gesetzt, mit/ohne Präfix `publish:`, immer
dasselbe Ergebnis). MediaMTX verlangt zwingend `action:pfadname[:query]` als Stream-ID
und lehnt jede andere Form mit `invalid stream ID` ab — es gibt keine Einstellung, die
das aufweicht (das SRT-Protokoll selbst erzwingt kein Format, das ist eine
MediaMTX-eigene Konvention, siehe `bluenviron/mediamtx` Issue-Diskussionen zu
Blackmagic-Encodern mit demselben Grundproblem).

**Lösung: ein kleiner SRT-Relay vor MediaMTX** (`docker/srt-relay/`, `srt-live-transmit`
aus `srt-tools`, reines Byte-Kopieren ohne Transkodieren). Er nimmt die Kamera auf dem
öffentlichen Port entgegen, **ignoriert ihre Stream-ID vollständig** und meldet sich bei
MediaMTX (jetzt nur noch lokal erreichbar) mit der richtigen. Konsequenz: pro
SRT-Kamera eine eigene Relay-Instanz mit eigenem öffentlichen Port — für den
Normalfall (eine Kamera) einfacher als ein Relay, der mehrere Kameras an einem Merkmal
unterscheiden müsste, das die Kamera nicht zuverlässig mitschickt.

## Nachtrag (01.11., noch am selben Tag): SRT-Video verworfen, zurück zu USB/UVC

Auch mit dem Relay-Fix und einem auf 4000 ms erhöhten SRT-Latenzpuffer (gegen
Paketverlust) blieb die Strecke Pi → Hetzner instabil: wiederkehrende
mehrsekündige Verzögerungsspitzen, der TS-Strom ließ sich bei MediaMTX danach nicht
mehr fehlerfrei parsen, der Stream brach nach kurzer Zeit ab — reproduzierbar, auch
nach Reduktion der Kamera-Auflösung auf 720p. Eine Bufferbloat-/Kapazitätsgrenze des
konkreten Heimanschlusses, kein Software-Fehler, der sich mit mehr Tuning lösen ließ.

**Entscheidung des Benutzers: SRT-Video komplett verwerfen, zurück zum bewährten
USB/UVC-Pfad** (wie jede andere Edge-Kamera, `camera_edge`-Treiber-Muster) — kein
echtes Video mehr, dafür zuverlässig und unabhängig von der Upload-Bandbreite.
Entfernt: `docker/mediamtx/`, `docker/srt-relay/`, die `/hls/`-Nginx-Location, der
`srt_forward.py`-Edge-Dienst, `POST /api/v1/cameras/{id}/watch`, `hls.js` im
Frontend. **Nicht entfernt, bewusst auf Benutzerwunsch:** die PTZ-Fernsteuerung
(VISCA-over-IP) — unabhängig vom Video-Transportweg, bleibt über
`motherplant_edge/ptz.py` bestehen, jetzt kombiniert mit USB/UVC-Bildaufnahme auf
derselben (oder einer zweiten, siehe `docs/CAMERA_EDGE_NODE.md` §18a) Pi-Instanz.

Der `obsbot_tail_air_srt`-Treiber (`drivers/camera_obsbot_tail_air_srt.py`) bleibt als
Treibername bestehen (eine Umbenennung hätte die existierende Kamera-Zeile verwaist),
liefert aber inhaltlich jetzt denselben Vertrag wie `camera_edge` — nur zusätzlich
`ptz=True`. Zwei Backend-Spalten (`Camera.ptz_command`, `ptz_command_requested_at`,
Migration `0081`) und der `POST /cameras/{id}/ptz`-Endpunkt bleiben unverändert in
Betrieb.
