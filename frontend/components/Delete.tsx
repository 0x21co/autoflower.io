"use client";

import { useState } from "react";
import { ApiError } from "@/lib/api";
import { T } from "@/lib/i18n";

/**
 * Löschen in zwei Schritten — **die Rückfrage kommt vom Server**.
 *
 * Der Server antwortet auf ein Löschen mit Historie mit 409 und nennt, was verloren
 * ginge: „Sensor 'Canopy' hat Historie: 4 Messwerte. … Zum Stilllegen ohne Datenverlust:
 * PATCH mit {"enabled": false}." (WP-043).
 *
 * Diese Meldung wird **im Wortlaut** gezeigt, und erst danach erscheint der zweite
 * Knopf. Zwei Gründe:
 *
 * * Die Zahl stimmt. Ein selbstgebauter Warntext („Wirklich löschen?") kennt sie nicht,
 *   und 4 Messwerte sind ein Tippfehler, 40.000 sind ein Grow.
 * * Es gibt keine zweite Wahrheit. Ändert der Server die Regel — etwa weil eine weitere
 *   Tabelle mitfällt —, ändert sich die Anzeige mit.
 *
 * Ein Löschen **ohne** Historie geht beim ersten Klick durch. Wer sich vertippt hat und
 * einen leeren Sensor wieder loswerden will, soll nicht durch eine Rückfrage müssen, die
 * nichts schützt.
 */
export function DeleteButton({
  label,
  remove,
  onDone,
}: {
  label: string;
  /** `force` kommt vom zweiten Klick. */
  remove: (force: boolean) => Promise<void>;
  onDone: () => void;
}) {
  const [warning, setWarning] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const attempt = async (force: boolean) => {
    setBusy(true);
    setError(null);
    try {
      await remove(force);
      setWarning(null);
      onDone();
    } catch (thrown) {
      if (thrown instanceof ApiError && thrown.status === 409) {
        // Kein Fehler, sondern die Rückfrage: der Server sagt, was verloren ginge.
        setWarning(thrown.detail);
      } else {
        setError(
          thrown instanceof ApiError
            ? thrown.detail
            : thrown instanceof Error
              ? thrown.message
              : String(thrown),
        );
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {warning === null ? (
        <button className="ghost" disabled={busy} onClick={() => void attempt(false)}>
          {label}
        </button>
      ) : (
        <button
          className="delete-confirm"
          disabled={busy}
          onClick={() => void attempt(true)}
        >
          <T>Endgültig löschen</T>
        </button>
      )}
      {warning !== null && <p className="small delete-warning">{warning}</p>}
      {error !== null && <p className="notice error delete-warning">{error}</p>}
    </>
  );
}
