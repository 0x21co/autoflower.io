"""Zustellkanäle für Alerts (Spec §38, §60).

Der lokale Kanal ist keine Option: er ist die Datenbankzeile selbst und funktioniert
ohne Netz (Local First, §2). Alles andere kommt dazu — und darf ausfallen, ohne dass
der Alert verloren geht.

Dass ein Kanal ausgefallen ist, wird in `Alert.notified_channels` festgehalten. Ein
fehlgeschlagener Versand, den niemand sieht, sieht aus wie „kein Alarm" — und das ist
der gefährlichste Zustand von allen.
"""

from __future__ import annotations

import asyncio
import smtplib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from html import escape
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import httpx

from core.logging import get_logger

log = get_logger(__name__)

WEBHOOK_TIMEOUT_S = 5.0
"""Kurz gehalten: ein hängender Webhook darf die Alarmverarbeitung nicht aufhalten."""


@dataclass(frozen=True, slots=True)
class Notification:
    """Was zugestellt wird."""

    code: str
    severity: str
    message: str
    grow_id: str | None
    subject_id: str | None
    value: float | None
    limit_value: float | None
    duration_s: int | None
    raised_at: datetime

    grow_name: str | None = None
    phase_name: str | None = None
    subject_name: str | None = None
    unit: str | None = None
    timezone: str = "UTC"

    def to_json(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "grow_id": self.grow_id,
            "subject_id": self.subject_id,
            "value": self.value,
            "limit": self.limit_value,
            "duration_s": self.duration_s,
            "raised_at": self.raised_at.isoformat(),
        }

    def as_text(self) -> str:
        """Format aus Spec §38."""
        lines = [self.severity.upper(), "", self.message]
        if self.value is not None:
            lines.append(f"{self.value:g}")
        if self.limit_value is not None:
            lines += ["", "Limit:", f"{self.limit_value:g}"]
        if self.duration_s:
            minutes = self.duration_s // 60
            lines += ["", "Duration:", f"{minutes} minutes" if minutes else f"{self.duration_s} s"]
        return "\n".join(lines)

    def as_telegram_html(self) -> str:
        """Human-readable Telegram presentation; webhook payload stays stable."""

        def safe(value: str, limit: int = 400) -> str:
            return escape(value if len(value) <= limit else value[: limit - 1] + "…")

        names = {
            "humidity": "Luftfeuchtigkeit",
            "temperature": "Temperatur",
            "co2": "CO₂",
            "vpd": "VPD",
            "soil_moisture": "Substratfeuchte",
        }
        symbols = {
            "celsius": "°C",
            "percent": "%",
            "kpa": "kPa",
            "ppm": "ppm",
            "watt": "W",
            "w": "W",
            "g_m3": "g/m³",
        }
        source = self.subject_name or names.get(self.subject_id or "")
        raw_unit = self.unit or {"humidity": "percent", "temperature": "celsius"}.get(
            self.subject_id or "", ""
        )
        if self.code == "sensor_stale":
            raw_unit = "s"
        symbol = symbols.get(raw_unit, raw_unit)
        severity = {
            "critical": "🔴 Kritischer Alarm",
            "warning": "🟠 Bitte prüfen",
            "info": "🔵 Information",
        }.get(self.severity, "🔔 Hinweis")
        titles = {
            "target_out_of_range": "Außerhalb des Zielbereichs",
            "temperature_high": "Temperatur über der Sicherheitsgrenze",
            "temperature_low": "Temperatur unter der Sicherheitsgrenze",
            "humidity_high": "Luftfeuchtigkeit über der Sicherheitsgrenze",
            "humidity_low": "Luftfeuchtigkeit unter der Sicherheitsgrenze",
            "sensor_stale": "Sensorwerte fehlen",
            "device_failed": "Gerät meldet einen Fehler",
            "action_blocked": "Geräteaktion wurde blockiert",
            "device_cycling": "Gerät schaltet ständig an und aus",
            "targets_inconsistent": "Zielbereiche der Phase passen nicht zusammen",
            "power_data_missing": "Für ein Gerät fehlt die Leistung",
            "target_unreachable": "Zielwert wird mit diesem Gerät nicht erreicht",
            "test": "Deine Telegram-Verbindung funktioniert",
        }
        title = titles.get(self.code, "Neuer Hinweis zu deiner Anlage")
        lines = [f"<b>{severity} · AutoFlower</b>", "", f"<b>{safe(title)}</b>"]
        if self.grow_name:
            lines.append(f"🌱 {safe(self.grow_name, 100)}")
        if self.phase_name:
            lines.append(f"Phase: {safe(self.phase_name, 80)}")
        message = self.message
        if self.subject_id and source:
            message = message.replace(self.subject_id, source)
        lines += ["", safe(message)]
        details = []
        if source:
            details.append(f"Messgröße / Quelle: <b>{safe(source, 80)}</b>")
        value_label = "Letzter Messwert vor" if self.code == "sensor_stale" else "Messwert"
        if self.value is not None:
            details.append(
                f"{value_label}: <b>{self.value:g} {safe(symbol, 24)}</b>".replace(" </b>", "</b>")
            )
        if self.limit_value is not None:
            bound = "Zielgrenze" if self.code == "target_out_of_range" else "Grenzwert"
            if self.code == "sensor_stale":
                bound = "Erlaubte Datenpause"
            details.append(f"{bound}: {self.limit_value:g} {safe(symbol, 24)}".rstrip())
            if self.value is not None and self.code != "sensor_stale":
                delta_unit = "Prozentpunkte" if raw_unit == "percent" else symbol
                details.append(
                    (
                        f"Abweichung: {self.value - self.limit_value:+g} " f"{safe(delta_unit, 24)}"
                    ).rstrip()
                )
        if self.duration_s is not None and self.duration_s > 0:
            hours, rest = divmod(self.duration_s, 3600)
            minutes, seconds = divmod(rest, 60)
            duration = " ".join(
                part
                for part in [
                    f"{hours} Std." if hours else "",
                    f"{minutes} Min." if minutes else "",
                    f"{seconds} Sek." if seconds else "",
                ]
                if part
            )
            details.append(f"Besteht seit: {duration}")
        if details:
            lines += ["", *details]
        actions = {
            "sensor_stale": (
                "Prüfe Verbindung und Stromversorgung des Sensors "
                "sowie den Datenfluss in der App."
            ),
            "device_failed": (
                "Prüfe Gerätestatus, Verbindung und Stromversorgung "
                "in der App und an der Anlage."
            ),
            "action_blocked": (
                "Sieh im Protokoll nach, warum die Aktion blockiert wurde. "
                "Prüfe die Ursache, bevor du Einstellungen änderst."
            ),
            "test": (
                "Dieser Kanal ist erreichbar. Künftige Alarme werden entsprechend "
                "deiner Benachrichtigungseinstellungen zugestellt."
            ),
        }
        action = actions.get(
            self.code,
            "Prüfe den aktuellen Messwert und Verlauf in der App sowie den Zustand vor Ort.",
        )
        lines += ["", "<b>Was jetzt?</b>", action]
        at = self.raised_at.astimezone(ZoneInfo(self.timezone))
        lines += [
            "",
            f"<i>Gemeldet am {at:%d.%m.%Y · %H:%M:%S} "
            f"({safe(at.tzname() or self.timezone, 40)})</i>",
        ]
        return "\n".join(lines)


