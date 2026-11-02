"""Der Dienst (CAMERA_EDGE_NODE.md §7, §23).

Eine Schleife, die vier Dinge tut und sonst nichts:

    Einstellungen abholen     -> was die Anlage bestimmt (WP-233, ADR-0029)
    aufnehmen, wenn faellig   -> in die Warteschlange
    Warteschlange leeren      -> zur Cloud, aelteste zuerst
    Zustand melden            -> Heartbeat
    Grenzen erzwingen         -> Aufraeumen nach §11.3

**Kein Prozess in dieser Schleife darf sie beenden koennen.** Eine abgezogene Kamera,
eine tote Internetleitung, eine Cloud mit 500er-Antworten: alles davon ist ein Zustand,
den der Dienst melden und ueberleben soll. Was ihn beendet, sind genau zwei Dinge — eine
unbrauchbare Konfiguration beim Start (dann laeuft er nie an) und ein `SIGTERM`.

**Kein offener Port** (§20). Alle Verbindungen gehen vom Pi zur Cloud. Kein
Port-Forwarding, kein eingehender Zwang, kein eingebauter Fernzugriff (§24).
"""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
import time as zeit
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from motherplant_camera import v4l2 as kern

from motherplant_edge import __version__, capture, fernkonfig
from motherplant_edge import config as konf
from motherplant_edge import ptz as ptz_modul
from motherplant_edge.health import Zustand
from motherplant_edge.scheduler import Zeitplan
from motherplant_edge.spool import Spool, SpoolFullError
from motherplant_edge.uploader import Uploader, Verdikt, backoff
from motherplant_edge.weckruf import WARTEN_S, Weckruf

TICK_S = 5.0
"""Wie oft die Schleife nachsieht.

Kurz, damit ein `systemctl stop` nicht bis zur naechsten Aufnahme wartet — und weil die
Wartezeiten aus dem Zurueckweichen (§21) sonst nur in Fuenf-Minuten-Schritten aufgehen
wuerden. Ein Durchlauf ohne Arbeit kostet nichts.
"""

WARTUNG_S = 60.0
"""Abstand fuers Aufraeumen. Die Grenzen aus §11.3 muessen nicht sekundengenau greifen."""

log = logging.getLogger("motherplant-camera-edge")


