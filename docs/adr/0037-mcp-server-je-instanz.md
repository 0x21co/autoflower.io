# ADR-0037 — MCP-Server: je Instanz, Zugang per API-Token, Sicherheit und Autonomie tabu

**Datum:** 2026-11-03 · **Status:** akzeptiert (Entwurf von Claude, Entscheidungen 3–5 vom
Benutzer am 2026-11-03) · **Spec:** §57, §58 · **ADR:** 0004 (Safety Gateway), 0013
(Passwörter und Sitzungen), 0022 (Berechtigung an Pfadmustern), 0025 (Cloud-Betrieb) ·
**WP:** 550ff (vorläufig)

## Kontext

Ein KI-Agent soll die Plattform über das Model Context Protocol (MCP) bedienen können: die
komplette Konfiguration lesen und schreiben, alles, was die Oberfläche kann. Es gibt zwei
Betriebsformen (ADR-0025): **Form A**, der Hub im eigenen Netz, und **Form B**, eine
Instanz je Kunde auf dem zentralen Server.

Der Ist-Stand: rund 210 REST-Endpunkte unter `/api/v1`, ein OpenAPI-Schema, Anmeldung nur
über Benutzername/Passwort mit serverseitiger Cookie-Sitzung (ADR-0013), Rollenprüfung in
`api/auth_guard.py`. **API-Tokens für Benutzer gibt es nicht** (Node-Tokens nach ADR-0008
sind etwas anderes).

## Entscheidung 1: Ein MCP-Server je Instanz, kein zentraler

Der MCP-Server läuft **in jeder Instanz** und ist unter `/mcp` auf demselben Hostnamen
erreichbar wie die Oberfläche (`site-001.….io/mcp`; lokal: der Hub). Es gibt **keinen
zentralen MCP-Server vor allen Containern.**

Der Grund steht in ADR-0025, Entscheidung 2: Kunden werden durch Betriebssystem und Netz
getrennt, nicht durch Code. Ein zentraler MCP-Server wäre eine kundenübergreifende
Komponente — er müsste Tokens auf Kunden abbilden, hielte alle Zugänge an einer Stelle,
und ein Fehler in seinem Routing wäre ein Mandanten-Leck. Je Instanz entfällt das; Hostname,
Zertifikat und Datenzugriff sind schon getrennt. Wer mehrere Instanzen hat, trägt mehrere
MCP-Einträge in seinen Client ein.

**Gebaut als dünne Schicht über der bestehenden API, im Backend-Prozess** (gemountet auf
`/mcp`, interne Aufrufe über einen ASGI-Transport gegen dieselbe App). Kein zusätzlicher
Container (~250 MiB je Instanz Gesamtverbrauch, ein weiterer Prozess wäre Betrieb mal
Kundenzahl). Jeder interne Aufruf läuft durch `auth_guard` und damit durch dieselbe
Rollenprüfung wie ein Aufruf aus der Oberfläche. **Es gibt keine zweite Berechtigungslogik
und keinen zweiten Weg zur Hardware.** Der Schaltpfad bleibt `ActuationGateway.apply()`
hinter der Safety Policy (ADR-0004).

**Form B bekommt keine Schalt-Tools, ohne dass dafür etwas gebaut wird:** die Tools werden
zur Laufzeit aus dem OpenAPI-Schema der Instanz erzeugt, und dort gibt es in Form B keinen
Aktorpfad (ADR-0025, 1a).

**Umsetzung ohne `mcp`-SDK (2026-11-03).** Gebraucht wird Streamable HTTP zustandslos: eine
JSON-RPC-Nachricht rein, eine JSON-Antwort raus. Das sind ~300 Zeilen (`backend/api/mcp.py`), und die
Anlage behält ihre Abhängigkeiten (local first, ARM ohne Compiler — dieselbe Begründung wie bei
PBKDF2, ADR-0013). Kein Strom vom Server zum Client, keine Sitzung: `GET /mcp` ist `405`.

## Entscheidung 2: Zugang über persönliche API-Tokens (Phase 1), OAuth später

Der Agent meldet sich **nicht** mit Benutzername und Passwort an. Ein Passwort in einer
Client-Konfiguration steht im Klartext auf der Platte, in Logs, und bei Prompt-Injection im
Modellkontext.

**Phase 1:** persönliche API-Tokens.

- Eigene Tabelle `api_tokens`: gespeichert wird nur der Hash (Form wie bei Sitzungen,
  ADR-0013), dazu Besitzer, Name, Scope (`read` oder `read+write`), Ablaufdatum,
  `last_used_at`, `revoked_at`.
- Der Klartext wird **einmal** bei der Erstellung angezeigt.
- Ein Token trägt die **Rolle des Besitzers**; der Scope kann sie nur einschränken, nie
  erhöhen. Wird dem Besitzer die Rolle entzogen oder der Benutzer deaktiviert, wirkt das
  sofort, weil die Rolle bei jedem Aufruf aus dem Benutzer gelesen wird.
