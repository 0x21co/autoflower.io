"use client";

import { ReuseSensor } from "@/components/ReuseSensor";
import { useCallback, useEffect, useState } from "react";
import Link from "@/components/CompanionLink";
import { DeleteButton } from "@/components/Delete";
import { AgentProposals } from "@/components/AgentProposals";
import { AgentTokens } from "@/components/AgentTokens";
import { PasswordForm } from "@/components/PasswordForm";
import {
  api,
  imageUrl,
  ApiError,
  type ACInfinityAccount,
  type ACInfinityDevice,
  type AvailableCameras,
  type CameraControls,
  type CameraInfo,
  type CameraPreview,
  type Grow,
  type DeviceStatus,
  type Driver,
  type LeadingMetric,
  type PidTuning,
  type Node as NodeInfo,
  type NotificationChannel,
  type NotifierKind,
  type Phase,
  type PhaseTemplate,
  type Sensor,
  type Zone,
} from "@/lib/api";
import { GrowPicker, useRoutedGrow } from "@/components/GrowPicker";
import { PhaseEditor } from "@/components/PhaseEditor";
import {
  Anlegen,
  BearbeitenKnopf,
  Checkbox,
  EditAktionen,
  Field,
  FormStatus,
  Karte,
  Select,
  TextInput,
  useKlappe,
  useSubmit,
} from "@/components/Form";
import { CaptureButton } from "@/components/CaptureButton";
import { useGeraetesteuerung, usePolling } from "@/lib/hooks";
import { Tabs, useBereichMitUrl } from "@/components/Tabs";
import { dateTime, label as quantityLabel, value, unit } from "@/lib/format";
import { T, useSprache } from "@/lib/i18n";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { DELETION_LABELS, LEVEL_SELECT_OPTIONS } from "@/lib/automation-levels";
import { setupTitle } from "@/lib/navigation";

/**
 * Einstellungen (Spec §11, §12, §22, §35).
 *
 * Bis hierher liess sich die Plattform nur mit `curl` einrichten. Das ist der
 * Unterschied zwischen einer Plattform und einer Vorfuehrung: wer einen Grow anlegen
 * will, soll das tun koennen, ohne die API zu kennen.
 *
 * Die Reihenfolge der Abschnitte folgt dem Nutzen, nicht der Datenstruktur: ohne Grow,
 * Sensoren und Geraete zeigt das Dashboard nichts. Was noch fehlt, steht oben als
 * Liste — sonst sucht man.
 */
/** Die Mehr-Ziele nutzen gemeinsame Daten/Formulare, aber kein zweites Bereichsmenü. */
const BEREICHE = [
  "overview",
  "grow",
  "hardware",
  "safety",
  "benachrichtigungen",
  "system",
] as const;

type Bereich = (typeof BEREICHE)[number];

/**
 * Ab wie vielen Eintraegen eine Liste einen eigenen Scrollbereich bekommt.
 *
 * Darunter waere der Rahmen nur Zierde; darueber verlaengert die Liste sonst die
 * ganze Seite — die Beschwerde, die zu WP-075 gefuehrt hat („wenn ich mehrere
 * Kameras einrichte, wird dieses Fenster ja immer groesser").
 */
const LISTE_GEDECKELT_AB = 8;

const BEREICH_KEY = "motherplant.setup.bereich";

export default function SetupPage() {
  const pathname = usePathname();
  const router = useRouter();
  const searchParams = useSearchParams();
  const growTasks = [
    "phase",
    "ziele",
    "feuchte",
    "vorlagen",
    "messorte",
    "stammdaten",
  ] as const;
  type GrowTask = (typeof growTasks)[number];
  const requestedTask = searchParams.get("aufgabe");
  const growTask: GrowTask = growTasks.includes(requestedTask as GrowTask)
    ? (requestedTask as GrowTask)
    : "phase";
  const setGrowTask = (task: GrowTask) => {
    const next = new URLSearchParams(searchParams.toString());
    next.set("bereich", "grow");
    next.set("aufgabe", task);
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  };
  const {
    grows,
    selected,
    select,
    error: growsError,
    refresh: refreshGrows,
  } = useRoutedGrow();
  // Direkte Links aus „Mehr" tragen den Bereich in der URL. Für alte /setup-Links
  // ohne Bereich bleibt die zuletzt gewählte Ansicht erhalten.
  const [bereich, merkeBereich] = useBereichMitUrl<Bereich>(
    BEREICH_KEY,
    "overview",
    BEREICHE,
  );
  const geraetesteuerung = useGeraetesteuerung();

  const [reloadKey, setReloadKey] = useState(0);
  const refresh = () => {
    setReloadKey((value) => value + 1);
    // Ein neu angelegter Grow steckt sonst bis zur naechsten 30s-Abfrage in
    // `useSelectedGrow` fest — bei WP-065 sichtbar, weil er sich dort tagelang nie
    // von selbst aktualisiert hatte (fixer Einmal-Fetch statt Polling).
    refreshGrows();
  };

  const { data, error } = usePolling(
    () => (selected ? loadSetup(selected) : Promise.resolve(null)),
    30_000,
    `${selected}-${reloadKey}`,
  );

  const schritte = data ? pflichtSchritte(data, geraetesteuerung) : [];
  const offen = schritte.filter((schritt) => !schritt.done).length;

  // **Ohne Grow gibt es nur eine sinnvolle Handlung.** Fünf Reiter zu zeigen, von denen
  // vier nichts enthalten, wäre genau die Orientierungslosigkeit, gegen die WP-075
  // antritt.
  if (grows.length === 0) {
    return (
      <>
        <div className="growhead">
          <span>
            <T>{setupTitle(bereich)}</T>
          </span>
        </div>
        {growsError ? (
          // Ohne diesen Zweig sieht eine fehlgeschlagene Grow-Liste genauso aus wie
          // "es gibt wirklich noch keinen Grow" — obwohl vielleicht längst einer
          // existiert (WP-060-Muster, hier an einer weiteren Stelle nachgezogen).
          <p className="notice error">{growsError}</p>
        ) : (
          <p className="notice">
            <T>
              Lege zuerst einen Grow an. Danach kannst du Sensoren, Geräte und
              Sicherheitsgrenzen einrichten.
            </T>
          </p>
        )}
        <div className="page-col">
          <NewGrow onDone={refresh} startOffen />
        </div>
      </>
    );
  }

  return (
    <>
      <div className="growhead">
        <span>
          <T>{setupTitle(bereich)}</T>
        </span>
        <span className="spacer" />
        <GrowPicker grows={grows} selected={selected} onSelect={select} />
      </div>

      {error && (
        // Ohne diesen Zweig verschwindet der Inhalt bei einem Ladefehler wortlos — und
        // die Fortschrittsliste ist die Karte, an der man abliest, was noch fehlt (WP-060).
        <p className="notice error">{error}</p>
      )}

      {/*
        **`key={selected}`: der Grow-Wechsel wirft alle Formulare weg.** Die Karten hier
        halten ihre Eingaben in lokalem Zustand, und der wird beim ersten Rendern aus dem
        geladenen Grow gefuellt. Ohne den Schluessel bleibt eine Karte beim Wechsel
        dieselbe Instanz: die Sicherheitsgrenzen von Grow A stehen weiter in den Feldern,
        und ein Klick auf "Grenzen setzen" schreibt sie nach Grow B. Beim Reiterwechsel
        passierte das nie — der haengt die Karten ab und wieder an. Beim Code-Review
        gefunden.
      */}
      <div className="page-col" key={selected ?? "kein-grow"}>
        {selected && data && (
          <>
            {bereich === "overview" && (
              <>
                <section className="card">
                  <h2>
                    <T>{offen > 0 ? "Nächste Schritte" : "Eingerichtet"}</T>
                  </h2>
                  {offen === 0 ? (
                    // **Der Block verschwindet nicht, wenn alles erledigt ist.** Sonst
                    // liesse sich später nicht mehr ablesen, dass nichts offen ist —
                    // eine leere Stelle sagt dasselbe wie eine fehlende Seite.
                    <p className="small muted">
                      <T>
                        Die Grundeinrichtung ist abgeschlossen. Jetzt kannst du Phasen,
                        Lichtplan, Kameras und Benachrichtigungen an deinen Grow anpassen.
                      </T>
                    </p>
                  ) : (
                    <ol className="steps">
                      {schritte.map((schritt) => (
                        <Step
                          key={schritt.label}
                          {...schritt}
                          onGoto={
                            schritt.done || !schritt.goto
                              ? undefined
                              : () => merkeBereich(schritt.goto!)
                          }
                        />
                      ))}
                    </ol>
                  )}
                </section>

                <section className="card">
                  <h2>
                    <T>Anlage auf einen Blick</T>
                  </h2>
                  <ul className="rows">
                    <Kennzahl
                      label="Sensoren"
                      wert={data.sensors.length}
                      einheit="angelegt"
                      onGoto={() => merkeBereich("hardware")}
                    />
                    <Kennzahl
                      label="Schaltbare Geräte"
                      wert={data.devices.length}
                      einheit="registriert"
                      onGoto={() => merkeBereich("hardware")}
                    />
                    <Kennzahl
                      label="Kameras"
                      wert={data.cameras.length}
                      einheit="eingerichtet"
                      onGoto={() => merkeBereich("hardware")}
                    />
                    {geraetesteuerung && (
                      <Kennzahl
                        label="Automatikstufe"
                        wert={data.grow.autonomy_level}
                        einheit={
                          data.grow.autonomy_level === 0 ? "nur Monitoring" : "aktiv"
                        }
                        onGoto={() => merkeBereich("safety")}
                      />
                    )}
                  </ul>
                </section>
              </>
            )}

            {bereich === "grow" && (
              <>
                <section className="card">
                  <h1>{data.grow.name}</h1>
                  <p className="small muted">
                    {data.phases.find((phase) => phase.started_at && !phase.ended_at)
                      ?.name ?? "Keine aktuelle Phase"}
                    {" · "}
                    <T>
                      {data.grow.status === "active"
                        ? "Aktiv"
                        : data.grow.status === "planned"
                          ? "Geplant"
                          : data.grow.status === "completed"
                            ? "Abgeschlossen"
                            : "Abgebrochen"}
                    </T>
                  </p>
                </section>
                <Tabs
                  bereiche={[
                    { key: "phase", label: "Phasen" },
                    { key: "feuchte", label: "Feuchteführung" },
                    { key: "vorlagen", label: "Vorlagen" },
                    { key: "messorte", label: "Messorte" },
                    { key: "stammdaten", label: "Grow-Daten" },
                  ]}
                  aktiv={growTask === "ziele" ? "phase" : growTask}
                  onWaehle={setGrowTask}
                  label="Grow-Aufgaben"
                />
                {(growTask === "phase" || growTask === "ziele") && (
                  <PhaseEditor
                    growId={selected}
                    phases={data.phases}
                    onDone={refresh}
                    initialSection={growTask === "ziele" ? "ziele" : "grundlagen"}
                    focusQuantity={searchParams.get("messgroesse")}
                  />
                )}
                {growTask === "feuchte" && (
                  <>
                    <LeadingMetricForm
                      growId={selected}
                      current={data.aiMode.leading_metric}
                      hasVpdTarget={Boolean(data.aiMode.targets?.vpd)}
                      onDone={refresh}
                    />
                    <PidTuningForm growId={selected} onDone={refresh} />
                    <SimulationForm growId={selected} />
                  </>
                )}
                {growTask === "vorlagen" && (
                  <>
                    <PhaseTemplateForm
                      growId={selected}
                      phases={data.phases}
                      onDone={refresh}
                    />
                    <Link className="button-link" href="/phase-templates">
                      <T>Phasenvorlagen vollständig bearbeiten</T> →
                    </Link>
                  </>
                )}
                {growTask === "messorte" && (
                  <>
                    <Zonen
                      growId={selected}
                      zones={data.zones}
                      sensors={data.sensors}
                      devices={data.devices}
                      onDone={refresh}
                    />
                    <Link href="/setup?bereich=hardware">
                      <T>Sensoren zuordnen</T> →
                    </Link>
                  </>
                )}
                {growTask === "stammdaten" && (
                  <>
                    <GrowName grow={data.grow} onUpdated={refresh} />
                    <NewGrow onDone={refresh} />
                    <ExperimentForm grow={data.grow} grows={grows} onDone={refresh} />
                    {/* Abschliessen/Löschen steht ganz unten (WP-514, vorher auf der
                    eigenen Seite `/grows`) — eine unumkehrbare Aktion gehört ans Ende,
                    nicht zwischen die laufende Einrichtung. */}
                    <GrowRemoval grow={data.grow} onUpdated={refresh} onDeleted={refresh} />
                  </>
                )}
              </>
            )}

            {bereich === "hardware" && (
              <>
                <KnotenHinweis />
                <NewSensor
                  growId={selected}
                  zones={data.zones}
                  sensors={data.sensors}
                  onDone={refresh}
                />
                <NewCamera
                  growId={selected}
                  zones={data.zones}
                  drivers={data.cameraDrivers}
                  cameras={data.cameras}
                  nodes={data.nodes}
                  onDone={refresh}
                />
              </>
            )}

            {bereich === "safety" && (
              <>
                <Voraussetzung
                  erfuellt={data.sensors.length > 0}
                  titel="Sicherheitsgrenzen"
                  grund="Füge zuerst einen Sensor hinzu. Danach kannst du für seine Messgröße Sicherheitsgrenzen festlegen."
                  ziel={() => merkeBereich("hardware")}
                >
                  <SafetyForm
                    growId={selected}
                    current={data.safety.limits}
                    onDone={refresh}
                    startOffen={!geraetesteuerung || data.devices.length === 0}
                  />
                </Voraussetzung>
                {/* **Beides betrifft ausschliesslich Aktorik** (WP-147): ein erlaubter
                    Steuerbereich begrenzt, was geschaltet werden darf, und die
                    Automatikstufe sagt, wie viel die Anlage selbst schalten darf. Ohne
                    Geraete sind das zwei Formulare ueber nichts. Die
                    Sicherheitsgrenzen darueber bleiben — die wirken auch ohne Aktor,
                    als Alarm (`alerts/engine.py:_limit_conditions`). */}
                {geraetesteuerung && (
                  <>
                    <Voraussetzung
                      erfuellt={data.devices.length > 0}
                      titel="Erlaubte Bereiche je Gerät"
                      grund="Füge zuerst ein Gerät hinzu. Danach kannst du seinen erlaubten Steuerbereich festlegen."
                      ziel={() => merkeBereich("hardware")}
                    >
                      <DeviceRangeForm
                        growId={selected}
                        devices={data.devices}
                        current={data.safety.limits}
                        level={data.grow.autonomy_level}
                        onDone={refresh}
                      />
                    </Voraussetzung>
                    <Voraussetzung
                      erfuellt={data.safety.configured && data.devices.length > 0}
                      titel="Automatikstufe"
                      grund="Richte zuerst mindestens ein Gerät und die Sicherheitsgrenzen ein. Danach kannst du die automatische Steuerung freigeben."
                      ziel={() =>
                        merkeBereich(data.devices.length === 0 ? "hardware" : "safety")
                      }
                    >
                      <AutonomyForm
                        growId={selected}
                        current={data.grow.autonomy_level}
                        onDone={refresh}
                      />
                    </Voraussetzung>
                  </>
                )}
              </>
            )}

            {bereich === "benachrichtigungen" && (
              <ChannelForm growId={selected} onDone={refresh} />
            )}

            {bereich === "system" && (
              <>
                {/* Die Betriebsart gilt für die ganze Anlage. */}
                <BetriebsartForm />
                <PasswordForm />
                <AgentTokens />
                <AgentProposals />
                <UserForm />
                <ACInfinityForm />
                <RetentionCard growId={selected} />
                <ExportCard growId={selected} />
              </>
            )}
          </>
        )}
      </div>

      {bereich !== "grow" && (
        <p className="small muted" style={{ marginTop: 16 }}>
          <T>
            Du kannst diese Einstellungen auch über die Programmierschnittstelle (API)
            vornehmen. Die Dokumentation findest du unter
          </T>{" "}
          <a href="/docs" target="_blank" rel="noreferrer">
            /docs
          </a>
          . <T>Zur Übersicht deiner Anlage:</T>{" "}
          <Link href="/">
            <T>Dashboard</T>
          </Link>
          .
        </p>
      )}
    </>
  );
}

/**
 * Die Pflichtschritte einer lauffähigen Anlage, in der Reihenfolge ihrer Abhängigkeit.
 *
 * Steht als eigene Funktion, weil zwei Stellen dieselbe Wahrheit brauchen: die Liste im
 * Überblick **und** die Zahl am Reiter. Zwei Aufzählungen wären zwei Wahrheiten, und die
 * am Reiter würde als erste veralten.
 *
 * **Ohne Gerätesteuerung sind zwei der Schritte keine Pflicht mehr** (WP-147): „Geräte"
 * und „Automatikstufe" beschreiben eine Anlage, die schaltet. Sie stehen zu lassen hiesse,
 * einer reinen Monitoring-Anlage dauerhaft zwei offene Punkte anzuhängen, die sie nie
 * erledigen wird — und die Zahl am Reiter „Überblick" würde nie auf null gehen.
 */
function pflichtSchritte(data: SetupData, geraetesteuerung: boolean): StepProps[] {
  const laufendePhase = data.phases.find((phase) => phase.started_at && !phase.ended_at);
  return [
    {
      done: true,
      label: "Grow angelegt",
      detail: `#${data.grow.number} ${data.grow.name}`,
    },
    {
      done: data.zones.length > 0,
      label: "Zonen",
      goto: "grow",
      detail: data.zones.map((zone) => zone.key).join(", ") || "keine",
    },
    {
      done: data.sensors.length > 0,
      label: "Sensoren",
      goto: "hardware",
      detail: sensorDetail(data.sensors),
      hint:
        data.sensors.length === 0
          ? "Ohne Sensoren bleibt das Dashboard leer."
          : sensorHint(data.sensors),
    },
    ...(geraetesteuerung
      ? [
          {
            done: data.devices.length > 0,
            label: "Schaltbare Geräte",
            goto: "hardware" as const,
            detail: `${data.devices.length} registriert`,
            hint: "Ohne Geräte kann nichts geregelt werden.",
          },
        ]
      : []),
    {
      done: data.safety.configured,
      label: "Sicherheitsgrenzen",
      goto: "safety",
      detail: data.safety.configured ? "gesetzt" : "nicht gesetzt",
      hint: "Ohne Grenzen läuft der Grow ungeschützt (Spec §35).",
    },
    ...(geraetesteuerung
      ? [
          {
            done: data.grow.autonomy_level > 0,
            label: "Automatikstufe",
            goto: "safety" as const,
            detail: String(data.grow.autonomy_level),
            hint:
              data.grow.autonomy_level === 0
                ? "Stufe 0 heisst: keine automatische Steuerung. Analyse und Beobachtung laufen trotzdem; Regeln dürfen erst ab Stufe 1 handeln."
                : undefined,
          },
        ]
      : []),
    {
      done: data.phases.length > 0,
      label: "Phasen",
      goto: "grow",
      detail: laufendePhase?.name ?? "keine laufende",
      hint: "Zielbereiche und Klimastabilität kommen aus der laufenden Phase.",
    },
  ];
}

async function loadSetup(growId: string) {
  const [
    grow,
    zones,
    sensors,
    phases,
    safety,
    devices,
    cameras,
    cameraDrivers,
    aiMode,
    nodes,
  ] = await Promise.all([
    api.grows().then((list) => list.find((item) => item.id === growId)!),
    api.zones(growId),
    api.sensors(growId),
    api.phases(growId),
    api.safety(growId),
    api.deviceStatus(growId),
    api.cameras(growId),
    api.cameraDrivers(),
    api.aiMode(growId),
    api.nodes(),
  ]);
  return {
    grow,
    zones,
    sensors,
    phases,
    safety,
    // Die ganze Liste, nicht nur die Zahl: die Verwaltung braucht sie, und die
    // Checkliste kommt mit `.length` aus.
    devices,
    cameras,
    cameraDrivers: cameraDrivers.drivers,
    aiMode,
    // Nur fuer entfernte Kameras von Belang (WP-548: welcher Pi liefert?) — dieselbe
    // Liste wie bei den Sensoren, hier zusaetzlich geladen statt per eigenem Polling,
    // weil die Kamera-Sektion kein eigenes Intervall braucht.
    nodes,
  };
}

