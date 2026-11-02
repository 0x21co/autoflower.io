"use client";

import { createContext, useContext, useState } from "react";
import { ApiError } from "@/lib/api";
import { useSprache } from "@/lib/i18n";

/**
 * Kleine Formularbausteine.
 *
 * Kein Formular-Paket: die Formulare hier sind flach, und die eigentliche Prüfung
 * macht das Backend — es kennt die Regeln (Hysterese-Pflicht, Treiber-Schema,
 * Wertebereiche) und ist die einzige Stelle, die sie kennen darf. Eine zweite
 * Prüfung in der Oberfläche würde auseinanderlaufen.
 *
 * Die Oberfläche prüft nur, was ohne Serverwissen möglich ist: Pflichtfelder und
 * Zahlenformate. Alles andere kommt als Fehlermeldung vom Backend zurück und wird
 * **im Wortlaut** gezeigt — die Meldungen sind dort in verständlichem Deutsch
 * formuliert und nennen die erlaubten Werte.
 */

/**
 * **Uebersetzt wird hier unten, nicht an jeder Aufrufstelle** (WP-135b/c).
 *
 * Die Formularbausteine bekommen ihre Beschriftungen als gewoehnliche Zeichenketten —
 * `label="Name"`, `hint="…"`, Auswahllisten mit `label:`. Jede dieser Stellen einzeln in
 * `t()` zu wickeln hiesse, ueber tausend Zeilen anzufassen und bei jeder neuen Karte
 * wieder daran zu denken. Der deutsche Text ist ohnehin der Schluessel (`lib/i18n`), und
 * was im Woerterbuch fehlt, bleibt deutsch — die Uebersetzung an dieser Stelle kann
 * darum nichts kaputt machen, was vorher heil war.
 */
export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  const { t } = useSprache();
  return (
    <label className="field">
      <span className="label">{t(label)}</span>
      {children}
      {hint && <span className="hint">{t(hint)}</span>}
    </label>
  );
}

export function TextInput({
  value,
  onChange,
  placeholder,
  type = "text",
  disabled = false,
}: {
  value: string;
  onChange: (next: string) => void;
  placeholder?: string;
  type?: "text" | "number" | "time" | "password" | "datetime-local";
  disabled?: boolean;
}) {
  const { t } = useSprache();
  return (
    <input
      type={type}
      value={value}
      disabled={disabled}
      placeholder={placeholder === undefined ? undefined : t(placeholder)}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

export function Select({
  value,
  onChange,
  options,
}: {
  value: string;
  onChange: (next: string) => void;
  options: { value: string; label: string }[];
}) {
  const { t } = useSprache();
  return (
    <select value={value} onChange={(event) => onChange(event.target.value)}>
      {options.map((option) => (
        <option key={option.value} value={option.value}>
          {t(option.label)}
        </option>
      ))}
    </select>
  );
}

export function Checkbox({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
}) {
  const { t } = useSprache();
  return (
    <label className="row small" style={{ cursor: "pointer" }}>
      <input
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
      />
      {t(label)}
    </label>
  );
}

/**
 * Verwaltet Absenden, Fehler und Rückmeldung eines Formulars.
 *
 * Die Rückmeldung bleibt stehen, bis der nächste Versuch läuft: ein Erfolg, der nach
 * zwei Sekunden verschwindet, wird übersehen — und dann klickt jemand ein zweites Mal.
 */
/**
 * Ein aufklappbarer Bearbeitungsbereich (WP-119).
 *
 * **Vom Benutzer gemeldet:** „Wenn ich in den Settings die Kamera bearbeite und dann auf
 * Speichern klicke, dann bleiben die Settings offen. Das muss natürlich zugehen — und
 * dieses Verhalten sollte sich grundsätzlich über die UI durchziehen."
 *
 * Der zweite Satz ist der eigentliche Auftrag. Deshalb ein Hook statt einer Korrektur an
 * der einen Karte: `useSubmit` schliesst den Bereich nach dem Speichern selbst, sobald er
 * eine Klappe kennt. Wer eine neue Karte baut, bekommt das Verhalten damit geschenkt und
 * muss nicht daran denken.
 *
 * **Warum Zugehen richtig ist:** ein Formular, das nach dem Speichern offen bleibt, sieht
 * genauso aus wie eines, bei dem nichts passiert ist. Der Benutzer drückt dann ein
 * zweites Mal — und bei einem Vorgang, der Geld oder Zeit kostet, ist das teuer.
 */
export function useKlappe(anfangs = false) {
  const [offen, setOffen] = useState(anfangs);
  return {
    offen,
    umschalten: () => setOffen((wert) => !wert),
    schliessen: () => setOffen(false),
  };
}

export interface Klappe {
  offen: boolean;
  umschalten: () => void;
  schliessen: () => void;
}

/**
 * Die Klappe der umgebenden `<Karte>`, falls es eine gibt (WP-128).
 *
 * `useSubmit` liest sie hier statt sie an jeder Aufrufstelle als drittes Argument
 * mitzugeben — genau das war der Fehler in WP-119: eine Klappe, die man vergessen kann,
 * wird vergessen. Wer eine Karte um sein Formular legt, bekommt das Zuklappen beim
 * Speichern geschenkt.
 */
const KlappeContext = createContext<Klappe | null>(null);

export function useSubmit<T>(
  action: () => Promise<T>,
  onDone?: (result: T) => void,
  /**
   * Normalerweise weggelassen — dann greift die Klappe der umgebenden `<Karte>`.
   * Eine eigene `Klappe` (z. B. bei einem Eintrag in einer Liste, ausserhalb jeder
   * `<Karte>`) überschreibt die aus dem Kontext. `null` schaltet das Zuklappen
   * ausdrücklich ab — für „Ausprobieren"-Aktionen wie ein Probebild: die will man
   * sehen, nicht wegklicken (WP-128).
   */
  klappe?: Klappe | null,
) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const kontextKlappe = useContext(KlappeContext);
  const wirksameKlappe =
    klappe === null ? undefined : (klappe ?? kontextKlappe ?? undefined);

  const submit = async () => {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const result = await action();
      setDone("Gespeichert.");
      // **Erst schliessen, dann melden.** Ein Bereich, der offen bleibt, sieht aus wie
      // einer, bei dem nichts passiert ist (WP-119).
      wirksameKlappe?.schliessen();
      onDone?.(result);
    } catch (thrown) {
      // Der Wortlaut vom Server: er nennt die erlaubten Werte und ist verständlich
      // formuliert. Ihn durch ein eigenes "Fehler beim Speichern" zu ersetzen würde
      // die einzige brauchbare Information wegwerfen.
      setError(
        thrown instanceof ApiError
          ? thrown.detail
          : thrown instanceof Error
            ? thrown.message
            : String(thrown),
      );
    } finally {
      setBusy(false);
    }
  };

  return { submit, busy, error, done, setDone };
}

