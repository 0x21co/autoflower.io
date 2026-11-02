#!/usr/bin/env bash
# Eine bestehende Installation auf den Stand des Repositories bringen (WP-126).
#
#   bash scripts/update.sh              holen, bauen, neu starten
#   bash scripts/update.sh --check      nur zeigen, was kaeme — aendert nichts
#   bash scripts/update.sh --no-backup  ohne Sicherung (schneller, riskanter)
#   bash scripts/update.sh --cloud      Kundenmaschine: holen und alle Instanzen fahren
#
# **Ohne sudo**, wenn der aufrufende Benutzer in der Gruppe `docker` ist — das ist der
# empfohlene Weg. Sonst `sudo bash scripts/update.sh`; das Skript ruft git dann trotzdem
# als Eigentuemer des Checkouts auf.
#
# **Das Gegenstueck zu install.sh, nicht dessen Wiederholung.** `install.sh` richtet einen
# Server ein und laesst eine vorhandene `.env` und vorhandene Zertifikate in Ruhe — genau
# deshalb bringt ein zweiter Lauf einer alten Anlage **nichts Neues in ihre Konfiguration**.
# Dieses Skript schliesst die Luecke: es sagt, welche Schluessel seit der Installation
# dazugekommen sind, und macht daraus keine stille Vorgabe.
#
# **Migrationen laufen beim Start des Backends** (ADR-0023) — hier wird nur gewartet, bis
# es antwortet, statt blind weiterzulaufen.
#
# Idempotent: ein Lauf ohne neue Commits baut neu und startet neu, mehr nicht.
set -euo pipefail

# **Alles steht in einer Funktion, und der Aufruf ganz unten.** Bash liest ein Skript
# haeppchenweise waehrend es laeuft — und dieses Skript aktualisiert sich in Schritt 4
# selbst. Ohne diese Klammer fuehrte bash ab dort die Zeilen der **neuen** Datei an der
# alten Byte-Position weiter aus: mitten in einem Wort, mit unvorhersehbarem Ergebnis.
haupt() {

ZIEL="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_DATEI="docker/docker-compose.yml"

# ── Welche Compose-Dateien gelten? ──────────────────────────────────────────────
#
# **Abgeleitet aus `BACKEND_TARGET`, nicht als Aufrufschalter** (WP-197). Ein Schalter, den
# man beim Update vergisst, macht aus einer Produktivanlage beim naechsten Lauf wieder eine
# Entwicklungsanlage — und niemand sieht es. Die Einstellung steht in der `.env` und gilt
# damit fuer jeden Aufruf, auch fuer den, den ein anderer macht.
#
# **Warum das Overlay noetig ist und `BACKEND_TARGET=prod` allein nicht genuegt:** die
# Hauptdatei haengt `../backend` und `../drivers` in den Container. Die `prod`-Stufe wird
# dann zwar gebaut — und von den Quell-Mounts wieder zugedeckt. Bis zum 2026-09-06 lief jede
# lokale Anlage darum im Entwicklungsmodus, obwohl `prod` in ihrer `.env` stand, und ein
# `git checkout` aenderte das Verhalten der **laufenden** Anlage.
compose_dateien() {
  local wurzel="$1"
  local dateien=(-f docker/docker-compose.yml)
  # **Beide Orte, weil es beide gibt** (WP-123): Compose sucht seine `.env` im Ordner der
  # Compose-Datei, das Projekt legt sie in die Wurzel und verweist von `docker/` dorthin.
  local kandidat env_datei=""
  for kandidat in "${wurzel}/.env" "${wurzel}/docker/.env"; do
    [[ -f "${kandidat}" ]] || continue
    env_datei="${kandidat}"
    if grep -qE '^BACKEND_TARGET=prod[[:space:]]*$' "${kandidat}"; then
      dateien+=(-f docker/docker-compose.prod.yml)
    fi
    break
  done
  # **Live-Ansicht der Kamera an einem schon laufenden nginx auf dem Host** (WP-261/
  # ADR-0031, Nachtrag WP-485). `STREAM_BACKEND_PORT` steht nur dann in der `.env`, wenn
  # diese Anlage hinter einem solchen nginx eingerichtet wurde (von `scripts/instance.sh`
  # oder von Hand) — dessen Konfiguration erwartet genau diesen veroeffentlichten Port
  # fuer den Kamerastrom (`docker-compose.edge-host.yml`). Ohne diese Zeile lief `update.sh`
  # (und `install.sh`) bislang **immer** ohne das Overlay: der Port verschwand bei jedem
  # Lauf wieder, ohne Fehlermeldung, und die Live-Ansicht blieb dauerhaft unerreichbar
  # Ohne den Eintrag in der `.env` bleibt das
  # Verhalten unveraendert: der normale Weg ueber das Frontend.
  if [[ -n "${env_datei}" ]] && grep -qE '^STREAM_BACKEND_PORT=' "${env_datei}"; then
    dateien+=(-f docker/docker-compose.edge-host.yml)
  fi
  printf '%s\n' "${dateien[@]}"
}

NUR_PRUEFEN=0
SICHERUNG=1
# **Dieselbe Schreibweise wie bei `install.sh --cloud`**, und aus demselben Grund: wer eine
# Kundenmaschine aufsetzt und spaeter aktualisiert, soll nicht zwei verschiedene Werkzeuge
# lernen muessen. Der Ablauf dahinter ist ein anderer — eine Kundenmaschine hat keine
# Anlage, sondern beliebig viele, und die faehrt `instance.sh`.
CLOUD=0

for arg in "$@"; do
  case "$arg" in
    --check)     NUR_PRUEFEN=1 ;;
    --no-backup) SICHERUNG=0 ;;
    --cloud)     CLOUD=1 ;;
    *) printf 'Unbekannte Option: %s\n' "$arg" >&2
       printf 'Aufruf: bash scripts/update.sh [--cloud] [--check] [--no-backup]\n' >&2
       exit 1 ;;
  esac
