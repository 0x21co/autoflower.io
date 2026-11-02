"""Strukturiertes Logging mit Korrelations-ID.

Jede Zeile ist JSON, damit Logs auf dem Hub maschinell auswertbar bleiben. Die
Korrelations-ID wird pro Request gesetzt und in jede Logzeile übernommen, sodass
sich eine Automationsentscheidung bis zum auslösenden Request zurückverfolgen
lässt (Spec §2, Explainable Automation).
"""

from __future__ import annotations

import logging
import re
import sys
from contextvars import ContextVar
from typing import Any

from pythonjsonlogger.json import JsonFormatter

_correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)

RESERVED_LOG_FIELDS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "message",
        "module",
        "msecs",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
    }
)
"""Feldnamen, die `logging` selbst belegt.

Ein `extra` mit einem dieser Namen lässt `logger.info()` mit `KeyError` scheitern —
und zwar erst zur Laufzeit, an der Stelle, an der geloggt wird. Wer ein Feld
hinzufügt, prüft es gegen diese Liste; `safe_extra()` nimmt das ab.
"""

REDACTED = "***"
SENSITIVE_KEYS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "token",
        "api_key",
        "apikey",
        "authorization",
        "credential",
    }
)
"""Bestandteile von Schlüsselnamen, deren Werte nie im Log erscheinen (Spec §58).

**Als Teilzeichenkette geprüft, nicht auf Gleichheit.** Vorher war es exakt, und damit
gingen `node_token`, `mqtt_password` und `access_token` unredigiert durch — Namen, die
genau so entstehen, wenn jemand ein Feld benennt. Ein generisches `key` steht
absichtlich **nicht** in der Liste: es käme in `zone_key`, `external_key` und
`grow_key` vor und würde harmlose Werte unlesbar machen, was die Fehlersuche
behindert, ohne etwas zu schützen.
"""

_URL_WITH_PATH = re.compile(
    r"(?P<scheme>[a-z][a-z0-9+.-]*)://(?:[^/@\s]*@)?(?P<host>[^/\s?#]+)(?P<rest>[/?#]\S*)"
)
"""Eine URL mit Pfad, Abfrage oder Fragment — siehe `redact_text`."""


def is_sensitive(name: str) -> bool:
    return any(part in name.lower() for part in SENSITIVE_KEYS)


def redact_text(text: str) -> str:
    """Entfernt Geheimnisse aus freiem Text, insbesondere aus Fehlermeldungen.

    **Der konkrete Anlass:** `httpx.HTTPStatusError` trägt die volle URL im Text. Bei
    einem Slack- oder Discord-Webhook **ist der Pfad das Geheimnis** — wer ihn kennt,
    kann in den Kanal schreiben. Eine solche Meldung landete vorher unverändert in
    `alert.notified_channels` und damit in der Datenbank und in `GET /alerts`.

    Erhalten bleiben Schema und Host: „welcher Kanal hat nicht geklappt" ist die
    Information, die man braucht. Weg ist alles danach.
    """
    return _URL_WITH_PATH.sub(lambda match: f"{match['scheme']}://{match['host']}/{REDACTED}", text)


def set_correlation_id(value: str | None) -> None:
    _correlation_id.set(value)


def get_correlation_id() -> str | None:
    return _correlation_id.get()


def redact(data: dict[str, Any]) -> dict[str, Any]:
    """Ersetzt Werte zu sensiblen Schlüsseln — rekursiv, auch in Listen.

    Listen waren vorher nicht dabei. Das ist keine Kleinigkeit: eine Geräteliste mit
    Treiberkonfigurationen ist genau die Form, in der Zugangsdaten auftauchen.
    """
    return {key: _redact_value(key, value) for key, value in data.items()}


