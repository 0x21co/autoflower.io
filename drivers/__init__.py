"""Geraetetreiber.

**Der einzige Ort im Projekt, an dem geraetespezifischer Code stehen darf** (ADR-0003).
Automation, Analytics und AI kennen ausschliesslich `devices.driver.DeviceDriver` und
`devices.schemas.DeviceCapabilities`.

Ein Treibermodul stellt eine `PLUGIN`-Instanz von `devices.registry.DriverPlugin`
bereit; die Registry findet es beim Start von selbst. Fremde Treiber koennen sich
alternativ ueber den Entry-Point `motherplant.drivers` anmelden (Spec §60).

Vorgesehen nach Spec §9: MQTT, ESPHome, Shelly, Tasmota, Modbus, PWM, 0-10 V, Relais,
herstellerspezifisch. Umgesetzt bisher: `simulation` (hier), `mqtt` folgt mit WP-007.
"""
