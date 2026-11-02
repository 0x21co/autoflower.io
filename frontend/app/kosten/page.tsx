"use client";

import { useState } from "react";
import {
  api,
  type CategoryTotal,
  type CostCategory,
  type CostEntry,
  type CostSummary,
  type DeviceCost,
  type Grow,
} from "@/lib/api";
import { DeleteButton } from "@/components/Delete";
import {
  BearbeitenKnopf,
  EditAktionen,
  Field,
  FormStatus,
  Karte,
  Select,
  TextInput,
  useSubmit,
  useKlappe,
} from "@/components/Form";
import { GrowPicker, useSelectedGrow } from "@/components/GrowPicker";
import { Tabs, useBereich, type BereichDef } from "@/components/Tabs";
import { usePolling } from "@/lib/hooks";

import { T } from "@/lib/i18n";
/**
 * Kosten (Spec §40).
 *
 * **Zwei Summen, keine gemeinsame** — die Entscheidung aus ADR-0011, und die Oberfläche
 * ist der Ort, an dem sie sichtbar wird. Was dieser Grow verbraucht hat, steht getrennt
 * von dem, was die Anlage gekostet hat: eine Lampe für 200 EUR läuft durch viele Grows,
 * und ein Vergleich zweier Grows soll nicht zeigen, wann jemand eingekauft hat.
 *
 * Eine eigene Seite und keine Karte auf dem Dashboard: Kosten werden gelegentlich
 * gepflegt, nicht überwacht.
 */
type KostenBereich = "grow" | "anlage" | "erfassen";

/**
 * Drei Bereiche (WP-077). Die beiden Summen bleiben **ueber** den Reitern stehen: sie
 * sind der Grund, warum man die Seite aufruft, und ihre Aussage ist der Vergleich —
 * hinter Reitern koennte man sie nicht mehr nebeneinander lesen.
 */
const KOSTEN_BEREICHE: readonly BereichDef<KostenBereich>[] = [
  { key: "grow", label: "Dieser Grow" },
  { key: "anlage", label: "Anlage" },
  { key: "erfassen", label: "Erfassen" },
];

export default function CostsPage() {
  const [bereich, merkeBereich] = useBereich<KostenBereich>(
    "motherplant.kosten.bereich",
    "grow",
  );
  const { grows, selected, select, refresh: refreshGrows } = useSelectedGrow();
  const grow = grows.find((candidate) => candidate.id === selected) ?? null;
  const [reloadKey, setReloadKey] = useState(0);
  const refresh = () => setReloadKey((value) => value + 1);
  const refreshAll = () => {
    refresh();
    refreshGrows();
  };

  const { data: summary } = usePolling(
    () => (selected ? api.costSummary(selected) : Promise.resolve(null)),
    60_000,
    `${selected}-${reloadKey}`,
  );
  const { data: growCosts } = usePolling(
    () => (selected ? api.costs({ growId: selected }) : Promise.resolve(null)),
    60_000,
    `grow-${selected}-${reloadKey}`,
  );
  const { data: installationCosts } = usePolling(
    () => api.costs({ installation: true }),
    60_000,
    `anlage-${reloadKey}`,
  );

  return (
    <>
      <div className="growhead">
        <span>Kosten</span>
        <span className="spacer" />
        <GrowPicker grows={grows} selected={selected} onSelect={select} />
      </div>

      {summary && <Summary summary={summary} grow={grow} onPriceSaved={refreshAll} />}

      <Tabs
        bereiche={KOSTEN_BEREICHE}
        aktiv={bereich}
        onWaehle={merkeBereich}
        label="Bereiche der Kosten"
      />

      <div className="page-col">
        {bereich === "grow" && (
          <CostList
            title="Dieser Grow"
            entries={growCosts}
            currency={summary?.currency ?? "EUR"}
            empty="Für diesen Grow ist noch nichts erfasst."
            onDone={refresh}
          />
        )}
        {bereich === "anlage" && (
          <CostList
            title="Anlage"
            entries={installationCosts}
            currency={summary?.currency ?? "EUR"}
            empty="Für die Anlage ist noch nichts erfasst."
            onDone={refresh}
          />
        )}
        {bereich === "erfassen" && selected && (
          <NewCost growId={selected} onDone={refresh} />
        )}
      </div>
    </>
  );
}

