export type TargetBand = { quantity: string; min: string; target: string; max: string };
export function bandsFrom(targets: Record<string, Record<string, number>>): TargetBand[] {
  return Object.entries(targets).map(([quantity, band]) => ({
    quantity,
    min: band.min === undefined ? "" : String(band.min),
    target: band.target === undefined ? "" : String(band.target),
    max: band.max === undefined ? "" : String(band.max),
  }));
}
/** Blank values stay unset; malformed numbers must never silently remove a target. */
export function phasePayload(
  bands: readonly TargetBand[],
  days: string,
):
  | { error: string; value?: never }
  | {
      error?: never;
      value: {
        planned_days: number | null;
        targets: Record<string, Record<string, number>>;
      };
    } {
  const duration = days.trim() === "" ? null : Number(days);
  if (duration !== null && (!Number.isInteger(duration) || duration < 1))
    return { error: "Die Dauer muss eine ganze Zahl größer als null sein." };
  const targets: Record<string, Record<string, number>> = {};
  for (const band of bands) {
    const values: Record<string, number> = {};
    for (const field of ["min", "target", "max"] as const) {
      if (band[field].trim() === "") continue;
      const number = Number(band[field]);
      if (!Number.isFinite(number))
        return { error: "Bitte gib gültige Zahlen für die Zielbereiche ein." };
      values[field] = number;
    }
    if (
      (values.min !== undefined && values.max !== undefined && values.min > values.max) ||
      (values.min !== undefined &&
        values.target !== undefined &&
        values.target < values.min) ||
      (values.max !== undefined &&
        values.target !== undefined &&
        values.target > values.max)
    )
      return { error: "Minimum, Ziel und Maximum müssen aufsteigend angeordnet sein." };
    if (Object.keys(values).length) targets[band.quantity] = values;
  }
  return { value: { planned_days: duration, targets } };
}

/**
 * Anzeigename einer Phase: die Standard-Seed-Phasen (`backend/core/seed.py`) heissen
 * intern englisch (`seedling`, `vegetative`, `flowering`, `late_flower`, `drying`) —
 * dieselben Namen stehen historisch schon in bestehenden Datenbanken und werden vom
 * Automation-Code an Textstellen verglichen (`name == "flowering"`), dürfen also nicht
 * umbenannt werden. Frei benannte Phasen bleiben unverändert; nur die bekannten
 * Standardnamen bekommen eine deutsche Anzeige, die durch `<T>`/`t()` auch wieder auf
 * Englisch geht (WP-425: vorher tauchten `late_flower`/`drying` unübersetzt und damit
 * sprachlich gemischt neben den deutschen Namen auf).
 */
const PHASE_LABEL: Record<string, string> = {
  seedling: "Sämling",
  vegetative: "Wachstum",
  flowering: "Blüte",
  late_flower: "Spätblüte",
  drying: "Trocknung",
};

export function phaseLabel(name: string): string {
  return PHASE_LABEL[name] ?? name;
}
