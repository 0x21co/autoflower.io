"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, imageUrl, type Comparison, type ImageInfo } from "@/lib/api";
import { Field, FormStatus, Select, TextInput, useSubmit } from "@/components/Form";
import { GrowPicker, useSelectedGrow } from "@/components/GrowPicker";
import { Tabs, useBereichMitUrl, type BereichDef } from "@/components/Tabs";
import { usePolling } from "@/lib/hooks";
import { dateTime } from "@/lib/format";
import { T } from "@/lib/i18n";

/**
 * Bilder, Timelapse und Tagesvergleich (Spec §26).
 *
 * **Eine eigene Seite, weil Intervallbilder nirgends sonst auftauchen.** Ein Bild an einer
 * Notiz steht in der Timeline; eine Intervallaufnahme hat kein Ereignis und war bis hierher
 * nur als „letzte Aufnahme" in den Einstellungen zu sehen. Eine Funktion, deren Ergebnis
 * niemand ansieht, ist keine.
 *
 * Das Timelapse läuft im Browser und nicht als Videodatei — die Begründung steht in
 * ADR-0010: ffmpeg würde das Image vervierfachen (gemessen 148 MB → 567 MB). Wer eine
 * Datei zum Weitergeben will, bekommt sie, wenn ffmpeg installiert ist; der Knopf
 * erscheint nur dann.
 */
type BildBereich = "timelapse" | "vergleich" | "galerie";

/**
 * Drei Dinge, die man mit denselben Bildern tut — aber nie gleichzeitig (WP-077).
 * Wer ein Timelapse laufen laesst, vergleicht in diesem Moment keine zwei Tage.
 *
 * Diese Seite bleibt bewusst bei den Aufnahmen selbst: ansehen, vergleichen und als
 * Zeitraffer abspielen. Eine modellbasierte Bildauswertung gehört nicht mehr zum Produkt.
 */
const BILD_BEREICHE: readonly BereichDef<BildBereich>[] = [
  { key: "timelapse", label: "Zeitraffer" },
  { key: "vergleich", label: "Zwei Tage" },
  { key: "galerie", label: "Galerie" },
];

export default function ImagesPage() {
  const { grows, selected, select } = useSelectedGrow();
  const [bereich, merkeBereich] = useBereichMitUrl<BildBereich>(
    "motherplant.bilder.bereich",
    "timelapse",
    BILD_BEREICHE.map((item) => item.key),
  );

  return (
    <>
      <div className="growhead">
        <span>
          <T>Bilder</T>
        </span>
        <span className="spacer" />
        <GrowPicker grows={grows} selected={selected} onSelect={select} />
      </div>

      {!selected ? (
        <p className="empty">
          <T>Wähle einen Grow aus.</T>
        </p>
      ) : (
        // `wide`, weil Zeitraffer, Vergleich und Galerie die Breite tatsächlich tragen
        // (WP-076). Der gemeinsame Abstand ersetzt die handgesetzten `marginBottom`
        // an den einzelnen Karten — sechs Stück waren es hier.
        <>
          <Tabs
            bereiche={BILD_BEREICHE}
            aktiv={bereich}
            onWaehle={merkeBereich}
            label="Bereiche der Bilder"
          />
          <div className="page-col wide">
            {bereich === "timelapse" && <Player growId={selected} />}
            {bereich === "vergleich" && <Compare growId={selected} />}
            {bereich === "galerie" && <Gallery growId={selected} />}
          </div>
        </>
      )}
    </>
  );
}

const KINDS = [
  { value: "reference", label: "Tagesbilder (gleiche Uhrzeit)" },
  { value: "interval", label: "Intervallaufnahmen" },
  { value: "manual", label: "Manuelle Aufnahmen" },
  { value: "all", label: "Alle Aufnahmen" },
];

/**
 * Der Timelapse-Spieler.
 *
 * Zeigt **ein** Bild und schaltet weiter — er lädt nicht alle. Bei 4.500 Bildern à 2 MB
 * wären das 9 GB, und der Browser wäre tot, bevor das erste zu sehen ist. Der Server
 * schickt darum nur die Reihenfolge (ADR-0010), und die Bilder kommen einzeln.
 *
 * Die nächsten Bilder werden **vorgeladen**: ohne das flackert jedes Bild einmal weiss,
 * und ein Timelapse aus weissen Blitzen ist unbrauchbar.
 */