done

rot()  { printf '\033[31m%s\033[0m\n' "$*"; }
gelb() { printf '\033[33m%s\033[0m\n' "$*"; }
gruen(){ printf '\033[32m%s\033[0m\n' "$*"; }
info() { printf '\n\033[1m── %s\033[0m\n' "$*"; }

# **Root ist keine Voraussetzung — Zugriff auf Docker ist es.** Wer in der Gruppe `docker`
# ist, soll dieses Skript als er selbst laufen lassen; das ist der bessere Weg, nicht nur
# der bequemere: als root angelegte Dateien im Arbeitsverzeichnis (`.git/index`,
# `frontend/`) sperren den Benutzer aus seinem eigenen Checkout aus, und genau so ist auf
# dem ersten Hetzner-Server `frontend/` root-eigen und leer geworden.
#
# Geprueft wird deshalb die Faehigkeit, nicht der Benutzer.
if ! docker info >/dev/null 2>&1; then
  rot "Kein Zugriff auf Docker."
  if [[ "${EUID}" -ne 0 ]]; then
    rot "Entweder einmalig in die Gruppe aufnehmen (danach neu anmelden):"
    rot "  sudo usermod -aG docker ${USER:-$(id -un)}"
    rot "oder diesen Lauf mit sudo starten:"
    rot "  sudo bash scripts/update.sh"
  else
    rot "Laeuft der Docker-Dienst?  systemctl status docker"
  fi
  exit 1
fi
cd "${ZIEL}"
# **Alles hier setzt genau eine Anlage voraus** — eine `.env`, ein Datenbank-Volume, einen
# TLS-Proxy. Eine Kundenmaschine hat davon nichts: dort gibt es beliebig viele Instanzen,
# jede mit eigener `.env`, und `instance.sh` faehrt sie. Ohne diese Klammer brach `--cloud`
# mit „Keine .env gefunden" ab — richtig erkannt, falsche Frage gestellt.
if [[ "${CLOUD}" -eq 0 ]]; then

# ── Wo liegt die .env? ──────────────────────────────────────────────────────────
#
# **Zwei Orte, aus einem Grund, der Geschichte hat** (WP-123). Compose sucht seine `.env`
# im Ordner der Compose-Datei — also in `docker/`, nicht in der Wurzel. Wer eine Anlage
# vor WP-123 zum Laufen gebracht hat, musste sie folglich dorthin legen: die Datei in der
# Wurzel wurde schlicht nicht gelesen. Seit WP-123 ist die Wurzel der kanonische Ort und
# `docker/.env` ein Verweis darauf.
#
# Eine alte Anlage hat deshalb eine **echte Datei** unter `docker/.env` und nichts in der
# Wurzel. Das ist eine eingerichtete Anlage — sie laeuft ja —, nur nach der alten Ordnung.
# Sie hier abzuweisen waere falsch, und der Satz „das ist keine eingerichtete Anlage"
# waere die unhoeflichste Art, es zu tun.
if [[ -f .env ]]; then
  :
elif [[ -f docker/.env && ! -L docker/.env ]]; then
  gelb "Deine .env liegt unter docker/.env — die Ordnung von vor WP-123."
  gelb "Seither ist die Wurzel der kanonische Ort, und docker/.env ein Verweis darauf."
  gelb "Ohne Umzug liest install.sh sie nicht, und kuenftige Aenderungen greifen daneben."
  printf '\n'
  read -r -p "Jetzt umziehen (docker/.env → .env, Verweis zurueck)? [J/n] " ANTWORT </dev/tty || ANTWORT="n"
  case "${ANTWORT}" in
    n|N|nein|Nein) rot "Abgebrochen — ohne .env in der Wurzel geht es nicht weiter."; exit 1 ;;
    *) mv docker/.env .env
       ln -s ../.env docker/.env
       gruen "umgezogen. Inhalt unveraendert, Compose liest sie ueber den Verweis weiter." ;;
  esac
