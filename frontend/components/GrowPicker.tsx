"use client";

import { api, type Grow } from "@/lib/api";
import { usePersistentState, usePolling } from "@/lib/hooks";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

/**
 * Auswahl des Grows.
 *
 * Die Wahl liegt in `localStorage`, nicht in der Adresse: ein Tablet an der Wand soll
 * nach einem Neustart denselben Grow zeigen, ohne dass jemand eine URL setzen muss.
 */
const STORAGE_KEY = "motherplant.grow";

export function useSelectedGrow(): {
  grows: Grow[];
  selected: string | null;
  select: (id: string) => void;
  error: string | null;
  loading: boolean;
  refresh: () => void;
} {
  const [stored, store] = usePersistentState<string | null>(STORAGE_KEY, null);
  // `usePolling` statt eines einmaligen `useEffect`: die Liste lud bis WP-065 genau
  // einmal beim Mounten und danach nie wieder — ein neu angelegter Grow blieb auf
  // jeder schon offenen Seite unsichtbar, bis jemand neu lud (Strg+R). 30s wie die
  // uebrige Ladefrequenz auf `/setup`, plus ein manuelles `refresh()` fuer den Moment
  // direkt nach dem Anlegen.
  const { data: grows, error, loading, refresh } = usePolling(() => api.grows(), 30_000);
  const list = grows ?? [];

  // Die Auswahl wird **abgeleitet**, nicht als Zustand gehalten: kennt die Liste den
  // gemerkten Grow nicht mehr — weil er geloescht wurde —, gilt der jüngste aktive.
  // Sonst zeigte die Oberflaeche dauerhaft auf etwas, das es nicht gibt.
  const known = list.find((grow) => grow.id === stored);
  const fallback = list.find((grow) => grow.status === "active") ?? list[0];
  const selected = known?.id ?? fallback?.id ?? null;

  return { grows: list, selected, select: store, error, loading, refresh };
}

/** Keep explicit Grow links stable while preserving the last selection for normal visits. */
export function useRoutedGrow() {
  const current = useSelectedGrow();
  const params = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  const requested = params.get("grow");
  const selected = current.grows.some((grow) => grow.id === requested)
    ? requested
    : current.selected;
  const select = (id: string) => {
    current.select(id);
    const next = new URLSearchParams(params.toString());
    next.set("grow", id);
    next.delete("messgroesse");
    next.delete("sensor");
    next.delete("ort");
    next.delete("geraet");
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  };
  return { ...current, selected, select };
}

export function GrowPicker({
  grows,
  selected,
  onSelect,
}: {
  grows: Grow[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  if (grows.length <= 1) return null;
  return (
    <select value={selected ?? ""} onChange={(event) => onSelect(event.target.value)}>
      {grows.map((grow) => (
        <option key={grow.id} value={grow.id}>
          #{String(grow.number).padStart(3, "0")} {grow.name}
        </option>
      ))}
    </select>
  );
}
