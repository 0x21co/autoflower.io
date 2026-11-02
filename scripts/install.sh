#!/usr/bin/env bash
# AutoFlower auf einem nackten Debian oder Ubuntu aufsetzen (WP-110, WP-124).
#
# Gedacht fuer einen frischen Server — Hetzner, Proxmox-VM, Raspberry Pi, egal —, auf dem
# ausser dem Grundsystem nichts laeuft. Es installiert Docker, holt das Repository, erzeugt
# eine `.env` mit **zufaelligen** Passwoertern, legt Zertifikate an, baut die Images,
# faehrt den Stack hoch und spielt die Stammdaten ein.
#
#   sudo bash scripts/install.sh                     # aus einem Klon heraus
#   curl -fsSL <raw-url>/scripts/install.sh | sudo bash   # ohne Klon
#
# **`--cloud` setzt stattdessen eine Kundenmaschine auf** (ADR-0025, WP-185): Pakete,
# Docker, Repository und den Kantenproxy — aber **keine Anlage**. Auf einer Cloud-Maschine
# gibt es keine, sondern beliebig viele, und jede entsteht einzeln mit
# `scripts/instance.sh anlegen`.
#
#   sudo bash scripts/install.sh --cloud
#
# **Was es bewusst NICHT tut: den Server ins Internet oeffnen.** Am Ende laeuft alles auf
# 127.0.0.1 und im lokalen Netz. Wie der Zugang von aussen aussehen soll — VPN
# (WireGuard/Tailscale) oder oeffentlich mit TLS und Firewall —, ist eine
# Sicherheitsentscheidung, die niemand fuer den Betreiber treffen sollte; der letzte
# Abschnitt der Ausgabe nennt beide Wege mit ihren Folgen.
#
# **Idempotent:** ein zweiter Lauf ueberschreibt keine vorhandene `.env` und keine
# vorhandenen Zertifikate. Wer neu anfangen will, loescht sie vorher von Hand.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/0x21co/autoflower.io.git}"
ZIEL="${ZIEL:-/opt/motherplant}"
ZEITZONE="${ZEITZONE:-Europe/Berlin}"

# **Zwei Rollen, ein Skript.** Die ersten drei Schritte sind fuer beide dieselben; ein
# zweites Skript daneben waere eine zweite Docker-Installation, die auseinanderlaeuft —
# und die Docker-Quelle hat schon einmal einen Nachmittag gekostet (WP-124, Debian statt
# Ubuntu).
ROLLE=hub
[[ "${1:-}" == "--cloud" ]] && ROLLE=cloud

rot()  { printf '\033[31m%s\033[0m\n' "$*"; }
gruen(){ printf '\033[32m%s\033[0m\n' "$*"; }
gelb() { printf '\033[33m%s\033[0m\n' "$*"; }
info() { printf '\n\033[1m── %s\033[0m\n' "$*"; }

if [[ "${EUID}" -ne 0 ]]; then
  rot "Bitte als root ausfuehren (sudo bash scripts/install.sh)."
  exit 1
fi

# ── 1. Grundpakete ──────────────────────────────────────────────────────────────
info "Grundpakete"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
# `openssl` fuer die Zertifikate und die Passwoerter, `git` zum Holen, `ca-certificates`
# und `curl` fuer Dockers Paketquelle.
apt-get install -y -qq --no-install-recommends \
  ca-certificates curl git openssl >/dev/null
gruen "ok"

# ── 2. Docker ───────────────────────────────────────────────────────────────────
#
# Aus Dockers eigener Paketquelle, nicht aus Debian: die Debian-Version ist regelmaessig
# zu alt fuer `docker compose` (v2 als Plugin), und genau das braucht dieses Projekt.
info "Docker"
if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
  gruen "schon vorhanden ($(docker --version))"
