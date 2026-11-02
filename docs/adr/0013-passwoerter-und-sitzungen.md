# ADR-0013: Passwörter mit PBKDF2, Sitzungen als serverseitige Tokens

**Status:** akzeptiert · **Datum:** 2026-08-28 · **Paket:** WP-031a · **Spec:** §57, §58

## Kontext

§58 verlangt „lokale Authentifizierung · sichere Secrets · API Tokens · Rollenmodell". §57
nennt vier Rollen und sagt: „Für Einzelbenutzer zunächst optional."

Node-Tokens gibt es seit ADR-0008; deren Speicherform ist `sha256$salt$hash`, und der
Docstring von `core/secrets.py` sagt seit damals ausdrücklich, dass dieses Verfahren für
**Benutzerpasswörter nicht geeignet** ist: ein Token hat 256 Bit Zufall, ein Passwort wenige
Bit Entropie und braucht darum einen absichtlich langsamen Hash.

Zu entscheiden waren zwei Dinge: **womit** ein Passwort gehasht wird, und **wie** eine
angemeldete Sitzung dargestellt wird.

## Entscheidung 1: PBKDF2-HMAC-SHA256 mit 600 000 Runden

Aus der Standardbibliothek (`hashlib.pbkdf2_hmac`), **ohne neue Abhängigkeit**.

**Gemessen, nicht geschätzt** (im Container dieses Projekts, Apple Silicon):

| Runden | Dauer |
|--------|-------|
| 100 000 | 13 ms |
| 210 000 | 22 ms |
| 320 000 | 30 ms |
| **600 000** | **57 ms** |
| 1 000 000 | 96 ms |

600 000 ist die Zahl, die OWASP für PBKDF2-HMAC-SHA256 nennt. Auf einem Raspberry Pi 4 ist
mit dem Fünf- bis Achtfachen zu rechnen, also 0,3–0,5 s je Anmeldung — für einen Login
tragbar, und die Zielhardware ist ohnehin noch offen (F-004).

**Die Rundenzahl steht im gespeicherten Wert** (`pbkdf2_sha256$600000$salt$hash`). Sie lässt
sich später erhöhen, ohne bestehende Passwörter zu entwerten: beim nächsten erfolgreichen
Login wird neu gehasht.

### Warum nicht argon2 oder bcrypt

Beide sind für Passwörter die besseren Verfahren — argon2 ist der heutige Empfehlungsstand,
weil es auch Speicher kostet und damit GPUs bremst. Beide bringen aber eine Abhängigkeit mit
kompiliertem Anteil, und das kostet an drei Stellen:

* **Bauzeit auf ARM.** Das Projekt läuft auf einem Einplatinenrechner (§1) und wird dort
  gebaut. Ein Rad, das für die Architektur fehlt, heisst Compiler im Image.
* **Angriffsfläche.** Eine Bibliothek, die Speicher verwaltet und in C geschrieben ist, im
  Anmeldepfad — dem einzigen Pfad, den ein Angreifer von aussen erreicht.
* **Local-first.** Ein Projekt, das ohne Internet laufen soll, sollte auch ohne
  Paketquelle baubar sein.

**Der Preis dieser Entscheidung ist bekannt:** PBKDF2 ist gegen GPU-Angriffe schwächer als
argon2. Das ist tragbar, weil die Anlage im Heimnetz steht (§1), die Passwortdatenbank also
nicht das Ziel eines Massenangriffs ist — und weil der Wechsel offen bleibt: das Verfahren
steht im Wert, `verify_password` erkennt es, und ein Umstieg auf argon2 kann Passwort für
Passwort beim Login geschehen. **Wer die Anlage ins Internet stellt, sollte umsteigen.**

## Entscheidung 2: Sitzungen serverseitig, Token in einem HttpOnly-Cookie

Eine Zeile je Sitzung in der Datenbank; im Cookie steht ein Zufallswert, gespeichert wird
nur dessen Hash — dieselbe Form wie bei den Node-Tokens.

### Warum nicht JWT

Ein JWT wäre zustandslos und damit bequemer. Er hat aber zwei Eigenschaften, die hier
schaden:

1. **Er lässt sich nicht zurücknehmen.** Ein ausgegebener Token gilt bis zum Ablauf. Wer ein
   Gerät verliert, muss sich darauf verlassen können, dass „abmelden" sofort wirkt — bei einer
   Anlage, die Lampen und Pumpen schaltet, ist das keine Kleinigkeit.
2. **Er braucht ein Schlüsselmanagement**, das jemand pflegen muss: Signaturschlüssel,
   Rotation, Ablauf. Bei einem einzelnen Gerät im Heimnetz ist eine Tabellenzeile die
   ehrlichere Lösung — sie ist sichtbar, löschbar und ohne Zeremonie.

Die Datenbank wird ohnehin bei jedem Aufruf benutzt; eine Sitzungsabfrage kostet einen
indizierten Zugriff.

