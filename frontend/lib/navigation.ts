/** Known application destinations: return links never leave the application. */
export const ROUTES: Record<string, { title: string; home: string }> = {
  "/": { title: "Grow", home: "/" },
  "/grow": { title: "Grow", home: "/grow" },
  "/phase-templates": { title: "Phasenvorlagen", home: "/grow" },
  "/timeline": { title: "Timeline", home: "/timeline" },
  "/camera": { title: "Kamera", home: "/camera" },
  // Alte Adresse, leitet auf /setup?bereich=grow um (WP-514). Bleibt in der Tabelle aus
  // demselben Grund wie /firmware und /zielbereiche.
  "/grows": { title: "Grow verwalten", home: "/mehr" },
  "/mehr": { title: "Mehr", home: "/mehr" },
  "/charts": { title: "Klimaverlauf", home: "/" },
  "/ueberwachung": { title: "Klima", home: "/grow" },
  // Alte Adresse, leitet auf /alerts um (WP-314). Bleibt in der Tabelle aus demselben
  // Grund wie /firmware und /zielbereiche.
  "/analyse": { title: "Alarme", home: "/" },
  "/alerts": { title: "Alarme", home: "/" },
  "/vergleich": { title: "Reports & Vergleiche", home: "/" },
  "/bilder": { title: "Aufnahmen", home: "/camera" },
  // Alte Adresse, leitet auf /setup?bereich=grow um (WP-305/WP-307, Ziel seit WP-514
  // direkt dort statt über /grows). Bleibt in der Tabelle aus demselben Grund wie
  // /firmware weiter unten.
  "/zielbereiche": { title: "Grow verwalten", home: "/mehr" },
  "/setup": { title: "Einstellungen", home: "/mehr" },
  "/start": { title: "Neuen Grow starten", home: "/mehr" },
  "/devices": { title: "Geräte", home: "/devices" },
  "/knoten": { title: "Knoten", home: "/mehr" },
  // Alte Adresse, leitet auf /knoten um (WP-200). Bleibt in der Tabelle, damit ein
  // Rueckverweis darauf nicht als "nicht zur Anwendung gehoerig" abgewiesen wird.
  "/firmware": { title: "Knoten", home: "/mehr" },
  "/setup/node": { title: "Knoten einrichten", home: "/knoten" },
  "/automations": { title: "Regeln", home: "/mehr" },
  "/ai-modus": { title: "Klima-Automatik", home: "/mehr" },
  "/digital-twin": { title: "Erfahrung", home: "/mehr" },
  "/kosten": { title: "Energie & Kosten", home: "/mehr" },
  "/audit": { title: "Timeline", home: "/timeline" },
};
const BASE = "https://companion.invalid";
export function setupTitle(area: string | null): string {
  const titles: Record<string, string> = {
    overview: "Einrichtungsstatus",
    grow: "Grow",
    hardware: "Sensoren & Kameras",
    safety: "Sicherheitsgrenzen",
    benachrichtigungen: "Benachrichtigungen",
    system: "Systemeinstellungen",
  };
  return titles[area ?? ""] ?? "Einstellungen";
}
export function appUrl(value: string | null): URL | null {
  if (
    !value ||
    !value.startsWith("/") ||
    value.startsWith("//") ||
    value.includes("\\") ||
    value.length > 4000
  )
    return null;
  try {
    const url = new URL(value, BASE);
    return url.origin === BASE && ROUTES[url.pathname] ? url : null;
  } catch {
    return null;
  }
}
/**
 * Ob eine Seite gerade als Detailseite gilt — mit Rückweg.
 *
 * Die meisten Seiten sind es statisch (`ROUTES[path].home !== path`). `/devices` ist
 * eine Ausnahme: es ist zugleich ein eigener Reiter der Hauptnavigation **und** über
 * "Mehr" → "Schaltbare Geräte" verlinkt. Ohne `from` bleibt es ein Reiter (kein
 * Rückweg, genau wie "/", "/timeline" & Co.) — mit einem gültigen, abweichenden `from`
 * (von diesem einen Link gesetzt) wird derselbe Aufruf zur Detailseite mit "Zurück zu
 * Mehr". Sonst müsste jede über die Hauptnavigation erreichbare Seite entweder für
 * immer ohne Rückweg bleiben oder immer einen zeigen, selbst beim direkten Klick auf
 * den Reiter.
 */
export function isDetail(path: string, from?: string | null): boolean {
  if (!ROUTES[path]) return false;
  if (ROUTES[path]!.home !== path) return true;
  const fromUrl = appUrl(from ?? null);
  return !!fromUrl && fromUrl.pathname !== path;
}
export function contextualHref(destination: string, current: string): string {
  const to = appUrl(destination);
  const from = appUrl(current);
  if (!to || !from || !isDetail(to.pathname) || to.pathname === from.pathname)
    return destination;
  // Keep a short, reload-safe return chain without unbounded nested URLs.
  if (current.length > 1800) from.searchParams.delete("from");
  to.searchParams.set("from", `${from.pathname}${from.search}${from.hash}`);
  return `${to.pathname}${to.search}${to.hash}`;
}
export function returnDestination(current: string): string {
  const url = appUrl(current);
  const from = appUrl(url?.searchParams.get("from") ?? null);
  if (from && from.pathname !== url?.pathname)
    return `${from.pathname}${from.search}${from.hash}`;
  return ROUTES[url?.pathname ?? ""]?.home ?? "/";
}
export function navigationHome(current: string): string {
  let url = appUrl(current);
  if (url?.pathname === "/setup" && url.searchParams.get("bereich") === "grow")
    return "/grow";
  if (url?.pathname === "/ueberwachung") return "/grow";
  if (url?.pathname === "/phase-templates") return "/grow";
  if (url?.pathname === "/devices" && url.searchParams.has("geraet")) return "/devices";
  const seen = new Set<string>();
  while (url && !seen.has(url.pathname)) {
    seen.add(url.pathname);
    if (!isDetail(url.pathname, url.searchParams.get("from"))) return url.pathname;
    const from = appUrl(url.searchParams.get("from"));
    if (!from) return ROUTES[url.pathname]?.home ?? "/";
    url = from;
  }
  return ROUTES[appUrl(current)?.pathname ?? ""]?.home ?? "/";
}
