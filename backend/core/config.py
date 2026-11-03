"""Konfiguration.

Grundsatz aus docs/ARCHITECTURE.md: Zielwerte, Grenzen, Intervalle und Schwellen
gehören nie in den Code. Hier stehen nur Infrastruktur- und Betriebsparameter.
Fachliche Zielwerte liegen in Grow Profiles in der Datenbank (Spec §12, §13).
"""

from __future__ import annotations

import enum
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, PostgresDsn, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Mode(enum.StrEnum):
    """Betriebsmodus (docs/ARCHITECTURE.md, Abschnitt "Betriebsmodi")."""

    SIMULATION = "SIMULATION"
    """Keine Hardware. Der Grow-Simulator liefert Messwerte und reagiert auf Aktorik."""

    LOCAL = "LOCAL"
    """Produktivbetrieb auf dem Hub. Ohne Internet vollständig funktionsfähig."""

    LOCAL_CLOUD = "LOCAL_CLOUD"
    """Zusätzlich Remote-Zugriff, Backups, Push, größere AI-Modelle."""


PUBLIC_INSTANCE_REQUIREMENTS: tuple[tuple[str, str], ...] = (
    ("MOTHERPLANT_REQUIRE_AUTH", "require_auth"),
    ("MOTHERPLANT_REQUIRE_NODE_TOKEN", "require_node_token"),
    # **Dieselbe Luecke eine Ebene tiefer.** Eine oeffentliche Anlage laeuft ueber HTTPS
    # (WP-184); ein Sitzungscookie ohne `Secure` geht dann trotzdem mit, sobald irgendetwas
    # den Browser einmal auf `http://` schickt — und damit ist die Anmeldung umsonst, die
    # eine Zeile darueber erzwungen wird.
    ("MOTHERPLANT_SESSION_COOKIE_SECURE", "session_cookie_secure"),
)
"""Was eine oeffentliche Anlage ausserdem gesetzt haben muss (ADR-0025, WP-183a/b).

**Eine Liste und nicht drei Zeichenketten im Validator**, weil sie einen zweiten Leser hat:
`tests/test_compose_env.py` prueft, dass `docker/docker-compose.yml` jeden dieser Namen an
den Container weiterreicht. Ohne diesen zweiten Leser war der Riegel am 2026-09-06 in einer
echten Instanz wirkungslos — Compose zaehlt die Umgebung einzeln auf, `MOTHERPLANT_PUBLIC_INSTANCE`
fehlte dort, und `/health` meldete `public_instance: false`, waehrend in der `.env` `true`
stand. **Ein Schutz, der sich nicht einschalten laesst, ist schlimmer als keiner:** er sieht
aus wie einer.
"""


class NodeTransport(enum.StrEnum):
    """Worüber ein neu eingerichteter Node seine Messwerte schickt (WP-211).

    **Der Schalter, den der Betreiber je Anlage stellt** — und die Vorgabe ist `MQTT`.

    Er entscheidet **nicht**, was die Anlage annimmt: beide Wege bleiben immer offen. Der
    HTTPS-Ingest prüft weiter jedes Token (ADR-0008), und die MQTT-Brücke läuft weiter.
    Er entscheidet, **was der Einrichtungsweg auf das Board schreibt** — und damit, was ein
    Node danach tut.

    **Warum MQTT die Vorgabe ist.** Zustand ist dort im Protokoll: Verfügbarkeit (LWT),
    Gerätezustand und der Weg **zum** Gerät (`…/ota`, `…/set`) sind gebaut. Über HTTPS gibt
    es keinen Weg zum Node — er müsste fragen —, und darum meldet ein Node in Form B heute
    keinen Status und ist nicht aktualisierbar (WP-210). HTTPS ist damit nicht der
    einfachere Weg, sondern der ärmere.

    **Warum `API` bleibt und kein Notbehelf ist:** es kommt durch Netze, in denen 8883
    nicht hinausgeht — Firmennetze, Gäste-WLAN, Mobilfunk-Router mit engem Regelwerk. Das
    ist ein Betriebsargument und kein technisches, aber es ist das, was beim ersten Kunden
    weh tut, bei dem es nicht geht.
    """

    MQTT = "MQTT"
    API = "API"


