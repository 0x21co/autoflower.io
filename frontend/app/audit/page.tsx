import { redirect } from "next/navigation";

/**
 * `/audit` gibt es seit WP-441 nicht mehr als eigene Seite (der Reiter „Geräteaktionen“ der
 * Timeline, seit WP-496 wieder entfernt — das Protokoll je Gerät steht stattdessen unter
 * `/devices` bei dem jeweiligen Gerät). Die Adresse bleibt als Weiterleitung, damit
 * Lesezeichen nicht ins Leere laufen (wie `/firmware`, `/analyse`, `/zielbereiche`).
 */
export default function AuditRedirect() {
  redirect("/timeline");
}
