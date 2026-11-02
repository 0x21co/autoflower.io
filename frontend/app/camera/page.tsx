"use client";

import { useEffect, useRef, useState } from "react";

import Link from "@/components/CompanionLink";
import { CaptureButton } from "@/components/CaptureButton";
import { GrowPicker, useSelectedGrow } from "@/components/GrowPicker";
import { api, imageUrl, streamUrl, type CameraInfo, type ImageInfo } from "@/lib/api";
import { captureCameras, selectLiveCameraId } from "@/lib/camera";
import { dateTime } from "@/lib/format";
import { usePolling } from "@/lib/hooks";
import { T, useSprache } from "@/lib/i18n";

type CameraTab = "kamera" | "live" | "aufnahmen";

export default function CameraPage() {
  const [tab, setTab] = useState<CameraTab>("kamera");
  const { grows, selected, select, error: growError } = useSelectedGrow();
  // **So viele, wie diese Seite zeigt — nicht mehr.** Gebraucht werden die neueste
  // Aufnahme und acht Vorschaubilder; ein Bild wird derzeit in voller Aufloesung
  // ausgeliefert (es gibt keinen Vorschau-Endpunkt, siehe WP-151). 120 Datensaetze zu
  // holen, um zwoelf zu zeigen, kostet auf einem Hub im WLAN spuerbar. Die vollstaendige
  // Historie steht in der Galerie.
  const {
    data: images,
    error,
    refresh: refreshImages,
  } = usePolling(
    () => (selected ? api.images(selected, 12) : Promise.resolve(null)),
    60_000,
    selected,
  );
  const {
    data: cameras,
    error: cameraError,
    refresh: refreshCameras,
  } = usePolling(
    () => (selected ? api.cameras(selected) : Promise.resolve(null)),
    60_000,
    selected,
  );
  const ordered = [...(images ?? [])].sort(
    (a, b) => +new Date(b.captured_at) - +new Date(a.captured_at),
  );
  const latest = ordered[0] ?? null;
  const liveCameraId = selectLiveCameraId(ordered, cameras ?? []);
  const liveCamera = (cameras ?? []).find((camera) => camera.id === liveCameraId) ?? null;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>
            <T>Kamera</T>
          </h1>
          <p className="sub">
            <T>Sieh, wie sich dein Grow entwickelt — nicht nur, wie er gerade aussieht.</T>
          </p>
        </div>
        <GrowPicker grows={grows} selected={selected} onSelect={select} />
      </div>

      {growError && <p className="notice error">{growError}</p>}
      {error && <p className="notice error">{error}</p>}
      {cameraError && <p className="notice error">{cameraError}</p>}

      {!selected ? (
        <p className="empty">
          <T>Wähle einen Grow aus.</T>
        </p>
      ) : images === null ? (
        <p className="empty">
          <T>Wird geladen …</T>
        </p>
      ) : latest === null ? (
        <div className="camera-main">
          <CameraEmpty />
          {liveCamera && <LiveView camera={liveCamera} />}
        </div>
      ) : (
        <>
          <div className="row device-view-tabs">
            <button
              className={tab === "kamera" ? "primary" : "ghost"}
              onClick={() => setTab("kamera")}
            >
              <T>Kamera</T>
            </button>
            <button
              className={tab === "live" ? "primary" : "ghost"}
              onClick={() => setTab("live")}
            >
              <T>Live-Ansicht</T>
            </button>
            <button
              className={tab === "aufnahmen" ? "primary" : "ghost"}
              onClick={() => setTab("aufnahmen")}
            >
              <T>Letzte Aufnahmen</T>
            </button>
          </div>
          <div className="camera-home-grid">
            <main className="camera-main">
              {tab === "kamera" && (
                <LatestPhoto
                  image={latest}
                  cameras={captureCameras(cameras ?? [], latest.camera_id)}
                  onCaptured={() => {
                    refreshImages();
                    refreshCameras();
                  }}
                />
              )}
              {tab === "live" &&
                (liveCamera ? (
                  <LiveView camera={liveCamera} />
                ) : (
                  <p className="empty">
                    <T>Keine live-fähige Kamera eingerichtet.</T>
                  </p>
                ))}
              {tab === "aufnahmen" && <RecentStrip images={ordered.slice(0, 8)} />}
            </main>
            <aside className="camera-side">
              <CameraActions />
            </aside>
          </div>
        </>
      )}
    </>
  );
}