- `auth_guard` akzeptiert `Authorization: Bearer …` und löst es zu demselben `User` auf
  wie ein Cookie. Es bleibt **eine** Stelle, an der über Zulässigkeit entschieden wird.
- **Standard-Scope ist `read`.** Schreibend ist eine bewusste Wahl bei der Erstellung.
- Tokens verwalten (anlegen, widerrufen) geht nur mit einer Cookie-Sitzung, nie mit einem
  Token: ein Token darf sich keine weiteren Tokens ausstellen.

**Phase 2 (eigenes WP):** OAuth 2.1 mit PKCE, damit sich ein Client über die Login-Seite der
Instanz anmelden kann. Beide Wege münden im selben Bearer-Pfad.

## Entscheidung 3: Sicherheitsgrenzen und Autonomie-Level sind für Agenten tabu (Benutzer, 2026-11-03)

Ein Agent darf **weder die Sicherheitsgrenzen noch den Autonomie-Level ändern.** Das ist
**keine Scope-Stufe**, die sich bei der Token-Erstellung freischalten lässt, und gilt auch
für einen Token eines `owner`. Wer das ändern will, tut es in der Oberfläche.

Der Grund: Sicherheitsgrenzen und Autonomie-Level sind die Grenzen, die den Agenten selbst
begrenzen. Ein Agent, der sie verstellen kann, ist nicht begrenzt (Spec: kein Pfad von AI
zur Hardware ohne Safety Policy Engine).

**Wo das durchgesetzt wird — und warum nicht nur an Pfaden:**

* `PUT /api/v1/safety/{grow_id}` (Grenzen setzen): per Pfadregel für Token-Zugriffe gesperrt.
* **Der Autonomie-Level hängt am Body von `PATCH /grows/{id}`** (`api/v1/grows.py`), und
  derselbe Pfad ändert auch den Namen eines Grows. Eine Pfadsperre wäre entweder zu streng
  oder zu lasch (genau die Warnung aus dem Kopf von `auth_guard.py` und ADR-0022). Die
  Sperre sitzt darum **im Handler**: kommt die Anfrage über einen API-Token und enthält
  `autonomy_level`, wird sie mit `403` abgelehnt; der Rest des `PATCH` bleibt erlaubt.
  Dasselbe gilt für `POST /grows` mit einem `autonomy_level` ungleich dem Standard.
* Zusätzlich gesperrt (Prüfung der Liste aus WP-550): schreibende Aufrufe unter `/api/v1/ai-mode`
  (Ein-/Ausschalten verschiebt den Autonomie-Level, `ai_mode.sync_level`) und
  `/api/v1/settings/betriebsart` (setzt Level auf 0).
* Die Sperre hängt am **Anmeldeweg** (Token statt Cookie), nicht an der Rolle. Das
  `User`-Objekt trägt dafür ein Merkmal „kam über API-Token".
* Weitere Pfade, die denselben Zustand berühren (`api/v1/ai_mode.py`, Betriebsart), werden in
  WP-550 einzeln gegen diese Regel geprüft; die Liste kommt in die Doku.

## Entscheidung 4: Weitere Pfade, die ein Token nie erreicht

Ohne dass jemand sie freischalten kann: Benutzerverwaltung und Passwortwechsel
(`/auth/users`, `/auth/password`), Token-Verwaltung (siehe oben), Backup-Wiederherstellung,
Firmware-Signierung und Erstflash. Die Liste steht im Code als **eine** Konstante neben
`OPEN_PATHS`, mit Begründung je Zeile, und hat einen Test, der jeden Pfad einzeln
durchspielt — nicht nur den Präfix (Lehre aus ADR-0022 P0-2).

Alles andere, das die Oberfläche kann, ist über einen Token mit `read+write` erreichbar,
begrenzt durch die Rolle des Besitzers. **Ausdrücklich eingeschlossen:** Automationen,
Geräte, Profile, Kameras, Grows. Automationen und Geräte können mittelbar Aktoren
beeinflussen — das ist gewollt, geht aber wie bisher durch Gateway und Safety Policy.

## Entscheidung 5: MCP ist in jedem Plan enthalten (Benutzer, 2026-11-03)

MCP gehört **nicht** zum Pro-Plan (ADR-0032). Es gibt keine Lizenzprüfung am MCP-Endpunkt;
Free und Pro bekommen dasselbe. Die Lizenz-Grenzen des Plans gelten weiter an den
Endpunkten, die sie heute schon begrenzen — der MCP-Weg ist kein Umweg darum, weil er über
dieselben Endpunkte läuft.

## Entscheidung 6: Zuschnitt der Tools