elif docker ps --format '{{.Names}}' | grep -q '^motherplant-'; then
  # **Eine laufende Anlage ganz ohne `.env`.** Kein Sonderfall, sondern die Normalform
  # jeder Installation von vor WP-123: Compose las die Datei in der Wurzel nie, also kam
  # man auch ohne sie aus — es galten stillschweigend die Vorgaben aus
  # `docker-compose.yml`. Auf dem NUC des Benutzers zeigte `docker/.env` als Verweis auf
  # eine Datei, die es nicht gab.
  #
  # **Das Update aendert an genau dieser Stelle etwas.** Bis WP-124 wurden die Ports ohne
  # Adresse veroeffentlicht, Compose band sie also an `0.0.0.0`. Jetzt lautet die Vorgabe
  # `127.0.0.1` — richtig fuer einen Server im Rechenzentrum, und fuer eine Anlage im
  # Heimnetz das Ende: die Oberflaeche waere nur noch vom Hub selbst erreichbar, und ein
  # ESP32 kaeme nicht mehr an den Broker auf 1883. Er hoerte still auf zu liefern.
  #
  # Deshalb hier eine `.env` mit **genau dem einen** Schluessel. Nicht mehr: jeder weitere
  # Wert, den ein Skript fuer den Betreiber errät, ist ein Wert, der falsch sein kann —
  # und `POSTGRES_PASSWORD` etwa steht bereits in der Datenbank, ein anderer sperrt das
  # Backend aus.
  gelb "Hier laeuft eine Anlage, aber sie hat keine .env — es gelten die Vorgaben"
  gelb "aus docker-compose.yml. Das war vor WP-123 der Normalfall."
  printf '\n'
  gelb "Eine dieser Vorgaben aendert sich mit diesem Update:"
  gelb "  BIND_ADDRESS   bisher wirksam 0.0.0.0  →  ab jetzt 127.0.0.1"
  gelb "Ohne Gegenmassnahme ist die Oberflaeche danach nur noch vom Hub selbst"
  gelb "erreichbar, und ESP32-Knoten verlieren den Broker auf 1883."
  printf '\n'
  read -r -p "Eine .env mit BIND_ADDRESS=0.0.0.0 anlegen und so weitermachen wie bisher? [J/n] " ANTWORT </dev/tty || ANTWORT="n"
  case "${ANTWORT}" in
    n|N|nein|Nein)
      rot "Abgebrochen. Ohne .env wuerde das Update die Anlage vom Netz nehmen."
      rot "Laeuft der Zugang bei dir ueber einen Reverse Proxy, ist 127.0.0.1 richtig —"
      rot "dann eine leere .env anlegen:  touch .env"
      exit 1 ;;
    *)
      cat > .env <<'ENV'
# Angelegt von scripts/update.sh (WP-126).
#
# Diese Anlage lief ohne .env, also mit den Vorgaben aus docker-compose.yml. Alle bleiben
# gueltig — bis auf eine, die sich mit WP-124 geaendert hat und hier deshalb ausdruecklich
# auf ihrem alten Wert steht.
#
# `0.0.0.0` heisst: im ganzen Netz erreichbar. Fuer eine Anlage im Heimnetz ist das
# richtig und war es bisher auch — aber es heisst auch, dass jeder im selben Netz sie
# erreicht. Wer das aendern will, schaltet die Anmeldepflicht ein
# (MOTHERPLANT_REQUIRE_AUTH=true) und verlangt Node-Tokens; beides steht mit seinen Folgen
# in .env.example.
BIND_ADDRESS=0.0.0.0
ENV
      [[ -L docker/.env || -f docker/.env ]] || ln -s ../.env docker/.env
      gruen ".env angelegt — die Anlage bleibt erreichbar wie bisher." ;;
  esac
else
  rot "Keine .env gefunden — weder in ${ZIEL} noch unter docker/ —, und hier laeuft"
  rot "auch keine Anlage."
  rot "Fuer eine neue Installation:  sudo bash scripts/install.sh"
  exit 1
fi

fi  # Ende des anlagenspezifischen Teils

# ── Git laeuft als Eigentuemer des Checkouts, nicht als root ────────────────────
#
# Zwei Gruende, und der zweite ist der wichtigere:
#
# 1. **Die Zugangsdaten gehoeren dem Benutzer.** Sie haengen an einem Credential Helper in
#    dessen `~/.gitconfig` (hier `gh auth git-credential`); root hat kein `HOME` dorthin
#    und scheitert mit „could not read Username for 'https://github.com'".
# 2. **Root-eigene Dateien im Arbeitsverzeichnis sind ein Schaden, der bleibt.** Schon ein
#    `git_ fetch` als root macht `.git/index` und `.git/FETCH_HEAD` root-eigen — danach
#    kann der Benutzer in seinem eigenen Repository nichts mehr tun. Genau so ist auf dem
#    ersten Hetzner-Server `frontend/` root-eigen und leer geworden.
#
# `-H` ist nicht optional: ohne gesetztes `HOME` findet git die `~/.gitconfig` nicht, und
# damit auch den Credential Helper nicht — der Fehler saehe aus wie Punkt 1.
BESITZER="$(stat -c '%U' "${ZIEL}/.git")"
if [[ "${EUID}" -ne 0 || "${BESITZER}" == "$(id -un)" ]]; then
  # Der Normalfall: wir sind der Eigentuemer. Nichts umzuleiten.
  git_() { git "$@"; }
else
  git_() { sudo -u "${BESITZER}" -H git "$@"; }
fi

