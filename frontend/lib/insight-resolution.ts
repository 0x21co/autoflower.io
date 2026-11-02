/**
 * Texte fuer den gefuehrten Insights-Durchgang (WP-353).
 *
 * Sie bleiben absichtlich allgemein genug, um keine Diagnose oder Geraeteantwort zu
 * erfinden. Die konkreten Zahlen und Belege kommen weiterhin aus dem jeweiligen
 * Alert-/Recommendation-/Forecast-/Insight-Vertrag.
 */
export type ResolutionKind = "alert" | "recommendation" | "forecast" | "night" | "insight";

export const RESOLUTION_STEPS = ["Verstehen", "Prüfen", "Lösen"] as const;

const CHECKS: Record<ResolutionKind, { question: string; reason: string }> = {
  alert: {
    question: "Ist der gemeldete Zustand vor Ort noch vorhanden?",
    reason:
      "Vergleiche den betroffenen Sensor oder das Gerät mit der Meldung. So trennen wir ein aktuelles Problem von einem bereits vergangenen Zustand.",
  },
  recommendation: {
    question: "Passt die vorgeschlagene Maßnahme zu deiner Anlage?",
    reason:
      "Prüfe erwarteten Effekt und mögliches Risiko. Erst danach entscheidest du, ob die Empfehlung ausgeführt oder verworfen wird.",
  },
  forecast: {
    question: "Setzt sich der angezeigte Trend gerade fort?",
    reason:
      "Vergleiche den aktuellen Wert mit dem jüngsten Verlauf. Eine Prognose ist ein Frühhinweis, noch kein eingetretenes Problem.",
  },
  night: {
    question: "War der Anstieg auch in der letzten Nacht erkennbar?",
    reason:
      "Ein wiederkehrendes Muster ist aussagekräftiger als eine einzelne Nacht. Prüfe deshalb zuerst den jüngsten Verlauf.",
  },
  insight: {
    question: "Passt diese Beobachtung zu deinem Grow?",
    reason:
      "Vergleiche die Aussage mit den Belegen und deiner Beobachtung vor Ort. Korrelation ist noch keine Ursache.",
  },
};

export function resolutionCheck(kind: ResolutionKind) {
  return CHECKS[kind];
}
