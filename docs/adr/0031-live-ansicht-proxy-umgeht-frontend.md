# ADR-0031 — Die Live-Ansicht geht am Next.js-Rewrite vorbei, direkt vom Kantenproxy zum Backend

**Datum:** 2026-09-10 · **Status:** akzeptiert · **Spec:** §20, §24, §26 · **ADR:** 0025
(Instanzisolation), 0030 (rollierende Einzelbilder), 0017 (TLS an der Kante) · **WP:** 261

## Kontext

WP-261 (ADR-0030) liefert die Live-Ansicht einer Kamera als nie endenden
`multipart/x-mixed-replace`-Strom über `GET /api/v1/cameras/{id}/stream`. Bis dahin ging
jede API-Anfrage denselben Weg: Kantenproxy (nginx) → Frontend (Next.js) → Backend, wobei
Next.js' eingebauter Rewrite-Proxy (`rewrites()` in `next.config.ts`, WP-016b) den
zweiten Sprung übernimmt.

**Am echten Edge Node (`site-001`, Kamera `cam-canopy`, 2026-09-10) scheiterte die
Live-Ansicht zuverlässig**, obwohl Backend und Pi beide fehlerfrei liefen und
Konfigurationsabrufe pünktlich ankamen. Die Fehlersuche brauchte mehrere Anläufe:

1. Erster Verdacht — ein zu kurzer Timeout: Next.js' Rewrite-Proxy begrenzt eine
   Verbindung zum Backend standardmäßig auf 30s (`proxyTimeout`,
   `next/dist/server/lib/router-utils/proxy-request.js`), kürzer als die bis zu 60s, die
   ein entfernter Edge Node laut ADR-0030 für sein erstes Bild braucht.
   `experimental.proxyTimeout` in `next.config.ts` hochgesetzt — der Fehler blieb.
2. Nginx' Fehlerprotokoll zeigte die eigentliche Ursache:
   `upstream prematurely closed connection while reading response header from upstream`
   — das Frontend brach die Verbindung ab, **bevor** überhaupt Antwort-Header bei nginx
   ankamen, und zwar nach Sekunden, nicht nach einem Timeout-Wert.
3. Im Quelltext des Rewrite-Proxys (`proxy-request.js`) fand sich der Grund: für eine
   gewöhnliche (kurze) Anfrage behandelt er die Verbindung als **fertig**, sobald seine
   eigene Anfrage an das Backend (`proxyReq`) als „geschlossen" gilt, und schließt dann
   die **gesamte** Proxy-Verbindung — einschließlich einer noch laufenden Antwort zurück
   an nginx/Browser. Bei einer normalen, schnell abgeschlossenen API-Antwort fällt das
   nie auf. Bei einem absichtlich nie endenden Stream (ADR-0030) greift genau dieser
   Mechanismus zu früh: die Verbindung wird abgewürgt, lange bevor je ein Kamerabild
   durchkommt.

**Das ist kein Konfigurationswert, den man hochdrehen kann.** Next.js' eingebauter
Rewrite-Proxy ist für gewöhnliche Anfrage/Antwort-Zyklen gebaut, nicht für einen
Dauerstrom ohne definiertes Ende.

## Entscheidung

**Genau ein Pfad — `GET /api/v1/cameras/{id}/stream` — geht am Frontend vorbei, direkt
vom Kantenproxy zum Backend.** Beide nginx-Vorlagen
(`docker/proxy/site.conf.template` für die Container-Kante, `site-host.conf.template`
für die Host-Kante) bekommen dafür eine eigene, per Regex abgegrenzte `location`, die
ausschließlich diesen einen Pfad direkt zum Backend-Container reicht, mit
`proxy_buffering off` (echtes Streaming statt Sammeln vor dem Weiterreichen). Jeder
andere Pfad läuft unverändert über das Frontend.

**Die Anmeldung ändert sich nicht.** Das Backend prüft die Sitzung selbst
(`auth_guard`), unabhängig vom Transportweg — dieser Ort entscheidet nur, welcher
Container antwortet, nicht wer zusehen darf.

