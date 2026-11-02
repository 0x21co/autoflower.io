import type { NextConfig } from "next";

/**
 * Die Oberflaeche spricht das Backend ueber `/api` an — im Browser, nicht im Server.
 *
 * Der Umweg ueber einen Rewrite hat einen Grund: der Browser des Benutzers kennt den
 * Backend-Container nicht. Auf dem Hub laeuft beides hinter derselben Adresse, und in
 * der Entwicklung soll es sich genauso verhalten — sonst funktioniert etwas lokal, das
 * im Betrieb nicht funktioniert.
 */
const backend = process.env.MOTHERPLANT_API_URL ?? "http://backend:8000";

/**
 * Adressen, unter denen der Entwicklungs-Server seine eigenen Dateien ausliefern darf.
 *
 * **Ohne diese Liste ist die Anlage im Heimnetz unbedienbar** (WP-067): Next.js blockiert
 * seit Version 15 das Nachladen von `/_next/static/...` und `/_next/hmr`, wenn die Seite
 * unter einer anderen Adresse als `localhost` aufgerufen wird. Die Seite wird dann noch
 * serverseitig gerendert und **sieht vollstaendig aus**, aber React startet im Browser
 * nie: Eingabefelder nehmen Text an (rohes HTML), nur bekommt die Anwendung davon nichts
 * mit — Knoepfe bleiben dauerhaft ausgegraut, nichts laedt nach. Der Fehler steht als
 * Warnung im Log des Containers und **nicht** in der Oberflaeche.
 *
 * Genau dieser Zugriff ist der dokumentierte Normalfall, kein Sonderfall: die Anlage
 * laeuft auf einem Hub (Raspberry Pi, Spec §5) und wird vom Handy oder Tablet im selben
 * Netz bedient (BENUTZERHANDBUCH A.5). Die Vorgabe deckt darum die privaten
 * Netzbereiche nach RFC 1918 und mDNS-Namen (`raspberrypi.local`) ab — wer eine andere
 * Adresse braucht, ergaenzt sie ueber `MOTHERPLANT_DEV_ORIGINS` (kommagetrennt), statt
 * die Datei zu aendern.
 *
 * Betrifft nur den Entwicklungs-Server. Im Produktivbetrieb (`next start`, TLS-Proxy
 * nach ADR-0017) ist die Einstellung wirkungslos.
 */
const devOrigins = [
  "192.168.*.*",
  "10.*.*.*",
  // RFC 1918 reicht von 172.16 bis 172.31 — einzeln aufgezaehlt statt `172.*.*.*`,
  // damit nicht nebenbei oeffentliche Adressen aus 172.0–172.15 und 172.32–172.255
  // miterlaubt werden.
  ...Array.from({ length: 16 }, (_, index) => `172.${16 + index}.*.*`),
  "*.local",
  ...(process.env.MOTHERPLANT_DEV_ORIGINS?.split(",")
    .map((origin) => origin.trim())
    .filter(Boolean) ?? []),
];

const config: NextConfig = {
  reactStrictMode: true,
  /**
   * Fuer den Produktivbau (`docker/Dockerfile.frontend`, WP-180).
   *
   * `next build` legt damit unter `.next/standalone` einen fertigen Server samt der
   * tatsaechlich benutzten Abhaengigkeiten ab. Ohne das muesste das ganze `node_modules`
   * ins Laufzeit-Image — rund 400 MB fuer eine Anwendung, die einen Bruchteil davon
   * anfasst.
   *
   * **Auf `next dev` hat die Einstellung keine Wirkung.** Die Entwicklung laeuft
   * unveraendert weiter.
   */
  output: "standalone",
  allowedDevOrigins: devOrigins,
  experimental: {
    // **Ueber der laengsten planmaessigen Funkstille, nicht nur "hoch genug".** Die
    // Live-Ansicht einer Kamera an einem entfernten Edge Node (WP-261, ADR-0030) haelt
    // die Antwort vom Backend offen und liefert bis zu 60s lang kein einziges Byte — der
    // Node erfaehrt erst beim naechsten Konfigurationsabruf (hoechstens einmal pro
    // Minute), dass jemand zusieht. Next.js' eingebauter Rewrite-Proxy bricht eine
    // inaktive Verbindung zum Backend aber standardmaessig nach 30s ab (`proxyTimeout`,
    // `next/dist/server/lib/router-utils/proxy-request.js`) — kuerzer als die
    // dokumentierte Wartezeit, und damit ein garantierter Fehlschlag bei jeder Kamera an
    // einem Pi. Am 2026-09-10 an der echten Anlage so gefunden: das Bild kam nie, obwohl
    // Backend und Edge Node beide fehlerfrei liefen.
    proxyTimeout: 120_000,
  },
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${backend}/api/:path*` },
      // Die API-Dokumentation liegt unter derselben Adresse wie die Oberflaeche.
      // Sonst muesste ein Link auf Port 8000 zeigen — der ist auf dem Hub hinter
      // einem Reverse Proxy nicht zwangslaeufig erreichbar.
      { source: "/docs", destination: `${backend}/docs` },
      { source: "/openapi.json", destination: `${backend}/openapi.json` },
    ];
  },
};

export default config;
