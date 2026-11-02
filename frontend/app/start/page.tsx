"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { usePersistentState, usePolling } from "@/lib/hooks";
import { T } from "@/lib/i18n";

type Cultivar = "photoperiod" | "autoflower" | "unknown";
type Place = "tent" | "room" | "other";

/**
 * Der gefuehrte Weg zum ersten Grow (UX-009).
 *
 * **Sieben Fragen, ein Ergebnis.** Am Ende steht ein Grow mit Messorten und — wenn es
 * eine passende Vorlage gibt — mit Phasen und Zielbereichen. Ohne Phasen hat der Grow
 * keine Zielbereiche, und ohne Zielbereiche gibt es keine Alarme; darum sagt der letzte
 * Schritt ausdruecklich, was noch fehlt, statt still auf die Startseite zu springen.
 *
 * **Die Betriebsart ist anlagenweit, nicht Teil dieses Grows** (`api/v1/betriebsart.py`).
 * Sie steht hier trotzdem, weil beim ersten Grow niemand sonst danach fragt — aber sie
 * wird nur geschrieben, wenn sie sich aendert, und ein Abschalten wird angesagt: der
 * Endpunkt setzt dabei **jeden** Grow auf Autonomie-Level 0. Wer seinen zweiten Grow
 * anlegt und die empfohlene Vorgabe stehen laesst, wuerde sonst nebenbei die Automatik
 * der ganzen Anlage abschalten.
 */
