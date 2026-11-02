# Redesign 2026 — simulierte Zustände und Interaktionen

Stand: 2026-09-29. „Tweak“ = Eigenschaft des Boards im Canvas (Tweaks-Bereich) bzw.
Prop von `Main` (`demoState`, `saveFails`, `dark`, `device`, `start`).

| Zustand | Wo | So auslösen | Umsetzung in `Main.dc.html` |
|---|---|---|---|
| Laden (Platzhalter) | jede Seite | jeder Seitenwechsel (380 ms); Tweak `demoState = Laden` hält ihn | `loadMode`, `go()` |
| Nachladen | Verlauf | „Weitere laden“ → 600 ms, +25 Einträge | `loadMore`, `evMore` |
| Leer / Ersteinrichtung | Heute, Klima, Kamera, Geräte, Verlauf | `demoState = Leer` | `emptyMode`, `sHeuteEmpty`, `devEmptyAll`, `evEmptyAll` |
| Keine Treffer | Verlauf, Geräte, Mehr, Palette | Suchbegriff ohne Treffer (z. B. „Heizung“ im Verlauf) | `evNoHits`, `devNoHits`, `mehrNoHits`, `palEmpty` |
| Verbindungsfehler | global | `demoState = Fehler` → Leiste, Werte „veraltet“, Schalten gesperrt; „Erneut verbinden“ stellt nach 1,2 s her | `errMode`, `reconnect()` |
| Gerät gestört | Umluft rechts | immer: Zustand unbekannt, Schalter gesperrt, Begründung, „Knoten prüfen“ | `dv.hasLock` |
| Eingabefehler | Eintragen | Menge leer oder > 20 L, pH ∉ 3–9, EC ∉ 0–5, Notiz leer bei Pflege/Notiz | `saveLog()`, `ferr` |
| Speicherfehler | Eintragen | `saveFails = true`: erster Versuch scheitert, Eingaben bleiben, zweiter gelingt | `failedOnce` |
| Senden | Schalten, Ausgang, Bild | Spinner 0,8–1,1 s bis „bestätigt“ | `pending`, `capturing` |
| Erfolg | überall mit Aktion | Rückmeldung unten mit „Rückgängig“ / „Im Verlauf ansehen“; neuer Eintrag leuchtet | `notify()`, `newId` |
| Automatik erklärt | Klima-Detail (Luftfeuchte, VPD), Gerätedetail | Banner mit Regelname und Messwert | `QEXPLAIN`, `dv.auto` |
| Ansichtswechsel | Verlauf, Klima | Zeitleiste/Tabelle; Zeitraum 24 h / 7 T / 30 T | `evView`, `range` |
| Grow-Wechsel | Kopf | Zelt Nord ↔ Zelt Süd | `growList` |
| Detail öffnen/schließen | Klima, Geräte | Desktop/Tablet: rechts; Smartphone: eigene Seite mit Zurück | `phoneDetail` |
| Tastatur | alles | Strg+K, ↑ ↓ ↵ in der Palette, Esc schließt Overlays, sichtbarer Fokus | `onKey`, `palKey` |
| Reduzierte Bewegung | alles | Systemeinstellung → Animationen aus | `mp.css` `prefers-reduced-motion` |
| Hell/Dunkel | alles | Umschalter in der Leiste oder Palette; Standard dunkel | `dark` |
| Responsiv | alles | Board-Varianten oder Tweak `device` | `.lay-tablet`, `.lay-phone` |