mapfile -t COMPOSE_DATEIEN < <(compose_dateien "${ZIEL}")
COMPOSE=(docker compose "${COMPOSE_DATEIEN[@]}")
if [[ ${#COMPOSE_DATEIEN[@]} -gt 2 ]]; then
  gruen "Produktivfassung (BACKEND_TARGET=prod) — ohne Quell-Mounts."
fi

# **Alles hier setzt genau eine Anlage voraus** — eine `.env`, ein Datenbank-Volume, einen
# TLS-Proxy. Eine Kundenmaschine hat davon nichts: dort gibt es beliebig viele Instanzen,
# jede mit eigener `.env`, und `instance.sh` faehrt sie. Ohne diese Klammer brach `--cloud`
# mit „Keine .env gefunden" ab — richtig erkannt, falsche Frage gestellt.
if [[ "${CLOUD}" -eq 0 ]]; then

# ── 1. Laeuft der TLS-Proxy? ────────────────────────────────────────────────────
#
# Er haengt an einem Profil, und Compose kennt Dienste ausserhalb des aktiven Profils
# nicht. Ohne diese Erkennung bliebe der Proxy beim Update auf dem alten Image stehen —
# und niemand saehe es, weil er ja laeuft.
if docker ps --format '{{.Names}}' | grep -q '^motherplant-proxy-1$'; then
  COMPOSE+=(--profile tls)
  MIT_TLS="ja"
else
  MIT_TLS="nein"
fi

fi  # Ende des anlagenspezifischen Teils

# ── 2. Was liegt an? ────────────────────────────────────────────────────────────
info "Stand pruefen"
VORHER="$(git_ rev-parse HEAD)"
ZWEIG="$(git_ rev-parse --abbrev-ref HEAD)"

# Nicht committete Aenderungen sind ein Abbruchgrund, kein Hinweis: `git_ pull --ff-only`
# scheitert daran ohnehin, und zwar erst nach der Sicherung.
if [[ -n "$(git_ status --porcelain --untracked-files=no)" ]]; then
  rot "Es gibt nicht committete Aenderungen im Arbeitsverzeichnis:"
  git_ status --short --untracked-files=no | sed 's/^/  /'
  rot "Erst committen oder verwerfen — ein Update wuerde sie ueberschreiben."
  exit 1
fi

git_ fetch --quiet origin "${ZWEIG}"
NACHHER="$(git_ rev-parse "origin/${ZWEIG}")"

VORAUS="$(git_ rev-list --count "${NACHHER}..${VORHER}")"
ZURUECK="$(git_ rev-list --count "${VORHER}..${NACHHER}")"

if [[ "${VORHER}" == "${NACHHER}" ]]; then
  gruen "Schon auf dem neuesten Stand (${VORHER:0:7}, Zweig ${ZWEIG})."
  NEUE_COMMITS=0
elif [[ "${ZURUECK}" -eq 0 ]]; then
  # Lokal weiter als der Server. Kein Grund abzubrechen — bauen und neu starten ist
  # weiterhin sinnvoll —, aber "0 neue Commits" zu melden waere schlicht falsch.
  gelb "${VORAUS} Commit(s) lokal voraus, nichts zu holen. Nicht gepusht?"
  NEUE_COMMITS=0
else
  gruen "${ZURUECK} neue Commit(s) auf ${ZWEIG}:"
  git_ log --oneline --no-decorate "${VORHER}..${NACHHER}" | sed 's/^/  /'
  NEUE_COMMITS=1
fi

# **Alles hier setzt genau eine Anlage voraus** — eine `.env`, ein Datenbank-Volume, einen
# TLS-Proxy. Eine Kundenmaschine hat davon nichts: dort gibt es beliebig viele Instanzen,
# jede mit eigener `.env`, und `instance.sh` faehrt sie. Ohne diese Klammer brach `--cloud`
# mit „Keine .env gefunden" ab — richtig erkannt, falsche Frage gestellt.
if [[ "${CLOUD}" -eq 0 ]]; then

# ── 3. Neue Konfigurationsschluessel ────────────────────────────────────────────
#
# **Der Grund, warum es dieses Skript gibt.** `.env.example` waechst mit dem Code; die
# `.env` einer laufenden Anlage nicht. Fehlt ein Schluessel, gilt stumm die eingebaute
# Vorgabe — und das ist selten die gewollte. Auf dem ersten Hetzner-Server fehlten so
# `MOTHERPLANT_INITIAL_OWNER_PASSWORD` (kein Zugang nach der Installation) und
# `MOTHERPLANT_DEV_ORIGINS` (die Oberflaeche zeigte keine Anmeldemaske, obwohl die
# Anmeldepflicht an war).
#
# **Nur melden, nicht eintragen.** Was ein Schluessel bedeuten soll, weiss der Betreiber;
# eine Vorgabe, die sich ein Skript ausdenkt, ist genau die Sorte stiller Entscheidung,
# die diesen Abschnitt noetig gemacht hat.
# **Verglichen wird gegen die vorige `.env.example`, nicht gegen die eigene `.env`.**
# Der erste Anlauf tat Letzteres und meldete auf dem NUC des Benutzers 31 fehlende
# Schluessel — richtig gezaehlt und vollkommen unbrauchbar: diese Anlage laeuft absichtlich
# auf Vorgaben und hat genau einen Eintrag. Eine Warnung, die bei jedem Lauf dasselbe
# sagt, wird nach dem zweiten Mal nicht mehr gelesen.
#
# Gefragt ist etwas anderes: **was bringt dieses Update mit, das es vorher nicht gab?**
# Das sind wenige Zeilen, sie aendern sich mit jedem Update, und sie sind der einzige Teil,
# den der Betreiber jetzt ansehen muss.
info "Neue Einstellungen"
schluessel_von() { git_ show "$1:.env.example" 2>/dev/null | grep -oE '^[A-Z][A-Z0-9_]*=' | tr -d '='; }

FEHLEND=""
if [[ "${VORHER}" != "${NACHHER}" ]]; then
  while read -r key; do
    [[ -n "$key" ]] || continue
    grep -qE "^${key}=" .env || FEHLEND+="  ${key}"$'\n'
  done < <(comm -13 <(schluessel_von "${VORHER}" | sort) <(schluessel_von "${NACHHER}" | sort))
fi

if [[ -n "${FEHLEND}" ]]; then
  gelb "Dieses Update bringt Einstellungen mit, die deine .env nicht kennt:"
  printf '%s' "${FEHLEND}"
  gelb "Ohne Eintrag gilt die eingebaute Vorgabe. Was sie bedeuten, steht in .env.example."
elif [[ "${VORHER}" == "${NACHHER}" ]]; then
  gruen "keine — es gibt nichts Neues zu holen"
else
  gruen "keine — dieses Update bringt keine neuen Einstellungen mit"
fi

# Der Vollstaendigkeit halber, aber in **einer Zeile**: laeuft die Anlage ueberwiegend auf
# Vorgaben? Das ist eine Eigenschaft der Installation und keine Neuigkeit dieses Updates —
# es gehoert erwaehnt, nicht aufgezaehlt.
ALLE="$(schluessel_von "${NACHHER}" | wc -l)"
EIGENE=0
while read -r key; do
  [[ -n "$key" ]] || continue
  grep -qE "^${key}=" .env && EIGENE=$((EIGENE + 1))
done < <(schluessel_von "${NACHHER}")
if [[ "${ALLE}" -gt 0 && "${EIGENE}" -lt "${ALLE}" ]]; then
  printf '  (%s von %s Schluesseln stehen in deiner .env, der Rest gilt als Vorgabe — '\
'siehe .env.example)\n' "${EIGENE}" "${ALLE}"
fi

# ── 3b. Verhaltensaenderungen, die man nicht ueberliest ─────────────────────────
#
# **Ein Name in einer Liste ist keine Warnung.** `BIND_ADDRESS` fehlt einer Anlage, die vor
# WP-124 eingerichtet wurde, und die Vorgabe lautet seither `127.0.0.1` — richtig fuer
# einen Server im Rechenzentrum, **falsch fuer eine Anlage im Heimnetz**: dort waere die
# Oberflaeche danach nur noch vom Hub selbst erreichbar, und ein ESP32 kaeme nicht mehr an
# den Broker auf 1883. Er wuerde einfach aufhoeren zu liefern, ohne Fehlermeldung, und es
# saehe aus wie ein Problem mit dem Sensor.
#
# Deshalb steht das hier und nicht in der Aufzaehlung darueber. Wer einen Reverse Proxy
# betreibt (scripts/tls.sh), lässt es auf 127.0.0.1 — dann ist genau das gewollt.
if ! grep -qE '^BIND_ADDRESS=' .env; then
  printf '\n'
  gelb "╭─ Achtung: BIND_ADDRESS fehlt in deiner .env ────────────────────────────╮"
  gelb "  Ab diesem Update gilt die Vorgabe 127.0.0.1 — nur vom Hub selbst"
  gelb "  erreichbar. Fuer eine Anlage im Heimnetz heisst das:"
  gelb "    · die Oberflaeche ist vom Laptop aus weg"
  gelb "    · ESP32-Knoten erreichen den Broker auf 1883 nicht mehr und"
  gelb "      hoeren still auf zu liefern"
  gelb "  Wenn die Anlage im Heimnetz erreichbar bleiben soll, JETZT eintragen:"
  gelb "    echo 'BIND_ADDRESS=0.0.0.0' >> .env"
  gelb "  Laeuft der Zugang ueber scripts/tls.sh, ist 127.0.0.1 richtig — dann"
  gelb "  nichts tun."
  gelb "╰────────────────────────────────────────────────────────────────────────╯"
  if [[ "${NUR_PRUEFEN}" -eq 0 ]]; then
    printf '\n'
    read -r -p "Trotzdem fortfahren? [j/N] " ANTWORT </dev/tty || ANTWORT="n"
    case "${ANTWORT}" in
      j|J|ja|Ja) ;;
      *) rot "Abgebrochen. Nichts geaendert."; exit 1 ;;
    esac
  fi
fi

# ── 3c. Rechnet die Anlage in UTC, ohne dass es jemand wollte? ──────────────────
#
# **Dieselbe Falle wie bei BIND_ADDRESS, und sie hat schon zugeschlagen** (WP-122, WP-125).
# `MOTHERPLANT_TIMEZONE` faellt ohne Eintrag auf `UTC` zurueck. Das ist eine gueltige Wahl
# und fuer eine Anlage in Mitteleuropa fast nie die gemeinte — sichtbar wird es nicht am
# Code, sondern an der Anzeige:
#
#   · die Tagesnummer eines Grows springt um 02:00 statt um Mitternacht
#   · die Nachtruhe einer Kamera gilt zwei Stunden versetzt (WP-122: „es wurde ein Bild
#     aufgenommen, obwohl ich 8-16 Uhr als Dunkelzeit eingestellt habe")
#   · der Lichtplan schaltet versetzt
#
# Die Anlage warnt beim Start (api/main.py), aber nur im Log — und dort liest sie niemand,
# der gerade ein Update macht.
if ! grep -qE '^MOTHERPLANT_TIMEZONE=' .env; then
  HOSTZONE="$(timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null || true)"
  if [[ -n "${HOSTZONE}" && "${HOSTZONE}" != "UTC" && "${HOSTZONE}" != "Etc/UTC" ]]; then
    printf '\n'
    gelb "╭─ Achtung: MOTHERPLANT_TIMEZONE fehlt in deiner .env ─────────────────────╮"
    gelb "  Damit rechnet die Anlage in UTC, waehrend dieser Rechner in"
    gelb "  ${HOSTZONE} steht. Folgen, die man nur an der Anzeige sieht:"
    gelb "    · die Tagesnummer eines Grows springt nicht um Mitternacht"
    gelb "    · Nachtruhe der Kameras und Lichtplan greifen versetzt"
    gelb "  Passend eintragen:"
    gelb "    echo 'MOTHERPLANT_TIMEZONE=${HOSTZONE}' >> .env"
    gelb "  Ist UTC gewollt, dann ausdruecklich:"
    gelb "    echo 'MOTHERPLANT_TIMEZONE=UTC' >> .env"
    gelb "╰────────────────────────────────────────────────────────────────────────╯"
    if [[ "${NUR_PRUEFEN}" -eq 0 ]]; then
      printf '\n'
      read -r -p "Jetzt ${HOSTZONE} eintragen? [J/n] " ANTWORT </dev/tty || ANTWORT="n"
      case "${ANTWORT}" in
        n|N|nein|Nein) gelb "Bleibt bei UTC." ;;
        *) printf 'MOTHERPLANT_TIMEZONE=%s\n' "${HOSTZONE}" >> .env
           gruen "MOTHERPLANT_TIMEZONE=${HOSTZONE} eingetragen." ;;
      esac
    fi
  fi
