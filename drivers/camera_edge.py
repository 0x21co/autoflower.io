"""Kamera, die von einem Edge Node beliefert wird (WP-218, `docs/CAMERA_EDGE_NODE.md`).

**Ein Treiber, der nie aufnimmt** — und das ist kein Widerspruch, sondern der Punkt.

Eine Kamera am Raspberry Pi hängt an einem anderen Rechner als das Backend. Sie wird
nicht abgefragt; sie liefert von sich aus (§20: alle Verbindungen gehen vom Pi nach
aussen). In der Datenbank braucht sie trotzdem eine Zeile — sonst gäbe es nichts, dem die
Bilder gehören, und `Camera.node_id` ist die Grenze, an der die Cloud entscheidet, ob ein
Node diese Kamera bespielen darf (§16).

**Warum dafür ein eigener Treibertyp und nicht `v4l2`:**

* `api/v1/cameras.py` prüft `driver_type` gegen das Treiberverzeichnis. Ohne einen
  eingetragenen Typ liesse sich die Zeile gar nicht anlegen.
* `v4l2` wäre eine Lüge mit Folgen. „Jetzt aufnehmen" in der Oberfläche griffe dann nach
  `/dev/video0` **des Servers** — in einer Cloud-Instanz gibt es das nicht, und die
  Meldung erklärt niemandem, warum eine Kamera, deren Bilder jede Stunde eintreffen,
  angeblich nicht gefunden wird.
* `simulation` wäre schlimmer als eine Lüge: „Jetzt aufnehmen" legte ein erfundenes Bild
  in einen echten Grow, mitten zwischen die Aufnahmen aus dem Zelt.

Stattdessen sagt dieser Treiber den einen Satz, der stimmt.

**Der Zeitplan wird hier nicht ausgeführt, aber seit WP-233 hier bestimmt.**
`media/capture.due_kind` gibt eine Edge-Kamera nie frei — der Hub hält das Gerät nicht und
kann es nicht auslösen. Was in `Camera.interval_minutes`, im Nachtfenster und in
`controls`/`controls_night` steht, ist trotzdem die **maßgebliche** Fassung: der Node holt
sie ab (`GET /api/v1/ingest/cameras/{id}/config`, ADR-0029) und wendet sie an.

Vorher stand hier das Gegenteil — der Pi bestimme seinen Takt selbst, und Werte in der
Datenbank wären eine zweite Fassung, die niemand liest. Genau so war es auch: wer in der
Oberfläche den Fokus verstellte, änderte nichts, und niemand sah warum. Es gibt jetzt eine
Quelle, und sie steht in der Anlage.
"""

from __future__ import annotations

from core.errors import DriverError
from media.camera import BaseCamera, CameraPlugin, Frame

DRIVER_TYPE = "edge"


class EdgeCamera(BaseCamera):
    """Platzhalter für eine Kamera, die an einem Edge Node hängt.

    `driver_config` trägt nichts Verbindliches — was die Kamera einstellt (Auflösung,
    Belichtung, Fokus), steht in der YAML auf dem Pi. Hier abgelegte Werte wären eine
    zweite Fassung davon, die niemand liest.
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
    factory=EdgeCamera,
    version="0.2.0",
    description="Kamera an einem Camera Edge Node — liefert selbst, wird nicht abgefragt",
    config_schema={},
    # Auslösen geht nicht, Anfordern schon (WP-233). Der Endpunkt fragt diese
    # Eigenschaft, statt den Treibernamen zu kennen.
    remote=True,
)
