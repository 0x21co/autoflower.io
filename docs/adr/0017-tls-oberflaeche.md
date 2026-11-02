# ADR-0017 — TLS für die Oberfläche: nginx als eigener, opt-in Dienst

**Datum:** 2026-08-28 · **Status:** akzeptiert · **Spec:** §58 · **WP:** 038c2

## Kontext

Der Browser spricht nicht mit dem Backend, sondern mit dem Frontend — die Next-Rewrite
`/api/:path*` → `backend:8000` (WP-016b) läuft containerintern. TLS „für die API" heisst also
TLS am Frontend-Port, und `next start`/`next dev` können das nicht. WP-038c1 (MQTT-TLS) hat
bereits eine eigene CA und ein Serverzertifikat eingerichtet (`scripts/certs.sh`); die Frage
für dieses Paket ist nur noch, **womit** terminiert wird.

## Entscheidung

**nginx (`nginx:1.27-alpine`) als eigener, opt-in Compose-Dienst — nicht Caddy.**

Caddy bringt automatisches HTTPS über ACME/Let's-Encrypt als Standardverhalten mit — für eine
Anlage im Heimnetz ohne öffentliche Domain (Local First, ADR-0001) ist das nicht nur nutzlos,
sondern ein Verhalten, das erst aktiv abgeschaltet werden müsste, um nicht unerwünscht nach
aussen zu telefonieren. nginx hat kein solches Standardverhalten: eine statische Konfiguration,
ein Zertifikat, ein Upstream. Für den hier gebrauchten Funktionsumfang — TLS terminieren,
WebSocket-Upgrade durchreichen, an `frontend:3000` weiterleiten — ist das die kleinere,
vorhersehbarere Lösung.

**Derselbe Vertrag wie beim MQTT-TLS-Listener (WP-038c1, `docker/mosquitto/entrypoint.sh`):
die Zertifikat-**Dateien** entscheiden, nicht eine Umgebungsvariable.** `docker/nginx/entrypoint.sh`
prüft `server.crt`/`server.key` und startet nginx nur, wenn sie da sind — sonst ein Fehler mit
der Anleitung, nicht ein stiller TLS-loser Betrieb.

**Opt-in über ein Compose-Profil (`profiles: ["tls"]`), nicht immer an.** Anders als beim
MQTT-Listener (der neben 1883 zusätzlich läuft, wenn Zertifikate da sind) hat dieser Dienst
keinen sinnvollen Betrieb ohne TLS — ein Reverse Proxy, der nur denselben Inhalt unverschlüsselt
weiterreicht, den `frontend:3000` schon anbietet, ist kein Fortschritt. `docker compose up`
lässt ihn darum aus; `docker compose --profile tls up` (oder `up proxy`) startet ihn gezielt,
nachdem `scripts/certs.sh` gelaufen ist.

**Dieselbe CA wie MQTT-TLS**, kein zweites Zertifikat, keine zweite Vertrauensentscheidung für
Browser oder Betreiber. Der Preis von WP-038c1 (eine CA, nicht ein Einzelzertifikat, wegen des
Verteilungsaufwands bei mehreren Geräten) zahlt sich hier ohne weitere Kosten aus.

## Gemessen, nicht angenommen

Live gegen den laufenden Stack geprüft: TLS-Handshake mit der Root-CA erfolgreich, `GET
/api/v1/health` über den Proxy erreichbar (die Next-Rewrite bleibt der einzige Weg zum Backend
— der Proxy kennt nur `frontend:3000`, keinen zweiten Pfad), und — der eigentliche Risikopunkt
— eine echte WebSocket-Verbindung zu `wss://.../api/v1/ws` liefert die erwartete
`hello`-Nachricht der Realtime-Schicht (WP-016a/b). Ohne den `map $http_upgrade
$connection_upgrade`-Kniff in `nginx.conf` hätte genau das lautlos aufgehört zu funktionieren:
kein Fehler, nur eine Oberfläche, die auf Abfragen zurückfällt, weil der Socket nie verbindet.

## Grenzen, ausdrücklich benannt

