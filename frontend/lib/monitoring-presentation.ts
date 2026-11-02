import type { Monitoring } from "./api.ts";

/** Missing information must never produce an all-clear, even if the API says ok. */
export function monitoringPresentation(data: Monitoring | null, failed = false) {
  const quantities = data?.quantities ?? [];
  const auffaellig = quantities.filter((item) => ["above", "below"].includes(item.state));
  const passend = quantities.filter((item) => item.state === "ok");
  const luecken = quantities.filter(
    (item) => !["ok", "above", "below"].includes(item.state),
  );
  const vollstaendig = !!data?.phase.name && quantities.length > 0 && luecken.length === 0;
  const titel = failed
    ? "Die Verbindung ist unterbrochen"
    : auffaellig.length
      ? auffaellig.length === 1
        ? "Ein Messwert liegt außerhalb des Sollbereichs."
        : "Mehrere Messwerte liegen außerhalb des Sollbereichs."
      : vollstaendig
        ? "Alle gemessenen Werte liegen im Soll."
        : "Die Einschätzung ist noch nicht vollständig.";
  return { auffaellig, passend, luecken, vollstaendig, titel };
}