class Dienst:
    """Der laufende Camera Edge Node."""

    def __init__(self, config: konf.Config) -> None:
        self._config = config
        self._spool = Spool(
            config.spool.path,
            max_bytes=config.spool.max_bytes,
            max_age_days=config.spool.max_age_days,
            min_free_bytes=config.spool.min_free_bytes,
        )
        self._zeitplan = Zeitplan(
            interval_minutes=config.capture.interval_minutes,
            state_path=config.spool.state_path / "schedule.json",
            night_skip_enabled=config.capture.night_skip_enabled,
            night_start=config.capture.night_start,
            night_end=config.capture.night_end,
        )
        self._uploader = Uploader(
            base_url=config.cloud.base,
            node_id=config.cloud.node_id,
            token=config.cloud.token,
            request_timeout_s=config.upload.request_timeout_seconds,
            allow_plaintext=config.cloud.allow_plaintext,
            runtime_version=__version__,
        )
        # **Eine zweite Verbindung fuer den Weckruf** (WP-450): `http.client` ist nicht fuer
        # zwei Threads gedacht, und die Anfrage bleibt bis zu `WARTEN_S` offen.
        self._aufwecken = threading.Event()
        self._weckruf = Weckruf(
            Uploader(
                base_url=config.cloud.base,
                node_id=config.cloud.node_id,
                token=config.cloud.token,
                request_timeout_s=WARTEN_S + 15.0,
                allow_plaintext=config.cloud.allow_plaintext,
                runtime_version=__version__,
            ),
            config.camera.id,
            self._aufwecken,
        )
        self._zustand = Zustand(
            node_id=config.cloud.node_id,
            runtime_version=__version__,
            gestartet=_jetzt(),
            last_capture_at=self._zeitplan.last_capture_at(),
        )
        self._fern = fernkonfig.Speicher(config.spool.state_path / fernkonfig.DATEINAME)
        self._ptz: ptz_modul.Relais | None = None
        if config.ptz.enabled:
            self._ptz = ptz_modul.Relais(
                ptz_modul.UdpSender(config.ptz.visca_host, config.ptz.visca_port)
            )
        # **Eigene Kamera-Zeile, eigener Fernstand** (WP-548): `ptz` gilt ggf. einer
        # anderen Kamera in der Anlage als `camera.id` — siehe `Config.remote_camera_id`.
        # Ein eigenes Verzeichnis (`entfernt/`) statt derselben Zustandsdatei: beide
        # Fernstaende haben unabhaengig voneinander einen „zuletzt erledigt"-Stand.
        self._fern_entfernt: fernkonfig.Speicher | None = None
        if config.remote_camera_id:
            self._fern_entfernt = fernkonfig.Speicher(
                config.spool.state_path / "entfernt" / fernkonfig.DATEINAME
            )
        # **Sofort uebernehmen, nicht erst bei der naechsten Aenderung.** `_zeitplan`
        # entsteht oben aus der oertlichen `config.yaml` (die keine Nachtruhe kennt);
        # `_fern` kann aus der neben der Warteschlange gespeicherten Datei bereits eine
        # von der Anlage gesetzte Nachtruhe mitbringen. Ohne diese Zeile blieb die
        # Nachtruhe nach jedem Neustart abgeschaltet, bis sich der Fernstand das naechste
        # Mal *aendert* — `_einstellungen_abholen()` synchronisiert nur bei einer
        # Aenderung gegenueber dem zuletzt bekannten Stand, und der ist nach einem
        # Neustart bereits der gespeicherte. Gefunden, weil eine Kamera mit korrekt
        # gesetzter Nachtruhe nach einem Neustart trotzdem nachts weiter aufnahm.
        self._zeitplan.nachtfenster(
            night_skip_enabled=self._fern.stand.night_skip_enabled,
            night_start=self._fern.stand.night_start,
            night_end=self._fern.stand.night_end,
        )
        if self._fern.stand.interval_minutes is not None:
            self._zeitplan.takt(self._fern.stand.interval_minutes)
        self._laeuft = True
        self._letzte_wartung = 0.0
        self._letzter_heartbeat = 0.0
        self._letzter_abruf = 0.0
        self._kamera_fehlt_gemeldet = False

    # ── Lebenszyklus ────────────────────────────────────────────────────────────

    def stop(self, *_: object) -> None:
        """Beendet die Schleife nach dem laufenden Durchgang.

        Kein Abbruch mitten im Upload: eine halb gesendete Anfrage waere ein Bild, das
        die Cloud vielleicht hat und vielleicht nicht — und genau dafuer gibt es die
        `capture_id` (§12), aber ein sauberes Ende ist billiger als ein Sonderfall.
        """
        if self._laeuft:
            log.info("Beende nach dem laufenden Durchgang")
        self._laeuft = False

    def run(self) -> int:
        log.info(
            "Camera Edge Node %s startet · Node %s · Kamera %s · alle %d min · Ziel %s",
            __version__,
            self._config.cloud.node_id,
            self._config.camera.id,
            self._config.capture.interval_minutes,
            self._config.cloud.base,
        )
        bericht = self._spool.sweep(jetzt=_jetzt())
        if bericht.waisen:
            log.info("Aufgeraeumt: %d Reste aus einem fruehen Abbruch", bericht.waisen)
        log.info(
            "Warteschlange: %d Aufnahmen, %d Bytes", self._spool.count(), self._spool.bytes_used()
        )

        self._weckruf.starten()
        while self._laeuft:
            begonnen = zeit.monotonic()
            try:
                self._durchgang()
            except Exception:
                # **Der einzige Ort mit einem blinden Fang, und mit Absicht.** Was hier
                # ankommt, ist ein Fehler, den wir nicht vorhergesehen haben; ihn den
                # Dienst beenden zu lassen hiesse, dass ab jetzt keine Aufnahme mehr
                # entsteht. Der Aufruf steht mit Rueckverfolgung im Journal.
                log.exception("Unerwarteter Fehler im Durchgang — der Dienst laeuft weiter")
                self._zustand.last_error = "unerwarteter Fehler, siehe Journal"
            takt = self._config.live.tick_seconds if self._live_gewuenscht(_jetzt()) else TICK_S
            self._schlafen(takt - (zeit.monotonic() - begonnen))
        self._weckruf.stoppen()
        return 0

    def _live_gewuenscht(self, jetzt: datetime) -> bool:
        """Sieht gerade jemand zu? **Der spaetere der beiden Zeitpunkte gilt**: der
        Weckruf ist meist schneller, der Konfigurationsabruf bleibt der Ausweg, wenn die
        Anlage den Weckruf nicht kennt oder er ausfaellt."""
        stand = self._fern.stand.stream_requested_until
        weckruf = self._weckruf.stream_requested_until
        bis = max((w for w in (stand, weckruf) if w is not None), default=None)
        return stand_aktiv(self._fern.stand.enabled, bis, jetzt)

    def _fernsteuerung_gewuenscht(self, jetzt: datetime) -> bool:
        """Will gerade jemand die entfernte Kamera per PTZ steuern (WP-548)?

        **Kein Weckruf hier** — anders als bei der eigenen Live-Ansicht (WP-450) hat
        die entfernte Kamera keinen eigenen Weckruf-Mechanismus; PTZ-Anfragen setzen
        nur `stream_requested_until`, das dieser Node beim naechsten Abruf sieht
        (hoechstens `ABRUF_S_DRINGEND`, sobald er dadurch selbst schon „dringend" ist —
        ein Henne-Ei-Problem, das sich nach spaetestens `ABRUF_S` von selbst ausgleicht).
        """
        if self._fern_entfernt is None:
            return False
        stand = self._fern_entfernt.stand
        return stand_aktiv(stand.enabled, stand.stream_requested_until, jetzt)

    def _schlafen(self, dauer: float) -> None:
        """Wartet, aber nicht ueber ein `SIGTERM` hinweg.

        **`max(0.0, ...)` ist Pflicht, nicht Kosmetik.** Zwischen der Schleifenbedingung
        und dem `sleep`-Aufruf liegt ein zweiter `monotonic()`-Aufruf; die Zeit dazwischen
        reicht unter Last (GC, Scheduler), um einen eben noch positiven Rest ins Negative
        zu drehen — `time.sleep()` wirft dann `ValueError` und beendet den Dienst
        (beobachtet am 2026-09-14, `journalctl -u motherplant-camera-edge`).
        """
        ende = zeit.monotonic() + dauer
        while self._laeuft and zeit.monotonic() < ende:
            # Der Weckruf beendet den Schlaf vorzeitig (WP-450) — sonst wartete das erste
            # Live-Bild bis zu `TICK_S` auf den Rest des Schlafs.
            if self._aufwecken.wait(max(0.0, min(0.5, ende - zeit.monotonic()))):
                self._aufwecken.clear()
                return

    # ── Ein Durchgang ───────────────────────────────────────────────────────────

    def _durchgang(self) -> None:
        jetzt = _jetzt()
        # **Dringlichkeit vor dem Abruf bestimmt, aus dem Stand vor diesem Abruf** —
        # eine Naeherung (WP-548): sieht gerade jemand zu, bleibt das fuer diesen
        # Durchgang so, auch wenn sich das gleich aendern koennte. Der naechste
        # Durchgang (hoechstens `ABRUF_S_DRINGEND` spaeter) korrigiert das.
        dringend = self._live_gewuenscht(jetzt) or self._fernsteuerung_gewuenscht(jetzt)
        # **Zuerst abholen, dann entscheiden.** Wer eine Nachtruhe einschaltet oder die
        # Kamera stilllegt, soll nicht noch eine Aufnahme aus dem alten Stand bekommen.
        self._einstellungen_abholen(dringend=dringend)
        stand = self._fern.stand

        if not stand.enabled:
            # Stillgelegt heisst stillgelegt (WP-043) — auch ein angefordertes Testfoto
            # entsteht dann nicht, und auch keine Live-Ansicht. Der Zeitplan laeuft
            # weiter, er kommt nur nie zum Zug.
            self._hochladen()
            self._wartung(jetzt)
            self._heartbeat(jetzt)
            return

        if self._fern.aufnahme_faellig():
            log.info("Testfoto angefordert — nehme sofort auf")
            self._aufnehmen(jetzt)
            # **Erst nach dem Versuch abhaken**, und auch nach einem gescheiterten: sonst
            # dreht eine Kamera mit einem Wackelkontakt in jedem Durchgang eine Runde.
            self._fern.aufnahme_erledigt()
        elif self._zeitplan.due(jetzt):
            self._aufnehmen(jetzt)

        if (
            self._ptz is not None
            and self._fern_entfernt is not None
            and self._fern_entfernt.ptz_befehl_faellig()
        ):
            self._ptz_ausfuehren(self._fern_entfernt.stand.ptz_command or {})

        if self._live_gewuenscht(jetzt):
            # **Ein Bild je Durchgang, kein eigener Takt** (WP-261, ADR-0030). Solange
            # jemand zusieht, laeuft die Schleife im Takt `live.tick_seconds` statt
            # `TICK_S` (WP-450), das Bild ist klein (`live.width`/`height`). Der Dienst
            # bleibt einschleifig; nur der Weckruf hat einen eigenen Thread.
            self._live_bild(jetzt)

        self._hochladen()
        self._wartung(jetzt)
        self._heartbeat(jetzt)

    def _einstellungen_abholen(self, *, dringend: bool) -> None:
        """Holt die Einstellungen der Anlage, hoechstens alle `ABRUF_S` Sekunden —
        oder alle `ABRUF_S_DRINGEND`, waehrend jemand zusieht (WP-548: derselbe Zustand
        wie bei der Live-Ansicht ist auch das richtige Signal fuer einen frischen
        PTZ-Befehl, kein zweiter Weckruf-Mechanismus noetig).

        **Ein Fehlschlag ist folgenlos.** Der letzte bekannte Stand bleibt stehen; der
        Node arbeitet ohne die Anlage weiter (§1, Local First). Genau darum wird hier
        auch nichts in `last_error` geschrieben — ein Abruf, der nicht durchkam, ist kein
        Zustand, den ein Betreiber sehen muss, solange die Kamera aufnimmt.
        """
        schwelle = fernkonfig.ABRUF_S_DRINGEND if dringend else fernkonfig.ABRUF_S
        if self._letzter_abruf and zeit.monotonic() - self._letzter_abruf < schwelle:
            return
        self._letzter_abruf = zeit.monotonic()

        roh = self._uploader.einstellungen(self._config.camera.id)
        if roh is None:
            return
        try:
            vorher = self._fern.stand
            stand = self._fern.uebernehmen(roh)
        except fernkonfig.ConfigFehler as fehler:
            # **Gemeldet, nicht geraten** (Leitlinie §2). Eine Antwort, die nicht zum
            # Vertrag passt, ist ein Fehler der Anlage — und der letzte Stand ist
            # brauchbarer als ein erfundener.
            log.error("Einstellungen aus der Anlage unbrauchbar, behalte den letzten: %s", fehler)
            self._zustand.last_error = f"Einstellungen unbrauchbar: {fehler}"
            return

        self._weckruf.bekannt_machen(stand.stream_requested_until)
        if self._fern_entfernt is not None:
            self._einstellungen_entfernt_abholen()
        if stand != vorher:
            log.info(
                "Einstellungen aktualisiert · aktiv=%s · Takt=%s · Nachtruhe=%s · %d Bildwerte",
                stand.enabled,
                stand.interval_minutes,
                stand.night_skip_enabled,
                len(stand.controls or {}),
            )
            self._zeitplan.nachtfenster(
                night_skip_enabled=stand.night_skip_enabled,
                night_start=stand.night_start,
                night_end=stand.night_end,
            )
            if stand.interval_minutes is not None:
                self._zeitplan.takt(stand.interval_minutes)

    def _einstellungen_entfernt_abholen(self) -> None:
        """Holt die Einstellungen der entfernten Kamera (WP-548: `ptz` gilt ggf. einer
        anderen Kamera-Zeile als `camera.id`, siehe `Config.remote_camera_id`).

        Derselbe Ablauf wie `_einstellungen_abholen`, nur fuer eine zweite Kamera-Zeile
        und ohne eigenen Taktabruf (`_letzter_abruf` oben gilt fuer beide zusammen) —
        ein Fehlschlag ist auch hier folgenlos, der letzte Stand bleibt stehen.
        """
        assert self._fern_entfernt is not None
        roh = self._uploader.einstellungen(self._config.remote_camera_id)
        if roh is None:
            return
        try:
            self._fern_entfernt.uebernehmen(roh)
        except fernkonfig.ConfigFehler as fehler:
            log.error(
                "Einstellungen der entfernten Kamera unbrauchbar, behalte den letzten: %s",
                fehler,
            )

    def _aufnehmen(self, jetzt: datetime) -> None:
        """Nimmt ein Bild auf und legt es in die Warteschlange.

        **Der Zeitstempel entsteht hier** (§13) und wird beim spaeteren Upload nie neu
        erzeugt. Fuer Timeline, Timelapse und Vergleich ist `captured_at` die
        maßgebliche Zahl — ein Bild, das drei Stunden in der Warteschlange lag, gehoert
        an die Stelle, an der es aufgenommen wurde.
        """
        try:
            bild = capture.aufnehmen(self._kameraeinstellungen(jetzt))
        except capture.CameraMissingError as fehler:
            self._zustand.camera_connected = False
            self._zustand.last_error = f"Kamera nicht gefunden: {fehler}"
            if not self._kamera_fehlt_gemeldet:
                # Einmal als Warnung, danach nur noch leise: eine Kamera, die ueber Nacht
                # abgezogen ist, soll das Journal nicht mit derselben Zeile fuellen.
                log.warning("Kamera nicht gefunden: %s", fehler)
                self._kamera_fehlt_gemeldet = True
            else:
                log.debug("Kamera weiterhin nicht gefunden")
            return
        except kern.V4L2Error as fehler:
            self._zustand.camera_connected = True
            self._zustand.last_error = f"Aufnahme gescheitert: {fehler}"
            log.warning("Aufnahme gescheitert: %s", fehler)
            return

        self._kamera_fehlt_gemeldet = False
        self._zustand.camera_connected = True

        try:
            eintrag = self._spool.add(
                bild.data,
                captured_at=jetzt,
                width=bild.width,
                height=bild.height,
                camera_id=self._config.camera.id,
                runtime_version=__version__,
            )
        except SpoolFullError as fehler:
            # **Die Aufnahme ist verloren, und das wird gesagt** (§11.3). Nicht
            # stillschweigend das Wurzeldateisystem fuellen, und nicht so tun, als sei
            # nichts gewesen.
            self._zustand.verworfen += 1
            self._zustand.last_error = f"Warteschlange voll: {fehler}"
            log.error("Aufnahme verworfen, Warteschlange voll: %s", fehler)
            return

        # Erst jetzt vermerken: ein Absturz zwischen Aufnahme und Vermerk soll eher ein
        # Bild doppelt ergeben (die `capture_id` faengt das ab) als eine Stunde
        # verschlucken.
        self._zeitplan.record(jetzt)
        self._zustand.last_capture_at = jetzt
        self._zustand.last_error = None
        log.info(
            "Aufnahme %s · %dx%d · %d Bytes · %s",
            eintrag.capture_id,
            eintrag.width,
            eintrag.height,
            eintrag.size_bytes,
            bild.device,
        )

    def _ptz_ausfuehren(self, befehl: Mapping[str, object]) -> None:
        """Setzt einen angeforderten PTZ-Befehl um (WP-548).

        **Erst nach dem Versuch abhaken**, auch nach einem gescheiterten — derselbe
        Grund wie bei `aufnahme_erledigt`: ein Befehl, der am Geraet nicht ankommt, soll
        nicht in jedem Durchgang erneut versucht werden, sondern beim naechsten
        Tastendruck durch einen neuen ersetzt werden.
        """
        assert self._ptz is not None
        try:
            self._ptz.schicken(befehl)
            log.info("PTZ-Befehl ausgefuehrt: %s", befehl)
        except ptz_modul.UnbekannterBefehlError as fehler:
            log.warning("PTZ-Befehl unbrauchbar, verworfen: %s", fehler)
        except OSError as fehler:
            log.warning("PTZ-Befehl nicht zustellbar: %s", fehler)
        assert self._fern_entfernt is not None
        self._fern_entfernt.ptz_befehl_erledigt()

    def _live_bild(self, jetzt: datetime) -> None:
        """Nimmt ein Bild fuer die Live-Ansicht auf und schickt es, ohne es abzulegen
        (WP-261, ADR-0030).

        **Geht nie in die Warteschlange.** Ein Live-Bild hat keine Historie — es soll
        genau einmal ankommen oder gar nicht, nie Tage spaeter nachgeholt werden. Ein
        Fehlschlag (Kamera weg, Netz weg) wird darum nur protokolliert, nicht in
        `last_error` vermerkt: er ist kein Zustand, der einen Betreiber beunruhigen soll,
        solange die eigentliche Aufnahme (`_aufnehmen`) weiterlaeuft.
        """
        live = self._config.live
        einstellungen = replace(
            self._kameraeinstellungen(jetzt),
            width=live.width,
            height=live.height,
            warmup_frames=live.warmup_frames,
        )
        try:
            bild = capture.aufnehmen(einstellungen)
        except (capture.CameraMissingError, kern.V4L2Error) as fehler:
            log.debug("Live-Ansicht: kein Bild (%s)", fehler)
            return

        ergebnis = self._uploader.stream_frame(self._config.camera.id, bild.data)
        if not ergebnis.ok:
            log.debug("Live-Ansicht: Bild nicht angekommen (%s)", ergebnis.detail)

    def _kameraeinstellungen(self, jetzt: datetime) -> konf.CameraConfig:
        """Die oertliche Konfiguration mit den Bildwerten der Anlage darueber.

        Die Zusammenfuehrung selbst steht als reine Funktion in `fernkonfig` — dort ist
        sie ohne einen laufenden Dienst pruefbar, und genau dort sass der Fehler, den das
        erste Ausrollen gezeigt hat.
        """
        return fernkonfig.kamera_mit_fernwerten(
            self._config.camera,
            self._fern.stand,
            ist_nacht=self._zeitplan.in_night_window(jetzt),
        )

    def _hochladen(self) -> None:
        """Leert die Warteschlange, **aelteste zuerst** (§11.2)."""
        jetzt = _jetzt()
        wartend = self._spool.pending(jetzt=jetzt)[: self._config.upload.max_batch]
        for eintrag in wartend:
            if not self._laeuft:
                return
            pfad = eintrag.bild(self._spool.pfad)
            try:
                data = pfad.read_bytes()
            except OSError as fehler:
                log.warning("Bild %s nicht lesbar: %s", eintrag.capture_id, fehler)
                continue

            ergebnis = self._uploader.upload(eintrag, data)
            if ergebnis.verdikt is Verdikt.ANGENOMMEN:
                self._spool.done(eintrag)
                self._zustand.last_upload_at = _jetzt()
                self._zustand.last_error = None
                log.info(
                    "Upload bestaetigt %s (aufgenommen %s)",
                    eintrag.capture_id,
                    eintrag.captured_at.isoformat(timespec="seconds"),
                )
                continue

            eintrag.attempts += 1
            eintrag.last_error = f"{ergebnis.status or '-'} {ergebnis.detail}".strip()

            if ergebnis.verdikt is Verdikt.ENDGUELTIG:
                # **Nicht wiederholen, sichtbar werden** (§21). Das Bild bleibt liegen:
                # ein falscher Token wird ausgetauscht, eine falsche Kamera-Zuordnung
                # korrigiert — und danach soll die Aufnahme noch da sein.
                eintrag.next_attempt_at = None
                self._spool.update(eintrag)
                self._zustand.last_error = (
                    f"Upload endgueltig abgelehnt ({ergebnis.status}): {ergebnis.detail}"
                )
                log.error(
                    "Upload endgueltig abgelehnt %s: %s %s — die Aufnahme bleibt in der "
                    "Warteschlange, bis die Ursache behoben ist",
                    eintrag.capture_id,
                    ergebnis.status,
                    ergebnis.detail,
                )
                return

            wartezeit = backoff(
                eintrag.attempts,
                initial=self._config.upload.retry_initial_seconds,
                maximum=self._config.upload.retry_max_seconds,
            )
            eintrag.next_attempt_at = _jetzt() + timedelta(seconds=wartezeit)
            self._spool.update(eintrag)
            self._zustand.last_error = f"Upload verschoben: {ergebnis.detail}"
            log.info(
                "Upload verschoben %s um %.0fs (%s)",
                eintrag.capture_id,
                wartezeit,
                ergebnis.detail or ergebnis.status,
            )
            # **Nach dem ersten Fehlschlag aufhoeren.** Ist die Leitung weg, ist sie fuer
            # alle Bilder weg; die restlichen einzeln in ihr Timeout laufen zu lassen
            # kostete Minuten, in denen keine Aufnahme entsteht.
            return

    def _wartung(self, jetzt: datetime) -> None:
        if zeit.monotonic() - self._letzte_wartung < WARTUNG_S:
            return
        self._letzte_wartung = zeit.monotonic()
        bericht = self._spool.sweep(jetzt=jetzt)
        if bericht.etwas_verloren:
            self._zustand.verworfen += bericht.nach_alter + bericht.notverworfen
            self._zustand.last_error = (
                f"Grenze aus §11.3 hat {bericht.nach_alter + bericht.notverworfen} "
                "Aufnahmen verworfen"
            )
            log.error(
                "Aufnahmen verworfen: %d wegen Alter, %d als Notverwurf (Warteschlange "
                "ueber spool.max_bytes)",
                bericht.nach_alter,
                bericht.notverworfen,
            )
        self._zustand.queued_images = self._spool.count()
        self._zustand.spool_bytes = self._spool.bytes_used()

    def _heartbeat(self, jetzt: datetime) -> None:
        if not self._config.heartbeat.enabled:
            return
        abstand = self._config.heartbeat.interval_minutes * 60
        if self._letzter_heartbeat and zeit.monotonic() - self._letzter_heartbeat < abstand:
            return
        self._letzter_heartbeat = zeit.monotonic()
        self._zustand.queued_images = self._spool.count()
        self._zustand.spool_bytes = self._spool.bytes_used()
        ergebnis = self._uploader.heartbeat(self._zustand.payload(jetzt=jetzt))
        if not ergebnis.ok:
            # **Ein gescheiterter Heartbeat ist kein Fehler des Dienstes.** Er wird nicht
            # nachgeholt und nicht in die Warteschlange gelegt: gefragt ist immer der
            # jetzige Zustand, und der naechste ist in fuenf Minuten faellig.
            log.debug("Heartbeat nicht angekommen: %s", ergebnis.detail)

    # ── Einmaliger Durchlauf, fuer die Einrichtung ──────────────────────────────

    def einmal(self) -> int:
        """Eine Aufnahme, ein Upload-Versuch, dann Schluss (`--once`).

        Das ist der Befehl, mit dem man nach der Einrichtung sieht, ob die Kette steht —
        ohne eine Stunde auf das erste Intervall zu warten.
        """
        jetzt = _jetzt()
        # **Auch hier zuerst abholen.** `--once` ist der Befehl, mit dem jemand eine
        # Aenderung aus der Oberflaeche sofort sehen will; mit dem alten Stand
        # aufzunehmen waere genau die Verwirrung, die dieses Paket abschafft.
        self._einstellungen_abholen(dringend=True)
        self._aufnehmen(jetzt)
        self._hochladen()
        self._wartung(jetzt)
        offen = self._spool.count()
        if self._zustand.last_error:
            log.error("Letzter Fehler: %s", self._zustand.last_error)
        log.info("Warteschlange: %d Aufnahmen offen", offen)
        return 0 if not self._zustand.last_error else 1