const CATEGORIES: { value: CostCategory; label: string }[] = [
  { value: "water", label: "Wasser" },
  { value: "consumable", label: "Verbrauchsmaterial (Erde, Dünger, Filter)" },
  { value: "hardware", label: "Ausstattung (Lampe, Zelt, Lüfter)" },
  { value: "other", label: "Sonstiges" },
];

const LABELS: Record<string, string> = {
  water: "Wasser",
  consumable: "Verbrauchsmaterial",
  hardware: "Hardware",
  other: "Sonstiges",
};

function money(amount: number, currency: string): string {
  return `${amount.toFixed(2)} ${currency}`;
}

/** Die beiden Summen — nebeneinander und ausdrücklich nicht addiert. */
function Summary({
  summary,
  grow,
  onPriceSaved,
}: {
  summary: CostSummary;
  grow: Grow | null;
  onPriceSaved: () => void;
}) {
  return (
    <div className="pair" style={{ marginBottom: 16 }}>
      <section className="card">
        <h2>
          <T>Dieser Grow</T>
        </h2>
        <div className="reading">
          <span className="name">Verbrauchskosten</span>
          <span className="figure">{money(summary.grow_total, summary.currency)}</span>
          <span className="target">
            <T>Strom, Wasser und Material für diesen Grow</T>
          </span>
        </div>
        <ul className="rows">
          <li className="rowitem">
            <div className="row">
              <span>Strom</span>
              <span className="spacer" />
              <span className="small muted">
                {summary.electricity_kwh.toFixed(2)} kWh · berechnet
              </span>
              <strong>
                {summary.electricity_cost === null
                  ? "kein Preis gesetzt"
                  : money(summary.electricity_cost, summary.currency)}
              </strong>
            </div>
          </li>
          {summary.electricity_devices.length > 0 && (
            <ElectricityDevices
              devices={summary.electricity_devices}
              currency={summary.currency}
            />
          )}
          {grow && <ElectricityPriceRow grow={grow} onDone={onPriceSaved} />}
          {summary.grow_categories.map((row) => (
            <CategoryRow key={row.category} row={row} currency={summary.currency} />
          ))}
        </ul>
      </section>

      <section className="card">
        <h2>Anlage</h2>
        <div className="reading">
          <span className="name">Anschaffungskosten</span>
          <span className="figure">
            {money(summary.installation_total, summary.currency)}
          </span>
          <span className="target">
            <T>Geräte und Ausstattung, die du für mehrere Grows nutzt</T>
          </span>
        </div>
        {summary.installation_categories.length === 0 ? (
          <p className="empty">
            <T>Noch keine Kosten erfasst.</T>
          </p>
        ) : (
          <ul className="rows">
            {summary.installation_categories.map((row) => (
              <CategoryRow key={row.category} row={row} currency={summary.currency} />
            ))}
          </ul>
        )}
        <p className="small muted" style={{ marginTop: 8 }}>
          {summary.note}
        </p>
      </section>
    </div>
  );
}

/**
 * Der Strompreis, der die Berechnung in der Zeile darüber treibt (§39). Ohne
 * ihn bleibt "Strom" für immer "kein Preis gesetzt" — dafür gab es bisher kein
 * Feld irgendwo in der Oberfläche, nur die API.
 */
function ElectricityPriceRow({ grow, onDone }: { grow: Grow; onDone: () => void }) {
  const klappe = useKlappe();
  const [price, setPrice] = useState(
    grow.electricity_price_per_kwh !== null ? String(grow.electricity_price_per_kwh) : "",
  );

  const save = useSubmit(
    () =>
      api.updateGrow(grow.id, {
        electricity_price_per_kwh:
          price.trim() === "" ? null : Number(price.replace(",", ".")),
      }),
    () => {
      klappe.schliessen();
      onDone();
    },
    klappe,
  );

  return (
    <li className="rowitem">
      <div className="row">
        <span>Strompreis</span>
        <span className="spacer" />
        <strong>
          {grow.electricity_price_per_kwh === null
            ? "kein Preis gesetzt"
            : `${grow.electricity_price_per_kwh.toFixed(2)} EUR/kWh`}
        </strong>
        <BearbeitenKnopf klappe={klappe} />
      </div>
      {klappe.offen && (
        <div style={{ marginTop: 12 }}>
          <FormStatus error={save.error} done={save.done} />
          <div className="form-grid">
            <Field
              label="Preis je kWh"
              hint="Leer lassen, um den Preis wieder zu entfernen."
            >
              <TextInput value={price} onChange={setPrice} placeholder="0.33" />
            </Field>
          </div>
          <EditAktionen
            save={save}
            abbrechen={() => {
              setPrice(
                grow.electricity_price_per_kwh !== null
                  ? String(grow.electricity_price_per_kwh)
                  : "",
              );
              klappe.schliessen();
            }}
          />
        </div>
      )}
    </li>
  );
}

