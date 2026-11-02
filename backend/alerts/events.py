"""Events der Alert-Domäne (Spec §38).

Bis WP-016a schrieb die Alert-Engine ausschliesslich in die Datenbank. Ein Alert war
damit erst beim nächsten Abfragen sichtbar — für eine kritische Meldung („Temperatur
38 °C") ist das die falsche Reihenfolge: die Benachrichtigung soll vor dem Nachschauen
kommen, nicht danach.

Die Events tragen absichtlich **nur die Kennfelder**, nicht den ganzen Alert. Wer
Einzelheiten braucht, holt sie über `GET /alerts` — die Begründung steht in ADR-0007.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from core.events import Event


@dataclass(frozen=True, kw_only=True)
class AlertRaised(Event):
    """Ein Alert wurde neu ausgelöst.

    **Nicht** bei jedem Zyklus eines anhaltenden Zustands: ein anhaltendes Problem ist
    ein Alert (siehe `AlertEngine._raise`). Sonst wäre dieses Event nach einer Stunde
    360-mal gekommen, und jeder Abnehmer müsste selbst entprellen.
    """

    name: ClassVar[str] = "alert.raised"

    alert_id: str
    code: str
    severity: str
    subject_id: str | None = None
    message: str = ""


@dataclass(frozen=True, kw_only=True)
class AlertResolved(Event):
    """Ein Alert hat sich aufgelöst — der Zustand ist nicht mehr da.

    Getrennt von `AlertRaised`, weil eine Oberfläche darauf anders reagiert: ein
    ausgelöster Alert will Aufmerksamkeit, ein aufgelöster will verschwinden.
    """

    name: ClassVar[str] = "alert.resolved"

    alert_id: str
    code: str
    subject_id: str | None = None
