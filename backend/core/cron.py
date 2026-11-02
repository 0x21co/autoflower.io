"""Ein Zeitplan im Cron-Format (fünf Felder), ohne Abhängigkeit (WP-463a).

**Warum Cron.** Der Benutzer wollte den Backup-Zeitplan „quasi wie einen Crontab
editierbar". Das Format kennt jeder, der schon einmal einen Zeitplan gebaut hat, und es
passt in **eine** Textzeile — also in `app_setting` (skalare Werte, `core/settings_store.py`).

Unterstützt: `*`, Zahlen, Listen (`1,15`), Bereiche (`1-5`), Schritte (`*/6`, `0-30/10`)
in den Feldern `Minute Stunde Tag-im-Monat Monat Wochentag`. Wochentag `0` und `7` sind
Sonntag. Sind Tag-im-Monat **und** Wochentag eingeschränkt, gilt — wie bei Vixie-Cron —
„eines von beiden". Namen (`mon`, `jan`) und Sonderzeichen (`L`, `#`) gibt es nicht: was
der Betreiber nicht lesen kann, soll er auch nicht tippen müssen.

**Gerechnet wird in der Ortszeit der Anlage** (`Settings.timezone`), nicht in UTC —
„täglich um 3 Uhr" heisst 3 Uhr im Zelt.

Der Zeitplan fragt nie „wann läuft es als Nächstes", sondern „**welcher Termin war der
letzte**" (`previous_slot`). Der Zustand kommt so aus dem Dateisystem (neuestes Backup
älter als der letzte Termin → fällig) und übersteht einen Neustart, ohne dass ein
verpasster Termin vergessen wird — dieselbe Zusage wie in `core/backup_scheduler.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo

FIELD_RANGES: tuple[tuple[int, int], ...] = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
FIELD_NAMES = ("Minute", "Stunde", "Tag im Monat", "Monat", "Wochentag")

SEARCH_DAYS = 400
"""Wie weit `previous_slot` zurückschaut. Mehr als ein Jahr, damit auch `0 3 29 2 *`
(nur am Schalttag) einen Termin findet."""


class CronError(ValueError):
    """Der Ausdruck ist kein gültiger Zeitplan. Die Meldung ist für den Betreiber gedacht."""


def _field(text: str, low: int, high: int, name: str) -> frozenset[int]:
    values: set[int] = set()
    for part in text.split(","):
        if not part:
            raise CronError(f"{name}: leerer Eintrag in „{text}“.")
        step = 1
        base = part
        if "/" in part:
            base, _, step_text = part.partition("/")
            if not step_text.isdigit() or int(step_text) < 1:
                raise CronError(f"{name}: Schritt „{step_text}“ ist keine positive Zahl.")
            step = int(step_text)
        if base == "*":
            start, end = low, high
        elif "-" in base:
            first, _, last = base.partition("-")
            if not (first.isdigit() and last.isdigit()):
                raise CronError(f"{name}: „{base}“ ist kein Bereich.")
            start, end = int(first), int(last)
        elif base.isdigit():
            start = int(base)
            end = high if "/" in part else start
        else:
            raise CronError(f"{name}: „{base}“ wird nicht verstanden.")
        if start < low or end > high or start > end:
            raise CronError(f"{name}: {base} liegt ausserhalb von {low}–{high}.")
        values.update(range(start, end + 1, step))
    return frozenset(values)


@dataclass(frozen=True, slots=True)
class Cron:
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    """0 = Sonntag … 6 = Samstag (7 ist beim Lesen auf 0 abgebildet)."""
    days_restricted: bool
    weekdays_restricted: bool
    source: str

    def day_matches(self, day: date) -> bool:
        if day.month not in self.months:
            return False
        in_month = day.day in self.days
        in_week = (day.isoweekday() % 7) in self.weekdays
        if self.days_restricted and self.weekdays_restricted:
            return in_month or in_week
        return in_month and in_week


def parse(expression: str) -> Cron:
    """Liest einen Ausdruck. Wirft `CronError` mit einer Meldung für den Betreiber."""
    parts = expression.split()
    if len(parts) != 5:
        raise CronError(
            f"Ein Zeitplan hat fünf Felder (Minute Stunde Tag Monat Wochentag), "
            f"„{expression.strip()}“ hat {len(parts)}."
        )
    fields = [
        _field(text, low, high, name)
        for text, (low, high), name in zip(parts, FIELD_RANGES, FIELD_NAMES, strict=True)
    ]
    weekdays = frozenset(value % 7 for value in fields[4])
    return Cron(
        minutes=fields[0],
        hours=fields[1],
        days=fields[2],
        months=fields[3],
        weekdays=weekdays,
        days_restricted=not parts[2].startswith("*"),
        weekdays_restricted=not parts[4].startswith("*"),
        source=" ".join(parts),
    )


def previous_slot(cron: Cron, now: datetime, zone: tzinfo) -> datetime | None:
    """Der letzte Termin **bis einschliesslich** `now` (in `zone` gerechnet), oder `None`."""
    local = now.astimezone(zone)
    hours = sorted(cron.hours, reverse=True)
    minutes = sorted(cron.minutes, reverse=True)
    for offset in range(SEARCH_DAYS):
        day = local.date() - timedelta(days=offset)
        if not cron.day_matches(day):
            continue
        for hour in hours:
            for minute in minutes:
                slot = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone)
                if slot <= local:
                    return slot
    return None


def next_slot(cron: Cron, now: datetime, zone: tzinfo) -> datetime | None:
    """Der nächste Termin **nach** `now` — nur für die Anzeige („nächster Lauf")."""
    local = now.astimezone(zone)
    hours = sorted(cron.hours)
    minutes = sorted(cron.minutes)
    for offset in range(SEARCH_DAYS):
        day = local.date() + timedelta(days=offset)
        if not cron.day_matches(day):
            continue
        for hour in hours:
            for minute in minutes:
                slot = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone)
                if slot > local:
                    return slot
    return None
