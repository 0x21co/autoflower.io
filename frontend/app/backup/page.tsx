"use client";

import { useState } from "react";
import {
  Checkbox,
  Field,
  FormStatus,
  Karte,
  Select,
  TextInput,
  useSubmit,
} from "@/components/Form";
import { Tabs, useBereichMitUrl, type BereichDef } from "@/components/Tabs";
import { ApiError, api, type BackupOverview, type RestoreCandidate } from "@/lib/api";
import { ausCron, groesse, WOCHENTAGE, zuCron, type Zeitplan } from "@/lib/backup-plan";
import { dateTime } from "@/lib/format";
import { usePolling } from "@/lib/hooks";
import { T, useSprache } from "@/lib/i18n";

/**
 * Backup: Zeitplan, USB-Stick und Wiederherstellung (WP-463).
 *
 * Aufbau wie `ai-modus`: Kopfzeile, Reiter, darunter Karten. Der USB-Reiter erscheint nur,
 * wenn der Host-Dienst antwortet — also nur auf dem lokalen Gerät (`usb.available`).
 */

type Bereich = "zeitplan" | "backups" | "usb" | "restore";

export default function BackupPage() {
  const overview = usePolling(() => api.backup(), 5000);
  const data = overview.data;
  const usbDa = data?.usb.available ?? false;

  const bereiche: readonly BereichDef<Bereich>[] = [
    { key: "zeitplan", label: "Zeitplan" },
    { key: "backups", label: "Backups", badge: data?.generations.length ?? null },
    ...(usbDa ? [{ key: "usb" as const, label: "USB-Stick" }] : []),
    { key: "restore", label: "Wiederherstellen" },
  ];
  const [gewaehlt, merke] = useBereichMitUrl<Bereich>(
    "backup-bereich",
    "zeitplan",
    bereiche.map((eintrag) => eintrag.key),
  );
  const bereich = bereiche.some((eintrag) => eintrag.key === gewaehlt)
    ? gewaehlt
    : "zeitplan";

  return (
    <>
      <div className="growhead">
        <span className="number">
          <T>Backup</T>
        </span>
      </div>
      <p className="small muted" style={{ marginTop: -8 }}>
        <T>
          AutoFlower sichert sich selbst — nach deinem Zeitplan, auf die interne Platte oder
          auf einen USB-Stick. Auf einer neuen Anlage spielst du ein Backup ein, und alles
          ist wieder da.
        </T>
      </p>

      {overview.error && (
        <p className="notice error">
          <T>Backup-Stand konnte nicht geladen werden:</T> {overview.error}
        </p>
      )}

      <Tabs
        bereiche={bereiche}
        aktiv={bereich}
        onWaehle={merke}
        label="Bereiche des Backups"
      />

      <div className="page-col">
        {data === null ? (
          <p className="empty">
            <T>Wird geladen …</T>
          </p>
        ) : (
          <>
            {bereich === "zeitplan" && (
              <ZeitplanBereich data={data} onSaved={overview.refresh} />
            )}
            {bereich === "backups" && (
              <BackupsBereich data={data} onChanged={overview.refresh} />
            )}
            {bereich === "usb" && <UsbBereich data={data} onChanged={overview.refresh} />}
            {bereich === "restore" && <RestoreBereich />}
          </>
        )}
      </div>
    </>
  );
}

// ── Zeitplan ────────────────────────────────────────────────────────────────────

