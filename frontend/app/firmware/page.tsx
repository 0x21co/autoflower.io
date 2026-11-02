import { redirect } from "next/navigation";

/**
 * `/firmware` gibt es seit WP-200 nicht mehr als eigene Seite (WP-200).
 *
 * **Warum eine Umleitung und kein Loeschen.** Die Adresse steht in Lesezeichen, in
 * `docs/BENUTZERHANDBUCH.md` und in aelteren Journal-Eintraegen. Ein 404 dort waere ein
 * Fehler ohne Grund; die Seite ist nicht verschwunden, sie heisst nur anders — „Firmware"
 * war der Name der Technik, „Knoten" ist der Name der Sache.
 *
 * Firmware-Versionen liegen dort als eigener Reiter.
 */
export default function FirmwareRedirect() {
  redirect("/knoten");
}