> **Nachtrag 2026-09-01 (Code-Review, P1-6): dieser letzte Satz war zwei Monate lang
> falsch.** Die Speicherform war zunächst `sha256$salt$hash` — „dieselbe Form wie bei den
> Node-Tokens", wie oben steht. Ein **gesalzener** Hash ist aber nicht nachschlagbar: zu
> einem gegebenen Token findet man die Zeile nur, indem man jede einzeln nachrechnet. Genau
> das tat `auth.service.resolve`, bei jeder Anfrage, die ein Cookie trug. Der Index
> `ix_app_session_token` existierte von Anfang an und konnte nie benutzt werden.
>
> Der Fehler ist keiner der Entscheidung, sondern ihrer Umsetzung — und er fiel nicht auf,
> weil die Doku beschrieb, was gemeint war. Die Speicherform ist seitdem `sha256d$hash`,
> deterministisch. Das Salz durfte weg, weil das Token 256 Bit Zufall ist; das ist dasselbe
> Argument, mit dem ADR-0008 den langsamen Hash ablehnt, und es trägt genauso für das Salz.
> **Für Passwörter gilt es ausdrücklich nicht** — die haben wenige Bit Entropie und brauchen
> Salz *und* einen langsamen Hash.
>
> Sitzungen der alten Form bleiben gültig und werden beim nächsten Gebrauch umgeschrieben.
> Die Begründung im Ganzen steht bei `core.secrets.LOOKUP_ALGORITHM`.

## Entscheidung 3: Authentifizierung ist abschaltbar, und sie ist es vorgegeben

`MOTHERPLANT_REQUIRE_AUTH` (Vorgabe `false`) — genau wie bei den Node-Tokens (ADR-0008).

§57 sagt „für Einzelbenutzer zunächst optional", und das ist keine Bequemlichkeit, sondern
die Beschreibung des häufigsten Falls: ein Gerät im eigenen Netz, ein Mensch. Eine
Anmeldepflicht, die dort erzwungen wird, führt zu einem Passwort auf einem Zettel am Zelt.

**Was trotzdem immer gilt:** ein *falsches* Passwort ist ein Fehler und nie ein „dann eben
ohne" (dieselbe Regel wie in ADR-0008). Und der Zustand ist sichtbar: `/health` und die
Oberfläche sagen, ob die Anlage ungeschützt läuft — dieselbe Haltung wie bei einem Grow ohne
Sicherheitsgrenzen.

## Folgen

* Keine neue Abhängigkeit, kein Compiler im Image, kein Schlüsselmanagement.
* Abmelden wirkt sofort, auch für alle Sitzungen eines Benutzers.
* Ein Umstieg auf argon2 bleibt möglich, ohne Passwörter zu entwerten.
* Die Rundenzahl gehört nachgerechnet, sobald die Zielhardware feststeht (F-004): 0,5 s sind
  tragbar, 3 s wären es nicht.

> **Nachtrag 2026-09-01 (Code-Review, P1-7): die 0,5 s standen im Event-Loop.** asyncio ist
> einthreadig, und `/auth/login` ist ohne Anmeldung erreichbar — solange gehasht wurde, lief
> kein Automationszyklus, keine Telemetrie-Annahme, keine Alarmprüfung. Die Rundenzahl, die
> das Passwort schützt, war damit der Hebel eines Angreifers: zehn Anmeldeversuche je
> Sekunde hielten die Regelung an.
>
> Die Rechnung läuft seitdem über `asyncio.to_thread` (`core.secrets.hash_password_async`).
> Der Thread-Pool ist endlich, also gibt es zusätzlich eine Fehlversuchszählung je
> Anmeldename (`auth.service.LoginThrottle`): fünf Versuche frei, danach wächst die
> Antwortzeit, gedeckelt auf eine Minute. **Gewartet, nicht abgelehnt** — eine eigene
> Meldung verriete, dass es den Namen gibt. Und keine Sperre: eine Sperre bräuchte einen Weg
> zurück, und den gibt es an dieser Anlage bewusst nicht.
>
> Damit relativiert sich auch der Satz oben, „wer die Anlage ins Internet stellt, sollte
> umsteigen": das Argument für argon2 bleibt, aber der akute Grund — ein blockierter Prozess
> — ist es nicht mehr.

## Nachtrag 2026-09-06 (WP-202) — die Praemisse gilt fuer Form B nicht

Die Wahl „dreissig Tage, fest ab der Anmeldung" steht in diesem ADR auf einem Satz: die
Anlage steht im eigenen Netz und wird oft vom Handy neben dem Zelt bedient, und eine
Sitzung, die nach acht Stunden ablaeuft, fuehrt dort zu einem gespeicherten Passwort im
Browser. **Das gilt fuer Form A unveraendert.**

Fuer Form B (ADR-0025) gilt es nicht — dasselbe Muster wie bei ADR-0008 und ADR-0017. Ueber
das oeffentliche Internet ist ein vergessener Browser auf einem fremden Rechner ein Fall,
den es im Heimnetz nicht gibt.

**Die dreissig Tage bleiben.** Der Stand der Technik fuer Cloud-Anwendungen nennt fuer die
absolute Obergrenze genau diese Groessenordnung; was fehlte, war die zweite Grenze daneben.

**Neu ist ein gleitender Leerlauf-Ablauf** (`MOTHERPLANT_SESSION_IDLE_DAYS`, Vorgabe `0` =
keiner, in Kundeninstanzen `7`). Das zuerst Ablaufende gewinnt. Gleitend heisst: jede
Anfrage verlaengert — ein Wandtablett neben dem Zelt fragt staendig ab und laeuft nie
hinein, wer taeglich aufs Handy sieht ebenso wenig. Getroffen wird der Fall, um den es
geht: ein Zugang, den seit Wochen niemand benutzt.

**Kein harter Riegel wie bei `public_instance`.** Der schuetzt vor einer Anlage, in der
jeder alles darf; hier geht es um eine Frist, die laenger ist als ideal. Eine laufende
Kundeninstanz beim naechsten Update nicht starten zu lassen, waere dafuer
unverhaeltnismaessig.