function Player({ growId }: { growId: string }) {
  const [kind, setKind] = useState("reference");
  const [hour, setHour] = useState("");
  const [playing, setPlaying] = useState(false);
  const [fps, setFps] = useState(4);
  const [fullscreen, setFullscreen] = useState(false);
  const playerRef = useRef<HTMLDivElement>(null);

  /**
   * Der Zustand folgt dem Browser, nicht umgekehrt: `Esc` oder eine browsereigene Taste
   * verlässt Vollbild ohne Klick auf den eigenen Knopf, und ohne diesen Listener würde
   * der Knopf danach weiter „Vollbild verlassen" anzeigen.
   */
  useEffect(() => {
    const handler = () => setFullscreen(document.fullscreenElement === playerRef.current);
    document.addEventListener("fullscreenchange", handler);
    return () => document.removeEventListener("fullscreenchange", handler);
  }, []);

  const toggleFullscreen = () => {
    if (document.fullscreenElement) {
      void document.exitFullscreen();
      return;
    }
    void playerRef.current?.requestFullscreen();
  };

  const hourValue = hour === "" ? undefined : Number(hour);
  const selection = `${growId}-${kind}-${hour}`;
  const { data, error } = usePolling(
    () => api.timelapse(growId, kind, hourValue),
    60_000,
    selection,
  );

  /**
   * Die Auswahl wechselt die Bildfolge, und ein Index aus der alten Folge zeigt dann auf
   * ein Bild, das es in der neuen nicht gibt.
   *
   * **Abgeleitet und nicht in einem Effekt zurückgesetzt.** Ein `setState` im Effektkörper
   * erzeugt eine zweite Renderrunde, in der noch der alte Index gilt — und der ESLint-Regel
   * des Projekts fällt genau das auf. Der Schlüssel wandert mit dem Index in denselben
   * Zustand, und ein Wechsel macht den alten Index von selbst ungültig.
   */
  const [position, setPosition] = useState({ selection, index: 0 });
  const index = position.selection === selection ? position.index : 0;
  const setIndex = (next: number | ((value: number) => number)) =>
    setPosition({
      selection,
      index: typeof next === "function" ? next(index) : next,
    });

  /**
   * Weiterschalten beim Abspielen.
   *
   * `setPosition` mit Funktion und **nicht** `setIndex`: der Effekt läuft nur neu, wenn
   * sich `playing`, `data` oder `fps` ändern. Ein `index` aus der Closure wäre danach
   * eingefroren, und das Timelapse würde ewig zwischen Bild 1 und 2 springen. Die
   * Funktionsform liest immer den aktuellen Zustand.
   */
  useEffect(() => {
    const total = data?.frames.length ?? 0;
    if (!playing || total === 0) return;
    const timer = window.setInterval(() => {
      setPosition((current) => ({
        selection,
        index: current.selection === selection ? (current.index + 1) % total : 0,
      }));
    }, 1000 / fps);
    return () => window.clearInterval(timer);
  }, [playing, data, fps, selection]);

  const frames = data?.frames ?? [];
  const current = frames[Math.min(index, Math.max(0, frames.length - 1))];

  return (
    <section className="card">
      <h2>
        <T>Zeitraffer</T>
      </h2>
      {error && <p className="notice">{error}</p>}

      <div className="form-grid">
        <Field
          label="Auswahl"
          hint="Tagesbilder zur gleichen Uhrzeit machen das Wachstum gut sichtbar. Bei allen Aufnahmen zusammen fallen Lichtwechsel stärker auf."
        >
          <Select value={kind} onChange={setKind} options={KINDS} />
        </Field>
        <Field
          label="Nur um … Uhr"
          hint="Ortszeit der Anlage. Pro Tag wird die Aufnahme ausgewählt, die dieser Uhrzeit am nächsten liegt. So entsteht eine tägliche Bildfolge."
        >
          <TextInput value={hour} onChange={setHour} placeholder="12" />
        </Field>
      </div>

      {!data ? (
        <p className="empty">
          <T>Wird geladen …</T>
        </p>
      ) : frames.length === 0 || !current ? (
        <p className="empty">
          <T>
            Für diese Auswahl gibt es noch keine Aufnahmen. Unter Einstellungen kannst du
            Kameras und ihre Aufnahmepläne einrichten. Für automatische Aufnahmen ist ein
            Zeitplan nötig.
          </T>
        </p>
      ) : (
        <>
          {/* Vollbild wirkt auf diesen Knoten, nicht nur auf `.framebox` — die
              Fullscreen API zeigt nur das Element und seine Nachkommen an. Läge die
              Steuerleiste daneben statt darin, wäre sie im Vollbildzustand unsichtbar. */}
          <div ref={playerRef} className="frame-player">
            <div className="framebox">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={imageUrl(current.image_id)} alt={`Tag ${current.day}`} />
              <span className="framelabel">
                TAG {current.day} · {dateTime(current.captured_at)}
              </span>
            </div>
            <Preload frames={frames.map((frame) => frame.image_id)} around={index} />

            <div className="actions" style={{ marginTop: 8 }}>
              <button onClick={() => setPlaying((value) => !value)}>
                {playing ? "Pause" : "Abspielen"}
              </button>
              <input
                type="range"
                min={0}
                max={frames.length - 1}
                value={Math.min(index, frames.length - 1)}
                onChange={(event) => {
                  setPlaying(false);
                  setIndex(Number(event.target.value));
                }}
                style={{ flex: 1 }}
                aria-label="Bild wählen"
              />
              <span className="small muted">
                {index + 1} / {frames.length}
              </span>
              <Select
                value={String(fps)}
                onChange={(value) => setFps(Number(value))}
                options={[2, 4, 8, 16].map((value) => ({
                  value: String(value),
                  label: `${value} Bilder/s`,
                }))}
              />
              <button onClick={toggleFullscreen}>
                {fullscreen ? "Vollbild verlassen" : "Vollbild"}
              </button>
            </div>
          </div>

          <p className="small muted" style={{ marginTop: 8 }}>
            {data.count} Aufnahmen
            {data.first_at &&
              ` · ${dateTime(data.first_at)} bis ${dateTime(data.last_at!)}`}
          </p>

          {data.video.available ? (
            <a
              className="small"
              href={api.timelapseVideoUrl(growId, kind, hourValue)}
              target="_blank"
              rel="noreferrer"
            >
              <T>Als Videodatei herunterladen (MP4)</T>
            </a>
          ) : (
            <p className="small muted">{data.video.reason}</p>
          )}
        </>
      )}
    </section>
  );
}

