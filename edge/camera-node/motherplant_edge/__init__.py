"""AutoFlower Camera Edge Node (docs/CAMERA_EDGE_NODE.md).

Eine eigenstaendige Runtime fuer einen Raspberry Pi: sie betreibt eine lokale USB-/UVC-
Kamera, nimmt nach Zeitplan auf, puffert lokal und laedt authentifiziert in die
AutoFlower-Cloud.

**Was sie ausdruecklich nicht ist** (§3, §7.2): kein vollstaendiger AutoFlower-Server,
kein Local Hub, keine ESP32-Emulation. Kein Backend, keine Datenbank, kein Frontend,
keine Grow-Logik, keine Automation, keine AI, kein MQTT-Broker, keine Sensorik, keine
GPIO-Aktorik.

    USB-Kamera
        |
        v
    Raspberry Pi  --HTTPS + Node-Token-->  AutoFlower Cloud
    (dieses Paket)

| Modul | Aufgabe |
|-------|---------|
| `config` | die YAML unter `/etc`, und der Token aus seiner eigenen Datei (§17, §24) |
| `capture` | eine Aufnahme, ueber den gemeinsamen Kern `motherplant_camera` (§26) |
| `scheduler` | wann aufgenommen wird — reboot-fest (§10) |
| `spool` | die persistente Warteschlange (§11) |
| `uploader` | Upload, Fehlereinordnung und Zurueckweichen (§14, §21) |
| `health` | der Zustand fuer den Heartbeat (§22) |
| `main` | die Schleife und der Aufruf (§7) |
"""

__version__ = "0.1.0"
