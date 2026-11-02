# ADR-0003 — Geräte ausschliesslich über Treiber

**Datum:** 2026-08-26 · **Status:** akzeptiert · **Spec:** §8, §9, §10

## Kontext
Das System darf nicht von einem Hersteller abhängen. Zu unterstützen sind u. a.
ESP32, MQTT, ESPHome, Modbus, Zigbee, Z-Wave, Shelly, Tasmota, 0–10 V, PWM, Relais.

## Entscheidung
Jedes Gerät wird über ein `DeviceDriver`-Protokoll angesprochen
(`connect`, `getState`, `setState`, `getCapabilities`, `healthCheck`).
Fähigkeiten werden über ein `DeviceCapabilities`-Objekt deklariert, nicht über
Typprüfungen im Code. **Gerätespezifischer Code lebt ausschliesslich in `drivers/`.**
Treiber sind als Plugins ergänzbar, ohne den Kern zu ändern.

## Konsequenzen
Automationslogik kennt nur Capabilities und Limits. Ein neuer Hersteller ist ein
neuer Treiber, keine Änderung an Rule Engine, Safety oder AI. Der Preis ist eine
Indirektionsschicht und die Disziplin, Capabilities ehrlich zu deklarieren.
