import { redirect } from "next/navigation";

/**
 * `/zielbereiche` gibt es seit WP-305/WP-307 nicht mehr als eigene Seite.
 *
 * **Warum eine Umleitung und kein Löschen.** Dieselbe Begründung wie bei `/firmware` →
 * `/knoten` (WP-200): die Adresse steht in Lesezeichen und Journal-Einträgen, ein 404
 * dort wäre ein Fehler ohne Grund. Die Seite ist nicht verschwunden — sie war ein
 * zweiter Weg zu einer Aufgabe, die "Grow verwalten" jetzt ebenfalls erledigt, und ein
 * zweiter Weg zu derselben Aufgabe war die eigentliche Verwirrung (Benutzerauftrag:
 * "Sehe ich das richtig, dass ich zu Zielbereiche einmal über Grow verwalten komme und
 * einmal über den Menüpunkt Zielbereiche? Wenn ja ist das natürlich Quatsch.").
 *
 * **Ziel seit WP-514 direkt `/setup?bereich=grow`**, nicht mehr über `/grows` — dort
 * lebt seither dieselbe Karte, und `/grows` selbst ist nur noch eine weitere Umleitung
 * (ein zusätzlicher Sprung dorthin wäre unnötig).
 */
export default function ZielbereicheRedirect() {
  redirect("/setup?bereich=grow");
}
