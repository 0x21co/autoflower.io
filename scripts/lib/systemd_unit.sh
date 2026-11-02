#!/usr/bin/env bash
# Gemeinsame Logik fuer die systemd-Unit des lokalen Compose-Stacks (WP-277).
#
# **Warum eine eigene Datei statt Code in install.sh.** Zwei Stellen muessen dieselbe
# Unit schreiben koennen: `scripts/install.sh` bei der Erstinstallation, und
# `scripts/tls.sh`, weil das nachtraegliche Einschalten von TLS `PUBLIC_HOSTNAME` setzt
# und die Unit danach `--profile tls` mitfuehren muss — sonst startet der Proxy nach dem
# naechsten Neustart nicht mit, obwohl er inzwischen gebraucht wird. Zwei getrennte
# Kopien dieser Logik waeren genau das Muster, das in diesem Projekt schon mehrfach
# auseinandergelaufen ist (vgl. `firmware_publish.py`/`core/seed.py`).
#
# `motherplant_compose_unit_inhalt()` ist reine Textausgabe ohne Seiteneffekt — testbar
# ohne root und ohne laufendes systemd (`scripts/systemd_unit_check.py`).
# `motherplant_compose_unit_einrichten()` schreibt die Datei und aktiviert sie; das
# braucht root und wird nur von install.sh/tls.sh aufgerufen.

motherplant_compose_unit_inhalt() {
  local ziel="$1"
  local env_datei="${ziel}/.env"

  local dateien=("${ziel}/docker/docker-compose.yml")
  # **Dieselbe Bedingung wie install.sh::compose_dateien()** — abgeleitet aus
  # BACKEND_TARGET, nicht als eigener Schalter, aus demselben Grund wie dort: eine
  # zweite, unabhaengig gepflegte Kopie dieser Entscheidung koennte auseinanderlaufen.
  if grep -qE '^BACKEND_TARGET=prod[[:space:]]*$' "${env_datei}"; then
    dateien+=("${ziel}/docker/docker-compose.prod.yml")
  fi
  # **Dieselbe Bedingung wie install.sh/update.sh::compose_dateien()** fuer die
  # Live-Ansicht der Kamera an einem schon laufenden nginx auf dem Host (WP-485) — aus
  # demselben Grund wie oben nicht unabhaengig gepflegt.
  if grep -qE '^STREAM_BACKEND_PORT=' "${env_datei}"; then
    dateien+=("${ziel}/docker/docker-compose.edge-host.yml")
  fi

  local compose_flags=()
  local datei
  for datei in "${dateien[@]}"; do
    compose_flags+=(-f "${datei}")
  done
  # **TLS nur, wenn tatsaechlich eingerichtet.** PUBLIC_HOSTNAME setzt ausschliesslich
  # scripts/tls.sh, nachdem der Proxy mit echtem Zertifikat lief — vorher existiert der
  # `tls`-Dienst im Compose-Profil gar nicht sinnvoll (kein Zertifikat).
  if grep -qE '^PUBLIC_HOSTNAME=.+' "${env_datei}"; then
    compose_flags+=(--profile tls)
  fi

  local befehl="/usr/bin/docker compose -p motherplant --env-file ${env_datei} ${compose_flags[*]}"

  cat <<EINHEIT
[Unit]
Description=AutoFlower Compose-Stack (${ziel})
Documentation=https://github.com/0x21co/autoflower.io/blob/main/docs/BETRIEB.md
After=docker.service network-online.target
Wants=network-online.target
Requires=docker.service
# **Kein Startlimit** (WP-459). Ohne diese Zeile gibt systemd nach 5 Versuchen in 10 s
# endgueltig auf — genau in der Lage, in der die Wiederholung unten gebraucht wird.
StartLimitIntervalSec=0

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=${ziel}
TimeoutStartSec=200
ExecStart=${befehl} up -d --wait --wait-timeout 180
ExecStop=${befehl} down
# **Wiederholen, bis das Netz da ist** (WP-459). Beobachtet am 2026-09-20 auf dem Hub:
# Docker startete 5,3 s nach dem Boot, das WLAN assoziierte erst nach 8,0 s. Das Backend
# konnte den Datenbank-Host nicht aufloesen ("Temporary failure in name resolution"),
# blieb in der Neustart-Schleife, "up -d --wait" meldete "container is unhealthy" — und
# die Unit stand danach auf "failed", obwohl ein einziger spaeterer Versuch genuegt
# haette. Der Stack blieb so nach jedem Reboot unten, bis jemand von Hand nachhalf.
#
# "network-online.target" allein reicht dafuer nicht: auf diesem Host ist kein
# Wait-Online-Dienst aktiv, das Ziel wartet also faktisch nicht. Die Wiederholung ist
# der belastbare Teil, die Ordnung oben nur die guenstigere Reihenfolge.
#
# "oneshot" beendet sich nach Erfolg regulaer; "on-failure" greift deshalb nur im
# Fehlerfall und laeuft nicht dauerhaft mit.
Restart=on-failure
RestartSec=15

[Install]
WantedBy=multi-user.target
EINHEIT
}

# Schreibt die Unit-Datei, laedt systemd neu und aktiviert+startet sie.
# `MOTHERPLANT_SYSTEMD_UNIT` ueberschreibt das Ziel (fuer Tests, s. o.).
motherplant_compose_unit_einrichten() {
  local ziel="$1"
  local ziel_datei="${MOTHERPLANT_SYSTEMD_UNIT:-/etc/systemd/system/motherplant-compose.service}"
  motherplant_compose_unit_inhalt "${ziel}" > "${ziel_datei}"
  systemctl daemon-reload
  systemctl enable --now motherplant-compose.service
}