- **Browser kennen die eigene CA nicht.** Dieselbe Warnung wie bei MQTT-TLS: `certs/ca.crt`
  gehört in den Zertifikatsspeicher des Rechners, sonst bleibt die Warnung — und eine
  Warnung, die man täglich wegklickt, erzieht zum Wegklicken.
- **Kein HTTP→HTTPS-Redirect, kein Port 80 in diesem Dienst.** `frontend:3000` bleibt parallel
  unverschlüsselt erreichbar (Entwicklung); ihn abzuschalten ist eine Entscheidung des
  Betreibers (Portfreigabe entfernen), keine dieses Pakets — dieselbe Haltung wie bei 1883
  neben 8883 (WP-038c1).
- **Kein eigenes Zertifikat für den Proxy.** Er benutzt das Serverzertifikat aus
  `scripts/certs.sh`; eine eigene, engere Namensliste für die Oberfläche wäre eine weitere
  Zertifikatsverwaltung für denselben Nutzen.

## Konsequenzen

- `scripts/certs.sh` muss vor `docker compose --profile tls up proxy` gelaufen sein — sonst
  bricht `entrypoint.sh` mit einer klaren Meldung ab, statt in einer Neustartschleife zu
  hängen.
- Ein künftiger zweiter Reverse-Proxy-Bedarf (z. B. Let's-Encrypt für eine öffentliche Domain,
  falls F-002/F-005 das je erlauben) ist eine eigene Entscheidung, kein Ausbau dieses ADRs —
  die Prämisse hier (kein öffentlicher Domainname, keine ACME) gilt nur für das Heimnetz-Ziel
  aus ADR-0001.

## Nachtrag 2026-09-06 (ADR-0025, WP-183b) — die Praemisse gilt fuer Form B nicht

Dieses ADR steht auf einem Satz: „eine Anlage im Heimnetz ohne oeffentliche Domain (Local
First, ADR-0001)". Aus ihm folgt alles Weitere — die eigene CA, das Verwerfen von Caddys
automatischem ACME, der opt-in Dienst.

**Fuer Form A (lokal) gilt der Satz unveraendert.** Die eigene CA bleibt, `scripts/certs.sh`
bleibt, und der MQTT-TLS-Listener (WP-038c1) haengt weiter daran.

**Fuer Form B (remote) gilt er nicht.** Dort gibt es eine oeffentliche Domain
(`site-001.motherplant.io`), und eine eigene CA waere dort schaedlich statt nur unnoetig:
die Warnung, die ein Kunde taeglich wegklickt, erzieht zum Wegklicken — das steht schon
unter „Grenzen" in diesem ADR und war fuer das Heimnetz vertretbar. Fuer einen Kunden, der
die Anlage nie anders kennenlernt, ist es das nicht.

**Was daraus folgt, ist ein zweiter Weg neben dem ersten, kein Ersatz.** Der Abschnitt
„Konsequenzen" hat genau das vorgemerkt: „Ein kuenftiger zweiter Reverse-Proxy-Bedarf
(z. B. Let's-Encrypt fuer eine oeffentliche Domain) ist eine eigene Entscheidung, kein
Ausbau dieses ADRs." Diese Entscheidung ist **WP-184**; offen ist dort nur noch, ob ein
Wildcard (`*.motherplant.io`, DNS-01, API-Zugriff auf die Zone) oder je Instanz ein
Zertifikat (HTTP-01, kein DNS-Zugriff).

**Der Kniff bleibt der wichtigste Teil.** `map $http_upgrade $connection_upgrade` in
`nginx.conf` — ohne ihn hoert der WebSocket lautlos auf zu funktionieren, und die
Oberflaeche faellt auf Abfragen zurueck, ohne dass ein Fehler erscheint. Wer den Proxy neu
aufsetzt, prueft das als Erstes und nicht als Letztes.

**Und ein Punkt, der aus WP-183b dazukommt:** `MOTHERPLANT_SESSION_COOKIE_SECURE` gehoert
zu TLS wie das Zertifikat. In einer oeffentlichen Anlage ist es Pflicht — `Settings`
verweigert sonst den Start (ADR-0025). Ein Sitzungscookie ohne `Secure` macht die
Anmeldepflicht zunichte, sobald irgendetwas den Browser einmal auf `http://` schickt.
