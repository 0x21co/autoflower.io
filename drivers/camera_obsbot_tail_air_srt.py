"""Edge-Kamera mit VISCA-PTZ, z. B. eine OBSBOT Tail Air per USB/UVC (WP-548).

**Wie `camera_edge.py`, nur zusaetzlich PTZ-faehig.** Die Kamera haengt per USB an einem
Raspberry Pi (UVC-Modus) und liefert ihre Bilder genau wie jede andere Edge-Kamera —
`capture()` laeuft hier nie, der Pi liefert von sich aus (§20). Der einzige Unterschied
zu `edge`: diese Kamera laesst sich zusaetzlich schwenken/neigen/zoomen, per
VISCA-over-IP ueber denselben Pi (`motherplant_edge/ptz.py`).

**Warum ein eigener Treibertyp und nicht einfach `edge` mit einer Extra-Einstellung:**
`CameraPlugin.ptz` ist eine Eigenschaft des **Treibers**, nicht der einzelnen Kamera-
Zeile (dasselbe Muster wie `remote`, siehe `media/camera.py`) — die Oberflaeche fragt
diese Eigenschaft ab, statt `driver_type == "..."` zu pruefen oder ein zusaetzliches
Feld an jeder Kamera zu pflegen.

**Nachtrag (01.11.):** Dieser Treiber hiess urspruenglich fuer SRT-Video — die Kamera
sollte ihr Video per SRT direkt zu einem Medienserver bei Hetzner senden, am Pi und am
Backend vorbei. Das erwies sich als nicht zuverlaessig genug fuer den vorhandenen
Heimanschluss (siehe `docs/adr/0036-srt-statt-rtsp-fuer-ptz-kameras.md`, Nachtrag) und
wurde verworfen — die Kamera liefert jetzt wie jede andere Edge-Kamera per USB/UVC.
Die PTZ-Faehigkeit war davon unabhaengig und bleibt bestehen.

**`driver_config` ist gerichtet an den Raspberry Pi, nicht an dieses Backend:**

```json
{"visca_host": "<Kamera-IP im LAN des Pi>", "visca_port": 52381}
```

Geht ausschliesslich an den Edge Node (`GET /api/v1/ingest/cameras/{id}/config`) — der
Pi haelt die Verbindung zur Kamera, nicht das Backend (wie bei `camera_edge.py`).

**PTZ ist kein Aktor** (bewusste Entscheidung, 2026-11-01): eine Bewegung der Kamera wirkt
nicht auf Klima oder Pflanze und läuft deshalb nicht durch das Actuation Gateway (ADR-0004).
"""

from __future__ import annotations

from core.errors import DriverError
from media.camera import BaseCamera, CameraPlugin, Frame

DRIVER_TYPE = "obsbot_tail_air_srt"
"""Der Name blieb aus der urspruenglichen SRT-Variante stehen (01.11.) — ihn jetzt zu
aendern wuerde jede bestehende Kamera-Zeile mit diesem `driver_type` verwaisen lassen."""


class EdgePtzCamera(BaseCamera):
    """Platzhalter in der Datenbank fuer eine PTZ-faehige Edge-Kamera.

    Wie bei `EdgeCamera`: was die Kamera technisch einstellt, steht nicht hier, sondern
    in der oertlichen `config.yaml` des Pi.
    """

    driver_type = DRIVER_TYPE

    async def capture(self) -> Frame:
        raise DriverError(
            f"Die Kamera '{self._camera_id}' hängt an einem Camera Edge Node und wird "
            "von dort geliefert — sie lässt sich von hier aus nicht auslösen. Über die "
            "Oberfläche lässt sich stattdessen eine Aufnahme **anfordern**; der Node holt "
            "sie beim nächsten Abruf ab (ADR-0029)."
        )


CAMERA = CameraPlugin(
    driver_type=DRIVER_TYPE,
    factory=EdgePtzCamera,
    version="0.2.0",
    description="Edge-Kamera mit VISCA-PTZ (z. B. OBSBOT Tail Air per USB/UVC)",
    config_schema={
        "visca_host": {"type": "string", "required": True},
        "visca_port": {"type": "integer", "required": False, "default": 52381},
    },
    # Weder Aufnahme noch Auslösung gehen von hier aus (wie bei `camera_edge.py`) —
    # und zusaetzlich PTZ-faehig, was der Endpunkt abfragt statt den Treibernamen zu
    # kennen (`media/camera.py::CameraPlugin.ptz`).
    remote=True,
    ptz=True,
)
