"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";

import { api } from "@/lib/api";

/**
 * Laedt Daten und aktualisiert sie in festem Abstand.
 *
 * Warum Abfragen und kein WebSocket: der Dashboard-Endpunkt liefert einen
 * zusammenhaengenden Zustand in einem Aufruf. Ein Socket muesste denselben Zustand aus
 * Einzelmeldungen zusammensetzen — und ein Client, der eine Meldung verpasst, zeigt
 * dann etwas Falsches, ohne es zu merken. Der Live-Layer (ADR-0007) kommt hinzu und
 * **ersetzt das nicht**: er loest ein Nachladen aus, er liefert keinen Zustand.
 *
 * Fuer Ansichten mit Live-Bezug ist `useLiveData` die richtige Wahl — es verbindet
 * beides. Direkt gebraucht wird `usePolling` fuer Daten, die sich selten aendern
 * (Sensor-Typen, Treiberliste).
 *
 * Beim Aktualisieren bleibt der letzte Wert stehen. Ein Dashboard, das im Sekundentakt
 * auf "laedt..." springt, ist unbenutzbar.
 *
 * `intervalMs <= 0` heisst **einmal laden, nicht wiederholen** — fuer Daten, die sich
 * innerhalb einer Sitzung nicht aendern (Melderarten, der Zustand der Anmeldemaske). Ein
 * erneutes Laden gibt es dann nur ueber `refresh()` oder eine Aenderung an `key`.
 */
export function usePolling<T>(
  load: () => Promise<T>,
  intervalMs: number,
  key: string | null = null,
): { data: T | null; error: string | null; loading: boolean; refresh: () => void } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  // Die Ladefunktion aendert sich bei jedem Rendern; als Referenz gehalten, damit der
  // Abfrage-Effekt nicht bei jedem Rendern neu startet.
  //
  // Aktualisiert wird sie in einem Effekt **nach** dem Rendern, nicht waehrend: eine
  // Referenz waehrend des Renderns zu beschreiben kann dazu fuehren, dass eine
  // Komponente nicht neu zeichnet, obwohl sie es muesste.
  const loadRef = useRef(load);
  useEffect(() => {
    loadRef.current = load;
  });

  const [tick, setTick] = useState(0);
  const refresh = useCallback(() => setTick((value) => value + 1), []);

  // `key` steht in den Abhaengigkeiten: aendert sich die Eingabe — etwa weil die
  // Grow-Liste geladen ist und nun ein Grow ausgewaehlt ist — wird **sofort** neu
  // geladen. Ohne das wartet die Seite eine volle Abfrageperiode und zeigt in der
  // Zeit "Lade ...", obwohl alles bereitsteht.

  useEffect(() => {
    let active = true;

    const run = async () => {
      try {
        const result = await loadRef.current();
        if (!active) return;
        setData(result);
        setError(null);
      } catch (failure) {
        if (!active) return;
        // Der letzte Wert bleibt stehen: bei einem kurzen Aussetzer ist ein
        // Sekunden alter Messwert besser als eine leere Seite.
        setError(failure instanceof Error ? failure.message : String(failure));
      } finally {
        if (active) setLoading(false);
      }
    };

    void run();

    // **`intervalMs <= 0` heisst „einmal laden".** Drei Aufrufer meinten das auch so —
    // die Anmeldemaske, die Benutzerliste und die Liste der Melderarten — und bekamen
    // stattdessen `setInterval(run, 0)`. Der Browser deckelt das nach ein paar
    // Verschachtelungen auf 4 ms: rund 250 Anfragen je Sekunde, unbemerkt, weil jede
    // einzelne funktioniert. Auf der Anmeldemaske traf das eine Anlage, an der noch
    // niemand angemeldet ist. Beim Code-Review gefunden.
    if (intervalMs <= 0) {
      return () => {
        active = false;
      };
    }

    const handle = window.setInterval(run, intervalMs);
    return () => {
      active = false;
      window.clearInterval(handle);
    };
  }, [intervalMs, tick, key]);

  return { data, error, loading, refresh };
}

export type LiveStatus = "connecting" | "live" | "offline";

const COALESCE_MS = 250;
/**
 * Fenster, in dem Benachrichtigungen zu **einem** Nachladen zusammengefasst werden.
 *
 * Pflicht, nicht Feinschliff (ADR-0007): ein Ingest-Lauf ueber mehrere Stapel erzeugt
 * mehrere Meldungen innerhalb von Millisekunden, und `measurement` traegt keinen Grow —
 * ein Stapel kann Sensoren mehrerer Grows enthalten. Ohne Buendelung laedt die
 * Oberflaeche mehrfach hintereinander dasselbe.
 *
 * 250 ms: kurz genug, dass niemand es als Verzoegerung wahrnimmt, lang genug, dass ein
 * Regelzyklus mit Messwert, Schaltvorgang und Geraetezustand als eine Aenderung ankommt.
 */

