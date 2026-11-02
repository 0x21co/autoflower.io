#!/usr/bin/env bash
# Erste Ausfuehrung bei jedem Sitzungs-/Account-/Werkzeugwechsel (CLAUDE.md
# Abschnitt 7). Rein lesend — veraendert nichts, holt auch nichts vom Server.
#
# Beantwortet genau die Fragen, die sonst der Mensch beim Wechsel zwischen
# mehreren KI-Accounts/Werkzeugen (Claude, ChatGPT, ...) von Hand mitteilen
# muesste: in welchem Worktree/Branch stehe ich, was ist noch nicht committed,
# wie weit bin ich vor/hinter main, und was sagt STATUS.md als naechsten
# Schritt. Ein neuer Agent liest das statt einer erklaerenden Nachricht vom
# Menschen.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== Arbeitsordner =="
pwd
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || {
  echo "Kein Git-Repository hier — falscher Ordner?" >&2
  exit 1
}
problems=0
if [ -f .git ]; then
  echo "PROBLEM: Git-Worktree. Nach CLAUDE.md Abschnitt 7 wird nur im Haupt-Checkout auf main gearbeitet."
  problems=$((problems+1))
fi

echo
echo "== Branch =="
branch="$(git rev-parse --abbrev-ref HEAD)"
echo "Branch: $branch"
if [ "$branch" != "main" ]; then
  echo "PROBLEM: nicht auf main. Ein-Branch-Modell (CLAUDE.md Abschnitt 7): nur main. Dem Benutzer melden."
  problems=$((problems+1))
fi

echo
echo "== Abstand zu origin/main =="
git fetch origin main --quiet 2>/dev/null || echo "(kein Netzwerkzugriff auf den Server — Abstand kann veraltet sein)"
if git rev-parse --verify origin/main >/dev/null 2>&1; then
  ahead="$(git rev-list --count origin/main.."$branch" 2>/dev/null || echo '?')"
  behind="$(git rev-list --count "$branch"..origin/main 2>/dev/null || echo '?')"
  echo "Voraus: $ahead Commit(s) · Zurück: $behind Commit(s)"
  [ "$ahead" != "0" ] && { echo "PROBLEM: ungepushte Commits — git push origin main."; problems=$((problems+1)); }
  [ "$behind" != "0" ] && { echo "PROBLEM: hinter origin/main — git pull --ff-only origin main."; problems=$((problems+1)); }
else
  echo "origin/main nicht bekannt (kein Remote konfiguriert oder noch nie geholt)."
fi

echo
echo "== Letzte Commits auf diesem Branch =="
git log --oneline -5

echo
echo "== Noch nicht committete Änderungen =="
if [ -z "$(git status --porcelain)" ]; then
  echo "Keine — Arbeitsverzeichnis ist sauber."
else
  git status --short
  problems=$((problems+1))
  echo "ACHTUNG: uncommittete Änderungen vorhanden. Nach CLAUDE.md Abschnitt 4 nie einen Wechsel beginnen/enden, ohne diese entweder zu committen oder bewusst als Zwischenstand zu kennzeichnen."
fi

echo
echo "== Fremd-Branches (Ein-Branch-Modell: es darf keine geben) =="
git fetch origin --prune --quiet 2>/dev/null || true
others="$(git branch -a --format='%(refname:short)' | grep -v -E '^(main|origin|origin/main|origin/HEAD)$' || true)"
if [ -z "$others" ]; then
  echo "Keine."
else
  echo "$others"
  echo "PROBLEM: Fremd-Branches vorhanden — melden, nicht darauf arbeiten (CLAUDE.md Abschnitt 7)."
  problems=$((problems+1))
fi

echo
echo "== docs/STATUS.md (aktuelles Arbeitspaket + Wiedereinstiegspunkt) =="
if [ -f docs/STATUS.md ]; then
  sed -n '1,/^## Offene Fragen/p' docs/STATUS.md | sed '$d'
else
  echo "docs/STATUS.md fehlt — ungewöhnlich für dieses Repository, bitte prüfen."
fi

echo
if [ "$problems" -eq 0 ]; then
  echo "== ERGEBNIS: sauber — Übergabe/Start ist erlaubt =="
else
  echo "== ERGEBNIS: $problems Problem(e) — vor dem Weiterarbeiten/Wechseln klären =="
fi
echo
echo "Nächster Schritt: CLAUDE.md, docs/STATUS.md lesen (Abschnitt 1),"
echo "auf main arbeiten, kleine Commits, git push origin main."
exit 0