/**
 * Lädt die nächsten Bilder still im Voraus.
 *
 * Ohne das flackert beim Abspielen jedes Bild einmal weiss — der Browser hat es noch
 * nicht. Fünf Bilder nach vorn reichen bei 16 Bildern/s für gut eine Drittelsekunde
 * Vorsprung und kosten nichts, was ins Gewicht fällt.
 */
function Preload({ frames, around }: { frames: string[]; around: number }) {
  const done = useRef(new Set<string>());

  useEffect(() => {
    for (let step = 1; step <= 5; step += 1) {
      const id = frames[(around + step) % frames.length];
      if (!id || done.current.has(id)) continue;
      done.current.add(id);
      const image = new Image();
      image.src = imageUrl(id);
    }
  }, [frames, around]);

  return null;
}

/**
 * Zwei Tage nebeneinander (Spec §26).
 *
 * Tagesnummern und keine Kalenderdaten — dieselbe Sprache wie die Timeline („DAY 12").
 * Wer einen Grow vergleicht, denkt in Tagen seit dem Start.
 *
 * Der Hinweis des Servers, wenn an einem Tag kein Referenzbild vorliegt, wird **im
 * Wortlaut** angezeigt: ein Vergleich zwischen einer Aufnahme um 03:00 und einer um 12:00
 * zeigt vor allem das Licht, und das darf nicht als Wachstum durchgehen.
 */
function Compare({ growId }: { growId: string }) {
  const [left, setLeft] = useState("1");
  const [right, setRight] = useState("7");
  const [result, setResult] = useState<Comparison | null>(null);

  const load = useCallback(async () => {
    setResult(await api.compare(growId, Number(left), Number(right)));
  }, [growId, left, right]);

  const { submit, busy, error } = useSubmit(load, () => undefined);

  return (
    <section className="card">
      <h2>
        <T>Zwei Tage vergleichen</T>
      </h2>
      <FormStatus error={error} done={null} />
      <div className="form-grid">
        <Field label="Tag">
          <TextInput value={left} onChange={setLeft} />
        </Field>
        <Field label="Vergleichstag">
          <TextInput value={right} onChange={setRight} />
        </Field>
      </div>
      <div className="actions">
        <button disabled={busy} onClick={() => void submit()}>
          <T>Vergleichen</T>
        </button>
      </div>

      {result && (
        <div className="comparison">
          {[result.left, result.right].map((side) => (
            <div key={side.day}>
              <span className="small muted">
                TAG {side.day} · {dateTime(side.captured_at)} · {side.kind}
              </span>
              <a href={imageUrl(side.image_id)} target="_blank" rel="noreferrer">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={imageUrl(side.image_id)} alt={`Tag ${side.day}`} />
              </a>
              {side.note && (
                <p className="small" style={{ color: "var(--warn)" }}>
                  {side.note}
                </p>
              )}
            </div>
          ))}
        </div>
      )}
      {result && (
        <p className="small muted">
          {result.days_between} <T>Tage zwischen den Aufnahmen.</T>
        </p>
      )}
    </section>
  );
}

