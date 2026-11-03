# ADR-0038 — Zusammenarbeit mit KI-Agenten: Aufgaben-Werkzeuge, Playbooks, Vorschläge, OAuth

**Datum:** 2026-11-03 · **Status:** akzeptiert (Entscheidungen vom Benutzer am 2026-11-03) ·
**ADR:** 0037 (MCP-Server je Instanz), 0004 (Safety Gateway) · **WP:** 558–564 ·
**Konzept:** [`../AGENTEN_KONZEPT.md`](../AGENTEN_KONZEPT.md)

## Kontext

ADR-0037 hat einem Agenten den Zugang gegeben: vier allgemeine Werkzeuge über der REST-API
(`api_search`, `api_describe`, `api_read`, `api_write`). Das genügt, um *alles* zu erreichen, aber
nicht, um **gut zusammenzuarbeiten**: der Agent muss für einen Status zehn Aufrufe verketten, kennt
die Regeln dieser Anlage nicht (Zielwerte nie erfinden, Sicherheitsgrenzen gehören dem Menschen) und
kann eine Einrichtung nicht vollständig abschließen, weil er Sicherheitsgrenzen und Autonomie-Level
nicht setzen darf.

## Entscheidung 1: Drei Schichten

1. **Aufgaben-Werkzeuge**, die der Server zusammenstellt (lesend): `grow_status`, `grow_report`,
   `grow_history`, `grow_diagnose`, `setup_checklist`. Sie rufen intern dieselben Endpunkte wie die
   Oberfläche (durch `AuthGuardMiddleware`, also mit Rolle und Sperren) und geben deren Antworten
   gebündelt zurück. **Sie rechnen keine eigene Fachlogik**; die einzige eigene Logik sind die
   Hinweise in `grow_diagnose` und `setup_checklist`, und die sind bewusst einfache, benannte Prüfungen.
2. **Playbooks**: Abläufe und Regeln als Markdown im Repo (`backend/api/mcp_playbooks/`), je
   **Deutsch und Englisch**. Ausgeliefert dreifach: als MCP-**Prompt**, als MCP-**Resource** und über das
   Werkzeug `playbook_get`. Der dritte Weg ist Pflicht, weil nach dem Stand unserer Recherche (Blog-Quellen,
   nicht OpenAI-Doku) ChatGPT von einem entfernten Server nur Werkzeuge nutzt.
3. Die allgemeinen `api_*`-Werkzeuge aus ADR-0037 bleiben als Notausgang.

Playbooks tragen **keine Zahlen**: Zielwerte kommen aus den Phasen-Templates und der Wissensbasis
(CLAUDE.md §6: Zielwerte nie hartcodieren).

## Entscheidung 2: Vorschlags-Warteschlange für Sicherheitsgrenzen und Autonomie

ADR-0037 verbietet Agenten, Sicherheitsgrenzen und den Autonomie-Level zu **ändern**. Das bleibt. Neu:
ein Agent darf eine Änderung **vorschlagen**. Der Vorschlag ist eine Zeile in `agent_proposal` (Art, Nutzlast,
Begründung, Urheber `mcp:<Token>`), wirkt **nichts**, und erscheint in der Oberfläche als Karte.
**Ein Mensch mit der Rolle `admin`** gibt frei oder lehnt ab; erst die Freigabe schreibt die Änderung, und
zwar über denselben Weg wie die manuelle (Grenzen ersetzend, Level mit AI-Modus-Abgleich), mit Eintrag im
Audit Log. `…/approve` und `…/reject` sind für Agenten gesperrt (`AGENT_BLOCKED`).

Damit bleibt der Satz „kein Pfad von der KI zur Hardware ohne Mensch" wahr, und eine Einrichtung kann
trotzdem vollständig sein: der Agent endet mit „zwei Vorschläge warten auf deine Freigabe".

## Entscheidung 3: OAuth 2.1 mit PKCE (Phase 2 aus ADR-0037, jetzt gebaut)

