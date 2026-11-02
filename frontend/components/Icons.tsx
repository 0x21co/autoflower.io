/**
 * Icon-Sammlung für die Material 3 Sidebar-Navigation.
 *
 * Im Stil der Google Material Symbols (Rounded/Outlined, 24x24 Raster,
 * 1.75px Stroke, abgerundete Kappen und Ecken).
 */
type IconName =
  | "dashboard"
  | "chart"
  | "timeline"
  | "images"
  | "devices"
  | "automation"
  | "learn"
  | "tune"
  | "sprout"
  | "gauge"
  | "bell"
  | "coin"
  | "compare"
  | "log"
  | "sparkle"
  | "chip"
  | "gear"
  | "plant";

const PATHS: Record<IconName, React.ReactNode> = {
  dashboard: (
    <>
      <rect x="3.5" y="3.5" width="7" height="7" rx="2" />
      <rect x="13.5" y="3.5" width="7" height="7" rx="2" />
      <rect x="3.5" y="13.5" width="7" height="7" rx="2" />
      <rect x="13.5" y="13.5" width="7" height="7" rx="2" />
    </>
  ),
  chart: (
    <>
      <path d="M4 19.5h16" />
      <path d="M7 16V10" />
      <path d="M12 16V6" />
      <path d="M17 16V12" />
    </>
  ),
  timeline: (
    <>
      <circle cx="6" cy="6.5" r="2" />
      <circle cx="6" cy="12" r="2" />
      <circle cx="6" cy="17.5" r="2" />
      <path d="M11 6.5h8.5M11 12h8.5M11 17.5h8.5" />
    </>
  ),
  images: (
    <>
      <rect x="3.5" y="4" width="17" height="16" rx="2.5" />
      <circle cx="8.5" cy="9" r="1.8" />
      <path d="M4 16.5l5.2-4.5 3.8 3.5 3.5-3 3.5 3.2" />
    </>
  ),
  devices: (
    <>
      <rect x="4.5" y="7.5" width="15" height="10" rx="2" />
      <path d="M9 7.5V4.5m6 3V4.5M9 20.5v-3m6 3v-3" />
    </>
  ),
  automation: <path d="M13 2.5L5.5 13h5L10 21.5l8.5-11.5h-5.5z" />,
  learn: (
    <>
      <path d="M12 3l1.8 4 4.2.6-3.1 3 .8 4.4L12 13l-3.7 2 .8-4.4-3.1-3 4.2-.6z" />
    </>
  ),
  gauge: (
    <>
      <path d="M4 17a8 8 0 1 1 16 0" />
      <path d="M12 17l4.5-5" />
      <circle cx="12" cy="17" r="1.4" />
    </>
  ),
  sprout: (
    <>
      <path d="M12 21v-7" />
      <path d="M12 14c0-3.3-2.7-6-6-6 0 3.3 2.7 6 6 6z" />
      <path d="M12 14c0-3.9 3.1-7 7-7 0 3.9-3.1 7-7 7z" />
    </>
  ),
  tune: (
    <>
      <path d="M3.5 6h8m4.5 0h4.5M3.5 12h3.5m4.5 0h9M3.5 18h11.5m4.5 0h1" />
      <circle cx="14" cy="6" r="2.2" />
      <circle cx="9.2" cy="12" r="2.2" />
      <circle cx="17.2" cy="18" r="2.2" />
    </>
  ),
  bell: (
    <>
      <path d="M6.5 16.5V10a5.5 5.5 0 0 1 11 0v6.5l1.8 2H4.7z" />
      <path d="M10 20.5a2 2 0 0 0 4 0" />
    </>
  ),
  coin: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 7v10M9.5 14.5c0 1.2 1.1 2 2.5 2s2.5-.8 2.5-2c0-2.6-5-1.4-5-4 0-1.2 1.1-2 2.5-2s2.5.8 2.5 2" />
    </>
  ),
  compare: (
    <>
      <rect x="4" y="8" width="6.5" height="12.5" rx="1.5" />
      <rect x="13.5" y="3.5" width="6.5" height="17" rx="1.5" />
    </>
  ),
  log: (
    <>
      <path d="M6 3.5h9l4 4.2v12.8a1.5 1.5 0 0 1-1.5 1.5H6a1.5 1.5 0 0 1-1.5-1.5V5A1.5 1.5 0 0 1 6 3.5z" />
      <path d="M9 12h6M9 16h6M9 8h2" />
    </>
  ),
  // Der vierzackige Funke kennzeichnet modellgestützte Funktionen.
  sparkle: (
    <>
      <path d="M10 3.5Q10 10 16.5 10Q10 10 10 16.5Q10 10 3.5 10Q10 10 10 3.5z" />
      <path d="M18 14Q18 17.5 21.5 17.5Q18 17.5 18 21Q18 17.5 14.5 17.5Q18 17.5 18 14z" />
    </>
  ),
  chip: (
    <>
      <rect x="6.5" y="6.5" width="11" height="11" rx="2" />
      <path d="M9 3.5v3m6-3v3M9 20.5v-3m6 3v-3M3.5 9h3m-3 6h3m11-6h3m-3 6h3" />
    </>
  ),
  gear: (
    <>
      <circle cx="12" cy="12" r="3.2" />
      <path d="M12 3v2.2m0 13.6V21M3 12h2.2m13.6 0H21M5.6 5.6l1.6 1.6m9.6 9.6l1.6 1.6M5.6 18.4l1.6-1.6m9.6-9.6l1.6-1.6" />
    </>
  ),
  // Zweiblättriger Sprössling fürs Markenzeichen.
  plant: (
    <>
      <path d="M12 21v-9.5" />
      <path d="M12 12.5c0-4.4-3.6-8-8-8-.4 4.9 3.4 8.7 8 8z" />
      <path d="M12 12.5c0-4.4 3.6-8 8-8 .4 4.9-3.4 8.7-8 8z" />
    </>
  ),
};

export function NavIcon({ name }: { name: IconName }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {PATHS[name]}
    </svg>
  );
}

export function BrandMark() {
  return (
    <div className="brand-logo">
      <NavIcon name="plant" />
    </div>
  );
}

export type { IconName };