else
  # **Debian oder Ubuntu — das ist nicht dieselbe Paketquelle.** Bis WP-124 stand hier
  # fest `linux/debian`; auf einem Ubuntu-Server ergab das `.../linux/debian resolute`,
  # eine Suite, die es dort nicht gibt, und `apt-get update` brach ab. Der erste Hetzner-
  # Server war ein Ubuntu — die Vorgabe des Anbieters, nicht die Wahl des Betreibers.
  # Deshalb kommt die Quelle jetzt aus `ID`/`ID_LIKE`, nicht aus einer Annahme.
  . /etc/os-release
  case "${ID}" in
    debian|ubuntu) DISTRO="${ID}" ;;
    *)             case " ${ID_LIKE:-} " in
                     *" ubuntu "*) DISTRO=ubuntu ;;
                     *" debian "*) DISTRO=debian ;;
                     *) rot "Unbekannte Distribution '${ID}'. Docker bitte von Hand installieren:"
                        rot "  https://docs.docker.com/engine/install/"
                        exit 1 ;;
                   esac ;;
  esac
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL "https://download.docker.com/linux/${DISTRO}/gpg" \
    -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
https://download.docker.com/linux/${DISTRO} ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends \
    docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin >/dev/null
  systemctl enable --now docker >/dev/null 2>&1 || true
  gruen "installiert ($(docker --version))"
fi

# ── 3. Repository ───────────────────────────────────────────────────────────────
info "Repository"
if [[ -d "${ZIEL}/.git" ]]; then
  git -C "${ZIEL}" pull --ff-only
  gruen "aktualisiert: ${ZIEL}"
elif [[ -f "$(dirname "${BASH_SOURCE[0]}")/../docker/docker-compose.yml" ]]; then
  # Aus einem vorhandenen Klon heraus gestartet — dann ist der Klon das Ziel.
  ZIEL="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  gruen "vorhandener Klon: ${ZIEL}"
else
  git clone --depth 1 "${REPO_URL}" "${ZIEL}"
  gruen "geklont nach ${ZIEL}"
fi
cd "${ZIEL}"

# ── 3b. Cloud-Maschine: hier ist Schluss ────────────────────────────────────────
#
# **Auf einer Kundenmaschine gibt es keine Anlage.** Alles ab Schritt 4 legt genau eine an
# — `.env`, Zertifikate der Haus-CA, Stammdaten, ein erster Owner. Nichts davon gehoert
# hierher: eine Cloud-Maschine traegt beliebig viele Instanzen, jede mit eigener `.env`
# und eigenem Zugang, und jede entsteht mit `scripts/instance.sh anlegen`.
#
# Was sie stattdessen braucht, ist der **Kantenproxy** — und zwar bevor die erste Instanz
# angelegt wird: das Zertifikat entsteht, waehrend er laeuft, denn Let's Encrypt holt eine
# Datei ueber Port 80 ab. Henne und Ei, und die Henne ist der Proxy.
if [[ "${ROLLE}" == "cloud" ]]; then
  info "Kantenproxy"
  docker compose -p motherplant-edge -f docker/proxy/docker-compose.yml up -d
  gruen "laeuft auf 80 und 443"

  # **Ein Neustart dieser Maschine sollte den Kantenproxy von selbst wiederbringen —
  # und wieder in jedes Instanznetz haengen** (WP-279, derselbe Wurzelgrund wie WP-277
  # fuer den lokalen Standardweg, hier fuer die Cloud-Rolle nachgetragen). Ohne die
  # Unit unten kaeme der Proxy zwar per `restart: unless-stopped` zurueck, haenge aber
  # in keinem Instanznetz (kein `networks:` in `docker/proxy/docker-compose.yml`,
  # Absicht) — jede Kundeninstanz waere unerreichbar, bis jemand von Hand
  # `instance.sh heilen` aufruft.
  info "systemd-Unit fuer den Kantenproxy"
  source "$(dirname "${BASH_SOURCE[0]}")/lib/systemd_unit.sh"
  motherplant_edge_heal_unit_einrichten "${ZIEL}"
  gruen "motherplant-edge-heal.service eingerichtet und aktiviert"

  cat <<ENDE

$(gruen '✓ Kundenmaschine steht')