Die Instanz `seed.autoflower.io` ist öffentlich erreichbar; ChatGPT und der Connector-Dialog von Claude
Desktop sprechen OAuth. Die Instanz wird ihr **eigener** Autorisierungsserver (ein Server je Instanz,
wie bei MCP): Metadaten nach RFC 8414 und RFC 9728, dynamische Client-Registrierung (RFC 7591), Code-Fluss
mit **PKCE S256 Pflicht**, öffentliche Clients (kein Client-Geheimnis), Endpunkte unter `/oauth/…`.

* **Die Anmeldung ist die der Oberfläche.** `GET /oauth/authorize` zeigt eine Anmeldemaske (Name,
  Passwort, dieselbe Drosselung wie `/auth/login`) und danach die Freigabe mit Wahl des Umfangs
  (`nur lesen` vorausgewählt). Kein zweites Passwort, keine zweite Benutzerverwaltung.
* **Das Ergebnis ist ein gewöhnlicher API-Token** (`afl_…`, Tabelle `api_token`, Laufzeit 1 Stunde) plus ein
  Refresh-Token (30 Tage, wird bei jeder Nutzung erneuert). Alles danach läuft durch den Bearer-Pfad aus
  ADR-0037: gleiche Rollenprüfung, gleiche Sperren, derselbe Widerruf in der Token-Liste.
* **Eine Zeile je Benutzer und Client:** eine neue Freigabe desselben Clients ersetzt die alte.
* Die Redirect-URI muss exakt der registrierten entsprechen und `https://` (oder Loopback-`http`) sein.
  Ein Autorisierungs-Code gilt 10 Minuten und einmal. Die Zwischenzustände stehen in `oauth_flow`
  (nur Hashes), registrierte Clients in `oauth_client`.
* Der feste Token aus ADR-0037 bleibt als Weg für Brücken wie `mcp-remote`.

## Verworfen

* **Eigene Hochrisiko-Werkzeuge „Grenzen setzen"** mit Bestätigung im Chat: die Bestätigung kann der Agent
  selbst geben, ein Mensch in der Oberfläche nicht ersetzen.
* **Ein Entwurfsspeicher für die Einrichtung** auf dem Server: der Entwurf lebt im Gespräch und wird erst
  nach Freigabe geschrieben; ein Server-Entwurf wäre ein zweiter Zustand neben der Anlage.
* **Playbooks nur als MCP-Prompts:** erreichen ChatGPT nicht (siehe Entscheidung 1).

## Konsequenzen

* Neue Tabellen `agent_proposal`, `oauth_client`, `oauth_flow`; neue Spalten an `api_token`
  (`refresh_hash`, `refresh_expires_at`, `client_id`). Migration `0083`.
* Die Pfade `/oauth/…` und `/.well-known/oauth-…` sind **ohne Anmeldung** erreichbar (sie *sind* die
  Anmeldung) und stehen deshalb in `OPEN_PATH_PATTERNS` mit Begründung; nginx reicht sie ans Backend.
* Offen: ob ChatGPT einen festen Bearer-Token akzeptiert, ist unbestätigt — mit OAuth nicht mehr nötig.

## Nachtrag 2026-11-03: Ausgabeformate und Reichweite

* **Formate (Entscheidung des Benutzers):** zuerst ein **Markdown-Bericht** (`format: "markdown"` bei `grow_status`
  und `grow_report`) und **strukturierte Ergebnisse** (`structuredContent`, immer zusätzlich zum Text). Zurückgestellt:
  Fotos als Bildinhalt (berührt das Produktkonzept Pflanzenintelligenz), PDF-Download-Link (neuer Endpunkt mit
  Sicherheitsfragen). Diagramme erzeugt der Client aus `measurements/series`.
* **Reichweite:** MCP ist in jeder Installation enthalten. OAuth und ChatGPT brauchen eine öffentlich erreichbare
  HTTPS-Adresse, ein Hub ohne sie nutzt den festen Token (`BETRIEB.md` §14.1).
