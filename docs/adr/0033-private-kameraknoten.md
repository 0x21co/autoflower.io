# ADR-0033 — Private Videogeräteknoten im Produktionscontainer

**Datum:** 2026-09-12 · **Status:** akzeptiert · **WP:** 092 · **Spec:** §26, §49

## Ursache

WP-275 gibt dem Python-Interpreter bereits CAP_MKNOD. Das ersetzt jedoch keine
Schreibrechte auf `/dev`: UID 10001 kann dort weiterhin keine Knoten erzeugen.
Die USB-Kennung wird korrekt erkannt, aber die Aufnahme meldete „nicht gefunden“.

## Entscheidung

Das Produktionsimage legt `/run/motherplant-camera` mit Eigentümer UID 10001 und
Modus 0700 an und setzt `MOTHERPLANT_CAMERA_DEVICE_ROOT` auf diesen Pfad. Der gemeinsame
Kamerakern verwendet ihn für die Gerätedateien. Auf Edge Nodes und im Entwicklungsimage
bleibt `/dev` die Vorgabe. Die Kameraidentität und API-Konfiguration ändern sich nicht.

Die vorhandene CAP_MKNOD und Geräte-Cgroup bleiben bestehen. Weder läuft der Server
als root noch wird Host-`/dev` eingebunden oder ein zusätzlicher Gerätetyp freigegeben.
Der private Ordner liegt in der Container-Schreibschicht, nicht im Image-Quellcode-Mount.
Nach Neuerstellung erzeugt die erste Suche die Knoten erneut; jede Verbindung liest
sysfs frisch und findet dadurch auch später angesteckte Kameras.

Fehlender Zugriff auf eine erkannte Kamera ist ein eigener Treiberfehler und wird
nicht als abgezogenes Kabel ausgegeben. Ohne Kamera bleibt die Erkennung leer;
der Simulationsbetrieb benötigt keine Gerätedateien.

## Grenzen

Die bereits bestehende Capability auf dem Python-Interpreter bleibt eine breitere
Berechtigung als ein enges natives Hilfsprogramm. Dieses WP erweitert sie nicht.
Serielle ESP32-Gerätedateien sind ein separater Pfad und werden hier nicht geändert.
