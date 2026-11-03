# Offene Fragen

Beantwortete Fragen wandern nach unten unter "Geklärt", mit Datum.

## Offen

### F-004 — Konkrete Zielhardware
Referenz ist Raspberry Pi 4/5 (§5). Offen: welche Sensoren, Aktoren und ESP32-Nodes
real vorhanden sind (Modelle, Kanäle, 0–10 V oder PWM). Bis dahin gilt der
Simulationsmodus als primäre Testumgebung. *Betrifft:* WP-027.

**Neu dazugekommen:** zwei Zahlen sind auf der Zielhardware nachzurechnen. Die Rundenzahl des
Passwort-Hashes (ADR-0013: 57 ms im Container, geschätzt 0,3–0,5 s auf einem Pi — tragbar,
3 s wären es nicht) und die Konstanten der Prognose (`DAMPING`, `TREND_GAIN` in
`ai/forecast.py`), die aus Simulationsdaten stammen. Für die zweite gibt es den Backtest;
`forecast_metric` in der Datenbank ist genau dafür da.

### F-008 — Braucht jede Kundeninstanz für MCP ein eigenes Zertifikat?
*Eingetragen 2026-11-03.* MCP und OAuth (ADR-0037, ADR-0038) laufen auf **demselben Hostnamen** wie die
Oberfläche der Instanz (`https://<name>/mcp`); ChatGPT und der Connector-Dialog verlangen öffentliches HTTPS mit
gültigem Zertifikat. Erste Einschätzung, **noch nicht geprüft**: es braucht kein zusätzliches Zertifikat, weil jede
Instanz ihren Hostnamen ohnehin mit eigenem ACME-Zertifikat bedient (`docs/CLOUD.md`, Abschnitt „Zertifikate":
Wildcard per DNS-01 oder eines je Instanz ist dort als offene Wahl vermerkt). Zu klären: (1) gilt das auch für
Instanzen **ohne** öffentlichen Namen (Form A im Heimnetz mit eigener CA, ADR-0017 — ChatGPT und der
Connector-Dialog vertrauen einer eigenen CA nicht), (2) Wildcard oder je Instanz, jetzt wo MCP die Erreichbarkeit
von außen zur Pflicht macht, (3) ob die Instanzen hinter dem zentralen Proxy ihre `/mcp`- und `/oauth/…`-Pfade
bekommen (Vorlagen sind angepasst, auf einer Kundenmaschine noch nicht erprobt). *Betrifft:* ADR-0037, ADR-0038,
`docs/CLOUD.md`.

## Geklärt

### F-002 — Lizenz — *geklärt 2026-11-02*
**AGPL-3.0** (`LICENSE`, `AGPL-3.0-only` in `frontend/package.json`). Beim Veröffentlichen
bleibt zu beachten: Das Free/Pro-Modell aus ADR-0032 ist eine reine Einstellungszeile und
schützt bei selbst gehosteten Instanzen nichts mehr.

### F-005 — Cloud-Ausbaustufe — *geklärt 2026-08-28*
**Ein Cloud-Modell darf benutzt werden; Ollama ist die Vorgabe.**

Damit ist die Haltung dieselbe wie bei Node-Tokens (ADR-0008) und der Anmeldung (ADR-0013):
die zurückhaltende Einstellung gilt, bis jemand sie ausdrücklich ändert. Für WP-034 heisst das:
`AIProvider` bleibt anbieterunabhängig (§61), der lokale Anbieter ist der Standard, ein
Cloud-Anbieter wird eingetragen — und **`GET /health` weist aus, welcher benutzt wird**. Der
gefährlichste Fall ist nicht eine Anlage, die Daten hinausgibt, sondern eine, von der man
glaubt, sie täte es nicht.

*Entblockt:* WP-034, danach WP-022 und WP-024.

### F-006 — Verschlüsselung des Backups — *geklärt 2026-08-28*
**GnuPG**, also ein externes Werkzeug, keine neue Python-Abhängigkeit.

Passt zu ADR-0013: kein kompilierter Anteil im Image, nichts Neues im Anfragepfad. `gpg` ist
in praktisch jeder Linux-Installation vorhanden oder mit einem Paket nachrüstbar, und wer den
Schlüssel verwaltet, ist der Betreiber — nicht diese Anwendung. Der Preis: ein Backup lässt
sich nur verschlüsseln, wenn `gpg` im Container liegt, und das gehört geprüft und gemeldet
statt vorausgesetzt.

*Entblockt:* WP-037c.

### F-007 — TLS-Zertifikat — *geklärt 2026-08-28*
**Selbst signiert**, mit einem Skript, das es erzeugt.

Zu bedenken ist die Folge: Browser zeigen eine Warnung, und ESP32-Nodes müssen das Zertifikat
(oder die erzeugende CA) kennen, sonst verbinden sie sich nicht mehr. Das gehört in die
Anleitung, nicht in eine Fussnote — eine Anlage, deren Nodes nach dem Einschalten von TLS
schweigen, sieht aus wie eine kaputte Anlage.

*Entblockt:* WP-038c.

### F-001 — Spezifikation war abgeschnitten — *geklärt 2026-08-26*
Die Vorlage endete zweimal mitten in §55. Die vollständige Fassung §1–§76 liegt
jetzt in `docs/SPEC.md`. Neu hinzugekommen und in den Plan eingearbeitet:
Recommendation-Status-Modell (§55), Audit Log (§56), Rollen (§57), Security (§58),
Updates/OTA (§59), Plugin-System (§60), AI-Provider-Abstraktion (§61/§62),
Home Assistant (§63), Export (§64), Backup (§65), Versions-Roadmap 0.1–1.0
(§66–§70), Anforderungen an die Coding-AI (§74), Definition of Done 1.0 (§75).

### F-003 — LLM-Provider — *geklärt 2026-08-26*
§61 verlangt ausdrücklich Anbieterunabhängigkeit über ein `AIProvider`-Interface,
§62 nennt lokale Modelle für Zusammenfassungen, Anomalieklassifikation und
Forecasting. Siehe ADR-0005 und WP-034. Ollama ist die lokale Referenz; Cloud-Provider
sind optional.
