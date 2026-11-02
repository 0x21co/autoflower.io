"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import type { ComponentProps } from "react";
import { contextualHref } from "@/lib/navigation";

/** Detail links carry their origin, including tabs and deeper return links. */
export default function CompanionLink(props: ComponentProps<typeof Link>) {
  const pathname = usePathname();
  const query = useSearchParams().toString();
  const current = `${pathname}${query ? `?${query}` : ""}`;
  const href =
    typeof props.href === "string" ? contextualHref(props.href, current) : props.href;
  return <Link {...props} href={href} />;
}
