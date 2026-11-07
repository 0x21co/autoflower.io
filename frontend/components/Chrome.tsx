"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { api } from "@/lib/api";
import { PasswordForm } from "@/components/PasswordForm";
import { useSprache, type Sprache } from "@/lib/i18n";
import { usePolling } from "@/lib/hooks";
import { NavIcon, BrandMark, type IconName } from "@/components/Icons";

import { CommandPalette, PaletteButton } from "@/components/CommandPalette";
import { DetailNavigation } from "@/components/DetailNavigation";
import { Farbschema } from "@/components/Farbschema";
import { navigationHome, isDetail } from "@/lib/navigation";

type Page = { href: string; label: string; icon: IconName };
const NAV: Page[] = [
  { href: "/", label: "Überblick", icon: "dashboard" },
  { href: "/timeline", label: "Verlauf", icon: "timeline" },
  { href: "/camera", label: "Kamera", icon: "images" },
  { href: "/grow", label: "Grow", icon: "sprout" },
  { href: "/devices", label: "Geräte", icon: "devices" },
  { href: "/mehr", label: "Mehr", icon: "gear" },
];

export function Chrome({ children }: { children: React.ReactNode }) {
  return (
    <Suspense>
      <ChromeContent>{children}</ChromeContent>
    </Suspense>
  );
}