def stand_aktiv(aktiv: bool, bis: datetime | None, jetzt: datetime) -> bool:
    """Soll die Live-Ansicht bedient werden? Nur bei einer eingeschalteten Kamera und
    einem Zeitpunkt in der Zukunft."""
    return aktiv and bis is not None and jetzt < bis


def _jetzt() -> datetime:
    """Jetzt, mit Zeitzone.

    **Nie ohne.** `captured_at` geht so an die Cloud, und ein Zeitstempel ohne Zone ist
    dort eine Behauptung, die je nach Empfaenger anders gelesen wird (§13). Der Pi
    braucht dafuer eine verlaessliche Uhr — `systemd-timesyncd` genuegt.
    """
    return datetime.now(UTC).astimezone()


# ── Aufruf ──────────────────────────────────────────────────────────────────────


def _logging_einrichten(stufe: str) -> None:
    """Log nach stdout, ohne Zeitstempel (§23).

    Den setzt `journald` selbst davor; zwei Zeitstempel je Zeile sind schwerer zu lesen
    als einer. Wer den Dienst von Hand startet, sieht dieselben Zeilen.
    """
    logging.basicConfig(
        stream=sys.stdout,
        level=getattr(logging, stufe.upper(), logging.INFO),
        format="%(levelname)-7s %(message)s",
    )


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="motherplant-camera-edge",
        description=(
            "Nimmt nach Zeitplan Bilder einer USB-Kamera auf und uebertraegt sie an die "
            "AutoFlower-Cloud (docs/CAMERA_EDGE_NODE.md)."
        ),
    )
    p.add_argument(
        "--config",
        type=Path,
        default=konf.DEFAULT_CONFIG_PATH,
        help=f"Konfigurationsdatei (Vorgabe: {konf.DEFAULT_CONFIG_PATH})",
    )
    p.add_argument("--once", action="store_true", help="eine Aufnahme, ein Upload, dann Schluss")
    p.add_argument(
        "--cameras",
        action="store_true",
        help="angeschlossene Kameras mit ihrer Kennung zeigen (braucht keine Konfiguration)",
    )
    p.add_argument(
        "--check",
        action="store_true",
        help="Konfiguration und Kamera pruefen, ohne aufzunehmen",
    )
    p.add_argument("--log-level", default="INFO", help="DEBUG, INFO, WARNING, ERROR")
    p.add_argument("--version", action="version", version=f"motherplant-camera-edge {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    _logging_einrichten(args.log_level)

    if args.cameras:
        return _kameras_zeigen()

    try:
        config = konf.load(args.config)
    except konf.ConfigError as fehler:
        # **Beim Start abbrechen, nicht spaeter** (§17). Ein Dienst, der ohne Kamera-ID
        # anlaeuft und erst in einer Stunde daran scheitert, meldet den Fehler zu einer
        # Zeit, zu der niemand hinsieht.
        log.error("Konfiguration: %s", fehler)
        return 2

    if args.check:
        return _pruefen(config)

    dienst = Dienst(config)
    signal.signal(signal.SIGTERM, dienst.stop)
    signal.signal(signal.SIGINT, dienst.stop)
    if args.once:
        return dienst.einmal()
    return dienst.run()


def _kameras_zeigen() -> int:
    gefunden = capture.verfuegbare_kameras()
    if not gefunden:
        from motherplant_camera import discovery

        log.error("%s", discovery.diagnose() or "Keine Videogeraete gefunden.")
        return 1
    breite = max(len(str(item["device_key"])) for item in gefunden)
    for item in gefunden:
        marke = "Bild" if item["usable"] else "kein Bild"
        log.info(
            "%-*s  %-9s  %-12s  %s",
            breite,
            item["device_key"],
            marke,
            item["device"],
            item["name"],
        )
    log.info("")
    log.info("Die Kennung links gehoert unter 'camera.device_key' in die Konfiguration.")
    log.info("Nur Zeilen mit 'Bild' liefern Aufnahmen — der Rest sind Metadaten-Knoten")
    log.info("derselben Kamera.")
    return 0


def _pruefen(config: konf.Config) -> int:
    """`--check`: sagt, was der Dienst beim Start finden wuerde."""
    log.info("Konfiguration gelesen · Node %s · Kamera %s", config.cloud.node_id, config.camera.id)
    log.info("Ziel %s", config.cloud.base)
    log.info("Warteschlange %s (Grenze %d Bytes)", config.spool.path, config.spool.max_bytes)
    try:
        pfad = capture.geraet(config.camera)
    except capture.CameraMissingError as fehler:
        log.error("Kamera: %s", fehler)
        return 1
    log.info("Kamera gefunden unter %s", pfad)
    formate = kern.formats(pfad)
    if formate is None or "MJPG" not in formate:
        log.error(
            "%s fuehrt kein MJPG — dieser Knoten liefert keine Bilder. "
            "`motherplant-camera-edge --cameras` zeigt die brauchbaren.",
            pfad,
        )
        return 1
    log.info("MJPG vorhanden. Ein Testbild macht `--once`.")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