$(printf '\033[1m%s\033[0m' 'Was jetzt noch zu tun ist:')

  1. FIREWALL. In der **Hetzner Cloud Firewall**, nicht auf der Maschine: 22, 80, 443
     und je Instanz ein MQTT-TLS-Port ab 8883. Sonst nichts.

     **`ufw` ist hier kein Ersatz, sondern eine Falle:** Docker schreibt seine
     Weiterleitungen direkt als DNAT in nftables, und die greifen **vor** den
     ufw-Regeln. Der Port ist dann offen, waehrend `ufw status` "deny" meldet.

  2. DNS. Je Kunde ein A-Record auf diese Maschine, nach dem Muster
     site-001.motherplant.io — hochgezaehlt (ADR-0025).

  3. Die erste Instanz:

       sudo bash scripts/instance.sh anlegen site-001 site-001.motherplant.io <e-mail>

  4. Einen Cronjob fuer die Ueberwachung:

       */10 * * * * cd ${ZIEL} && bash scripts/instance.sh pruefen

$(printf '\033[1m%s\033[0m' 'Was hier NICHT laeuft und auch nicht soll:')

  Eine Anlage. Diese Maschine traegt nur den Proxy; jede Kundeninstanz ist ein eigenes
  Compose-Projekt mit eigener Datenbank, eigenem Broker und eigenem Netz.

ENDE
  exit 0
fi

# ── 3c. Netzwerkadresse ──────────────────────────────────────────────────────────
#
# **Einmal ermittelt, dreimal gebraucht** (WP-259): fuer das Zertifikat (SAN), fuer
# `MQTT_TLS_BIND` und fuer die Abschlussmeldung. Vorher stand dieselbe Berechnung an
# zwei Stellen getrennt — mit dem Risiko, dass Zertifikat und Bindeadresse einmal
# auseinanderlaufen und der TLS-Handshake an einem Namen scheitert, der nicht im
# Zertifikat steht.
LAN_IP="$(hostname -I | awk '{print $1}')"

# ── 4. .env ─────────────────────────────────────────────────────────────────────
#
# **Zufaellige Passwoerter, nicht die Beispielwerte.** `.env.example` traegt `change-me`
# — genau das bleibt sonst stehen, und auf einem Server im Rechenzentrum ist das der
# Unterschied zwischen "eingerichtet" und "offen".
info ".env"
if [[ -f .env ]]; then
  gruen "vorhanden — unveraendert gelassen"
  # **Die Rechte werden geprueft, nicht geaendert.** Ein zweiter Lauf fasst eine
  # vorhandene `.env` nicht an — das ist die Zusage im Kopf dieses Skripts, und sie gilt
  # auch fuer die Rechte. Gemeldet wird trotzdem: in der Datei stehen
  # Datenbankpasswort, Broker-Passwort und API-Schluessel, und auf einer Maschine mit
  # mehreren Instanzen liest sie sonst jeder Benutzer (WP-183b).
  if [[ "$(stat -c '%a' .env)" != "600" ]]; then
    rot ".env ist $(stat -c '%a' .env), nicht 600 — in ihr stehen alle Passwoerter."
    echo "  chmod 600 .env"
  fi
