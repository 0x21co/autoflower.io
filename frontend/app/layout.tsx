import type { Metadata, Viewport } from "next";
import { headers } from "next/headers";
import { Suspense } from "react";
import { Instrument_Sans, Fraunces } from "next/font/google";
import { Chrome } from "@/components/Chrome";
import { SprachProvider, T } from "@/lib/i18n";
import "./globals.css";
// Eine Datei je Oberflaeche des Grow Companion. Next buendelt sie beim Bau zu einem
// Stylesheet — die Trennung kostet zur Laufzeit nichts und haelt beim Aendern einer
// Ansicht die Suche kurz. `globals.css` bleibt die gemeinsame Grundlage (Farben,
// Typografie, Karten); hier steht nur, was eine einzelne Ansicht braucht.
import "./grow-companion.css";
import "./camera.css";
import "./timeline-product.css";
import "./onboarding.css";
import "./more.css";
import "./detail-experience.css";

// Selbst gehostet (next/font laedt beim Build, nicht zur Laufzeit vom Browser aus) — die
// laufende Anlage stellt damit keine Anfrage an Google, im Einklang mit Local First
// (ADR-0001).
//
// **Zwei Schriften statt einer, und das ist der Kern des Designs** (WP-061, DESIGN.md
// "Serif/Sans Collision System"): die Serife spricht die redaktionellen Momente
// (Marke, Seitentitel, Kartentitel, grosse Zahlen), die Sans alles Funktionale
// (Fliesstext, Bedienelemente, Tabellen). Ohne diesen Kontrast bleibt vom System nur
// eine dunkle Farbpalette uebrig.
const sans = Instrument_Sans({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
});
// Redesign 2026 (WP-527): Instrument Sans fuer Text, Fraunces fuer Titel und Messwerte.
const display = Fraunces({
  subsets: ["latin"],
  variable: "--font-fraunces",
  weight: ["400", "500"],
  display: "swap",
});

/**
 * **Der Tab zeigt die Adresse, unter der man die Anlage geöffnet hat** (WP-464), nicht einen
 * festen Namen: wer mehrere Anlagen offen hat (`seed.autoflower.io`, eine Kundeninstanz, der
 * NUC im Heimnetz), erkennt sie sonst nicht am Tab. Aus dem Host-Header — hinter dem Proxy
 * steht die öffentliche Adresse in `X-Forwarded-Host`. Ohne Header bleibt der alte Name.
 */
export async function generateMetadata(): Promise<Metadata> {
  const kopf = await headers();
  const roh = kopf.get("x-forwarded-host") ?? kopf.get("host") ?? "";
  // Der erste Eintrag, ohne Port: „seed.autoflower.io:443" → „seed.autoflower.io".
  const host = (roh.split(",")[0] ?? "").trim().replace(/:\d+$/, "");
  return {
    title: host || "AutoFlower",
    description: "Grow Companion — lokal betrieben",
    // PWA-Grundlagen (WP-486): "Zum Startbildschirm hinzufügen" auf Handy/Tablet öffnet
    // die Oberfläche ohne Browser-Chrome. Kein Service Worker, kein Offline-Betrieb —
    // reine Installierbarkeit.
    manifest: "/manifest.json",
    icons: {
      icon: "/icon-192.png",
      apple: "/apple-touch-icon.png",
    },
    appleWebApp: {
      capable: true,
      statusBarStyle: "black-translucent",
      title: "AutoFlower",
    },
  };
}

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#0b0e12",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // `lang="de"` bleibt fest: die Sprache wird im Browser gewaehlt (localStorage), und
    // dieses Attribut entsteht beim serverseitigen Rendern, wo sie noch niemand kennt. Es
    // hier umzuschalten waere ein Hydration-Fehler — `SprachProvider` setzt es nach.
    <html lang="de" className={`${sans.variable} ${display.variable}`}>
      <body>
        <SprachProvider>
          <Chrome>
            {/* Jede Seite, die `useSearchParams()` liest, braucht beim Vorrendern eine
                Suspense-Grenze. Einmal hier fuer alle, statt in jeder Seite erneut. */}
            <Suspense
              fallback={
                <p className="empty">
                  <T>Wird geladen …</T>
                </p>
              }
            >
              {children}
            </Suspense>
          </Chrome>
        </SprachProvider>
      </body>
    </html>
  );
}
