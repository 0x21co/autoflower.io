/**
 * Akzeptierte Probleme in Insights (WP-380a) — geteilte Logik zwischen `/insights`
 * (zeigt akzeptierte Probleme weiterhin, nur gedimmt) und `/` (blendet sie aus der
 * dramatischen Darstellung aus). Nicht dasselbe wie das in WP-372 entfernte
 * wirkungslose `acknowledged_at`.
 */
import type { Acknowledgement, AcknowledgementSubject } from "./api";

export function acknowledgementKey(kind: AcknowledgementSubject, id: string): string {
  return `${kind}:${id}`;
}

export type AcknowledgementMap = Map<string, Acknowledgement>;

export function buildAcknowledgementMap(
  entries: Acknowledgement[] | null,
): AcknowledgementMap {
  return new Map(
    (entries ?? []).map((entry) => [
      acknowledgementKey(entry.subject_kind, entry.subject_id),
      entry,
    ]),
  );
}

/**
 * Gilt eine gespeicherte Akzeptanz noch?
 *
 * Bei `alert`/`recommendation`/`forecast` reicht die Existenz der Kennung — eine neue
 * Auslösung bekommt ohnehin eine neue Kennung, gegen die keine Akzeptanz besteht. Nur
 * `insight` ist ein anhaltender Zustand mit derselben Kennung über viele Ereignisse
 * hinweg (`ai/insights.py::Insight`); dort gilt die Akzeptanz nur, solange
 * `occurrences` seit der Akzeptanz nicht gestiegen ist.
 */
export function isAcknowledged(
  map: AcknowledgementMap,
  kind: AcknowledgementSubject,
  id: string,
  currentOccurrences?: number,
): boolean {
  const entry = map.get(acknowledgementKey(kind, id));
  if (!entry) return false;
  if (kind !== "insight") return true;
  const snapshot = entry.state_snapshot.occurrences;
  return (
    typeof snapshot === "number" &&
    (currentOccurrences ?? Number.POSITIVE_INFINITY) <= snapshot
  );
}