function ZeitplanBereich({ data, onSaved }: { data: BackupOverview; onSaved: () => void }) {
  const { t } = useSprache();
  const plan = data.plan;
  const [aktiv, setAktiv] = useState(plan.enabled);
  const [zeit, setZeit] = useState<Zeitplan>(ausCron(plan.cron));
  const [keep, setKeep] = useState(String(plan.keep));
  const [ziel, setZiel] = useState<"internal" | "usb">(plan.target);
  const [bilder, setBilder] = useState(plan.media);
  const [alarm, setAlarm] = useState(plan.notify);

  const speichern = useSubmit(
    () =>
      api.saveBackupPlan({
        enabled: aktiv,
        cron: zuCron(zeit),
        keep: Number(keep),
        target: ziel,
        media: bilder,
        notify: alarm,
      }),
    onSaved,
  );

  return (
    <>
      <Karte titel="Zeitplan und Ziel" startOffen>
        <Checkbox checked={aktiv} onChange={setAktiv} label="Automatisch sichern" />
        <Field label="Wie oft">
          <Select
            value={zeit.vorlage}
            onChange={(vorlage) =>
              setZeit({ ...zeit, vorlage: vorlage as Zeitplan["vorlage"] })
            }
            options={[
              { value: "daily", label: "Täglich" },
              { value: "weekly", label: "Wöchentlich" },
              { value: "hours", label: "Alle paar Stunden" },
              { value: "custom", label: "Eigener Zeitplan (Cron)" },
            ]}
          />
        </Field>
        {(zeit.vorlage === "daily" || zeit.vorlage === "weekly") && (
          <Field label="Uhrzeit" hint={`Ortszeit der Anlage (${data.timezone}).`}>
            <TextInput
              type="time"
              value={zeit.uhrzeit}
              onChange={(uhrzeit) => setZeit({ ...zeit, uhrzeit })}
            />
          </Field>
        )}
        {zeit.vorlage === "weekly" && (
          <Field label="Wochentag">
            <Select
              value={String(zeit.wochentag)}
              onChange={(tag) => setZeit({ ...zeit, wochentag: Number(tag) })}
              options={WOCHENTAGE.map((name, index) => ({
                value: String(index),
                label: name,
              }))}
            />
          </Field>
        )}
        {zeit.vorlage === "hours" && (
          <Field label="Alle wie viele Stunden">
            <Select
              value={String(zeit.stunden)}
              onChange={(stunden) => setZeit({ ...zeit, stunden: Number(stunden) })}
              options={[1, 2, 3, 4, 6, 8, 12].map((stunden) => ({
                value: String(stunden),
                label: `${stunden} h`,
              }))}
            />
          </Field>
        )}
        {zeit.vorlage === "custom" && (
          <Field
            label="Zeitplan (Cron)"
            hint="Fünf Felder: Minute Stunde Tag Monat Wochentag — z. B. „30 2 * * 1-5“ = werktags 02:30."
          >
            <TextInput value={zeit.cron} onChange={(cron) => setZeit({ ...zeit, cron })} />
          </Field>
        )}
        <p className="small muted">
          <T>Zeitplan als Cron-Ausdruck:</T> <code>{zuCron(zeit)}</code>
        </p>

        <Field label="Wohin">
          <Select
            value={ziel}
            onChange={(wert) => setZiel(wert as "internal" | "usb")}
            options={[
              { value: "internal", label: "Interne Platte dieser Anlage" },
              ...(data.usb.available ? [{ value: "usb", label: "USB-Stick" }] : []),
            ]}
          />
        </Field>
        <Field
          label="Wie viele Backups behalten"
          hint="Ältere werden automatisch gelöscht."
        >
          <TextInput type="number" value={keep} onChange={setKeep} />
        </Field>
        <Checkbox
          checked={bilder}
          onChange={setBilder}
          label="Fotos mitsichern (macht das Backup deutlich größer)"
        />
        {bilder && ziel === "usb" && (
          <p className="notice">
            <T>
              Ein FAT32-Stick nimmt keine Datei über 4 GB auf. Mit vielen Fotos kann ein
              verschlüsseltes Backup daran scheitern.
            </T>
          </p>
        )}

        <Checkbox
          checked={alarm}
          onChange={setAlarm}
          label="Alarmieren, wenn ein Backup fehlschlägt"
        />
        <p className="small muted">
          <T>
            Der Alarm geht über dieselben Kanäle wie die übrigen Meldungen der Anlage (Mehr
            → Benachrichtigungen).
          </T>
        </p>

        <div className="actions">
          <button
            type="button"
            className="primary"
            disabled={speichern.busy}
            onClick={() => void speichern.submit()}
          >
            {speichern.busy ? "…" : t("Speichern")}
          </button>
        </div>
        <FormStatus error={speichern.error} done={speichern.done} />
      </Karte>

      <p className="small muted">
        {data.next_run ? (
          <>
            <T>Nächstes Backup:</T> {dateTime(data.next_run)}
          </>
        ) : (
          <T>Es gilt der Abstand aus der Konfiguration (kein Cron-Zeitplan gesetzt).</T>
        )}
      </p>
    </>
  );
}

// ── Backups ─────────────────────────────────────────────────────────────────────