/**
 * Was `loadSetup` liefert — **abgeleitet, nicht zweitgeschrieben.**
 *
 * Eine eigene Schnittstelle daneben waere eine zweite Wahrheit, die still veraltet,
 * sobald `loadSetup` ein Feld dazubekommt.
 */
type SetupData = Awaited<ReturnType<typeof loadSetup>>;

interface StepProps {
  done: boolean;
  label: string;
  detail: string;
  hint?: string;
  /** In welchen Bereich dieser Schritt führt. Fehlt er, gibt es dort nichts zu tun. */
  goto?: Bereich;
}

/**
 * Eine Karte, deren Voraussetzung noch fehlt — **sichtbar, aber gesperrt** (WP-075).
 *
 * Das Ausblenden wäre einfacher und wäre falsch: Wer die Karte nicht sieht, weiss nicht,
 * dass es sie gibt, und sucht eine Funktion, die scheinbar fehlt. Genau diese Lektion hat
 * das Projekt in WP-060 schon einmal bezahlt, als die Oberfläche Karten bei einem
 * Ladefehler wortlos ausblendete.
 *
 * Statt der Karte steht deshalb ihr Titel, der Grund im Klartext und — wo es einen gibt —
 * der Weg dorthin, wo sich die Voraussetzung erfüllen lässt. `ziel={null}` heisst: die
 * Voraussetzung entsteht im selben Bereich, ein Sprung wäre sinnlos.
 */
function Voraussetzung({
  erfuellt,
  titel,
  grund,
  ziel,
  children,
}: {
  erfuellt: boolean;
  titel: string;
  grund: string;
  ziel: (() => void) | null;
  children: React.ReactNode;
}) {
  if (erfuellt) return <>{children}</>;
  return (
    <section className="card locked">
      <h2>
        <T>{titel}</T>
      </h2>
      <p className="small muted">
        <T>{grund}</T>
      </p>
      {ziel && (
        <div className="actions">
          <button className="ghost" onClick={ziel}>
            <T>Einrichten</T>
          </button>
        </div>
      )}
    </section>
  );
}

/**
 * Eine Zeile der Anlagen-Kennzahlen im Überblick.
 *
 * Die Zahl steht rechts und in Tabellenziffern, damit die Spalte untereinander
 * ausgerichtet bleibt — vier Zeilen mit springenden Ziffern lesen sich schlechter als
 * vier mit ruhigen.
 */
function Kennzahl({
  label,
  wert,
  einheit,
  onGoto,
}: {
  label: string;
  wert: number;
  einheit: string;
  onGoto: () => void;
}) {
  return (
    <li className="rowitem">
      <div className="row">
        <strong>
          <T>{label}</T>
        </strong>
        <span className="spacer" />
        <span className="small muted" style={{ fontVariantNumeric: "tabular-nums" }}>
          {wert} · <T>{einheit}</T>
        </span>
        <button className="ghost" onClick={onGoto}>
          <T>Öffnen</T>
        </button>
      </div>
    </li>
  );
}

function Step({ done, label, detail, hint, onGoto }: StepProps & { onGoto?: () => void }) {
  return (
    <li className={done ? "done" : "open"}>
      <span className="mark">{done ? "✓" : "○"}</span>
      <span className="what">
        <T>{label}</T>
        <div className="small muted">
          <T>{detail}</T>
        </div>
        {!done && hint && (
          <div className="small muted">
            <T>{hint}</T>
          </div>
        )}
      </span>
      {/* Ein offener Punkt führt dorthin, wo er erledigt wird. Vorher stand hier nur,
       **dass** etwas fehlt — den passenden Bereich musste man selbst suchen. */}
      {onGoto && (
        <button className="ghost" onClick={onGoto}>
          <T>Einrichten</T>
        </button>
      )}
    </li>
  );
}

// ── Grow ────────────────────────────────────────────────────────────────────────

/** Vorlage mit Phasen und Zielbereichen aus Spec §12 — als Startpunkt, nicht als Zwang. */
/**
 * Die zwei Phasen, die „Phasen anlegen" beim Grow anlegt.
 *
 * **Mit Nacht-Zielbereichen** (WP-146): ohne sie ist der Lichtplan für diesen Grow
 * folgenlos. `merge_night_targets` im Backend legt nachts die `_night`-Bänder über die
 * Tageswerte — gibt es keine, wird rund um die Uhr derselbe Bereich geprüft, und der
 * Lichtplan beantwortet eine Frage, die niemand stellt. Genau so war es hier: die
 * mitgelieferten YAML-Vorlagen führen `temperature_night` seit jeher, diese zwei Phasen
 * nicht — und wer den Grow über die Oberfläche anlegt (die Vorgabe), bekam die dünnere
 * Fassung.
 *
 * Die Werte sind aus `grow/templates/photoperiod-soil-standard.yaml` übernommen, nicht
 * geschätzt: nachts rund 3 K kühler als am Tag, in der Blüte etwas kühler als im Wachstum.
 */
const PHASE_TEMPLATE = [
  {
    name: "vegetative",
    ordinal: 0,
    planned_days: 28,
    targets: {
      temperature: { min: 22, target: 25, max: 28 },
      temperature_night: { min: 20, target: 22, max: 24 },
      humidity: { min: 55, target: 65, max: 72 },
    },
  },
  {
    name: "flowering",
    ordinal: 1,
    planned_days: 56,
    targets: {
      temperature: { min: 22, target: 25, max: 28 },
      temperature_night: { min: 19, target: 21, max: 23 },
      humidity: { min: 45, target: 55, max: 62 },
    },
  },
];

/**
 * Ein Sensor ohne Node ist per MQTT nicht erreichbar: der Ingest findet ihn nur
 * ueber seine Sensor-ID oder ueber Node plus Groesse. Wer ihn im Formular ohne Node
 * anlegt und dann auf Messwerte wartet, wartet vergeblich — darum steht das hier und
 * nicht erst in der Dokumentation.
 */
/**
 * Nodes lassen sich nicht anlegen — sie melden sich selbst per MQTT an (Spec §6).
 * Ein Freitextfeld waere darum eine Falle: ein Tippfehler liefert einen Sensor, der
 * nie einen Wert bekommt. Also nur waehlen, und wenn nichts da ist, sagen warum.
 */
/**
 * Ein **Verweis** auf die Knoten-Seite, kein zweiter Einstieg (WP-200).
 *
 * Hier stand bis WP-200 eine eigene Karte „Neuen Knoten anschliessen", die den Erstflash
 * im Browser startete. Damit gab es dieselbe Aufgabe an zwei Orten und unter zwei Verben:
 * „einrichten" unter Firmware, „anschliessen" hier. Wer einen neuen Knoten hatte, musste
 * raten, welcher der beiden fuer ihn gilt — und in einer Cloud-Instanz war der andere
 * sogar sichtbar, obwohl er dort nie ein Board findet.
 *
 * Jetzt gibt es einen Ort dafuer, und hier steht nur noch der Weg dorthin. **Ein Verweis
 * ist kein Einstieg:** er hat keinen eigenen Ablauf, den jemand pflegen muesste.
 */
function KnotenHinweis() {
  return (
    <div className="card">
      <h3>
        <T>Knoten</T>
      </h3>
      <p className="small muted">
        <T>
          Sensoren hängen an einem Knoten. Ihn einrichten, seinen Zustand sehen und Updates
          verteilen — alles an einer Stelle.
        </T>
      </p>
      <p className="actions">
        <Link className="primary" href="/knoten">
          <T>Zu den Knoten</T>
        </Link>
      </p>
    </div>
  );
}

function nodeHint(nodes: NodeInfo[] | null): string {
  if (nodes === null) return "Wird geladen …";
  if (nodes.length === 0) {
    return "Noch kein Node bekannt. Nodes erscheinen hier von selbst, sobald sie sich per MQTT melden — bis dahin erreichen den Sensor nur Werte, die mit seiner Sensor-ID an die API gehen.";
  }
  return "Der Node, der die Werte per MQTT schickt. Ohne Node erreichen den Sensor nur Werte, die mit seiner Sensor-ID an die API gehen.";
}

function sensorDetail(sensors: Sensor[]): string {
  const withoutNode = sensors.filter((sensor) => sensor.node_id === null).length;
  if (withoutNode === 0) return `${sensors.length} angelegt`;
  return `${sensors.length} angelegt, ${withoutNode} ohne Node`;
}

function sensorHint(sensors: Sensor[]): string | undefined {
  const withoutNode = sensors.filter((sensor) => sensor.node_id === null).length;
  if (withoutNode === 0) return undefined;
  return "Sensoren ohne Node bekommen keine Werte per MQTT — nur über die API mit ihrer Sensor-ID.";
}

/**
 * Den Namen eines Grows aendern (UX-026, hierher umgezogen von `/grows` in WP-514).
 *
 * **Nur den Namen.** Die Id bleibt, wie sie ist: an ihr haengen Messwerte, Bilder,
 * Timeline, Sensoren und die MQTT-Topics der Nodes. Ein Name ist eine Beschriftung, eine
 * Id ist eine Zusage — wer sie tauschte, muesste alles daran Haengende mittauschen.
 */
function GrowName({ grow, onUpdated }: { grow: Grow; onUpdated: () => void }) {
  const [name, setName] = useState(grow.name);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const geaendert = name.trim() !== grow.name && name.trim().length > 0;

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!geaendert || busy) return;
    setBusy(true);
    setError("");
    setDone(false);
    try {
      await api.updateGrow(grow.id, { name: name.trim() });
      setDone(true);
      onUpdated();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card">
      <h2>
        <T>Name</T>
      </h2>
      {error && (
        <p role="alert" className="notice error">
          {error}
        </p>
      )}
      {done && !geaendert && (
        <p role="status" className="notice">
          <T>Name gespeichert.</T>
        </p>
      )}
      <form onSubmit={save}>
        <label>
          <T>Name dieses Grows</T>
          <input
            autoComplete="off"
            maxLength={120}
            value={name}
            onChange={(event) => {
              setName(event.target.value);
              setDone(false);
            }}
            disabled={busy}
          />
        </label>
        <p className="small muted">
          <T>
            Nur die Beschriftung ändert sich. Messwerte, Bilder und Timeline bleiben an
            diesem Grow — sie hängen an seiner Nummer, nicht am Namen.
          </T>
        </p>
        <div className="row">
          <button type="submit" disabled={busy || !geaendert}>
            <T>{busy ? "Wird gespeichert …" : "Namen speichern"}</T>
          </button>
        </div>
      </form>
    </section>
  );
}

/**
 * Grow abschliessen, abbrechen oder endgueltig loeschen (hierher umgezogen von
 * `/grows` in WP-514).
 */
