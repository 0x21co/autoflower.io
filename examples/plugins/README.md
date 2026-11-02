# Beispiel-Plugins (Spec §60)

§60 verlangt, dass eine Community Erweiterungen schreiben kann. Hier steht **je umgesetztem
Plugin-Typ** ein vollständiges Beispiel — kein Ausschnitt, sondern etwas, das sich
installieren und in `GET /api/v1/plugins` wiederfinden lässt.

| Typ | Beispiel | Vertrag |
|-----|----------|---------|
| Device Driver | [`motherplant-example-relay`](motherplant-example-relay/) | `devices.driver.DeviceDriver` |
| Camera Driver | `drivers/camera_simulation.py` (mitgeliefert) | `media.camera.CameraDriver` |
| Notification Provider | `drivers/notifier_webhook.py` (mitgeliefert) | `alerts.channels.Channel` |
| Sensor-Typen | siehe unten — ein Plugin bringt **Zeilen** mit, keinen Code | `sensors.registry.SensorTypeSpec` |

**Von den sechs Typen in §60 gibt es vier.** Das ist keine Lücke, sondern die Reihenfolge: ein
Plugin-Typ braucht erst einen Vertrag, gegen den er sich schreiben lässt. Welche Typen geplant
sind und woran sie hängen, sagt `GET /api/v1/plugins` unter `planned`.

## Sensor-Typen: ein Plugin bringt Zeilen mit

§7 verlangt, dass neue Sensor-Typen dazukommen können. Sie sind Daten und kein Enum, also
liefert ein Plugin eine **Beschreibung**, keine Klasse:

```python
from sensors.registry import SensorTypePlugin, SensorTypeSpec

SENSOR_TYPES = SensorTypePlugin(
    key="mein-paket",
    types=(
        SensorTypeSpec(
            id="bodenleitfaehigkeit",
            name="Bodenleitfähigkeit",
            unit="ms_cm",
            category="substrate",
            min_value=0.0,
            max_value=10.0,
        ),
    ),
)
```

Entry-Point-Gruppe: `motherplant.sensor_types`.

**Ein Plugin schlägt vor, es setzt nicht durch.** Beim Start wird angelegt, was **fehlt**;
was schon in der Datenbank steht, bleibt unberührt — auch wenn das Plugin inzwischen andere
Werte nennt. Wer die Grenzen eines Typs an seinen Sensor angepasst hat, behält die Anpassung.
Bietet ein zweites Plugin denselben Typ an, bekommt es ihn nicht, und der Konflikt steht im
Log und in `GET /api/v1/plugins`: wenn seine Einheit eine andere ist, misst es ab sofort in
einer fremden, und das darf nicht still passieren.

Für Kameras ist der mitgelieferte Treiber `drivers/camera_simulation.py` das Beispiel: er
ist vollständig, kommentiert und wird in der Testreihe benutzt. Ein zweites, schlechteres
Beispiel daneben zu legen hätte niemandem geholfen.

## Zwei Wege, ein Plugin anzumelden

**Mitgeliefert:** eine Datei in `drivers/` mit einem Modul-Attribut — `PLUGIN` (Gerät),
`CAMERA` (Kamera), `NOTIFIER` (Zustellkanal) oder `SENSOR_TYPES`. So funktionieren die
eingebauten Treiber. Ein Modul, das sich unter einem **anderen** dieser Namen anmeldet, ist
für die übrigen Register kein Fehler — sie liegen alle im selben Verzeichnis (ADR-0003).

**Als eigenes Paket:** ein Entry-Point in der Gruppe `motherplant.drivers`,
`motherplant.cameras`, `motherplant.notifiers` bzw. `motherplant.sensor_types`. So kommt eine Erweiterung dazu, **ohne den Kern zu ändern** — das ist
die Anforderung aus §60, und das Beispiel hier zeigt genau diesen Weg.

## Ausprobieren

```bash
# Das Verzeichnis ist im Container **read-only** gemountet, und ein Install schreibt
# Metadaten in den Quellbaum. Also erst kopieren:
docker compose -f docker/docker-compose.yml exec backend \
  bash -c 'cp -r /examples/plugins/motherplant-example-relay /tmp/relay && pip install /tmp/relay'
docker compose -f docker/docker-compose.yml restart backend
curl http://localhost:8000/api/v1/plugins
```

Danach lässt sich ein Gerät damit anlegen und schalten:

```bash
curl -X POST http://localhost:8000/api/v1/devices -H 'Content-Type: application/json' \
  -d '{"id":"relay-test","name":"Beispiel-Relais","type":"pump",
       "driver_type":"example-relay","driver_config":{"rated_power_w":45}}'

curl -X POST http://localhost:8000/api/v1/devices/relay-test/actuate \
  -H 'Content-Type: application/json' -d '{"output":40,"reason":"Probe"}'
# → applied 0 %: ein Relais kennt kein "halb", und unter 50 % rundet BaseDriver ab.
```

Der Treiber muss danach unter `Gerätetreiber → loaded` mit dem Schlüssel `example-relay`
stehen. Erscheint er unter `errors`, steht dort **warum** — ein nicht geladenes Plugin sieht
sonst aus wie ein Plugin, das nichts tut.