const RECONNECT_START_MS = 1_000;
const RECONNECT_MAX_MS = 30_000;
/**
 * Wartezeit vor dem naechsten Versuch, verdoppelt bis zur Obergrenze.
 *
 * Ohne Obergrenze wartet ein Tab, der eine Nacht offen war, Stunden. Mit fester
 * kurzer Wartezeit haemmert er gegen einen Server, der neu startet.
 */

/**
 * Verbindet den Echtzeit-Socket und meldet, dass sich etwas geaendert hat.
 *
 * **Der Socket liefert keinen Zustand** — die Entscheidung und ihre Begruendung stehen
 * in ADR-0007. Dieser Hook gibt darum nur die Arten der Ereignisse weiter; den Zustand
 * holt der Aufrufer wie bisher ueber REST.
 *
 * Die Adresse ist **relativ**: der Next-Rewrite leitet das WebSocket-Upgrade an das
 * Backend weiter (geprueft: 101 Switching Protocols ueber Port 3000). Damit braucht die
 * Oberflaeche keine Backend-Adresse zu kennen, und es gibt kein Mixed-Content-Problem,
 * wenn die Seite spaeter ueber HTTPS laeuft.
 */
export const ALL_GROWS = "*";
/**
 * Statt einer Grow-ID: **alle** Grows abonnieren.
 *
 * Ausdrueckliches Zeichen und nicht `null`, weil `null` schon eine andere Bedeutung
 * hat: „noch nicht bekannt". Beides zu vermischen hiesse, dass eine Seite beim ersten
 * Rendern kurz alle Ereignisse aller Grows bekommt und die Verbindung dann sofort
 * wieder abbaut — was Chrome mit „WebSocket is closed before the connection is
 * established" quittiert und im Netzwerkprotokoll wie ein Fehler aussieht.
 */

type LiveListener = {
  onKinds: (kinds: Set<string>) => void;
  onStatus: (status: LiveStatus, lastEventAt: string | null) => void;
};

/**
 * Eine echte Verbindung je Grow, geteilt von allen Abonnenten (WP-496).
 *
 * Bis hierher oeffnete jeder `useLiveUpdates`-Aufruf seinen **eigenen** Socket — auf
 * der Timeline liefen so zwei unabhaengige Verbindungen zum selben Grow gleichzeitig
 * (die Timeline selbst und, sobald der Geraeteaktionen-Reiter offen war, `AuditTable`
 * dazu). Live nachgewiesen: mit nur einer aktiven Verbindung blieb ein React-Bug aus,
 * bei dem der "Eintrag hinzufuegen"-Button in der Timeline sich wiederholt neu
 * mountete, statt wiederverwendet zu werden — vermutlich, weil zwei unabhaengig
 * getaktete Update-Stroeme auf derselben Seite Renderings zu eng ineinander schoben.
 * Unabhaengig davon war es ohnehin verschwenderisch: derselbe Server-Broadcast kam
 * zweimal an. ADR-0007 sagt es bereits so: der Socket traegt keinen Zustand, mehrere
 * Lauscher teilen sich die Benachrichtigung — das galt bisher nur pro Komponente,
 * jetzt tatsaechlich pro Grow.
 */
class SharedLiveSocket {
  private socket: WebSocket | null = null;
  private closed = false;
  private retryMs = RECONNECT_START_MS;
  private reconnectHandle: number | null = null;
  private coalesceHandle: number | null = null;
  private pending = new Set<string>();
  private listeners = new Set<LiveListener>();
  private status: LiveStatus = "connecting";
  private lastEventAt: string | null = null;

  constructor(private readonly growId: string) {
    this.connect();
  }

  subscribe(listener: LiveListener): () => void {
    this.listeners.add(listener);
    listener.onStatus(this.status, this.lastEventAt);
    return () => {
      this.listeners.delete(listener);
      if (this.listeners.size === 0) this.teardown();
    };
  }

  private setStatus(status: LiveStatus, lastEventAt?: string | null) {
    this.status = status;
    if (lastEventAt !== undefined) this.lastEventAt = lastEventAt;
    for (const listener of this.listeners) listener.onStatus(this.status, this.lastEventAt);
  }