export default function StartPage() {
  const router = useRouter();
  const [, selectGrow] = usePersistentState<string | null>("motherplant.grow", null);
  const [createdGrowId, setCreatedGrowId] = useState<string | null>(null);
  const [templateApplied, setTemplateApplied] = useState(false);
  // Einmal laden: der Katalog der Vorlagen aendert sich nicht, waehrend jemand ein
  // Formular ausfuellt.
  const { data: templates } = usePolling(() => api.phaseTemplates(), 0);
  const { data: betriebsart } = usePolling(() => api.betriebsart(), 0);
  const [step, setStep] = useState(0);
  const [name, setName] = useState("");
  const [genetics, setGenetics] = useState("");
  const [cultivar, setCultivar] = useState<Cultivar>("photoperiod");
  const [place, setPlace] = useState<Place>("tent");
  const [size, setSize] = useState("60 × 60 cm");
  const [plants, setPlants] = useState("1");
  const [medium, setMedium] = useState("Erde");
  const [control, setControl] = useState<boolean | null>(null);
  const [templateKey, setTemplateKey] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const validPlants = Number.isInteger(Number(plants)) && Number(plants) >= 1;
  const steps = 7;
  const weiterMoeglich = !(step === 0 && !name.trim()) && !(step === 4 && !validPlants);
  const weiter = () => {
    if (weiterMoeglich) setStep((current) => Math.min(steps - 1, current + 1));
  };
  // Vor der ersten Antwort gilt, was die Anlage heute tut — nicht „nur beobachten".
  const geraetesteuerung = control ?? betriebsart?.geraetesteuerung ?? false;
  const schaltetAb = betriebsart?.geraetesteuerung === true && !geraetesteuerung;
  const matchingTemplate = useMemo(() => {
    if (!templates || cultivar === "unknown") return null;
    return templates.find((template) => template.cultivar_type === cultivar) ?? null;
  }, [templates, cultivar]);
  // **Eine ausdrueckliche Wahl schlaegt die abgeleitete.** Wer „ich weiss es nicht"
  // antwortet, bekommt keine Vorlage ueber den Sortentyp — und ohne Vorlage entstuende ein
  // Grow ohne Phasen, ohne Zielbereiche und ohne Alarme. Die Oberflaeche haette danach
  // keinen Weg, Phasen nachzutragen (der Vorlagen-Import liegt seit WP-376b unter
  // „Grow einrichten" und ist ohne Geraetesteuerung ausgeblendet). Darum wird hier
  // gefragt, statt den
  // Benutzer damit allein zu lassen.
  const chosenTemplate = useMemo(
    () => templates?.find((template) => template.key === templateKey) ?? matchingTemplate,
    [templates, templateKey, matchingTemplate],
  );

  const finish = async () => {
    if (!name.trim() || !validPlants || busy) return;
    setBusy(true);
    setError(null);
    try {
      const grow = createdGrowId
        ? { id: createdGrowId }
        : await api.createGrow({
            name: name.trim(),
            plant_count: Number(plants),
            genetics: genetics.trim() || null,
            medium: medium.trim() || null,
            notes:
              place === "tent"
                ? `Growzelt · ${size}`
                : place === "room"
                  ? "Growraum"
                  : null,
            zones: [
              { key: "canopy", name: "Canopy" },
              { key: "room", name: place === "tent" ? "Room" : "Umgebung" },
            ],
            phases: [],
          });

      setCreatedGrowId(grow.id);
      if (chosenTemplate && !templateApplied) {
        await api.applyPhaseTemplate(chosenTemplate.key, grow.id, false);
        setTemplateApplied(true);
      }
      // **Nur schreiben, wenn sich etwas aendert.** Ein `false` auf diesen Endpunkt setzt
      // jeden Grow der Anlage auf Autonomie-Level 0 — das darf nicht der Nebeneffekt
      // davon sein, dass jemand die Vorgabe eines Formulars stehen laesst.
      if (betriebsart && betriebsart.geraetesteuerung !== geraetesteuerung)
        await api.setzeBetriebsart(geraetesteuerung);
      selectGrow(grow.id);
      router.push("/");
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="onboarding-shell">
      <header className="onboarding-head">
        <div>
          <span className="eyebrow">
            <T>Willkommen bei AutoFlower</T>
          </span>
          <strong>
            <T>Lass uns deinen Grow einrichten.</T>
          </strong>
        </div>
        <span className="onboarding-progress">
          <T>Schritt</T> {step + 1} / {steps}
        </span>
      </header>

      <div className="onboarding-bar">
        <span style={{ width: `${((step + 1) / steps) * 100}%` }} />
      </div>

      <main className="onboarding-card">
        {error && <p className="notice error">{error}</p>}
        {step === 0 && (
          <Step
            title="Wie soll dein Grow heißen?"
            text="Ein Name, den du später sofort wiedererkennst."
          >
            <input
              className="onboarding-input"
              autoFocus
              value={name}
              onChange={(event) => setName(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") weiter();
              }}
              placeholder="z. B. White Widow · Herbst 2026"
            />
          </Step>
        )}
        {step === 1 && (
          <Step
            title="Was wächst bei dir?"
            text="Wenn du die Sorte noch nicht kennst, kannst du das Feld einfach leer lassen."
          >
            <input
              className="onboarding-input"
              autoFocus
              value={genetics}
              onChange={(event) => setGenetics(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") weiter();
              }}
              placeholder="z. B. White Widow"
            />
          </Step>
        )}
        {step === 2 && (
          <Step
            title="Auto oder Photoperiod?"
            text="Damit kann AutoFlower die passende vorhandene Phasenvorlage auswählen."
          >
            <Choices
              value={cultivar}
              onChange={(value) => setCultivar(value as Cultivar)}
              items={[
                [
                  "photoperiod",
                  "Photoperiod",
                  "Wachstum und Blüte werden über den Lichtzyklus gesteuert.",
                ],
                [
                  "autoflower",
                  "Autoflower",
                  "Die Pflanze wechselt altersabhängig in die Blüte.",
                ],
                [
                  "unknown",
                  "Ich weiß es nicht",
                  "Kein Problem — Phasen kannst du später auswählen.",
                ],
              ]}
            />
            {templates && !matchingTemplate && templates.length > 0 && (
              <>
                <p className="small muted">
                  <T>
                    Für diese Antwort gibt es keine automatisch passende Phasenvorlage.
                    Wähle eine aus — sie bringt Phasen und Zielbereiche mit, und ohne die
                    kann AutoFlower nicht warnen.
                  </T>
                </p>
                <Choices
                  value={templateKey ?? ""}
                  onChange={(value) => setTemplateKey(value || null)}
                  items={[
                    ...templates.map(
                      (template) =>
                        [template.key, template.name, template.description ?? ""] as [
                          string,
                          string,
                          string,
                        ],
                    ),
                    [
                      "",
                      "Später entscheiden",
                      "Der Grow entsteht ohne Phasen. Zielbereiche und Alarme fehlen dann noch.",
                    ],
                  ]}
                />
              </>
            )}
          </Step>
        )}
        {step === 3 && (
          <Step
            title="Wo wächst sie?"
            text="Wir verwenden das später für verständliche Messorte und die Grow-Dokumentation."
          >
            <Choices
              value={place}
              onChange={(value) => setPlace(value as Place)}
              items={[
                ["tent", "Growzelt", "Kompakte, geschlossene Indoor-Umgebung."],
                ["room", "Growraum", "Eigener Raum oder größerer Indoor-Bereich."],
                ["other", "Andere Umgebung", "Du kannst Details später ergänzen."],
              ]}
            />
          </Step>
        )}
        {step === 4 && (
          <Step
            title={place === "tent" ? "Wie groß ist dein Zelt?" : "Noch zwei Angaben"}
            text="Diese Angaben helfen bei Vergleichen und späteren Empfehlungen."
          >
            {place === "tent" && (
              <Choices
                value={size}
                onChange={setSize}
                items={[
                  ["60 × 60 cm", "60 × 60 cm", ""],
                  ["80 × 80 cm", "80 × 80 cm", ""],
                  ["100 × 100 cm", "100 × 100 cm", ""],
                  ["120 × 120 cm", "120 × 120 cm", ""],
                ]}
                compact
              />
            )}
            <div className="onboarding-two">
              <label>
                <span>
                  <T>Pflanzen</T>
                </span>
                <input
                  type="number"
                  min="1"
                  value={plants}
                  onChange={(event) => setPlants(event.target.value)}
                />
              </label>
              <label>
                <span>
                  <T>Substrat</T>
                </span>
                <input
                  value={medium}
                  onChange={(event) => setMedium(event.target.value)}
                  placeholder="Erde, Kokos …"
                />
              </label>
            </div>
          </Step>
        )}
        {step === 5 && (
          <Step
            title="Was soll AutoFlower tun?"
            text="Du kannst das später jederzeit ändern."
          >
            <Choices
              value={geraetesteuerung ? "control" : "monitor"}
              onChange={(value) => setControl(value === "control")}
              items={[
                [
                  "monitor",
                  "Meinen Grow überwachen",
                  "Messwerte, Warnungen, Timeline und Kamera. Empfohlen zum Start.",
                ],
                [
                  "control",
                  "Auch Geräte steuern",
                  "Zusätzlich Licht, Lüfter und andere Aktoren innerhalb deiner Sicherheitsgrenzen.",
                ],
              ]}
            />
            {schaltetAb && (
              <p className="notice">
                <T>
                  Diese Anlage steuert derzeit Geräte. Diese Einstellung gilt für die ganze
                  Anlage, nicht nur für diesen Grow: „nur überwachen“ blendet die
                  Gerätesteuerung überall aus und setzt jeden Grow auf Automatikstufe 0 —
                  laufende Automatiken schalten dann nichts mehr.
                </T>
              </p>
            )}
          </Step>
        )}
        {step === 6 && (
          <Step
            title="Bereit."
            text="AutoFlower legt jetzt deinen Grow und die wichtigsten Messorte an. Hardware kannst du direkt danach oder später verbinden."
          >
            <div className="onboarding-summary">
              <Summary label="Grow" value={name || "—"} />
              <Summary label="Sorte" value={genetics || "Noch offen"} />
              <Summary
                label="Typ"
                value={
                  cultivar === "photoperiod"
                    ? "Photoperiod"
                    : cultivar === "autoflower"
                      ? "Autoflower"
                      : "Noch offen"
                }
              />
              <Summary
                label="Umgebung"
                value={
                  place === "tent"
                    ? `Growzelt · ${size}`
                    : place === "room"
                      ? "Growraum"
                      : "Andere Umgebung"
                }
              />
              <Summary
                label="Betrieb"
                value={geraetesteuerung ? "Monitoring + Gerätesteuerung" : "Monitoring"}
              />
            </div>
            {chosenTemplate ? (
              <p className="small muted">
                <T>Phasen und Zielbereiche kommen aus der Vorlage</T>{" "}
                <strong>{chosenTemplate.name}</strong>.{" "}
                <T>Du kannst sie danach jederzeit anpassen.</T>
              </p>
            ) : (
              <p className="notice">
                <T>
                  Dieser Grow entsteht ohne Phasen — und damit ohne Zielbereiche und ohne
                  Alarme. Du kannst im Schritt „Auto oder Photoperiod?“ eine Vorlage wählen,
                  um das zu ändern.
                </T>
              </p>
            )}
            {createdGrowId && (
              <p className="notice">
                <T>
                  Dein Grow ist bereits angelegt. Der Knopf schließt nur noch die restlichen
                  Schritte ab.
                </T>
              </p>
            )}
          </Step>
        )}
      </main>

      <footer className="onboarding-actions">
        <button
          className="ghost"
          disabled={step === 0 || busy || createdGrowId !== null}
          onClick={() => setStep((current) => Math.max(0, current - 1))}
        >
          <T>Zurück</T>
        </button>
        <span className="spacer" />
        {step < steps - 1 ? (
          <button className="primary" disabled={!weiterMoeglich} onClick={weiter}>
            <T>Weiter</T>
          </button>
        ) : (
          <button
            className="primary"
            disabled={busy || !name.trim() || !validPlants}
            onClick={() => void finish()}
          >
            {busy ? <T>Wird eingerichtet …</T> : <T>Grow starten</T>}
          </button>
        )}
      </footer>
    </div>
  );
}

function Step({
  title,
  text,
  children,
}: {
  title: string;
  text: string;
  children: React.ReactNode;
}) {
  return (
    <section className="onboarding-step">
      <h1>
        <T>{title}</T>
      </h1>
      <p>
        <T>{text}</T>
      </p>
      <div className="onboarding-content">{children}</div>
    </section>
  );
}

function Choices({
  value,
  onChange,
  items,
  compact = false,
}: {
  value: string;
  onChange: (value: string) => void;
  items: [string, string, string][];
  compact?: boolean;
}) {
  return (
    <div className={`onboarding-choices ${compact ? "compact" : ""}`}>
      {items.map(([key, title, text]) => (
        <button
          key={key}
          type="button"
          className={value === key ? "selected" : ""}
          onClick={() => onChange(key)}
        >
          <strong>
            <T>{title}</T>
          </strong>
          {text && (
            <small>
              <T>{text}</T>
            </small>
          )}
          <span className="choice-mark">{value === key ? "✓" : "○"}</span>
        </button>
      ))}
    </div>
  );
}

function Summary({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <span>
        <T>{label}</T>
      </span>
      <strong>{value}</strong>
    </div>
  );
}
