"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { useGeraetesteuerung } from "@/lib/hooks";
import { useSprache } from "@/lib/i18n";

type Ziel = {
  href: string;
  label: string;
  gruppe: string;
  stichworte?: string;
  braucht?: "geraete";
};

/**
 * Befehlspalette (Redesign 2026, WP-528): Strg/Cmd+K öffnet eine Suche über alle Ziele der
 * Anwendung. Sie ersetzt keine Navigation, sondern verkürzt den Weg zu selten gebrauchten
 * Seiten (`/mehr`). Ziele sind dieselben Adressen wie dort — hier nur als flache Liste.
 */
const ZIELE: Ziel[] = [
  {
    href: "/",
    label: "Überblick",
    gruppe: "Hauptmenü",
    stichworte: "heute dashboard start",
  },
  { href: "/grow", label: "Grow", gruppe: "Hauptmenü", stichworte: "phase ziele klima" },
  {
    href: "/camera",
    label: "Kamera",
    gruppe: "Hauptmenü",
    stichworte: "bild live zeitraffer",
  },
  {
    href: "/timeline",
    label: "Verlauf",
    gruppe: "Hauptmenü",
    stichworte: "ereignisse timeline",
  },
  {
    href: "/devices",
    label: "Geräte",
    gruppe: "Hauptmenü",
    stichworte: "schalten lüfter licht",
    braucht: "geraete",
  },
  { href: "/mehr", label: "Mehr", gruppe: "Hauptmenü" },
  {
    href: "/timeline?ereignis=note",
    label: "Ereignis eintragen",
    gruppe: "Verlauf",
    stichworte: "gegossen notiz düngen",
  },
  { href: "/start", label: "Neuen Grow starten", gruppe: "Dein Grow" },
  {
    href: "/ueberwachung",
    label: "Alle Messwerte",
    gruppe: "Dein Grow",
    stichworte: "sensoren klima",
  },
  { href: "/vergleich", label: "Reports & Vergleiche", gruppe: "Dein Grow" },
  { href: "/kosten", label: "Energie & Kosten", gruppe: "Dein Grow", stichworte: "strom" },
  { href: "/phase-templates", label: "Phasenvorlagen", gruppe: "Dein Grow" },
  {
    href: "/knoten",
    label: "Knoten",
    gruppe: "Hardware",
    stichworte: "firmware board esp",
  },
  { href: "/setup?bereich=hardware", label: "Sensoren & Kameras", gruppe: "Hardware" },
  { href: "/setup?bereich=safety", label: "Sicherheitsgrenzen", gruppe: "Sicherheit" },
  {
    href: "/setup?bereich=benachrichtigungen",
    label: "Benachrichtigungen",
    gruppe: "Sicherheit",
    stichworte: "telegram",
  },
  { href: "/alerts", label: "Alarme", gruppe: "Sicherheit" },
  { href: "/ai-modus", label: "Klima-Automatik", gruppe: "Automation", braucht: "geraete" },
  { href: "/automations", label: "Regeln", gruppe: "Automation", braucht: "geraete" },
  { href: "/setup?bereich=overview", label: "Einrichtungsstatus", gruppe: "System" },
  { href: "/setup?bereich=system", label: "Systemeinstellungen", gruppe: "System" },
  { href: "/backup", label: "Backup", gruppe: "System", stichworte: "sicherung usb" },
];

export function CommandPalette() {
  const router = useRouter();
  const { t } = useSprache();
  const geraete = useGeraetesteuerung();
  const [offen, setOffen] = useState(false);
  const [frage, setFrage] = useState("");
  const [index, setIndex] = useState(0);
  const feld = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const taste = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOffen((wert) => !wert);
        setFrage("");
        setIndex(0);
      }
    };
    const oeffnen = () => {
      setOffen(true);
      setFrage("");
      setIndex(0);
    };
    window.addEventListener("keydown", taste);
    window.addEventListener("mp:palette", oeffnen);
    return () => {
      window.removeEventListener("keydown", taste);
      window.removeEventListener("mp:palette", oeffnen);
    };
  }, []);

  useEffect(() => {
    if (offen) feld.current?.focus();
  }, [offen]);

  const treffer = useMemo(() => {
    const suche = frage.trim().toLowerCase();
    return ZIELE.filter((ziel) => ziel.braucht !== "geraete" || geraete).filter((ziel) => {
      if (!suche) return true;
      const text = `${ziel.label} ${t(ziel.label)} ${ziel.gruppe} ${ziel.stichworte ?? ""}`;
      return text.toLowerCase().includes(suche);
    });
  }, [frage, geraete, t]);

  const gehe = (ziel: Ziel | undefined) => {
    if (!ziel) return;
    setOffen(false);
    router.push(ziel.href);
  };

  if (!offen) return null;
  const aktiv = Math.min(index, Math.max(treffer.length - 1, 0));

  return (
    <div className="palette-scrim" onMouseDown={() => setOffen(false)}>
      <div
        className="palette"
        role="dialog"
        aria-modal="true"
        aria-label={t("Befehlspalette")}
        onMouseDown={(event) => event.stopPropagation()}
        onKeyDown={(event) => {
          if (event.key === "Escape") setOffen(false);
          else if (event.key === "ArrowDown") {
            event.preventDefault();
            setIndex(Math.min(aktiv + 1, treffer.length - 1));
          } else if (event.key === "ArrowUp") {
            event.preventDefault();
            setIndex(Math.max(aktiv - 1, 0));
          } else if (event.key === "Enter") gehe(treffer[aktiv]);
        }}
      >
        <input
          ref={feld}
          className="palette-input"
          value={frage}
          placeholder={t("Seite oder Einstellung suchen …")}
          aria-label={t("Suchen")}
          onChange={(event) => {
            setFrage(event.currentTarget.value);
            setIndex(0);
          }}
        />
        <ul className="palette-list" role="listbox">
          {treffer.length === 0 && <li className="palette-empty">{t("Keine Treffer.")}</li>}
          {treffer.map((ziel, position) => (
            <li
              key={ziel.href}
              role="option"
              aria-selected={position === aktiv}
              className={position === aktiv ? "on" : undefined}
              onMouseEnter={() => setIndex(position)}
              onClick={() => gehe(ziel)}
            >
              <span>{t(ziel.label)}</span>
              <span className="palette-group">{t(ziel.gruppe)}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

export function PaletteButton() {
  const { t } = useSprache();
  return (
    <button
      type="button"
      className="palette-open"
      onClick={() => window.dispatchEvent(new Event("mp:palette"))}
    >
      <span>{t("Suchen …")}</span>
      <kbd>Strg K</kbd>
    </button>
  );
}
