"use client";

import { T } from "@/lib/i18n";

/**
 * Zeit seit einem Messwert, als lesbarer Text (WP-131, WP-314).
 *
 * Stand bis WP-314 in `components/Datenfluss.tsx`, das mit der Seite "Systemzustand"
 * entfernt wurde (Benutzerauftrag: Inhalt doppelte sich mit "Alle Messwerte"). Diese
 * beiden Funktionen bleiben — `app/ueberwachung/page.tsx` benutzt sie unabhängig davon
 * für dieselbe Anzeige je Sensor.
 */
export function alter(zeitpunkt: string | null): { text: string; still: boolean } {
  if (zeitpunkt === null) return { text: "noch nie", still: true };
  const sekunden = Math.max(0, (Date.now() - new Date(zeitpunkt).getTime()) / 1000);
  // Ab fünf Minuten ohne Wert gilt eine Quelle als still. Das ist grosszügig: die
  // üblichen Sendeintervalle liegen bei 30 bis 60 Sekunden, und ein einzelnes
  // ausgelassenes Paket soll noch keinen Alarm auslösen.
  const still = sekunden > 300;
  if (sekunden < 90) return { text: `vor ${Math.round(sekunden)} s`, still };
  if (sekunden < 5400) return { text: `vor ${Math.round(sekunden / 60)} min`, still };
  if (sekunden < 172800) return { text: `vor ${Math.round(sekunden / 3600)} h`, still };
  return { text: `vor ${Math.round(sekunden / 86400)} Tagen`, still };
}

/**
 * Die Reihe über die Zeit, als schlichte Balken.
 *
 * **Leere Fenster bekommen eine sichtbare Grundlinie**, keinen fehlenden Balken. Ein
 * Diagramm, in dem eine Lücke einfach nicht gezeichnet wird, ist von einem kurzen
 * Diagramm nicht zu unterscheiden — der Fehler aus WP-114, dort verschwand eine leere
 * Reihe still und verdeckte drei weitere Fehler.
 */
export function Verlauf({ werte, sekunden }: { werte: number[]; sekunden: number }) {
  const hoechst = Math.max(1, ...werte);
  const fenster =
    sekunden >= 3600
      ? `${Math.round(sekunden / 3600)} h`
      : `${Math.round(sekunden / 60)} min`;

  return (
    <>
      <div
        style={{
          display: "flex",
          alignItems: "flex-end",
          gap: 2,
          height: 56,
          marginTop: 8,
          overflowX: "auto",
        }}
        role="img"
        aria-label={`Messwerte je ${fenster}, älteste links. Höchstwert ${hoechst}.`}
      >
        {werte.map((wert, stelle) => (
          <div
            key={stelle}
            title={`${wert} Messwerte`}
            style={{
              flex: "1 0 4px",
              minWidth: 4,
              height: wert === 0 ? 2 : `${Math.max(8, (wert / hoechst) * 100)}%`,
              background: wert === 0 ? "var(--line, #d0d0d0)" : "var(--brand, #4a7)",
              borderRadius: 1,
            }}
          />
        ))}
      </div>
      <p className="small muted">
        {fenster}{" "}
        <T>
          je Balken, älteste Werte links. Graue, flache Abschnitte markieren Zeiträume ohne
          Messwerte.
        </T>
      </p>
    </>
  );
}
