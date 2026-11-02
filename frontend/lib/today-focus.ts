import { buildAcknowledgementMap, isAcknowledged } from "./acknowledgement.ts";
import type { Acknowledgement, Alert, Insight, Recommendation } from "./api.ts";

/**
 * Was auf der Startseite ("Heute") an erster Stelle steht — noch offene Warnungen vor
 * einer umsetzbaren Empfehlung vor blossem Beobachten (WP-318). Dieselbe Rangfolge wie
 * auf `/insights` (Alarme, dann Empfehlungen, dann Insights), nur auf einen einzelnen
 * Eintrag statt einer vollstaendigen Liste verdichtet.
 *
 * Bewusst ohne Prognosen (WP-243/Forecast): eine Prognose ist eine spaeter zu pruefende
 * Aussage, kein "das solltest du heute tun" — sie gehoert auf `/insights`, nicht in die
 * eine Sache, die die Startseite hervorhebt.
 */
export type TodayFocus =
  | { kind: "alert"; alert: Alert }
  | { kind: "recommendation"; recommendation: Recommendation }
  | { kind: "insight"; insight: Insight }
  | { kind: "none" };

export function pickTodayFocus(input: {
  alerts: Alert[] | null;
  recommendations: Recommendation[] | null;
  insights: Insight[] | null;
  /** Akzeptierte Probleme (WP-380a) — ein akzeptierter Eintrag hebt sich hier nicht
   * mehr rot ab, bleibt aber auf `/insights` weiterhin sichtbar. `undefined`/`null`
   * verhält sich wie „noch nichts akzeptiert" (z. B. während des ersten Ladens). */
  acknowledgements?: Acknowledgement[] | null;
}): TodayFocus {
  const acknowledged = buildAcknowledgementMap(input.acknowledgements ?? null);

  const alert = (input.alerts ?? []).find(
    (item) => item.resolved_at === null && !isAcknowledged(acknowledged, "alert", item.id),
  );
  if (alert) return { kind: "alert", alert };

  const recommendation = (input.recommendations ?? []).find(
    (item) =>
      item.status === "new" && !isAcknowledged(acknowledged, "recommendation", item.id),
  );
  if (recommendation) return { kind: "recommendation", recommendation };

  const insight = (input.insights ?? []).find(
    (item) =>
      item.resolved_at === null &&
      !isAcknowledged(acknowledged, "insight", item.id, item.occurrences),
  );
  if (insight) return { kind: "insight", insight };

  return { kind: "none" };
}