fi

if [[ "${NUR_PRUEFEN}" -eq 1 ]]; then
  printf '\n%s\n' "$(gruen '✓ Nur geprueft — nichts geaendert.')"
  exit 0
fi

# ── 4. Ablagen pruefen ──────────────────────────────────────────────────────────
#
# **Vor der Sicherung, weil die Sicherung sonst genau hier scheitert.** Docker uebernimmt
# beim Anlegen eines leeren Named Volume die Rechte des gleichnamigen Verzeichnisses aus
# dem Image; fehlte es dort, gehoert das Volume root. Der Dienst laeuft im prod-Ziel aber
# als `motherplant`. Das Image legt beides seit WP-126 richtig an — bei einer Anlage, deren
# Volumes aelter sind, hilft das nicht mehr, denn die bestehen fort.
#
# Erkannt wird es an der Frage, um die es geht: kann der Dienst dort schreiben? Im dev-Ziel
# laeuft er als root, `test -w` gilt, und es passiert nichts.
info "Ablagen pruefen"
if "${COMPOSE[@]}" run --rm --no-deps -T --entrypoint sh backend \
     -c 'test -w /backups && test -w /data/media' >/dev/null 2>&1; then
  gruen "Sicherung und Bildablage sind beschreibbar"
else
  gelb "Die Ablagen gehoeren root, der Dienst laeuft als motherplant — wird korrigiert."
  "${COMPOSE[@]}" run --rm --no-deps -T --user root --entrypoint sh backend \
    -c 'chown -R motherplant:motherplant /backups /data 2>/dev/null \
        || chown -R 10001:10001 /backups /data'
  gruen "korrigiert"