class Channel(Protocol):
    """Ein Zustellkanal."""

    name: str

    async def send(self, notification: Notification) -> None:
        """Stellt zu. Wirft bei Misserfolg — der Aufrufer protokolliert das."""
        ...


class LocalChannel:
    """Der lokale Kanal.

    Er tut nichts, weil der Alert bereits in der Datenbank steht. Er existiert als
    eigener Kanal, damit `notified_channels` auch im rein lokalen Betrieb einen Eintrag
    hat — sonst sähe ein Alert ohne Netz aus wie ein nicht zugestellter.
    """

    name = "local"

    async def send(self, notification: Notification) -> None:
        # **Nicht `message`.** Der Name ist in `LogRecord` belegt; er hat diese Zustellung
        # seit WP-014 bei jedem Alarm scheitern lassen — sichtbar nur in
        # `notified_channels` als „failed: KeyError". Seit WP-033b fängt der Logger das ab
        # (`core.logging._SafeLogger`), aber ein Feldname, der umbenannt werden muss, ist
        # ohnehin der falsche: `text` sagt hier mehr.
        log.info(
            "Alert",
            extra={
                "code": notification.code,
                "severity": notification.severity,
                "text": notification.message,
            },
        )


class WebhookChannel:
    """Zustellung per HTTP POST."""

    name = "webhook"

    def __init__(self, url: str, timeout_s: float = WEBHOOK_TIMEOUT_S) -> None:
        self._url = url
        self._timeout_s = timeout_s

    async def send(self, notification: Notification) -> None:
        async with httpx.AsyncClient(timeout=self._timeout_s) as client:
            response = await client.post(self._url, json=notification.to_json())
            response.raise_for_status()