else
  geheim() { openssl rand -base64 24 | tr -d '/+=' | head -c 24; }
  cp .env.example .env
  sed -i \
    -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(geheim)/" \
    -e "s/^MOTHERPLANT_MODE=.*/MOTHERPLANT_MODE=LOCAL/" \
    -e "s|^MOTHERPLANT_TIMEZONE=.*|MOTHERPLANT_TIMEZONE=${ZEITZONE}|" \
    -e "s/^MOTHERPLANT_REQUIRE_AUTH=.*/MOTHERPLANT_REQUIRE_AUTH=true/" \
    -e "s/^MOTHERPLANT_REQUIRE_NODE_TOKEN=.*/MOTHERPLANT_REQUIRE_NODE_TOKEN=true/" \
    -e "s/^BACKEND_TARGET=.*/BACKEND_TARGET=prod/" \
    .env
  # MQTT_PASSWORD steht auskommentiert in der Vorlage — gesetzt schaltet der Broker
  # `allow_anonymous` ab (docker/mosquitto/entrypoint.sh).
  printf '\nMQTT_PASSWORD=%s\n' "$(geheim)" >> .env
  # **Der erste Zugang** (WP-124). Ohne ihn gilt die offene Erstanlage: die Oberflaeche
  # laesst jeden einen Owner anlegen, solange keiner da ist. Im Heimnetz ist das bequem;
  # auf einem Server mit oeffentlicher Adresse wird owner, wer zuerst hinsieht. Ein festes
  # Passwort im Repository verbietet §58 und waere ohnehin schlimmer — es stuende in jeder
  # Installation dieser Software. Also eines je Anlage, einmal genannt, danach zu wechseln.
  sed -i "s/^MOTHERPLANT_INITIAL_OWNER_PASSWORD=.*/MOTHERPLANT_INITIAL_OWNER_PASSWORD=$(geheim)/" .env

  # **Knoten muessen den Broker erreichen, ohne dass danach noch jemand von Hand in der
  # `.env` nacharbeitet** (WP-259, Benutzerauftrag: "als Endkunde nichts machen muessen").
  # `BIND_ADDRESS` bleibt an Loopback — Postgres, API und Klartext-MQTT sind davon nicht
  # betroffen. Nur der ohnehin TLS- und passwortgeschuetzte Broker-Port zieht auf die
  # tatsaechliche LAN-Adresse; dieselbe Abwaegung, die `docs/BETRIEB.md` §4.2 fuer den
  # manuellen Weg beschreibt, hier nur automatisch statt von Hand.
  #
  # **Fragt nur, wenn ueberhaupt ein Terminal am anderen Ende von stdin haengt.** Bei
  # `curl -fsSL ... | sudo bash` ist stdin die Pipe mit dem Skript selbst — eine Frage
  # dort haette entweder fuer immer gewartet oder den naechsten Skriptbefehl als Antwort
  # gelesen. Ohne Terminal gilt die Vorgabe "ja": genau das ist der Zweck dieses
  # Arbeitspakets — eine lokale Erstinstallation, die danach Knoten annimmt, ganz ohne
  # Nacharbeit.
  antwort="j"
  if [[ -t 0 ]]; then
    echo
    read -r -p "ESP32-Knoten aus dem lokalen Netzwerk sollen sich mit dieser Anlage verbinden können (LAN-IP ${LAN_IP:-unbekannt}, TLS-Port 8883)? [J/n] " antwort || antwort="j"
  fi
  case "${antwort,,}" in
    n | nein | no)
      gelb "  MQTT bleibt auf 127.0.0.1 — Knoten im LAN erreichen den Broker vorerst nicht."
      gelb "  Nachtragen: docs/BETRIEB.md, Abschnitt 4.2."
      ;;
    *)
      if [[ -n "${LAN_IP}" ]]; then
        sed -i "s/^MQTT_TLS_BIND=.*/MQTT_TLS_BIND=${LAN_IP}/" .env
      else
        gelb "  Keine LAN-IP gefunden — MQTT_TLS_BIND bleibt auf 127.0.0.1."
        gelb "  Nachtragen: docs/BETRIEB.md, Abschnitt 4.2."
      fi
      ;;
  esac

  # **600, nicht 644.** `cp` uebernimmt die Rechte der Vorlage, und `.env.example` ist
  # lesbar fuer alle — sie enthaelt ja nur Beispiele. Die Kopie enthaelt Geheimnisse.
  chmod 600 .env
  gruen "erzeugt, mit zufaelligen Passwoertern, nur fuer den Besitzer lesbar"
  echo "  MODE=LOCAL · Anmeldepflicht an · Node-Tokens an · Broker mit Passwort"
fi

