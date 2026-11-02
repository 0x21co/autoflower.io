# ADR-0011 — Hardware gehört der Anlage, nicht dem Grow

**Datum:** 2026-08-27 · **Status:** akzeptiert · **Spec:** §40, §41, §42

## Kontext

Spec §40 will „Strom, Wasser, Verbrauchsmaterial, Hardware, sonstige Kosten →
vollständige Grow-Auswertung". Vier der fünf Posten sind einfach: sie werden in einem Grow
verbraucht und gehören zu ihm. **Hardware ist es nicht.** Eine Lampe für 200 EUR wird
einmal gekauft und läuft durch viele Grows.

Das ist keine Buchhaltungsfrage, sondern eine über die Aussagekraft jeder Zahl, die daraus
entsteht — insbesondere für den Grow-Vergleich (§42), dessen ganzer Zweck die Frage ist:
„Welche Änderung hat tatsächlich etwas gebracht?"

**A — Hardware dem Grow zuschlagen, in dem sie gekauft wurde.** Der erste Grow kostet
340 EUR, der zweite 40 EUR. Ein Vergleich der beiden zeigt dann vor allem, wann jemand
eingekauft hat. Die teuerste Zahl im Bericht hat mit dem Grow nichts zu tun.

**B — Hardware weglassen.** Dann ist „was hat mein Grow gekostet" um den grössten Posten
zu klein, und die Anlage kommt in keiner Auswertung vor. Verschweigen ist keine Antwort.

**C — Abschreiben über eine erwartete Lebensdauer.** Fachlich richtig und der Weg jedes
Betriebs. Er verlangt aber eine Zahl, die niemand kennt: über wie viele Grows hält diese
Lampe? Wer 20 rät, halbiert den Anteil gegenüber dem, der 10 rät — und diese Schätzung
multipliziert sich danach durch jeden Bericht und jeden Vergleich. Eine erfundene Zahl, die
sich als Präzision ausgibt.

**D — Hardware gehört der Anlage, und die Auswertung zeigt zwei Zahlen.**

## Entscheidung

**D.**

1. Ein Kostenposten hat `grow_id`, und `NULL` heisst: **gehört der Anlage, nicht einem
   Grow**. Für Hardware ist das der Normalfall.
2. `GET /costs/summary` antwortet mit **zwei getrennten Summen**: `grow_total` (was in
   diesem Grow verbraucht wurde, inklusive Strom) und `installation_total` (was die Anlage
   gekostet hat). **Es gibt keine gemeinsame Summe** — sie wäre die Zahl, die niemand
   deuten kann, und genau die wollte diese Entscheidung verhindern.
3. Wer Hardware trotzdem einem Grow zuordnen will, kann das (`grow_id` setzen) — etwa ein
   Zubehör, das nur für dieses Experiment gekauft wurde. Der Weg ist offen, aber nicht der
   Standard.
4. Abschreibung gibt es **nicht**. Kommt sie später, dann als ausdrückliche Angabe am
   Posten („über N Grows") und nicht als Voreinstellung — geraten wird nichts.

### Strom wird nicht von Hand erfasst

`category = electricity` ist **verboten** (422). Strom wird aus der Geräte-Zeitreihe
gerechnet (WP-029a, Spec §39). Ein Posten „Strom 31 EUR" neben der gerechneten Zahl wären
zwei Wahrheiten über dieselbe Sache, und die Auswertung müsste entscheiden, welche gilt —
oder beide addieren. Die Fehlermeldung sagt, wo die Zahl herkommt, statt nur abzulehnen.

### Eine Währung für die Installation

`MOTHERPLANT_CURRENCY` (Standard `EUR`), nicht je Posten. Mehrere Währungen in einer Summe
brauchen Kurse, Kurse brauchen einen Zeitpunkt und eine Quelle — und Local First (§1)
heisst, dass keine Kernfunktion an einem Kursdienst hängt. Eine Anlage steht an einem Ort
(ADR-0001) und kauft in einer Währung.

## Folgen

- Der Grow-Report (§41) und der Vergleich (§42) rechnen mit `grow_total`. Die Anlage
  erscheint daneben, nie darin.
- „Kosten pro Gramm" (eine naheliegende künftige Kennzahl) ist damit über Grows hinweg
  vergleichbar, weil kein Einkaufszeitpunkt sie verzerrt.
- Wer die Anlage über die Zeit umlegen will, hat alle Daten dafür — Kaufdatum, Betrag,
  Anzahl der Grows —, aber die Plattform tut es nicht von selbst.