function BackupsBereich({
  data,
  onChanged,
}: {
  data: BackupOverview;
  onChanged: () => void;
}) {
  const { t } = useSprache();
  const jetzt = useSubmit(
    async () => {
      const ergebnis = await api.runBackup();
      if (!ergebnis.ok) throw new Error(ergebnis.error ?? "Backup fehlgeschlagen.");
      return ergebnis;
    },
    onChanged,
    // Das Ergebnis („Backup erstellt.") will man sehen, nicht wegklicken — wie ein Probebild.
    null,
  );

  return (
    <>
      <Karte titel="Stand" startOffen>
        <p className="small">
          <T>Ziel:</T> <code>{data.directory ?? "—"}</code> · {t(data.encryption)}
        </p>
        {data.target_problem && <p className="notice error">{data.target_problem}</p>}
        {data.outcome?.error && (
          <p className="notice error">
            {data.outcome.error ===
            "Die Sicherung konnte wegen eines internen Fehlers nicht erstellt werden. Bitte erneut versuchen; Details stehen im Serverprotokoll." ? (
              <T>
                Die Sicherung konnte wegen eines internen Fehlers nicht erstellt werden.
                Bitte erneut versuchen; Details stehen im Serverprotokoll.
              </T>
            ) : (
              data.outcome.error
            )}
          </p>
        )}
        <div className="actions">
          <button
            type="button"
            className="primary"
            disabled={jetzt.busy || data.directory === null}
            onClick={() => void jetzt.submit()}
          >
            {jetzt.busy ? "…" : t("Jetzt sichern")}
          </button>
        </div>
        <FormStatus error={jetzt.error} done={jetzt.done ? "Backup erstellt." : null} />
      </Karte>

      <Karte titel="Vorhandene Backups" startOffen>
        {data.generations.length === 0 ? (
          <p className="empty">
            <T>Noch kein Backup am Ziel.</T>
          </p>
        ) : (
          <ul className="device-overview-list">
            {data.generations.map((eintrag) => (
              <li key={eintrag.name} className="row small">
                <strong>
                  {eintrag.created_at ? dateTime(eintrag.created_at) : eintrag.name}
                </strong>
                <span className="muted">
                  {groesse(eintrag.size_bytes)} ·{" "}
                  {eintrag.encrypted ? t("verschlüsselt") : t("unverschlüsselt")}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Karte>
    </>
  );
}

// ── USB-Stick ───────────────────────────────────────────────────────────────────

function UsbBereich({ data, onChanged }: { data: BackupOverview; onChanged: () => void }) {
  const usb = data.usb;
  const [meldung, setMeldung] = useState<{ ok: boolean; text: string } | null>(null);
  const [formatieren, setFormatieren] = useState<string | null>(null);
  const [bestaetigung, setBestaetigung] = useState("");
  const [beschaeftigt, setBeschaeftigt] = useState(false);
  const { t } = useSprache();
  const [kameraZiel, setKameraZiel] = useState<"internal" | "usb">(data.media_target);
  const kameraSpeichern = useSubmit(() => api.setMediaTarget(kameraZiel), onChanged);

  async function ausfuehren(
    aktion: "format" | "mount" | "unmount",
    geraet: string,
    bestaetigt?: string,
  ) {
    setBeschaeftigt(true);
    setMeldung(null);
    try {
      const { request_id } = await api.usbAction(aktion, geraet, bestaetigt);
      // Der Host-Dienst arbeitet ab; Formatieren dauert bis zu einer Minute.
      for (let versuch = 0; versuch < 120; versuch++) {
        await new Promise((fertig) => setTimeout(fertig, 1500));
        const stand = await api.usbResult(request_id);
        if (stand.done) {
          setMeldung({ ok: Boolean(stand.ok), text: stand.message ?? "" });
          break;
        }
      }
    } catch (fehler) {
      setMeldung({
        ok: false,
        text: fehler instanceof ApiError ? fehler.detail : String(fehler),
      });
    } finally {
      setBeschaeftigt(false);
      setFormatieren(null);
      setBestaetigung("");
      onChanged();
    }
  }

  return (
    <>
      {usb.missing_tools.length > 0 && (
        <p className="notice error">
          <T>Auf dem Gerät fehlen Werkzeuge:</T> {usb.missing_tools.join(", ")} —{" "}
          <code>sudo apt install dosfstools</code>
        </p>
      )}
      {meldung && (
        <p className={meldung.ok ? "notice ok" : "notice error"}>{meldung.text}</p>
      )}

      <Karte titel="Kamerabilder" startOffen>
        <p className="small muted">
          <T>
            Derselbe Stick kann auch Kamerabilder aufnehmen — eine Verwaltung für beides,
            hier auf dieser Seite. Steckt kein Stick, scheitert eine Aufnahme mit einem
            Grund statt sie woanders abzulegen.
          </T>
        </p>
        <Field label="Speicherort">
          <Select
            value={kameraZiel}
            onChange={(wert) => setKameraZiel(wert as "internal" | "usb")}
            options={[
              { value: "internal", label: "Interne Platte dieser Anlage" },
              { value: "usb", label: "USB-Stick" },
            ]}
          />
        </Field>
        <div className="actions">
          <button
            type="button"
            className="primary"
            disabled={kameraSpeichern.busy || kameraZiel === data.media_target}
            onClick={() => void kameraSpeichern.submit()}
          >
            {kameraSpeichern.busy ? "…" : t("Speichern")}
          </button>
        </div>
        <FormStatus error={kameraSpeichern.error} done={kameraSpeichern.done} />
      </Karte>

      <Karte titel="Angeschlossene USB-Datenträger" startOffen>
        {usb.devices.length === 0 ? (
          <p className="empty">
            <T>Kein USB-Stick erkannt. Stecke einen am Gerät ein.</T>
          </p>
        ) : (
          <ul className="device-overview-list">
            {usb.devices.map((geraet) => (
              <li key={geraet.path} className="stack small">
                <div className="row">
                  <strong>{geraet.model || geraet.path}</strong>
                  <span className="muted">
                    {geraet.path} · {groesse(geraet.size_bytes)}
                  </span>
                </div>
                <p className="small">
                  {geraet.prepared
                    ? geraet.mounted
                      ? `${t("Eingerichtet und bereit")}${
                          geraet.free_bytes !== null
                            ? ` · ${groesse(geraet.free_bytes)} ${t("frei")}`
                            : ""
                        }`
                      : t("Eingerichtet, aber nicht eingehängt")
                    : t("Noch nicht für AutoFlower eingerichtet")}
                </p>
                {!geraet.formattable && geraet.reason && (
                  <p className="notice error">{geraet.reason}</p>
                )}
                <div className="actions">
                  {geraet.mounted && (
                    <button
                      type="button"
                      className="ghost"
                      disabled={beschaeftigt}
                      onClick={() => void ausfuehren("unmount", geraet.path)}
                    >
                      {t("Sicher entfernen")}
                    </button>
                  )}
                  {geraet.prepared && !geraet.mounted && (
                    <button
                      type="button"
                      className="ghost"
                      disabled={beschaeftigt}
                      onClick={() => void ausfuehren("mount", geraet.path)}
                    >
                      {t("Einhängen")}
                    </button>
                  )}
                  {geraet.formattable && (
                    <button
                      type="button"
                      className="ghost"
                      disabled={beschaeftigt}
                      onClick={() =>
                        setFormatieren(formatieren === geraet.path ? null : geraet.path)
                      }
                    >
                      {geraet.prepared
                        ? t("Neu einrichten (formatieren)")
                        : t("Als Backup-Stick einrichten")}
                    </button>
                  )}
                </div>
                {formatieren === geraet.path && (
                  <div className="notice delete-warning">
                    <p>
                      <T>
                        Achtung: Alle Daten auf diesem Stick werden gelöscht. Er wird mit
                        FAT32 formatiert — so lässt er sich auch an jedem anderen Rechner
                        lesen, etwa bei einem Notfall-Umzug.
                      </T>
                    </p>
                    <Field label="Zur Bestätigung „FORMATIEREN“ eintippen">
                      <TextInput value={bestaetigung} onChange={setBestaetigung} />
                    </Field>
                    <button
                      type="button"
                      className="primary"
                      disabled={beschaeftigt || bestaetigung !== "FORMATIEREN"}
                      onClick={() => void ausfuehren("format", geraet.path, bestaetigung)}
                    >
                      {beschaeftigt ? "…" : t("Jetzt formatieren")}
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Karte>
    </>
  );
}

// ── Wiederherstellen ────────────────────────────────────────────────────────────

function RestoreBereich() {
  const { t } = useSprache();
  const stand = usePolling(() => api.restoreOverview(), 2000);
  const data = stand.data;
  const [gewaehlteAuswahl, setAuswahl] = useState("");
  const [passwort, setPasswort] = useState("");
  const [bestaetigung, setBestaetigung] = useState("");
  const [hochladen, setHochladen] = useState<string | null>(null);

  const kandidaten: RestoreCandidate[] = data?.candidates ?? [];
  // Ohne Auswahl gilt das neueste Backup — abgeleitet statt in einem Effekt gesetzt.
  const auswahl = kandidaten.some((eintrag) => eintrag.key === gewaehlteAuswahl)
    ? gewaehlteAuswahl
    : (kandidaten[0]?.key ?? "");
  const start = useSubmit(
    () => api.startRestore(auswahl, bestaetigung, passwort),
    stand.refresh,
    // Der Fortschritt läuft weiter und soll sichtbar bleiben, statt wegzuklappen.
    null,
  );

  if (data === null) {
    return (
      <p className="empty">
        <T>Wird geladen …</T>
      </p>
    );
  }
  const job = data.job;
  const gewaehlt = kandidaten.find((eintrag) => eintrag.key === auswahl);
  const laeuft = job.state === "running";

  async function laden(dateien: FileList | null) {
    if (!dateien) return;
    try {
      for (const datei of Array.from(dateien)) {
        setHochladen(datei.name);
        await api.uploadBackup(datei);
      }
      setHochladen(null);
      stand.refresh();
    } catch (fehler) {
      setHochladen(fehler instanceof ApiError ? fehler.detail : String(fehler));
    }
  }

  return (
    <>
      {job.state !== "idle" && (
        <p
          className={
            job.state === "failed"
              ? "notice error"
              : job.state === "done"
                ? "notice ok"
                : "notice"
          }
        >
          {laeuft ? `${t("Läuft")}: ${t(job.step)} …` : job.message}
        </p>
      )}

      <Karte titel="Backup einspielen" startOffen>
        <p className="notice delete-warning">
          <T>
            Ersetzt die gesamte Anlage: Geräte, Regeln, Grows, Messwerte, Benutzer und
            Einstellungen. Danach müssen sich alle neu anmelden. Nur die Nodes brauchen
            gegebenenfalls eine neue Zieladresse.
          </T>
          {data.grows > 0 && (
            <>
              {" "}
              <strong>
                {data.grows}{" "}
                <T>Grow(s) sind auf dieser Anlage vorhanden und gehen verloren.</T>
              </strong>
            </>
          )}
        </p>
        {kandidaten.length === 0 ? (
          <p className="empty">
            <T>
              Kein Backup gefunden. Stecke den Backup-Stick ein oder lade unten eine
              Backup-Datei hoch.
            </T>
          </p>
        ) : (
          <>
            <Field label="Welches Backup">
              <Select
                value={auswahl}
                onChange={setAuswahl}
                options={kandidaten.map((eintrag) => ({
                  value: eintrag.key,
                  label: `${eintrag.created_at ? dateTime(eintrag.created_at) : eintrag.name} · ${groesse(
                    eintrag.size_bytes,
                  )} · ${
                    eintrag.source === "usb"
                      ? "USB"
                      : eintrag.source === "upload"
                        ? "hochgeladen"
                        : "intern"
                  }`,
                }))}
              />
            </Field>
            {gewaehlt?.encrypted && (
              <Field
                label="Passphrase des Backups"
                hint={
                  data.passphrase_configured
                    ? "Leer lassen, um die Passphrase dieser Anlage zu benutzen."
                    : "Die Passphrase, mit der das Backup verschlüsselt wurde."
                }
              >
                <TextInput type="password" value={passwort} onChange={setPasswort} />
              </Field>
            )}
            <Field label={`Zur Bestätigung „${data.confirmation}“ eintippen`}>
              <TextInput value={bestaetigung} onChange={setBestaetigung} />
            </Field>
            <div className="actions">
              <button
                type="button"
                className="primary"
                disabled={start.busy || laeuft || bestaetigung !== data.confirmation}
                onClick={() => void start.submit()}
              >
                {start.busy || laeuft ? "…" : t("Jetzt wiederherstellen")}
              </button>
            </div>
            <FormStatus error={start.error} done={null} />
          </>
        )}
      </Karte>

      <Karte titel="Backup-Datei hochladen">
        <p className="small muted">
          <T>
            Für eine Anlage ohne USB-Stick (z. B. in der Cloud): die verschlüsselte Datei
            (…tar.gpg) und ihre …manifest.json vom Stick oder aus dem Backup-Ordner wählen.
            Bis 64 MB; größere Dateien gehören per scp in den Backup-Ordner (Handbuch,
            Abschnitt 10.3).
          </T>
        </p>
        <input
          type="file"
          multiple
          accept=".gpg,.json"
          onChange={(event) => void laden(event.target.files)}
        />
        {hochladen && <p className="small muted">{hochladen}</p>}
      </Karte>
    </>
  );
}