# ── Kantenproxy einer Cloud-Maschine (WP-279) ────────────────────────────────────
#
# **Kein Wiederverwenden der Compose-Unit oben, aus zwei Gruenden.** Erstens laeuft der
# Kantenproxy (`docker/proxy/docker-compose.yml`) als eigenes Compose-Projekt
# (`motherplant-edge`), unabhaengig von jeder einzelnen Kundeninstanz — eine `.env`/ein
# `ZIEL`-Verzeichnis wie oben gibt es dafuer nicht, `instanzen/<name>/.env` ist pro
# Instanz (WP-185). Zweitens genuegt ein blosses `up -d` hier nicht: der Proxy haengt
# nach jedem Neuanlegen des Containers in **keinem** Instanznetz (kein `networks:` in
# der Compose-Datei, extra so gebaut, damit Instanzen einander nicht sehen) — er muss
# danach explizit in jedes bestehende Instanznetz gehaengt werden.
#
# **`scripts/instance.sh heilen` macht genau das schon**, seit WP-190, fuer den Fall
# eines `--force-recreate` von Hand: Proxy hochfahren, in alle Instanznetze haengen,
# nginx neu laden. Ein Host-Neustart ist derselbe Fall, nur automatisch statt von Hand
# ausgeloest — darum ruft die Unit unten dasselbe Kommando auf, statt eine zweite,
# eigene Fassung derselben Logik zu pflegen.
motherplant_edge_heal_unit_inhalt() {
  local ziel="$1"

  cat <<EINHEIT
[Unit]
Description=AutoFlower Kantenproxy: nach einem Neustart wieder in allen Instanznetzen (WP-279)
Documentation=https://github.com/0x21co/autoflower.io/blob/main/docs/BETRIEB.md
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=${ziel}
TimeoutStartSec=200
ExecStart=/usr/bin/bash ${ziel}/scripts/instance.sh heilen

[Install]
WantedBy=multi-user.target
EINHEIT
}

# Schreibt die Unit-Datei, laedt systemd neu und aktiviert+startet sie.
# `MOTHERPLANT_EDGE_HEAL_UNIT` ueberschreibt das Ziel (fuer Tests, s. o.).
motherplant_edge_heal_unit_einrichten() {
  local ziel="$1"
  local ziel_datei="${MOTHERPLANT_EDGE_HEAL_UNIT:-/etc/systemd/system/motherplant-edge-heal.service}"
  motherplant_edge_heal_unit_inhalt "${ziel}" > "${ziel_datei}"
  systemctl daemon-reload
  systemctl enable --now motherplant-edge-heal.service
}

# ── USB-Backup-Datentraeger (WP-463b) ────────────────────────────────────────────
#
# Host-Dienst `scripts/usb_agent.py`: erkennt USB-Sticks, haengt den eingerichteten unter
# `/srv/motherplant-usb` ein und formatiert auf Anforderung aus der Oberflaeche. Laeuft als
# root **auf dem Host** und nicht im Container — das Backend soll keine Datentraeger
# anfassen duerfen (siehe Kopf von `usb_agent.py`). Nur fuer die lokale Anlage: eine
# Cloud-Maschine hat keinen Stick und braucht den Dienst nicht.
motherplant_usb_agent_unit_inhalt() {
  local ziel="$1"

  cat <<EINHEIT
[Unit]
Description=AutoFlower USB-Backup-Datentraeger (WP-463b)
Documentation=https://github.com/0x21co/autoflower.io/blob/main/docs/BETRIEB.md
After=local-fs.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 ${ziel}/scripts/usb_agent.py run
Restart=always
RestartSec=5
# **Bewusst keine Sandbox-Optionen** (ProtectHome, PrivateTmp, ProtectSystem ...): jede von
# ihnen legt den Dienst in einen eigenen Mount-Namespace, und ein dort eingehaengter Stick
# waere fuer den Host und den Container unsichtbar. Das Skript liegt ausserdem unter /home.
NoNewPrivileges=yes

[Install]
WantedBy=multi-user.target
EINHEIT
}

# Installiert die Werkzeuge, legt die Ordner an, schreibt die Unit und startet sie.
# `MOTHERPLANT_USB_AGENT_UNIT` ueberschreibt das Ziel (fuer Tests, s. o.).
motherplant_usb_agent_einrichten() {
  local ziel="$1"
  local ziel_datei="${MOTHERPLANT_USB_AGENT_UNIT:-/etc/systemd/system/motherplant-usb-agent.service}"
  # `dosfstools` (mkfs.vfat) fehlt auf einem frischen Debian; `sfdisk`/`lsblk`/`wipefs`
  # sind Teil von util-linux.
  apt-get install -y -qq --no-install-recommends dosfstools util-linux >/dev/null
  mkdir -p /srv/motherplant-usb /var/lib/motherplant-usb-agent/requests /var/lib/motherplant-usb-agent/results
  chmod 0777 /var/lib/motherplant-usb-agent/requests
  motherplant_usb_agent_unit_inhalt "${ziel}" > "${ziel_datei}"
  systemctl daemon-reload
  systemctl enable --now motherplant-usb-agent.service
}
