"use client";

import { ClimateCharts } from "@/components/ClimateCharts";
import { GrowPicker, useSelectedGrow } from "@/components/GrowPicker";
import { LiveBadge } from "@/components/Live";
import { T } from "@/lib/i18n";
import { useLiveData } from "@/lib/hooks";

export default function ChartsPage() {
  const { grows, selected, select } = useSelectedGrow();
  // Nur fuer den Live-Status im Kopf: `ClimateCharts` haelt sein eigenes Laden/Polling.
  const { live, lastEventAt } = useLiveData(() => Promise.resolve(null), selected);

  return (
    <>
      <div className="growhead">
        <span>
          <T>Verlauf</T>
        </span>
        <span className="spacer" />
        <LiveBadge status={live} lastEventAt={lastEventAt} />
        <GrowPicker grows={grows} selected={selected} onSelect={select} />
      </div>

      {/* `wide`, weil der Inhalt die Breite traegt (WP-076). Der gemeinsame
          Abstand des Containers ersetzt handgesetzte Kartenabstaende. */}
      <div className="page-col wide">
        {selected ? (
          <ClimateCharts growId={selected} />
        ) : (
          <p className="empty">
            <T>Wähle einen Grow aus.</T>
          </p>
        )}
      </div>
    </>
  );
}
