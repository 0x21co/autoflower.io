"use client";

import Link from "@/components/CompanionLink";
import { Sprachwahl } from "@/components/Chrome";
import { Farbschema } from "@/components/Farbschema";
import { useGeraetesteuerung } from "@/lib/hooks";
import { T } from "@/lib/i18n";

export default function MorePage() {
  const geraetesteuerung = useGeraetesteuerung();

  return (
    <>
      <div className="page-head">
        <div>
          <h1>
            <T>Mehr</T>
          </h1>
          <p className="sub">
            <T>Alles, was du nicht bei jedem Blick auf deinen Grow brauchst.</T>
          </p>
        </div>
      </div>

      <div className="more-groups">
        <MoreGroup title="Dein Grow">
          <MoreLink
            href="/grow"
            title="Grow verwalten"
            description="Name, Zielbereiche, Saatgut, Phasen und Lichtplan — abschließen und mit den Daten dauerhaft löschen."
          />
          <MoreLink
            href="/start"
            title="Neuen Grow starten"
            description="Geführt durch die wichtigsten Angaben — ohne technische Einrichtung."
          />
          <MoreLink
            href="/ueberwachung"
            title="Alle Messwerte"
            description="Zielbereiche, Abweichungen und Messdetails."
          />
          <MoreLink
            href="/vergleich"
            title="Reports & Vergleiche"
            description="Grows und Ergebnisse gegenüberstellen."
          />
          {/* **Nicht an `geraetesteuerung` gekoppelt (WP-473):** Energiekosten fragen
              Verbrauch und Strompreis ab, keine Aktorik — sie gehören auch in „nur
              beobachten" hierher, nicht in die Automation-Gruppe, die daneben verschwindet. */}
          <MoreLink
            href="/kosten"
            title="Energie & Kosten"
            description="Verbrauch und laufende Kosten des Grows."
          />
        </MoreGroup>

        <MoreGroup title="Hardware">
          {/*
            **Knoten steht vorn, und Firmware steht gar nicht mehr hier** (WP-200).
            Vorher fuehrte „Firmware" hierher und trug das Einrichten eines neuen Knotens
            als Reiter; daneben gab es unter „Sensoren & Kameras" einen zweiten Einstieg
            fuer dieselbe Aufgabe. Firmware ist eine Eigenschaft eines Knotens, kein
            eigener Menuepunkt — sie liegt jetzt als Reiter dort, wo das Geraet liegt.
            Entspricht UX-Vision §15 („motherplant Node" unter Hardware).
          */}
          <MoreLink
            href="/knoten"
            title="Knoten"
            description="Die Platine, an die deine Sensoren angeschlossen werden — ohne Knoten kein Sensormesswert. Kameras laufen über einen eigenen, einfacheren Weg (USB am Server oder ein eigener Kamera-Knoten), nicht über die Sensor-Firmware. Deine Knoten, ihr Zustand — und hier kommt ein neuer dazu."
          />
          <MoreLink
            href="/setup?bereich=hardware"
            title="Sensoren & Kameras"
            description="Messorte, Sensoren und Kameras einrichten und verwalten."
          />
          {/* **Seit WP-285 hier statt bei Automation:** ein Gerät ist zuerst Hardware,
              die man aufstellt und verkabelt — dieselbe Kategorie wie Sensor und
              Kamera. Wie ein Gerät geregelt wird (Automationen, Klima-Automatik),
              bleibt bei „Automation"; das reine Anzeigen und manuelle Schalten gehört
              hierher. Auf Benutzerwunsch, derselbe an die Betriebsart gekoppelte
              Sichtbarkeit wie zuvor unter „Automation". */}
          {geraetesteuerung && (
            <MoreLink
              // **`/devices` ist zugleich Reiter der Hauptnavigation**, deshalb hängt
              // `CompanionLink` hier kein `from` automatisch an (`isDetail("/devices")`
              // ist ohne Kontext bewusst `false` — sonst zeigte ein Klick auf den
              // Reiter selbst faelschlich "Zurück zu Mehr"). Nur dieser eine Link
              // braucht es von Hand, damit von hier aus trotzdem ein Rückweg entsteht
              // (`lib/navigation.ts::isDetail`, zweiter Parameter).
              href="/devices?from=%2Fmehr"
              title="Schaltbare Geräte"
              description="Geräte, die sich schalten lassen (Licht, Lüfter, Pumpe …) — anlegen, Rollen zuweisen, manuell bedienen. Anders als Sensoren und Knoten: die messen nur, schalten aber nichts."
            />
          )}
        </MoreGroup>

        <MoreGroup title="Sicherheit & Benachrichtigungen">
          <MoreLink
            href="/setup?bereich=safety"
            title="Sicherheitsgrenzen"
            description="Wie weit die Anlage selbst handeln darf (Automatikstufe) und in welchem Bereich je Gerät."
          />
          <MoreLink
            href="/setup?bereich=benachrichtigungen"
            title="Benachrichtigungen"
            description="Kanäle, über die dich die Anlage bei Alarmen erreicht."
          />
          <MoreLink
            href="/alerts"
            title="Alarme"
            description="Was aufgefallen ist — offen und mit Verlauf."
          />
        </MoreGroup>

        {geraetesteuerung && (
          <MoreGroup title="Automation">
            <MoreLink
              href="/ai-modus"
              title="Klima-Automatik"
              description="Automatische Regelung innerhalb deiner Sicherheitsgrenzen."
            />
            <MoreLink
              href="/automations"
              title="Regeln"
              description="Regeln und Auslöser für steuerbare Geräte."
            />
            <MoreLink
              href="/digital-twin"
              title="Erfahrung"
              description="Gelernte Wirkung ausgeführter Geräteaktionen."
            />
          </MoreGroup>
        )}

        <MoreGroup title="System">
          <MoreLink
            href="/setup?bereich=overview"
            title="Einrichtungsstatus"
            description="Offene Schritte und Zustand der Anlage auf einen Blick."
          />
          <MoreLink
            href="/setup?bereich=system"
            title="Systemeinstellungen"
            description="Betriebsart, Benutzer und Datenverwaltung der Anlage."
          />
          <MoreLink
            href="/backup"
            title="Backup"
            description="Zeitplan, USB-Stick, Aufbewahrung — und alles auf einer neuen Anlage wiederherstellen."
          />
          <Sprachwahl />
          <Farbschema />
        </MoreGroup>
      </div>
    </>
  );
}

function MoreGroup({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="more-group">
      <h2>
        <T>{title}</T>
      </h2>
      <div className="more-links">{children}</div>
    </section>
  );
}

function MoreLink({
  href,
  title,
  description,
}: {
  href: string;
  title: string;
  description: string;
}) {
  return (
    <Link className="more-link" href={href}>
      <span>
        <strong>
          <T>{title}</T>
        </strong>
        <small>
          <T>{description}</T>
        </small>
      </span>
      <span className="more-arrow" aria-hidden="true">
        →
      </span>
    </Link>
  );
}