**Warum das ADR-0025 (Instanzisolation) nicht aufweicht:** `docker-compose.instance.yml`
verwehrt dem Backend bewusst Alias und Port, „damit kein Weg an der Next-Rewrite vorbei
entsteht" (WP-016b). Diese Entscheidung bleibt als Grundsatz bestehen — die Ausnahme ist
eng gefasst und folgt demselben Muster, das Frontend und MQTT bereits benutzen: ein
**je Instanz eindeutiger** Alias (`${INSTANZ}-backend`, Container-Kante) bzw. Port
(`STREAM_BACKEND_PORT`, Host-Kante). Kein Container kann damit das Backend einer
*anderen* Instanz erreichen — genau die Eigenschaft, die ADR-0025 verlangt. Die
ursprüngliche Sorge («ein Backend, das der Proxy direkt sehen könnte, wäre ein Weg an der
Rewrite vorbei») bleibt richtig benannt, trifft aber nur zu, wenn dieser Weg *jeden*
Pfad öffnet — hier öffnet er genau einen, den die Next-Rewrite ohnehin strukturell nicht
bedienen kann.

**Eine eigene Variable `STREAM_BACKEND_PORT`, nicht `BACKEND_PORT`.** Letztere ist seit
Langem die Vorgabe für eine einzelne, lokale Installation (`.env.example`, Vorgabe
`8000`) und steht darum unverändert in jeder Kundeninstanz-`.env` — mit demselben Namen
für den neuen, je Instanz eindeutigen Port hätten zwei Instanzen auf derselben
Host-Kanten-Maschine denselben Wert geerbt und sich um Port 8000 gestritten.

## Verworfene Alternativen

**A — `proxyTimeout` weiter hochsetzen oder anders parametrieren.** Verworfen: siehe
Kontext — der beobachtete Abbruch hat mit diesem Wert nichts zu tun, er greift lange vor
jedem denkbaren Timeout.

**B — Den Next.js-Rewrite-Proxy durch eine eigene Route-Handler-Implementierung
ersetzen**, die das Streaming selbst durchreicht (z. B. über einen App-Router-Route-
Handler mit manuellem `fetch`-Pipe). Verworfen für diesen Zeitpunkt: mehr Code im
Frontend für einen einzigen Pfad, während der Kantenproxy diesen Pfad ohnehin schon für
jede Instanz einzeln kennt (er schreibt ja bereits `location`-Blöcke je Instanz). Bliebe
als Option, sollte sich derselbe Next.js-Mechanismus an anderer Stelle erneut als
Hindernis erweisen.

**C — Das Backend generell hinter einem eigenen, je Instanz eindeutigen Alias/Port
erreichbar machen**, nicht nur für diesen einen Pfad. Verworfen: unnötig breiter
Eingriff für ein einziges Symptom — je enger die Ausnahme, desto leichter bleibt
nachvollziehbar, warum sie besteht.

## Konsequenzen

**Bestehende Instanzen an der Host-Kante brauchen einen `STREAM_BACKEND_PORT` nachgetragen.**
`scripts/instance.sh aktualisieren` tut das automatisch (Suche nach einem freien Port,
Eintrag in die `.env`), bevor es die nginx-Site neu schreibt.

**Bestehende Instanzen an der Container-Kante bekommen die neue `location` nicht von
selbst.** Wie schon bei WP-191 festgehalten: `anlegen` schreibt `site.conf` einmalig,
`aktualisieren` fasst sie an dieser Kante nicht an. Eine vor diesem ADR angelegte
Instanz braucht die Site von Hand neu geschrieben (oder ein künftiges WP, das
`aktualisieren` das auch für die Container-Kante nachholen lässt).

**Ein zweiter Weg zum Backend ist ein zweiter Weg, den man beim nächsten Feature im Kopf
behalten muss.** Bewusst in Kauf genommen, weil die Alternative — gar keine
funktionierende Live-Ansicht für eine Kamera an einem entfernten Edge Node — der
eigentliche Zweck von WP-261 wäre, den diese Ausnahme erst erreichbar macht.