fi

fi  # Ende des anlagenspezifischen Teils

# ── 5. Holen ────────────────────────────────────────────────────────────────────
if [[ "${NEUE_COMMITS}" -eq 1 ]]; then
  info "Neuen Stand holen"
  git_ pull --ff-only origin "${ZWEIG}"
  gruen "jetzt auf $(git_ rev-parse --short HEAD)"
fi

# ── 6. Cloud: hier ist Schluss, der Rest gehoert einer Anlage ───────────────────
#
# **Eine Kundenmaschine hat keine Anlage, sondern beliebig viele.** Alles ab hier — Images
# fuer *die* Anlage bauen, sie anhalten, ihr Datenbank-Volume kalt kopieren, sie starten,
# Stammdaten abgleichen — setzt genau eine voraus. Auf einer Cloud-Maschine gibt es die
# nicht; dort faehrt `instance.sh aktualisieren` einmal den Bau und danach jede Instanz.
if [[ "${CLOUD}" -eq 1 ]]; then
  if [[ ! -d "${ZIEL}/instanzen" ]]; then
    rot "Kein Verzeichnis 'instanzen/' in ${ZIEL} — das hier ist keine Kundenmaschine."
    # **Auf einer Kundenmaschine gibt es zwei Klone**: den, in dem entwickelt wird, und den,
    # aus dem die Instanzen laufen. Die Meldung sagte bisher nur, was fehlt — und liess
    # jemanden suchen, der den zweiten Pfad gerade nicht im Kopf hat.
    for kandidat in /opt/motherplant "${HOME:-/root}/motherplant.io"; do
      [[ "${kandidat}" != "${ZIEL}" && -d "${kandidat}/instanzen" ]] || continue
      rot "Gemeint ist vermutlich:"
      rot "  cd ${kandidat} && sudo bash scripts/update.sh --cloud"
      exit 1
    done
    rot "Ohne --cloud aktualisiert dieses Skript eine einzelne Anlage."
    exit 1
  fi

  # **`--check` aendert nichts, auch hier nicht.** Der gemeinsame Ausstieg dafuer liegt im
  # anlagenspezifischen Teil, den dieser Zweig ueberspringt — ohne diesen zweiten hat
  # `--cloud --check` am 2026-09-06 die Instanzen tatsaechlich aktualisiert. Ein Schalter,
  # der „nur nachsehen" sagt und dabei etwas veraendert, ist schlimmer als keiner: er wird
  # benutzt, gerade weil man sich nicht sicher ist.
  if [[ "${NUR_PRUEFEN}" -eq 1 ]]; then
    info "Instanzen"
    bash "${ZIEL}/scripts/instance.sh" liste
    printf '\n%s\n' "$(gruen '✓ Nur geprueft — nichts geaendert.')"
    exit 0
  fi

  # **Die Sicherung ist hier eine andere.** Ein kaltes Volume-Abbild gibt es je Instanz und
  # nicht fuer die Maschine; `instance.sh sichern` sichert **und spielt zurueck**, weil ein
  # Backup, das nie zurueckgespielt wurde, eine Vermutung ist (ADR-0016).
  if [[ "${SICHERUNG}" -eq 1 && "${NEUE_COMMITS}" -eq 1 ]]; then
    info "Sicherung"
    gelb "Vor einem Update mit Migration gehoert eine Sicherung davor — die Datenbank kommt"
    gelb "beim Zurueckrollen nicht mit. Fuer jede Instanz:"
    gelb "  sudo bash ${ZIEL}/scripts/instance.sh sichern"
    gelb "Mit --no-backup verschwindet dieser Hinweis, nicht das Risiko."
  fi

  info "Instanzen aktualisieren"
  bash "${ZIEL}/scripts/instance.sh" aktualisieren

  info "Erreichbarkeit"
  # **Von aussen ueber den Proxy, nicht ueber `docker ps`.** Ein Container kann laufen und
  # trotzdem unerreichbar sein — genau das war der Zustand nach einem `--force-recreate` des
  # Proxys am 2026-09-06.
  #
  # **Mit Geduld, und die ist nicht kosmetisch.** Ein frisch neu angelegter Frontend-Container
  # braucht ein paar Sekunden, bis er antwortet; wer sofort prueft, bekommt 502 und meldet
  # einen Fehlschlag fuer ein Update, das gelungen ist. Am 2026-09-06 zweimal genau so
  # passiert. Ein Befehl, der bei Erfolg Fehler meldet, wird beim dritten Mal nicht mehr
  # gelesen — und dann faellt der echte Fehlschlag auch nicht mehr auf.
  for versuch in $(seq 1 12); do
    if bash "${ZIEL}/scripts/instance.sh" pruefen; then exit 0; fi
    if [[ "${versuch}" -lt 12 ]]; then
      gelb "noch nicht erreichbar — weiter warten (${versuch}/12)"
      sleep 5
    fi
  done
  rot "Nach 60 s nicht erreichbar. Logs:  docker compose -p <instanz> logs --tail 50"
  exit 1