  private flush = () => {
    this.coalesceHandle = null;
    if (this.pending.size === 0) return;
    const kinds = this.pending;
    this.pending = new Set();
    for (const listener of this.listeners) listener.onKinds(kinds);
  };

  private remember(kind: string) {
    this.pending.add(kind);
    if (this.coalesceHandle === null) {
      this.coalesceHandle = window.setTimeout(this.flush, COALESCE_MS);
    }
  }

  private connect() {
    if (this.closed) return;
    const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
    const query =
      this.growId === ALL_GROWS ? "" : `?grow_id=${encodeURIComponent(this.growId)}`;
    const socket = new WebSocket(`${scheme}//${window.location.host}/api/v1/ws${query}`);
    this.socket = socket;

    socket.onmessage = (event) => {
      let message: { type?: string; at?: string };
      try {
        message = JSON.parse(String(event.data)) as { type?: string; at?: string };
      } catch {
        // Eine unlesbare Nachricht darf die Verbindung nicht beenden.
        return;
      }
      const kind = message.type;
      if (kind === undefined) return;

      if (kind === "hello") {
        this.setStatus("live");
        // Erst hier zuruecksetzen, nicht bei `onopen`: eine Verbindung, die aufgeht
        // und sofort wieder abbricht, soll die Wartezeit nicht zuruecksetzen.
        this.retryMs = RECONNECT_START_MS;
        return;
      }
      if (kind === "ping") return;

      this.setStatus(this.status, message.at ?? null);
      // `overflow` heisst: es fehlen Meldungen. Die richtige Antwort ist dieselbe wie
      // bei jeder anderen — neu laden —, aber der Aufrufer soll es unterscheiden
      // koennen, etwa um eine Zeitreihe komplett neu zu holen.
      this.remember(kind);
    };

    socket.onclose = () => {
      if (this.closed) return;
      this.setStatus("offline");
      this.reconnectHandle = window.setTimeout(() => this.connect(), this.retryMs);
      this.retryMs = Math.min(this.retryMs * 2, RECONNECT_MAX_MS);
    };

    socket.onerror = () => {
      // `onclose` folgt immer; das Aufräumen steht dort, damit es genau einmal
      // passiert.
      this.setStatus("offline");
    };
  }

  private teardown() {
    this.closed = true;
    sharedLiveSockets.delete(this.growId);
    if (this.reconnectHandle !== null) window.clearTimeout(this.reconnectHandle);
    if (this.coalesceHandle !== null) window.clearTimeout(this.coalesceHandle);
    const socket = this.socket;
    if (socket !== null) {
      socket.onclose = null;
      socket.onerror = null;
      if (socket.readyState === WebSocket.CONNECTING) {
        // Eine noch aufbauende Verbindung erst schliessen, wenn sie steht:
        // `close()` waehrend `CONNECTING` erzeugt in Chrome die Warnung
        // „WebSocket is closed before the connection is established", und das
        // abgebrochene Upgrade taucht im Netzwerkprotokoll als Fehler auf. Beides
        // ist harmlos — und genau darum schlecht, denn es verdeckt echte Fehler.
        socket.onopen = () => socket.close();
      } else {
        socket.close();
      }
    }
  }
}

const sharedLiveSockets = new Map<string, SharedLiveSocket>();

function getSharedLiveSocket(growId: string): SharedLiveSocket {
  let existing = sharedLiveSockets.get(growId);
  if (!existing) {
    existing = new SharedLiveSocket(growId);
    sharedLiveSockets.set(growId, existing);
  }
  return existing;
}

export function useLiveUpdates(
  growId: string | null,
  onNotify: (kinds: Set<string>) => void,
): { status: LiveStatus; lastEventAt: string | null } {
  const [status, setStatus] = useState<LiveStatus>("connecting");
  const [lastEventAt, setLastEventAt] = useState<string | null>(null);

  // Wie bei `usePolling`: die Funktion aendert sich bei jedem Rendern, der Socket soll
  // deswegen nicht neu aufgebaut werden. Aktualisiert in einem Effekt **nach** dem
  // Rendern, nicht waehrend.
  const notifyRef = useRef(onNotify);
  useEffect(() => {
    notifyRef.current = onNotify;
  });

  useEffect(() => {
    if (typeof window === "undefined") return;
    // `null` heisst „noch kein Grow ausgewaehlt" — dann gibt es nichts zu abonnieren.
    // Fuer „alle Grows" gibt es `ALL_GROWS`.
    if (growId === null) return;

    const shared = getSharedLiveSocket(growId);
    const unsubscribe = shared.subscribe({
      onKinds: (kinds) => notifyRef.current(kinds),
      onStatus: (nextStatus, nextLastEventAt) => {
        setStatus(nextStatus);
        setLastEventAt(nextLastEventAt);
      },
    });

    return unsubscribe;
  }, [growId]);

  // Ohne Grow gibt es keine Verbindung — und damit nichts zu melden. Abgeleitet statt
  // gespeichert, damit der Wechsel von einem Grow zurueck auf „keiner" nicht einen
  // veralteten Zustand stehen laesst.
  return { status: growId === null ? "connecting" : status, lastEventAt };
}