/** Alle Aufnahmen als Raster — der Ort, an dem Intervallbilder überhaupt sichtbar sind. */
function Gallery({ growId }: { growId: string }) {
  const { data, error, refresh } = usePolling(() => api.images(growId), 60_000, growId);

  // „Lade …" bei einem Fehler ist eine Falschaussage: es laedt nichts mehr.
  if (error) {
    return (
      <section className="card">
        <h2>
          <T>Alle Aufnahmen</T>
        </h2>
        <p className="notice">{error}</p>
      </section>
    );
  }
  if (!data)
    return (
      <p className="empty">
        <T>Wird geladen …</T>
      </p>
    );
  if (data.length === 0) {
    return (
      <section className="card">
        <h2>
          <T>Alle Aufnahmen</T>
        </h2>
        <p className="empty">
          <T>
            Noch keine Bilder vorhanden. Unter Einstellungen kannst du eine Kamera
            hinzufügen.
          </T>
        </p>
      </section>
    );
  }

  return (
    <section className="card">
      <h2>
        <T>Alle Aufnahmen</T>
      </h2>
      <div className="gallery companion-gallery">
        {data.map((image: ImageInfo) => (
          <GalleryImage key={image.id} image={image} onDeleted={refresh} />
        ))}
      </div>
      <p className="small muted">
        {data.length}{" "}
        <T>
          Aufnahmen, neueste zuerst. Hier siehst du bis zu 200 Bilder. Den zeitlichen
          Verlauf kannst du oben als Zeitraffer ansehen.
        </T>
      </p>
    </section>
  );
}

/**
 * Eine Aufnahme im Raster, mit Löschen (WP-252).
 *
 * **Zwei Klicks, kein Modal** — dieselbe Rückfrage-Art wie beim Entfernen eines Knotens
 * (`frontend/app/knoten/page.tsx`, WP-168): der erste Klick blendet die eigentliche
 * Löschtaste erst ein, statt eine Aktion sofort auszulösen. Nach Erfolg ruft `onDeleted`
 * (= `refresh()` des Polling-Hooks) neu ab — kein `location.reload()`, die übrige Seite
 * bleibt stehen.
 */
function GalleryImage({ image, onDeleted }: { image: ImageInfo; onDeleted: () => void }) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const remove = () => {
    setBusy(true);
    setError(null);
    void api
      .deleteImage(image.id)
      .then(onDeleted)
      .catch((problem: unknown) => {
        setError(problem instanceof Error ? problem.message : "Löschen fehlgeschlagen");
        setBusy(false);
        setConfirming(false);
      });
    // Kein `finally(() => setBusy(false))`: bei Erfolg verschwindet die Kachel mit dem
    // nächsten `refresh()` ohnehin, ein Zurückschalten des Zustands würde nur kurz vor
    // dem Verschwinden nochmal aufblitzen.
  };

  return (
    /* **Wann wurde das aufgenommen?** — die Frage, die man vor einem Rasterbild
       immer zuerst hat (vom Benutzer verlangt). Sie stand bisher nur im
       `title`-Attribut: der Browser zeigt es erst nach einer Sekunde Stillstand,
       in Systemschrift, und auf einem Tablet gar nicht. Darum eine eigene
       Einblendung, die auch bei Tastaturfokus erscheint. */
    <figure>
      <a href={imageUrl(image.id)} target="_blank" rel="noreferrer">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={imageUrl(image.id)} alt={image.caption ?? image.kind} loading="lazy" />
      </a>
      <figcaption>
        <strong>{dateTime(image.captured_at)}</strong>
        <span className="muted">{image.kind}</span>
        {image.caption && <span>{image.caption}</span>}
        {confirming ? (
          <>
            <span className="small muted">
              <T>Bild endgültig löschen?</T>
            </span>
            <span className="gallery-delete-actions">
              <button className="danger delete-confirm" disabled={busy} onClick={remove}>
                <T>Wirklich löschen</T>
              </button>
              <button
                className="ghost"
                disabled={busy}
                onClick={() => setConfirming(false)}
              >
                <T>Abbrechen</T>
              </button>
            </span>
          </>
        ) : (
          <button
            className="ghost"
            onClick={() => setConfirming(true)}
            aria-label="Bild löschen"
          >
            <T>Löschen</T>
          </button>
        )}
        {error && <p className="notice error">{error}</p>}
      </figcaption>
    </figure>
  );
}