fi

# ── 7. Bauen ────────────────────────────────────────────────────────────────────
#
# Noch mit laufender Anlage: der Bau kostet beim ersten Mal Minuten, und die muessen
# niemanden etwas kosten. Erst danach wird angehalten.
# Die Build-Kennung (kurzer Git-Hash) geht als MOTHERPLANT_BUILD an den Container und steht
# neben der Versionsnummer im Tooltip des Systemzustands — so sieht man, welcher Stand laeuft.
MOTHERPLANT_BUILD="$(git_ rev-parse --short HEAD 2>/dev/null || true)"
export MOTHERPLANT_BUILD
info "Images bauen"
"${COMPOSE[@]}" build

# ── 8. Sicherung: eine kalte Kopie des Datenbank-Volumes ────────────────────────
#
# **Hier und nicht frueher, und auf dieser Ebene und keiner hoeheren.** Zwei Anlaeufe
# waren noetig, und beide sind lehrreich:
#
# 1. `scripts/backup.sh` scheiterte auf dem NUC mit
#    `column app_user.must_change_password does not exist`. Es liest die Tabellen ueber die
#    SQLAlchemy-Modelle, und die kannten die neue Spalte bereits, waehrend die Datenbank sie
#    noch nicht hatte. **Der Code ist dem Schema waehrend eines Updates immer voraus** —
#    das ist der Normalzustand, nicht die Ausnahme.
# 2. `pg_dump` ist unabhaengig von den Modellen, aber TimescaleDB warnt bei jedem Lauf ueber
#    zirkulaere Fremdschluessel in seinen eigenen Katalogtabellen; ein solcher Dump laesst
#    sich nicht ohne Weiteres zurueckspielen. Eine Sicherung, deren Rueckweg Fussnoten hat,
#    ist fuer den Zweck hier keine.
#
# Die Kopie des **Volumes** kennt weder Modelle noch Katalog. Sie ist byteweise das, was
# dort stand, und der Rueckweg ist ein Auspacken. Voraussetzung ist, dass Postgres dabei
# steht — deshalb wird der Stack vorher angehalten, und deshalb steht dieser Abschnitt
# **hinter** dem Bauen: die Minuten des Image-Baus laufen so noch mit laufender Anlage.
#
# Gesichert wird die Datenbank, nicht die Bilder: eine Migration fasst Bilder nicht an.
# `scripts/backup.sh` bleibt die vollstaendige, geprueft zurueckgespielte Sicherung fuer
# den Normalbetrieb.
if [[ "${SICHERUNG}" -eq 1 ]]; then
  info "Sicherung anlegen"
  SICHER_DIR="${SICHER_DIR:-${ZIEL}/.updates}"
  mkdir -p "${SICHER_DIR}"
  DB_VOLUME="$(docker inspect "$("${COMPOSE[@]}" ps -q db)" \
    --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}' \
    2>/dev/null || true)"
  if [[ -z "${DB_VOLUME}" ]]; then
    rot "Das Datenbank-Volume ist nicht zu finden — laeuft der Dienst?"
    rot "  ${COMPOSE[*]} ps db"
    rot "Mit --no-backup laesst sich das ueberspringen — dann ohne Netz."
    exit 1
  fi

  DATEI="${SICHER_DIR}/db-vor-$(date -u +%Y%m%dT%H%M%SZ).tgz"
  # Kalt, nicht im Betrieb: eine Kopie der Dateien einer laufenden Postgres waere ein
  # Zufallsbild mitten in einer Transaktion.
  "${COMPOSE[@]}" stop >/dev/null
  if docker run --rm -v "${DB_VOLUME}:/quelle:ro" -v "${SICHER_DIR}:/ziel" \
       alpine:3 tar czf "/ziel/$(basename "${DATEI}")" -C /quelle . 2>/dev/null \
     && [[ -s "${DATEI}" ]]; then
    gruen "$(du -h "${DATEI}" | cut -f1) nach ${DATEI}"
    printf '  Zurueck:  %s down && docker run --rm -v %s:/ziel -v %s:/quelle:ro \\\n' \
      "${COMPOSE[*]}" "${DB_VOLUME}" "${SICHER_DIR}"
    printf '              alpine:3 sh -c "rm -rf /ziel/* && tar xzf /quelle/%s -C /ziel"\n' \
      "$(basename "${DATEI}")"
  else
    rm -f "${DATEI}"
    rot "Die Sicherung ist fehlgeschlagen. Update abgebrochen — der Stack ist gestoppt."
    rot "Wieder hochfahren:  ${COMPOSE[*]} up -d"
    exit 1
  fi
