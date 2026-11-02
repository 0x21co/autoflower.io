"""Beispiel-Geraetetreiber als eigenes Paket (Spec §60).

Zeigt den Weg, der §60 ausmacht: **eine Erweiterung ohne Aenderung am Kern.** Der Treiber
meldet sich ueber den Entry-Point `motherplant.drivers` an (siehe `pyproject.toml`);
AutoFlower findet ihn beim Start und stellt ihn in `GET /api/v1/plugins` und
`GET /api/v1/devices/drivers` aus.

Fachlich ist er ein Relais: an oder aus, nicht dimmbar, mit Nennleistung fuer die
Energierechnung (§39). Genau so klein, dass der Mechanismus sichtbar bleibt.

**Drei Dinge, die ein echter Treiber genauso machen muss:**

1. `set_state` gibt den **tatsaechlich erreichten** Zustand zurueck, nicht den gewuenschten.
   Ein Relais, das 40 % bekommt, meldet 0 % oder 100 % — nie 40 %. Der Aufrufer speichert
   den Rueckgabewert (ADR-0003), und eine Luege hier macht jede Anzeige falsch.
2. **Niemals selbst schalten.** Ein Treiber wird ausschliesslich vom Actuation Gateway
   aufgerufen (ADR-0004); jede Wirkung auf die Anlage geht durch die Safety Policy.
3. `health_check` muss ohne Nebenwirkung antworten — er laeuft zyklisch.
4. Ueberschrieben wird `_apply`, **nicht** `set_state`: `BaseDriver.set_state` begrenzt
   vorher auf die eigenen Capabilities, damit das kein Treiber vergessen kann.
"""

from __future__ import annotations

from typing import Any

from devices.driver import BaseDriver
from devices.registry import DriverPlugin
from devices.schemas import ControlMode, DeviceCapabilities, DeviceHealth, DeviceState, HealthStatus

DRIVER_TYPE = "example-relay"


class ExampleRelayDriver(BaseDriver):
    """Ein Relais.

    Konfiguration (`driver_config`):

    | Feld | Bedeutung |
    |------|-----------|
    | `rated_power_w` | Nennleistung; daraus schaetzt der Hub die Energie (§39) |

    **Zu ueberschreiben sind `capabilities`, `get_state` und `_apply`** — nicht
    `set_state`. `BaseDriver.set_state` begrenzt vorher auf die eigenen Capabilities, damit
    das kein Treiber vergessen kann, und ruft dann `_apply`. Wer `set_state` ersetzt,
    umgeht diese Begrenzung; wer `_apply` schreibt, bekommt sie geschenkt.
    """

    driver_type = DRIVER_TYPE

    def __init__(self, device_id: str, config: dict[str, Any], clock: Any, **extra: object) -> None:
        super().__init__(device_id, config, clock, **extra)
        self._on = False

    def capabilities(self) -> DeviceCapabilities:
        """Was das Geraet kann.

        **Synchron und ohne Netzzugriff:** die Automationslogik fragt das oft, und ein
        Treiber, der hier zu viel verspricht, bricht die Regelung (siehe
        `devices/schemas.py`). Ein Relais ist nicht dimmbar und misst nichts.
        """
        return DeviceCapabilities(
            power=True,
            dimming=False,
            min_output=0.0,
            max_output=100.0,
            power_measurement=False,
            control_modes=(ControlMode.ON_OFF,),
        )

    async def get_state(self) -> DeviceState:
        return self._state_now()

    async def _apply(self, state: DeviceState) -> DeviceState:
        """Setzt den Zustand und liefert den **tatsaechlich erreichten** zurueck.

        Nicht den gewuenschten: der Aufrufer speichert den Rueckgabewert (ADR-0003), und
        eine Luege hier macht jede Anzeige falsch. `BaseDriver` hat den Ausgang vorher
        schon auf 0 oder 100 gerundet, weil ein Relais kein „halb" kennt.
        """
        self._on = state.power and state.output > 0.0
        return self._state_now()

    def _state_now(self) -> DeviceState:
        rated = self._config.get("rated_power_w")
        power_w = float(rated) if self._on and rated is not None else 0.0
        return DeviceState(power=self._on, output=100.0 if self._on else 0.0, power_w=power_w)

    async def health_check(self) -> DeviceHealth:
        """Antwortet ohne Nebenwirkung — der Aufruf laeuft zyklisch.

        `BaseDriver` hat eine brauchbare Standardpruefung (Zustand lesen, Dauer messen);
        ein echter Treiber sollte sie meist behalten. Hier steht sie, um zu zeigen, wo sie
        haengt.
        """
        return DeviceHealth(status=HealthStatus.OK, detail="Beispieltreiber, immer erreichbar")


PLUGIN = DriverPlugin(
    driver_type=DRIVER_TYPE,
    factory=ExampleRelayDriver,
    version="0.1.0",
    description="Beispiel: Relais als eigenes Paket (Spec §60)",
    config_schema={
        "rated_power_w": {"type": "number", "required": False, "unit": "watt"},
    },
)
