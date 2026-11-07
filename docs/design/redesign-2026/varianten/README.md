# Layout-Varianten (Mock-ups, Stand 2026-11-07)

Alternativen zur „Heute“-Ansicht, weil der Entwurf „Nachtwald“ fast nur aus Grün besteht.
Statische HTML-Dateien mit Beispieldaten, ohne Abhängigkeiten, direkt im Browser zu öffnen.
Noch nicht in `mockup/` oder `frontend/` übernommen.

Vorgaben des Benutzers (2026-11-07): dunkel, clean, nur zwei Farben, zeitgemäss (Linear/Vercel-Stil),
nicht bunt oder verspielt, nicht „retro“. Die ersten beiden Versuche (bunte Messgrössen, Papier-Look)
wurden verworfen und sind nur noch in der Git-Historie.

| Datei | Idee |
|---|---|
| `C-graphit.html` | Neutrales Graphit-Dunkel, Smaragd als einzige Akzentfarbe, Bernstein nur als Warnstatus. Obere Navigation, grosses Verlaufsdiagramm mit Zielband und Umschalter, kompakte Statuskarten. Durchklickbar: Heute, Grow, Geräte (schaltbar), Verlauf (filterbar). |
| `D-nachtwald-kupfer.html` | Bleibt beim dunklen Grün, dazu Kupfer als zweite Farbe (Licht, Abweichung, Handlung). Seitenleiste mit Text, Satz-Überschrift, Phasenring, Klimazeilen mit Zielband-Anzeige. Durchklickbar: Heute, Grow, Geräte (schaltbar), Verlauf (filterbar). |
| `F-graphit-ring-licht.html` | Wunsch vom 2026-11-07: Basis, Farben und Gesamtlayout von C, dazu aus D nur die Kachel mit dem Fortschrittsring (58 von 101 Tagen) und die Lichtkachel mit Sonnenbogen, in Smaragd statt Kupfer. |

Artefakte (privat): C https://claude.ai/artifact/Gqc9Rjyv8kDD3no7r7Tib7 · D https://claude.ai/artifact/VfSJ2ut7rS88sMV5KrPQKg


**Entscheidung 2026-11-07:** Variante F wird umgesetzt (WP-565, `docs/adr/0039-farbschema-graphit-umschaltbar.md`); das alte Schema bleibt als „Nachtwald“ wählbar.
