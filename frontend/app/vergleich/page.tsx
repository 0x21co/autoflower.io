"use client";

import { useState } from "react";
import { api, type CompareRow, type Comparison } from "@/lib/api";
import { Checkbox, FormStatus } from "@/components/Form";
import { usePolling } from "@/lib/hooks";
import { T } from "@/lib/i18n";

/**
 * Grow-Vergleich (Spec §42).
 *
 * **Es gibt keinen Sieger, und das ist Absicht.** Zwei Grows unterscheiden sich in Dauer,
 * Genetik, Jahreszeit und Aufmerksamkeit; aus einem Unterschied folgt keine Ursache. Die
 * Seite zeigt darum die Einschränkungen des Servers im Wortlaut und markiert keine Spalte
 * als besser. Die Frage aus §42 („welche Änderung hat etwas gebracht?") beantwortet das
 * Experiment-Framework (§43).
 *
 * Was sie tut: **je Tag neben absolut** stellen. Ein Grow, der 60 Tage lief, verbraucht
 * weniger als einer mit 104 Tagen, ohne sparsamer zu sein — und genau diese Verwechslung
 * macht einen Vergleich gefährlich.
 */
export default function ComparePage() {
  const { data: grows } = usePolling(() => api.grows(), 60_000);
  const [selected, setSelected] = useState<string[]>([]);

  const ids = selected.join(",");
  const { data, error } = usePolling(
    () => (selected.length >= 2 ? api.compareGrows(selected) : Promise.resolve(null)),
    60_000,
    ids,
  );

  const toggle = (growId: string) =>
    setSelected((current) =>
      current.includes(growId)
        ? current.filter((item) => item !== growId)
        : [...current, growId],
    );

  return (
    <>
      <div className="growhead">
        <span>
          <T>Vergleich</T>
        </span>
      </div>

      {/* `wide`, weil der Inhalt die Breite traegt (WP-076). Der gemeinsame
          Abstand des Containers ersetzt handgesetzte Kartenabstaende. */}
      <div className="page-col wide">
        <section className="card">
          <h2>
            <T>Grows wählen</T>
          </h2>
          {!grows ? (
            <p className="empty">
              <T>Wird geladen …</T>
            </p>
          ) : (
            <div className="rows">
              {grows.map((grow) => (
                <Checkbox
                  key={grow.id}
                  label={`#${grow.number} ${grow.name} · ${grow.status}`}
                  checked={selected.includes(grow.id)}
                  onChange={() => toggle(grow.id)}
                />
              ))}
            </div>
          )}
          {selected.length < 2 && (
            <p className="small muted">
              <T>Wähle mindestens zwei Grows für den Vergleich aus.</T>
            </p>
          )}
        </section>

        <FormStatus error={error} done={null} />
        {data && <Table comparison={data} />}
      </div>
    </>
  );
}

function Table({ comparison }: { comparison: Comparison }) {
  return (
    <>
      <section className="card">
        <h2>
          <T>Kennzahlen</T>
        </h2>
        <div style={{ overflowX: "auto" }}>
          <table>
            <thead>
              <tr>
                <th style={{ textAlign: "left" }}>
                  <T>Kennzahl</T>
                </th>
                {comparison.columns.map((column) => (
                  <th key={column} className="num">
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {comparison.rows.map((row) => (
                <Row key={row.metric} row={row} />
              ))}
            </tbody>
          </table>
        </div>
        <p className="small muted" style={{ marginTop: 8 }}>
          <T>
            Bei unterschiedlich langen Grows helfen die Werte „je Tag“ beim Vergleich. Neben
            jeder Kennzahl steht, ob höhere oder niedrigere Werte günstiger sind. Eine
            Gesamtbewertung der Grows wird nicht vorgenommen.
          </T>
        </p>
      </section>

      <section className="card">
        <h2>
          <T>Was den Vergleich einschränkt</T>
        </h2>
        <ul className="small" style={{ paddingLeft: 18, margin: 0 }}>
          {comparison.caveats.map((caveat) => (
            <li key={caveat} style={{ marginBottom: 6 }}>
              {caveat}
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}

function Row({ row }: { row: CompareRow }) {
  return (
    <tr>
      <td>
        {row.metric}
        {row.unit && <span className="unit"> {row.unit}</span>}
        <span className="small muted"> · {row.direction}</span>
      </td>
      {row.values.map((value, index) => (
        <td key={index} className="num">
          {value === null ? (
            <span className="muted">
              <T>nicht erfasst</T>
            </span>
          ) : (
            format(value)
          )}
        </td>
      ))}
    </tr>
  );
}

/** Ganze Zahlen ohne Nachkomma, alles andere mit zwei — eine Zählung ist keine Messung. */
function format(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(2);
}
