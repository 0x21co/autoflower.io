"use client";

import { useState } from "react";

import { api } from "@/lib/api";
import { usePolling } from "@/lib/hooks";
import { Field, FormStatus, Karte, Select, TextInput, useSubmit } from "@/components/Form";
import { T } from "@/lib/i18n";

const SCOPES = [
  { value: "read", label: "nur lesen" },
  { value: "write", label: "lesen und schreiben" },
];

const LAUFZEITEN = [
  { value: "30", label: "30 Tage" },
  { value: "90", label: "90 Tage" },
  { value: "365", label: "365 Tage" },
];

function tag(iso: string | null): string {
  return iso ? new Date(iso).toLocaleDateString() : "";
}

/**
 * Zugang für KI-Agenten über MCP (ADR-0037).
 *
 * Der Token erbt die Rolle des Angemeldeten und kann sie nie übersteigen. **Der Klartext wird
 * nur einmal gezeigt** — das Backend speichert nur den Hash, also gibt es keinen Weg, ihn
 * später nachzulesen. Darum bleibt er stehen, bis der Benutzer ihn weggeklickt hat.
 */
export function AgentTokens() {
  const [reloadKey, setReloadKey] = useState(0);
  const { data: tokens } = usePolling(() => api.apiTokens(), 0, String(reloadKey));
  const [name, setName] = useState("");
  const [scope, setScope] = useState("read");
  const [tage, setTage] = useState("90");
  const [neu, setNeu] = useState<string | null>(null);
  const { submit, busy, error, done } = useSubmit(
    () => api.createApiToken({ name, scope, expires_in_days: Number(tage) }),
    (created) => {
      setNeu(created.token);
      setName("");
      setReloadKey((wert) => wert + 1);
    },
    // Der Token soll sichtbar bleiben, nicht mit der Karte zuklappen.
    null,
  );

  const endpunkt = typeof window === "undefined" ? "" : `${window.location.origin}/mcp`;

  return (
    <Karte titel="Agenten-Zugang (MCP)">
      <p className="small muted">
        <T>
          Mit einem Token kann ein KI-Agent (MCP) diese Anlage lesen und, wenn du es
          erlaubst, ändern — mit deinen Rechten. Sicherheitsgrenzen, Autonomie-Level,
          Benutzer, Wiederherstellung und Firmware kann ein Agent nie ändern. Jede Änderung
          steht mit Begründung im Protokoll.
        </T>
      </p>
      <p className="small">
        <T>Endpunkt dieser Anlage:</T> <code>{endpunkt}</code>
      </p>

      <FormStatus error={error} done={neu ? null : done} />
      {neu && (
        <div className="notice ok">
          <p>
            <T>
              Dein neuer Token — er wird nur jetzt angezeigt. Kopiere ihn jetzt; wer ihn
              verliert, legt einen neuen an.
            </T>
          </p>
          <p>
            <code style={{ wordBreak: "break-all" }}>{neu}</code>
          </p>
          <div className="actions">
            <button
              className="ghost"
              onClick={() => void navigator.clipboard?.writeText(neu)}
            >
              <T>Kopieren</T>
            </button>
            <button className="ghost" onClick={() => setNeu(null)}>
              <T>Fertig</T>
            </button>
          </div>
        </div>
      )}

      {(tokens ?? []).length === 0 && (
        <p className="small muted">
          <T>Noch keine Tokens.</T>
        </p>
      )}
      {(tokens ?? []).map((token) => (
        <div className="row" key={token.id} style={{ marginBottom: 6 }}>
          <span className="name" style={{ minWidth: 160 }}>
            {token.name}
            <span className="small muted"> {token.token_prefix}…</span>
          </span>
          <span className="small muted">
            {token.scope === "write" ? <T>lesen und schreiben</T> : <T>nur lesen</T>}
            {" · "}
            <T>läuft ab</T> {tag(token.expires_at)}
            {" · "}
            <T>zuletzt benutzt</T>{" "}
            {token.last_used_at ? tag(token.last_used_at) : <T>noch nie</T>}
            {token.revoked_at && (
              <>
                {" · "}
                <T>widerrufen am</T> {tag(token.revoked_at)}
              </>
            )}
          </span>
          <span className="spacer" />
          {!token.revoked_at && (
            <button
              className="ghost"
              onClick={() => {
                void api
                  .revokeApiToken(token.id)
                  .then(() => setReloadKey((wert) => wert + 1));
              }}
            >
              <T>widerrufen</T>
            </button>
          )}
        </div>
      ))}

      <div className="row" style={{ marginTop: 12 }}>
        <Field label="Name">
          <TextInput
            value={name}
            onChange={setName}
            placeholder="Name (z. B. Claude Desktop Laptop)"
          />
        </Field>
        <Select value={scope} onChange={setScope} options={SCOPES} />
        <Select value={tage} onChange={setTage} options={LAUFZEITEN} />
        <button className="primary" disabled={busy || !name} onClick={() => void submit()}>
          <T>Token anlegen</T>
        </button>
      </div>
    </Karte>
  );
}