# **Der Verweis, ohne den die Datei oben wirkungslos waere** (WP-123). Compose sucht die
# `.env` im Ordner der Compose-Datei, also in `docker/` — nicht hier in der Wurzel, wo
# sie liegt. Fehlt der Verweis, faellt jeder `${VAR:-vorgabe}`-Ausdruck auf seine Vorgabe
# zurueck: der Server liefe mit `POSTGRES_PASSWORD=motherplant`, ohne Anmeldepflicht und
# ohne Node-Tokens — also mit dem genauen Gegenteil dessen, was drei Zeilen darueber
# zugesagt wird.
#
# Er liegt im Repository und ist hier nur die Absicherung fuer den Fall, dass jemand ohne
# Git arbeitet oder ihn versehentlich entfernt hat.
[[ -L docker/.env || -f docker/.env ]] || ln -s ../.env docker/.env

# ── 5. Zertifikate ──────────────────────────────────────────────────────────────
#
# Eine kleine eigene CA (scripts/certs.sh). Gebraucht fuer MQTT ueber TLS und den
# TLS-Proxy; erzeugt wird sie immer, eingeschaltet wird TLS erst beim Zugangs-Schritt.
#
# **Dieselbe `LAN_IP` wie oben bei `MQTT_TLS_BIND`** — nicht zweimal getrennt ermittelt.
# Sonst koennte der Bind auf eine Adresse zeigen, die im Zertifikat gar nicht steht, und
# der TLS-Handshake schluege fehl, ohne dass der Grund aus der Fehlermeldung hervorgeht.
info "Zertifikate"
if [[ -f certs/ca.crt ]]; then
  gruen "vorhanden — unveraendert gelassen"
else
  HOSTS="${HOSTS:-$(hostname -f 2>/dev/null || hostname),${LAN_IP}}" \
    bash scripts/certs.sh
  gruen "erzeugt in certs/"
fi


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
  # ADR-0031, Nachtrag WP-485) — dieselbe Erkennung wie in `update.sh`, siehe dort fuer
  # die Begruendung und den Vorfall, der sie ausgeloest hat.
  if [[ -n "${env_datei}" ]] && grep -qE '^STREAM_BACKEND_PORT=' "${env_datei}"; then
    dateien+=(-f docker/docker-compose.edge-host.yml)
  fi
  printf '%s\n' "${dateien[@]}"
}

mapfile -t COMPOSE_DATEIEN < <(compose_dateien "${ZIEL}")
COMPOSE=(docker compose "${COMPOSE_DATEIEN[@]}")

