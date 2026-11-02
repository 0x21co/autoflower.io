"""Die Einstellungen, die aus der Anlage kommen (WP-233, ADR-0029).

**Der Node fragt, die Anlage schickt nicht.** Ein Pi hat keinen offenen Port (§20, §24);
jede Verbindung geht von ihm aus. Das ist die Eigenschaft, die ihn hinter jedem Router
ohne Portfreigabe betreibbar macht — und sie bestimmt die Richtung dieses Moduls.

**Was von aussen kommt und was hier bleibt.** Die Anlage weiss, *was* aufgenommen werden
soll: Bildeinstellungen, Nachtruhe, ob die Kamera ueberhaupt laeuft, und ob gerade jemand
auf „Jetzt aufnehmen" gedrueckt hat. Der Node weiss, *womit*: Geraetekennung, Aufloesung,
Warmlaufbilder, Takt. Beides zu mischen hiesse, dass jemand in einem Browser eine
Aufloesung einstellt, die diese Kamera nicht kann.

**Der letzte bekannte Stand ueberlebt.** Er liegt als Datei neben der Warteschlange. Ein
Netzausfall darf die Kamera nicht auf Werkseinstellung zuruecksetzen: Local First (§1)
heisst, dass der Node ohne die Anlage weiterarbeitet — mit dem, was zuletzt galt.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from datetime import datetime, time
from pathlib import Path

from motherplant_edge.config import CameraConfig

log = logging.getLogger("motherplant-camera-edge")

DATEINAME = "fernkonfig.json"
"""Der letzte bekannte Stand, neben der Warteschlange."""

ABRUF_S = 60.0
"""Abstand zwischen zwei Abrufen.

**Eine Minute, und das ist eine Abwaegung gegen den Zweck.** Wer den Fokus einstellt,
aendert einen Wert und will das Ergebnis sehen; eine Stunde waere unbrauchbar. Aber der
Abruf ist eine HTTPS-Anfrage, und ein Node am Mobilfunk zahlt sie. Eine Minute ist kurz
genug, dass das Einstellen sich wie Einstellen anfuehlt, und selten genug, dass es im
Datenvolumen nicht auffaellt (rund 1.400 Anfragen am Tag, je ein paar hundert Byte).
"""

ABRUF_S_DRINGEND = 2.0
"""Abstand, waehrend jemand die Live-Ansicht offen hat (WP-548).

