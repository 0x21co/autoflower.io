"""Das eine AC-Infinity-Konto der Anlage (WP-332).

**Ein Konto für das ganze System, nicht eines je Gerät.** Anders als bei jedem
bisherigen Treiber (`Device.driver_config`, je Gerät eigene Einstellungen) meldet sich
AC Infinity mit einem einzigen App-Konto an, das dann alle Controller des Kontos sieht
— genau das hat der Benutzer für „eine zentrale Vergabe von Zugangsdaten" verlangt statt
E-Mail/Passwort in jedem einzelnen `Device.driver_config` zu wiederholen.

**Warum eine eigene Tabelle statt eines Eintrags in `driver_config`:** es gibt zum
Zeitpunkt der Anmeldung noch gar kein `Device` — die Geräteliste der Cloud (`GET
/api/v1/ac-infinity/devices`) dient gerade dazu, überhaupt erst zu zeigen, welche
Controller es zum Einrichten gibt (WP-333/334). Das Konto muss also unabhängig von
jedem einzelnen Gerät existieren können.

**Das Passwort steht im Klartext in der Datenbank, nicht gehasht.** Anders als ein
Login-Passwort für diese Anlage selbst (das nur verglichen werden muss) braucht dieser
Baustein das Passwort im Klartext zurück, um sich bei AC Infinity anzumelden — derselbe
Grund, aus dem `NotificationChannel.config` (`alerts/models.py`) Geheimnisse
unverschlüsselt hält. Genau wie dort werden sie nie über die API ausgegeben (§58) —
`api/v1/ac_infinity.py` liefert nur, *ob* ein Konto eingerichtet ist und welche E-Mail
hinterlegt ist, nie das Passwort.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base
from core.models import HasMetadata, Timestamped, UUIDPrimaryKey


class ACInfinityAccount(Base, UUIDPrimaryKey, Timestamped, HasMetadata):
    """Es gibt höchstens eine Zeile — kein Fremdschlüssel, keine Auswahl in der
    Oberfläche. `api/v1/ac_infinity.py` behandelt „die erste (einzige) Zeile" als *das*
    Konto und legt sie bei Bedarf an; eine zweite Zeile anzulegen wäre ein Fehler in der
    aufrufenden Stelle, kein Zustand, den das Schema selbst verhindert (dieselbe
    Zurückhaltung wie an anderen Stellen dieser Codebasis: die Datenbank erzwingt keine
    Regel, die nur eine einzige API-Route je berührt)."""

    __tablename__ = "ac_infinity_account"

    email: Mapped[str] = mapped_column(String(255), nullable=False)
    password: Mapped[str] = mapped_column(String(255), nullable=False)
    """Klartext — siehe Moduldocstring. Wird nie über die API ausgegeben."""

    token: Mapped[str | None] = mapped_column(String(128), default=None)
    """Der zuletzt erhaltene Anmelde-Token (`appId`, siehe `drivers/ac_infinity_client
    .py`) — gecacht, damit nicht jede Anfrage neu anmeldet. Wird ungültig, wenn AC
    Infinity ihn abweist; dann meldet die aufrufende Stelle sich erneut an und
    schreibt den neuen Token hierhin zurück."""

    token_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    """Wann die Zugangsdaten zuletzt erfolgreich gegen die Cloud geprüft wurden — beim
    Einrichten (PUT) und danach jedes Mal, wenn `list_devices()` erfolgreich lief."""

    last_error: Mapped[str | None] = mapped_column(String(500), default=None)
    """Der Grund des letzten Fehlschlags, verständlich für einen Menschen (aus
    `ACInfinityError`) — dieselbe Idee wie `NotificationChannel.last_error`: ein
    Fehlschlag, den niemand sieht, sieht aus wie „läuft"."""
