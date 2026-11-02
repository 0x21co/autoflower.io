"""ORM-Modell der Bildablage (Spec §26, ADR-0009).

**Die Zeile in dieser Tabelle ist die Wahrheit darüber, welche Bilder es gibt.** Die
Datei im Volume ist der Inhalt. Wer Bilder auflistet, liest diese Tabelle und nie das
Verzeichnis: ein halb geschriebenes Bild wäre sonst vorhanden, bevor es fertig ist.
Die Begründung der Ablage und der Preis, den sie kostet, stehen in ADR-0009.
"""

from __future__ import annotations

import enum
from datetime import datetime, time

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base
from core.models import HasMetadata, JsonDict, SlugPrimaryKey, Timestamped, UUIDPrimaryKey


class ImageKind(enum.StrEnum):
    """Wozu ein Bild aufgenommen wurde (Spec §26).

    Die Art ist kein Schmuck: sie entscheidet, was mit dem Bild passiert. Ein
    `INTERVAL`-Bild ist Rohstoff für ein Timelapse und darf nach einer Aufbewahrungszeit
    weg; ein `REFERENCE`-Bild ist der tägliche Vergleichspunkt und muss bleiben, sonst
    ist der „Vergleich verschiedener Tage" aus §26 lücken haft.
    """

    MANUAL = "manual"
    """Von Hand aufgenommen oder hochgeladen — der Beleg zu einer Beobachtung."""

    INTERVAL = "interval"
    """Aus der Intervallaufnahme („Capture every 10 minutes")."""

    REFERENCE = "reference"
    """Das tägliche Referenzbild („Daily reference 12:00")."""


class ImageFormat(enum.StrEnum):
    """Erlaubte Formate.

    Eine geschlossene Liste, und **am Inhalt geprüft, nicht an der Endung**: eine Endung
    ist eine Behauptung des Absenders. Mehr Formate hiessen mehr Code, der Bilder lesen
    muss — und Computer Vision (§27) später mehr Fälle.
    """

    JPEG = "jpeg"
    PNG = "png"
    WEBP = "webp"