# ── 6. Bauen und starten ────────────────────────────────────────────────────────
if [[ ${#COMPOSE_DATEIEN[@]} -gt 2 ]]; then
  gruen "Produktivfassung: ohne Quell-Mounts, Oberflaeche als fertiger Build."
  # **Der Satz, an den sich sonst niemand erinnert.** Im prod-Ziel laeuft das Backend als
  # `motherplant` (uid 10001) und kann keine Geraetedatei anlegen — `os.mknod` braucht
  # CAP_MKNOD (WP-092). Eine USB-Kamera und ein Board am Kabel des **Hubs** fallen damit
  # aus. Das gehoert hierhin und nicht nur in die Betriebsanleitung: gelesen wird es beim
  # Aufsetzen, nicht danach.
  gelb "Achtung: in dieser Fassung erreicht der Hub keine USB-Kamera und kein ESP32-Board"
  gelb "am eigenen Kabel (WP-092 offen). Wer das braucht, setzt BACKEND_TARGET=dev in der"
  gelb ".env und laesst update.sh laufen — mit dem Preis, dass die Quell-Mounts zurueckkommen."
else
  gelb "Entwicklungsfassung: der Code kommt aus diesem Verzeichnis, nicht aus dem Image."
  gelb "Ein 'git checkout' aendert damit das Verhalten der laufenden Anlage."
  gelb "Dafuer erreicht der Hub USB-Kamera und Boards am eigenen Kabel."
fi

info "Images bauen (dauert beim ersten Mal einige Minuten)"
"${COMPOSE[@]}" build

info "Stack starten"
"${COMPOSE[@]}" up -d

# Das Backend migriert beim Start selbst (ADR-0023) — hier wird nur gewartet, bis es
# antwortet, statt blind weiterzulaufen.
info "Auf das Backend warten"
# **Dieselbe Adresse, auf die docker-compose.yml den Port tatsaechlich published**
# (`${BIND_ADDRESS:-127.0.0.1}:${BACKEND_PORT:-8000}:8000`, WP-124) — ein fest
# verdrahtetes 127.0.0.1 liefe bei jeder Anlage mit einer LAN-IP oder 0.0.0.0 als
# BIND_ADDRESS in ein garantiertes Timeout, obwohl das Backend laengst antwortet
# (WP-287, an einem echten Hub mit derselben Ursache in scripts/update.sh gefunden).
# Dieselbe Ausnahme wie in `scripts/update.sh` (WP-487): ist `docker-compose.edge-host.yml`
# aktiv (`STREAM_BACKEND_PORT` in der `.env`, von `scripts/instance.sh` gesetzt), ersetzt
# dessen `ports: !override` den hier sonst veroeffentlichten `BACKEND_PORT` vollstaendig.
if [[ -n "$(grep -E '^STREAM_BACKEND_PORT=' .env)" ]]; then
  WARTE_PORT="$(grep -E '^STREAM_BACKEND_PORT=' .env | cut -d= -f2)"
else
  WARTE_PORT="$(grep -E '^BACKEND_PORT=' .env | cut -d= -f2)"
fi
WARTE_PORT="${WARTE_PORT:-8000}"
WARTE_BIND="$(grep -E '^BIND_ADDRESS=' .env | cut -d= -f2)"
WARTE_BIND="${WARTE_BIND:-127.0.0.1}"
for versuch in $(seq 1 60); do
  if curl -fsS "http://${WARTE_BIND}:${WARTE_PORT}/health" \
     >/dev/null 2>&1; then
    gruen "erreichbar nach ${versuch}s"
    break
  fi
  if [[ "${versuch}" -eq 60 ]]; then
    rot "Backend antwortet nach 60s nicht. Log:"
    "${COMPOSE[@]}" logs --tail 40 backend
    exit 1
  fi
  sleep 1
done

# ── 7. Stammdaten ───────────────────────────────────────────────────────────────
#
# Sensor-Typen und die mitgelieferten Phasen-Vorlagen. Idempotent (core/seed.py) — ein
# zweiter Lauf legt nichts doppelt an.
info "Stammdaten einspielen"
"${COMPOSE[@]}" exec -T backend python -m core.seed
gruen "ok"

# ── 7b. systemd-Unit ─────────────────────────────────────────────────────────────
#
# **Ein Neustart des Hosts sollte den Stack von selbst wiederbringen** (WP-277). Docker
# startet Container mit `restart: unless-stopped` zwar automatisch neu, prueft dabei
# aber keine `depends_on`/Health-Reihenfolge — das ist eine Eigenschaft von
# `docker compose up`, nicht der Restart-Policy einzelner Container. Beim echten
# Vorfall, der diese Zeilen ausgeloest hat, versuchte sich das Backend mit `db` zu
# verbinden, bevor Dockers eigene DNS-Aufloesung im Compose-Netz bereit war, blieb auf
# "Exited" stehen und kam nicht mehr hoch.
info "systemd-Unit fuer den Compose-Stack"
source "$(dirname "${BASH_SOURCE[0]}")/lib/systemd_unit.sh"
motherplant_compose_unit_einrichten "${ZIEL}"
gruen "motherplant-compose.service eingerichtet und aktiviert"

# **USB-Datentraeger fuer Backups** (WP-463b): Host-Dienst, nur auf der lokalen Anlage.
info "USB-Dienst fuer Backups"
motherplant_usb_agent_einrichten "${ZIEL}"
gruen "motherplant-usb-agent.service eingerichtet und aktiviert"

# ── 8. Was jetzt noch fehlt ─────────────────────────────────────────────────────
BACKEND_PORT="$(grep -E '^BACKEND_PORT=' .env | cut -d= -f2)"
FRONTEND_PORT="$(grep -E '^FRONTEND_PORT=' .env | cut -d= -f2)"
OWNER_NAME="$(grep -E '^MOTHERPLANT_INITIAL_OWNER_NAME=' .env | cut -d= -f2)"
OWNER_PASS="$(grep -E '^MOTHERPLANT_INITIAL_OWNER_PASSWORD=' .env | cut -d= -f2)"
# **Aus der tatsaechlichen `.env` gelesen, nicht aus der Entscheidung von oben.** Bei
# einem zweiten Lauf (idempotent, `.env` bleibt unangetastet) lief die Frage aus Schritt 4
# gar nicht erst — dieser Block gilt aber bei jedem Lauf und muss den wirklichen Stand
# zeigen, nicht nur den einer frischen Installation.
MQTT_TLS_BIND_WERT="$(grep -E '^MQTT_TLS_BIND=' .env | cut -d= -f2)"
MQTT_TLS_PORT_WERT="$(grep -E '^MQTT_TLS_PORT=' .env | cut -d= -f2)"

# **Tatsaechlicher Wert, nicht die WP-124-Vorgabe angenommen** (WP-287): eine Anlage mit
# `BIND_ADDRESS=0.0.0.0` oder einer LAN-IP in der .env published Oberflaeche und API dort,
# nicht auf 127.0.0.1 — ein hartes 127.0.0.1 in diesem Protokoll waere schlicht falsch und
# fuehrte in einen SSH-Tunnel, den diese Anlage gar nicht braucht.
BIND_ADDRESS_WERT="$(grep -E '^BIND_ADDRESS=' .env | cut -d= -f2)"
BIND_ADDRESS_WERT="${BIND_ADDRESS_WERT:-127.0.0.1}"
if [[ "${BIND_ADDRESS_WERT}" == "127.0.0.1" ]]; then
  ZUGRIFF_HINWEIS="$(cat <<EOD
  **Nur ueber 127.0.0.1** — seit WP-124 haengen Oberflaeche, API, Datenbank und
  Klartext-MQTT an der Loopback-Adresse (BIND_ADDRESS in der .env). Von einem anderen
  Rechner aus geht es per SSH-Tunnel:

     ssh -N -L ${FRONTEND_PORT}:127.0.0.1:${FRONTEND_PORT} <benutzer>@${LAN_IP}
EOD
)"
else
  ZUGRIFF_HINWEIS="$(cat <<EOD
  Erreichbar unter ${BIND_ADDRESS_WERT} — nicht auf 127.0.0.1 beschraenkt
  (BIND_ADDRESS in der .env). Kein SSH-Tunnel noetig; pruefe, falls das nicht bewusst so
  eingerichtet wurde.
EOD
)"
fi

cat <<ENDE

$(gruen '✓ Installation fertig')

  Oberflaeche   http://${BIND_ADDRESS_WERT}:${FRONTEND_PORT}
  API           http://${BIND_ADDRESS_WERT}:${BACKEND_PORT}/docs
  Verzeichnis   ${ZIEL}

${ZUGRIFF_HINWEIS}

$(printf '\033[1m%s\033[0m' 'Deine Zugangsdaten — sie stehen hier zum einzigen Mal:')

  Benutzer      ${OWNER_NAME}
  Passwort      ${OWNER_PASS}

  Beim ersten Anmelden verlangt die Anlage ein eigenes Passwort, und bis dahin beantwortet
  sie nichts anderes. Das ist kein Schikane-Dialog: dieses Passwort steht im Klartext in
  der .env und in diesem Protokoll — es ist ein Einmalschluessel.

$(printf '\033[1m%s\033[0m' 'ESP32-Knoten im lokalen Netzwerk:')
ENDE

if [[ -n "${MQTT_TLS_BIND_WERT}" && "${MQTT_TLS_BIND_WERT}" != "127.0.0.1" ]]; then
  cat <<ENDE
  $(gruen "✓ bereit") — der Broker nimmt TLS-Verbindungen unter ${MQTT_TLS_BIND_WERT}:${MQTT_TLS_PORT_WERT} an.
  Auf jedem Node ueber die serielle Konsole (kein Neuflashen noetig):

     SET mqtt.host ${MQTT_TLS_BIND_WERT}
     SET mqtt.port ${MQTT_TLS_PORT_WERT}
     SET mqtt.tls 1
     SET mqtt.ca <Inhalt von ${ZIEL}/certs/ca.crt einfuegen>
     SET mqtt.user <MQTT_USERNAME aus der .env>
     SET mqtt.password <MQTT_PASSWORD aus der .env>
     SAVE
     REBOOT

  Pruefen:
     docker compose -f docker/docker-compose.yml exec mqtt \\
       mosquitto_pub -h localhost -p 8883 --cafile /mosquitto/certs/ca.crt -t test/tls -m hallo
ENDE
else
  cat <<ENDE
  Noch nicht erreichbar — der Broker haengt an 127.0.0.1. Nachtragen:
     sudoedit .env   # MQTT_TLS_BIND auf die LAN-Adresse dieses Hosts setzen
     docker compose -f docker/docker-compose.yml up -d
  Details: docs/BETRIEB.md, Abschnitt 4.2.
ENDE
fi

cat <<ENDE

$(printf '\033[1m%s\033[0m' 'Zwei Schritte, die nur du machen kannst:')

  1. ANMELDEN UND PASSWORT WECHSELN. Danach jederzeit unter Einrichtung → System.

  2. GROW UND SENSOREN ANLEGEN — Einrichtung → Grow, dann Hardware.

$(printf '\033[1m%s\033[0m' 'Zugang von ausserhalb des eigenen Netzes (optional):')

  Im Moment ist nichts ins Internet geoeffnet, und das ist Absicht — nur das lokale Netz
  wurde oben freigegeben. Zwei Wege, falls doch gebraucht:

     a) VPN (WireGuard/Tailscale) — empfohlen. Nichts liegt oeffentlich, weder die
        Oberflaeche noch der Broker. Ein ESP32 braucht dafuer entweder WireGuard-
        Firmware oder einen lokalen Gateway im selben Netz.

     b) Oeffentlich mit TLS — ein Befehl (WP-124):

           sudo bash scripts/tls.sh <domain> <e-mail>

        Er holt ein Zertifikat von Let's Encrypt, stellt den Proxy darauf um, setzt das
        Sitzungscookie auf `Secure` und laesst es sich selbst erneuern. Offen nach aussen
        sind danach nur 80 und 443; alles andere bleibt auf 127.0.0.1 bzw. der LAN-Adresse.

        Fuer Nodes ausserhalb des eigenen Netzes zusaetzlich: `MQTT_TLS_BIND=0.0.0.0` in
        der .env (die Nodes selbst sind schon eingerichtet, s. o.).

$(printf '\033[1m%s\033[0m' 'Nur falls spaeter doch Aktoren dazukommen:')

  WP-079 ist offen — die Hoechstlaufzeit schaltet nichts ab, sondern blockiert nur den
  naechsten Schaltwunsch; eine eingeschaltete Pumpe liefe unbegrenzt weiter. Fuer eine
  reine Ueberwachungsinstallation ohne eigene Aktoren ist das ohne Bedeutung. Wer
  Geraete anschliesst, behebt es vorher.

$(printf '\033[1m%s\033[0m' 'Kamera auf diesem Host?')

  Der v4l2-Treiber liest /dev/video* **auf dem Hub-Rechner**. Auf einem Server im
  Rechenzentrum gibt es keine USB-Kamera — Bildauswertung braucht dort entweder eine
  IP-Kamera (Treiber existiert noch nicht) oder einen kleinen Erfassungsdienst vor Ort.
  Ausserdem: mit BACKEND_TARGET=prod laeuft der Hub als Nutzer ohne Recht, Geraeteknoten
  anzulegen (WP-092) — auf einem Rechner MIT Kamera vorher auf dev stellen.

ENDE
