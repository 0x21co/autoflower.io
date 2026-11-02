import { redirect } from "next/navigation";

/** The Grow is edited in the existing setup forms, grouped by Grow task. */
export default function GrowPage() {
  redirect("/setup?bereich=grow&aufgabe=phase");
}