**Kein eigener Wecker fuer PTZ — derselbe Zustand wie bei der Live-Ansicht.** Wer eine
Kamera schwenkt, sieht praktisch immer gleichzeitig zu; `_live_gewuenscht` ist also
bereits das richtige Signal, ohne dass PTZ einen zweiten Weckruf-Mechanismus braucht
(WP-450/ADR-0034 bleibt der einzige). Die normale Minute waere fuer einen gehaltenen
Joystick zu lang — 2 s halten das Gefuehl von Steuerung, ohne die Anlage mit Anfragen zu
ueberziehen.
"""


@dataclass(frozen=True, slots=True)
class Fernstand:
    """Was die Anlage ueber diese Kamera bestimmt."""

    enabled: bool = True
    interval_minutes: int | None = None
    """Der Takt, den die Anlage vorgibt, oder `None` = „die Anlage hat dazu nichts
    gesagt" — dann gilt der Wert aus der oertlichen `config.yaml` (WP-547).

    **Umkehr von WP-218/227 auf Wunsch des Benutzers (2026-10-27):** der Takt war
    bewusst ein zweiter Zeitplan, den die Cloud nicht bedienen darf. Jetzt gilt fuer ihn
    dieselbe Regel wie fuer `controls`: `None` laesst den oertlichen Wert stehen, eine
    Zahl ueberschreibt ihn. Eine neu eingerichtete Kamera traegt in der Datenbank `None`
    (WP-218 unveraendert) — erst wer in der Oberflaeche einen Takt einstellt, gibt der
    Anlage etwas zu sagen.
    """
    night_skip_enabled: bool = False
    night_start: time | None = None
    night_end: time | None = None
    controls: dict[str, int] | None = None
    """`None` heisst „die Anlage hat dazu nichts gesagt" — dann gilt die oertliche Datei.

    Ein **leeres** Verzeichnis ist etwas anderes: es heisst „keine Einstellungen setzen".
    Beides auf `{}` abzubilden hiesse, dass ein Bedienfehler in der Oberflaeche die
    sorgfaeltig eingestellte Kamera stillschweigend auf Automatik zurueckwirft.
    """

    controls_night: dict[str, int] | None = None
    capture_requested_at: datetime | None = None

    stream_requested_until: datetime | None = None
    """Bis wann jemand die Live-Ansicht sehen will (WP-261, ADR-0030).

    **Additiv, wie alles hier.** Eine aeltere Antwort ohne dieses Feld ergibt `None` —
    derselbe Weg wie bei jedem anderen Wert, den die Anlage (noch) nicht kennt oder eine
    aeltere Cloud (noch) nicht sendet.
    """

    ptz_command: dict[str, str | int] | None = None
    """Der zuletzt angeforderte Schwenk/Neige/Zoom-Befehl, oder `None` (WP-548).

    Dasselbe Muster wie `capture_requested_at`: nur der letzte Wunsch, keine
    Warteschlange. Nur fuer PTZ-faehige Kameras von Belang — eine Kamera ohne PTZ
    bekommt dieses Feld nie gesetzt und ignoriert es, falls doch.
    """

    ptz_command_requested_at: datetime | None = None
    """Wann `ptz_command` zuletzt gesetzt wurde, oder `None` (WP-548)."""


class ConfigFehler(ValueError):
    """Die Antwort der Anlage passt nicht zum Vertrag."""


def aus_json(roh: dict[str, object]) -> Fernstand:
    """Liest die Antwort des Endpunkts — **streng, an der Systemgrenze** (Leitlinie §2).

    Ein unbekannter Wert wird gemeldet und nicht geraten. Der Aufrufer faengt das ab und
    behaelt den letzten Stand; ein stillschweigender Vorgabewert waere hier besonders
    teuer, weil er die Kamera verstellt, ohne dass es irgendwo auffaellt.
    """
    return Fernstand(
        enabled=_bool(roh, "enabled", vorgabe=True),
        interval_minutes=_positive_int(roh, "interval_minutes"),
        night_skip_enabled=_bool(roh, "night_skip_enabled", vorgabe=False),
        night_start=_zeit(roh, "night_start"),
        night_end=_zeit(roh, "night_end"),
        controls=_controls(roh, "controls"),
        controls_night=_controls(roh, "controls_night"),
        capture_requested_at=_zeitpunkt(roh, "capture_requested_at"),
        stream_requested_until=_zeitpunkt(roh, "stream_requested_until"),
        ptz_command=_ptz_command(roh, "ptz_command"),
        ptz_command_requested_at=_zeitpunkt(roh, "ptz_command_requested_at"),
    )


def _bool(roh: dict[str, object], name: str, *, vorgabe: bool) -> bool:
    wert = roh.get(name)
    if wert is None:
        return vorgabe
    if not isinstance(wert, bool):
        raise ConfigFehler(f"'{name}' muss wahr oder falsch sein, nicht '{wert!r}'.")
    return wert


def _positive_int(roh: dict[str, object], name: str) -> int | None:
    wert = roh.get(name)
    if wert is None:
        return None
    if isinstance(wert, bool) or not isinstance(wert, int):
        raise ConfigFehler(f"'{name}' muss eine ganze Zahl sein, nicht '{wert!r}'.")
    if wert < 1:
        raise ConfigFehler(f"'{name}' muss mindestens 1 sein, nicht '{wert!r}'.")
    return wert


def _zeit(roh: dict[str, object], name: str) -> time | None:
    wert = roh.get(name)
    if wert is None:
        return None
    if not isinstance(wert, str):
        raise ConfigFehler(f"'{name}' muss eine Uhrzeit als Text sein, nicht '{wert!r}'.")
    try:
        return time.fromisoformat(wert)
    except ValueError as fehler:
        raise ConfigFehler(f"'{name}': {wert!r} ist keine Uhrzeit ({fehler}).") from fehler


def _zeitpunkt(roh: dict[str, object], name: str) -> datetime | None:
    wert = roh.get(name)
    if wert is None:
        return None
    if not isinstance(wert, str):
        raise ConfigFehler(f"'{name}' muss ein Zeitpunkt als Text sein, nicht '{wert!r}'.")
    try:
        gelesen = datetime.fromisoformat(wert)
    except ValueError as fehler:
        raise ConfigFehler(f"'{name}': {wert!r} ist kein Zeitpunkt ({fehler}).") from fehler
    if gelesen.tzinfo is None:
        # **Ohne Zone ist ein Zeitpunkt eine Behauptung** (§13). Ein Vergleich gegen den
        # zuletzt erledigten Stand waere dann von der Zone des Pi abhaengig.
        raise ConfigFehler(f"'{name}': {wert!r} hat keine Zeitzone.")
    return gelesen


def zeitpunkt_lesen(wert: object, name: str = "stream_requested_until") -> datetime | None:
    """Ein einzelner Zeitpunkt aus einer Antwort der Anlage — mit derselben Strenge wie
    `aus_json` (Text mit Zeitzone oder `None`, sonst `ConfigFehler`)."""
    return _zeitpunkt({name: wert}, name)


def _ptz_command(roh: dict[str, object], name: str) -> dict[str, str | int] | None:
    """Wie `_controls`, aber mit gemischten Werten: `pan`/`tilt`/`zoom` sind Text,
    `speed`/`preset` sind Zahlen — derselbe Vertrag wie `PtzIn` im Backend."""
    wert = roh.get(name)
    if wert is None:
        return None
    if not isinstance(wert, dict):
        raise ConfigFehler(f"'{name}' muss eine Zuordnung sein.")
    gelesen: dict[str, str | int] = {}
    for schluessel, inhalt in wert.items():
        if isinstance(inhalt, bool) or not isinstance(inhalt, (str, int)):
            raise ConfigFehler(
                f"'{name}.{schluessel}' muss Text oder eine Zahl sein, nicht '{inhalt!r}'."
            )
        gelesen[str(schluessel)] = inhalt
    return gelesen


def _controls(roh: dict[str, object], name: str) -> dict[str, int] | None:
    wert = roh.get(name)
    if wert is None:
        return None
    if not isinstance(wert, dict):
        raise ConfigFehler(f"'{name}' muss eine Zuordnung von Name auf Zahl sein.")
    gelesen: dict[str, int] = {}
    for schluessel, zahl in wert.items():
        if isinstance(zahl, bool) or not isinstance(zahl, int):
            raise ConfigFehler(
                f"'{name}.{schluessel}' muss eine ganze Zahl sein, nicht '{zahl!r}'."
            )
        gelesen[str(schluessel)] = zahl
    return gelesen


def kamera_mit_fernwerten(
    config: CameraConfig, stand: Fernstand, *, ist_nacht: bool
) -> CameraConfig:
    """Die oertliche Kamerakonfiguration, mit den Bildwerten der Anlage darueber.

    **Zwei Quellen, eine klare Grenze** (ADR-0029). Geraetekennung, Aufloesung,
    Warmlaufbilder und Zeitgrenze kommen aus der Datei auf dem Pi — sie haengen an der
    Kamera, die dort steckt. Die Bildeinstellungen kommen aus der Anlage: das ist die
    fachliche Entscheidung, und sie gehoert dorthin, wo jemand das Bild sieht.

    **Leer heisst „die Anlage fuehrt dazu nichts", nicht „nichts setzen".**

    Das ist die Lehre aus dem ersten Ausrollen (2026-09-07, an `site-001` gefunden, bevor
    es geschadet hat): `Camera.controls` ist in der Datenbank mit `{}` vorbelegt, und
    **jede** bestehende Anlage steht genau so da — Werte oertlich gepflegt, in der
    Oberflaeche nie angefasst. Ein leeres Verzeichnis als „setze nichts" zu lesen nahm dem
    Node seine Einstellungen in dem Moment weg, in dem dieses Paket ausgerollt wurde.

    **Und es faellt nicht sofort auf:** eine UVC-Kamera behaelt ihren Zustand, bis sie neu
    startet. Erst danach steht der Autofokus wieder an — Wochen spaeter, ohne erkennbaren
    Zusammenhang zu einem Ausrollen.

    Wer wirklich nichts gesetzt haben will, leert die Werte in der oertlichen Datei —
    dort, wo sie hingehoeren, wenn die Anlage nichts dazu sagt (§1, Local First).

    **Eine reine Funktion**, und das mit Absicht: genau hier sass der Fehler, und er
    liess sich nur pruefen, wenn man einen ganzen Dienst aufbaut. Jetzt nicht mehr.
    """
    werte = stand.controls
    if ist_nacht and stand.controls_night:
        # Leer heisst hier „nachts gilt der Tagsatz" — dieselbe Festlegung wie an
        # `Camera.controls_night`. Wer keine Nachtwerte pflegt, will keine zweite
        # Einstellung, keine abgeschaltete.
        werte = stand.controls_night
    if not werte:
        return config
    return replace(config, controls=dict(werte))


# ── Der letzte bekannte Stand auf der Platte ────────────────────────────────────


class Speicher:
    """Haelt den zuletzt gueltigen Fernstand und den zuletzt erledigten Aufnahmewunsch.

    **Zwei Dinge in einer Datei, weil sie zusammen gelesen und geschrieben werden.** Der
    erledigte Wunsch gehoert zum Stand: wer den Stand vergisst, aber den Wunsch behaelt,
    nimmt nach einem Neustart nicht auf; wer es umgekehrt macht, nimmt zweimal auf.
    """

    def __init__(self, pfad: Path) -> None:
        self._pfad = pfad
        self._stand = Fernstand()
        self._roh: dict[str, object] = {}
        self._erledigt: datetime | None = None
        self._ptz_erledigt: datetime | None = None
        self._laden()

    @property
    def stand(self) -> Fernstand:
        return self._stand

    def _laden(self) -> None:
        try:
            roh = json.loads(self._pfad.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, json.JSONDecodeError) as fehler:
            # Kein Abbruch: ein beschaedigter Zwischenspeicher ist kein Grund, den Dienst
            # nicht anlaufen zu lassen. Er wird beim naechsten Abruf ueberschrieben.
            log.warning("Gespeicherte Einstellungen unlesbar, starte ohne: %s", fehler)
            return
        if not isinstance(roh, dict):
            log.warning("Gespeicherte Einstellungen haben die falsche Form, starte ohne.")
            return
        gespeichert = roh.get("stand")
        try:
            self._roh = dict(gespeichert) if isinstance(gespeichert, dict) else {}
            self._stand = aus_json(self._roh)
            self._erledigt = _zeitpunkt(roh, "erledigt")
            self._ptz_erledigt = _zeitpunkt(roh, "ptz_erledigt")
        except ConfigFehler as fehler:
            log.warning("Gespeicherte Einstellungen unbrauchbar, starte ohne: %s", fehler)
            self._roh = {}
            self._stand = Fernstand()
            self._erledigt = None
            self._ptz_erledigt = None

    def _schreiben(self) -> None:
        self._pfad.parent.mkdir(parents=True, exist_ok=True)
        inhalt = {
            "stand": self._roh,
            "erledigt": self._erledigt.isoformat() if self._erledigt else None,
            "ptz_erledigt": self._ptz_erledigt.isoformat() if self._ptz_erledigt else None,
        }
        # Erst daneben, dann umbenennen: ein Stromausfall mitten im Schreiben soll keine
        # halbe Datei hinterlassen, die beim naechsten Start unlesbar ist.
        vorlaeufig = self._pfad.with_suffix(".tmp")
        vorlaeufig.write_text(json.dumps(inhalt, indent=2), encoding="utf-8")
        vorlaeufig.replace(self._pfad)

    def uebernehmen(self, roh: dict[str, object]) -> Fernstand:
        """Nimmt eine frische Antwort an und legt sie ab. Wirft bei unbrauchbarer Form."""
        self._stand = aus_json(roh)
        self._roh = roh
        self._schreiben()
        return self._stand

    def aufnahme_faellig(self) -> bool:
        """Ob ein Testfoto ansteht, das dieser Node noch nicht erledigt hat."""
        gewuenscht = self._stand.capture_requested_at
        if gewuenscht is None:
            return False
        return self._erledigt is None or gewuenscht > self._erledigt

    def aufnahme_erledigt(self) -> None:
        """Vermerkt den erledigten Wunsch — **erst nach der Aufnahme**.

        Andersherum ginge ein Testfoto verloren, sobald die Aufnahme scheitert: der
        Wunsch waere abgehakt und der Benutzer wartete auf ein Bild, das nie kommt.
        """
        self._erledigt = self._stand.capture_requested_at
        self._schreiben()

    def ptz_befehl_faellig(self) -> bool:
        """Ob ein PTZ-Befehl ansteht, den dieser Node noch nicht ausgefuehrt hat
        (WP-548). Dasselbe Zeitstempel-statt-Zustand-Muster wie `aufnahme_faellig`."""
        gewuenscht = self._stand.ptz_command_requested_at
        if gewuenscht is None:
            return False
        return self._ptz_erledigt is None or gewuenscht > self._ptz_erledigt

    def ptz_befehl_erledigt(self) -> None:
        """Vermerkt den ausgefuehrten PTZ-Befehl — **erst nach dem Versuch**, aus
        demselben Grund wie `aufnahme_erledigt`: ein Befehl, der am Geraet scheitert,
        soll nicht in jedem Durchgang erneut versucht werden."""
        self._ptz_erledigt = self._stand.ptz_command_requested_at
        self._schreiben()