class Image(Base, UUIDPrimaryKey, HasMetadata):
    """Ein Bild, das zu einem Grow gehört (Spec §26).

    `path` ist **relativ** zu `MOTHERPLANT_MEDIA_ROOT`. Absolut wäre ein Verschieben des
    Volumes ein Datenbank-Update, und ein Restore auf einer anderen Box wäre kaputt.
    """

    __tablename__ = "image"
    __table_args__ = (
        Index("ix_image_grow_time", "grow_id", "captured_at"),
        Index("ix_image_kind_time", "kind", "captured_at"),
    )

    grow_id: Mapped[str] = mapped_column(ForeignKey("grow.id", ondelete="CASCADE"), nullable=False)
    """Ein Bild ohne Grow gibt es nicht — es wäre ein Bild ohne Bedeutung.

    `CASCADE` ist kein Freibrief: Bilder sind Historie (§41) und werden in der Prüfung
    aus WP-043 mitgezählt, damit „Grow löschen" nicht still 6 GB Aufnahmen mitnimmt.
    """

    zone_id: Mapped[str | None] = mapped_column(String(36), default=None)
    camera_id: Mapped[str | None] = mapped_column(
        ForeignKey("camera.id", ondelete="SET NULL"), default=None
    )
    """Welche Kamera — oder `NULL` bei einem Bild von Hand (Spec §26 nennt beides).

    `SET NULL` und nicht `CASCADE`: wird eine Kamera abgebaut, bleiben ihre Aufnahmen.
    Sie sind Historie (§41), und die Historie hängt nicht an der Existenz des Geräts,
    das sie erzeugt hat.

    Seit WP-028b ein Fremdschlüssel. Vorher war es freier Text, und damit konnte
    „Bilder dieser Kamera" auf etwas zeigen, das es nicht gibt.
    """

    event_id: Mapped[str | None] = mapped_column(
        ForeignKey("grow_event.id", ondelete="SET NULL"), default=None
    )
    """Bild zu einem Ereignis (Spec §16, §25) — „so sah es aus, als ich das notiert habe".

    `SET NULL` und nicht `CASCADE`: verschwindet das Ereignis, bleibt das Bild. Ein Foto
    ist eine Aufnahme der Wirklichkeit und hängt nicht davon ab, dass die Notiz dazu
    noch existiert.
    """

    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    """Wann aufgenommen — nicht wann hochgeladen. Ein Timelapse ordnet danach."""

    kind: Mapped[ImageKind] = mapped_column(
        Enum(ImageKind, name="image_kind"), default=ImageKind.MANUAL, nullable=False
    )
    image_format: Mapped[ImageFormat] = mapped_column(
        Enum(ImageFormat, name="image_format"), nullable=False
    )
    width: Mapped[int | None] = mapped_column(Integer, default=None)
    height: Mapped[int | None] = mapped_column(Integer, default=None)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)

    path: Mapped[str] = mapped_column(String(300), nullable=False, unique=True)
    """Relativer Pfad, z. B. `2026/08/27/<id>.jpeg`.

    `unique`, damit zwei Zeilen nie auf dieselbe Datei zeigen: beim Löschen der einen
    wäre die andere ein Verweis ins Leere.

    **Nichts davon kommt von aussen.** Der Name wird aus der ID gebildet, das Verzeichnis
    aus dem Aufnahmedatum — ein mitgeschickter Dateiname wäre ein Pfad-Ausbruch mit
    Ansage.
    """

    caption: Mapped[str | None] = mapped_column(Text, default=None)
    """Beschriftung. Hier darf der vom Absender gemeinte Name landen — als Text, nie als
    Pfad."""

    capture_id: Mapped[str | None] = mapped_column(String(64), default=None, unique=True)
    """Die Kennung, die ein Edge Node der Aufnahme **vor dem ersten Uploadversuch** gibt
    (WP-216, `CAMERA_EDGE_NODE.md` §12).

    **Diese Spalte ist die ganze Idempotenz.** Ein Edge Node wiederholt einen Upload, von
    dem er nicht weiss, ob er angekommen ist — eine bestätigte Antwort, die auf dem
    Rückweg verlorengeht, ist der Normalfall und kein Ausnahmefehler. Ohne die
    Eindeutigkeit läge dasselbe Bild danach zweimal in der Timeline, und ein Timelapse
    zeigte einen Ruckler, den niemand mehr erklären kann.

    **`unique` in der Datenbank und nicht nur im Endpunkt.** Zwei Wiederholungen können
    gleichzeitig ankommen; eine Prüfung „gibt es das schon?" vor dem Einfügen ist dann
    beidemal negativ. Die Bedingung muss dort stehen, wo geschrieben wird.

    **`NULL` erlaubt und der Regelfall:** jedes Bild, das nicht von einem Edge Node kommt
    — die Intervallaufnahme des Hubs, ein Foto von Hand — hat keine. In Postgres sind
    mehrere `NULL` unter einer `unique`-Bedingung zulässig, und genau das wird hier
    gebraucht.
    """

    canopy_evaluated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    """Wann `media.canopy.store()` zuletzt versucht wurde (WP-237/246), unabhängig vom
    Ergebnis — ein Zeitstempel statt einer zweiten Tabelle wie bei `ImageObservation`,
    weil canopy_cover eine deterministische Messung ist, kein Modell mit mehreren
    möglichen Aussagen über dasselbe Bild. `NULL` heisst „noch nicht versucht" und ist
    die Abfrage, die `media.canopy_scheduler.CanopyScheduler` stellt."""


