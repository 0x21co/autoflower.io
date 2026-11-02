import { redirect } from "next/navigation";

/**
 * `/grows` gibt es seit WP-514 nicht mehr als eigene Seite.
 *
 * **Warum eine Umleitung und kein Löschen.** Dieselbe Begründung wie bei `/zielbereiche` →
 * `/grows` (WP-305/WP-307) und `/firmware` → `/knoten` (WP-200): die Adresse steht in
 * Lesezeichen und Journal-Einträgen, ein 404 dort wäre ein Fehler ohne Grund. Direkter
 * Benutzerauftrag: „Mehr" → „Grow verwalten" soll direkt bei Phasen/Zonen/Lichtplan
 * landen (`/setup?bereich=grow`) statt über diese Zwischenseite — Name, Zielbereiche und
 * Abschliessen/Löschen sind dorthin mitgewandert, damit nichts über diesen Weg
 * unerreichbar wird.
 */
export default function GrowsRedirect() {
  redirect("/setup?bereich=grow");
}
