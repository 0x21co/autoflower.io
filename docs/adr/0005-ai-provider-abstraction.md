# ADR-0005 — AI-Provider-Abstraktion

**Datum:** 2026-08-26 · **Status:** akzeptiert, konkrete Umsetzung entfernt (WP-501,
2026-09-27) · **Spec:** §61, §62, §2

> **Nachtrag WP-501 (2026-09-27):** Der Grow Coach — die einzige Umsetzung dieses
> Provider-Protokolls — ist auf ausdrücklichen Benutzerauftrag vollständig entfernt worden,
> inklusive der gesamten Anbieterschicht (`ai.provider.AIProvider`, `ai/providers/`): kein
> anderes Feature rief ein Sprachmodell auf. Diese Entscheidung bleibt als
> Architekturvorgabe für eine künftige KI-Fläche gültig, beschreibt aber aktuell keinen
> laufenden Code mehr.

## Kontext
"Local First" verlangt, dass die Kernfunktion ohne Internet läuft. Gleichzeitig sind
grosse Sprachmodelle nur in der Cloud verfügbar. §61 fordert ausdrücklich
Anbieterunabhängigkeit.

## Entscheidung
Ein `AIProvider`-Protokoll mit `analyze()`, `recommend()`, `explain()`, `summarize()`.
Implementierungen: Ollama (lokal, Referenz), Anthropic, OpenAI, Gemini, Custom.
Auswahl per Konfiguration, mehrere Provider parallel registrierbar (z. B. lokal für
Klassifikation, Cloud für Assistant).

**Ohne konfigurierten Provider bleibt das System voll funktionsfähig** — Monitoring,
Rule Engine, PID, Safety, Alerts und Charts hängen nicht an AI. Fehlt der Provider,
entfallen nur Insights, Recommendations und Assistant.

## Konsequenzen
Kein Provider-SDK darf ausserhalb von `backend/ai/providers/` importiert werden.
Prompt-Templates liegen versioniert im Repo, damit Antwortverhalten reproduzierbar
bleibt. Preis: das gemeinsame Interface ist der kleinste gemeinsame Nenner —
Anbieterspezifisches (z. B. Tool-Calling-Details) wird im Adapter gekapselt.