def _redact_value(key: str, value: Any) -> Any:
    if is_sensitive(key):
        return REDACTED
    if isinstance(value, dict):
        return redact(value)
    if isinstance(value, list | tuple):
        return [_redact_value(key, item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def safe_extra(**fields: Any) -> dict[str, Any]:
    """Bereitet Felder für `extra=` vor.

    Namen, die `logging` selbst belegt, werden mit `ctx_` versehen statt einen
    `KeyError` auszulösen. Sensible Werte werden ersetzt.
    """
    prepared = {
        (f"ctx_{key}" if key in RESERVED_LOG_FIELDS else key): value
        for key, value in fields.items()
    }
    return redact(prepared)


class _SafeLogger(logging.Logger):
    """Ein Logger, dem ein reservierter Feldname in `extra` nichts anhaben kann.

    **Der Riegel liegt hier, weil er zweimal gefehlt hat.**

    `logging.makeRecord` wirft `KeyError: Attempt to overwrite 'message' in LogRecord`, wenn
    `extra` einen Namen benutzt, den `logging` selbst belegt. Das ist kein Formatierungsfehler,
    sondern eine **Ausnahme an der Logzeile** — und sie trifft immer genau die Stelle, an der
    gerade etwas Bemerkenswertes passiert:

    * im Fehlerbehandler von `api/main.py` (WP-023a): aus jedem sauberen 409 wurde ein 500
      ohne Text, weil `exc.to_dict()` einen Schlüssel `message` hat;
    * im lokalen Alarmkanal (`alerts/channels.py`, seit WP-014): **jede** Alarmzustellung
      scheiterte still, und `notified_channels` merkte sich „failed: KeyError" — sichtbar,
      aber nur für den, der hinsieht.

    `safe_extra()` gab es zu dem Zeitpunkt bereits. Es hat nichts genützt, weil man daran
    denken muss. Ein Riegel, an den man denken muss, ist keiner — deshalb steht er jetzt in
    `makeRecord` und gilt für jeden Aufrufer, auch für den, der morgen dazukommt.

    Umbenannt wird nach derselben Regel wie in `safe_extra`: `message` wird zu `ctx_message`.
    Nichts geht verloren, und die Logzeile bleibt lesbar.
    """

    def makeRecord(  # noqa: N802 — die Signatur und der Name kommen von `logging`
        self,
        name: str,
        level: int,
        fn: str,
        lno: int,
        msg: object,
        args: Any,
        exc_info: Any,
        func: str | None = None,
        extra: Any = None,
        sinfo: str | None = None,
    ) -> logging.LogRecord:
        if extra:
            extra = {
                (f"ctx_{key}" if key in RESERVED_LOG_FIELDS else key): value
                for key, value in extra.items()
            }
        return super().makeRecord(name, level, fn, lno, msg, args, exc_info, func, extra, sinfo)


logging.setLoggerClass(_SafeLogger)
"""**Beim Import gesetzt, nicht in `configure_logging`.**

`setLoggerClass` wirkt nur auf Logger, die **danach** entstehen. Fast jedes Modul dieses
Projekts ruft `get_logger(__name__)` beim Import auf — also muss der Riegel liegen, sobald
dieses Modul geladen ist, und nicht erst, wenn die Anwendung startet. Ein Test hält das fest.
"""


class _CorrelationFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = get_correlation_id()
        return True


class _Formatter(JsonFormatter):
    def add_fields(
        self,
        log_record: dict[str, Any],
        record: logging.LogRecord,
        message_dict: dict[str, Any],
    ) -> None:
        super().add_fields(log_record, record, message_dict)
        # `levelname`/`name` in sprechende Feldnamen umbenennen.
        log_record["level"] = record.levelname
        log_record["logger"] = record.name
        log_record.pop("levelname", None)
        log_record.pop("name", None)
        # Rekursiv und in Teilzeichenketten. Vorher wurde nur die oberste Ebene und nur
        # ein exakter Name geprüft — ein `extra={"config": {"token": "..."}}` ging
        # unredigiert durch, und genau so wird eine Treiberkonfiguration geloggt.
        #
        # Hier und nicht in `safe_extra()`: das ist die **einzige** Stelle, durch die
        # jede Logzeile geht. `safe_extra` wird zweimal benutzt, `extra=` hundertmal —
        # eine Schutzmassnahme, an die man sich erinnern muss, ist keine.
        for key, value in tuple(log_record.items()):
            log_record[key] = _redact_value(key, value)


def configure_logging(level: str = "INFO", fmt: str = "json") -> None:
    """Richtet das Root-Logging ein. Idempotent."""
    root = logging.getLogger()
    for handler in tuple(root.handlers):
        root.removeHandler(handler)

    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(_CorrelationFilter())
    if fmt == "json":
        handler.setFormatter(
            _Formatter("%(asctime)s %(levelname)s %(name)s %(message)s %(correlation_id)s")
        )
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-8s %(name)s: %(message)s"))

    root.addHandler(handler)
    root.setLevel(level)
    # uvicorn bringt eigene Handler mit; auf das Root-Logging umleiten.
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        uv = logging.getLogger(name)
        uv.handlers.clear()
        uv.propagate = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