function LatestPhoto({
  image,
  cameras,
  onCaptured,
}: {
  image: ImageInfo;
  cameras: CameraInfo[];
  onCaptured: () => void;
}) {
  const { t } = useSprache();
  return (
    <section className="camera-hero">
      <div className="camera-photo">
        {/* Originalauflösung in neuem Tab — dasselbe Verhalten wie in der Galerie
            (`/bilder`) und beim Tagesvergleich, damit sich ein Bild überall im
            Camera-/Bilder-Bereich gleich anfühlt. */}
        <a
          href={imageUrl(image.id)}
          target="_blank"
          rel="noreferrer"
          aria-label={t("Aktuellste Aufnahme in Originalgröße öffnen")}
        >
          {/* eslint-disable-next-line @next/next/no-img-element -- authenticated API image */}
          <img
            src={imageUrl(image.id)}
            alt={image.caption ?? t("Aktuellste Aufnahme des Grows")}
          />
        </a>
        <div className="camera-photo-meta">
          <span>
            <T>Aktuellste Aufnahme</T>
          </span>
          <strong>{dateTime(image.captured_at)}</strong>
        </div>
      </div>
      {image.caption && <p className="camera-caption">{image.caption}</p>}
      {cameras.length > 0 && (
        <div className="camera-capture">
          {cameras.map((camera) => (
            <CaptureButton
              key={camera.id}
              camera={camera}
              label={cameras.length > 1 ? camera.name : undefined}
              onDone={onCaptured}
            />
          ))}
        </div>
      )}
    </section>
  );
}

/**
 * Live-Ansicht auf Zuruf (WP-261, ADR-0030) — rollierende Einzelbilder, kein Video.
 *
 * **Aus, bis jemand draufklickt.** Ein `<img>` startet den Verbindungsaufbau, sobald es
 * im DOM steht; ungefragt eine Live-Ansicht offen zu halten hiesse, bei jedem Aufruf
 * dieser Seite eine Kamera zu wecken (und bei einer entfernten Kamera: einen Edge Node
 * dazu zu bringen, staendig Bilder zu senden). Das Element wird beim Ausschalten
 * komplett aus dem DOM entfernt, nicht nur versteckt — sonst bliebe die Verbindung im
 * Hintergrund offen.
 */
function LiveView({ camera }: { camera: CameraInfo }) {
  const { t } = useSprache();
  const [an, setAn] = useState(false);
  const [fehler, setFehler] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const rahmenRef = useRef<HTMLDivElement>(null);
  const cameraId = camera.id;

  /**
   * Der Zustand folgt dem Browser, nicht umgekehrt — dasselbe Muster wie beim
   * Zeitraffer-Vollbild (WP-260, `frame-player` in `bilder/page.tsx`): `Esc` oder eine
   * browsereigene Taste verlässt Vollbild ohne Klick auf den eigenen Knopf.
   */
  useEffect(() => {
    const handler = () => setFullscreen(document.fullscreenElement === rahmenRef.current);
    document.addEventListener("fullscreenchange", handler);
    return () => document.removeEventListener("fullscreenchange", handler);
  }, []);

  /**
   * Eine vergessene Live-Ansicht beendet sich nach zehn Minuten selbst (WP-451). Solange
   * sie offen ist, schickt der Pi jede Sekunde ein Bild — bei einem Node am Mobilfunk
   * kostet das Datenvolumen, und niemand sieht mehr hin.
   */
  useEffect(() => {
    if (!an) return;
    const timer = window.setTimeout(() => setAn(false), 10 * 60 * 1000);
    return () => window.clearTimeout(timer);
  }, [an]);

  const vollbildUmschalten = () => {
    if (document.fullscreenElement) {
      void document.exitFullscreen();
      return;
    }
    void rahmenRef.current?.requestFullscreen();
  };

  return (
    <section className="card camera-live">
      <div className="section-heading">
        <div>
          <span className="eyebrow">
            <T>Gerade im Zelt</T>
          </span>
          <h2>
            <T>Live-Ansicht</T>
          </h2>
        </div>
        <button
          type="button"
          className="button-link"
          onClick={() => {
            setFehler(false);
            setAn((wert) => !wert);
          }}
        >
          {an ? <T>Beenden</T> : <T>Live ansehen</T>}
        </button>
      </div>
      {an &&
        (fehler ? (
          <p className="notice error" role="alert">
            <T>Von dieser Kamera kam gerade kein Live-Bild. Steckt sie noch am Rechner?</T>
          </p>
        ) : (
          // **Vollbild wirkt auf diesen Knoten, nicht nur auf das `<img>`** — dieselbe
          // Begründung wie beim Zeitraffer: die Fullscreen API zeigt nur das
          // angeforderte Element und seine Nachkommen, der Knopf läge sonst unsichtbar
          // daneben.
          <div ref={rahmenRef} className="camera-live-frame">
            {/* eslint-disable-next-line @next/next/no-img-element -- multipart/x-mixed-replace, kein <img>-Optimierer dafuer */}
            <img
              src={streamUrl(cameraId)}
              alt={t("Live-Ansicht der Kamera")}
              onError={() => setFehler(true)}
            />
            <div className="actions" style={{ marginTop: 8 }}>
              <p className="small muted" style={{ margin: 0, flex: 1 }}>
                <T>
                  Ein Bild alle paar Sekunden, kein Video — die Kamera hängt an keiner
                  schnelleren Leitung.
                </T>
              </p>
              <button type="button" onClick={vollbildUmschalten}>
                {fullscreen ? <T>Vollbild verlassen</T> : <T>Vollbild</T>}
              </button>
            </div>
            {camera.ptz_capable && <PtzControls cameraId={cameraId} />}
          </div>
        ))}
    </section>
  );
}

