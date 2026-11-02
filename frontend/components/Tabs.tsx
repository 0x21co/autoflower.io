"use client";

import { usePersistentState } from "@/lib/hooks";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { T } from "@/lib/i18n";

/**
 * Bereiche einer Seite (WP-077).
 *
 * Entstanden auf `/setup` (WP-075) und dort als Einzelfall gebaut. Mit WP-077 ist es das
 * Muster fuer **jede** Ansicht, die mehrere getrennte Aufgaben erledigt — darum liegt es
 * hier und nicht in einer Seite.
 *
 * **Wann Reiter richtig sind, und wann nicht.** Sie teilen eine Seite in Aufgaben, die
 * unabhaengig voneinander erledigt werden: Wer ein Timelapse ansieht, vergleicht in
 * diesem Moment keine zwei Tage. Sie sind **falsch** fuer einen Ablauf, dessen Schritte
 * aufeinander folgen (erst Grows waehlen, dann Kennzahlen lesen) — dort versteckt ein
 * Reiter den naechsten Schritt, statt zu ordnen. Und sie sind falsch fuer eine Seite mit
 * genau einer Aufgabe; dort waeren sie Verpackung ohne Inhalt.
 *
 * Die Wahl liegt in `localStorage` und **nicht in der Adresse** — dieselbe Entscheidung
 * wie bei der Grow-Auswahl (`components/GrowPicker.tsx`): ein Tablet an der Wand soll
 * nach einem Neustart dort stehen, wo es stand, ohne dass jemand eine URL setzt.
 */
export interface BereichDef<T extends string> {
  key: T;
  label: string;
  /** Zahl am Reiter — fuer offene Punkte, die Aufmerksamkeit brauchen. Null blendet sie aus. */
  badge?: number | null;
  /**
   * Reiter existiert, ist aber **nicht anklickbar** — durchgestrichen in der Markenfarbe
   * (WP-109). Fuer Funktionen, die ohne eigene Geraete nichts tun koennen (Geraete-
   * Schaltpanel) — derselbe Fall wie AI-Modus in der Seitenleiste, nur als Reiter statt
   * als Menuepunkt. `title` traegt die Begruendung als Tooltip.
   */
  gesperrt?: string;
}

/**
 * Der normale Fall: reines `localStorage`, keine Adresse. Ruft bewusst kein
 * `useSearchParams()` auf — das zwingt eine Seite laut Next.js-Doku hinter eine
 * Suspense-Grenze und macht sie vollstaendig dynamisch, ein Preis, den nur die Seiten
 * zahlen sollten, die tatsaechlich einen Reiter verlinken wollen (`useBereichMitUrl`).
 * Bei den Seiten ohne `erlaubt` war das bisher ein ungenutzter Nebeneffekt.
 */
export function useBereich<T extends string>(
  speicherKey: string,
  vorgabe: T,
): [T, (naechster: T) => void] {
  const [gemerkt, merke] = usePersistentState<T | null>(speicherKey, null);
  return [gemerkt ?? vorgabe, merke];
}

/**
 * Wie `useBereich`, aber der gewaehlte Reiter steht zusaetzlich in der Adresse
 * (`?bereich=…`) — fuer Seiten, auf die verlinkt werden soll, direkt zu einem Reiter.
 * Braucht `useSearchParams()`, darum nur hier und nicht im Normalfall oben.
 */
export function useBereichMitUrl<T extends string>(
  speicherKey: string,
  vorgabe: T,
  erlaubt: readonly T[],
): [T, (naechster: T) => void] {
  const [gemerkt, merke] = usePersistentState<T | null>(speicherKey, null);
  const params = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  const requested = params.get("bereich") as T | null;
  const active =
    requested && erlaubt.includes(requested) ? requested : (gemerkt ?? vorgabe);
  return [
    active,
    (next) => {
      merke(next);
      const query = new URLSearchParams(params.toString());
      query.set("bereich", next);
      router.replace(`${pathname}?${query.toString()}`, { scroll: false });
    },
  ];
}

export function Tabs<T extends string>({
  bereiche,
  aktiv,
  onWaehle,
  label,
}: {
  bereiche: readonly BereichDef<T>[];
  aktiv: T;
  onWaehle: (naechster: T) => void;
  /** Beschriftung fuer Screenreader — sagt, *wovon* das hier die Bereiche sind. */
  label: string;
}) {
  return (
    <nav className="tabs" aria-label={label}>
      {bereiche.map((eintrag) =>
        eintrag.gesperrt !== undefined ? (
          <span key={eintrag.key} className="tab tab-gesperrt" title={eintrag.gesperrt}>
            <T>{eintrag.label}</T>
          </span>
        ) : (
          <button
            key={eintrag.key}
            className={eintrag.key === aktiv ? "tab active" : "tab"}
            aria-current={eintrag.key === aktiv ? "page" : undefined}
            onClick={() => onWaehle(eintrag.key)}
          >
            <T>{eintrag.label}</T>
            {eintrag.badge != null && eintrag.badge > 0 && (
              <span className="tab-badge">{eintrag.badge}</span>
            )}
          </button>
        ),
      )}
    </nav>
  );
}