class Camera(Base, SlugPrimaryKey, Timestamped, HasMetadata):
    """Eine Kamera (Spec §26).

    Aufgebaut wie `Device` — sprechende ID, Node, Zone, Treiber und Treiberkonfiguration
    — und trotzdem eine **eigene Tabelle**. Die Begründung steht in `media/camera.py`:
    eine Kamera ist eine Quelle und kein Aktor. Als `Device` hätte sie einen
    Schaltzustand, einen Platz im Actuation Gateway (ADR-0004) und Zeilen im Audit Log,
    und alle drei wären bedeutungslos.

    **Was hier nicht steht: wann die letzte Aufnahme war.** Das leitet sich aus der
    Bildtabelle ab (`max(captured_at)` je Kamera und Art). Ein Feld dafür wäre eine
    zweite Wahrheit, die nach einem Neustart oder einem gelöschten Bild nicht mehr
    stimmt.
    """

    __tablename__ = "camera"
    __table_args__ = (
        CheckConstraint(
            "interval_minutes IS NULL OR interval_minutes > 0",
            name="camera_interval_positive",
        ),
        CheckConstraint(
            "reference_hour IS NULL OR (reference_hour >= 0 AND reference_hour <= 23)",
            name="camera_reference_hour_valid",
        ),
        CheckConstraint(
            "NOT night_skip_enabled OR (night_start IS NOT NULL AND night_end IS NOT NULL)",
            name="camera_night_window_complete",
        ),
        CheckConstraint(
            "night_start IS NULL OR night_end IS NULL OR night_start <> night_end",
            name="camera_night_window_not_degenerate",
        ),
        Index("ix_camera_grow", "grow_id"),
    )

    grow_id: Mapped[str | None] = mapped_column(
        ForeignKey("grow.id", ondelete="CASCADE"), default=None
    )
    """Zu welchem Grow die Aufnahmen gehören.

    Wie bei `Device` erlaubt `NULL`: eine Kamera hängt am Zelt und überlebt den Grow.
    Ohne Grow wird aber nicht aufgenommen — ein Bild ohne Grow ist ein Bild ohne
    Bedeutung (ADR-0009), und das sagt der Endpunkt statt es zu erraten.
    """

    zone_id: Mapped[str | None] = mapped_column(
        ForeignKey("zone.id", ondelete="SET NULL"), default=None
    )
    node_id: Mapped[str | None] = mapped_column(
        ForeignKey("node.id", ondelete="SET NULL"), default=None
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    enabled: Mapped[bool] = mapped_column(default=True, nullable=False)
    """Stilllegen statt löschen — derselbe Weg wie bei Sensor und Gerät (WP-043).

    Eine stillgelegte Kamera nimmt nicht auf und behält ihre Bilder.
    """

    driver_type: Mapped[str] = mapped_column(String(48), nullable=False)
    driver_config: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)

    interval_minutes: Mapped[int | None] = mapped_column(Integer, default=None)
    """Abstand der Intervallaufnahme in Minuten (Spec §26: „Capture every 10 minutes").

    `NULL` heisst: keine Intervallaufnahme. Das ist der Standard, weil die Menge
    Konsequenzen hat — 10 Minuten sind rund 4.500 Bilder je Grow (ADR-0009). Wer das
    will, soll es einschalten, nicht abschalten müssen.
    """

    reference_hour: Mapped[int | None] = mapped_column(Integer, default=None)
    """Stunde des täglichen Referenzbildes in **Ortszeit** (Spec §26: „Daily reference
    12:00").

    Ortszeit, weil „mittags" mittags vor Ort gemeint ist. In UTC gerechnet wanderte das
    Referenzbild mit der Sommerzeit — und der Vergleich zweier Tage (§26) vergleicht dann
    verschiedene Tageszeiten miteinander, was genau die Aussage kaputt macht, um die es
    geht.
    """

    controls: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Bildeinstellungen für den Tag (WP-115), als `{"auto_exposure": 1, ...}`.

    Leer heisst: nichts setzen, die Kamera bleibt bei ihrer Automatik. Welche Namen
    gültig sind, weiss nur das Gerät — die Oberfläche fragt sie ab, statt eine Liste zu
    führen.
    """

    controls_night: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Dasselbe für die Nacht, gültig innerhalb des Nachtfensters aus WP-105.

    Getrennt, weil „LED-Vollbeleuchtung" und „Restlicht" nichts gemeinsam haben. Leer
    heisst hier: auch nachts gilt der Tagsatz — nicht „nichts setzen". Wer keine
    Nachtwerte pflegt, will keine zweite Einstellung, keine abgeschaltete.
    """

    night_skip_enabled: Mapped[bool] = mapped_column(default=False, nullable=False)
    """Ob in der Nachtruhe **nicht** aufgenommen wird (WP-105).

    Vorgabe aus: eine Kamera mit Infrarot oder eine Anlage mit Dauerlicht hat keine
    Nachtruhe, und ein Schalter, der ungefragt Bilder unterdrückt, ist der falsche
    Standard. Wer schwarze Bilder hat, schaltet ihn ein.
    """

    night_start: Mapped[time | None] = mapped_column(Time, default=None)
    """Beginn der Nachtruhe in **Ortszeit**, einschliesslich.

    Ortszeit aus demselben Grund wie bei `reference_hour`: „ab 22 Uhr" heisst 22 Uhr vor
    Ort. In UTC gerechnet wanderte das Fenster mit der Sommerzeit.
    """

    night_end: Mapped[time | None] = mapped_column(Time, default=None)
    """Ende der Nachtruhe in Ortszeit, **ausschliesslich**.

    Ausschliesslich, damit `22:00`–`06:00` und `06:00`–`22:00` zusammen den ganzen Tag
    ergeben und keine Minute doppelt belegt ist. Um 06:00 wird wieder aufgenommen.

    **Das Fenster darf über Mitternacht gehen** — das ist sogar der Normalfall. Ist
    `night_end` kleiner als `night_start`, liegt Mitternacht dazwischen
    (`media/capture.py:in_night_window`).
    """

    capture_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    """Wann zuletzt ein Testfoto angefordert wurde (WP-233, ADR-0029).

    **Nur fuer Kameras an einem Edge Node.** Eine Kamera am Hub nimmt auf, wenn man es
    ihr sagt — der Hub haelt das Geraet selbst. Ein Pi wird nicht angesprochen (§20: kein
    offener Port), er fragt; dieses Feld ist die Antwort auf „soll ich sofort?".

    **Ein Zeitstempel, kein Schalter.** Ein `bool` muesste der Node nach der Aufnahme
    zuruecksetzen, und ein Node ohne Verbindung naehme dann in jeder Runde erneut auf.
    Geschrieben wird hier nur von der Anlage; welchen Stand er erledigt hat, merkt sich
    der Node bei sich.
    """

    stream_requested_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    """Bis wann jemand die Live-Ansicht dieser Kamera sehen will (WP-261, ADR-0030).

    **Dasselbe Zeitstempel-statt-Schalter-Muster wie `capture_requested_at`, aus
    demselben Grund** — nur mit einer Dauer statt eines einzelnen Zeitpunkts: solange
    dieser Zeitpunkt in der Zukunft liegt, pusht ein Edge Node bei jedem Durchgang ein
    Einzelbild an `POST /ingest/cameras/{id}/stream-frame`. Geschrieben wird nur von der
    Anlage (bei jedem geoeffneten `GET /cameras/{id}/stream`, alle paar Sekunden
    aufgefrischt, solange jemand zusieht); der Node vergleicht nur gegen `jetzt`, muss
    sich also nichts merken.

    **Fuer eine Kamera am Hub ungenutzt** — dort startet `GET .../stream` den
    Aufnahme-Takt direkt im Prozess, ohne Umweg ueber die Datenbank. Das Feld bleibt
    trotzdem an jeder Kamera, nicht nur an einer entfernten: derselbe Grund wie bei
    `CameraPlugin.remote`, kein zweites Datenmodell fuer denselben Zustand.
    """

    last_error: Mapped[str | None] = mapped_column(Text, default=None)
    """Warum die letzte Aufnahme scheiterte, falls sie es tat.

    Eine Kamera, die seit drei Tagen nichts liefert, ist sonst nicht von einer zu
    unterscheiden, die nichts liefern soll. `NULL` heisst: der letzte Versuch ging gut.
    """

    ptz_command: Mapped[JsonDict | None] = mapped_column(JSONB, default=None)
    """Der zuletzt angeforderte Schwenk/Neige/Zoom-Befehl, z. B.
    `{"pan": "left", "tilt": "stop", "zoom": "stop", "speed": 5}` oder `{"preset": 2}`
    (WP-548).

    **Nur für PTZ-fähige Treiber** (`CameraPlugin.ptz`). Dasselbe Zeitstempel-statt-
    Zustand-Muster wie `capture_requested_at`: hier steht nur der zuletzt gewünschte
    Befehl, keine Warteschlange. Ein gehaltener Joystick überschreibt den vorherigen —
    das ist gewollt, nicht verloren.

    **Kein Feld für die aktuelle Position.** VISCA meldet sie nicht zuverlässig zurück;
    ein gespeicherter Stand wäre eine zweite, oft falsche Wahrheit (ADR-0009-Logik).
    """

    ptz_command_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    """Wann `ptz_command` zuletzt gesetzt wurde, oder `NULL` (WP-548).

    Wie `capture_requested_at`: der Node vergleicht nur gegen seinen zuletzt
    ausgeführten Stand (lokal), die Anlage schreibt hier nur, wartet auf keine
    Bestätigung.
    """

    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
