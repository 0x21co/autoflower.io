import { redirect } from "next/navigation";

/**
 * `/analyse` gibt es seit WP-314 nicht mehr als eigene Seite.
 *
 * **Warum eine Umleitung und kein Löschen.** Dieselbe Begründung wie bei `/firmware` →
 * `/knoten` (WP-200) und `/zielbereiche` → `/grows` (WP-305/WP-307): die Adresse steht
 * in Lesezeichen, ein 404 dort wäre ein Fehler ohne Grund.
 *
 * **Warum die Seite überhaupt wegfällt.** Sie hatte zwei Reiter: "Alarme" (identisch
 * mit der eigenständigen Seite `/alerts`, siehe deren Kopfkommentar) und "Datenfluss"
 * (`components/Datenfluss.tsx`, entfernt). Der Menüpunkt "Systemzustand", der hierher
 * führte, ist auf Benutzerwunsch ebenfalls entfernt: sein einziger eigener Inhalt — die
 * Liste, welche Sensoren an einem Knoten hängen — steht jetzt direkt bei den Sensoren
 * (`SensorRow` in `app/setup/page.tsx`, Zeile "Am selben Knoten:"); der Rest (Broker-
 * Zähler, 24-Stunden-Balken je Knoten) deckt sich mit dem, was "Alle Messwerte"
 * (`/ueberwachung`) je Sensor bereits zeigt (`components/Verlauf.tsx`, dieselben
 * Funktionen, aus `Datenfluss.tsx` übernommen). Mit nur noch einem verbleibenden
 * Reiter ("Alarme") ist ein Reiter allein keine Navigation mehr — derselbe Grund, aus
 * dem das frühere "Protokoll"-Reiter hier schon vor WP-137 entfernt wurde.
 */
export default function AnalyseRedirect() {
  redirect("/alerts");
}