class Settings(BaseSettings):
    """Anwendungskonfiguration, gelesen aus Umgebung und `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="MOTHERPLANT_",
        extra="ignore",
        frozen=True,
    )

    # ── Betrieb ────────────────────────────────────────────────────────────────
    build: str | None = None
    """Kurzer Git-Hash des laufenden Stands (`MOTHERPLANT_BUILD`, gesetzt von `scripts/update.sh`).
    Nur zur Anzeige im Systemzustand; leer, wenn unbekannt."""

    mode: Mode = Mode.SIMULATION
    """Default ist SIMULATION: ein frischer Clone läuft ohne Hardware (Spec §49)."""

    debug: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "text"] = "json"

    timezone: str = "UTC"
    """Zeitzone der Anlage, als IANA-Name (`Europe/Berlin`).

    **Zeitstempel bleiben UTC** — in der Datenbank, in der API, im Protokoll. Diese
    Angabe wird ausschliesslich gebraucht, um einen Zeitpunkt in eine **Tageszeit**
    umzurechnen: „Licht an 06:00" (Spec §12) und „nur zwischen 22:00 und 06:00"
    (`conditions.time_between`, Spec §18) sind Ortszeit gemeint. Ohne diese Angabe
    liefe ein Lichtplan in Mitteleuropa im Sommer zwei Stunden falsch, und im Winter
    eine — ein Fehler, den niemand am Code sieht, sondern nur an der Pflanze.

    Die Zeitzone gilt für die ganze Installation, nicht je Grow: Local First heisst
    eine Box an einem Ort (ADR-0001). Falls mehrere Standorte dazukommen, gehört die
    Angabe an den Grow — dann ist sie hier zu entfernen und nicht zu ergänzen, damit
    es nicht zwei Wahrheiten gibt.
    """

    @field_validator("backup_cron")
    @classmethod
    def _backup_cron_valid(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        from core.cron import CronError, parse

        try:
            parse(value)
        except CronError as error:
            raise ValueError(str(error)) from error
        return value.strip()

    @field_validator("timezone")
    @classmethod
    def _timezone_exists(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except Exception as error:  # ZoneInfoNotFoundError und Tippfehler-Varianten
            raise ValueError(
                f"unbekannte Zeitzone '{value}' — IANA-Name erwartet, z. B. 'Europe/Berlin'"
            ) from error
        return value

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    require_node_token: bool = False
    """Ob ein Node beim Einspeisen von Messwerten ein Token vorlegen **muss**.

    Standard `false`, und das ist eine Entscheidung, keine Bequemlichkeit — die
    Begründung steht in ADR-0008. Kurz: ein geratener sicherer Standard, der einen
    frischen Clone unbrauchbar macht, wird abgeschaltet und nie wieder angeschaut. Der
    Simulationsmodus (Spec §49) muss ohne Token laufen.

    **Unabhängig vom Betriebsmodus.** Die Prüfung selbst läuft immer, wenn ein Token
    mitgeschickt wird — ein falsches Token wird auch dann abgelehnt, wenn keines
    verlangt ist. Damit ist es derselbe Codepfad im Simulationsbetrieb und im Ernstfall.

    `GET /health` weist den Wert aus: der gefährlichste Fall ist nicht eine offene
    Anlage, sondern eine, die man für geschlossen hält.
    """

    require_auth: bool = False
    """Ob die API eine Anmeldung **verlangt** (Spec §57, ADR-0013).

    Standard `false`, und wie bei `require_node_token` ist das eine Entscheidung: §57 sagt
    „für Einzelbenutzer zunächst optional", und das beschreibt den häufigsten Fall — ein
    Gerät im eigenen Netz, ein Mensch. Eine Anmeldepflicht, die dort erzwungen wird, führt
    zu einem Passwort auf einem Zettel am Zelt.

    **Unabhängig davon wird ein mitgeschicktes Sitzungstoken immer geprüft.** Ein falsches
    ist ein Fehler und nie ein „dann eben ohne" — dieselbe Regel wie in ADR-0008.

    `GET /health` weist den Wert aus: der gefährlichste Fall ist nicht eine offene Anlage,
    sondern eine, die man für geschlossen hält.
    """

    ingest_max_per_minute: int = Field(default=600, ge=0)
    """Wie viele **Messwerte** ein Node je Minute einspeisen darf (WP-183b).

    `0` schaltet die Begrenzung ab — ausdrücklich, nicht als Nebenwirkung eines
    Betriebsmodus. Die Prüfung selbst läuft immer, wie bei ADR-0008: derselbe Codepfad in
    der Simulation und im Ernstfall, der Unterschied ist eine Zahl.

    **600 ist reichlich und trotzdem eine Grenze.** Ein Node mit zwanzig Sensoren im
    Zehn-Sekunden-Takt kommt auf 120 je Minute; die Vorgabe lässt das Fünffache zu. Wer
    mehr braucht, hat entweder viele Sensoren an einem Node oder einen Fehler — und beides
    soll man merken.

    **Gezählt werden Werte, nicht Anfragen.** Ein Stapel mit zehntausend Werten ist eine
    Anfrage; wer Anfragen zählt, zählt die falsche Grösse.
    """

    ingest_max_images_per_minute: int = Field(default=60, ge=0)
    """Wie viele **Bilder** ein Node je Minute einspeisen darf (WP-216).

    **Ein eigener Zähler neben `ingest_max_per_minute`, mit Absicht.** Beide zählen, was
    ein Node schickt, aber nicht dasselbe: ein Messwert ist eine Zeile in einer
    Hypertable, ein Bild ist eine Datei im Volume und um Größenordnungen mehr Bytes.
    Beides auf einen Zähler zu buchen hiesse, dass ein Kameraknoten nach zehn Bildern
    keine Messwerte mehr einspeisen darf — oder dass ein Sensorknoten im Sekundentakt
    die Bildquote eines anderen aufbraucht. Zwei Größen, zwei Grenzen.

    **60 ist reichlich für den vorgesehenen Betrieb.** Ein Camera Edge Node nimmt
    stündlich auf; die Vorgabe lässt ihm auch das Nachholen einer mehrtägigen
    Warteschlange in einem verträglichen Tempo. Wer mehr braucht, hat entweder sehr viele
    Kameras an einem Node oder einen Fehler — und beides soll man merken.

    `0` schaltet ab, ausdrücklich, wie bei `ingest_max_per_minute`.
    """

    node_mqtt_host: str | None = None
    """Der Broker-Name, den ein **Node** benutzt — nicht der, den der Hub benutzt (WP-211).

    `mqtt_host` weiter unten ist die Adresse **im Containernetz** (`mqtt`); ein Node kommt
    von aussen und erreicht sie nicht. In Form A ist das die Adresse des Hubs im Heimnetz,
    in Form B der öffentliche Name der Instanz.

    **Bleibt es leer, kann der Einrichtungsweg keinen MQTT-Node aufsetzen** — er sagt das
    dann, statt eine Adresse zu raten, die richtig aussieht und nie ankommt (dieselbe
    Haltung wie bei `api.host` in der Firmware, `core/node_config.cpp`).

    **Warum es nicht aus `PUBLIC_HOSTNAME` kommt.** Den kennt heute nur Compose (er setzt
    `SERVER_NAME` des Proxys); im Backend gibt es ihn nicht. Ihn hier einzulesen hiesse,
    dass der Name des **Web**-Zugangs auch der des Brokers ist — das ist er in Form B
    zufaellig, in Form A nicht (dort ist der Broker der Hub im Heimnetz, die Oberflaeche
    vielleicht ein anderer Name). Zwei Dinge, die zufaellig gleich sind, gehoeren nicht in
    ein Feld. `scripts/instance.sh` setzt beide.
    """

    node_mqtt_port: int = 8883
    """Der Port, den ein Node benutzt. **8883, also TLS** — über eine öffentliche Leitung
    ist 1883 genau das, wovor `/health` seit WP-038c1 warnt."""

    node_transport: NodeTransport = NodeTransport.MQTT
    """Worüber ein neu eingerichteter Node sendet — `MQTT` (Vorgabe) oder `API`.

    Die Begründung steht an `NodeTransport`. Wichtig für den Betreiber: **er ändert nichts
    an schon eingerichteten Nodes.** Was auf einem Board steht, steht dort; wer umstellen
    will, richtet den Node neu ein. Das ist Absicht — ein Schalter, der laufende Geräte
    umkonfiguriert, tut es zu dem Zeitpunkt, an dem gerade niemand hinsieht.

    `GET /health` weist den Wert aus.
    """

    session_idle_days: int = Field(default=0, ge=0)
    """Nach wie vielen Tagen **ohne Benutzung** eine Sitzung endet (WP-202).

    `0` schaltet ab — dann gilt nur die absolute Hoechstdauer von 30 Tagen aus ADR-0013.
    Das ist die Vorgabe und der Stand bis WP-202.

    **Warum das ueberhaupt dazukommt.** ADR-0013 begruendet die 30 Tage mit „die Anlage
    steht im eigenen Netz und wird oft vom Handy neben dem Zelt bedient; eine Sitzung, die
    nach acht Stunden ablaeuft, fuehrt dort zu einem gespeicherten Passwort im Browser".
    Diese Praemisse gilt fuer Form A weiter — und fuer Form B nicht, genau wie bei ADR-0008
    und ADR-0017. Ueber das oeffentliche Internet ist ein vergessener Browser auf einem
    fremden Rechner ein Fall, den es im Heimnetz nicht gibt.

    **Zusammengesetzt, nicht ersetzt.** Der Stand der Technik fuer Cloud-Anwendungen ist
    ein gleitender Leerlauf-Ablauf **plus** eine absolute Obergrenze; das zuerst
    Ablaufende gewinnt. Die 30 Tage bleiben also, und dies kommt daneben.

    **Gleitend heisst: jede Anfrage verlaengert.** Ein Wandtablett neben dem Zelt fragt
    staendig ab und laeuft darum nie in diesen Ablauf — es endet nach den 30 Tagen. Wer
    taeglich aufs Handy sieht, merkt ebenfalls nichts. Getroffen wird genau der Fall, um
    den es geht: ein Zugang, den seit Wochen niemand benutzt.

    `scripts/instance.sh` setzt in jeder Kundeninstanz `7`. `GET /health` weist den Wert
    aus — aus demselben Grund wie die drei Zeilen darunter.
    """

    @property
    def session_idle(self) -> timedelta | None:
        """Die Leerlauffrist als Zeitspanne, oder `None`, wenn keine gilt."""
        return timedelta(days=self.session_idle_days) if self.session_idle_days > 0 else None

    public_instance: bool = False
    """Ob diese Anlage **öffentlich erreichbar** ist (ADR-0025, WP-183a).

    Der Standard ist `false`, weil die Plattform im eigenen Netz zu Hause ist (§1,
    ADR-0001). Wer sie ins Internet stellt — die Form B aus ADR-0025, Nodes senden direkt
    an einen zentralen Hub —, setzt diesen Schalter.

    **Er schaltet nichts ein, er verlangt.** `require_auth` und `require_node_token`
    bleiben eigene Schalter mit eigener Begründung (ADR-0008, ADR-0013); dieser hier
    verhindert nur, dass sie in einer öffentlichen Anlage aus Versehen aus sind. Steht
    einer von beiden auf `false`, **startet die Anlage nicht** (`_a_public_instance_is_closed`).

    **Warum nicht einfach die Standardwerte umdrehen:** ADR-0008 hat das ausdrücklich
    erwogen und verworfen. Ein geratener sicherer Standard, der einen frischen Clone
    unbrauchbar macht, wird abgeschaltet und nie wieder angeschaut — und der
    Simulationsmodus (§49) muss ohne Token laufen. Die Antwort ist darum nicht ein
    strengerer Standard, sondern eine **laute** Konfiguration: wer „öffentlich" sagt,
    bekommt die Pflichten dazu, und wer sie nicht will, bekommt einen Startfehler statt
    einer stillen offenen Anlage.

    `GET /health` weist den Wert aus, aus demselben Grund wie die beiden anderen.
    """

    initial_owner_name: str = "admin"
    """Anmeldename des Zugangs, den das Einrichten anlegt (WP-124)."""

    initial_owner_password: str = ""
    """Das Passwort dieses Zugangs — **leer heisst: keinen anlegen** (WP-124).

    `scripts/install.sh` erzeugt hier einen Zufallswert und schreibt ihn ins
    Installationsprotokoll. Damit hat der Betreiber einen Zugang, ohne dass ein festes
    Passwort im Repository stünde (§58 verbietet das) und ohne den Wettlauf der offenen
    Erstanlage: auf einem öffentlich erreichbaren Server wird sonst Owner, wer zuerst da
    ist.

    **Der Wert wird nur ein einziges Mal benutzt** — beim Anlegen. Ihn später zu ändern
    ändert kein Passwort; dafür ist die Oberfläche da. Und der angelegte Zugang trägt
    `must_change_password`, weil dieses Passwort im Klartext in einer Datei steht: es ist
    ein Einmalschlüssel, kein Passwort.
    """

    session_cookie_secure: bool = False
    """Ob das Sitzungscookie nur über HTTPS gesendet wird.

    Standard `false`, weil die Anlage im Heimnetz häufig über `http://` erreicht wird (§1)
    — ein `Secure`-Cookie käme dort nie an, und die Anmeldung wäre kaputt, ohne dass man
    sieht warum. **Wer TLS hat (§58), setzt es auf `true`**, und die Anmeldemaske sagt es.
    """

    image_retention_days: int = 0
    """Nach wie vielen Tagen Intervallbilder entfernt werden (Spec §26, WP-044).

    **`0` heisst: nichts löschen** — und das ist die Vorgabe. Dieselbe Haltung wie bei den
    Sicherheitsgrenzen: eine nicht gesetzte Grenze wird nicht geprüft, und ein geratener
    Vorgabewert löscht Daten, die niemand freigegeben hat.

    Gelöscht werden **nur** Intervallbilder, und auch die nicht vollständig: das erste Bild
    jedes Kalendertags bleibt, ebenso alles von Hand Aufgenommene, jedes Referenzbild und
    jedes Bild an einem Ereignis. Die Begründung je Fall steht in `media/retention.py`.

    Dass die Platte ohne Frist nicht **still** vollläuft, ist Sache von `GET /health`: es
    meldet den Platzbedarf der Bildablage, sobald er auffällig wird.
    """

    media_warn_gb: float = 5.0
    """Ab welcher Belegung der Bildablage `GET /health` warnt.

    Fünf Gigabyte. Die Zahl ist eine Festlegung: eine Intervallaufnahme im Zehn-Minuten-Takt
    macht bei 300 kB je Bild rund 1,3 GB je Grow und Monat — bei fünf ist also Zeit, sich zu
    entscheiden, und noch keine Not.
    """

    backup_gpg_recipient: str | None = None
    """Öffentlicher GnuPG-Schlüssel, für den Backups verschlüsselt werden (§65, F-006).

    Kennung oder E-Mail eines Schlüssels im Schlüsselbund des Containers. **Der private
    Schlüssel liegt woanders** — damit kann selbst jemand mit vollem Zugriff auf die Anlage
    die Backups nicht lesen. Der Preis: die Anlage kann ihre eigenen Backups nicht inhaltlich
    prüfen, und sie sagt das (siehe `core/encryption.py`).
    """

    backup_gpg_passphrase: str | None = None
    """Passphrase für symmetrische Verschlüsselung (§65, F-006).

    Die andere Betriebsart: die Anlage kann ihre Backups **vollständig** prüfen —
    entschlüsseln, Prüfsummen vergleichen, verwerfen. Der Preis: der Schlüssel liegt neben
    dem Backup. Das schützt gegen eine gestohlene Platte, nicht gegen jemanden, der die
    Maschine hat.

    **Nicht zusammen mit `backup_gpg_recipient`** — das sind zwei Antworten auf zwei
    verschiedene Gefahren, und beide gleichzeitig zu setzen ist ein Widerspruch, den der
    Aufrufer sonst mitten in einem halb geschriebenen Backup ausbaden müsste.
    """

    currency: str = "EUR"
    """Währung der Installation (Spec §40).

    Eine je Installation und nicht je Posten: mehrere Währungen in einer Summe brauchen
    Kurse, Kurse brauchen einen Zeitpunkt und eine Quelle, und Local First (§1) heisst,
    dass keine Kernfunktion an einem Kursdienst hängt. Eine Anlage steht an einem Ort
    (ADR-0001) und kauft in einer Währung.

    Nur eine Beschriftung — gerechnet wird mit Zahlen ohne Währungslogik.
    """

    # ── Backup (ADR-0012) ──────────────────────────────────────────────────────
    backup_enabled: bool = True
    """Ob die Anlage sich selbst sichert (Spec §65).

    Standard **an**. Local First heisst, dass niemand ein zweites System betreut (§1) — ein
    Backup, das jemand einschalten muss, ist auf einem Gerät ohne Betreuung keins. Wer es
    nicht will, schaltet es ab; wer nichts tut, hat eines.
    """

    backup_dir: Path = Path("/backups")
    """Wohin gesichert wird.

    Ein Pfad, kein Ziel-Typ: ein NAS ist ein Mount, und damit ist §65 („lokal, NAS")
    erledigt, ohne dass die Plattform Protokolle kennen muss. S3 braucht eine Abhängigkeit
    und ist WP-037c.
    """

    backup_interval_h: float = 24.0
    """Abstand zwischen zwei Backups in Stunden."""

    backup_keep: int = 7
    """Wie viele Backups behalten werden.

    Sieben ist eine Woche täglich — genug, um einen Fehler zu bemerken, bevor das letzte
    gute Backup weg ist. **Das Aufräumen ist Pflicht, nicht Kosmetik:** ein Zeitplan ohne
    Aufräumen füllt die Platte leise, und dann fällt die Anlage aus, weil sie sich
    gesichert hat.
    """

    backup_min_free_gb: float = 2.0
    """Wie viel Platz frei bleiben muss, damit ein Backup überhaupt beginnt.

    Ein Backup, das die Platte füllt, nimmt die Anlage mit — der einzige Fall, in dem eine
    Schutzfunktion den Schaden anrichtet. Lieber kein Backup und eine Meldung als ein
    Backup und ein Stillstand.
    """

    backup_cron: str | None = None
    """Zeitplan im Cron-Format (`core/cron.py`), z. B. `0 3 * * *` (täglich 03:00 Ortszeit).

    **Ohne Angabe gilt `backup_interval_h`** — so bleibt jede bestehende Anlage, wie sie war.
    Gesetzt wird der Wert in der Oberfläche (Mehr → System → Backup, WP-463a) und liegt dann
    in `app_setting`; ein Wert hier in der `.env` ist nur die Vorgabe.
    """

    backup_notify: bool = True
    """Ob ein gescheitertes Backup als Alarm gemeldet wird (WP-465) — über die Kanäle aus
    Mehr → Benachrichtigungen, wie jede andere Anlagenmeldung. Vorgabe **an**: ein Backup,
    das still ausfällt, merkt man erst, wenn man es braucht."""

    backup_media: bool = False
    """Ob die Bilddateien mit ins Backup kommen (WP-463a).

    **Vorgabe aus — auf Wunsch des Betreibers („lass sie weg").** Fotos machen ein Backup
    gross (Gigabyte), und auf einem FAT32-Stick darf eine Datei höchstens 4 GiB haben. Ohne
    Bilder sichert das Backup alle Tabellen (Messwerte, Regeln, Geräte, Grows, Ereignisse);
    die `Image`-Zeilen kommen zurück, die Dateien nicht. Vor WP-463a wurden Bilder immer
    mitgesichert — wer sie weiter will, schaltet das in der Oberfläche ein.
    """

    backup_target: Literal["internal", "usb"] = "internal"
    """Wohin gesichert wird: `internal` = `backup_dir`, `usb` = der USB-Datenträger, den der
    Host-Dienst eingehängt hat (WP-463b). Steckt er nicht, wird **nicht** ersatzweise intern
    gesichert — das Ergebnis ist ein Fehler in `GET /health`, denn wer USB gewählt hat, will
    die Kopie ausser Haus tragen können."""

    backup_usb_dir: Path = Path("/usb")
    """Wo der Host-Dienst den USB-Datenträger im Container sichtbar macht (Bind-Mount
    `/srv/motherplant-usb`, WP-463b)."""

    usb_agent_dir: Path = Path("/usb-agent")
    """Der Austausch-Ordner mit dem Host-Dienst `scripts/usb_agent.py` (Bind-Mount
    `/var/lib/motherplant-usb-agent`). Fehlt der Dienst, gibt es keine USB-Verwaltung — sie
    gibt es bewusst nur auf dem lokalen Gerät (Cloud-Instanzen haben keinen Host-Dienst)."""

    # ── Entferntes Backup-Ziel: S3 (WP-037c2) ────────────────────────────────────
    backup_s3_bucket: str | None = None
    """Bucket, in den das **verschlüsselte** Backup zusätzlich hochgeladen wird.

    Kein `boto3` (siehe `core/s3.py`) — ein schlanker, selbst signierter Client über
    `httpx`. Funktioniert gegen AWS S3 und S3-kompatible Anbieter (`backup_s3_endpoint`).
    """

    backup_s3_endpoint: str | None = None
    """Eigener Endpunkt für S3-kompatible Anbieter (MinIO, Backblaze B2, Hetzner Object
    Storage). Leer heisst: der AWS-Standardhost der Region."""

    backup_s3_region: str = "eu-central-1"

    backup_s3_access_key: str | None = None
    backup_s3_secret_key: str | None = None

    backup_s3_prefix: str = "motherplant"
    """Schlüssel-Präfix im Bucket. Objekte landen unter `{prefix}/{YYYY-MM}/{dateiname}` —
    das Jahr-Monat-Segment ist kein Zufall, sondern die Grundlage der Kostenobergrenze
    (`backup_s3_max_monthly_gb`): eine Auflistung dieses einen Präfixes zählt genau einen
    Monat, ohne den ganzen Bucket zu paginieren."""

    backup_s3_max_monthly_gb: float | None = None
    """Obergrenze für hochgeladene Daten je Kalendermonat.

    **Pflicht, sobald `backup_s3_bucket` gesetzt ist** — kein Vorgabewert, denn ein
    geratener wäre entweder zu eng (ein grosser Grow mit Bildern bricht das Backup ab) oder
    zu weit (die Rechnung überrascht). „Ein Ziel, das Geld kostet, braucht eine
    Obergrenze" — WP-037c2. Gezählt wird die **tatsächliche** Grösse der Objekte im Bucket
    unter dem aktuellen Monatspräfix, nicht ein Zähler im Prozess, der einen Neustart nicht
    überlebt.
    """

    # ── Firmware-Signierung (Spec §59, WP-039b, ADR-0018) ─────────────────────
    firmware_signing_key: Path | None = None
    """Privater ECDSA-Schlüssel (P-256, PEM) — `scripts/firmware_key.sh` erzeugt ihn.

    **Pflicht für jedes Registrieren eines Firmware-Release.** Ohne Schlüssel keine
    Signatur, ohne Signatur nimmt kein Node ein Update an — kein Schalter hebt das auf
    (dieselbe Haltung wie bei der Verschlüsselungspflicht für S3-Backups, WP-037c2).
    """

    # ── Bilder (ADR-0009) ──────────────────────────────────────────────────────
    media_root: Path = Path("/data/media")
    """Wurzel der Bildablage.

    Bilder liegen als Dateien, nicht als Blobs in der Datenbank — die Begründung steht
    in ADR-0009. Kurz: 4-9 GB je Grow machen aus `pg_dump` eine Sicherung, die niemand
    mehr macht, und ffmpeg liest Bildfolgen als Dateien.

    Im Compose-Stack ein benanntes Volume. **Ein Backup umfasst darum zwei Dinge**
    (`pg_dump` und dieses Verzeichnis); das steht in der Anleitung und ist der bezahlte
    Preis der Entscheidung.
    """

    media_target: Literal["internal", "usb"] = "internal"
    """Wohin Kamerabilder abgelegt werden (WP-515): `internal` = `media_root`, `usb` = der
    geteilte USB-Datenträger, den auch das Backup verwaltet (`usb_storage`, WP-463b) — im
    Unterordner `kamera`, neben `motherplant-backups`.

    **Eine Verwaltung, zwei Nutzer.** Der Benutzerauftrag lautete ausdrücklich, den Stick
    für Backup **und** Kamerabilder benutzen zu können, ohne den Stick zweimal einzurichten
    — die Ansicht dafür ist Backup → USB-Stick (`frontend/app/backup/page.tsx`), nicht eine
    zweite an der Kamera.

    Steckt der Stick nicht, wird **nicht** stillschweigend intern abgelegt — dieselbe
    Haltung wie bei `backup_target`. Eine Aufnahme scheitert dann mit einem Grund, statt
    eine Kopie an einem Ort abzulegen, den niemand erwartet. Gesetzt wird der Wert in der
    Oberfläche und liegt dann in `app_setting`; ein Wert hier in der `.env` ist nur die
    Vorgabe.

    **Wechselt der Wert, wandern bestehende Bilder nicht mit.** Genau wie bei
    `backup_target`, das ältere Generationen an ihrem bisherigen Ort belässt: Bilder, die
    unter dem vorherigen Ziel aufgenommen wurden, sind erst wieder erreichbar, wenn der
    Zielwert zurückgewechselt wird.
    """

    usb_storage_min_free_gb: float = 1.0
    """Ab wie wenig freiem Platz auf dem geteilten USB-Stick gewarnt wird (WP-515).

    Gilt für den Stick als Ganzes, unabhängig davon, ob Backup, Kamerabilder oder beides
    ihn füllen — die Warnung geht über die normalen Alarmkanäle der Anlage (Mehr →
    Benachrichtigungen, z. B. Telegram), wie jede andere Anlagenmeldung. Kein eigener
    Mechanismus dafür (Benutzerauftrag: „soll über die normalen Alarmfunktionen gehen").
    """

    max_image_mb: float = 10.0
    """Grenze für ein einzelnes Bild.

    Ein Endpunkt ohne Grenze ist ein Ausfall mit Ankündigung — hier besonders, weil das
    Ziel eine Box mit einer SD-Karte ist (ADR-0001). 10 MB reichen für ein
    Kamerabild in voller Auflösung deutlich.
    """

    # ── HTTP ───────────────────────────────────────────────────────────────────
    host: str = "0.0.0.0"  # im Container gewollt: Bind an alle Interfaces
    port: int = 8000
    cors_origins: tuple[str, ...] = ("http://localhost:3000",)

    # ── Datenbank ──────────────────────────────────────────────────────────────
    database_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://motherplant:motherplant@db:5432/motherplant")
    )
    database_pool_size: int = 10
    database_echo: bool = False

    geraetesteuerung: bool = False
    """Ob diese Anlage schaltbare Geräte betreibt (WP-147).

    **Die Grundsatzentscheidung des Betreibers, und die Vorgabe ist „nein".** Schaltbare
    Geräte bedeuten Relais, Kabel und Arbeit am Strom — viele wollen die Plattform nur als
    Monitor benutzen: messen, auswerten, warnen, nichts anfassen. Für die ist alles
    Gerätespezifische nicht bloss ungenutzt, sondern im Weg.

    **Warum anlagenweit und nicht je Grow:** Verkabelung ist eine Eigenschaft des Zelts,
    nicht des Durchgangs. Wer keine Relais hat, hat sie beim nächsten Grow auch nicht.
    `autonomy_level` bleibt davon unberührt — er beantwortet die andere Frage („wie viel
    darf die Anlage selbst entscheiden") und ergibt ohne Geräte ohnehin nichts.

    **Vorher stand diese Entscheidung als feste Liste im Frontend** (`GESPERRT` in
    `components/Chrome.tsx`, WP-108/109/130): vier Menüpunkte, für jeden durchgestrichen,
    dauerhaft. Das war dieselbe Aussage — nur konnte niemand sie zurücknehmen, auch wer
    tatsächlich Geräte anschliesst nicht.

    **Ausschalten darf nichts verstecken, das weiterläuft.** Wer zurück auf „nur
    beobachten" stellt, setzt damit jeden Grow auf Autonomie-Level 0; sonst bliebe eine
    Automation aktiv, deren Bedienung nicht mehr sichtbar ist. Das erledigt der Endpunkt
    ausdrücklich, siehe `api/v1/betriebsart.py`.
    """

    # ── Agenten (MCP) ──────────────────────────────────────────────────────────
    mcp_enabled: bool = True
    """Ob diese Instanz den MCP-Server und die OAuth-Endpunkte für Agenten anbietet (ADR-0037,
    ADR-0038). Standard **an**: MCP gehört zu jedem Plan. Wer es nicht will, schaltet es mit
    `MOTHERPLANT_MCP_ENABLED=false` ab; dann gibt es `/mcp` und `/oauth/…` gar nicht erst."""

    # ── MQTT ───────────────────────────────────────────────────────────────────
    mqtt_enabled: bool = True
    """Ob der Hub eine MQTT-Verbindung aufbaut.

    Abschaltbar, weil MQTT eine Option unter mehreren ist (Spec §2): ein Hub mit
    ausschliesslich Modbus- oder Shelly-Geräten braucht keinen Broker. In Tests
    ebenfalls aus, damit kein Hintergrundtask an einem Broker hängt.
    """

    mqtt_host: str = "mqtt"
    mqtt_port: int = 1883
    mqtt_username: str | None = None
    mqtt_password: str | None = None
    mqtt_client_id: str = "motherplant-hub"
    mqtt_base_topic: str = "grow"
    """Wurzel der Topic-Struktur aus Spec §45."""

    mqtt_auth_dir: Path | None = None
    """Wohin die Zugangsdaten je Node fuer den Broker geschrieben werden (WP-213, ADR-0028).

    **Nicht gesetzt heisst: es gibt sie nicht.** Dann laeuft alles wie vor WP-213 — jeder
    Node mit dem gemeinsamen `MQTT_PASSWORD`. Das ist der Zustand einer Box im Heimnetz
    (ADR-0001), in der der Broker keine oeffentliche Leitung hat; die Datei dort zu
    verlangen, waere Zeremonie.

    In einer Cloud-Instanz zeigt sie auf ein Volume, das der Broker schreibgeschuetzt
    einhaengt (`docker-compose.yml`). **Das Backend schreibt, der Broker liest** — und
    schickt sich selbst `SIGHUP`, wenn sich etwas geaendert hat (ADR-0028, Entscheidung 3:
    ein Docker-Socket im Backend waere der Zugang zur ganzen Maschine).
    """

    mqtt_tls_ca_file: Path | None = None
    """CA-Zertifikat für die MQTT-Verbindung (Spec §58, WP-038c1).

    Gesetzt heisst TLS. Der Port wird **nicht** mitgeraten — TLS auf 1883 ist erlaubt, wenn
    der Broker so betrieben wird, also wäre ein erzwungener Port hier falsch. Damit beides
    trotzdem nicht auseinanderläuft, leitet die Compose-Datei Port **und** CA-Datei aus
    einer einzigen Variable ab (`MQTT_TLS`); wer sie einzeln setzt, setzt beide.

    Selbst signiert ist der vorgesehene Fall (Entscheidung F-007): die eigene CA aus
    `scripts/certs.sh` steht hier, und damit gilt sie für den Hub als vertrauenswürdig.
    """

    mqtt_tls_insecure: bool = False
    """Hostnamen **nicht** prüfen. Für den Fall, dass der Broker unter einer Adresse
    erreicht wird, die nicht im Zertifikat steht — eine neue IP im Heimnetz etwa.

    Verschlüsselt bleibt die Verbindung; was wegfällt, ist die Gewissheit, mit **welchem**
    Server. Deshalb protokolliert der Hub es bei jedem Verbindungsaufbau als Warnung, statt
    es stillschweigend zu tun: der bequeme Schalter ist der, den man nach dem Debuggen
    vergisst. Besser ist, die Adresse in `HOSTS` an `scripts/certs.sh` zu geben.
    """

    # ── Simulation ─────────────────────────────────────────────────────────────
    simulation_speed: float = 1.0
    """Zeitraffer-Faktor. 60.0 = eine Minute Grow-Zeit pro Sekunde Echtzeit."""

    simulation_seed: int = 42
    """Fixer Seed, damit Simulationsläufe reproduzierbar sind."""

    # ── Pflanzenbeobachtung (docs/KI_VISION_HARDWAREPLAN.md, WP-245) ──────────
    observation_window_s: int = Field(default=120, ge=1)
    """Wie weit die Zeitstempel von RGB- und Klimaquelle auseinanderliegen dürfen, um
    noch zur selben `PlantObservation` zu gehören.

    Betriebsparameter, keine fachliche Regel: legt nur fest, wie tolerant die
    Zeitfenster-Zuordnung unabhängiger Nodes ist (KI_VISION_HARDWAREPLAN.md §9), nicht
    was eine Beobachtung fachlich bedeutet. 120 s deckt die im Hardwareplan gezeigten
    Versätze von wenigen Sekunden reichlich ab, ohne zwei tatsächlich verschiedene
    Aufnahmezyklen zusammenzuwerfen.
    """

    # ── Home Assistant (Spec §63, WP-035) ─────────────────────────────────────
    home_assistant_enabled: bool = False
    """Ob Sensoren und Geräte per MQTT Discovery in Home Assistant gespiegelt werden.

    Vorgabe **aus** — wie bei Ollama (WP-034): eine Installation ohne Home Assistant soll
    nicht ungefragt Discovery-Nachrichten auf den eigenen Broker schreiben.
    """

    home_assistant_discovery_prefix: str = "homeassistant"
    """Themen-Präfix, unter dem Home Assistant nach Discovery-Konfigurationen sucht —
    Home Assistants eigene Vorgabe, hier nur übernommen, nicht neu erfunden."""

    @field_validator(
        "mqtt_tls_ca_file",
        # **Aus Schaden, am 2026-09-07 sofort:** `${MQTT_PASSWORD:+/mosquitto/auth}` wird zu
        # `""`, sobald kein Broker-Passwort gesetzt ist — und `Path("")` ist `Path(".")`.
        # Der erste Testlauf hat `passwd` und `acl` mitten in die Quell-Wurzel geschrieben
        # (als `root`, weil der Container so laeuft), und `git add` scheiterte daran. Der
        # Fall stand schon in dieser Liste, die neue Einstellung fehlte darin.
        "mqtt_auth_dir",
        "firmware_signing_key",
        "build",
        "backup_s3_bucket",
        "backup_s3_endpoint",
        "backup_s3_access_key",
        "backup_s3_secret_key",
        "backup_s3_max_monthly_gb",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        """Leerer Text heisst „nicht gesetzt".

        **Docker Compose gibt eine nicht gesetzte Variable als leeren Text weiter**, nicht
        als fehlende Variable: `${MQTT_TLS:+/certs/ca.crt}` wird zu `""`, sobald TLS aus ist.
        Ohne diese Umsetzung würde `Path("")` daraus — und das ist `Path(".")`, also ein
        Verzeichnis, das existiert. Der Hub würde dann TLS versuchen und mit einer Meldung
        über ein Zertifikat scheitern, das niemand konfiguriert hat.
        """
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        """Erlaubt `MOTHERPLANT_CORS_ORIGINS=a,b` als kommaseparierte Liste."""
        if isinstance(value, str):
            return tuple(part.strip() for part in value.split(",") if part.strip())
        return value

    @model_validator(mode="after")
    def _a_public_instance_is_closed(self) -> Settings:
        """Eine öffentliche Anlage ohne Anmeldung startet nicht (ADR-0025, WP-183a).

        **Ein Fehler beim Start ist hier das mildere Ergebnis.** Die Alternative wäre eine
        Anlage, die im Internet steht, läuft, in `/health` „offen" meldet — und die niemand
        liest, weil sie ja läuft. Dieselbe Haltung wie bei ADR-0008: nicht heimlich.

        **Auch der Simulationsmodus ist hier ein Fehler**, und das ist kein Nebenpunkt: der
        Grow-Simulator erfindet Messwerte. In einer öffentlichen Anlage sähe ein Kunde
        erfundene Zahlen, die von echten nicht zu unterscheiden sind — eine Anzeige ohne
        Deckung, und die ist schlimmer als eine leere.
        """
        if not self.public_instance:
            return self
        fehlt = [name for name, feld in PUBLIC_INSTANCE_REQUIREMENTS if not getattr(self, feld)]
        if fehlt:
            raise ValueError(
                "MOTHERPLANT_PUBLIC_INSTANCE=true, aber "
                + ", ".join(fehlt)
                + (" steht" if len(fehlt) == 1 else " stehen")
                + " auf false. Eine öffentlich erreichbare Anlage braucht alle drei: "
                "ohne Anmeldung darf jeder Aktoren schalten und Nodes flashen, ohne "
                "Node-Token darf jeder Messwerte einspeisen, und ein Sitzungscookie ohne "
                "Secure geht über eine unverschlüsselte Verbindung mit (ADR-0025). "
                "Entweder alle auf true setzen, oder MOTHERPLANT_PUBLIC_INSTANCE weglassen."
            )
        if self.mode is Mode.SIMULATION:
            raise ValueError(
                "MOTHERPLANT_PUBLIC_INSTANCE=true zusammen mit MOTHERPLANT_MODE=SIMULATION: "
                "der Grow-Simulator erfindet Messwerte, und in einer öffentlichen Anlage "
                "wären sie von echten nicht zu unterscheiden. MOTHERPLANT_MODE auf LOCAL "
                "setzen."
            )
        return self

    @property
    def is_simulation(self) -> bool:
        return self.mode is Mode.SIMULATION

    @property
    def cloud_enabled(self) -> bool:
        """Cloud ist immer optional — die Kernfunktion hängt nie daran (Spec §2)."""
        return self.mode is Mode.LOCAL_CLOUD


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Zwischengespeicherte Settings-Instanz.

    In Tests mit `get_settings.cache_clear()` zurücksetzen.
    """
    return Settings()