/**
 * Abfrage **und** Echtzeit: eine Benachrichtigung loest ein sofortiges Nachladen aus.
 *
 * Das ist die Umsetzung von ADR-0007 an einer Stelle, damit nicht jede Ansicht die
 * Verdrahtung wiederholt. Der Abstand der Abfrage wird laenger, solange der Socket
 * steht — sie bleibt als Rueckfall, nicht als Hauptweg.
 */
const MIN_REFRESH_INTERVAL_MS = 2_000;
/**
 * Siehe Kommentar bei `notify` in `useLiveData` weiter unten.
 */

export function useLiveData<T>(
  load: () => Promise<T>,
  growId: string | null,
  options: { fastMs?: number; slowMs?: number; pollKey?: string | null } = {},
): {
  data: T | null;
  error: string | null;
  loading: boolean;
  refresh: () => void;
  live: LiveStatus;
  lastEventAt: string | null;
} {
  const { fastMs = 3_000, slowMs = 20_000, pollKey } = options;
  // `pollKey` trennt das, was die Abfrage neu ausloest, von dem, was der Socket
  // abonniert: die Verlaufsansicht laedt auch bei einer anderen Zeitspanne neu, der
  // Socket haengt aber weiter am selben Grow. Ohne die Trennung wuerde jede Auswahl im
  // Diagramm die Verbindung neu aufbauen.
  const key = pollKey === undefined ? growId : pollKey;

  // Umweg ueber eine Referenz, weil `usePolling` das `refresh` liefert, das der Socket
  // braucht, der Socket-Status aber den Abfrageabstand bestimmt. Geschrieben in einem
  // Effekt, nicht waehrend des Renderns.
  const refreshRef = useRef<() => void>(() => {});
  // **Mindestabstand zwischen zwei Nachlade-Ausloesungen (WP-496).** Das 250ms-Fenster
  // in `useLiveUpdates` buendelt nur die Meldungen *eines* Regelzyklus zu einer
  // Benachrichtigung — bei einer Anlage mit aktiver, schnell laufender Automatik kommt
  // aber alle paar hundert Millisekunden ein *neuer* Zyklus, und jeder loest sofort
  // wieder ein Nachladen (und damit ein Neuzeichnen dieser Ansicht) aus. Eine Ansicht,
  // die mehrmals pro Sekunde neu rendert, ist nicht nur unnoetige Last — auf der
  // Timeline fuehrte das nachweislich dazu, dass ein Kind-Element mit stabilem Key
  // wiederholt neu gemountet statt aktualisiert wurde (beobachtet: der
  // "Eintrag hinzufuegen"-Button vervielfachte sich). Ein Mindestabstand ist unabhaengig
  // davon gerechtfertigt: niemand nimmt ein Nachladen schneller als das wahr.
  // Startwert **beim Mounten**, nicht 0: sonst darf die allererste Benachrichtigung
  // immer sofort durch, egal wie viele andere Ursachen (Grow-Liste geladen, erste
  // Abfrage beendet, WebSocket-Nachholbedarf beim Verbinden) im selben Moment ebenfalls
  // einen Render ausloesen. Genau diese Haeufung direkt nach dem Verbindungsaufbau blieb
  // trotz der Drosselung bestehen (beobachtet per Zeitstempel-Protokoll, WP-496). `null`
  // statt `Date.now()` direkt, weil ein Aufruf waehrend des Renderns selbst unrein waere
  // (react-hooks/purity) — echt gesetzt wird es im Mount-Effekt darunter.
  const lastRefreshAtRef = useRef<number | null>(null);
  const pendingRefreshHandleRef = useRef<number | null>(null);
  useEffect(() => {
    lastRefreshAtRef.current = Date.now();
    return () => {
      if (pendingRefreshHandleRef.current !== null) {
        window.clearTimeout(pendingRefreshHandleRef.current);
      }
    };
  }, []);
  // Die Arten der Ereignisse werden hier bewusst **nicht** ausgewertet: weil der Socket
  // keinen Zustand traegt (ADR-0007), ist die Antwort auf jede Meldung dieselbe — den
  // Zustand neu holen. Das gilt auch fuer `overflow`, wo Meldungen verloren gingen: ein
  // vollstaendiges Nachladen ist ohnehin die richtige Reaktion, es braucht keinen
  // Sonderweg. Das ist der Ertrag der Entscheidung aus ADR-0007, nicht eine Luecke.
  const notify = useCallback(() => {
    const now = Date.now();
    const seitLetztem = now - (lastRefreshAtRef.current ?? now);
    if (seitLetztem >= MIN_REFRESH_INTERVAL_MS) {
      lastRefreshAtRef.current = now;
      refreshRef.current();
      return;
    }
    // Schon ein wartendes Nachladen? Reicht — die naechste Meldung kommt sowieso mit.
    if (pendingRefreshHandleRef.current === null) {
      pendingRefreshHandleRef.current = window.setTimeout(() => {
        pendingRefreshHandleRef.current = null;
        lastRefreshAtRef.current = Date.now();
        refreshRef.current();
      }, MIN_REFRESH_INTERVAL_MS - seitLetztem);
    }
  }, []);
  const { status, lastEventAt } = useLiveUpdates(growId, notify);

  const polling = usePolling(load, status === "live" ? slowMs : fastMs, key);
  useEffect(() => {
    refreshRef.current = polling.refresh;
  });

  return { ...polling, live: status, lastEventAt };
}

