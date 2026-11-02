/**
 * Sprachliche Aufbereitung gelernter Gerätewirkungen (WP-377).
 *
 * Reine Funktionen, getrennt von `app/digital-twin/page.tsx` — nur so lassen sich die
 * Qualitätsstufen und Sätze als Companion-Test (`tests/digital-twin.test.mjs`) prüfen, ohne
 * React zu rendern (Muster wie `lib/insight-resolution.ts`, WP-358).
 */
import type { DigitalTwinLearnResult, TwinEffectModel } from "./api";

export const UNITS: Record<string, string> = {
  temperature: "°C",
  humidity: "Prozentpunkte",
  vpd: "kPa",
};

export const ARTICLES: Record<string, string> = {
  temperature: "die Temperatur",
  humidity: "die Luftfeuchte",
  vpd: "den VPD",
};

/** Sprachliche Qualitätsstufe statt Rohwerten (`ERFAHRUNG_UX_KONZEPT.md`, Abschnitt 5). */
export type Quality =
  | "erste-tendenz"
  | "wird-belastbarer"
  | "belastbar"
  | "widerspruechlich";

export const QUALITY_LABEL: Record<Quality, string> = {
  "erste-tendenz": "Erste Tendenz",
  "wird-belastbarer": "Wird belastbarer",
  belastbar: "Belastbare Erfahrung",
  widerspruechlich: "Widersprüchliche Wirkung",
};

/**
 * Widersprüchlich, wenn die Unsicherheit die Wirkung selbst übersteigt — dann ist nicht
 * einmal die Richtung verlässlich. Sonst folgt die Stufe aus `confidence`
 * (Stichprobenzahl + relative Unsicherheit, `ai/digital_twin.py::_confidence`) und der
 * Stichprobenzahl über der Mindestzahl.
 */
export function quality(model: TwinEffectModel, minimumSamples: number): Quality {
  if (Math.abs(model.effect_per_10_output) <= model.uncertainty_per_10_output) {
    return "widerspruechlich";
  }
  if (model.confidence >= 0.67) return "belastbar";
  if (model.samples > minimumSamples) return "wird-belastbarer";
  return "erste-tendenz";
}

export function directionSentence(model: TwinEffectModel): string {
  const article = ARTICLES[model.quantity] ?? model.quantity_label;
  if (Math.abs(model.effect_per_10_output) < 1e-9) {
    return `${model.device_name} verändert ${article} kaum`;
  }
  return model.effect_per_10_output < 0
    ? `${model.device_name} senkt ${article}`
    : `${model.device_name} erhöht ${article}`;
}

export function effectSentence(model: TwinEffectModel): string {
  const unit = UNITS[model.quantity] ?? "";
  const verb =
    Math.abs(model.effect_per_10_output) < 1e-9
      ? "veränderte sich kaum"
      : model.effect_per_10_output < 0
        ? "sank"
        : "stieg";
  const magnitude = Math.abs(model.effect_per_10_output).toFixed(2);
  return `Wenn ${model.device_name} um 10 Prozentpunkte erhöht wurde, ${verb} ${model.quantity_label.toLowerCase()} typischerweise um ${magnitude} ${unit}.`;
}

export function learnSummary(
  result: Pick<DigitalTwinLearnResult, "new" | "changed" | "removed">,
): string {
  const changedCount = result.new.length + result.changed.length + result.removed.length;
  if (changedCount === 0) {
    return "Keine neue bewertete Geräteaktion – Erfahrung ist unverändert.";
  }
  const parts: string[] = [];
  if (result.new.length) parts.push(`${result.new.length} neu`);
  if (result.changed.length) parts.push(`${result.changed.length} verändert`);
  if (result.removed.length)
    parts.push(
      `${result.removed.length} entfernt, weil die Datengrundlage nicht mehr ausreicht`,
    );
  return `${changedCount} Wirkungsmodelle betroffen: ${parts.join(", ")}.`;
}
