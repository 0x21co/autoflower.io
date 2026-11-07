"use client";

import { useSyncExternalStore } from "react";
import { useSprache } from "@/lib/i18n";
import {
  STANDARD_FARBSCHEMA,
  abonniereFarbschema,
  aktuellesFarbschema,
  setzeFarbschema,
  type Farbschema as FarbschemaName,
} from "@/lib/theme";

const NAMEN: { wert: FarbschemaName; label: string }[] = [
  { wert: "graphit", label: "Graphit" },
  { wert: "nachtwald", label: "Nachtwald" },
];

/**
 * Umschalter für das Farbschema (WP-565). Gleiche Bauform wie die Sprachwahl
 * (`.lang-switch`), damit er neben ihr nicht wie ein Fremdkörper wirkt.
 *
 * Der Wert wird nicht in React gehalten, sondern aus `data-theme` am `<html>`-Element
 * gelesen: das Skript im Kopf hat es vor dem ersten Zeichnen gesetzt. Das Server-HTML kennt
 * die Wahl des Browsers nicht und zeigt deshalb den Standard; nach dem Einhängen springt die
 * Anzeige auf den echten Wert.
 */
export function Farbschema() {
  const { t } = useSprache();
  const aktiv = useSyncExternalStore(
    abonniereFarbschema,
    aktuellesFarbschema,
    () => STANDARD_FARBSCHEMA,
  );

  return (
    <div className="language-choice">
      <div className="lang-switch theme-switch" role="group" aria-label={t("Farbschema")}>
        {NAMEN.map(({ wert, label }) => (
          <button
            key={wert}
            type="button"
            aria-pressed={aktiv === wert}
            onClick={() => setzeFarbschema(wert)}
          >
            {label}
          </button>
        ))}
      </div>
    </div>
  );
}