function ChromeContent({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const query = searchParams.toString();
  const home = navigationHome(`${pathname}?${query}`);
  const { t } = useSprache();
  const [authKey, setAuthKey] = useState(0);
  const { data: health } = usePolling(() => api.health(), 10_000);
  const { data: auth } = usePolling(() => api.authStatus(), 60_000, String(authKey));

  const worst = health
    ? Object.entries(health.components)
        .filter(
          ([, component]) => component.status === "down" || component.status === "degraded",
        )
        .map(([name, component]) => `${name}: ${component.detail ?? component.status}`)
    : [];

  const gesperrt = auth?.auth_required === true && auth.logged_in_as === null;
  const wechselNoetig = auth?.must_change_password === true;
  const initials = auth?.logged_in_as ? auth.logged_in_as.slice(0, 2).toUpperCase() : "—";

  return (
    <div className="app">
      <CommandPalette />
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-lockup">
            <BrandMark />
            <div className="brand-meta">
              <span className="brand">AutoFlower.io</span>
            </div>
          </div>
        </div>

        <PaletteButton />

        <nav className="sidebar-nav" aria-label={t("Hauptnavigation")}>
          {NAV.map((page) => {
            const aktiv = home === page.href;
            return (
              <Link
                key={page.href}
                href={page.href}
                aria-current={aktiv ? "page" : undefined}
                title={t(page.label)}
                prefetch={false}
              >
                <NavIcon name={page.icon} />
                <span>{t(page.label)}</span>
              </Link>
            );
          })}
        </nav>

        {health && (
          <div
            className="sidebar-status"
            title={[
              worst.join(" · ") || t("Alles in Ordnung."),
              health.build ? `${t("Stand")} ${health.build}` : "",
            ]
              .filter(Boolean)
              .join(" · ")}
          >
            <span className={`dot ${health.status}`} />
            <span className="status-text">v{health.version}</span>
          </div>
        )}

        <Farbschema />
        <Sprachwahl />

        <div className="sidebar-footer">
          <span className="avatar">{initials}</span>
          {auth?.logged_in_as ? (
            <div className="who">
              <span className="name">{auth.logged_in_as}</span>
              <span className="role">{auth.role}</span>
            </div>
          ) : (
            <div className="who">
              <span className="name">{t("Gast")}</span>
              <span className="role">{t("Lokal")}</span>
            </div>
          )}
          {auth?.logged_in_as && (
            <button
              className="ghost sidebar-logout"
              onClick={() => {
                void api.logout().then(() => setAuthKey((value) => value + 1));
              }}
            >
              {t("abmelden")}
            </button>
          )}
        </div>
      </aside>

      <main className="main-area">
        <div className="shell">
          {gesperrt ? (
            <LoginForm onDone={() => setAuthKey((value) => value + 1)} />
          ) : wechselNoetig ? (
            <PasswordForm erzwungen />
          ) : (
            <>
              <DetailNavigation />
              <div
                className={
                  isDetail(pathname, searchParams.get("from"))
                    ? "detail-surface"
                    : undefined
                }
              >
                {children}
              </div>
            </>
          )}
        </div>
      </main>
    </div>
  );
}

export function Sprachwahl() {
  const { sprache, setzeSprache, t } = useSprache();
  // **Ein Schalter mit zwei sichtbaren Feldern statt zweier Wörter im Fliesstext.** Das
  // gewählte Feld ist gefüllt, das andere bleibt gut lesbar; die Kürzel „DE“/„EN“ sind
  // in jeder Sprache verständlich, der volle Name steht im Tooltip und für Screenreader.
  return (
    <div className="language-choice">
      <div className="lang-switch" role="group" aria-label={t("Sprache")}>
        {(["de", "en"] as Sprache[]).map((wahl) => (
          <button
            key={wahl}
            type="button"
            aria-pressed={sprache === wahl}
            title={wahl === "de" ? "Deutsch" : "English"}
            onClick={() => setzeSprache(wahl)}
          >
            {wahl.toUpperCase()}
          </button>
        ))}
      </div>
    </div>
  );
}

function LoginForm({ onDone }: { onDone: () => void }) {
  const { t } = useSprache();
  const { data: status } = usePolling(() => api.authStatus(), 0);
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const erster = status?.users_exist === false;

  const submit = () => {
    setBusy(true);
    setError(null);
    const action = erster
      ? api.createUser({ name, password }).then(() => api.login(name, password))
      : api.login(name, password);
    void action
      .then(() => onDone())
      .catch((problem: unknown) =>
        setError(
          problem instanceof Error ? problem.message : t("Anmeldung fehlgeschlagen"),
        ),
      )
      .finally(() => setBusy(false));
  };

  return (
    <section className="card" style={{ maxWidth: 420, margin: "40px auto" }}>
      <h2>{erster ? t("Ersten Zugang anlegen") : t("Anmelden")}</h2>
      {erster && (
        <p className="small muted">
          {t("Diese Anlage hat noch keinen Benutzer. Wer sich hier einträgt, wird")}{" "}
          <strong>{t("Owner")}</strong> {t("und kann später weitere Zugänge anlegen.")}
        </p>
      )}
      {error && <p className="notice error">{error}</p>}
      <div className="field">
        <label htmlFor="login-name">{t("Name")}</label>
        <input
          id="login-name"
          value={name}
          autoComplete="username"
          onChange={(event) => setName(event.currentTarget.value)}
        />
      </div>
      <div className="field">
        <label htmlFor="login-password">{t("Passwort")}</label>
        <input
          id="login-password"
          type="password"
          value={password}
          autoComplete={erster ? "new-password" : "current-password"}
          onChange={(event) => setPassword(event.currentTarget.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") submit();
          }}
        />
      </div>
      <div className="actions">
        <button className="primary" disabled={busy || !name || !password} onClick={submit}>
          {busy ? "…" : erster ? t("Anlegen und anmelden") : t("Anmelden")}
        </button>
      </div>
      {status?.cookie_secure === false && (
        <p className="small muted" style={{ marginTop: 10 }}>
          {t(
            "Diese Verbindung ist nicht mit HTTPS verschlüsselt. Wenn du die Anlage außerhalb deines Heimnetzes erreichbar machst, richte eine verschlüsselte Verbindung (TLS) ein und MOTHERPLANT_SESSION_COOKIE_SECURE=true setzen.",
          )}
        </p>
      )}
    </section>
  );
}
