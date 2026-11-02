# ADR-0021 — Ein Fehlerformat für die gesamte API, mit Übergang

**Datum:** 2026-09-01 · **Status:** akzeptiert · **Spec:** §44

## Kontext

`core/errors.py` verspricht seit dem Grundgerüst einen stabilen `code` je Fehler, „damit
Frontend und API-Clients auf Zeichenketten statt auf HTTP-Status oder Meldungstexte
reagieren können". Der Exception-Handler in `api/main.py` liefert dafür
`{code, message, details, correlation_id}`.

Das Versprechen galt für einen Bruchteil der Antworten. Der Code-Review vom 2026-09-01
(P2-6) hat **drei** Formate am Draht gefunden:

1. `AutoFlowerError` → `{code, message, details, correlation_id}`
2. rund 135 `HTTPException` in `api/v1/` → `{detail: "..."}` — ein Text, kein `code`
3. FastAPIs Eingabeprüfung (`RequestValidationError`) → `{detail: [{type, loc, msg, …}]}` —
   eine **Liste**

Ein Client konnte sich auf `code` also nicht verlassen. Die Oberfläche musste dafür
`readDetail` bauen (`frontend/lib/api.ts`), das drei Formen unterscheidet; der Kommentar
dort beschreibt einen echten Seitenabsturz aus dieser Uneinheitlichkeit (WP-074): die Liste
wurde ungeprüft als Text weitergereicht, React kann ein Objekt nicht darstellen, und aus
einer zu kleinen Zahl im Formular wurde ein Abbruch der ganzen Seite.

## Entscheidung: alle drei Wege münden in dasselbe Format

Zwei zusätzliche Handler in `api/main.py` bilden `HTTPException` und
`RequestValidationError` auf dieselbe Form ab. `HTTP_CODES` gibt je HTTP-Status denselben
Bezeichner, den `core/errors.py` benutzt — ein Client soll nicht zwei Vokabulare lernen, je
nachdem, welche Stelle im Backend den Fehler geworfen hat.

Bei einer abgelehnten Eingabe steht die Feldliste in `details.felder` (`feld`, `meldung`) und
daneben dieselbe Aussage als **ein Satz** in `message`. Beides wird gebraucht: ein Formular
will wissen, welches Feld gemeint ist, und eine Statuszeile will einen Satz.

## Warum `detail` daneben stehen bleibt

Es wegzunehmen hiesse, den Vertrag von rund 135 Endpunkten in einem Zug zu ändern. Das ist
eine Entwurfsentscheidung über die öffentliche Schnittstelle und kein Nachtrag aus einem
Review — und es würde jeden bestehenden Client brechen, ohne dass irgendetwas dadurch besser
funktioniert.

Der Übergang ist damit: **wer neu schreibt, liest `code` und `message`; wer `detail` liest,
merkt nichts.** Die Oberfläche liest seit demselben Tag `message` zuerst und fällt auf
`detail` zurück, solange es das gibt.

Der Zielzustand — `detail` verschwindet — gehört in ein eigenes Arbeitspaket, zusammen mit
der Entscheidung, ob die API dann gleich auf RFC 9457 (Problem Details) geht. Beides in
einem Schritt wäre richtig; beides im Zuge eines Reviews wäre Scope-Ausweitung.

## Folgen

* Jede Fehlerantwort trägt `code`, `message`, `details` und `correlation_id` — auch die aus
  `HTTPException` und der Eingabeprüfung.
* Jede Fehlerantwort trägt eine Korrelations-ID, die auch in den Logzeilen desselben
  Aufrufs steht. Bei einer Anlage ohne Support ist das der Unterschied zwischen „es ging
  nicht" und einer beantwortbaren Frage.
* `HTTPException` bleibt das gewöhnliche Mittel in den Endpunkten. Sie zu verbieten und
  überall Domänenfehler zu verlangen, wäre die andere mögliche Antwort — sie hätte den
  Vorteil, dass der `code` fachlich statt aus dem Statuscode kommt, und den Nachteil von 135
  Änderungen. Sie bleibt offen.
* Ein Client, der auf `detail` prüft, funktioniert unverändert.