/**
 * Aufstellung je Gerät (Steckdose): welche Dose welche Stromkosten verursacht —
 * Benutzerauftrag 2026-09-17. Die kWh je Gerät kommen aus `analytics/energy.py`
 * (WP-029a), das hier nur neu darstellt statt neu zu rechnen: `sum(device.kwh)` ist
 * exakt `summary.electricity_kwh` in der Zeile darüber.
 *
 * Als `<details>` und nicht dauerhaft offen: bei vielen Geräten wäre die Liste länger
 * als der Rest der Karte, und die Kernzahl ist die Summe, nicht die Aufstellung.
 */
function ElectricityDevices({
  devices,
  currency,
}: {
  devices: DeviceCost[];
  currency: string;
}) {
  return (
    <li className="rowitem">
      <details>
        <summary className="small muted">
          <T>Je Gerät</T> ({devices.length})
        </summary>
        <ul className="rows" style={{ marginTop: 8 }}>
          {devices.map((device) => (
            <li key={device.device_id} className="rowitem">
              <div className="row">
                <span>{device.name}</span>
                <span className="spacer" />
                <span className="small muted">{device.kwh.toFixed(2)} kWh</span>
                <strong>
                  {device.cost === null
                    ? "kein Preis gesetzt"
                    : money(device.cost, currency)}
                </strong>
              </div>
            </li>
          ))}
        </ul>
      </details>
    </li>
  );
}

function CategoryRow({ row, currency }: { row: CategoryTotal; currency: string }) {
  return (
    <li className="rowitem">
      <div className="row">
        <span>{LABELS[row.category] ?? row.category}</span>
        <span className="spacer" />
        <span className="small muted">
          {row.entries} {row.entries === 1 ? "Posten" : "Posten"}
          {row.quantity !== null && ` · ${row.quantity} ${row.unit}`}
        </span>
        <strong>{money(row.amount, currency)}</strong>
      </div>
    </li>
  );
}

/**
 * Einen Posten erfassen.
 *
 * **Hardware landet standardmässig bei der Anlage** (ADR-0011). Das Feld dafür steht
 * sichtbar da und schaltet sich bei Hardware von selbst um — wer es anders will, kann,
 * aber der Standard ist die Entscheidung.
 */