210 einzelne Tools überfordern einen Agenten bei Kontext und Auswahl. Zwei Schichten:

1. **Generische Werkzeuge aus dem OpenAPI-Schema** (zur Laufzeit, je Instanz): `api_search`
   (Endpunkte nach Stichwort oder Tag), `api_describe` (Schema eines Endpunkts), `api_read` (GET)
   und `api_write` (POST/PUT/PATCH/DELETE, Pflichtfeld `reason`). **Lesen und Schreiben sind zwei
   Werkzeuge**, damit ein Client Lesen freigeben und Schreiben bestätigen lassen kann. Damit ist alles erreichbar, was die Oberfläche kann,
   und das Schema ist nie veraltet. `api_call` akzeptiert nur Pfade, die im Schema stehen.
2. *(Nicht umgesetzt, bei Bedarf später.)* Etwa 10–15 handgeschriebene Tools für Häufiges. Die
   vier generischen decken alles ab; zusätzliche Tools kämen nur für Abläufe, die ein Agent mit
   ihnen schlecht trifft.

Jedes Tool trägt `readOnlyHint`/`destructiveHint`, abgeleitet aus der HTTP-Methode.
`DELETE` und andere zerstörende Aufrufe verlangen im Client eine Bestätigung.

## Entscheidung 7: Nachvollziehbarkeit und Begrenzung

* **Explainable (CLAUDE.md §6):** jede schreibende Aktion über einen Token wird im Audit-Log
  mit dem Akteur `mcp:<token-name>` und dem Aufruf gespeichert.
* **Rate Limit** an der Kante, ein `limit_req` je Instanz in den nginx-Vorlagen
  (`docker/proxy/site.conf.template`, `site-host.conf.template`) für `/mcp`.
* **nginx:** `location /mcp` mit ausgeschaltetem Puffer und langen Timeouts (Streamable
  HTTP), nach dem Vorbild der `…/stream`-Location. DNS und Zertifikat bleiben unverändert.
* **Prompt-Injection:** Freitext aus der Anlage (Notizen, Namen, Alarme) fließt in den
  Kontext des Agenten. Deshalb ist der Standard-Scope `read`, und zerstörende Aufrufe
  verlangen eine Bestätigung. Die Anleitung sagt das ausdrücklich.

## Verworfen

* **Zentraler MCP-Server vor allen Instanzen:** siehe Entscheidung 1.
* **Passwort-Login im MCP-Client:** siehe Entscheidung 2.
* **JWT als API-Token:** nicht widerrufbar bis zum Ablauf (Begründung wie in ADR-0013).
* **Je Endpunkt ein Tool:** zu viele für einen Agenten, siehe Entscheidung 6.
* **Sperre von Sicherheit und Autonomie nur per Pfad:** greift beim Autonomie-Level nicht,
  siehe Entscheidung 3.

## Konsequenzen und Arbeitspakete

| WP | Inhalt |
|----|--------|
| 550 | Dieses ADR, Anforderungen, Prüfliste der Pfade für Entscheidung 3/4 |
| 551 | `api_tokens`: Migration, Service, Bearer in `auth_guard`, Merkmal „über Token", Tests |
| 552 | Frontend: Token-Verwaltung nach dem Standard-Design (`Form.tsx`, `Karte`, `<T>`) |
| 553 | MCP-Server, lesend: generische und handgeschriebene Tools, getestet gegen den Simulationsmodus |
| 554 | Schreibend: Scope, Bestätigung, Audit-Akteur, Sperren aus Entscheidung 3/4 |
| 555 | Cloud: nginx, Rate Limit, Test mit zwei Instanzen nebeneinander (Token der einen darf nie in die andere) |
| 556 | Doku (BETRIEB.md, CLOUD.md, BENUTZERHANDBUCH.md: Einrichtung für gängige Clients) |
| 557 | OAuth 2.1 mit PKCE (Phase 2) |

**Offene Einzelfrage für WP-550:** `POST /safety/{grow_id}/fail-safe` löst keine Änderung der
Grenzen aus, sondern bringt die Anlage in den sicheren Zustand. Vorschlag: für Agenten
erlaubt, weil es die schützende Richtung ist. Bestätigung durch den Benutzer steht aus.

## Nachtrag 2026-11-03: Entscheidungen des Benutzers

* **Agenten dürfen Geräte schalten** (`POST /devices/{id}/actuate`, Rolle `operator`, Schreib-Token). Es gibt dafür
  keine Sperre: der Weg läuft wie in der Oberfläche durch `ActuationGateway` und Safety Policy (ADR-0004). In Form B
  gibt es den Pfad nicht (ADR-0025).
* **`MOTHERPLANT_MCP_ENABLED`** (Standard `true`) schaltet MCP und OAuth ab; es ist in jedem Plan enthalten.
