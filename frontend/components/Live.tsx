"use client";

import type { LiveStatus } from "@/lib/hooks";
import { time } from "@/lib/format";
import { T } from "@/lib/i18n";

/**
 * Verbindungszustand des Echtzeit-Sockets.
 *
 * **Warum das angezeigt wird:** eine Ansicht, die stillschweigend alte Werte zeigt, ist
 * schlimmer als eine, die „nicht verbunden" sagt. Bei einem Grow-Dashboard ist das kein
 * Komfort — wer glaubt, 24 °C zu sehen, während in der Box 34 °C stehen, greift nicht
 * ein.
 *
 * Beruhigend gemeint ist die Anzeige ausdrücklich nicht: `live` steht klein und grau,
 * `offline` fällt auf. Ein Zustand, der gut ist, braucht keine Aufmerksamkeit.
 *
 * Auch bei `offline` bleibt die Ansicht brauchbar: die Abfrage läuft weiter, nur
 * langsamer (siehe `useLiveData`). Der Hinweis erklärt darum die Verzögerung, er warnt
 * nicht vor Datenverlust.
 */
export function LiveBadge({
  status,
  lastEventAt,
}: {
  status: LiveStatus;
  lastEventAt: string | null;
}) {
  if (status === "live") {
    return (
      <span
        className="row small muted"
        title={
          lastEventAt
            ? `Letztes Ereignis ${time(lastEventAt)}`
            : "Verbunden — noch kein Ereignis"
        }
      >
        <span className="dot ok" />
        live
      </span>
    );
  }

  if (status === "connecting") {
    return (
      <span className="row small muted" title="Echtzeit-Verbindung wird aufgebaut">
        <span className="dot" />
        <T>Verbindung wird hergestellt …</T>
      </span>
    );
  }

  return (
    <span
      className="row small"
      style={{ color: "var(--warn)" }}
      title="Keine Echtzeit-Verbindung. Die Seite fragt weiter ab, nur langsamer — die Werte sind bis zu einigen Sekunden alt."
    >
      <span className="dot degraded" />
      <T>nicht verbunden</T>
    </span>
  );
}