/**
 * PTZ-Bedienelemente (WP-548). Schrittsteuerung, kein Joystick: ein Klick schickt
 * `richtung`, nach kurzer Zeit automatisch `stop` — ein gehaltener Knopf wäre
 * natürlicher, aber `POST .../ptz` setzt nur den jeweils letzten Wunsch, keine
 * Warteschlange, und ein Pi fragt höchstens alle zwei Sekunden ab
 * (`fernkonfig.ABRUF_S_DRINGEND`); ein echter Joystick wäre hier eine Zusage, die die
 * Architektur nicht einlöst (Latenz-Grenze).
 */
function PtzControls({ cameraId }: { cameraId: string }) {
  const [busy, setBusy] = useState(false);
  const [fehler, setFehler] = useState<string | null>(null);

  const schicken = async (command: Parameters<typeof api.ptz>[1]) => {
    setBusy(true);
    setFehler(null);
    try {
      await api.ptz(cameraId, command);
    } catch {
      setFehler("PTZ-Befehl nicht angekommen.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="ptz-controls" style={{ marginTop: 8 }}>
      {fehler && (
        <p className="notice error" role="alert">
          {fehler}
        </p>
      )}
      <div className="row" style={{ gap: 4 }}>
        <button type="button" disabled={busy} onClick={() => schicken({ tilt: "up" })}>
          ↑
        </button>
      </div>
      <div className="row" style={{ gap: 4 }}>
        <button type="button" disabled={busy} onClick={() => schicken({ pan: "left" })}>
          ←
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => schicken({ pan: "stop", tilt: "stop" })}
        >
          <T>Stopp</T>
        </button>
        <button type="button" disabled={busy} onClick={() => schicken({ pan: "right" })}>
          →
        </button>
      </div>
      <div className="row" style={{ gap: 4 }}>
        <button type="button" disabled={busy} onClick={() => schicken({ tilt: "down" })}>
          ↓
        </button>
      </div>
      <div className="row" style={{ gap: 4, marginTop: 4 }}>
        <button type="button" disabled={busy} onClick={() => schicken({ zoom: "out" })}>
          <T>Zoom −</T>
        </button>
        <button type="button" disabled={busy} onClick={() => schicken({ zoom: "stop" })}>
          <T>Zoom stopp</T>
        </button>
        <button type="button" disabled={busy} onClick={() => schicken({ zoom: "in" })}>
          <T>Zoom +</T>
        </button>
      </div>
    </div>
  );
}

function RecentStrip({ images }: { images: ImageInfo[] }) {
  return (
    <section className="card">
      <div className="section-heading">
        <div>
          <span className="eyebrow">
            <T>Entwicklung</T>
          </span>
          <h2>
            <T>Letzte Aufnahmen</T>
          </h2>
        </div>
        <Link href="/bilder?bereich=galerie">
          <T>Galerie öffnen</T> →
        </Link>
      </div>
      <div className="camera-strip">
        {images.map((image) => (
          <Link
            key={image.id}
            className="card-link camera-strip-item"
            href="/bilder?bereich=galerie"
            aria-label={new Date(image.captured_at).toLocaleDateString()}
          >
            <figure>
              {/* eslint-disable-next-line @next/next/no-img-element -- authenticated API image */}
              <img src={imageUrl(image.id)} alt="" />
              <figcaption>{new Date(image.captured_at).toLocaleDateString()}</figcaption>
            </figure>
          </Link>
        ))}
      </div>
    </section>
  );
}

function CameraActions() {
  return (
    <section className="card camera-actions-card">
      <span className="eyebrow">
        <T>Mehr aus deinen Bildern</T>
      </span>
      <nav>
        <Link href="/bilder?bereich=timelapse">
          <strong>
            <T>Zeitraffer</T>
          </strong>
          <small>
            <T>Wachstum über Tage und Wochen ansehen.</T>
          </small>
          <span>→</span>
        </Link>
        <Link href="/bilder?bereich=vergleich">
          <strong>
            <T>Zwei Tage vergleichen</T>
          </strong>
          <small>
            <T>Entwicklung direkt nebeneinander sehen.</T>
          </small>
          <span>→</span>
        </Link>
        <Link href="/bilder?bereich=galerie">
          <strong>
            <T>Alle Aufnahmen</T>
          </strong>
          <small>
            <T>Alle Bilder dieses Grows durchsehen.</T>
          </small>
          <span>→</span>
        </Link>
      </nav>
    </section>
  );
}

function CameraEmpty() {
  return (
    <section className="empty-state card">
      <span className="eyebrow">
        <T>Dein Grow in Bildern</T>
      </span>
      <h1>
        <T>Deine erste Aufnahme fehlt noch.</T>
      </h1>
      <p>
        <T>
          Richte eine Kamera ein oder lade ein Bild hoch. Danach kann AutoFlower
          Entwicklung, Vergleiche und Zeitraffer an einem Ort zeigen.
        </T>
      </p>
      <div className="actions">
        <Link className="button-link primary" href="/setup?bereich=hardware">
          <T>Kamera einrichten</T>
        </Link>
        <Link className="button-link" href="/bilder">
          <T>Bilder öffnen</T>
        </Link>
      </div>
    </section>
  );
}