export function FormStatus({ error, done }: { error: string | null; done: string | null }) {
  const { t } = useSprache();
  if (error) return <p className="notice error">{error}</p>;
  if (done) return <p className="notice ok">{t(done)}</p>;
  return null;
}

/**
 * Eine einklappbare Karte, standardmässig zu (WP-128).
 *
 * **Vom Benutzer gemeldet:** die Einstellungsseiten sind ein Block aus lauter
 * aufgeschlagenen Karten — man scrollt endlos, und Speichern lässt alles offen stehen.
 * WP-119 hatte das Zuklappen nach dem Speichern schon für die Detailpanels je Eintrag
 * gebaut (einen Sensor bearbeiten, eine Kamera); `<Karte>` ist derselbe Gedanke für die
 * Karten, die vorher **nie** zuklappten, weil es dort nichts zuzuklappen gab — „Grow
 * anlegen", Sicherheitsgrenzen, Benutzerverwaltung und der Rest der Einstellungen.
 *
 * Die Klappe gehört der Karte, nicht dem Formular darin: sie geht über
 * `KlappeContext` an jedes `useSubmit` im Inneren, ohne dass der Autor eines neuen
 * Formulars daran denken muss (die Lehre aus WP-128 — ein optionaler Parameter wird
 * vergessen, ein Baustein, der es selbst erledigt, nicht).
 */
export function Karte({
  titel,
  children,
  startOffen = false,
}: {
  titel: string;
  children: React.ReactNode;
  /** Auch für Seiten mit genau einer aufklappbaren Aufgabe: sie öffnet direkt. */
  startOffen?: boolean;
}) {
  const klappe = useKlappe(startOffen);
  const { t } = useSprache();
  return (
    // Password managers (e.g. Proton Pass) can add attributes to this static
    // wrapper before hydration. Tolerate wrapper attributes only; React still
    // checks the interactive children and their state normally.
    <section className="card" suppressHydrationWarning>
      <button
        type="button"
        className="karte-kopf"
        onClick={klappe.umschalten}
        aria-expanded={klappe.offen}
      >
        <h2>{t(titel)}</h2>
        <span className="karte-pfeil" aria-hidden="true">
          {klappe.offen ? "▾" : "▸"}
        </span>
      </button>
      {klappe.offen && (
        <KlappeContext.Provider value={klappe}>
          <div className="karte-inhalt">{children}</div>
        </KlappeContext.Provider>
      )}
    </section>
  );
}

