"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import {
  appUrl,
  isDetail,
  navigationHome,
  returnDestination,
  ROUTES,
  setupTitle,
} from "@/lib/navigation";
import { T, useSprache } from "@/lib/i18n";

export function DetailNavigation() {
  const path = usePathname();
  const searchParams = useSearchParams();
  const query = searchParams.toString();
  const { t } = useSprache();
  if (
    path === "/setup" &&
    searchParams.get("bereich") === "grow" &&
    !searchParams.get("from")
  )
    return null;
  if (!isDetail(path, searchParams.get("from"))) return null;
  const current = `${path}?${query}`;
  const back = returnDestination(current);
  const home = navigationHome(current);
  const title =
    path === "/setup" ? setupTitle(searchParams.get("bereich")) : ROUTES[path]!.title;
  const backUrl = appUrl(back)!;
  const backTitle =
    backUrl.pathname === "/setup"
      ? setupTitle(backUrl.searchParams.get("bereich"))
      : ROUTES[backUrl.pathname]!.title;
  return (
    <header className="detail-navigation">
      <Link className="detail-back" href={back} prefetch={false}>
        <span aria-hidden="true">←</span>
        <T>Zurück zu</T> {t(backTitle)}
      </Link>
      <nav aria-label={t("Seitenpfad")} className="detail-breadcrumb">
        <Link href={home} prefetch={false}>
          {t(ROUTES[home]!.title)}
        </Link>
        <span aria-hidden="true">/</span>
        <span aria-current="page">{t(title)}</span>
      </nav>
    </header>
  );
}