/**
 * Eine Einstellung, die das Neuladen ueberlebt.
 *
 * Umgesetzt mit `useSyncExternalStore` und nicht mit `useState` plus Effekt: das
 * Nachladen im Effekt erzeugt einen zusaetzlichen Renderdurchlauf, und die Alternative
 * — Lesen im `useState`-Initialisierer — laesst Server- und Client-Darstellung
 * auseinanderlaufen, weil `localStorage` beim Vorrendern nicht existiert.
 *
 * `getServerSnapshot` liefert `null`, also den Vorgabewert. Damit ist die erste
 * Darstellung auf beiden Seiten gleich, und der gespeicherte Wert kommt beim Abgleich
 * dazu.
 */
export function usePersistentState<T>(key: string, fallback: T): [T, (next: T) => void] {
  const subscribe = useCallback((notify: () => void) => {
    // `storage` feuert nur in **anderen** Tabs; fuer den eigenen wird eigens
    // benachrichtigt (siehe `write`). Beides zusammen haelt zwei offene Tabs gleich.
    window.addEventListener("storage", notify);
    window.addEventListener(STORE_EVENT, notify);
    return () => {
      window.removeEventListener("storage", notify);
      window.removeEventListener(STORE_EVENT, notify);
    };
  }, []);

  const getSnapshot = useCallback(() => window.localStorage.getItem(key), [key]);
  const raw = useSyncExternalStore(subscribe, getSnapshot, () => null);

  const parsed = useMemo(() => {
    if (raw === null) return fallback;
    try {
      return JSON.parse(raw) as T;
    } catch {
      // Unlesbarer Eintrag: Vorgabe benutzen, statt die Seite scheitern zu lassen.
      return fallback;
    }
  }, [raw, fallback]);

  const write = useCallback(
    (next: T) => {
      window.localStorage.setItem(key, JSON.stringify(next));
      window.dispatchEvent(new Event(STORE_EVENT));
    },
    [key],
  );

  return [parsed, write];
}

const STORE_EVENT = "motherplant:store";

/**
 * Betreibt diese Anlage schaltbare Geräte? (WP-147)
 *
 * **Eine Frage, eine Antwort, viele Fragesteller.** Die Betriebsart entscheidet an rund
 * einem Dutzend Stellen darüber, ob etwas überhaupt erscheint: Seitenleiste,
 * Dashboard-Reiter, Einrichtungs-Karten, Fortschrittsliste. Jede davon selbst laden zu
 * lassen hiesse, dass sie kurz nacheinander umspringen — und dass eine vergessene Stelle
 * für immer die alte Annahme zeigt.
 *
 * **Solange die Antwort nicht da ist, gilt `false`.** Bewusst herum: „nur beobachten" ist
 * die Vorgabe des Produkts, und ein kurz aufblitzender Menüpunkt, der gleich wieder
 * verschwindet, ist unruhiger als einer, der eine halbe Sekunde später erscheint.
 *
 * Der Wert ändert sich fast nie — 5 Minuten Abstand genügen, und ein Wechsel in den
 * Einstellungen lädt die Seite ohnehin neu.
 */
export function useGeraetesteuerung(): boolean {
  const { data } = usePolling(() => api.betriebsart(), 300_000);
  return data?.geraetesteuerung ?? false;
}