TELEGRAM_TIMEOUT_S = 10.0
"""Etwas grosszuegiger als der Webhook, deutlich knapper als SMTP: ein Aufruf gegen die
Telegram-API ist ein einzelner HTTPS-Request, aber er geht ins Internet und nicht ins
eigene Netz."""

TELEGRAM_API = "https://api.telegram.org"


class TelegramChannel:
    """Zustellung als Telegram-Nachricht (WP-111).

    **Warum dieser Kanal jetzt mitgeliefert wird, obwohl der Webhook-Kanal das Gegenteil
    sagt.** Dort steht, Telegram gehoere als eigenes Paket installiert, weil es
    Zugangsdaten und einen Anbieter braucht — richtig fuer eine Anlage, die nur im eigenen
    Netz laeuft. Fuer ein Produkt, das Kunden buchen, stimmt es nicht mehr: dort ist "such
    dir ein Plugin und installier es" genau die Huerde, an der ein Benutzer aufgibt. Zwei
    Wege sollen reichen, und beide sollen ohne Bastelei funktionieren — E-Mail und
    Telegram.

    Der Bot-Token gehoert dem Betreiber, die Chat-ID dem Empfaenger. Beides steht in der
    Kanalkonfiguration; der Token wird als Geheimnis behandelt und geht nach dem Speichern
    nicht wieder hinaus (`secret_fields` in `drivers/notifier_telegram.py`).
    """

    name = "telegram"

    def __init__(self, bot_token: str, chat_id: str, timeout_s: float = TELEGRAM_TIMEOUT_S) -> None:
        self._bot_token = bot_token
        self._chat_id = chat_id
        self._timeout_s = timeout_s

    async def send(self, notification: Notification) -> None:
        async with httpx.AsyncClient(timeout=self._timeout_s) as client:
            response = await client.post(
                f"{TELEGRAM_API}/bot{self._bot_token}/sendMessage",
                json={
                    "chat_id": self._chat_id,
                    "text": notification.as_telegram_html(),
                    "parse_mode": "HTML",
                    "link_preview_options": {"is_disabled": True},
                },
            )
            # **Telegram antwortet auch im Fehlerfall gern mit 200 und `ok: false`** —
            # etwa bei einer unbekannten Chat-ID. Ein blosses `raise_for_status()` wuerde
            # das als Erfolg verbuchen, und der Benutzer haette einen Kanal, der still
            # nichts tut. Genau der Fall, gegen den die Probemeldung existiert.
            response.raise_for_status()
            antwort = response.json()
            if not antwort.get("ok", False):
                grund = antwort.get("description") or "Telegram lehnte die Nachricht ab"
                raise RuntimeError(f"Telegram: {grund}")