/**
 * Ein **Anlegen**-Formular unter einer Liste (WP-075, Klappverhalten aus WP-205).
 *
 * **Warum es das gibt, und was vorher fehlte.** WP-075 hat je Ressource *eine* Karte
 * eingerichtet: Liste oben, Anlegen-Formular eingeklappt darunter, als natives
 * `<details className="adder">`. WP-119 hat danach das Zuklappen-nach-dem-Speichern
 * eingefuehrt — aber nur fuer `<Karte>` und die Bearbeiten-Zeilen. **Die vier
 * Anlegen-Formulare blieben bei ihrem nativen `<details>` und wussten von `useSubmit`
 * nichts.** Wer eine Zone anlegte, sah das Formular danach offen stehen, mit seinen alten
 * Werten, und klickte ein zweites Mal.
 *
 * Es gab also **zwei Klappmechanismen mit verschiedenen Verträgen** — und das ist die
 * eigentliche Ursache, nicht die vier Fundstellen. Der zweite bekommt hier denselben
 * Vertrag wie der erste: er stellt eine `Klappe` bereit, und `useSubmit` schliesst sie.
 *
 * **`<details>` bleibt als Element**, weil Tastatur und Vorlesegeraete es kennen — nur
 * `open` ist jetzt gesteuert. Ein `<div>` mit eigener Aufklapp-Logik waere ein dritter
 * Mechanismus gewesen.
 */
export function Anlegen({ titel, children }: { titel: string; children: React.ReactNode }) {
  const klappe = useKlappe();
  const { t } = useSprache();
  return (
    <details
      className="adder"
      open={klappe.offen}
      // **`onToggle` statt `onClick` am `<summary>`.** Ein `<details>` mit gesteuertem
      // `open` klappt sonst nicht mehr auf: der Browser will den Zustand selbst aendern,
      // React setzt ihn zurueck, und der Benutzer klickt ins Leere.
      onToggle={(event) => {
        const offen = (event.currentTarget as HTMLDetailsElement).open;
        if (offen !== klappe.offen) klappe.umschalten();
      }}
    >
      <summary>{t(titel)}</summary>
      <KlappeContext.Provider value={klappe}>{children}</KlappeContext.Provider>
    </details>
  );
}

/**
 * Der Weg in einen Bearbeitungsbereich hinein.
 *
 * **Er verschwindet, sobald der Bereich offen ist.** Vorher wurde derselbe Knopf zu
 * „Schliessen" — und stand damit oben als dritter Ausgang neben „Speichern" und
 * „Verwerfen" unten. Wer ihn drueckte, verlor seine Eingaben ohne Rueckfrage, obwohl
 * „Schliessen" nach dem harmlosesten der drei Knoepfe klingt.
 */
export function BearbeitenKnopf({ klappe }: { klappe: Klappe }) {
  const { t } = useSprache();
  if (klappe.offen) return null;
  return (
    <button type="button" className="ghost" onClick={klappe.umschalten}>
      {t("Bearbeiten")}
    </button>
  );
}

/**
 * Die Knoepfe unter einem offenen Bearbeitungsbereich (Benutzerwunsch: „ein schliessen
 * button, ein speichern und discard — das ist nicht intuitiv geloest").
 *
 * **Zwei Ausgaenge, nicht drei, und beide schliessen.** „Speichern" uebernimmt und geht
 * zu (das macht `useSubmit` ueber die Klappe), „Abbrechen" verwirft und geht zu. Der
 * alte Zustand — oben „Schliessen", unten „Verwerfen", das eines von beidem tat und
 * offen liess — zwang jeden dazu, den Unterschied zwischen drei aehnlich klingenden
 * Woertern zu erraten, bevor er wusste, was mit seinen Eingaben passiert.
 *
 * `weitere` steht **rechts abgesetzt**: Stilllegen und Loeschen betreffen den Eintrag als
 * Ganzes, nicht die offene Eingabe, und gehoeren darum nicht in dieselbe Gruppe.
 */
export function EditAktionen({
  save,
  abbrechen,
  weitere,
}: {
  save: { busy: boolean; submit: () => Promise<unknown> };
  abbrechen: () => void;
  weitere?: React.ReactNode;
}) {
  const { t } = useSprache();
  return (
    <div className="actions">
      <button
        type="button"
        className="primary"
        disabled={save.busy}
        onClick={() => void save.submit()}
      >
        {save.busy ? "…" : t("Speichern")}
      </button>
      <button type="button" className="ghost" disabled={save.busy} onClick={abbrechen}>
        {t("Abbrechen")}
      </button>
      {weitere && (
        <>
          <span className="spacer" />
          {weitere}
        </>
      )}
    </div>
  );
}
