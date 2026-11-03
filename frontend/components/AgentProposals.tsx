"use client";

import { useState } from "react";

import { api, type AgentProposal } from "@/lib/api";
import { usePolling } from "@/lib/hooks";
import { FormStatus, Karte } from "@/components/Form";
import { T } from "@/lib/i18n";

function zeilen(werte: Record<string, unknown> | null): string[] {
  if (!werte) return [];
  return Object.entries(werte).map(([name, wert]) => `${name}: ${JSON.stringify(wert)}`);
}

function Vorschlag({
  vorschlag,
  darfEntscheiden,
  onDone,
}: {
  vorschlag: AgentProposal;
  darfEntscheiden: boolean;
  onDone: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [fehler, setFehler] = useState<string | null>(null);

  const entscheide = (entscheidung: "approve" | "reject") => {
    setBusy(true);
    setFehler(null);
    void api
      .decideProposal(vorschlag.id, entscheidung)
      .then(onDone)
      .catch((problem: unknown) =>
        setFehler(problem instanceof Error ? problem.message : String(problem)),
      )
      .finally(() => setBusy(false));
  };

  return (
    <div className="device-overview-row" style={{ marginBottom: 12 }}>
      <p>
        <strong>{vorschlag.grow_name ?? vorschlag.grow_id}</strong> ·{" "}
        {vorschlag.kind === "autonomy_level" ? (
          <T>Autonomie-Level</T>
        ) : (
          <T>Sicherheitsgrenzen</T>
        )}
      </p>
      <p className="small muted">
        <T>Vorschlag von</T> {vorschlag.proposed_by} — {vorschlag.reason}
      </p>
      <div className="row small" style={{ alignItems: "flex-start", gap: 24 }}>
        <div>
          <span className="muted">
            <T>heute</T>
          </span>
          {zeilen(vorschlag.current).map((zeile) => (
            <div key={zeile}>
              <code>{zeile}</code>
            </div>
          ))}
        </div>
        <div>
          <span className="muted">
            <T>vorgeschlagen</T>
          </span>
          {zeilen(vorschlag.payload).map((zeile) => (
            <div key={zeile}>
              <code>{zeile}</code>
            </div>
          ))}
        </div>
      </div>
      {fehler && <p className="notice error">{fehler}</p>}
      <div className="actions">
        <button
          className="primary"
          disabled={busy || !darfEntscheiden}
          onClick={() => entscheide("approve")}
        >
          <T>Freigeben</T>
        </button>
        <button
          className="ghost"
          disabled={busy || !darfEntscheiden}
          onClick={() => entscheide("reject")}
        >
          <T>Ablehnen</T>
        </button>
      </div>
      {!darfEntscheiden && (
        <p className="small muted">
          <T>Für die Entscheidung braucht es die Rolle admin.</T>
        </p>
      )}
    </div>
  );
}

/**
 * Vorschläge, die ein Agent über MCP gemacht hat (ADR-0038).
 *
 * Ein Vorschlag **wirkt nichts**. Erst „Freigeben" schreibt Sicherheitsgrenzen oder Autonomie-Level —
 * über denselben Weg wie die manuelle Änderung. Entscheiden darf nur `admin`; das Backend prüft es,
 * die Knöpfe sind hier nur deshalb ausgegraut, damit niemand in ein absehbares 403 läuft.
 */
export function AgentProposals() {
  const [reloadKey, setReloadKey] = useState(0);
  const { data: status } = usePolling(() => api.authStatus(), 60_000);
  const { data: vorschlaege } = usePolling(
    () => api.agentProposals("pending"),
    30_000,
    String(reloadKey),
  );
  const darf = status?.role === "admin" || status?.role === "owner";

  return (
    <Karte titel="Vorschläge von Agenten">
      <p className="small muted">
        <T>
          Ein Agent darf Sicherheitsgrenzen und Autonomie-Level nicht ändern, aber
          vorschlagen. Ein Vorschlag wirkt erst, wenn du ihn freigibst.
        </T>
      </p>
      <FormStatus error={null} done={null} />
      {(vorschlaege ?? []).length === 0 && (
        <p className="small muted">
          <T>Keine offenen Vorschläge.</T>
        </p>
      )}
      {(vorschlaege ?? []).map((vorschlag) => (
        <Vorschlag
          key={vorschlag.id}
          vorschlag={vorschlag}
          darfEntscheiden={darf}
          onDone={() => setReloadKey((wert) => wert + 1)}
        />
      ))}
    </Karte>
  );
}