fi

# ── 9. Starten — jetzt laufen die Migrationen ───────────────────────────────────
info "Stack starten"
"${COMPOSE[@]}" up -d

# ── 10. Warten ──────────────────────────────────────────────────────────────────
#
# Die Migrationen laufen jetzt, im Startvorgang des Backends. Wer hier nicht wartet,
# meldet „fertig", waehrend die Datenbank noch umgebaut wird.
info "Auf das Backend warten"
# **Derselbe veroeffentlichte Port, den diese Anlage tatsaechlich benutzt** (WP-487). Ist
# `docker-compose.edge-host.yml` aktiv (siehe `compose_dateien()` oben, dieselbe Bedingung:
# `STREAM_BACKEND_PORT` in der `.env`), ersetzt dessen `ports: !override` den von
# `docker-compose.yml` veroeffentlichten `BACKEND_PORT` vollstaendig durch
# `STREAM_BACKEND_PORT` — auf `BACKEND_PORT` antwortet danach niemand mehr. Ohne diese
# Unterscheidung wartete `update.sh` bei jeder ueber `scripts/instance.sh` eingerichteten
# Anlage garantiert 90 Sekunden auf den falschen Port und meldete einen Fehlschlag, obwohl
# das Backend laengst lief (Vorfall <user>@<cloud-host>, 2026-09-23).
if [[ -n "$(grep -E '^STREAM_BACKEND_PORT=' .env)" ]]; then
  PORT="$(grep -E '^STREAM_BACKEND_PORT=' .env | cut -d= -f2)"
else
  PORT="$(grep -E '^BACKEND_PORT=' .env | cut -d= -f2)"
fi
PORT="${PORT:-8000}"
# **Dieselbe Adresse, auf die `docker-compose.yml` den Port tatsaechlich published**
# (`${BIND_ADDRESS:-127.0.0.1}:${BACKEND_PORT:-8000}:8000`, WP-124). Ein fest
# verdrahtetes 127.0.0.1 haette hier bei jeder Anlage mit einer LAN-IP oder 0.0.0.0 als
# BIND_ADDRESS 90 Sekunden lang garantiert "Backend antwortet nicht" gemeldet, obwohl das
# Backend laengst lief — am 2026-09-12 an einem echten Hub aufgefallen (WP-287).
BIND="$(grep -E '^BIND_ADDRESS=' .env | cut -d= -f2)"
BIND="${BIND:-127.0.0.1}"
for versuch in $(seq 1 90); do
  if curl -fsS "http://${BIND}:${PORT}/health" >/dev/null 2>&1; then
    gruen "erreichbar nach ${versuch}s"
    break
  fi
  if [[ "${versuch}" -eq 90 ]]; then
    rot "Backend antwortet nach 90s nicht. Log:"
    "${COMPOSE[@]}" logs --tail 40 backend
    printf '\n'
    rot "Zurueck auf den vorherigen Stand:"
    rot "  git reset --hard ${VORHER} && bash scripts/update.sh --no-backup"
    rot "Achtung: eine bereits gelaufene Migration nimmt das nicht zurueck — dafuer ist"
    rot "die Sicherung aus Schritt 8 da."
    exit 1
  fi
  sleep 1
done

# ── 11. Stammdaten ───────────────────────────────────────────────────────────────
#
# Idempotent (core/seed.py). Gebraucht wird das, weil ein Update neue Sensor-Typen oder
# Phasen-Vorlagen mitbringen kann — die stehen im Code, nicht in einer Migration.
info "Stammdaten abgleichen"
"${COMPOSE[@]}" exec -T backend python -m core.seed
gruen "ok"

# ── 12. Was ist daraus geworden ──────────────────────────────────────────────────
info "Zustand"
curl -fsS "http://${BIND}:${PORT}/health" \
  | sed 's/,"/,\n  "/g' | grep -E '"(status|mode|require_auth|require_node_token)"' | head -5 \
  || true

cat <<ENDE

$(gruen '✓ Update fertig')

  Von            ${VORHER:0:7}
  Auf            $(git_ rev-parse --short HEAD)
  Zweig          ${ZWEIG}
  TLS-Proxy      ${MIT_TLS}

ENDE

if [[ -n "${FEHLEND}" ]]; then
  gelb "Nicht vergessen: die oben genannten Schluessel fehlen weiterhin in der .env."
  gelb "Nach dem Eintragen:  docker compose -f ${COMPOSE_DATEI} up -d"
fi

}

haupt "$@"