SMTP_TIMEOUT_S = 15.0
"""Grosszügiger als beim Webhook: ein SMTP-Dialog besteht aus mehreren Runden, und ein
Server mit STARTTLS braucht dafür spürbar länger als ein HTTP-POST."""


class EmailChannel:
    """Zustellung per E-Mail über einen SMTP-Server (Spec §38, WP-090).

    **Warum ein eigener Kanal und nicht ein Webhook auf einen Mailer.** Der Webhook-Kanal
    sagt in seinem Modulkopf, dass alles Weitere Sache des Betreibers sei — für einen
    Chat stimmt das, für E-Mail nicht: sie ist der Weg, der einen Menschen erreicht, der
    gerade **nicht** vor der Anlage sitzt, und ein Umweg über einen selbstgebauten Mailer
    ist genau das Stück Bastelei, das im Ernstfall nicht läuft.

    **Der Versand blockiert nicht.** `smtplib` ist synchron; ein Server, der nicht
    antwortet, würde die Alarmverarbeitung für die Dauer des Timeouts anhalten — und
    damit ausgerechnet dann, wenn mehrere Alarme gleichzeitig auflaufen. Deshalb läuft
    der Dialog in einem Thread.

    **Der Betreff trägt die Schwere und die Sache.** „motherplant.io: WARNING — humidity 68 %
    ausserhalb des Zielbereichs" ist in einer Mail-Übersicht lesbar, ohne sie zu öffnen.
    Das ist bei einem Alarm nicht Kosmetik: wer nachts drei Mails bekommt, entscheidet an
    der Betreffzeile, ob er aufsteht.
    """

    name = "email"

    def __init__(
        self,
        *,
        host: str,
        sender: str,
        recipients: Sequence[str],
        port: int = 587,
        username: str | None = None,
        password: str | None = None,
        security: str = "starttls",
        timeout_s: float = SMTP_TIMEOUT_S,
    ) -> None:
        if not host:
            raise ValueError("SMTP-Server fehlt")
        if not sender:
            raise ValueError("Absenderadresse fehlt")
        if not recipients:
            raise ValueError("keine Empfängeradresse")
        if security not in ("starttls", "ssl", "none"):
            raise ValueError(f"unbekannte Verschlüsselung '{security}'")

        self._host = host
        self._port = port
        self._sender = sender
        self._recipients = list(recipients)
        self._username = username
        self._password = password
        self._security = security
        self._timeout_s = timeout_s

    def _subject(self, notification: Notification) -> str:
        return f"motherplant.io: {notification.severity.upper()} — {notification.message}"

    def _body(self, notification: Notification) -> str:
        """Der Text aus §38, plus die Angaben, die eine Mail ohne die Oberfläche
        brauchbar machen."""
        lines = [notification.as_text(), ""]
        if notification.grow_id:
            lines.append(f"Grow: {notification.grow_id}")
        if notification.subject_id:
            lines.append(f"Betrifft: {notification.subject_id}")
        lines.append(f"Zeitpunkt: {notification.raised_at.isoformat()}")
        lines.append(f"Code: {notification.code}")
        return "\n".join(lines)

    def _deliver(self, notification: Notification) -> None:
        message = EmailMessage()
        message["Subject"] = self._subject(notification)
        message["From"] = self._sender
        message["To"] = ", ".join(self._recipients)
        message.set_content(self._body(notification))

        if self._security == "ssl":
            server: smtplib.SMTP = smtplib.SMTP_SSL(self._host, self._port, timeout=self._timeout_s)
        else:
            server = smtplib.SMTP(self._host, self._port, timeout=self._timeout_s)
        try:
            if self._security == "starttls":
                server.starttls()
            if self._username:
                server.login(self._username, self._password or "")
            server.send_message(message)
        finally:
            server.quit()

    async def send(self, notification: Notification) -> None:
        await asyncio.to_thread(self._deliver, notification)
