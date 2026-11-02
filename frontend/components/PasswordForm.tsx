"use client";

import { useState } from "react";

import { api } from "@/lib/api";
import { Karte } from "@/components/Form";
import { T, useSprache } from "@/lib/i18n";

/**
 * Passwort wechseln (WP-124).
 *
 * **Ein Baustein für zwei Lagen**, weil es dieselbe Handlung ist und ein zweites Formular
 * unweigerlich auseinanderliefe:
 *
 * * *erzwungen* — der Zugang aus `scripts/install.sh` hat sein Passwort im Klartext in der
 *   `.env`; bis zum Wechsel beantwortet die API nichts anderes (`auth_guard.py`). Dann
 *   ersetzt dieses Formular die ganze Oberfläche, wie die Anmeldemaske: eine Seite, die im
 *   Hintergrund weiterlädt, erzeugt nur eine Kaskade von 403ern.
 * * *freiwillig* — jederzeit unter Einstellungen → System.
 *
 * **Nach dem Wechsel ist man abgemeldet.** Das Backend zieht alle Sitzungen zurück
 * (`change_password`, absichtlich auch die eigene), also führt der Weg zurück zur
 * Anmeldemaske. Das Formular sagt es vorher, statt den Benutzer in ein unerklärliches
 * „Nicht angemeldet" laufen zu lassen.
 */
export function PasswordForm({
  erzwungen,
  onDone,
}: {
  erzwungen?: boolean;
  onDone?: () => void;
}) {
  const { t } = useSprache();
  const [aktuell, setAktuell] = useState("");
  const [neu, setNeu] = useState("");
  const [wiederholung, setWiederholung] = useState("");
  const [fehler, setFehler] = useState<string | null>(null);
  const [fertig, setFertig] = useState(false);
  const [busy, setBusy] = useState(false);

  // Die Mindestlänge steht im Backend (`MIN_PASSWORD_LENGTH`) und wird dort geprüft. Hier
  // steht sie nur, damit der Knopf nicht in eine absehbare Ablehnung führt — die Prüfung
  // wird nicht ersetzt, sondern vorweggenommen.
  const MINDESTLAENGE = 10;
  const passtNicht = neu !== wiederholung && wiederholung.length > 0;
  const zuKurz = neu.length > 0 && neu.length < MINDESTLAENGE;
  const gleich = neu.length > 0 && neu === aktuell;
  const bereit =
    !busy &&
    aktuell.length > 0 &&
    neu.length >= MINDESTLAENGE &&
    neu === wiederholung &&
    !gleich;

  const submit = () => {
    setBusy(true);
    setFehler(null);
    void api
      .changePassword(aktuell, neu)
      .then(() => {
        setFertig(true);
        onDone?.();
      })
      .catch((problem: unknown) =>
        setFehler(problem instanceof Error ? problem.message : "Wechsel fehlgeschlagen"),
      )
      .finally(() => setBusy(false));
  };

  if (fertig) {
    const inhalt = (
      <>
        <p className="notice ok">
          <T>
            Dein neues Passwort ist gespeichert. Alle Sitzungen wurden beendet, auch diese.
            Bitte melde dich mit deinem neuen Passwort an.
          </T>
        </p>
        <div className="actions">
          <button className="primary" onClick={() => window.location.reload()}>
            <T>Zur Anmeldung</T>
          </button>
        </div>
      </>
    );
    if (erzwungen) {
      return (
        <section className="card" style={{ maxWidth: 460, margin: "40px auto" }}>
          <h2>
            <T>Passwort geändert</T>
          </h2>
          {inhalt}
        </section>
      );
    }
    // **Nicht zuklappen.** Der Inhalt jetzt ist der Grund, weiter geöffnet zu bleiben —
    // "Zur Anmeldung" wäre sonst versteckt, obwohl die Sitzung schon beendet ist.
    return <Karte titel="Passwort geändert">{inhalt}</Karte>;
  }

  const felder = (
    <>
      {erzwungen && (
        <p className="small muted">
          <T>
            Dieser Zugang wurde bei der Einrichtung erstellt. Das bisherige Passwort steht
            lesbar in der Installationsdatei. Vergib deshalb ein eigenes Passwort, bevor du
            die Anlage nutzt. Bis dahin bleibt sie gesperrt.
          </T>
        </p>
      )}

      {fehler && <p className="notice error">{fehler}</p>}

      <div className="field">
        <label htmlFor="pw-aktuell">
          {erzwungen ? "Passwort aus der Installation" : "Aktuelles Passwort"}
        </label>
        <input
          id="pw-aktuell"
          type="password"
          value={aktuell}
          autoComplete="current-password"
          onChange={(event) => setAktuell(event.currentTarget.value)}
        />
      </div>

      <div className="field">
        <label htmlFor="pw-neu">{t("Neues Passwort")}</label>
        <input
          id="pw-neu"
          type="password"
          value={neu}
          autoComplete="new-password"
          onChange={(event) => setNeu(event.currentTarget.value)}
        />
        <p className="small muted">
          <T>Mindestens</T> {MINDESTLAENGE}{" "}
          <T>
            Zeichen. Wähle ein langes, schwer zu erratendes Passwort. Vermeide gängige
            Muster wie
          </T>{" "}
          <code>Passwort1!</code>.
        </p>
        {zuKurz && (
          <p className="small error">
            <T>Noch</T> {MINDESTLAENGE - neu.length} <T>Zeichen.</T>
          </p>
        )}
        {gleich && <p className="small error">{t("Das ist das alte Passwort.")}</p>}
      </div>

      <div className="field">
        <label htmlFor="pw-wiederholung">{t("Neues Passwort wiederholen")}</label>
        <input
          id="pw-wiederholung"
          type="password"
          value={wiederholung}
          autoComplete="new-password"
          onChange={(event) => setWiederholung(event.currentTarget.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && bereit) submit();
          }}
        />
        {passtNicht && (
          <p className="small error">{t("Die beiden Eingaben sind nicht gleich.")}</p>
        )}
      </div>

      <div className="actions">
        <button className="primary" disabled={!bereit} onClick={submit}>
          {busy ? "…" : t("Passwort setzen")}
        </button>
      </div>

      <p className="small muted">
        {t(
          "Danach bist du abgemeldet — auf allen Geräten. Das ist beabsichtigt: wer sein Passwort wechselt, tut es oft, um jemand anderen auszusperren.",
        )}
      </p>
    </>
  );

  if (erzwungen) {
    return (
      <section className="card" style={{ maxWidth: 460, margin: "40px auto" }}>
        <h2>
          <T>Eigenes Passwort vergeben</T>
        </h2>
        {felder}
      </section>
    );
  }

  return <Karte titel="Passwort ändern">{felder}</Karte>;
}
