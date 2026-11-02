# motherplant-camera

Der gemeinsame V4L2-Kern: alles, was über eine USB-/UVC-Kamera zu wissen ist, an **einer**
Stelle (`docs/CAMERA_EDGE_NODE.md` §26).

```text
                       motherplant_camera
                              |
        +---------------------+---------------------+
        |                                           |
drivers/camera_v4l2.py                       motherplant_edge
(Backend-Kameraplugin am Local Hub)          (Camera Edge Node auf dem Raspberry Pi)
```

Zwei Abnehmer mit zwei Laufzeiten: das Backend läuft im Container mit Quellwurzel `/app`
(ADR-0006, kein `pip install`), der Edge Node ist eine eigenständige Installation auf einem
Pi. Nur ein installierbares Paket bedient beide, ohne dass eine Seite die
Verzeichnisstruktur der anderen kennen muss.

## Keine Abhängigkeiten, und das ist Absicht

Der Kern spricht über `v4l2-ctl` mit der Kamera — dieselbe Entscheidung wie im Treiber, aus
dem er stammt: ein Systemwerkzeug statt einer kompilierten Python-Abhängigkeit (kein
`opencv-python`). Damit ist er auf Raspberry Pi OS Lite ohne Compiler installierbar.

## Module

| Modul | Inhalt |
|-------|--------|
| `discovery` | welche Kameras da sind — und die **stabile Kennung** statt `/dev/videoX` |
| `controls` | Bildeinstellungen lesen, benennen und in der **richtigen Reihenfolge** setzen |
| `v4l2` | die Aufnahme: Argumentzeile, Warmlauf, Prüfung auf ein gültiges JPEG |

Zwei Dinge darin sind an echter Hardware teuer gelernt und stehen deshalb hier und nicht
zweimal:

- **Die Kennung ist `046d:085e:7AC013F9:0`, nicht `/dev/video0`.** Ein Gerätepfad wechselt
  beim Umstecken und nach jedem Neustart; danach nimmt der Zeitplan von der falschen Kamera
  auf, ohne dass irgendetwas fehlschlägt.
- **Automatik zuerst abschalten, dann den Wert setzen.** In der anderen Reihenfolge nimmt
  `v4l2-ctl` den Wert **ohne Fehler** entgegen und verwirft ihn.

## Einbinden

Der Edge Node installiert es (`edge/camera-node/scripts/install.sh`). Das Backend bekommt es
als Mount in die Quellwurzel — `docker/docker-compose.yml` hängt
`libs/motherplant-camera/motherplant_camera` nach `/app/motherplant_camera`, und
`docker/Dockerfile.backend` kopiert es in beide Stufen. **Wer einen weiteren Ort baut, an
dem `drivers/` landet, braucht den Kern dort auch** — sonst fällt `drivers/camera_v4l2.py`
beim Import um.

Weil das Paket im Container neben `core` und `media` liegt, prüft `scripts/check.sh lint`
es mit der Konfiguration aus `backend/pyproject.toml` mit. Die `[tool.ruff]`-Sektion hier
hält beide Seiten deckungsgleich; ohne sie hätte `ruff format` zwei Meinungen über dieselbe
Datei.

## Tests

Der Kern wird von beiden Seiten geprüft: `edge/camera-node/tests/test_camera_core.py` (30
Tests, ohne Hardware) und die bestehende Backend-Testreihe über den Treiber
(`backend/tests/test_camera_discovery.py`, `test_camera_controls.py`, `test_camera_v4l2.py`).

Im Produktionscontainer setzt `MOTHERPLANT_CAMERA_DEVICE_ROOT` den privaten Ordner
für Videoknoten (Standard außerhalb dieses Images: `/dev`). Der Ordner muss existieren
und dem laufenden Benutzer gehören. Stabile USB-Kennungen werden dadurch nicht verändert.
Details und Berechtigungsentscheidung: `docs/adr/0033-private-kameraknoten.md`.