function NewCost({ growId, onDone }: { growId: string; onDone: () => void }) {
  const [category, setCategory] = useState<CostCategory>("consumable");
  const [label, setLabel] = useState("");
  const [amount, setAmount] = useState("");
  const [quantity, setQuantity] = useState("");
  const [unit, setUnit] = useState("");
  const [day, setDay] = useState("");
  const [toInstallation, setToInstallation] = useState(false);

  /**
   * Bei Hardware wird der Posten der Anlage zugeordnet, sonst dem Grow — solange niemand
   * es von Hand umgestellt hat. Abgeleitet und nicht per Effekt gesetzt: ein `setState`
   * im Effektkörper erzeugt eine zweite Renderrunde mit dem alten Wert.
   */
  const [manual, setManual] = useState(false);
  const installation = manual ? toInstallation : category === "hardware";

  const { submit, busy, error, done } = useSubmit(
    () =>
      api.createCost({
        category,
        label: label.trim(),
        amount: Number(amount.replace(",", ".")),
        grow_id: installation ? null : growId,
        quantity: quantity ? Number(quantity.replace(",", ".")) : null,
        unit: unit.trim() || null,
        occurred_on: day || null,
      }),
    () => {
      setLabel("");
      setAmount("");
      setQuantity("");
      setUnit("");
      onDone();
    },
  );

  return (
    <Karte titel="Kosten erfassen">
      <FormStatus error={error} done={done} />
      <div className="form-grid">
        <Field label="Art">
          <Select
            value={category}
            onChange={(value) => setCategory(value as CostCategory)}
            options={CATEGORIES}
          />
        </Field>
        <Field
          label="Gehört zu"
          hint="Ordne Geräte und Ausstattung der Anlage zu, wenn du sie für mehrere Grows nutzt."
        >
          <Select
            value={installation ? "installation" : "grow"}
            onChange={(value) => {
              setManual(true);
              setToInstallation(value === "installation");
            }}
            options={[
              { value: "grow", label: "diesem Grow" },
              { value: "installation", label: "der Anlage" },
            ]}
          />
        </Field>
        <Field label="Bezeichnung">
          <TextInput value={label} onChange={setLabel} placeholder="Erde 50 l" />
        </Field>
        <Field label="Betrag">
          <TextInput value={amount} onChange={setAmount} placeholder="18.90" />
        </Field>
        <Field
          label="Menge"
          hint="Optional, zum Beispiel die verbrauchte Wassermenge in Litern."
        >
          <TextInput value={quantity} onChange={setQuantity} placeholder="50" />
        </Field>
        <Field label="Einheit">
          <TextInput value={unit} onChange={setUnit} placeholder="l" />
        </Field>
        <Field label="Datum" hint="Ohne Angabe wird das heutige Datum verwendet.">
          <TextInput value={day} onChange={setDay} placeholder="2026-08-27" />
        </Field>
      </div>
      <div className="actions">
        <button disabled={busy || !label.trim() || !amount} onClick={() => void submit()}>
          Erfassen
        </button>
        <span className="small muted">
          <T>
            Stromkosten werden automatisch berechnet. Du brauchst sie hier nicht
            einzutragen.
          </T>
        </span>
      </div>
    </Karte>
  );
}

function CostList({
  title,
  entries,
  currency,
  empty,
  onDone,
}: {
  title: string;
  entries: CostEntry[] | null;
  currency: string;
  empty: string;
  onDone: () => void;
}) {
  if (!entries) return null;

  return (
    <section className="card">
      <h2>{title}</h2>
      {entries.length === 0 ? (
        <p className="empty">{empty}</p>
      ) : (
        <ul className="rows">
          {entries.map((entry) => (
            <CostRow key={entry.id} entry={entry} currency={currency} onDone={onDone} />
          ))}
        </ul>
      )}
    </section>
  );
}

function CostRow({
  entry,
  currency,
  onDone,
}: {
  entry: CostEntry;
  currency: string;
  onDone: () => void;
}) {
  const klappe = useKlappe();
  const [amount, setAmount] = useState(String(entry.amount));
  const [label, setLabel] = useState(entry.label);

  const save = useSubmit(
    () =>
      api.updateCost(entry.id, {
        label,
        amount: Number(amount.replace(",", ".")),
      }),
    () => {
      klappe.schliessen();
      onDone();
    },
    klappe,
  );

  return (
    <li className="rowitem">
      <div className="row">
        <strong>{entry.label}</strong>
        <span className="small muted">
          {LABELS[entry.category] ?? entry.category} · {entry.occurred_on}
          {entry.quantity !== null && ` · ${entry.quantity} ${entry.unit ?? ""}`}
        </span>
        <span className="spacer" />
        <strong>{money(entry.amount, currency)}</strong>
        <BearbeitenKnopf klappe={klappe} />
      </div>

      {klappe.offen && (
        <div style={{ marginTop: 12 }}>
          <FormStatus error={save.error} done={save.done} />
          <div className="form-grid">
            <Field label="Bezeichnung">
              <TextInput value={label} onChange={setLabel} />
            </Field>
            <Field label="Betrag">
              <TextInput value={amount} onChange={setAmount} />
            </Field>
          </div>
          <EditAktionen
            save={save}
            abbrechen={() => {
              setAmount(String(entry.amount));
              setLabel(entry.label);
              klappe.schliessen();
            }}
            weitere={
              <DeleteButton
                label="Entfernen"
                remove={() => api.deleteCost(entry.id)}
                onDone={onDone}
              />
            }
          />
        </div>
      )}
    </li>
  );
}