function GrowRemoval({
  grow,
  onUpdated,
  onDeleted,
}: {
  grow: Grow;
  onUpdated: () => void;
  onDeleted: (pending: boolean) => void;
}) {
  const { data, error: loadError } = usePolling(
    () => api.growDeletion(grow.id),
    30000,
    grow.id,
  );
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function finish(status: "completed" | "aborted") {
    setBusy(true);
    setError("");
    try {
      await api.updateGrow(grow.id, { status });
      onUpdated();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  async function remove(event: React.FormEvent) {
    event.preventDefault();
    if (!data?.allowed || confirmation !== grow.name || busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await api.purgeGrow(grow.id, confirmation);
      onDeleted(result.media_cleanup_pending);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }
  return (
    <section className="card">
      <h2>{grow.name}</h2>
      {(error || loadError) && (
        <p role="alert" className="notice error">
          {error || loadError}
        </p>
      )}
      {!data ? (
        <p>
          <T>Löschumfang wird geladen …</T>
        </p>
      ) : !data.allowed ? (
        <>
          <p>
            <T>
              Bitte den Grow zuerst abschließen oder abbrechen. Dabei bleiben alle seine
              Daten erhalten; es entstehen nur keine neuen periodischen Analyseergebnisse
              mehr.
            </T>
          </p>
          <div className="row">
            <button disabled={busy} onClick={() => finish("completed")}>
              <T>Grow abschließen</T>
            </button>
            <button disabled={busy} onClick={() => finish("aborted")}>
              <T>Grow abbrechen</T>
            </button>
          </div>
        </>
      ) : (
        <form onSubmit={remove}>
          <h3>
            <T>Dauerhaft löschen</T>
          </h3>
          <p>
            <T>Diese Daten werden unwiderruflich aus der Anwendung gelöscht:</T>
          </p>
          <dl>
            {Object.entries(data.counts)
              .filter(([, count]) => count > 0)
              .map(([name, count]) => (
                <div className="row" key={name}>
                  <dt>
                    <T>{DELETION_LABELS[name] ?? name}</T>
                  </dt>
                  <dd>{count.toLocaleString()}</dd>
                </div>
              ))}
          </dl>
          <p>
            <T>
              Sensoren, Kameras und Geräte bleiben erhalten. Ihre Grow-Zuordnung wird
              entfernt und sie werden deaktiviert. Sensoren kannst du danach einem neuen
              Grow zuweisen.
            </T>
          </p>
          <p className="small muted">
            <T>
              Bereits versendete Nachrichten, heruntergeladene Exporte und bestehende
              Backups bleiben außerhalb dieser Löschung bestehen.
            </T>
          </p>
          <label>
            <T>Zur Bestätigung den vollständigen Grow-Namen eingeben</T>
            <input
              autoComplete="off"
              value={confirmation}
              onChange={(event) => setConfirmation(event.target.value)}
              disabled={busy}
            />
          </label>
          <div className="row">
            <button
              type="submit"
              disabled={busy || confirmation !== grow.name}
              className="danger"
            >
              <T>{busy ? "Wird gelöscht …" : "Grow mit allen Daten endgültig löschen"}</T>
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

function NewGrow({
  onDone,
  startOffen = false,
}: {
  onDone: () => void;
  /** Beim allerersten Grow gibt es nichts anderes zu tun — dort offen starten. */
  startOffen?: boolean;
}) {
  const [name, setName] = useState("");
  const [plants, setPlants] = useState("1");
  const [medium, setMedium] = useState("Erde");
  const [withPhases, setWithPhases] = useState(true);
  const [withRoomZone, setWithRoomZone] = useState(true);

  const { submit, busy, error, done } = useSubmit(
    () =>
      api.createGrow({
        name,
        plant_count: Number(plants) || 1,
        medium: medium || null,
        zones: [
          { key: "canopy", name: "Pflanzenbestand" },
          ...(withRoomZone ? [{ key: "room", name: "Raum" }] : []),
        ],
        phases: withPhases ? PHASE_TEMPLATE : [],
      }),
    () => {
      setName("");
      onDone();
    },
  );

  return (
    <Karte titel="Grow anlegen" startOffen={startOffen}>
      <FormStatus error={error} done={done} />
      <Field label="Name">
        <TextInput value={name} onChange={setName} placeholder="z. B. Sommer 2026" />
      </Field>
      <div className="form-grid">
        <Field label="Pflanzen">
          <TextInput type="number" value={plants} onChange={setPlants} />
        </Field>
        <Field label="Medium">
          <TextInput value={medium} onChange={setMedium} placeholder="Erde, Kokos, …" />
        </Field>
      </div>
      <Checkbox
        checked={withPhases}
        onChange={setWithPhases}
        label="Wachstums- und Blütephase mit Zielbereichen anlegen"
      />
      <Checkbox
        checked={withRoomZone}
        onChange={setWithRoomZone}
        label="Zusätzlichen Messort im Raum anlegen"
      />
      <div className="actions">
        <button
          className="primary"
          disabled={busy || name.trim().length === 0}
          onClick={() => void submit()}
        >
          <T>Grow anlegen</T>
        </button>
      </div>
      <p className="small muted" style={{ marginTop: 8 }}>
        <T>
          Dein Grow erhält automatisch eine laufende Nummer. Die Automatikstufe startet bei
          0: Die Anlage steuert erst Geräte, wenn du es freigibst.
        </T>
      </p>
    </Karte>
  );
}

// ── Zonen ───────────────────────────────────────────────────────────────────────

/**
 * Messzonen eines Grows anlegen und entfernen (WP-163).
 *
 * **Der Endpunkt gab es seit WP-019, die Oberfläche nie.** `POST /grows/{id}/zones` steht
 * im Backend, `createZone` steht in `lib/api.ts` — aufgerufen hat es keine Seite. Ein neu
 * angelegter Grow bekommt genau eine Zone („Canopy"), und dabei blieb es: wer einen Sensor
 * im Wurzelraum anschliesst, konnte ihm keinen Ort geben.
 *
 * **Warum das mehr ist als ein fehlendes Formular.** §8 des Produktkonzepts nennt die Zone
 * „a place of measurement inside a grow" und macht sie zum tragenden Begriff: 21,4 °C im
 * Raum und 25,2 °C im Bestand sind zur selben Zeit beide richtig, und ein Wert ohne Ort ist
 * irreführend. Ohne anlegbare Zonen bleibt davon eine einzige übrig.
 *
 * **Die fünf Kernzonen stehen zur Auswahl, sind aber keine Vorgabe.** Sie vorzuschlagen
 * spart das Nachschlagen der Schlüssel, die in MQTT-Topics auftauchen; sie einem neuen Grow
 * ungefragt mitzugeben hiesse, vier leere Orte anzulegen, die die meisten nie messen.
 */
const KERNZONEN: { key: string; name: string }[] = [
  { key: "canopy", name: "Pflanzenbestand" },
  { key: "root_zone", name: "Wurzelraum" },
  { key: "room", name: "Raum" },
  { key: "intake", name: "Zuluft" },
  { key: "exhaust", name: "Abluft" },
  { key: "water_tank", name: "Wassertank" },
];

function Zonen({
  growId,
  zones,
  sensors,
  devices,
  onDone,
}: {
  growId: string;
  zones: Zone[];
  sensors: Sensor[];
  devices: DeviceStatus[];
  onDone: () => void;
}) {
  // **Die Namen der Vorschlaege gehen durch `t()`** (WP-164). Sie stehen in einem
  // Objektliteral und nicht als JSX-Text — `scripts/i18n_check.py` findet sie dort nicht,
  // und genau so ist „Wurzelraum" in einer englischen Sitzung deutsch geblieben.
  //
  // **Der einmal angelegte Zonenname bleibt, wie er gespeichert wurde.** Er ist Inhalt des
  // Benutzers, keine Beschriftung der Oberflaeche: wer seine Zone „Topf links" nennt, will
  // sie nicht uebersetzt sehen.
  const { t } = useSprache();
  const [key, setKey] = useState("");
  const [name, setName] = useState("");
  const [pendingDelete, setPendingDelete] = useState<string | null>(null);

  const vorhanden = new Set(zones.map((zone) => zone.key));
  const offen = KERNZONEN.filter((zone) => !vorhanden.has(zone.key));

  const { submit, busy, error, done } = useSubmit(
    () =>
      api.createZone(growId, {
        key: key.trim(),
        name:
          name.trim() ||
          KERNZONEN.find((zone) => zone.key === key.trim())?.name ||
          key.trim(),
      }),
    () => {
      setKey("");
      setName("");
      onDone();
    },
  );

  return (
    <section className="card">
      <h2>
        <T>Messorte</T>
      </h2>
      <p className="small muted">
        <T>
          Ein Messort beschreibt, wo ein Sensor misst — etwa im Pflanzenbestand oder im
          Raum. So lassen sich gleiche Messgrößen an verschiedenen Orten unterscheiden. Bei
          nur einem Sensor brauchst du keine zusätzlichen Messorte.
        </T>
      </p>

      {zones.length > 0 ? (
        <ul className="rows">
          {zones.map((zone) => (
            <li key={zone.id} className="rowitem">
              <span>
                {zone.name}
                <small className="muted">
                  {" "}
                  · {sensors.filter((sensor) => sensor.zone_id === zone.id).length} Sensoren
                  · {devices.filter((device) => device.zone_id === zone.id).length} Geräte
                </small>
              </span>
              <div>
                <details>
                  <summary>
                    <T>Technische Kennung</T>
                  </summary>
                  <code>{zone.key}</code>
                </details>
                {pendingDelete === zone.id ? (
                  <div className="notice">
                    <p>
                      {sensors.filter((sensor) => sensor.zone_id === zone.id).length}{" "}
                      <T>Sensoren und</T>{" "}
                      {devices.filter((device) => device.zone_id === zone.id).length}{" "}
                      <T>Geräte verlieren ihre Ortszuordnung.</T>
                    </p>
                    <DeleteButton
                      label="Messort jetzt entfernen"
                      remove={() => api.deleteZone(growId, zone.id)}
                      onDone={() => {
                        setPendingDelete(null);
                        onDone();
                      }}
                    />
                    <button
                      type="button"
                      className="ghost"
                      onClick={() => setPendingDelete(null)}
                    >
                      <T>Abbrechen</T>
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    className="ghost"
                    onClick={() => setPendingDelete(zone.id)}
                  >
                    <T>Messort entfernen</T>
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="empty">
          <T>Noch kein Messort angelegt.</T>
        </p>
      )}

      <Anlegen titel="Messort hinzufügen">
        <FormStatus error={error} done={done} />
        <div className="form-grid">
          <Field
            label="Ort"
            hint="Wähle, wo gemessen wird. Die technische Kennung wird automatisch gesetzt."
          >
            <Select
              value={key}
              onChange={(wert) => {
                setKey(wert);
                setName(t(KERNZONEN.find((zone) => zone.key === wert)?.name ?? ""));
              }}
              options={[
                { value: "", label: "bitte wählen" },
                ...offen.map((zone) => ({
                  value: zone.key,
                  label: t(zone.name),
                })),
              ]}
            />
          </Field>
          <Field
            label="Name"
            hint="Frei wählbar — so erscheint der Messort in der Anzeige."
          >
            <TextInput value={name} onChange={setName} />
          </Field>
        </div>
        <div className="actions">
          <button className="primary" disabled={busy || !key} onClick={() => void submit()}>
            <T>Messort anlegen</T>
          </button>
        </div>
        {offen.length === 0 && (
          <p className="small muted">
            <T>Alle vorgeschlagenen Messorte sind bereits angelegt.</T>
          </p>
        )}
      </Anlegen>
    </section>
  );
}

// ── Sensor ──────────────────────────────────────────────────────────────────────

function NewSensor({
  growId,
  zones,
  sensors,
  onDone,
}: {
  growId: string;
  zones: Zone[];
  sensors: Sensor[];
  onDone: () => void;
}) {
  const { data: types } = usePolling(() => api.sensorTypes(), 120_000);
  const { data: nodes } = usePolling(() => api.nodes(), 15_000);
  const [typeId, setTypeId] = useState("temperature");
  const [zoneId, setZoneId] = useState("");
  const [name, setName] = useState("");
  const [nodeId, setNodeId] = useState("");
  const [offset, setOffset] = useState("0");

  const { submit, busy, error, done } = useSubmit(
    () =>
      api.createSensor({
        name: name || `${zoneKey(zones, zoneId) ?? "Grow"} ${quantityLabel(typeId)}`,
        sensor_type_id: typeId,
        grow_id: growId,
        zone_id: zoneId || null,
        node_id: nodeId.trim() || null,
        offset: Number(offset) || 0,
      }),
    () => {
      setName("");
      onDone();
    },
  );

  const existing = new Set(
    sensors.map((sensor) => `${sensor.sensor_type_id}/${sensor.zone_id}`),
  );
  const duplicate = existing.has(`${typeId}/${zoneId || null}`);

  return (
    <section className="card">
      {/* **Eine Karte je Ressource, nicht zwei** (WP-075): Liste oben, Formular
          eingeklappt darunter. Vorher standen „Sensor anlegen" und „Sensoren verwalten"
          als getrennte Kacheln nebeneinander, und die zweite sagte meistens nur, dass
          sie leer ist. */}
      <h2>
        <T>Sensoren</T>
      </h2>
      <ReuseSensor growId={growId} onDone={onDone} />
      {sensors.length > 0 ? (
        <ul className={sensors.length >= LISTE_GEDECKELT_AB ? "rows capped" : "rows"}>
          {sensors.map((sensor) => (
            <SensorRow
              key={sensor.id}
              sensor={sensor}
              sensorUnit={types?.find((type) => type.id === sensor.sensor_type_id)?.unit}
              zones={zones}
              sensors={sensors}
              onDone={onDone}
            />
          ))}
        </ul>
      ) : (
        <p className="empty">
          <T>
            Füge deinen ersten Sensor hinzu, damit du Messwerte auf dem Dashboard sehen
            kannst.
          </T>
        </p>
      )}

      <Anlegen titel="Sensor hinzufügen">
        <FormStatus error={error} done={done} />
        <div className="form-grid">
          <Field label="Messgröße">
            <Select
              value={typeId}
              onChange={setTypeId}
              options={(types ?? []).map((type) => ({
                value: type.id,
                label: `${quantityLabel(type.id)} (${type.unit})`,
              }))}
            />
          </Field>
          <Field label="Zone">
            <Select
              value={zoneId}
              onChange={setZoneId}
              options={[
                { value: "", label: "ohne Zone" },
                ...zones.map((zone) => ({ value: zone.id, label: zone.name })),
              ]}
            />
          </Field>
        </div>
        <Field
          label="Name"
          hint="Ohne Angabe wird der Name aus Zone und Messgröße erstellt."
        >
          <TextInput value={name} onChange={setName} />
        </Field>
        <Field label="Knoten" hint={nodeHint(nodes)}>
          <Select
            value={nodeId}
            onChange={setNodeId}
            options={[
              { value: "", label: "ohne Knoten" },
              ...(nodes ?? []).map((node) => ({
                value: node.id,
                label: `${node.id} — ${node.name} (${node.status})`,
              })),
            ]}
          />
        </Field>
        <Field
          label="Messwertkorrektur"
          hint="Zeigt der Sensor zum Beispiel 1,2 °C zu viel an, trage hier −1.2 ein."
        >
          <TextInput type="number" value={offset} onChange={setOffset} />
        </Field>
        {duplicate && (
          <p className="small" style={{ color: "var(--warn)" }}>
            <T>
              Für diese Messgröße und Zone gibt es bereits einen Sensor. Du kannst einen
              weiteren hinzufügen. Für die Kennzahlen wird einer der beiden Sensoren
              verwendet.
            </T>
          </p>
        )}
        <div className="actions">
          <button className="primary" disabled={busy} onClick={() => void submit()}>
            <T>Sensor anlegen</T>
          </button>
        </div>
      </Anlegen>
    </section>
  );
}

function zoneKey(zones: Zone[], zoneId: string): string | null {
  return zones.find((zone) => zone.id === zoneId)?.name ?? null;
}

function fieldHint(field: Driver["config_schema"][string]): string | undefined {
  const parts: string[] = [];
  if (field.type) parts.push(field.type);
  if (field.unit) parts.push(field.unit);
  if (field.default !== undefined) parts.push(`Vorgabe ${String(field.default)}`);
  return parts.length > 0 ? parts.join(" · ") : undefined;
}

/** Leere Felder weglassen, damit die Vorgaben des Treibers greifen. */
function buildConfig(
  driver: Driver | undefined,
  entered: Record<string, string>,
): Record<string, unknown> {
  if (!driver) return {};
  const result: Record<string, unknown> = {};
  for (const [key, field] of Object.entries(driver.config_schema)) {
    const raw = entered[key];
    if (raw === undefined || raw === "") continue;
    if (field.type === "boolean") result[key] = raw === "true";
    else if (field.type === "string") result[key] = raw;
    else result[key] = Number(raw);
  }
  return result;
}

// ── Sicherheitsgrenzen ──────────────────────────────────────────────────────────

/**
 * Sicherheitsgrenzen (Spec §35).
 *
 * Nur die Felder, die man ohne Nachdenken setzen kann. Das Notfall-Halten braucht
 * Gerätekenntnis und bleibt der API vorbehalten — ein Formular, das alles anbietet,
 * verleitet dazu, Grenzen zu setzen, die man nicht versteht. Die erlaubten Bereiche je Gerät
 * haben ihr eigenes Formular, weil sie ab Autonomie-Level 4 die Bedingung dafür sind, dass
 * die Anlage überhaupt handelt (§3).
 *
 * **Das Speichern trägt die nicht bearbeiteten Grenzen mit.** `PUT /safety/{grow}` ersetzt
 * vollständig — bewusst, damit sichtbar ist, was gilt. Ein Formular, das nur seine eigenen
 * Felder sendet, löscht dabei alles andere: die Gerätebereiche und das Notfall-Halten waren
 * nach einem Klick auf „Übernehmen" still verschwunden. Gefunden beim Bauen der
 * Gerätebereiche, nicht durch einen Test.
 */
function SafetyForm({
  growId,
  current,
  onDone,
  startOffen,
}: {
  growId: string;
  current: Record<string, unknown>;
  onDone: () => void;
  startOffen: boolean;
}) {
  const asText = (key: string) => {
    const value = current[key];
    return typeof value === "number" ? String(value) : "";
  };

  const [maxTemperature, setMaxTemperature] = useState(asText("max_temperature"));
  const [minTemperature, setMinTemperature] = useState(asText("min_temperature"));
  const [maxHumidity, setMaxHumidity] = useState(asText("max_humidity"));
  const [maxOutput, setMaxOutput] = useState(asText("max_device_output"));
  // **Vorbelegt mit fünf Minuten, wenn nichts gesetzt ist** (WP-119).
  //
  // Leer heisst nicht „Vorgabe", sondern **keine Ausfallwarnung**: ohne diesen Wert
  // meldet niemand, wenn ein Sensor verstummt. Für eine reine Überwachungsanlage ist das
  // die wichtigste Zusage überhaupt — ein stiller Sensor sieht auf jedem Dashboard aus
  // wie ein stabiles Klima.
  //
  // Warum 300 s: der Knoten im Zelt sendet alle elf Sekunden, das sind rund 27 verpasste
  // Meldungen in Folge — kein Zufall mehr, sondern ein Ausfall. Kürzer wäre anfällig für
  // Fehlalarme (ein WLAN-Aussetzer oder ein Router-Neustart dauert leicht eine Minute),
  // deutlich länger hiesse, einen echten Ausfall eine halbe Stunde lang nicht zu
  // bemerken — und in einer halben Stunde wandert die Temperatur in einem Zelt weit.
  const [staleTimeout, setStaleTimeout] = useState(
    asText("sensor_stale_timeout_s") || "300",
  );

  const { submit, busy, error, done } = useSubmit(
    () =>
      api.setSafety(growId, {
        // Erst alles Bestehende, dann die bearbeiteten Felder: der Endpunkt ersetzt
        // vollständig, und was hier fehlt, ist danach weg.
        ...current,
        ...numberOrOmit("max_temperature", maxTemperature),
        ...numberOrOmit("min_temperature", minTemperature),
        ...numberOrOmit("max_humidity", maxHumidity),
        ...numberOrOmit("max_device_output", maxOutput),
        ...numberOrOmit("sensor_stale_timeout_s", staleTimeout),
      }),
    onDone,
  );

  return (
    <Karte titel="Sicherheitsgrenzen" startOffen={startOffen}>
      <FormStatus error={error} done={done} />
      <div className="form-grid">
        <Field label="Temperatur max °C">
          <TextInput type="number" value={maxTemperature} onChange={setMaxTemperature} />
        </Field>
        <Field label="Temperatur min °C">
          <TextInput type="number" value={minTemperature} onChange={setMinTemperature} />
        </Field>
        <Field label="Feuchte max %">
          <TextInput type="number" value={maxHumidity} onChange={setMaxHumidity} />
        </Field>
        <Field label="Geräteausgang max %" hint="Gilt für alle Geräte.">
          <TextInput type="number" value={maxOutput} onChange={setMaxOutput} />
        </Field>
        <Field
          label="Sensor-Wartezeit (s)"
          hint={
            "Meldet einen Sensor, der so lange nichts mehr liefert. Leer heisst: keine " +
            "Ausfallwarnung. Fünf Minuten sind ein guter Wert — kurz genug, um einen " +
            "Ausfall zu bemerken, lang genug, um einen WLAN-Aussetzer zu überstehen."
          }
        >
          <TextInput type="number" value={staleTimeout} onChange={setStaleTimeout} />
        </Field>
      </div>
      <div className="actions">
        <button className="primary" disabled={busy} onClick={() => void submit()}>
          <T>Grenzen speichern</T>
        </button>
      </div>
      <p className="small muted" style={{ marginTop: 8 }}>
        <T>
          Beim Speichern werden die bisherigen Sicherheitsgrenzen vollständig ersetzt. Für
          leere Felder entfällt die Prüfung. Erlaubte Bereiche je Gerät und das Halten eines
          Gerätezustands im Notfall werden über die API festgelegt. Dafür musst du die
          Eigenschaften der Geräte kennen.
        </T>
      </p>
    </Karte>
  );
}

function numberOrOmit(key: string, raw: string): Record<string, number> {
  const parsed = Number(raw);
  return raw.trim() === "" || Number.isNaN(parsed) ? {} : { [key]: parsed };
}

/**
 * Erlaubte Bereiche je Gerät (Spec §3, Level 4; §34).
 *
 * **Ohne diese Angabe handelt die Anlage auf Level 4 nicht.** §3 nennt dort „innerhalb
 * definierter Wertebereiche" und gibt Beispiele mit konkreten Grenzen — „Exhaust allowed range
 * 30–75 %". Das Wort *definiert* ist die Bedingung, und der Autopilot hält sich daran: kein
 * Bereich, kein selbständiges Schalten.
 *
 * Leere Felder heissen **kein Bereich** für dieses Gerät, nicht 0–100: ein voreingestellter
 * Bereich wäre eine Erlaubnis, die niemand bewusst gegeben hat.
 */
function DeviceRangeForm({
  growId,
  devices,
  current,
  level,
  onDone,
}: {
  growId: string;
  devices: DeviceStatus[];
  current: Record<string, unknown>;
  level: number;
  onDone: () => void;
}) {
  const stored = (current["device_ranges"] ?? {}) as Record<
    string,
    { minimum?: number; maximum?: number }
  >;
  const [ranges, setRanges] = useState<Record<string, { min: string; max: string }>>(
    Object.fromEntries(
      devices.map((device) => [
        device.device_id,
        {
          min: stored[device.device_id]?.minimum?.toString() ?? "",
          max: stored[device.device_id]?.maximum?.toString() ?? "",
        },
      ]),
    ),
  );

  const { submit, busy, error, done } = useSubmit(
    () =>
      api.setSafety(growId, {
        ...current,
        device_ranges: Object.fromEntries(
          Object.entries(ranges)
            .filter(([, value]) => value.min !== "" || value.max !== "")
            .map(([deviceId, value]) => [
              deviceId,
              {
                minimum: value.min === "" ? 0 : Number(value.min),
                maximum: value.max === "" ? 100 : Number(value.max),
              },
            ]),
        ),
      }),
    onDone,
  );

  if (devices.length === 0) return null;

  return (
    <Karte titel="Erlaubte Bereiche je Gerät">
      <p className="small muted" style={{ marginBottom: 8 }}>
        <T>
          Die Leistung des Geräts in Prozent — 0 % ist aus, 100 % ist volle Leistung (bei
          einem Lüfter also die Drehzahl, bei einem Dimmer die Helligkeit). Trag hier ein,
          in welchem Bereich sich das Gerät bewegen darf: „Abluft 30–75” heisst, sie läuft
          nie langsamer als 30 % und nie schneller als 75 %, egal was Regeln oder die Anlage
          sonst berechnen. Leer heisst kein Bereich festgelegt — nicht 0–100.
        </T>
      </p>
      <FormStatus error={error} done={done} />
      {devices.map((device) => (
        <div className="row" key={device.device_id} style={{ marginBottom: 8 }}>
          <span className="name" style={{ minWidth: 140 }}>
            {device.name}
          </span>
          <input
            style={{ width: 80 }}
            placeholder="min %"
            value={ranges[device.device_id]?.min ?? ""}
            onChange={(event) =>
              setRanges({
                ...ranges,
                [device.device_id]: {
                  min: event.currentTarget.value,
                  max: ranges[device.device_id]?.max ?? "",
                },
              })
            }
          />
          <input
            style={{ width: 80 }}
            placeholder="max %"
            value={ranges[device.device_id]?.max ?? ""}
            onChange={(event) =>
              setRanges({
                ...ranges,
                [device.device_id]: {
                  min: ranges[device.device_id]?.min ?? "",
                  max: event.currentTarget.value,
                },
              })
            }
          />
        </div>
      ))}
      <div className="actions">
        <button className="primary" disabled={busy} onClick={() => void submit()}>
          <T>Übernehmen</T>
        </button>
      </div>
      <p className="small muted" style={{ marginTop: 8 }}>
        {level >= 4 ? (
          <T>
            Automatikstufe 4: die Anlage schaltet selbst — aber nur Geräte, für die hier ein
            Bereich steht, und nur innerhalb davon.
          </T>
        ) : (
          <T>
            Ab Automatikstufe 4 handelt die Anlage innerhalb dieser Bereiche selbst (§3).
            Bis dahin begrenzen sie nur, was Regeln und Freigaben schalten dürfen.
          </T>
        )}
      </p>
    </Karte>
  );
}

/**
 * Benutzer und Rollen (Spec §57, WP-031b).
 *
 * **Nur für einen Owner sichtbar** — die Liste der Konten ist die Liste der Angriffsziele,
 * und der Endpunkt lehnt sie für alle anderen ohnehin ab. Ohne Anmeldung erscheint die Karte
 * gar nicht: eine Anlage ohne Benutzer verwaltet keine.
 */
function UserForm() {
  const { data: status, refresh: refreshStatus } = usePolling(
    () => api.authStatus(),
    60_000,
  );
  const [reloadKey, setReloadKey] = useState(0);
  const { data: users } = usePolling(
    () => (status?.role === "owner" ? api.users() : Promise.resolve(null)),
    0,
    `${status?.role ?? "-"}-${reloadKey}`,
  );
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState("viewer");
  const { submit, busy, error, done } = useSubmit(
    () => api.createUser({ name, password, role }),
    () => {
      setName("");
      setPassword("");
      setReloadKey((value) => value + 1);
      refreshStatus();
    },
  );

  if (status?.role !== "owner") return null;

  return (
    <Karte titel="Benutzer">
      <FormStatus error={error} done={done} />
      {(users ?? []).map((user) => (
        <div className="row" key={user.id} style={{ marginBottom: 6 }}>
          <span className="name" style={{ minWidth: 140 }}>
            {user.name}
            {!user.enabled && " (abgeschaltet)"}
          </span>
          <Select
            value={user.role}
            onChange={(value) => {
              void api
                .updateUser(user.id, { role: value })
                .then(() => setReloadKey((key) => key + 1));
            }}
            options={ROLES}
          />
          <span className="spacer" />
          {user.name !== status.logged_in_as && (
            <button
              className="ghost"
              onClick={() => {
                void api
                  .updateUser(user.id, { enabled: !user.enabled })
                  .then(() => setReloadKey((key) => key + 1));
              }}
            >
              {user.enabled ? "abschalten" : "freigeben"}
            </button>
          )}
        </div>
      ))}

      <div className="row" style={{ marginTop: 12 }}>
        <input
          placeholder="Name"
          value={name}
          onChange={(event) => setName(event.currentTarget.value)}
        />
        <input
          type="password"
          placeholder="Passwort (mind. 10 Zeichen)"
          value={password}
          onChange={(event) => setPassword(event.currentTarget.value)}
        />
        <Select value={role} onChange={setRole} options={ROLES} />
        <button
          className="primary"
          disabled={busy || !name || !password}
          onClick={() => void submit()}
        >
          <T>Anlegen</T>
        </button>
      </div>

      <p className="small muted" style={{ marginTop: 8 }}>
        <T>Zugänge werden</T>{" "}
        <strong>
          <T>deaktiviert und bleiben gespeichert</T>
        </strong>
        : So bleibt im Protokoll nachvollziehbar, wer eine Änderung vorgenommen hat. Deinen
        eigenen Zugang und den letzten Zugang mit der Rolle „owner“ kannst du nicht
        deaktivieren. Damit bleibt der Zugriff auf die Anlage erhalten.
      </p>
    </Karte>
  );
}

/**
 * Wann ein Kanal etwas schickt — dieselbe Liste beim Anlegen und beim Bearbeiten.
 *
 * Die Werte sind die des Servers (`SEVERITY_ORDER`), und er weist alles andere zurück: ein
 * Tippfehler hier wäre kein Tippfehler, sondern eine stille Änderung der Alarmschwelle.
 */
const SCHWEREGRADE = [
  { value: "info", label: "ab Info" },
  { value: "warning", label: "ab Warnung" },
  { value: "critical", label: "nur kritisch" },
];

/**
 * Zustellkanäle für Alarme (Spec §38, §60, WP-033b).
 *
 * **Der Knopf „Probemeldung" ist der Grund für diese Karte.** Ein Zustellweg, der nie
 * ausprobiert wurde, ist eine Vermutung — der Fehler zeigt sich sonst zum ersten Mal in der
 * Nacht, in der die Pumpe klemmt.
 *
 * Geheimnisse kommen vom Server als `***` zurück; das Feld bleibt beim Bearbeiten leer, und
 * wer nichts einträgt, ändert nichts. Ein Formular, das `***` zurückschickt, würde die URL
 * mit drei Sternen überschreiben.
 */
function ChannelForm({ growId, onDone }: { growId: string; onDone: () => void }) {
  const [reloadKey, setReloadKey] = useState(0);
  const { data: channels } = usePolling(
    () => api.notificationChannels(growId),
    60_000,
    `${growId}-${reloadKey}`,
  );
  const { data: kinds } = usePolling(() => api.notifierKinds(), 0);
  const [name, setName] = useState("");
  const [severity, setSeverity] = useState("warning");
  // **Kanaltyp und Felder kommen aus dem Plugin** (WP-111), nicht aus diesem Formular.
  // Vorher stand hier `channel_type: "webhook"` fest verdrahtet und ein einziges
  // URL-Feld — damit liess sich E-Mail gar nicht einrichten, obwohl der Treiber seit
  // WP-090 existiert. Jeder kuenftige Kanal erscheint jetzt ohne Frontend-Aenderung.
  const [typ, setTyp] = useState("");
  const [felder, setFelder] = useState<Record<string, string>>({});

  const gewaehlt = (kinds?.kinds ?? []).find((kind) => kind.key === typ);
  const pflichtfelderGefuellt = Object.entries(gewaehlt?.config_schema ?? {})
    .filter(([, feld]) => feld.required)
    .every(([schluessel]) => (felder[schluessel] ?? "").trim() !== "");

  const { submit, busy, error, done } = useSubmit(
    () =>
      api.createChannel({
        name,
        channel_type: typ,
        // Leere Felder gar nicht erst mitschicken: ein optionales Feld, das als leerer
        // Text ankommt, ist fuer den Treiber etwas anderes als ein fehlendes.
        config: Object.fromEntries(
          Object.entries(felder).filter(([, wert]) => wert.trim() !== ""),
        ),
        grow_id: growId,
        min_severity: severity,
      }),
    () => {
      setName("");
      setFelder({});
      setReloadKey((value) => value + 1);
      onDone();
    },
    // **Nicht zuklappen.** Der Hinweis darunter sagt es selbst: der nächste Schritt ist
    // "Probemeldung" am gerade angelegten Kanal — die Karte muss dafür offen bleiben.
    null,
  );

  return (
    <Karte titel="Benachrichtigungen" startOffen>
      <FormStatus error={error} done={done} />
      {(channels ?? []).length === 0 && (
        <p className="empty">
          <T>
            Noch kein Benachrichtigungskanal eingerichtet. Alarme werden in der App
            angezeigt, auch ohne Internetverbindung. Richte einen Kanal ein, wenn du
            zusätzlich außerhalb der App benachrichtigt werden möchtest.
          </T>
        </p>
      )}
      {(channels ?? []).map((channel) => (
        <ChannelRow
          key={channel.id}
          channel={channel}
          art={(kinds?.kinds ?? []).find((kind) => kind.key === channel.channel_type)}
          onDone={() => setReloadKey((value) => value + 1)}
        />
      ))}

      <div className="row" style={{ marginTop: 12 }}>
        <input
          placeholder="Name (z. B. Telefon von Thomas)"
          value={name}
          onChange={(event) => setName(event.currentTarget.value)}
        />
        <Select
          value={typ}
          onChange={(wert) => {
            setTyp(wert);
            // Felder beim Wechsel leeren: ein stehengebliebener Bot-Token in einem
            // E-Mail-Kanal waere ein stiller Fehler.
            setFelder({});
          }}
          options={[
            { value: "", label: "— Kanal wählen —" },
            ...(kinds?.kinds ?? [])
              // Webhook steht nicht mehr zur Auswahl (WP-111): er ist ein
              // Entwicklerwerkzeug, kein Kundenkanal — wer ihn braucht, kennt die API.
              // Ein bereits eingerichteter Webhook bleibt oben in der Liste sichtbar und
              // bearbeitbar: verschwinden soll der Weg dorthin, nicht ein Kanal, der
              // jemandem gerade Alarme zustellt.
              .filter((kind) => kind.key !== "webhook")
              .map((kind) => ({
                value: kind.key,
                label: kind.description || kind.key,
              })),
          ]}
        />
        <Select value={severity} onChange={setSeverity} options={SCHWEREGRADE} />
      </div>

      {gewaehlt && (
        <div className="form-grid" style={{ marginTop: 10 }}>
          {Object.entries(gewaehlt.config_schema).map(([schluessel, feld]) => (
            <Field
              key={schluessel}
              label={`${feld.label ?? schluessel}${feld.required ? " *" : ""}`}
              hint={feld.hint}
            >
              <TextInput
                type={feld.type === "number" ? "number" : "text"}
                value={felder[schluessel] ?? ""}
                onChange={(wert) => setFelder({ ...felder, [schluessel]: wert })}
              />
            </Field>
          ))}
        </div>
      )}

      <div className="actions" style={{ marginTop: 10 }}>
        <button
          className="primary"
          disabled={busy || !name || !typ || !pflichtfelderGefuellt}
          onClick={() => void submit()}
        >
          <T>Anlegen</T>
        </button>
        <span className="small muted">
          <T>Nach dem Anlegen mit</T>{" "}
          <strong>
            <T>Probemeldung</T>
          </strong>{" "}
          <T>prüfen, ob die Nachricht bei dir ankommt.</T>
        </span>
      </div>

      <p className="small muted" style={{ marginTop: 8 }}>
        <T>
          Du kannst aus den installierten Benachrichtigungskanälen wählen. Vertrauliche
          Angaben wie Bot-Token und Webhook-URL werden nach dem Speichern nicht mehr
          angezeigt.
        </T>{" "}
        <strong>
          <T>
            Wähle die Dringlichkeit so, dass du nur die für dich relevanten Meldungen
            erhältst
          </T>
        </strong>{" "}
        <T>— so bleiben kritische Alarme leichter im Blick.</T>
      </p>
    </Karte>
  );
}

/**
 * Ein eingerichteter Kanal: Zustand, Probemeldung, Bearbeiten (WP-173).
 *
 * **Vorher liess sich nur die Konfiguration aendern** (WP-112). Name und Dringlichkeit
 * standen im Anlegeformular und danach nie wieder — wer seinen Telegram-Kanal umbenennen
 * oder von „ab Warnung" auf „nur kritisch" stellen wollte, musste ihn loeschen und neu
 * anlegen, mitsamt Bot-Token.
 *
 * **Sichtbare Werte stehen im Feld, Geheimnisse bleiben leer.** Die Chat-Id kommt aus der
 * API zurueck und wird darum vorbelegt: man soll sehen, was eingestellt ist, bevor man es
 * aendert. Der Bot-Token kommt nicht zurueck (§58) — sein Feld bleibt leer und heisst
 * „unveraendert", solange nichts darin steht.
 */
function ChannelRow({
  channel,
  art,
  onDone,
}: {
  channel: NotificationChannel;
  art: NotifierKind | undefined;
  onDone: () => void;
}) {
  const { t } = useSprache();
  const klappe = useKlappe();
  const [name, setName] = useState(channel.name);
  const [severity, setSeverity] = useState(channel.min_severity);
  const [felder, setFelder] = useState<Record<string, string>>({});
  const [probe, setProbe] = useState<string | null>(null);

  const schema = art?.config_schema ?? {};
  const istGeheim = (schluessel: string) => (art?.secret_fields ?? []).includes(schluessel);
  const gespeichert = (schluessel: string) => String(channel.config[schluessel] ?? "");

  const oeffnen = () => {
    setName(channel.name);
    setSeverity(channel.min_severity);
    setFelder(
      Object.fromEntries(
        Object.keys(schema).map((schluessel) => [
          schluessel,
          istGeheim(schluessel) ? "" : gespeichert(schluessel),
        ]),
      ),
    );
    klappe.umschalten();
  };

  /**
   * Was an den Server geht — **nur das Geaenderte**.
   *
   * Wirft bei einer unbrauchbaren Eingabe; `useSubmit` faengt das und zeigt den Satz an.
   */
  const koerper = (): Record<string, unknown> => {
    if (name.trim() === "") throw new Error(t("Der Name darf nicht leer bleiben."));

    const config: Record<string, unknown> = {};
    for (const [schluessel, feld] of Object.entries(schema)) {
      const wert = (felder[schluessel] ?? "").trim();
      const bezeichnung = feld.label ?? schluessel;
      if (istGeheim(schluessel)) {
        // Leer heisst unveraendert: der gespeicherte Wert kommt nie zurueck, das
        // Formular kann ihn also gar nicht mitschicken.
        if (wert !== "") config[schluessel] = wert;
        continue;
      }
      if (wert === gespeichert(schluessel)) continue;
      if (wert === "") {
        if (feld.required) {
          throw new Error(`${bezeichnung}: ${t("Dieses Feld darf nicht leer sein.")}`);
        }
        // **Ausdruecklich `null`.** Weglassen hiesse „unveraendert" — und dann liesse
        // sich eine einmal gesetzte Zeitgrenze nie wieder loswerden.
        config[schluessel] = null;
        continue;
      }
      const zahl = feld.type === "number" || feld.type === "integer";
      if (zahl && Number.isNaN(Number(wert))) {
        throw new Error(`${bezeichnung}: ${t("Bitte eine Zahl eintragen.")}`);
      }
      config[schluessel] = zahl ? Number(wert) : wert;
    }

    const body: Record<string, unknown> = {};
    if (name.trim() !== channel.name) body.name = name.trim();
    if (severity !== channel.min_severity) body.min_severity = severity;
    if (Object.keys(config).length > 0) body.config = config;
    return body;
  };

  const save = useSubmit(
    async () => {
      const body = koerper();
      // Nichts geaendert, nichts schicken. „Gespeichert" fuer eine Aenderung, die es
      // nicht gab, ist eine Unwahrheit.
      if (Object.keys(body).length > 0) await api.updateChannel(channel.id, body);
    },
    onDone,
    klappe,
  );
  const umschalten = useSubmit(
    () => api.updateChannel(channel.id, { enabled: !channel.enabled }),
    onDone,
  );

  const abbrechen = () => {
    setFelder({});
    klappe.schliessen();
  };

  const testen = () => {
    setProbe("…");
    void api.testChannel(channel.id).then((ergebnis) => {
      setProbe(ergebnis.delivered ? t("zugestellt") : ergebnis.detail);
      onDone();
    });
  };

  const schwelle =
    SCHWEREGRADE.find((stufe) => stufe.value === channel.min_severity)?.label ??
    channel.min_severity;

  return (
    <div className="rowitem">
      <div className="row">
        <span className={`dot ${channel.healthy ? "ok" : "down"}`} />
        <span className="name">{channel.name}</span>
        <span className="small muted">
          {channel.channel_type} · {t(schwelle)}
          {!channel.enabled && ` · ${t("abgeschaltet")}`}
          {channel.grow_id === null && ` · ${t("für alle Grows")}`}
        </span>
        <span className="spacer" />
        <button type="button" className="ghost" onClick={testen}>
          {t("Probemeldung")}
        </button>
        {/* Eigenes Oeffnen statt `klappe.umschalten`: die Felder muessen vorbelegt sein,
            bevor der Bereich aufgeht — ein leeres Namensfeld saehe aus wie „kein Name". */}
        <BearbeitenKnopf klappe={{ ...klappe, umschalten: oeffnen }} />
      </div>

      {klappe.offen && (
        <div style={{ marginTop: 12 }}>
          <FormStatus error={save.error} done={save.done} />
          <div className="form-grid">
            <Field
              label="Name"
              hint="Nur die Bezeichnung in dieser Liste — sie steht in keiner Nachricht."
            >
              <TextInput value={name} onChange={setName} />
            </Field>
            <Field
              label="Ab welcher Dringlichkeit"
              hint="Darunter wird nichts geschickt. Der Alarm steht trotzdem in der App."
            >
              <Select value={severity} onChange={setSeverity} options={SCHWEREGRADE} />
            </Field>
            {Object.entries(schema).map(([schluessel, feld]) => (
              <Field
                key={schluessel}
                label={feld.label ?? schluessel}
                hint={
                  istGeheim(schluessel)
                    ? "Leer lassen heisst: unverändert. Der gespeicherte Wert wird nie angezeigt."
                    : feld.hint
                }
              >
                <TextInput
                  type={
                    feld.type === "number" || feld.type === "integer" ? "number" : "text"
                  }
                  value={felder[schluessel] ?? ""}
                  onChange={(wert) => setFelder({ ...felder, [schluessel]: wert })}
                />
              </Field>
            ))}
          </div>
          <EditAktionen
            save={save}
            abbrechen={abbrechen}
            weitere={
              <>
                <button
                  type="button"
                  className="ghost"
                  disabled={umschalten.busy}
                  onClick={() => void umschalten.submit()}
                >
                  <T>{channel.enabled ? "Abschalten" : "Wieder einschalten"}</T>
                </button>
                <DeleteButton
                  label="Löschen"
                  remove={() => api.deleteChannel(channel.id)}
                  onDone={onDone}
                />
              </>
            }
          />
          <p className="small muted" style={{ marginTop: 8 }}>
            <T>
              Nach einer Änderung an den Zugangsdaten mit „Probemeldung“ prüfen, ob die
              Nachricht immer noch ankommt.
            </T>
          </p>
        </div>
      )}

      {probe && <p className="small">{probe}</p>}
      {channel.last_error && (
        <p className="small muted">
          {t("Letzte Zustellung fehlgeschlagen")}: {channel.last_error}
          {channel.last_error_at && ` (${dateTime(channel.last_error_at)})`}
        </p>
      )}
      {!channel.last_error && channel.last_success_at && (
        <p className="small muted">
          {t("Zuletzt zugestellt")}: {dateTime(channel.last_success_at)}
        </p>
      )}
    </div>
  );
}

/**
 * Aufbewahrung von Bildern (Spec §26, WP-044).
 *
 * **Die Vorschau steht vor dem Knopf.** Eine Regel, die Bilder löscht, ist eine Entscheidung
 * über Datenverlust — wer sie ausführt, soll vorher sehen, was verschwindet und was bleibt.
 */
function RetentionCard({ growId }: { growId: string }) {
  const [reloadKey, setReloadKey] = useState(0);
  const [result, setResult] = useState<string | null>(null);
  const { data, error } = usePolling(
    () => api.retentionPreview(growId),
    0,
    `${growId}-${reloadKey}`,
  );

  // Ein Ladefehler darf die Karte nicht ausblenden (WP-060): in `data` sieht er genauso
  // aus wie „noch nichts da", und der Betreiber sucht dann eine Funktion, die es gibt.
  if (error) {
    return (
      <section className="card">
        <h2>
          <T>Bilder aufbewahren</T>
        </h2>
        <p className="notice">{error}</p>
      </section>
    );
  }
  if (!data) return null;

  return (
    <section className="card">
      <h2>
        <T>Bilder aufbewahren</T>
      </h2>
      <p className="small muted">{data.note}</p>
      {data.keep_days > 0 && (
        <>
          <div className="reading">
            <span className="name">
              <T>Zum Entfernen vorgesehen</T>
            </span>
            <span className="figure">{data.would_delete}</span>
          </div>
          <div className="reading">
            <span className="name">
              <T>Bleibt als Tagesbild</T>
            </span>
            <span className="figure">{data.kept_daily}</span>
          </div>
          <div className="reading">
            <span className="name">
              <T>Geschützt (Tagesbild, manuell, Ereignis)</T>
            </span>
            <span className="figure">{data.protected}</span>
          </div>
          <div className="actions">
            <button
              disabled={data.would_delete === 0}
              onClick={() => {
                void api.runRetention(growId).then((done) => {
                  setResult(`${done.deleted} Bilder entfernt.`);
                  setReloadKey((value) => value + 1);
                });
              }}
            >
              <T>Jetzt aufräumen</T>
            </button>
          </div>
        </>
      )}
      {result && <p className="small">{result}</p>}
      <p className="small muted">
        <T>Die Aufbewahrungsfrist wird festgelegt über</T>{" "}
        <code>MOTHERPLANT_IMAGE_RETENTION_DAYS</code> <T>und ist standardmäßig</T>{" "}
        <strong>
          <T>aus</T>
        </strong>
        <T>
          : Erst mit einer festgelegten Frist werden Bilder automatisch entfernt. Hinweise
          auf knappen Speicherplatz findest du unter
        </T>{" "}
        <code>/health</code>.
      </p>
    </section>
  );
}

const ROLES = [
  { value: "viewer", label: "viewer — ansehen" },
  { value: "operator", label: "operator — bedienen" },
  { value: "admin", label: "admin — einrichten" },
  { value: "owner", label: "owner — auch Benutzer verwalten" },
];

const LEVELS = LEVEL_SELECT_OPTIONS;

/** Zeigt, was eine weiter gefasste Automatik gerade selbst erledigt hätte (WP-494) — nur
 * solange die Anlage noch nicht auf dieser Stufe läuft. Der Text kommt fertig formuliert
 * vom Server (`GrowEvent.note`); hier wird nur das jüngste Ereignis der letzten 24 h
 * gesucht, keine eigene Übersetzung technischer Begriffe. */
function AutopilotShadowHint({ growId }: { growId: string }) {
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    let aktiv = true;
    api
      .timeline(growId)
      .then((entries) => {
        if (!aktiv) return;
        const grenze = Date.now() - 24 * 60 * 60 * 1000;
        const juengstes = entries
          .filter(
            (entry) =>
              entry.type === "autopilot_shadow" && Date.parse(entry.occurred_at) >= grenze,
          )
          .sort((a, b) => Date.parse(b.occurred_at) - Date.parse(a.occurred_at))[0];
        setNote(juengstes?.note ?? null);
      })
      .catch(() => setNote(null));
    return () => {
      aktiv = false;
    };
  }, [growId]);

  if (!note) return null;
  return (
    <p className="small muted" style={{ marginTop: 8 }}>
      {note}
    </p>
  );
}

function AutonomyForm({
  growId,
  current,
  onDone,
}: {
  growId: string;
  current: number;
  onDone: () => void;
}) {
  const [level, setLevel] = useState(String(current));
  const { submit, busy, error, done } = useSubmit(
    () => api.updateGrow(growId, { autonomy_level: Number(level) }),
    onDone,
  );

  return (
    <Karte titel="Automatikstufe">
      <FormStatus error={error} done={done} />
      <Field
        label="Stufe"
        hint="Die Analyse läuft auf jeder Stufe. Stufe 0 blockiert nur automatische Steuerung."
      >
        <Select value={level} onChange={setLevel} options={LEVELS} />
      </Field>
      <div className="actions">
        <button className="primary" disabled={busy} onClick={() => void submit()}>
          <T>Übernehmen</T>
        </button>
      </div>
      <p className="small muted" style={{ marginTop: 8 }}>
        <T>
          Die Anlage analysiert jeden aktiven Grow auf jeder Stufe — die Stufe legt nur
          fest, was daraus geschehen darf. Ab Stufe 1 dürfen eingerichtete Regeln Geräte
          schalten. Ab Stufe 2 entstehen neue Empfehlungen. Ab Stufe 3 kannst du diese per
          Knopfdruck freigeben und ausführen; im Protokoll wird die Änderung dir zugeordnet.
          Ab
        </T>{" "}
        <strong>
          <T>Stufe 4</T>
        </strong>{" "}
        <T>kann die KI Geräte selbst steuern, jedoch</T>{" "}
        <strong>
          <T>nur</T>
        </strong>{" "}
        <T>
          bei Geräten mit einem festgelegten erlaubten Bereich (siehe „Erlaubte Bereiche je
          Gerät“). Auf Stufe 5 genügen die allgemeinen Sicherheitsgrenzen.
        </T>
      </p>
      {current >= 1 && current < 4 && <AutopilotShadowHint growId={growId} />}
    </Karte>
  );
}

// ── Feuchte-Führung (WP-471) ──────────────────────────────────────────────────

const LEADING_METRIC_OPTIONS = [
  { value: "vpd", label: "VPD (Standard) — Feuchteband aus dem VPD-Ziel berechnet" },
  {
    value: "temperature+humidity",
    label: "Temperatur + Feuchte getrennt — Feuchteband direkt aus dieser Phase",
  },
  {
    value: "vpd_all_actuators",
    label:
      "VPD für alle Klimaaktoren — Temperatur und Feuchte gemeinsam aus dem VPD-Ziel berechnet",
  },
];

function LeadingMetricForm({
  growId,
  current,
  hasVpdTarget,
  onDone,
}: {
  growId: string;
  current: string;
  hasVpdTarget: boolean;
  onDone: () => void;
}) {
  const [value, setValue] = useState(current);
  const { submit, busy, error, done } = useSubmit(
    () => api.setLeadingMetric(growId, value as LeadingMetric),
    onDone,
  );
  const needsVpdTarget = value === "vpd" || value === "vpd_all_actuators";

  return (
    <Karte titel="Feuchte-Führung">
      <FormStatus error={error} done={done} />
      <Field
        label="Wonach Temperatur und Feuchte geregelt werden"
        hint="Bei VPD weicht das tatsächliche Feuchteband vom eingetragenen Zielwert der Phase ab — es wird aus dem VPD-Ziel bei der aktuellen Temperatur zurückgerechnet. VPD für alle Klimaaktoren geht einen Schritt weiter: auch das Temperaturband wird aus demselben VPD-Ziel hergeleitet, dabei bleibt das Temperaturband dieser Phase die harte Grenze. Referenzgeräte ohne VPD-Rückrechnung (z. B. AC Infinity im Grundmodus) regeln stattdessen direkt auf die eingetragenen Bänder."
      >
        <Select value={value} onChange={setValue} options={LEADING_METRIC_OPTIONS} />
      </Field>
      {needsVpdTarget && !hasVpdTarget && (
        <p className="notice">
          <T>
            Diese Phase hat noch kein VPD-Ziel hinterlegt — bis dahin regelt diese
            Einstellung wie „Temperatur + Feuchte getrennt“, ohne Fehlermeldung.
          </T>
        </p>
      )}
      <div className="actions">
        <button
          className="primary"
          disabled={busy || value === current}
          onClick={() => void submit()}
        >
          <T>Übernehmen</T>
        </button>
      </div>
      <p className="small muted" style={{ marginTop: 8 }}>
        <T>
          Läuft die Klima-Automatik gerade, wird der Regelsatz sofort mit der neuen
          Einstellung neu gebaut.
        </T>
      </p>
    </Karte>
  );
}

/**
 * Simulationsmodus (WP-474b): rechnet mit, was die Klima-Automatik täte, ohne zu
 * schalten. Eigener Schalter, unabhängig von der Automatik selbst (`data.aiMode.enabled`)
 * und von der Automatikstufe — genau dafür gedacht, dass er auch läuft, während ein
 * Referenzgerät (z. B. AC Infinity) tatsächlich steuert.
 */
function SimulationForm({ growId }: { growId: string }) {
  const { data: stand, refresh } = usePolling(() => api.simulation(growId), 30_000, growId);
  // Wie `LeadingMetricForm`/`BetriebsartForm`: eine eigenständige Karte ohne Klappe
  // darüber, kein `null` nötig — es gibt hier nichts zuzuklappen.
  const { submit, busy, error, done } = useSubmit(
    () => api.setSimulation(growId, !stand?.enabled),
    refresh,
  );

  if (!stand) return null;

  return (
    <Karte titel="Simulationsmodus">
      <FormStatus error={error} done={done} />
      <p className="small" style={{ marginTop: 0 }}>
        <T>
          Rechnet regelmässig nach, was die Klima-Automatik gerade tun würde — ohne ein
          Gerät zu schalten. Nützlich, solange ein Referenzgerät (z. B. AC Infinity) die
          Anlage tatsächlich steuert und du vergleichen willst, wie unser Regelsatz
          entschieden hätte. Läuft ab dem Einschalten vorwärts, nicht rückwirkend.
        </T>
      </p>
      {stand.enabled ? (
        <p className="small muted">
          <T>Eingeschaltet.</T>{" "}
          {stand.ran_until && (
            <>
              <T>Rechnet bis</T> {dateTime(stand.ran_until)}.{" "}
            </>
          )}
          <T>Aufgezeichnete Zeilen in der Timeline:</T> {stand.recorded}.
        </p>
      ) : (
        <p className="small muted">
          <T>Ausgeschaltet.</T>{" "}
          {stand.recorded > 0 && (
            <>
              <T>Bisherige Aufzeichnungen bleiben in der Timeline stehen:</T>{" "}
              {stand.recorded}.
            </>
          )}
        </p>
      )}
      <div className="actions">
        <button className="primary" disabled={busy} onClick={() => void submit()}>
          {busy ? (
            <T>Arbeite …</T>
          ) : stand.enabled ? (
            <T>Simulation ausschalten</T>
          ) : (
            <T>Simulation einschalten</T>
          )}
        </button>
      </div>
      <p className="small muted" style={{ marginTop: 8 }}>
        <T>
          Sichtbar in der Grow-Timeline, klar als „Simulation“ markiert — nicht mit einer
          tatsächlichen Schaltung zu verwechseln.
        </T>
      </p>
    </Karte>
  );
}

/**
 * Regler-Beiwerte für Temperatur und Feuchte (WP-479).
 *
 * **Nur für dimmbare Geräte dieser Rolle.** Ein reines An/Aus-Gerät (Steckdose) regelt
 * über eine Schaltschwelle, nicht über einen dieser Werte — siehe
 * `docs/KLIMA_AUTOMATIK_EINFACH_ERKLAERT.md`, Abschnitt 4/5. Änderungen hier bleiben
 * für ein solches Gerät wirkungslos.
 *
 * **Absichtlich kein Formular für Laien.** `kp`/`ki`/`kd` sind Fachbegriffe eines
 * PID-Reglers; wer sie ändern will, weiß das schon. Die Hinweise erklären trotzdem in
 * einem Satz, was jeder Wert tut, damit niemand blind an einer Zahl dreht.
 */
function PidTuningForm({ growId, onDone }: { growId: string; onDone: () => void }) {
  const { data: current, refresh: refreshTuning } = usePolling(
    () => api.pidTuning(growId),
    0,
    growId,
  );

  const leer: Record<keyof PidTuning, string> = {
    temperature_kp: "",
    temperature_ki: "",
    temperature_kd: "",
    temperature_deadband: "",
    temperature_tolerance: "",
    humidity_kp: "",
    humidity_ki: "",
    humidity_kd: "",
    humidity_deadband: "",
    humidity_tolerance: "",
    humidity_confirm_cycles: "",
  };
  const [werte, setWerte] = useState(leer);
  const [geladenFuer, setGeladenFuer] = useState<string | null>(null);

  // Erst übernehmen, wenn die Werte für **diesen** Grow geladen sind — sonst würde ein
  // Grow-Wechsel die Eingaben des vorherigen Grows einfach stehen lassen.
  if (current && geladenFuer !== growId) {
    setGeladenFuer(growId);
    setWerte(
      Object.fromEntries(
        Object.entries(current).map(([name, wert]) => [name, String(wert)]),
      ) as Record<keyof PidTuning, string>,
    );
  }

  const feld = (name: keyof PidTuning, wert: string) =>
    setWerte((vorher) => ({ ...vorher, [name]: wert }));

  const { submit, busy, error, done } = useSubmit(
    () => {
      const geaendert: Partial<PidTuning> = {};
      (Object.keys(werte) as (keyof PidTuning)[]).forEach((name) => {
        const zahl = Number(werte[name]);
        if (werte[name] !== "" && !Number.isNaN(zahl) && zahl !== current?.[name]) {
          geaendert[name] = zahl;
        }
      });
      return api.setPidTuning(growId, geaendert);
    },
    () => {
      refreshTuning();
      onDone();
    },
  );

  if (!current) return null;

  return (
    <Karte titel="Regler-Beiwerte (PID)">
      <FormStatus error={error} done={done} />
      <p className="small muted" style={{ marginTop: 0 }}>
        <T>
          Nur für dimmbare Geräte wirksam (Temperatur: Heizung/Kühlung/Abluft; Feuchte:
          Be-/Entfeuchter). Ein reines An/Aus-Gerät regelt über eine Schaltschwelle und ist
          von diesen Werten nicht betroffen.
        </T>
      </p>

      <h4 className="small" style={{ marginBottom: 4 }}>
        <T>Temperatur</T>
      </h4>
      <div className="form-grid">
        <Field
          label="kp — Verstärkung"
          hint="Wie stark der Ausgang je Grad Abweichung steigt. Höher = kräftigeres Gegensteuern, aber eher ein Überschwingen."
        >
          <TextInput
            type="number"
            value={werte.temperature_kp}
            onChange={(wert) => feld("temperature_kp", wert)}
          />
        </Field>
        <Field
          label="ki — Ausdauer"
          hint="Gleicht eine Abweichung aus, die über die Zeit bestehen bleibt, auch wenn kp allein nicht reicht."
        >
          <TextInput
            type="number"
            value={werte.temperature_ki}
            onChange={(wert) => feld("temperature_ki", wert)}
          />
        </Field>
        <Field
          label="kd — Dämpfung"
          hint="Bremst schnelle Änderungen ab. Bei verrauschten Sensoren meist 0 lassen."
        >
          <TextInput
            type="number"
            value={werte.temperature_kd}
            onChange={(wert) => feld("temperature_kd", wert)}
          />
        </Field>
        <Field
          label="Totzone (°C)"
          hint="Innerhalb dieser Abweichung bleibt der Ausgang unverändert stehen — schützt vor ständigem Nachjustieren wegen Sensorrauschen."
        >
          <TextInput
            type="number"
            value={werte.temperature_deadband}
            onChange={(wert) => feld("temperature_deadband", wert)}
          />
        </Field>
        <Field
          label="Toleranz (°C)"
          hint="Wie weit die Temperatur vom Zielwert abweichen darf, bevor überhaupt nachgeregelt wird."
        >
          <TextInput
            type="number"
            value={werte.temperature_tolerance}
            onChange={(wert) => feld("temperature_tolerance", wert)}
          />
        </Field>
      </div>

      <h4 className="small" style={{ marginBottom: 4, marginTop: 16 }}>
        <T>Feuchte</T>
      </h4>
      <div className="form-grid">
        <Field
          label="kp — Verstärkung"
          hint="Wie stark der Ausgang je Prozentpunkt Abweichung steigt."
        >
          <TextInput
            type="number"
            value={werte.humidity_kp}
            onChange={(wert) => feld("humidity_kp", wert)}
          />
        </Field>
        <Field
          label="ki — Ausdauer"
          hint="Gleicht eine dauerhaft bestehende Abweichung aus."
        >
          <TextInput
            type="number"
            value={werte.humidity_ki}
            onChange={(wert) => feld("humidity_ki", wert)}
          />
        </Field>
        <Field label="kd — Dämpfung" hint="Bremst schnelle Änderungen ab. Meist 0 lassen.">
          <TextInput
            type="number"
            value={werte.humidity_kd}
            onChange={(wert) => feld("humidity_kd", wert)}
          />
        </Field>
        <Field
          label="Totzone (Prozentpunkte)"
          hint="Innerhalb dieser Abweichung bleibt der Ausgang unverändert stehen."
        >
          <TextInput
            type="number"
            value={werte.humidity_deadband}
            onChange={(wert) => feld("humidity_deadband", wert)}
          />
        </Field>
        <Field
          label="Toleranz (Prozentpunkte)"
          hint="Wie weit die Feuchte vom Zielwert abweichen darf, bevor überhaupt nachgeregelt wird. Größer = ruhiger, aber ungenauer."
        >
          <TextInput
            type="number"
            value={werte.humidity_tolerance}
            onChange={(wert) => feld("humidity_tolerance", wert)}
          />
        </Field>
        <Field
          label="Bestätigungszyklen"
          hint="Nur bei einem Gerät mit groben Stufen (z. B. AC-Infinity-Zehnerschritten) nötig: verlangt dieselbe Änderung mehrmals hintereinander, bevor sie verschickt wird — verhindert ein Takten alle 1–3 Minuten, wenn schon die kleinste Stufe übers Ziel hinausschiesst. 0 = aus."
        >
          <TextInput
            type="number"
            value={werte.humidity_confirm_cycles}
            onChange={(wert) => feld("humidity_confirm_cycles", wert)}
          />
        </Field>
      </div>

      <div className="actions">
        <button className="primary" disabled={busy} onClick={() => void submit()}>
          <T>Übernehmen</T>
        </button>
      </div>
      <p className="small muted" style={{ marginTop: 8 }}>
        <T>
          Läuft die Klima-Automatik gerade, wird der Regelsatz sofort mit den neuen Werten
          neu gebaut. kp, ki und kd derselben Messgrösse dürfen nicht alle drei 0 sein — der
          Regler würde sonst nie etwas ändern.
        </T>
      </p>
    </Karte>
  );
}

/**
 * Phasen aus einer Vorlage übernehmen (WP-082, hierher umgezogen in WP-376b).
 *
 * **Erzeugt bewusst nichts ausser Phasen/Ziele/Lichtpläne/Werteverläufe.** Keine
 * Automationsregel, keine gestartete Phase — das macht laut Konzept erst die
 * Klima-Automatik, und zwar erst, wenn eine Phase ausdrücklich läuft (Konzept
 * Abschnitt 8, Ablauf: Vorlage → Phase starten → Klima-Automatik einschalten/neu
 * aufbauen → Regeln entstehen).
 */
function PhaseTemplateForm({
  growId,
  phases,
  onDone,
}: {
  growId: string;
  phases: Phase[];
  onDone: () => void;
}) {
  const { t } = useSprache();
  const { data: templates } = usePolling(() => api.phaseTemplates(), 0);
  const [vorlage, setVorlage] = useState("");
  const [busy, setBusy] = useState(false);
  const [ergebnis, setErgebnis] = useState<string | null>(null);
  const [fehler, setFehler] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const selectedTemplate = templates?.find((item) => item.key === vorlage);

  const wendeAn = () => {
    if (!vorlage) return;
    setBusy(true);
    setErgebnis(null);
    setFehler(null);
    void api
      .applyPhaseTemplate(vorlage, growId, true)
      .then((result) => {
        setErgebnis(
          result.ok
            ? `${result.phases.length} Phasen übernommen: ${result.phases.join(", ")}. ` +
                `Keine davon läuft automatisch — das Anwenden weiss nicht, an welchem Tag ` +
                `dieser Grow steht. Oben unter „Phase" die passende auswählen und „Phase ` +
                `wechseln" klicken.`
            : result.skipped
                .map((eintrag) => `${eintrag.was}: ${eintrag.grund}`)
                .join(" · "),
        );
        onDone();
      })
      .catch((problem: unknown) =>
        setFehler(
          problem instanceof Error
            ? problem.message
            : "Vorlage konnte nicht angewandt werden",
        ),
      )
      .finally(() => setBusy(false));
  };

  return (
    <Karte titel="Phasenvorlage">
      <p className="small muted" style={{ marginTop: 0 }}>
        <T>
          Mit einer Vorlage übernimmst du die Abfolge der Wachstumsphasen samt Zielwerten,
          Lichtplänen und Werteverläufen. Die Phasen werden dabei
        </T>{" "}
        <strong>kopiert</strong>: Spätere Änderungen an der Vorlage wirken sich nicht auf
        deinen Grow aus.
      </p>
      <p className="notice">
        <T>
          Die Werte sind vorsichtig gewählt und für Grows ohne zusätzliche CO₂-Zufuhr
          gedacht. Nutze sie als Ausgangspunkt und passe sie bei Bedarf in der jeweiligen
          Phase an.
        </T>
      </p>

      <Field label="Vorlage">
        <Select
          value={vorlage}
          onChange={(value) => {
            setVorlage(value);
            setConfirm(false);
          }}
          options={[
            { value: "", label: t("— auswählen —") },
            ...(templates ?? []).map((eintrag: PhaseTemplate) => ({
              value: eintrag.key,
              label: `${eintrag.name} (${eintrag.data.phases?.length ?? 0} Phasen)`,
            })),
          ]}
        />
      </Field>

      {vorlage &&
        (templates ?? [])
          .filter((eintrag) => eintrag.key === vorlage)
          .map((eintrag) => (
            <div key={eintrag.key}>
              {eintrag.description && <p>{eintrag.description}</p>}
              <ol>
                {(eintrag.data.phases ?? []).map((phase) => (
                  <li key={phase.key}>
                    {phase.name}
                    {phase.planned_days ? ` — ${phase.planned_days} Tage geplant` : ""}
                  </li>
                ))}
              </ol>
              {eintrag.source && (
                <p className="small muted">
                  <T>Quelle der Werte:</T> {eintrag.source}
                </p>
              )}
            </div>
          ))}
      {vorlage && (
        <Link href={`/phase-templates?vorlage=${encodeURIComponent(vorlage)}`}>
          <T>Ausgewählte Vorlage bearbeiten</T> →
        </Link>
      )}

      <FormStatus error={fehler} done={null} />
      {ergebnis && <p className="notice ok">{ergebnis}</p>}

      {confirm && selectedTemplate && (
        <div className="notice" role="status">
          <strong>
            <T>Änderung vor dem Anwenden prüfen</T>
          </strong>
          <p>
            {phases.length} <T>vorhandene Phasen werden ersetzt durch</T>{" "}
            {selectedTemplate.data.phases?.length ?? 0} <T>Phasen der Vorlage</T> „
            {selectedTemplate.name}“.
          </p>
          <p>
            <T>
              Die neue Phase startet nicht automatisch. Änderungen an der Vorlage wirken
              später nicht auf diesen Grow.
            </T>
          </p>
        </div>
      )}

      <div className="actions">
        <button
          className="primary"
          disabled={!vorlage || busy}
          onClick={confirm ? wendeAn : () => setConfirm(true)}
        >
          {busy ? "Arbeite …" : confirm ? "Ersetzen und anwenden" : "Änderung prüfen"}
        </button>
        {confirm && (
          <button type="button" className="ghost" onClick={() => setConfirm(false)}>
            <T>Abbrechen</T>
          </button>
        )}
        <span className="small muted">
          <T>Dabei werden alle vorhandenen Phasen dieses Grows ersetzt.</T>
        </span>
      </div>
    </Karte>
  );
}

/**
 * Vorhandene Sensoren verwalten (Spec §54).
 *
 * **Warum das ein eigener Abschnitt ist:** bis WP-041a war die Oberfläche beim Anlegen
 * gut geführt und beim Ändern gar nicht. Für eine Plattform, die man Wochen betreibt,
 * ist das die falsche Verteilung — der Fund aus WP-019 war ein Sensor ohne Node, der nie
 * einen Wert bekommt und sich nicht korrigieren liess.
 *
 * **Stilllegen steht vor Löschen.** Nicht als zwei gleichwertige Knöpfe: die Historie
 * zählt (§41), und ein stillgelegter Sensor liefert nichts mehr, während alles nachlesbar
 * bleibt. Löschen ist der zweite Schritt, und die Rückfrage dazu kommt vom Server
 * (siehe `DeleteButton`).
 */

function istAbgestanden(letzteMessung: string, staleAfterS: number): boolean {
  return Date.now() - new Date(letzteMessung).getTime() > staleAfterS * 1000;
}

function SensorRow({
  sensor,
  sensorUnit,
  zones,
  sensors,
  onDone,
}: {
  sensor: Sensor;
  sensorUnit?: string;
  zones: Zone[];
  /** Alle Sensoren des Grows — für "welche anderen Sensoren hängen an diesem Knoten"
   * (WP-314, vorher Teil von `Datenfluss.tsx`, das genau diese Zusatzinfo je Knoten
   * zeigte, aber getrennt von der eigentlichen Sensorverwaltung). */
  sensors: Sensor[];
  onDone: () => void;
}) {
  const klappe = useKlappe();
  const [name, setName] = useState(sensor.name);
  const [zoneId, setZoneId] = useState(sensor.zone_id ?? "");
  const [nodeId, setNodeId] = useState(sensor.node_id ?? "");
  const [offset, setOffset] = useState(String(sensor.offset));
  const [staleAfter, setStaleAfter] = useState(String(sensor.stale_after_s));
  const { data: nodes } = usePolling(() => api.nodes(), 60_000);

  const save = useSubmit(
    () =>
      api.updateSensor(sensor.id, {
        name,
        zone_id: zoneId || null,
        node_id: nodeId.trim() || null,
        offset: Number(offset) || 0,
        stale_after_s: Number(staleAfter) || sensor.stale_after_s,
      }),
    onDone,
    klappe,
  );
  const toggle = useSubmit(
    () => api.updateSensor(sensor.id, { enabled: !sensor.enabled }),
    onDone,
  );

  const abbrechen = () => {
    setName(sensor.name);
    setZoneId(sensor.zone_id ?? "");
    setNodeId(sensor.node_id ?? "");
    setOffset(String(sensor.offset));
    setStaleAfter(String(sensor.stale_after_s));
    klappe.schliessen();
  };

  const zone = zones.find((item) => item.id === sensor.zone_id);
  const node = nodes?.find((item) => item.id === sensor.node_id);
  const geschwister = sensor.node_id
    ? sensors.filter((item) => item.node_id === sensor.node_id && item.id !== sensor.id)
    : [];

  return (
    <li className="rowitem">
      <div className="row">
        <strong>{sensor.name}</strong>
        <span className="small muted">
          {quantityLabel(sensor.sensor_type_id)}
          {zone && ` · ${zone.name}`}
          {sensor.node_id ? ` · ${node ? node.name : sensor.node_id}` : " · ohne Node"}
          {!sensor.enabled && " · stillgelegt"}
        </span>
        <span className="spacer" />
        <BearbeitenKnopf klappe={klappe} />
      </div>

      <div style={{ marginTop: 8 }}>
        <strong>
          {value(sensor.sensor_type_id, sensor.last_value)} {unit(sensorUnit ?? "")}
        </strong>{" "}
        <span className="small muted">
          <T>Letzte Messung</T>:{" "}
          {sensor.last_seen_at ? dateTime(sensor.last_seen_at) : <T>noch nie</T>}
          {sensor.enabled &&
            sensor.last_seen_at &&
            istAbgestanden(sensor.last_seen_at, sensor.stale_after_s) && (
              <>
                {" "}
                · <T>Nicht aktuell</T>
              </>
            )}
        </span>
      </div>

      {geschwister.length > 0 && (
        <p className="small muted" style={{ margin: "4px 0 0" }}>
          <T>Am selben Knoten:</T> {geschwister.map((item) => item.name).join(", ")}
        </p>
      )}

      {!sensor.node_id && (
        <p className="small" style={{ color: "var(--warn)", margin: "4px 0 0" }}>
          <T>
            Ohne zugeordneten Knoten kann dieser Sensor Messwerte nur über die API mit
            seiner Sensor-ID empfangen, nicht über MQTT.
          </T>
        </p>
      )}

      {klappe.offen && (
        <div style={{ marginTop: 12 }}>
          <FormStatus error={save.error} done={save.done} />
          <div className="form-grid">
            <Field label="Name">
              <TextInput value={name} onChange={setName} />
            </Field>
            <Field label="Zone">
              <Select
                value={zoneId}
                onChange={setZoneId}
                options={[
                  { value: "", label: "ohne Zone" },
                  ...zones.map((item) => ({ value: item.id, label: item.name })),
                ]}
              />
            </Field>
            <Field label="Knoten" hint={nodeHint(nodes)}>
              <Select
                value={nodeId}
                onChange={setNodeId}
                options={[
                  { value: "", label: "ohne Knoten" },
                  ...(nodes ?? []).map((node) => ({
                    value: node.id,
                    label: `${node.id} — ${node.name} (${node.status})`,
                  })),
                ]}
              />
            </Field>
            <Field
              label="Messwertkorrektur"
              hint="Zeigt der Sensor zum Beispiel 1,2 °C zu viel an, trage hier −1.2 ein."
            >
              <TextInput type="number" value={offset} onChange={setOffset} />
            </Field>
            <Field
              label="Veraltet nach (s)"
              hint="Ältere Messwerte werden für die Regelung und die Berechnung von Kennzahlen nicht mehr verwendet."
            >
              <TextInput type="number" value={staleAfter} onChange={setStaleAfter} />
            </Field>
          </div>
          <EditAktionen
            save={save}
            abbrechen={abbrechen}
            weitere={
              <>
                <button
                  type="button"
                  className="ghost"
                  disabled={toggle.busy}
                  onClick={() => void toggle.submit()}
                >
                  <T>{sensor.enabled ? "Stilllegen" : "Wieder aktivieren"}</T>
                </button>
                <DeleteButton
                  label="Löschen"
                  remove={(force: boolean) => api.deleteSensor(sensor.id, force)}
                  onDone={onDone}
                />
              </>
            }
          />
          <p className="small muted" style={{ marginTop: 8 }}>
            <T>
              Beim Stilllegen bleiben bisherige Messwerte erhalten; neue kommen nicht mehr
              hinzu. Beim Löschen werden auch alle Messwerte des Sensors gelöscht. Vorher
              wirst du um Bestätigung gebeten und siehst, wie viele Messwerte betroffen
              sind.
            </T>
          </p>
        </div>
      )}
    </li>
  );
}

/**
 * Eine Kamera anlegen (Spec §26).
 *
 * Der Zeitplan steht **hier** und nicht in einem zweiten Formular: „alle 10 Minuten" und
 * „täglich um 12:00" sind die Angaben, die eine Kamera überhaupt nützlich machen (Spec
 * §26 nennt genau diese beiden). Wer sie nachträglich setzen müsste, hätte eine Kamera,
 * die nichts tut, und würde das für einen Fehler halten.
 *
 * Beide Felder sind trotzdem optional. Eine Intervallaufnahme im 10-Minuten-Takt sind
 * rund 4.500 Bilder je Grow (ADR-0009) — das schaltet man ein, statt es abschalten zu
 * müssen.
 */
/**
 * Nachtruhe einer Kamera (WP-105).
 *
 * **Der Anlass war ein schwarzes Bild.** Eine Webcam ohne Infrarot liefert in der
 * Dunkelphase eine schwarze Flaeche: sie kostet Platz, steht im Zeitraffer als Loch und
 * macht den Vergleich zweier Tage schlechter, statt ihn zu ergaenzen.
 *
 * **Schalter und Zeiten sind getrennt**, damit man die Nachtruhe aussetzen kann, ohne sie
 * neu eintippen zu muessen — und damit das Eintragen der Zeiten sie nicht schon aktiviert.
 *
 * `<input type="time">` statt zweier Textfelder: das Format steht damit fest, die Tastatur
 * auf dem Telefon passt, und niemand schreibt "22 Uhr" in ein Feld, das `22:00` erwartet.
 */
function Nachtruhe({
  an,
  von,
  bis,
  setAn,
  setVon,
  setBis,
}: {
  an: boolean;
  von: string;
  bis: string;
  setAn: (wert: boolean) => void;
  setVon: (wert: string) => void;
  setBis: (wert: string) => void;
}) {
  return (
    <>
      <Field
        label="Nachts nicht aufnehmen"
        hint="Kameras ohne Infrarot können in der Dunkelphase keine erkennbaren Bilder aufnehmen."
      >
        <Select
          value={an ? "true" : "false"}
          onChange={(wert) => setAn(wert === "true")}
          options={[
            { value: "false", label: "aus — rund um die Uhr aufnehmen" },
            { value: "true", label: "an — in der Nachtruhe pausieren" },
          ]}
        />
      </Field>
      {an && (
        <div className="form-grid">
          <Field
            label="Nachtruhe von"
            hint="Ortszeit der Anlage. Ab dieser Uhrzeit pausieren die Aufnahmen."
          >
            <input
              type="time"
              value={von}
              onChange={(event) => setVon(event.target.value)}
            />
          </Field>
          <Field
            label="Nachtruhe bis"
            hint="Ortszeit der Anlage. Ab dieser Uhrzeit sind Aufnahmen wieder möglich. Liegt sie vor dem Beginn, dauert die Pause über Mitternacht hinaus."
          >
            <input
              type="time"
              value={bis}
              onChange={(event) => setBis(event.target.value)}
            />
          </Field>
        </div>
      )}
    </>
  );
}

function NewCamera({
  growId,
  zones,
  drivers,
  cameras,
  nodes,
  onDone,
}: {
  growId: string;
  zones: Zone[];
  drivers: Driver[];
  cameras: CameraInfo[];
  nodes: NodeInfo[] | null;
  onDone: () => void;
}) {
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const [zoneId, setZoneId] = useState("");
  const [nodeId, setNodeId] = useState("");
  const [driverType, setDriverType] = useState(drivers[0]?.driver_type ?? "simulation");
  const [interval, setInterval] = useState("");
  const [reference, setReference] = useState("");
  // Nachtruhe (WP-105). Vorgeschlagen, aber **aus**: eine Kamera mit Infrarot hat keine,
  // und ein Schalter, der ungefragt Bilder unterdrueckt, ist der falsche Standard.
  const [nachtAn, setNachtAn] = useState(false);
  const [nachtVon, setNachtVon] = useState("22:00");
  const [nachtBis, setNachtBis] = useState("06:00");
  const [config, setConfig] = useState<Record<string, string>>({});
  const [gefunden, setGefunden] = useState<AvailableCameras | null>(null);
  const [sucht, setSucht] = useState(true);
  const [suchFehler, setSuchFehler] = useState<string | null>(null);

  /**
   * Angeschlossene Kameras werden **beim Oeffnen gesucht**, nicht auf Knopfdruck.
   *
   * Wer eine Kamera einrichtet, will sie auswaehlen — nicht erst erfahren, dass es eine
   * Suche gibt. Und niemand soll wissen muessen, was ein Geraetepfad ist: gespeichert
   * wird die Kennung der Kamera (Hersteller, Modell, Seriennummer), und der Pfad wird
   * bei jeder Aufnahme neu gesucht. Damit ueberlebt die Einrichtung einen Portwechsel.
   */
  useEffect(() => {
    let abgebrochen = false;
    void (async () => {
      try {
        const antwort = await api.availableCameras();
        if (!abgebrochen) setGefunden(antwort);
      } catch (problem: unknown) {
        if (!abgebrochen) {
          setSuchFehler(
            problem instanceof Error ? problem.message : "Suche fehlgeschlagen",
          );
        }
      } finally {
        if (!abgebrochen) setSucht(false);
      }
    })();
    return () => {
      abgebrochen = true;
    };
  }, []);

  const auswahl = (gefunden?.cameras ?? []).filter(
    (kamera) => kamera.usable && !kamera.already_configured,
  );

  const waehle = (kennung: string) => {
    const kamera = auswahl.find((item) => String(item.config.camera) === kennung);
    if (!kamera) {
      setConfig({});
      return;
    }
    setDriverType(kamera.driver_type);
    setConfig(
      Object.fromEntries(
        Object.entries(kamera.config).map(([key, value]) => [key, String(value)]),
      ),
    );
    if (!name.trim()) setName(kamera.name);
    if (!id.trim()) {
      setId(
        kamera.name
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, "-")
          .replace(/^-+|-+$/g, "")
          .slice(0, 40) || "cam-1",
      );
    }
  };

  const driver = drivers.find((item) => item.driver_type === driverType);

  const { submit, busy, error, done } = useSubmit(
    () =>
      api.createCamera({
        id: id.trim(),
        name: name.trim() || id.trim(),
        grow_id: growId,
        zone_id: zoneId || null,
        node_id: driver?.remote ? nodeId || null : null,
        driver_type: driverType,
        driver_config: buildConfig(driver, config),
        interval_minutes: interval ? Number(interval) : null,
        reference_hour: reference ? Number(reference) : null,
        night_skip_enabled: nachtAn,
        night_start: nachtAn ? nachtVon : null,
        night_end: nachtAn ? nachtBis : null,
      }),
    () => {
      setId("");
      setName("");
      setInterval("");
      setReference("");
      setConfig({});
      onDone();
    },
  );

  return (
    <section className="card">
      {/* Eine Karte je Ressource, siehe Kommentar bei den Sensoren (WP-075). */}
      <h2>
        <T>Kameras</T>
      </h2>
      {cameras.length > 0 ? (
        <ul className={cameras.length >= LISTE_GEDECKELT_AB ? "rows capped" : "rows"}>
          {cameras.map((camera) => (
            <CameraRow
              key={camera.id}
              camera={camera}
              zones={zones}
              drivers={drivers}
              nodes={nodes}
              onDone={onDone}
            />
          ))}
        </ul>
      ) : (
        <p className="empty">
          <T>
            Noch keine Kamera eingerichtet. Mit einer Kamera kannst du deinen Grow in
            Bildern festhalten. Sie ist optional und steuert keine Geräte.
          </T>
        </p>
      )}

      <Anlegen titel="Kamera hinzufügen">
        <FormStatus error={error} done={done} />
        {drivers.length === 0 && (
          <p className="notice">
            <T>
              Es ist noch kein Kameratreiber verfügbar. Er wird benötigt, damit eine Kamera
              aufnehmen kann.
            </T>
          </p>
        )}
        {suchFehler && <p className="notice error">{suchFehler}</p>}

        {driverType === "v4l2" && (
          <Field
            label="Kamera *"
            hint="Wähle eine angeschlossene Kamera. Ihr Anschluss wird automatisch erkannt, auch wenn du den Port wechselst."
          >
            {sucht ? (
              <p className="empty">
                <T>Suche angeschlossene Kameras …</T>
              </p>
            ) : auswahl.length > 0 ? (
              <Select
                value={config.camera ?? ""}
                onChange={waehle}
                options={[
                  { value: "", label: "— auswählen —" },
                  ...auswahl.map((kamera) => ({
                    value: String(kamera.config.camera),
                    label: kamera.name,
                  })),
                ]}
              />
            ) : (
              <p className="notice">
                {gefunden?.hint ??
                  "Keine freie Kamera gefunden. Angeschlossen und eingeschaltet?"}
              </p>
            )}
          </Field>
        )}

        <div className="form-grid">
          <Field
            label="ID"
            hint="Verwende einen aussagekräftigen Namen in Kleinbuchstaben mit Bindestrichen, zum Beispiel cam-canopy."
          >
            <TextInput value={id} onChange={setId} placeholder="cam-canopy" />
          </Field>
          <Field label="Name">
            <TextInput value={name} onChange={setName} placeholder="Blätterdach von oben" />
          </Field>
          {driver?.remote && (
            <Field
              label="Node *"
              hint="Dieser Treiber liefert selbst, über den Node — ohne ihn kommt nie ein Bild/PTZ-Befehl an (WP-548)."
            >
              <Select
                value={nodeId}
                onChange={setNodeId}
                options={[
                  { value: "", label: "— auswählen —" },
                  ...(nodes ?? []).map((node) => ({ value: node.id, label: node.name })),
                ]}
              />
            </Field>
          )}
          <Field label="Zone">
            <Select
              value={zoneId}
              onChange={setZoneId}
              options={[
                { value: "", label: "ohne Zone" },
                ...zones.map((zone) => ({ value: zone.id, label: zone.name })),
              ]}
            />
          </Field>
          <Field label="Treiber">
            <Select
              value={driverType}
              onChange={setDriverType}
              options={drivers.map((driver) => ({
                value: driver.driver_type,
                label: `${driver.driver_type} — ${driver.description}`,
              }))}
            />
          </Field>
          <Field
            label="Aufnahme alle … Minuten"
            hint="Ohne Angabe werden keine Intervallaufnahmen gemacht. Bei 10 Minuten Abstand entstehen etwa 144 Bilder pro Tag."
          >
            <TextInput value={interval} onChange={setInterval} placeholder="10" />
          </Field>
          <Field
            label="Tagesbild um … Uhr"
            hint="Ortszeit der Anlage. Ohne Angabe wird kein tägliches Referenzbild aufgenommen."
          >
            <TextInput value={reference} onChange={setReference} placeholder="12" />
          </Field>
        </div>

        <Nachtruhe
          an={nachtAn}
          von={nachtVon}
          bis={nachtBis}
          setAn={setNachtAn}
          setVon={setNachtVon}
          setBis={setNachtBis}
        />

        {driver && Object.keys(driver.config_schema).length > 0 && (
          <>
            <p className="small muted">{driver.description}</p>
            {Object.entries(driver.config_schema)
              .filter(
                ([key]) =>
                  !(driverType === "v4l2" && (key === "camera" || key === "device")),
              )
              .map(([key, field]) => (
                <Field
                  key={key}
                  label={`${key}${field.required ? " *" : ""}`}
                  hint={fieldHint(field)}
                >
                  {field.type === "boolean" ? (
                    <Select
                      value={config[key] ?? String(field.default ?? "")}
                      onChange={(next) => setConfig({ ...config, [key]: next })}
                      options={[
                        { value: "", label: "Vorgabe" },
                        { value: "true", label: "ja" },
                        { value: "false", label: "nein" },
                      ]}
                    />
                  ) : (
                    <TextInput
                      type={field.type === "string" ? "text" : "number"}
                      value={config[key] ?? ""}
                      onChange={(next) => setConfig({ ...config, [key]: next })}
                      placeholder={
                        field.example ??
                        (field.default !== undefined ? String(field.default) : "")
                      }
                    />
                  )}
                </Field>
              ))}
          </>
        )}

        <div className="actions">
          <button
            disabled={busy || !id.trim() || drivers.length === 0}
            onClick={() => void submit()}
          >
            <T>Anlegen</T>
          </button>
        </div>
      </Anlegen>
    </section>
  );
}

/**
 * Eine Kamera in der Liste.
 *
 * **Die letzte Aufnahme steht als Bild daneben.** Das ist keine Zierde: eine Kameraliste
 * ohne Bild sagt nur, dass jemand etwas eingetragen hat. Erst das Bild zeigt, dass die
 * Kamera arbeitet — und bei einer falsch ausgerichteten Kamera ist es die einzige Stelle,
 * an der man es überhaupt sieht.
 *
 * Ein Fehler der letzten Aufnahme steht ebenfalls hier. Eine Kamera, die seit drei Tagen
 * nichts liefert, ist sonst nicht von einer zu unterscheiden, die nichts liefern soll.
 */
function CameraRow({
  camera,
  zones,
  drivers,
  nodes,
  onDone,
}: {
  camera: CameraInfo;
  zones: Zone[];
  drivers: Driver[];
  nodes: NodeInfo[] | null;
  onDone: () => void;
}) {
  const klappe = useKlappe();
  const [name, setName] = useState(camera.name);
  const [zoneId, setZoneId] = useState(camera.zone_id ?? "");
  const [nodeId, setNodeId] = useState(camera.node_id ?? "");
  const [interval, setInterval] = useState(
    camera.interval_minutes === null ? "" : String(camera.interval_minutes),
  );
  const [reference, setReference] = useState(
    camera.reference_hour === null ? "" : String(camera.reference_hour),
  );
  const [nachtAn, setNachtAn] = useState(camera.night_skip_enabled);
  // `HH:MM:SS` aus der API auf `HH:MM` kuerzen — ein `<input type="time">` ohne Sekunden
  // liefert und erwartet genau diese Form.
  const [nachtVon, setNachtVon] = useState((camera.night_start ?? "22:00").slice(0, 5));
  const [nachtBis, setNachtBis] = useState((camera.night_end ?? "06:00").slice(0, 5));
  const driver = drivers.find((item) => item.driver_type === camera.driver_type);
  const [config, setConfig] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      Object.entries(camera.driver_config).map(([key, value]) => [key, String(value)]),
    ),
  );

  const save = useSubmit(
    async () => {
      // Ein geleertes Feld heisst „abschalten", und dafür gibt es einen eigenen Endpunkt:
      // in einem PATCH wäre `null` von „nicht mitgesendet" nicht zu unterscheiden.
      //
      // **`0` zählt dabei wie leer** (WP-074): Der Hinweis am Feld sagt „Leer = keine
      // Intervallaufnahme", aber eine 0 einzutragen ist derselbe Gedanke — und das
      // Backend lehnt sie zu Recht ab (`gt=0`, ein Intervall von null Minuten gibt es
      // nicht). Vorher ging diese Eingabe als Fehler zurück, statt zu tun, was offenkundig
      // gemeint war. Für `reference_hour` gilt das **nicht**: 0 Uhr ist eine gültige
      // Uhrzeit, kein Abschalten.
      const intervallAus = interval.trim() === "" || Number(interval) === 0;
      const off = { interval: intervallAus, reference: reference.trim() === "" };
      if (off.interval || off.reference) await api.clearCameraSchedule(camera.id, off);
      await api.updateCamera(camera.id, {
        name,
        zone_id: zoneId || null,
        ...(driver?.remote ? { node_id: nodeId || null } : {}),
        ...(intervallAus ? {} : { interval_minutes: Number(interval) }),
        ...(reference.trim() === "" ? {} : { reference_hour: Number(reference) }),
        night_skip_enabled: nachtAn,
        // Die Zeiten werden **immer** mitgeschickt, wenn die Nachtruhe an ist. Sind sie es
        // nicht, bleiben die gespeicherten stehen (PATCH: `null` heisst „unveraendert").
        ...(nachtAn ? { night_start: nachtVon, night_end: nachtBis } : {}),
        // Ohne bekannten Treiber (z. B. Plugin nicht geladen) nichts mitsenden — sonst
        // wuerde eine leere Konfiguration die vorhandene stillschweigend loeschen.
        ...(driver ? { driver_config: buildConfig(driver, config) } : {}),
      });
    },
    onDone,
    klappe,
  );

  const [bild, setBild] = useState(false);
  const shoot = useSubmit(() => api.captureNow(camera.id), onDone);
  const toggle = useSubmit(
    () => api.updateCamera(camera.id, { enabled: !camera.enabled }),
    onDone,
  );

  const abbrechen = () => {
    setName(camera.name);
    setZoneId(camera.zone_id ?? "");
    setNodeId(camera.node_id ?? "");
    setInterval(camera.interval_minutes === null ? "" : String(camera.interval_minutes));
    setReference(camera.reference_hour === null ? "" : String(camera.reference_hour));
    setNachtAn(camera.night_skip_enabled);
    setNachtVon((camera.night_start ?? "22:00").slice(0, 5));
    setNachtBis((camera.night_end ?? "06:00").slice(0, 5));
    setConfig(
      Object.fromEntries(
        Object.entries(camera.driver_config).map(([key, wert]) => [key, String(wert)]),
      ),
    );
    klappe.schliessen();
  };

  const zone = zones.find((item) => item.id === camera.zone_id);

  return (
    <li className="rowitem">
      <div className="row">
        <strong>{camera.name}</strong>
        <span className="small muted">
          {camera.driver_type}
          {zone && ` · ${zone.name}`}
          {camera.interval_minutes
            ? ` · alle ${camera.interval_minutes} min`
            : " · kein Intervall"}
          {camera.reference_hour !== null && ` · Referenz ${camera.reference_hour}:00`}
          {!camera.enabled && " · stillgelegt"}
        </span>
        <span className="spacer" />
        <button
          disabled={shoot.busy || !camera.enabled}
          onClick={() => void shoot.submit()}
        >
          {/* **Anderes Wort fuer eine andere Zusage** (WP-233). Eine Kamera am Edge Node
              wird nicht ausgeloest, sondern angefordert: der Node holt den Wunsch beim
              naechsten Abruf ab. „Jetzt aufnehmen" waere hier ein Versprechen, das der
              Knopf nicht halten kann — und der Benutzer suchte den Fehler in der Anlage,
              waehrend er nur eine Minute zu frueh hinsieht. */}
          <T>{camera.driver_type === "edge" ? "Aufnahme anfordern" : "Jetzt aufnehmen"}</T>
        </button>
        <button type="button" className="ghost" onClick={() => setBild((value) => !value)}>
          <T>{bild ? "Bildeinstellung zu" : "Bild einstellen"}</T>
        </button>
        <BearbeitenKnopf klappe={klappe} />
      </div>

      {bild && <BildEinstellungen camera={camera} onDone={onDone} />}

      <div className="row" style={{ alignItems: "flex-start", marginTop: 8 }}>
        {camera.last_image_id ? (
          <a href={imageUrl(camera.last_image_id)} target="_blank" rel="noreferrer">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={imageUrl(camera.last_image_id)}
              alt={`Letzte Aufnahme von ${camera.name}`}
              style={{ height: 72, borderRadius: 6, border: "1px solid var(--border)" }}
            />
          </a>
        ) : (
          <span className="small muted">
            <T>Noch keine Aufnahme.</T>
          </span>
        )}
        <span className="small muted">
          {camera.image_count} Aufnahmen
          {camera.last_capture_at && ` · zuletzt ${dateTime(camera.last_capture_at)}`}
        </span>
      </div>

      {camera.last_error && (
        <p className="small" style={{ color: "var(--warn)", margin: "4px 0 0" }}>
          <T>Letzte Aufnahme fehlgeschlagen:</T> {camera.last_error}
        </p>
      )}
      {shoot.error && <p className="notice">{shoot.error}</p>}

      {klappe.offen && (
        <div style={{ marginTop: 12 }}>
          <FormStatus error={save.error} done={save.done} />
          <div className="form-grid">
            <Field label="Name">
              <TextInput value={name} onChange={setName} />
            </Field>
            {driver?.remote && (
              <Field
                label="Node *"
                hint="Dieser Treiber liefert selbst, über den Node — ohne ihn kommt nie ein Bild/PTZ-Befehl an (WP-548)."
              >
                <Select
                  value={nodeId}
                  onChange={setNodeId}
                  options={[
                    { value: "", label: "— auswählen —" },
                    ...(nodes ?? []).map((item) => ({ value: item.id, label: item.name })),
                  ]}
                />
              </Field>
            )}
            <Field label="Zone">
              <Select
                value={zoneId}
                onChange={setZoneId}
                options={[
                  { value: "", label: "ohne Zone" },
                  ...zones.map((item) => ({ value: item.id, label: item.name })),
                ]}
              />
            </Field>
            <Field
              label="Aufnahme alle … Minuten"
              hint="Ohne Angabe werden keine Intervallaufnahmen gemacht."
            >
              <TextInput value={interval} onChange={setInterval} />
            </Field>
            <Field
              label="Tagesbild um … Uhr"
              hint="Ortszeit der Anlage. Ohne Angabe wird kein tägliches Referenzbild aufgenommen."
            >
              <TextInput value={reference} onChange={setReference} />
            </Field>
          </div>

          <Nachtruhe
            an={nachtAn}
            von={nachtVon}
            bis={nachtBis}
            setAn={setNachtAn}
            setVon={setNachtVon}
            setBis={setNachtBis}
          />

          {driver && Object.keys(driver.config_schema).length > 0 && (
            <>
              <p className="small muted">
                {camera.driver_type}: {driver.description}
              </p>
              {Object.entries(driver.config_schema).map(([key, field]) => (
                <Field
                  key={key}
                  label={`${key}${field.required ? " *" : ""}`}
                  hint={fieldHint(field)}
                >
                  {field.type === "boolean" ? (
                    <Select
                      value={config[key] ?? String(field.default ?? "")}
                      onChange={(next) => setConfig({ ...config, [key]: next })}
                      options={[
                        { value: "", label: "Vorgabe" },
                        { value: "true", label: "ja" },
                        { value: "false", label: "nein" },
                      ]}
                    />
                  ) : (
                    <TextInput
                      type={field.type === "string" ? "text" : "number"}
                      value={config[key] ?? ""}
                      onChange={(next) => setConfig({ ...config, [key]: next })}
                      placeholder={
                        field.example ??
                        (field.default !== undefined ? String(field.default) : "")
                      }
                    />
                  )}
                </Field>
              ))}
            </>
          )}

          <EditAktionen
            save={save}
            abbrechen={abbrechen}
            weitere={
              <>
                <button
                  type="button"
                  className="ghost"
                  disabled={toggle.busy}
                  onClick={() => void toggle.submit()}
                >
                  <T>{camera.enabled ? "Stilllegen" : "Wieder einschalten"}</T>
                </button>
                <DeleteButton
                  label="Entfernen"
                  remove={(force) => api.deleteCamera(camera.id, force)}
                  onDone={onDone}
                />
              </>
            }
          />
        </div>
      )}
    </li>
  );
}

/**
 * Ein Grow als Experiment einrichten (Spec §43).
 *
 * Vier Angaben, und jede hat einen Grund: die **Frage** (ohne sie ist es ein Zahlenvergleich
 * ohne Gegenstand), die **Baseline** (ohne sie gibt es nichts zu vergleichen), die **Primary
 * Metric** (ohne sie entscheidet beim Ansehen, welche Zahl gerade passt) — und die
 * Markierung selbst.
 *
 * Die Liste der auswertbaren Kennzahlen kommt **vom Server** (`available_metrics`). Eine
 * eigene Liste hier würde irgendwann eine Kennzahl kennen, die es nicht gibt.
 */
function ExperimentForm({
  grow,
  grows,
  onDone,
}: {
  grow: Grow;
  grows: Grow[];
  onDone: () => void;
}) {
  const [isExperiment, setIsExperiment] = useState(grow.is_experiment);
  const [question, setQuestion] = useState(grow.experiment_question ?? "");
  const [metric, setMetric] = useState(grow.experiment_primary_metric ?? "");
  const [baseline, setBaseline] = useState(grow.baseline_grow_id ?? "");

  const { data: experiment } = usePolling(
    () => (grow.is_experiment ? api.experiment(grow.id) : Promise.resolve(null)),
    120_000,
    grow.id,
  );

  const { submit, busy, error, done } = useSubmit(
    () =>
      api.updateGrow(grow.id, {
        is_experiment: isExperiment,
        experiment_question: question.trim() || null,
        experiment_primary_metric: metric || null,
        baseline_grow_id: baseline || null,
      }),
    onDone,
  );

  const others = grows.filter((item) => item.id !== grow.id);

  return (
    <Karte titel="Experiment">
      <FormStatus error={error} done={done} />
      <Checkbox
        label="Dieser Grow ist ein Experiment"
        checked={isExperiment}
        onChange={setIsExperiment}
      />
      {isExperiment && (
        <>
          <Field
            label="Frage"
            hint="Was möchtest du herausfinden? Eine konkrete Frage hilft dir, die Ergebnisse später einzuordnen."
          >
            <TextInput
              value={question}
              onChange={setQuestion}
              placeholder="Senkt früher eingeschaltete Abluft die Feuchtespitzen nach dem Ausschalten des Lichts?"
            />
          </Field>
          <div className="form-grid">
            <Field
              label="Vergleichs-Grow"
              hint="Wähle den Grow, mit dem du dieses Experiment vergleichen möchtest."
            >
              <Select
                value={baseline}
                onChange={setBaseline}
                options={[
                  { value: "", label: "keine" },
                  ...others.map((item) => ({
                    value: item.id,
                    label: `#${item.number} ${item.name}`,
                  })),
                ]}
              />
            </Field>
            <Field
              label="Hauptkennzahl"
              hint="Zur Auswahl stehen die Kennzahlen, die die Anlage selbst ermitteln kann."
            >
              <Select
                value={metric}
                onChange={setMetric}
                options={[
                  { value: "", label: "keine" },
                  ...(experiment?.available_metrics ?? []).map((item) => ({
                    value: item.key,
                    label: item.label,
                  })),
                ]}
              />
            </Field>
          </div>
        </>
      )}
      <div className="actions">
        <button disabled={busy} onClick={() => void submit()}>
          <T>Speichern</T>
        </button>
        <span className="small muted">
          <T>
            Sobald du eine Frage, einen Vergleichs-Grow und eine Kennzahl festgelegt hast,
            siehst du das Ergebnis auf dem Dashboard.
          </T>
        </span>
      </div>
    </Karte>
  );
}

/**
 * Daten mitnehmen (Spec §64).
 *
 * **Alle Daten gehören dem Benutzer** — und das ist erst wahr, wenn es einen Knopf gibt.
 * Die Karte zeigt je Tabelle die Zeilenzahl und zwei Links: CSV für ein
 * Tabellenprogramm, NDJSON für ein Skript.
 *
 * Die Links gehen direkt an die API und nicht durch `fetch`: ein Export kann 150 MB haben,
 * und der Browser lädt ihn dann selbst, statt ihn erst durch den JavaScript-Speicher zu
 * ziehen.
 *
 * **Was nicht drin ist, steht darunter** — im Wortlaut des Servers. Ein Datensatz, dessen
 * Lücken man erst beim Auswerten merkt, ist eine Falle.
 */
function ExportCard({ growId }: { growId: string }) {
  const { data, error } = usePolling(() => api.exportManifest(growId), 120_000, growId);

  if (error) {
    return (
      <section className="card">
        <h2>
          <T>Daten exportieren</T>
        </h2>
        <p className="notice">{error}</p>
      </section>
    );
  }
  if (!data) return null;

  return (
    <section className="card">
      <h2>
        <T>Daten exportieren</T>
      </h2>
      <p style={{ marginTop: 0 }}>
        <a href={data.archive}>
          <strong>
            <T>Gesamten Grow herunterladen</T>
          </strong>
        </a>{" "}
        <span className="small muted">
          <T>— als ZIP-Datei mit Inhaltsübersicht, allen Tabellen und Bildern.</T>
        </span>
      </p>

      <ul className="rows">
        {data.datasets.map((dataset) => (
          <li className="rowitem" key={dataset.name}>
            <div className="row">
              <strong>{dataset.name}</strong>
              <span className="small muted">
                {dataset.rows} {dataset.rows === 1 ? "Zeile" : "Zeilen"} ·{" "}
                {dataset.columns.length} Spalten
              </span>
              <span className="spacer" />
              <a href={dataset.csv}>
                <T>CSV</T>
              </a>
              <a href={dataset.ndjson}>
                <T>NDJSON</T>
              </a>
              {/* Der Parquet-Knopf erscheint nur, wenn er etwas tut — dieselbe Regel wie
                  beim Videoexport (ADR-0010). Ein Knopf, der in einen Fehler führt, ist
                  schlechter als keiner. */}
              {data.parquet.available && (
                <a href={dataset.csv.replace(".csv", ".parquet")}>
                  <T>Parquet</T>
                </a>
              )}
            </div>
            <span className="small muted">{dataset.description}</span>
          </li>
        ))}
      </ul>

      {!data.parquet.available && data.parquet.reason && (
        <p className="small muted">{data.parquet.reason}</p>
      )}

      {data.notes.length > 0 && <p className="notice">{data.notes.join(" ")}</p>}

      <details className="small muted" style={{ marginTop: 8 }}>
        <summary>
          <T>Was nicht enthalten ist</T> ({data.not_included.length})
        </summary>
        <ul style={{ paddingLeft: 18 }}>
          {data.not_included.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </details>

      <p className="small muted">
        <a href={`/api/v1/export/${growId}/manifest`}>
          <T>Inhaltsübersicht (JSON)</T>
        </a>{" "}
        <T>
          — enthält auch den aktuellen Grow-Bericht, der in der App bei jedem Aufruf neu
          berechnet wird.
        </T>
      </p>
    </section>
  );
}

/**
 * Bildeinstellungen einer Kamera (WP-115).
 *
 * **Die Regler kommen aus der Kamera, nicht aus dieser Datei.** Welche Steuerungen es
 * gibt, welche Wertebereiche gelten und ob es einen Fokus gibt, weiss nur das
 * angeschlossene Geraet — die Belichtungszeit einer BRIO geht von 3 bis 2047, andere
 * Kameras bis 10000. Eine feste Liste waere auf genau einem Modell richtig. Dasselbe
 * Muster wie beim Kanalformular in WP-111.
 */
/**
 * Bildeinstellungen einer Kamera an einem Edge Node (WP-233, ADR-0029).
 *
 * **Ein freies Feld statt einer Absage.** Die Anlage kann einen Pi nicht abfragen — er
 * hat keinen offenen Port (§20), und ein Ruecklauf „welche Steuerungen kennst du?" ist
 * ein eigenes Paket (WP-234). Was sie kann, ist speichern: der Node holt die Werte beim
 * naechsten Abruf und wendet sie an.
 *
 * **Die Vorschlagsliste ist eine Bequemlichkeit, keine Vorgabe.** Sie deckt die Namen ab,
 * die jede UVC-Kamera fuehrt; eingeben laesst sich jeder Name. Eine geschlossene Liste
 * waere hier derselbe Fehler wie ein festes Regler-Schema — welche es gibt, weiss nur das
 * Geraet, und das steht woanders.
 */
const UVC_VORSCHLAEGE = [
  "focus_automatic_continuous",
  "focus_absolute",
  "auto_exposure",
  "exposure_time_absolute",
  "white_balance_automatic",
  "white_balance_temperature",
  "gain",
  "brightness",
  "contrast",
  "saturation",
  "sharpness",
];

function FerneBildEinstellungen({
  camera,
  detail,
  gespeichert,
  nacht,
  onNacht,
}: {
  camera: CameraInfo;
  detail: string;
  gespeichert: Record<string, number>;
  nacht: boolean;
  onNacht: (wert: boolean) => void;
}) {
  // Als Liste von Paaren und nicht als Objekt: ein Objekt kann keinen halb getippten
  // Namen halten, und beim Umbenennen einer Zeile spraenge der Fokus aus dem Feld.
  const [zeilen, setZeilen] = useState<{ name: string; wert: string }[]>(() =>
    Object.entries(gespeichert).map(([name, wert]) => ({ name, wert: String(wert) })),
  );
  const [laeuft, setLaeuft] = useState(false);
  const [fehler, setFehler] = useState("");
  const [fertig, setFertig] = useState(false);

  // **Kein Effekt, der den Zustand nachzieht.** Beim Wechsel zwischen Tag und Nacht baut
  // der Aufrufer die Komponente ueber `key` neu auf; die Startwerte entstehen dann im
  // `useState` oben. Ein `setState` im Effekt waere ein zweiter Renderdurchlauf und
  // wuerde eine halb getippte Zeile wegwerfen, sobald der Abruf neu antwortet.

  const aendern = (index: number, feld: "name" | "wert", wert: string) =>
    setZeilen((bisher) =>
      bisher.map((zeile, i) => (i === index ? { ...zeile, [feld]: wert } : zeile)),
    );

  const ungueltig = zeilen.filter(
    (zeile) => zeile.name.trim() !== "" && !Number.isInteger(Number(zeile.wert)),
  );

  const speichern = async () => {
    setLaeuft(true);
    setFehler("");
    setFertig(false);
    try {
      const werte: Record<string, number> = {};
      for (const zeile of zeilen) {
        const name = zeile.name.trim();
        // Eine leere Zeile ist keine Angabe, sondern eine Zeile, die jemand stehen
        // liess. Sie als `0` zu speichern waere ein stiller Eingriff ins Bild.
        if (name === "" || zeile.wert.trim() === "") continue;
        werte[name] = Number(zeile.wert);
      }
      await api.saveCameraControls(camera.id, werte, nacht);
      setFertig(true);
    } catch (error) {
      setFehler(error instanceof Error ? error.message : String(error));
    } finally {
      setLaeuft(false);
    }
  };

  return (
    <div style={{ marginTop: 8 }}>
      <p className="small muted">{detail}</p>

      <div className="row" style={{ marginBottom: 8 }}>
        <button
          type="button"
          className={nacht ? "ghost" : ""}
          onClick={() => onNacht(false)}
        >
          <T>Tag</T>
        </button>
        <button
          type="button"
          className={nacht ? "" : "ghost"}
          onClick={() => onNacht(true)}
        >
          <T>Nacht</T>
        </button>
      </div>

      <datalist id="uvc-steuerungen">
        {UVC_VORSCHLAEGE.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>

      {zeilen.map((zeile, index) => (
        <div className="row" key={index} style={{ marginBottom: 4 }}>
          <input
            list="uvc-steuerungen"
            value={zeile.name}
            placeholder="focus_absolute"
            onChange={(event) => aendern(index, "name", event.target.value)}
            style={{ flex: 2 }}
          />
          <input
            value={zeile.wert}
            inputMode="numeric"
            placeholder="20"
            onChange={(event) => aendern(index, "wert", event.target.value)}
            style={{ flex: 1 }}
          />
          <button
            type="button"
            className="ghost"
            onClick={() => setZeilen((bisher) => bisher.filter((_, i) => i !== index))}
          >
            <T>Entfernen</T>
          </button>
        </div>
      ))}

      <div className="row" style={{ marginTop: 8 }}>
        <button
          type="button"
          className="ghost"
          onClick={() => setZeilen((bisher) => [...bisher, { name: "", wert: "" }])}
        >
          <T>Zeile hinzufügen</T>
        </button>
        <span className="spacer" />
        <button disabled={laeuft || ungueltig.length > 0} onClick={() => void speichern()}>
          <T>{laeuft ? "Speichert …" : "Speichern"}</T>
        </button>
      </div>

      {ungueltig.length > 0 && (
        <p className="notice">
          <T>Nur ganze Zahlen:</T> {ungueltig.map((zeile) => zeile.name).join(", ")}
        </p>
      )}
      {fehler && <p className="notice">{fehler}</p>}
      {fertig && (
        <p className="small muted">
          <T>
            Gespeichert. Der Node übernimmt die Werte beim nächsten Abruf — spätestens nach
            einer Minute. Danach eine Aufnahme anfordern, um sie zu sehen.
          </T>
        </p>
      )}
    </div>
  );
}

function BildEinstellungen({
  camera,
  onDone,
}: {
  camera: CameraInfo;
  onDone?: () => void;
}) {
  const [schema, setSchema] = useState<CameraControls | null>(null);
  const [werte, setWerte] = useState<Record<string, number>>({});
  const [vorschau, setVorschau] = useState<CameraPreview | null>(null);
  const [laeuft, setLaeuft] = useState("");
  const [fehler, setFehler] = useState("");
  const [nacht, setNacht] = useState(false);
  const [alle, setAlle] = useState(false);

  useEffect(() => {
    let aktiv = true;
    void api.cameraControls(camera.id).then((geladen) => {
      if (!aktiv) return;
      setSchema(geladen);
      const gespeichert = nacht ? geladen.saved_night : geladen.saved;
      // Gespeicherte Werte schlagen die aktuellen der Kamera: sie sind das, was die
      // Anlage bei der naechsten Aufnahme setzen wird.
      const start: Record<string, number> = {};
      for (const steuerung of geladen.controls) {
        const wert = gespeichert[steuerung.name] ?? steuerung.value ?? steuerung.default;
        if (wert !== null && wert !== undefined) start[steuerung.name] = wert;
      }
      setWerte(start);
    });
    return () => {
      aktiv = false;
    };
  }, [camera.id, nacht]);

  const setzen = (name: string, wert: number) =>
    setWerte((bisher) => ({ ...bisher, [name]: wert }));

  const mitFehler = async (was: string, tun: () => Promise<void>) => {
    setLaeuft(was);
    setFehler("");
    try {
      await tun();
    } catch (error) {
      setFehler(error instanceof Error ? error.message : String(error));
    } finally {
      setLaeuft("");
    }
  };

  const probe = () =>
    void mitFehler("probe", async () => {
      setVorschau(await api.cameraPreview(camera.id, werte));
    });

  const einmessen = () =>
    void mitFehler("tune", async () => {
      const ergebnis = await api.tuneCamera(camera.id);
      // **Nicht speichern, nur vorschlagen.** Ein Knopf, der ungefragt die Einstellung
      // aendert, mit der die Anlage gerade aufnimmt, waere ein Aergernis.
      setWerte((bisher) => ({ ...bisher, ...ergebnis.controls }));
      setVorschau(ergebnis.preview);
    });

  const speichern = () =>
    void mitFehler("save", async () => {
      await api.saveCameraControls(camera.id, werte, nacht);
    });

  if (schema === null) {
    return (
      <p className="small muted">
        <T>Kamera wird abgefragt …</T>
      </p>
    );
  }
  if (!schema.supported && schema.remote) {
    return (
      <FerneBildEinstellungen
        key={nacht ? "nacht" : "tag"}
        camera={camera}
        detail={schema.detail}
        gespeichert={nacht ? schema.saved_night : schema.saved}
        nacht={nacht}
        onNacht={setNacht}
      />
    );
  }
  if (!schema.supported) {
    return <p className="notice">{schema.detail}</p>;
  }

  // Eine Automatik sperrt ihre Partner. Das rechnen wir aus den aktuell **eingestellten**
  // Werten, nicht aus dem, was die Kamera beim Laden meldete — sonst bliebe ein Regler
  // grau, nachdem man die Automatik gerade ausgeschaltet hat.
  const belichtungAutomatisch = (werte["auto_exposure"] ?? 3) !== 1;
  const fokusAutomatisch = (werte["focus_automatic_continuous"] ?? 1) === 1;
  const weissAutomatisch = (werte["white_balance_automatic"] ?? 1) === 1;
  const gesperrt = (name: string) =>
    (name === "exposure_time_absolute" && belichtungAutomatisch) ||
    (name === "focus_absolute" && fokusAutomatisch) ||
    (name === "white_balance_temperature" && weissAutomatisch);

  const WICHTIG = [
    "auto_exposure",
    "exposure_time_absolute",
    "gain",
    "brightness",
    "focus_automatic_continuous",
    "focus_absolute",
  ];
  const sichtbar = alle
    ? schema.controls
    : schema.controls.filter((steuerung) => WICHTIG.includes(steuerung.name));

  return (
    <div className="card" style={{ marginTop: 10 }}>
      <div className="row" style={{ marginBottom: 10 }}>
        <strong>
          <T>Bild einstellen</T>
        </strong>
        <span className="spacer" />
        <button disabled={laeuft !== ""} onClick={einmessen}>
          {laeuft === "tune" ? "misst ein …" : "Automatisch einmessen"}
        </button>
        <button className="ghost" disabled={laeuft !== ""} onClick={probe}>
          {laeuft === "probe" ? "nimmt auf …" : "Probebild"}
        </button>
      </div>

      <p className="small muted" style={{ marginTop: 0 }}>
        <T>
          Im Zelt kann die automatische Belichtung Blätter zu hell darstellen, weil der
          Hintergrund oft dunkel ist. Mit dem Knopf oben kannst du mehrere Belichtungen
          testen und dir eine passende Einstellung vorschlagen lassen. Übernommen wird sie
          erst, wenn du unten speicherst.
        </T>
      </p>

      <div className="row" style={{ marginBottom: 10 }}>
        <button
          className={nacht ? "ghost" : ""}
          onClick={() => setNacht(false)}
          style={nacht ? undefined : { borderColor: "var(--accent)" }}
        >
          <T>bei Licht</T>
        </button>
        <button
          className={nacht ? "" : "ghost"}
          onClick={() => setNacht(true)}
          style={nacht ? { borderColor: "var(--accent)" } : undefined}
        >
          <T>bei Dunkelheit</T>
        </button>
        <span className="small muted">
          {nacht
            ? "Gilt im Nachtfenster dieser Kamera. Leer heisst: es gelten auch nachts die Werte von „bei Licht“."
            : "Gilt, solange das Licht an ist."}
        </span>
      </div>

      {vorschau && (
        <div className="row" style={{ alignItems: "flex-start", marginBottom: 10 }}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={vorschau.image}
            alt="Probebild"
            style={{ maxHeight: 220, borderRadius: 6, border: "1px solid var(--border)" }}
          />
          <div>
            <p style={{ margin: 0 }}>{vorschau.summary}</p>
            <p className="small muted" style={{ margin: "4px 0 0" }}>
              {Math.round(vorschau.clipped * 1000) / 10}{" "}
              <T>% der Bildfläche überbelichtet</T> ·{" "}
              {Math.round(vorschau.crushed * 1000) / 10} <T>% unterbelichtet</T>
            </p>
          </div>
        </div>
      )}

      <div style={{ margin: "10px 0" }}>
        <CaptureButton camera={camera} onDone={onDone} />
      </div>

      <div className="form-grid">
        {sichtbar.map((steuerung) => (
          <Field
            key={steuerung.name}
            label={steuerung.label}
            hint={
              gesperrt(steuerung.name)
                ? "Erst die zugehörige Automatik ausschalten — sonst nimmt die Kamera den Wert nicht an."
                : undefined
            }
          >
            {steuerung.options.length > 0 ? (
              <Select
                value={String(werte[steuerung.name] ?? steuerung.default ?? "")}
                onChange={(wert) => setzen(steuerung.name, Number(wert))}
                options={steuerung.options.map((option) => ({
                  value: String(option.value),
                  label: option.label,
                }))}
              />
            ) : steuerung.type === "bool" ? (
              <Select
                value={String(werte[steuerung.name] ?? steuerung.default ?? 0)}
                onChange={(wert) => setzen(steuerung.name, Number(wert))}
                options={[
                  { value: "0", label: "aus" },
                  { value: "1", label: "an" },
                ]}
              />
            ) : (
              <div className="row">
                <input
                  type="range"
                  min={steuerung.min ?? 0}
                  max={steuerung.max ?? 255}
                  step={steuerung.step ?? 1}
                  value={werte[steuerung.name] ?? steuerung.default ?? 0}
                  disabled={gesperrt(steuerung.name)}
                  onChange={(event) =>
                    setzen(steuerung.name, Number(event.currentTarget.value))
                  }
                  style={{ flex: 1, opacity: gesperrt(steuerung.name) ? 0.4 : 1 }}
                />
                <span className="small muted" style={{ minWidth: 48, textAlign: "right" }}>
                  {werte[steuerung.name] ?? steuerung.default ?? 0}
                </span>
              </div>
            )}
          </Field>
        ))}
      </div>

      {fehler && <p className="notice">{fehler}</p>}

      <div className="row" style={{ marginTop: 10 }}>
        <button disabled={laeuft !== ""} onClick={speichern}>
          {laeuft === "save" ? "speichert …" : "Speichern"}
        </button>
        <button className="ghost" onClick={() => setAlle((wert) => !wert)}>
          {alle ? "Nur das Wichtige" : `Alle ${schema.controls.length} Einstellungen`}
        </button>
      </div>
    </div>
  );
}

/**
 * Die Grundsatzentscheidung: betreibt diese Anlage schaltbare Geräte? (WP-147)
 *
 * **Vom Benutzer angestossen:** Steuergeräte bedeuten Relais, Kabel und Arbeit am Strom —
 * viele wollen die Plattform nur als Monitor benutzen. Für die ist alles
 * Gerätespezifische nicht bloss ungenutzt, sondern im Weg.
 *
 * **Ein Schalter, kein Aufräumen.** Angelegte Geräte bleiben mitsamt Verlauf erhalten; wer
 * die Steuerung später wieder einschaltet, findet alles vor. Was verschwindet, ist der
 * Weg dorthin — nicht der Bestand.
 *
 * **Beim Abschalten sagt die Karte, was es gekostet hat.** Das Backend setzt dabei jeden
 * Grow auf Automatikstufe 0, weil eine Automation, die weiterläuft und deren Bedienung
 * ausgeblendet ist, schlimmer wäre als der Zustand vorher. Das darf nicht stillschweigend
 * geschehen — die Antwort nennt die Zahl, und hier steht sie.
 */
function BetriebsartForm() {
  const [stand, setStand] = useState<boolean | null>(null);
  const [meldung, setMeldung] = useState<string | null>(null);

  const laden = useCallback(() => {
    void api.betriebsart().then((antwort) => setStand(antwort.geraetesteuerung));
  }, []);
  useEffect(laden, [laden]);

  const { submit, busy, error, done } = useSubmit(
    () => api.setzeBetriebsart(stand ?? false),
    (antwort) => {
      setMeldung(
        antwort.grows_zurueckgesetzt
          ? `${antwort.grows_zurueckgesetzt} Grow(s) stehen jetzt auf Automatikstufe 0.`
          : null,
      );
      // **Neu laden statt Zustand verteilen.** Die Betriebsart entscheidet an einem
      // Dutzend Stellen, was erscheint; die alle über einen Kontext nachziehen zu lassen
      // wäre mehr Mechanik als der seltene Wechsel wert ist.
      window.location.reload();
    },
  );

  if (stand === null) return null;

  return (
    <Karte titel="Betriebsart">
      <FormStatus error={error} done={done} />
      <p className="small" style={{ marginTop: 0 }}>
        <T>
          Betreibst du schaltbare Geräte, oder benutzt du die Anlage nur zum Beobachten?
          Steuergeräte brauchen Relais, Verkabelung und Arbeit am Strom. Wer das nicht will,
          bekommt eine Oberfläche ohne alles, was damit zusammenhängt.
        </T>
      </p>
      <Field
        label="Diese Anlage"
        hint="Gilt für die ganze Anlage, nicht je Grow — Verkabelung ist eine Eigenschaft des Zelts."
      >
        <Select
          value={stand ? "1" : "0"}
          onChange={(wert) => setStand(wert === "1")}
          options={[
            { value: "0", label: "beobachtet nur — messen, auswerten, warnen" },
            { value: "1", label: "beobachtet und steuert — mit schaltbaren Geräten" },
          ]}
        />
      </Field>
      <div className="actions">
        <button className="primary" disabled={busy} onClick={() => void submit()}>
          <T>Übernehmen</T>
        </button>
      </div>
      {meldung && <p className="notice">{meldung}</p>}
      <p className="small muted" style={{ marginTop: 8 }}>
        <T>
          Sobald du auf reines Beobachten umstellst, hört jede Automation auf zu handeln:
          jeder Grow geht auf Automatikstufe 0. Angelegte Geräte bleiben mitsamt ihrem
          Verlauf erhalten — schaltest du die Steuerung später wieder ein, ist alles wieder
          da.
        </T>
      </p>
    </Karte>
  );
}

/**
 * Das eine AC-Infinity-Konto der Anlage (WP-332/334).
 *
 * **Hub-weit, kein Grow-Bezug** — deshalb im Reiter „System". Ein/Aus eines
 * Controller-Ports bleibt über die Steckdose
 * (Shelly); dieses Konto ist nur die Grundlage für die Lüfterstärke-Steuerung über die
 * AC-Infinity-Cloud (WP-333) — die Karte legt selbst kein `Device` an, das passiert
 * weiterhin unter „Geräte" mit Treiber `ac_infinity` (`dev_id`/`port` aus der
 * Controller-Liste hier).
 */
function ACInfinityForm() {
  const [konto, setKonto] = useState<ACInfinityAccount | null>(null);
  const [email, setEmail] = useState("");
  const [passwort, setPasswort] = useState("");
  const [geraete, setGeraete] = useState<ACInfinityDevice[] | null>(null);
  const [geraeteFehler, setGeraeteFehler] = useState<string | null>(null);
  const [geraeteLaeuft, setGeraeteLaeuft] = useState(false);

  const laden = useCallback(() => {
    void api.acInfinityAccount().then((geladen) => {
      setKonto(geladen);
      setEmail(geladen.email ?? "");
      setPasswort("");
    });
  }, []);

  useEffect(laden, [laden]);

  const { submit, busy, error, done } = useSubmit(
    () => api.saveACInfinityAccount(email, passwort),
    (ergebnis) => {
      setKonto(ergebnis);
      setPasswort("");
      setGeraete(null);
    },
  );

  const geraeteAnzeigen = async () => {
    setGeraeteFehler(null);
    setGeraeteLaeuft(true);
    try {
      setGeraete(await api.acInfinityDevices());
    } catch (thrown) {
      setGeraeteFehler(thrown instanceof ApiError ? thrown.detail : String(thrown));
    } finally {
      setGeraeteLaeuft(false);
    }
  };

  if (konto === null) return null;

  return (
    <Karte titel="AC Infinity">
      <FormStatus error={error} done={done} />
      <p className="small muted" style={{ marginTop: 0 }}>
        <T>
          Ein Konto für alle AC-Infinity-Controller (Abluft, Umluft, Luftbefeuchter — für AC
          Infinity technisch derselbe Port-Typ). Ein/Aus bleibt weiterhin über die
          Steckdose; hier geht es nur um die Zugangsdaten für die Lüfterstärke-Steuerung.
        </T>
      </p>
      {konto.configured && (
        <p className="small">
          <T>Eingerichtet für</T> <b>{konto.email}</b>
          {" — "}
          {konto.healthy ? (
            <T>Verbindung funktioniert.</T>
          ) : (
            (konto.last_error ?? <T>Verbindung fehlgeschlagen.</T>)
          )}
        </p>
      )}
      <div className="form-grid">
        <Field label="E-Mail">
          <TextInput value={email} onChange={setEmail} placeholder="deine@email.de" />
        </Field>
        <div className="field">
          <label htmlFor="ac-infinity-passwort">
            <T>{konto.configured ? "Neues Passwort" : "Passwort"}</T>
          </label>
          <input
            id="ac-infinity-passwort"
            type="password"
            autoComplete="off"
            value={passwort}
            onChange={(event) => setPasswort(event.currentTarget.value)}
          />
        </div>
      </div>
      <div className="row" style={{ marginTop: 8 }}>
        <button
          className="primary"
          disabled={busy || !email || !passwort}
          onClick={() => void submit()}
        >
          <T>{konto.configured ? "Aktualisieren" : "Einrichten"}</T>
        </button>
        {konto.configured && (
          <DeleteButton
            label="Konto entfernen"
            remove={async () => {
              await api.deleteACInfinityAccount();
            }}
            onDone={() => {
              setKonto({
                configured: false,
                email: null,
                last_checked_at: null,
                last_error: null,
                healthy: false,
              });
              setEmail("");
              setPasswort("");
              setGeraete(null);
            }}
          />
        )}
      </div>

      {konto.configured && (
        <>
          <button
            type="button"
            className="ghost"
            style={{ marginTop: 12 }}
            disabled={geraeteLaeuft}
            onClick={() => void geraeteAnzeigen()}
          >
            <T>Controller anzeigen</T>
          </button>
          {geraeteFehler && <p className="notice error">{geraeteFehler}</p>}
          {geraete && (
            <dl className="insight-evidence" style={{ marginTop: 8 }}>
              {geraete.length === 0 ? (
                <div>
                  <dd>
                    <T>Keine Controller in diesem Konto gefunden.</T>
                  </dd>
                </div>
              ) : (
                geraete.map((geraet) => (
                  <div key={geraet.dev_id}>
                    <dt>{geraet.dev_name}</dt>
                    <dd>
                      {geraet.dev_id} — {geraet.online ? <T>online</T> : <T>offline</T>}
                    </dd>
                  </div>
                ))
              )}
            </dl>
          )}
          <p className="small muted">
            <T>
              Um einen Controller-Port zu steuern, lege unter „Geräte“ ein neues Gerät mit
              Treiber „ac_infinity“ an und trage dort die Controller-ID sowie den Port ein.
            </T>
          </p>
        </>
      )}
    </Karte>
  );
}
