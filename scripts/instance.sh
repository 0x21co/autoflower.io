#!/usr/bin/env bash
# Kundeninstanzen anlegen, aktualisieren, auflisten, loeschen (ADR-0025, WP-185).
#
#   sudo bash scripts/instance.sh anlegen  site-001 site-001.motherplant.io betreiber@example.org
#   sudo bash scripts/instance.sh liste
#   sudo bash scripts/instance.sh aktualisieren [site-001]
#   sudo bash scripts/instance.sh loeschen site-001
#
# **Ein Skript, keine Anleitung.** Der Grund steht in ADR-0025: bei einer Instanz je Kunde
# weicht die dritte von der ersten ab, sobald ein Mensch sie von Hand aufsetzt — und es
# faellt niemandem auf, weil beide laufen.
#
# ── Was eine Instanz ist ──────────────────────────────────────────────────────
#
# Ein Compose-Projekt mit eigenem Namen, eigener `.env`, eigenen Volumes und eigenem Netz.
# Compose traegt Volumes und Netze unter dem Projektnamen ein; die Trennung zwischen zwei
# Kunden ist damit der Normalfall und keine Zutat. Dazu eine Datei im `sites`-Ordner des
# Kantenproxys und ein Zertifikat von Let's Encrypt.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
WURZEL="$(pwd -P)"
INSTANZEN="${WURZEL}/instanzen"
# **Der Standort des Kunden, nicht der der Maschine** (WP-310). `/etc/timezone` war
# vorher die Quelle — das ist die Zeitzone des Rechenzentrums, in dem diese Maschine
# steht, und hat mit dem Standort der Anlage nichts zu tun. Auf einer Cloud-Maschine mit
# `Etc/UTC` lief dadurch jeder Lichtplan zwei Stunden falsch, sichtbar nur an der
# Pflanze, nicht am Code (derselbe Fehler wie in `docker-compose.yml`s
# `MOTHERPLANT_TIMEZONE`-Dokumentation beschrieben). `install.sh` hat denselben
# überschreibbaren Standard — hier property-gleich, damit beide Wege dasselbe tun.
ZEITZONE="${ZEITZONE:-Europe/Berlin}"
PROXY="docker compose -f ${WURZEL}/docker/proxy/docker-compose.yml"
SITES="${WURZEL}/docker/proxy/sites"
MQTT_MAPS="${WURZEL}/docker/proxy/mqtt"

rot()  { printf '\033[31m%s\033[0m\n' "$*"; }
gruen(){ printf '\033[32m%s\033[0m\n' "$*"; }
info() { printf '\n\033[1m── %s\033[0m\n' "$*"; }

kante() {
  # **Welche Kante diese Maschine hat**, einmal entschieden und in einer Datei
  # festgehalten. `container` = ein eigener nginx (80/443 frei), `host` = ein nginx, das
  # schon laeuft (Website und andere Anwendungen daneben).
  #
  # Eine Datei und keine Umgebungsvariable: sie ist eine **Eigenschaft der Maschine**, die
  # sich nicht zwischen zwei Aufrufen aendert. Eine Variable, die man vergessen kann,
  # ergaebe hier eine Instanz, die zur anderen Haelfte nicht passt.
  if [[ -f "${INSTANZEN}/EDGE" ]]; then
    cat "${INSTANZEN}/EDGE"
  elif ss -ltn 2>/dev/null | grep -qE ':(80|443)\s' ; then
    echo host
  else
    echo container
  fi
}

compose_fuer() {
  # **Alle drei Overlays, immer in dieser Reihenfolge.** Wer eines weglaesst, bekommt
  # etwas, das laeuft und trotzdem falsch ist: ohne `prod.yml` einen Dev-Server mit
  # Quell-Mount, ohne `instance.yml` veroeffentlichte Ports und keinen Kantenalias.
  local instanz="$1"
  echo "docker compose -p ${instanz} --env-file ${INSTANZEN}/${instanz}/.env"\
       "-f ${WURZEL}/docker/docker-compose.yml"\
       "-f ${WURZEL}/docker/docker-compose.prod.yml"\
       "-f ${WURZEL}/docker/docker-compose.instance.yml"\
       "-f ${WURZEL}/docker/docker-compose.edge-$(kante).yml"
}

geheim() { openssl rand -base64 24 | tr -d '/+=' | head -c 24; }

pruefe_namen() {
  # Der Name wird zum Compose-Projekt, zum Netzwerk-Alias und zum Dateinamen. Was hier
  # durchgeht, muss in allen dreien gueltig sein — und der Fehler faellt sonst erst beim
  # Anlegen des dritten Bestandteils auf, wenn die ersten beiden schon stehen.
  [[ "$1" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?$ ]] || {
    rot "Ungueltiger Instanzname '$1'. Erlaubt: Kleinbuchstaben, Ziffern, Bindestrich."
    exit 1
  }
}

proxy_container() {
  docker compose -p motherplant-edge -f "${WURZEL}/docker/proxy/docker-compose.yml" \
    ps -q proxy 2>/dev/null | head -1
}

proxy_anhaengen() {
  # **Der Proxy haengt in jedem Instanznetz, die Instanzen in keinem gemeinsamen.**
  # Die Begruendung steht in `docker/docker-compose.instance.yml`: ein gemeinsames Netz
  # waere einfacher und waere keine Grenze.
  #
  # **Idempotent, und das muss es sein.** Ein `docker compose up -d` des Proxys legt bei
  # einer Aenderung einen neuen Container an, und der ist in keinem Instanznetz mehr.
  # Darum wird das hier nach **jedem** Start aufgerufen, nicht nur beim Anlegen.
  local instanz="$1" container
  container="$(proxy_container)"
  [[ -n "${container}" ]] || { rot "Der Proxy laeuft nicht."; return 1; }
  docker network connect --alias proxy "${instanz}_default" "${container}" 2>/dev/null || true
}

proxy_alle_anhaengen() {
  for verzeichnis in "${INSTANZEN}"/*/; do
    [[ -d "${verzeichnis}" ]] || continue
    local instanz; instanz="$(basename "${verzeichnis}")"
    docker network inspect "${instanz}_default" >/dev/null 2>&1 && proxy_anhaengen "${instanz}"
  done
}

# ── Host-Kante: das nginx, das schon laeuft ───────────────────────────────────

HOST_SITES=/etc/nginx/sites-available
HOST_AKTIV=/etc/nginx/sites-enabled

host_upgrade_map_sicherstellen() {
  # **`$connection_upgrade` muss im `http`-Block stehen**, sonst laedt keine Site.
  # Auf einer Maschine, die nur eine Website ausliefert, gibt es die Map nicht — und der
  # Fehler beim Reload zeigt auf unsere Datei, nicht auf die fehlende Zeile.
  grep -rqs 'connection_upgrade' /etc/nginx/nginx.conf /etc/nginx/conf.d/ && return 0
  info "WebSocket-Map anlegen"
  cat > /etc/nginx/conf.d/motherplant-upgrade.conf <<'MAP'
# Von scripts/instance.sh angelegt (ADR-0017): ohne diese Map reicht nginx den
# WebSocket-Upgrade nicht durch, und die Oberflaeche faellt lautlos auf Abfragen zurueck.
map $http_upgrade $connection_upgrade {
    default upgrade;
    ''      close;
}
MAP
  gruen "/etc/nginx/conf.d/motherplant-upgrade.conf"
}

host_freier_port() {
  # Optionaler Startpunkt, damit zwei Aufrufe kurz hintereinander (Frontend- und
  # Backend-Port derselben Instanz, WP-261/ADR-0031) nicht dieselbe Zahl liefern — beim
  # Anlegen ist noch nichts gebunden, also saehe eine zweite Suche ab 3101 den ersten
  # freien Port als frei an, obwohl er der Instanz schon zugeteilt ist.
  local port="${1:-3101}"
  while ss -ltn "sport = :${port}" 2>/dev/null | grep -q LISTEN; do port=$((port + 1)); done
  echo "${port}"
}

# Ein Name, der als nginx-Zonenname taugt (WP-191): Buchstaben, Ziffern, Unterstrich.
# Ein Punkt im Zonennamen ist kein Fehler, aber `$var`-Namen aus derselben Vorlage duerfen
# keinen haben — und zwei Instanzen mit demselben Zonennamen liessen nginx gar nicht starten.
zonenname() { printf '%s' "$1" | tr -c 'a-zA-Z0-9' '_'; }

host_site_schreiben() {
  local name="$1" port="$2" backend_port="$3" zone
  zone="$(zonenname "${name}")"
  sed -e "s|__NAME__|${name}|g" -e "s|__PORT__|${port}|g" \
      -e "s|__BACKEND_PORT__|${backend_port}|g" -e "s|__ZONE__|${zone}|g" \
    "${WURZEL}/docker/proxy/site-host.conf.template" > "${HOST_SITES}/${name}"

  # **`http2 on;` gibt es erst ab nginx 1.25.1.** Davor wird HTTP/2 als Parameter von
  # `listen` eingeschaltet. Das ist kein Schoenheitsfehler: ein aelteres nginx bricht mit
  # `unknown directive "http2"` ab, und damit ist die **ganze** Konfiguration ungueltig —
  # auf einer Maschine mit fremden Anwendungen nimmt der naechste Reload sie alle mit.
  # Auf <VPS-IP> laeuft Ubuntus 1.24.0 (WP-190); die Vorlage ist fuer das neuere
  # geschrieben, weil `listen ... http2` ab 1.25.1 eine Verfallswarnung erzeugt.
  local version
  version="$(nginx -v 2>&1 | sed 's|.*nginx/||')"
  if [[ "$(printf '%s\n' 1.25.1 "${version}" | sort -V | head -1)" != "1.25.1" ]]; then
    sed -i -e '/^ *http2 on;$/d' \
           -e 's|^\( *\)listen 443 ssl;|\1listen 443 ssl http2;|' \
           -e 's|^\( *\)listen \[::\]:443 ssl;|\1listen [::]:443 ssl http2;|' \
           "${HOST_SITES}/${name}"
  fi

  ln -sf "${HOST_SITES}/${name}" "${HOST_AKTIV}/${name}"
}

host_reload() {
  # **`nginx -t` vor dem Reload, und zurueckrollen, wenn es scheitert.** Auf dieser
  # Maschine haengen die Website und weitere Anwendungen am selben nginx — eine kaputte
  # Site nimmt sie beim naechsten Reload mit, und das kann Tage spaeter sein.
  local name="${1:-}"
  if ! nginx -t 2>&1; then
    rot "Die neue Site macht die nginx-Konfiguration ungueltig — wieder ausgetragen."
    [[ -n "${name}" ]] && rm -f "${HOST_AKTIV}/${name}" "${HOST_SITES}/${name}"
    nginx -t >/dev/null 2>&1 || rot "ACHTUNG: nginx ist auch ohne sie ungueltig."
    return 1
  fi
  systemctl reload nginx
}

# ── Fehlende Einstellungen nachtragen ─────────────────────────────────────────

# **Was eine Kundeninstanz gesetzt haben muss**, mit dem Wert, den sie dort bekommt.
#
# Der Anlass: WP-202 hat `MOTHERPLANT_SESSION_IDLE_DAYS` eingefuehrt. `anlegen` setzt es bei
# neuen Instanzen — eine **bestehende** Instanz kannte es nach einem `git pull` nicht, und
# `update.sh --cloud` fasst `.env`-Dateien nicht an. Die Instanz lief also weiter mit dem
# Vorgabewert, ohne Fehler und ohne Hinweis. Bei der naechsten Einstellung waere es
# dasselbe gewesen — und es war es: WP-211 bringt `MOTHERPLANT_NODE_TRANSPORT` mit.
INSTANZ_PFLICHT=(
  "MOTHERPLANT_MODE=LOCAL"
  "MOTHERPLANT_PUBLIC_INSTANCE=true"
  "MOTHERPLANT_REQUIRE_AUTH=true"
  "MOTHERPLANT_REQUIRE_NODE_TOKEN=true"
  "MOTHERPLANT_SESSION_COOKIE_SECURE=true"
  "MOTHERPLANT_SESSION_IDLE_DAYS=7"
  # **MQTT ist die Vorgabe** (WP-211, vom Benutzer am 2026-09-07 entschieden) — und seit
  # WP-222 gilt sie an **beiden** Kanten: an der Host-Kante veroeffentlicht der Broker
  # seinen Port 8883, an der Container-Kante verteilt der Proxy per SNI. Ueber HTTPS gibt
  # es keinen Weg ZUM Node — keine Verfuegbarkeit, kein OTA.
  #
  # Zwischen WP-219 und WP-222 stand hier eine kantenabhaengige Vorgabe, weil an der
  # Host-Kante niemand auf 8883 horchte. Der Weg dorthin ist jetzt gebaut; `pruefen`
  # verifiziert ihn bei jedem Lauf, statt ihn zu behaupten.
  "MOTHERPLANT_NODE_TRANSPORT=MQTT"
  "BACKEND_TARGET=prod"
)

env_ergaenzen() {
  # **Nur fehlende Schluessel, niemals vorhandene aendern.** Das ist die Zusage, die auch
  # `install.sh` fuer die `.env` gibt: ein zweiter Lauf ueberschreibt nichts. Wer einen Wert
  # von Hand angepasst hat, hat einen Grund gehabt.
  local env="$1" ergaenzt=0 eintrag key
  for eintrag in "${INSTANZ_PFLICHT[@]}"; do
    key="${eintrag%%=*}"
    grep -qE "^${key}=" "${env}" && continue
    printf '%s\n' "${eintrag}" >> "${env}"
    echo "  + ${eintrag}"
    ergaenzt=$((ergaenzt + 1))
  done

  # **Der Broker-Name je Instanz** — er ist nicht konstant, also nicht in der Liste oben.
  # Genommen wird derselbe Hostname wie fuer den Web-Zugang; in Form B sind sie gleich.
  if ! grep -qE '^MOTHERPLANT_NODE_MQTT_HOST=.' "${env}"; then
    local hostname
    hostname="$(grep -E '^PUBLIC_HOSTNAME=' "${env}" | cut -d= -f2)"
    if [[ -n "${hostname}" ]]; then
      if grep -qE '^MOTHERPLANT_NODE_MQTT_HOST=' "${env}"; then
        sed -i "s|^MOTHERPLANT_NODE_MQTT_HOST=.*|MOTHERPLANT_NODE_MQTT_HOST=${hostname}|" "${env}"
      else
        printf 'MOTHERPLANT_NODE_MQTT_HOST=%s\n' "${hostname}" >> "${env}"
      fi
      echo "  + MOTHERPLANT_NODE_MQTT_HOST=${hostname}"
      ergaenzt=$((ergaenzt + 1))
    fi
  fi

  [[ ${ergaenzt} -eq 0 ]] && echo "  nichts zu ergaenzen"
  return 0
}

# ── liste ─────────────────────────────────────────────────────────────────────

befehl_liste() {
  [[ -d "${INSTANZEN}" ]] || { echo "Keine Instanzen."; return 0; }
  local container; container="$(proxy_container)"
  printf '%-12s %-30s %-6s %-10s %s\n' INSTANZ HOSTNAME MQTT DIENSTE PROXY
  for verzeichnis in "${INSTANZEN}"/*/; do
    [[ -d "${verzeichnis}" ]] || continue
    local instanz name port laufen proxy
    instanz="$(basename "${verzeichnis}")"
    name="$(grep -E '^PUBLIC_HOSTNAME=' "${verzeichnis}/.env" 2>/dev/null | cut -d= -f2 || echo '?')"
    port="8883"  # ein Port fuer alle Instanzen (WP-211), nach SNI verteilt
    laufen="$(docker compose -p "${instanz}" ps --status running --format '{{.Service}}' 2>/dev/null | wc -l)"
    # **Haengt der Proxy noch im Netz dieser Instanz?** Das ist der Zustand, den man ohne
    # diese Spalte nicht sieht: ein `docker compose up -d --force-recreate proxy` legt
    # einen neuen Container an, und der ist in **keinem** Instanznetz mehr. Alle Kunden
    # sind dann weg, der Proxy laeuft, und in seinem Log steht nichts Auffaelliges.
    # Am 2026-09-06 im Testlauf nachgestellt: HTTP 000 fuer jede Instanz.
    if [[ "$(kante)" == "host" ]]; then
      proxy="host-nginx"
    elif [[ -n "${container}" ]] && docker inspect -f '{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}' "${container}" 2>/dev/null | grep -q "${instanz}_default"; then
      proxy="ok"
    else
      proxy="FEHLT → instance.sh heilen"
    fi
    printf '%-12s %-30s %-6s %-10s %s\n' "${instanz}" "${name}" "${port}" "${laufen}/4" "${proxy}"
  done
}

# ── sichern ───────────────────────────────────────────────────────────────────

befehl_sichern() {
  # **Von Hand nur zum Pruefen.** Jede Instanz sichert sich seit WP-037b selbst (der
  # BackupScheduler in ihrem eigenen Backend, in ihr eigenes Volume). Was der Zeitplan
  # **nicht** macht, ist das Zurueckspielen — und ein Backup, das nie zurueckgespielt
  # wurde, ist eine Vermutung. Genau das macht `scripts/backup.sh`, und darum gibt es
  # diesen Befehl.
  local nur="${1:-}" fehler=0
  for verzeichnis in "${INSTANZEN}"/*/; do
    [[ -d "${verzeichnis}" ]] || continue
    local instanz; instanz="$(basename "${verzeichnis}")"
    [[ -z "${nur}" || "${nur}" == "${instanz}" ]] || continue
    info "${instanz} sichern und zurueckspielen"
    MOTHERPLANT_INSTANZ="${instanz}" bash "${WURZEL}/scripts/backup.sh" || { rot "${instanz}: FEHLGESCHLAGEN"; fehler=1; }
  done
  return ${fehler}
}

# ── pruefen ───────────────────────────────────────────────────────────────────

befehl_pruefen() {
  # **Fuer einen Cronjob gedacht.** Rueckgabewert 0 heisst „alles steht"; alles andere
  # gehoert in eine Meldung. Der Sinn steht in ADR-0025: dass eine Instanz steht, muss
  # auffallen, **bevor der Kunde anruft**.
  #
  # Geprueft wird von aussen ueber den Proxy, nicht von innen ueber `docker ps`. Ein
  # Container kann laufen und trotzdem unerreichbar sein — genau das war der Fall nach
  # einem `--force-recreate` des Proxys am 2026-09-06: vier von vier Diensten `Up`, und
  # die Instanz antwortete mit nichts.
  local fehler=0
  [[ -d "${INSTANZEN}" ]] || { echo "Keine Instanzen."; return 0; }
  for verzeichnis in "${INSTANZEN}"/*/; do
    [[ -d "${verzeichnis}" ]] || continue
    local instanz name code
    instanz="$(basename "${verzeichnis}")"
    name="$(grep -E '^PUBLIC_HOSTNAME=' "${verzeichnis}/.env" | cut -d= -f2)"
    # **Ohne `|| echo 000`.** curl schreibt bei einem Fehlschlag selbst `000` ueber
    # `-w`; ein zweites daneben ergab `000000` und sah aus wie ein kaputter Statuscode.
    # `|| true` faengt nur den Rueckgabewert ab, damit `set -e` nicht zuschlaegt.
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 \
            "https://${name}/api/v1/health" 2>/dev/null || true)"
    [[ -n "${code}" ]] || code="000"
    if [[ "${code}" == "200" ]]; then
      gruen "${instanz} (${name}): erreichbar"
    else
      rot "${instanz} (${name}): HTTP ${code}"
      fehler=1
    fi

    # **Der Weg, den die Nodes nehmen, wird mitgeprueft** (WP-219).
    #
    # Der Anlass: `MOTHERPLANT_NODE_TRANSPORT=MQTT` stand auf einer Instanz an der
    # Host-Kante, wo auf 8883 nichts horcht. Der Einrichtungsweg schrieb diese Adresse auf
    # jedes Board — der Node lief, verband sich nie und schwieg. **HTTP 200 sagt darueber
    # nichts**, und genau das war die Luecke: `pruefen` war gruen, waehrend kein Node der
    # Anlage jemals ankommen konnte.
    #
    # Geprueft wird mit einer Verbindung, nicht mit einer Annahme ueber die Kante: eine
    # Firewall davor oder ein fehlender SNI-Eintrag fallen sonst nicht auf.
    local transport
    transport="$(grep -E '^MOTHERPLANT_NODE_TRANSPORT=' "${verzeichnis}/.env" | cut -d= -f2)"
    if [[ "${transport}" == "MQTT" ]]; then
      if timeout 5 bash -c "exec 3<>/dev/tcp/${name}/8883" 2>/dev/null; then
        gruen "${instanz} (${name}): Broker auf 8883 erreichbar"
        # **Und laeuft er auf dem aktuellen Zertifikat?** (WP-212) Mosquitto liest ein
        # erneuertes nicht neu; ohne diese Zeile faellt der Unterschied erst auf, wenn das
        # alte ablaeuft — und dann verstummen alle Nodes gleichzeitig, an einem Tag, an dem
        # niemand etwas geaendert hat.
        #
        # **Verglichen wird die Seriennummer**, nicht das Ablaufdatum: sie unterscheidet
        # zwei Zertifikate desselben Namens sicher, und sie steht in beiden Quellen.
        local datei="/etc/letsencrypt/live/${name}/fullchain.pem" geliefert erwartet
        if [[ -r "${datei}" ]]; then
          geliefert="$(timeout 10 openssl s_client -connect "${name}:8883" \
                        -servername "${name}" </dev/null 2>/dev/null \
                        | openssl x509 -noout -serial 2>/dev/null || true)"
          erwartet="$(openssl x509 -in "${datei}" -noout -serial 2>/dev/null || true)"
          if [[ -n "${geliefert}" && -n "${erwartet}" && "${geliefert}" != "${erwartet}" ]]; then
            rot "${instanz} (${name}): der Broker liefert ein anderes Zertifikat als"
            rot "  ${datei}. Mosquitto liest ein erneuertes nicht neu — es laeuft also auf"
            rot "  einer alten Kopie und verstummt, wenn die ablaeuft. Behebung:"
            rot "  bash scripts/instance.sh zertifikate ${instanz}"
            fehler=1
          fi
        fi
      else
        rot "${instanz} (${name}): MOTHERPLANT_NODE_TRANSPORT=MQTT, aber ${name}:8883"
        rot "  nimmt keine Verbindung an. Jeder neu eingerichtete Node bekaeme diese"
        rot "  Adresse und wuerde stumm bleiben. Entweder den Kantenproxy mit dem"
        rot "  SNI-Eintrag benutzen (WP-211) oder in ${verzeichnis}.env auf"
        rot "  MOTHERPLANT_NODE_TRANSPORT=API stellen und das Backend neu starten."
        fehler=1
      fi
    fi
  done
  return ${fehler}
}

# ── firmware ──────────────────────────────────────────────────────────────────

befehl_firmware() {
  # **Nur der Firmware-Schritt, und er sagt am Ende, was drin ist.**
  #
  # Der Anlass: am 2026-09-07 fehlte auf der Kundenmaschine die Atom-Firmware, und in der
  # Ausgabe von `update.sh --cloud` war nicht zu sehen, warum — der Aufruf dort meldet
  # einen Fehlschlag als **eine rote Zeile unter hundert** und laeuft weiter. Ein Befehl,
  # der eine Sache tut und ihr Ergebnis nennt, ist in so einem Fall mehr wert als jede
  # Fehlermeldung an der richtigen Stelle.
  local nur="${1:-}" fehler=0
  for verzeichnis in "${INSTANZEN}"/*/; do
    [[ -d "${verzeichnis}" ]] || continue
    local instanz; instanz="$(basename "${verzeichnis}")"
    [[ -z "${nur}" || "${nur}" == "${instanz}" ]] || continue

    info "${instanz}: Firmware einspielen"
    if ! bash "${WURZEL}/scripts/firmware_seed.sh" "${instanz}"; then
      rot "${instanz}: firmware_seed.sh ist gescheitert (Ausgabe oben)."
      fehler=1
    fi

    info "${instanz}: was jetzt im Katalog steht"
    # **Aus der Datenbank gelesen, nicht aus dem Skript geschlossen.** Was das Skript
    # gemeint hat, steht oben; was tatsaechlich drin ist, steht hier — und nur das zaehlt.
    # Benutzer und Datenbank aus dem laufenden DB-Container nehmen. Die Werte in der
    # Instanz-`.env` gehoeren Compose und sind absichtlich nicht in diese Host-Shell
    # exportiert. Der bisherige Host-Fallback `motherplant` traf deshalb gerade bei
    # migrierten Datenbanken daneben (site-001 heisst intern noch `sinsemilla`) und liess
    # ein erfolgreiches Firmware-Update mit `role "motherplant" does not exist` enden.
    $(compose_fuer "${instanz}") exec -T db sh -c \
      'exec psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"' sh \
      "SELECT target, version, (factory_size_bytes IS NOT NULL) AS factory FROM firmware_release ORDER BY target, version;" \
      || rot "${instanz}: Katalog nicht lesbar."
  done
  return ${fehler}
}

# ── zertifikate ───────────────────────────────────────────────────────────────

# ── Der Deploy-Hook von certbot (WP-212) ──────────────────────────────────────
#
# **Mosquitto liest ein erneuertes Zertifikat nicht neu.** Der Entrypoint legt beim Start
# eine Kopie an (der Mount ist schreibgeschuetzt, der Broker muss den Schluessel als
# `mosquitto` lesen koennen); erneuert certbot, veraltet die Kopie. Folge: der Broker laeuft
# nach 90 Tagen in ein abgelaufenes Zertifikat — **an einem Tag, an dem niemand etwas
# geaendert hat**, und die Nodes verstummen alle gleichzeitig.
#
# **Ein Deploy-Hook und kein Cronjob.** Der Behelf in `docs/CLOUD.md` war ein taeglicher
# Neustart aller Broker: das kostet jeden Tag alle Node-Verbindungen fuer einen Vorgang, der
# viermal im Jahr noetig ist. Der Hook laeuft genau dann, wenn ein Zertifikat wirklich neu
# ist, und nur fuer die betroffene Instanz.
#
# **Das ist der Weg der Host-Kante**, und dort ist die offene Frage aus WP-212 keine:
# certbot laeuft hier als Programm der Maschine, nicht im Container. Ein Docker-Socket in
# einem certbot-Container — der Zugang zur ganzen Maschine — kommt gar nicht vor. An der
# Container-Kante bleibt es beim Befehl `zertifikate`; dort ist die Frage noch offen.
ZERT_HOOK="/etc/letsencrypt/renewal-hooks/deploy/motherplant-broker.sh"

zert_hook_schreiben() {
  [[ "$(kante)" == "host" ]] || return 0
  [[ -d /etc/letsencrypt/renewal-hooks/deploy ]] || return 0

  # **Der Hook sucht die Instanz ueber den Hostnamen**, den certbot ihm in
  # `RENEWED_LINEAGE` nennt — nicht ueber eine Liste, die beim Anlegen der zweiten Instanz
  # veraltet. Und er schreibt sich bei jedem Lauf neu: eine aeltere Fassung, die neben einer
  # neueren liegen bleibt, ist genau die Sorte Fehler, die erst in drei Monaten auffaellt.
  cat > "${ZERT_HOOK}" <<'HOOK'
#!/usr/bin/env bash
# Von scripts/instance.sh geschrieben (WP-212) — nicht von Hand aendern.
#
# certbot ruft diesen Hook **nach** einer erfolgreichen Erneuerung auf und setzt
# RENEWED_LINEAGE=/etc/letsencrypt/live/<hostname>. Mosquitto liest Zertifikate nicht neu,
# also wird der Broker der betroffenen Instanz neu gestartet — und nur der.
set -euo pipefail

WURZEL="__WURZEL__"
NAME="$(basename "${RENEWED_LINEAGE:-}")"
[[ -n "${NAME}" ]] || exit 0

for verzeichnis in "${WURZEL}/instanzen"/*/; do
  [[ -d "${verzeichnis}" ]] || continue
  grep -qE "^PUBLIC_HOSTNAME=${NAME}$" "${verzeichnis}/.env" 2>/dev/null || continue
  instanz="$(basename "${verzeichnis}")"
  logger -t motherplant-broker "Zertifikat ${NAME} erneuert — Broker von ${instanz} neu starten"
  bash "${WURZEL}/scripts/instance.sh" zertifikate "${instanz}"
  exit 0
done

logger -t motherplant-broker "Zertifikat ${NAME} erneuert — keine Instanz dazu gefunden"
HOOK
  sed -i "s|__WURZEL__|${WURZEL}|" "${ZERT_HOOK}"
  chmod 0755 "${ZERT_HOOK}"
  gruen "${ZERT_HOOK}"
}

befehl_zertifikate() {
  # **Mosquitto liest Zertifikate nicht neu.** `entrypoint.sh` legt beim Start eine Kopie
  # des Let's-Encrypt-Zertifikats an (der Mount ist schreibgeschuetzt, und der Broker muss
  # den Schluessel lesen koennen). Erneuert certbot, veraltet die Kopie — und der Broker
  # laeuft nach 90 Tagen in ein abgelaufenes Zertifikat, an einem Tag, an dem niemand
  # etwas geaendert hat.
  #
  # **Darum ein Befehl und ein Cronjob**, nicht eine Automatik, die man fuer eine haelt.
  # Ein Neustart des Brokers kostet die offenen Node-Verbindungen; die kommen von selbst
  # wieder (die Firmware verbindet neu), aber es ist kein Vorgang, der unbemerkt laufen
  # soll. Der Eintrag steht in `docs/CLOUD.md`. Bekannte Luecke: WP-212.
  local nur="${1:-}"
  for verzeichnis in "${INSTANZEN}"/*/; do
    [[ -d "${verzeichnis}" ]] || continue
    local instanz; instanz="$(basename "${verzeichnis}")"
    [[ -z "${nur}" || "${nur}" == "${instanz}" ]] || continue
    info "${instanz}: Broker neu starten"
    $(compose_fuer "${instanz}") restart mqtt && gruen "${instanz}: Zertifikat neu gelesen"
  done
}

# ── heilen ────────────────────────────────────────────────────────────────────

heilen_instanzen() {
  # **Jede Instanz einzeln wieder hochfahren, seit WP-280.** Ihre Container tragen
  # `restart: unless-stopped` (dieselbe `docker/docker-compose.yml`-Basis wie der lokale
  # Hub), aber das prueft — wie beim Hub, WP-277 — keine `depends_on`/Health-Reihenfolge.
  # Nach einem Neustart des Docker-Daemons oder der ganzen Maschine kann ein Backend
  # dauerhaft auf „Exited" stehen bleiben, waehrend `db` noch nicht bereit war.
  #
  # **`up -d --wait`, nicht bloss `up -d`.** Ohne `--wait` meldet der Aufruf sofort
  # „gestartet", bevor die Healthchecks je gelaufen sind — genau der Unterschied, den
  # WP-277 fuer den Hub bereits gezogen hat. Ein bereits gesundes `up -d --wait` ist ein
  # No-op und kostet nur die Pruefzeit, kein Neubau.
  #
  # **Eine Instanz, die nicht hochkommt, haelt die anderen nicht auf** — anders als ein
  # `set -e`-Abbruch mitten in der Schleife es taete. Genau dieselbe Haltung wie
  # `proxy_alle_anhaengen`: ein Ausfall soll eine Stoerung bleiben, keine Kettenreaktion.
  local fehler=0
  [[ -d "${INSTANZEN}" ]] || return 0
  for verzeichnis in "${INSTANZEN}"/*/; do
    [[ -d "${verzeichnis}" ]] || continue
    local instanz; instanz="$(basename "${verzeichnis}")"
    info "Instanz ${instanz}"
    if $(compose_fuer "${instanz}") up -d --wait --wait-timeout 180; then
      gruen "${instanz}: laeuft"
    else
      rot "${instanz}: kam nicht sauber hoch — 'docker compose ... logs' auf dieser Instanz pruefen"
      fehler=1
    fi
  done
  return "${fehler}"
}

befehl_heilen() {
  # **Die Instanzen selbst zuerst, die Kante danach — fuer beide Kantenmodi gleich.**
  # Das Netzproblem des Kantenproxys (unten) ist ein anderer Fehlermechanismus als eine
  # fehlende Boot-Reihenfolge innerhalb einer Instanz; beide koennen unabhaengig
  # voneinander auftreten, darum werden beide hier behoben, unabhaengig von der Kante.
  local instanzen_fehler=0
  heilen_instanzen || instanzen_fehler=1

  if [[ "$(kante)" == "host" ]]; then
    # Bei der Host-Kante gibt es nichts anzuhaengen — nginx erreicht die Instanzen ueber
    # 127.0.0.1, und das ueberlebt jeden Neustart eines Containers.
    info "Kante ist das nginx dieser Maschine — nichts anzuhaengen"
    host_reload && gruen "nginx neu geladen"
    befehl_liste
    return "${instanzen_fehler}"
  fi
  # **Der Weg zurueck nach einem `--force-recreate` des Proxys.** Er ist idempotent und
  # kostet nichts; im Zweifel einfach laufen lassen.
  info "Kantenproxy"
  ${PROXY} up -d
  proxy_alle_anhaengen
  docker compose -p motherplant-edge exec -T proxy nginx -t >/dev/null 2>&1 \
    && docker compose -p motherplant-edge exec -T proxy nginx -s reload
  gruen "Proxy haengt wieder in allen Instanznetzen"
  befehl_liste
  return "${instanzen_fehler}"
}

# ── anlegen ───────────────────────────────────────────────────────────────────

befehl_anlegen() {
  local instanz="${1:-}" name="${2:-}" email="${3:-}" frontend_port="" backend_port=""
  [[ -n "${instanz}" && -n "${name}" && -n "${email}" ]] || {
    rot "Aufruf: instance.sh anlegen <instanz> <hostname> <e-mail>"
    exit 1
  }
  pruefe_namen "${instanz}"
  [[ -d "${INSTANZEN}/${instanz}" ]] && { rot "${instanz} gibt es schon."; exit 1; }

  # ── 1. Zeigt der Name hierher? ──────────────────────────────────────────────
  #
  # Vorweg, weil Let's Encrypt **Kontingente je Woche** fuehrt. Ein falscher DNS-Eintrag
  # kostet sonst fuenf Versuche und danach eine Stunde Wartezeit, in der niemand versteht,
  # warum es nicht weitergeht. Dieselbe Pruefung wie in `scripts/tls.sh`.
  info "DNS pruefen"
  local ziel eigene
  ziel="$(getent ahostsv4 "${name}" | awk 'NR==1{print $1}')"
  eigene="$(curl -fsS --max-time 10 https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}')"
  [[ -n "${ziel}" ]] || { rot "${name} loest nicht auf. A-Record setzen und warten."; exit 1; }
  [[ "${ziel}" == "${eigene}" ]] || {
    rot "${name} zeigt auf ${ziel}, dieser Server ist ${eigene}."
    rot "Let's Encrypt holt die Pruefdatei bei ${ziel} ab und wird sie nicht finden."
    exit 1
  }
  gruen "${name} → ${ziel}"

  # ── 2. Verzeichnis und .env ─────────────────────────────────────────────────
  info "Instanzverzeichnis"
  mkdir -p "${INSTANZEN}/${instanz}"
  local env="${INSTANZEN}/${instanz}/.env"
  cp "${WURZEL}/.env.example" "${env}"
  # **600 vor dem Beschreiben, nicht danach.** `cp` uebernimmt die Rechte der Vorlage, und
  # `.env.example` ist zu Recht fuer alle lesbar. Zwischen `cp` und `chmod` steht sonst
  # eine Datei mit allen Passwoertern offen da (WP-183b).
  chmod 600 "${env}"

  # **Kein Port je Instanz mehr** (WP-211). Hier wurde ein freier gesucht, weil Mosquitto
  # kein Routing nach Hostname kennt. Das macht jetzt der Kantenproxy: `ssl_preread` liest
  # den Namen aus dem TLS-Handshake und verteilt **einen** Port 8883 auf die Broker.

  setze() {
    if grep -qE "^${1}=" "${env}"; then sed -i "s|^${1}=.*|${1}=${2}|" "${env}"
    else printf '%s=%s\n' "$1" "$2" >> "${env}"; fi
  }
  setze POSTGRES_PASSWORD "$(geheim)"
  setze MOTHERPLANT_MODE LOCAL
  setze MOTHERPLANT_TIMEZONE "${ZEITZONE}"
  # **Die drei, die `public_instance` verlangt** (ADR-0025, WP-183a/b). Ohne sie startet
  # das Backend nicht — und das ist der Sinn: eine Kundeninstanz kann nicht offen sein.
  setze MOTHERPLANT_PUBLIC_INSTANCE true
  setze MOTHERPLANT_REQUIRE_AUTH true
  setze MOTHERPLANT_REQUIRE_NODE_TOKEN true
  setze MOTHERPLANT_SESSION_COOKIE_SECURE true
  # **Sieben Tage Leerlauf** (WP-202). Die 30 Tage aus ADR-0013 bleiben als absolute
  # Obergrenze daneben; das zuerst Ablaufende gewinnt. Wer taeglich hineinsieht, merkt
  # nichts — getroffen wird ein Zugang, den seit Wochen niemand benutzt.
  setze MOTHERPLANT_SESSION_IDLE_DAYS 7
  # **MQTT als Vorgabe** (WP-211, an beiden Kanten seit WP-222). Die Begruendung steht an
  # `INSTANZ_PFLICHT`.
  setze MOTHERPLANT_NODE_TRANSPORT MQTT
  setze BACKEND_TARGET prod
  setze PUBLIC_HOSTNAME "${name}"
  # **Derselbe Name, zwei Felder — Absicht** (WP-211). `PUBLIC_HOSTNAME` ist der
  # Web-Zugang (er setzt `SERVER_NAME` des Proxys), `MOTHERPLANT_NODE_MQTT_HOST` die
  # Adresse, unter der ein **Node** den Broker erreicht. In Form B sind sie zufaellig
  # gleich; in Form A ist der Broker der Hub im Heimnetz und die Oberflaeche vielleicht ein
  # anderer Name. Zwei Dinge, die zufaellig gleich sind, gehoeren nicht in ein Feld.
  setze MOTHERPLANT_NODE_MQTT_HOST "${name}"
  setze INSTANZ "${instanz}"
  printf '\nMQTT_PASSWORD=%s\n' "$(geheim)" >> "${env}"
  setze MOTHERPLANT_INITIAL_OWNER_PASSWORD "$(geheim)"
  gruen ".env angelegt (600)"

  # ── 3./4. Kante und Zertifikat ──────────────────────────────────────────────
  #
  # Henne und Ei, in beiden Faellen: das Zertifikat entsteht, **waehrend** ein nginx auf
  # Port 80 laeuft, denn Let's Encrypt holt eine Datei darueber ab.
  if [[ "$(kante)" == "host" ]]; then
    info "Kante: das nginx dieser Maschine"
    command -v certbot >/dev/null || { rot "certbot fehlt: apt-get install -y certbot"; exit 1; }
    host_upgrade_map_sicherstellen
    frontend_port="$(host_freier_port)"
    setze FRONTEND_PORT "${frontend_port}"
    gruen "Frontend auf 127.0.0.1:${frontend_port}"

    # **Nur fuer die Live-Ansicht der Kamera** (WP-261/ADR-0031) — der Rest der Anlage
    # laeuft weiterhin ausschliesslich ueber das Frontend. Next.js' eingebauter
    # Rewrite-Proxy reisst eine lang offene, aber inaktive Antwort verfrueht ab; fuer
    # einen nie endenden multipart/x-mixed-replace-Strom (kein Video mit definiertem
    # Ende, ADR-0030) ist das kein Timeout-Wert, den man hochdrehen kann. Ein eigener
    # Port, damit nginx fuer diesen einen Pfad direkt mit dem Backend sprechen kann.
    backend_port="$(host_freier_port $((frontend_port + 1)))"
    setze STREAM_BACKEND_PORT "${backend_port}"
    gruen "Backend (nur Live-Ansicht-Stream) auf 127.0.0.1:${backend_port}"

    info "Zertifikat anfordern"
    # `certonly --webroot`, **nicht** `--nginx`: der Nginx-Modus schreibt in vorhandene
    # Server-Bloecke, und auf dieser Maschine gehoeren die der Website und den anderen
    # Anwendungen. Was wir anfassen, legen wir selbst an.
    certbot certonly --webroot -w /var/www/html \
      -d "${name}" --email "${email}" \
      --agree-tos --no-eff-email --non-interactive
  else
    info "Kantenproxy"
    ${PROXY} up -d proxy
    sleep 3

    info "Zertifikat anfordern"
    ${PROXY} run --rm --entrypoint certbot certbot \
      certonly --webroot -w /var/www/acme \
      -d "${name}" --email "${email}" \
      --agree-tos --no-eff-email --non-interactive
  fi

  # ── 5. Die Instanz starten ──────────────────────────────────────────────────
  #
  # **Vor dem Eintrag im Proxy.** nginx loest den Upstream-Namen beim Laden der
  # Konfiguration auf; steht die Site da, bevor es den Container gibt, scheitert der
  # Reload — und nimmt **alle anderen Instanzen mit**. Die Reihenfolge ist der Unterschied
  # zwischen einer neuen Instanz, die nicht kommt, und einem Server, der steht.
  info "Instanz starten"
  $(compose_fuer "${instanz}") up -d

  # ── 5b. Stammdaten und erster Zugang ────────────────────────────────────────
  #
  # **Ohne diesen Schritt steht eine Instanz da, die laeuft und leer ist** (WP-190,
  # gefunden am 2026-09-06 auf <VPS-IP>): keine Sensor-Typen, keine Phasen-Vorlagen
  # und — das ist der Punkt — **kein Benutzer**. `seed_initial_owner` steht in
  # `core/seed.py`, und `core.seed` lief bisher nur in `install.sh` (Schritt 7), das auf
  # einer Cloud-Maschine gerade nicht ausgefuehrt wird.
  #
  # Die Instanz war damit nicht offen, sondern **verschlossen**: `require_auth` ist an,
  # es gibt keinen offenen Erstanlage-Pfad, und ohne Owner kommt niemand hinein. Ein
  # Fehler, den man nicht sieht — `liste` meldet 4/4 Dienste und `pruefen` meldet
  # „erreichbar", weil `/health` keine Anmeldung braucht.
  #
  # Wiederholt, weil das Backend beim Start selbst migriert (ADR-0023) und `up -d` nur
  # auf die Datenbank wartet, nicht auf die Migration.
  info "Stammdaten und ersten Zugang einspielen"
  local versuch
  for versuch in $(seq 1 60); do
    if $(compose_fuer "${instanz}") exec -T backend python -m core.seed >/dev/null 2>&1; then
      gruen "ok (nach ${versuch}s)"
      break
    fi
    if [[ "${versuch}" -eq 60 ]]; then
      rot "core.seed schlaegt nach 60s fehl. Log:"
      $(compose_fuer "${instanz}") logs --tail 40 backend
      exit 1
    fi
    sleep 1
  done

  # ── 5b. Der Deploy-Hook fuer das Broker-Zertifikat ──────────────────────────
  #
  # **Hier und nicht erst beim ersten Update** (WP-212): das Zertifikat dieser Instanz
  # laeuft in 90 Tagen ab, und bis dahin fasst niemand das Skript wieder an.
  info "Zertifikats-Hook"
  zert_hook_schreiben || rot "Hook nicht geschrieben (Rechte?) — WP-212"

  # ── 5c. Firmware in den Katalog ─────────────────────────────────────────────
  #
  # **Ein leerer Katalog heisst: der Kunde kann seinen ersten Node nicht anschliessen.**
  # Seit dem Erstflash im Browser (ADR-0026) ist die Firmware kein Zubehoer mehr, sondern
  # Voraussetzung — die Oberflaeche sagt sonst korrekt „keine Firmware mit Factory-Image",
  # und das ist kein Zustand, in dem eine Instanz uebergeben wird.
  #
  # **Ein Fehlschlag bricht das Anlegen nicht ab.** Die Instanz steht dann und ist
  # erreichbar; was fehlt, ist der Katalog, und das laesst sich nachholen. Andersherum —
  # eine fertige Instanz wegen eines fehlgeschlagenen Firmware-Baus wieder abzureissen —
  # waere der teurere Fehler.
  info "Firmware in den Katalog"
  if bash "${WURZEL}/scripts/firmware_seed.sh" "${instanz}"; then
    gruen "Katalog gefuellt"
  else
    rot "Der Firmware-Katalog ist leer geblieben. Die Instanz laeuft, aber der Kunde kann"
    rot "keinen Node anschliessen. Nachholen mit:"
    rot "  sudo bash ${WURZEL}/scripts/firmware_seed.sh ${instanz}"
  fi

  # ── 6. Site eintragen und neu laden ─────────────────────────────────────────
  #
  # **Nach dem Start der Instanz.** nginx loest den Upstream beim Laden der Konfiguration
  # auf; steht die Site da, bevor es das Ziel gibt, scheitert der Reload — und beim
  # System-nginx nimmt das die Website und die anderen Anwendungen mit.
  # ── Der SNI-Eintrag fuer MQTT ───────────────────────────────────────────────
  #
  # **Nach dem Start der Instanz**, aus demselben Grund wie bei der Site: nginx loest den
  # Zielnamen beim Laden auf. Und **nur bei der Container-Kante** — das nginx der Maschine
  # kennt weder `stream` in unserer Konfiguration noch die Instanznetze.
  if [[ "$(kante)" == "container" ]]; then
    info "MQTT-Eintrag (SNI)"
    mkdir -p "${MQTT_MAPS}"
    printf '%s %s-mqtt:8883;\n' "${name}" "${instanz}" > "${MQTT_MAPS}/${instanz}.map"
    gruen "${MQTT_MAPS}/${instanz}.map"
  else
    # **An der Host-Kante gibt es keinen SNI-Router, sondern einen veroeffentlichten
    # Port** (WP-222): `docker-compose.edge-host.yml` legt 8883 des Brokers auf die
    # Maschine. Kein Eintrag noetig — und `pruefen` verifiziert den Weg.
    #
    # Hier stand vorher eine Warnung, die den Zustand nicht aenderte („Nodes koennen nur
    # ueber den API-Weg senden") — und genau das hinterliess sie: Nodes mit der Adresse
    # eines Brokers, den niemand erreichte (WP-219).
    echo "Kante ist das nginx dieser Maschine — der Broker veroeffentlicht 8883 selbst."
    echo "  Ein Port je Instanz: eine zweite Instanz hier braucht 8884 (WP-206)."
  fi

  info "Site eintragen"
  if [[ "$(kante)" == "host" ]]; then
    host_site_schreiben "${name}" "${frontend_port}" "${backend_port}"
    gruen "${HOST_SITES}/${name}"
    host_reload "${name}" || exit 1
  else
    proxy_anhaengen "${instanz}"
    sed -e "s|__NAME__|${name}|g" -e "s|__UPSTREAM__|${instanz}-frontend|g" \
      -e "s|__UPSTREAM_BACKEND__|${instanz}-backend|g" \
      -e "s|__ZONE__|$(zonenname "${name}")|g" \
      "${WURZEL}/docker/proxy/site.conf.template" > "${SITES}/${name}.conf"
    gruen "${SITES}/${name}.conf"
    if ! docker compose -p motherplant-edge exec -T proxy nginx -t 2>&1; then
      rot "Die neue Site macht die Proxy-Konfiguration ungueltig — wieder ausgetragen."
      rm -f "${SITES}/${name}.conf"
      exit 1
    fi
    docker compose -p motherplant-edge exec -T proxy nginx -s reload
  fi

  local zugang
  zugang="$(grep -E '^MOTHERPLANT_INITIAL_OWNER_PASSWORD=' "${env}" | cut -d= -f2)"
  cat <<ENDE

$(gruen "✓ ${instanz} steht")

  https://${name}
  MQTT ueber TLS: ${name}:8883$(if [[ "$(kante)" == "container" ]]; then
    echo "   (ein Port fuer alle Instanzen, WP-211)"
  else
    echo "   (Port des Brokers, WP-222)"
  fi)

$(printf '\033[1m%s\033[0m' 'Der erste Zugang:')

  Benutzer:  $(grep -E '^MOTHERPLANT_INITIAL_OWNER_NAME=' "${env}" | cut -d= -f2)
  Passwort:  ${zugang}

  **Ein Einmalschluessel.** Bis er gewechselt ist, beantwortet die Anlage nichts anderes
  (WP-124). Er steht im Klartext in ${env} — nach dem Wechsel dort loeschen.

ENDE
}

# ── aktualisieren ─────────────────────────────────────────────────────────────

befehl_aktualisieren() {
  local nur="${1:-}"
  info "Images bauen"
  # **Einmal bauen, alle fahren dasselbe.** Ein Bau je Instanz waere nicht nur langsam,
  # sondern gefaehrlich: zwei Instanzen liefen auf verschiedenen Staenden, und im Log
  # stuende nichts davon.
  docker compose -f "${WURZEL}/docker/docker-compose.yml" \
    -f "${WURZEL}/docker/docker-compose.prod.yml" build backend frontend

  # **Nur bei der Container-Kante.** Bei `EDGE=host` gehoeren 80 und 443 dem nginx dieser
  # Maschine, und `${PROXY} up -d` versuchte, sie ihm wegzunehmen — bei jedem Update, also
  # genau dann, wenn niemand damit rechnet. `befehl_heilen` hat diese Abfrage seit WP-190;
  # hier fehlte sie (gefunden am 2026-09-06 auf <VPS-IP>, bevor sie zugeschlagen hat).
  if [[ "$(kante)" == "container" ]]; then
    info "Kantenproxy"
    ${PROXY} up -d
    proxy_alle_anhaengen
  fi

  # **Der Deploy-Hook gehoert zum Update**, nicht nur zum Anlegen (WP-212). Eine Instanz,
  # die vor diesem Stand entstanden ist, hat ihn nicht — und ihr Broker laeuft in drei
  # Monaten in ein abgelaufenes Zertifikat.
  info "Zertifikats-Hook"
  zert_hook_schreiben || rot "Hook nicht geschrieben (Rechte?) — WP-212"

  for verzeichnis in "${INSTANZEN}"/*/; do
    [[ -d "${verzeichnis}" ]] || continue
    local instanz; instanz="$(basename "${verzeichnis}")"
    [[ -z "${nur}" || "${nur}" == "${instanz}" ]] || continue
    info "${instanz}"
    # **Die Site aus der Vorlage neu schreiben** (WP-191). Sie ist eine erzeugte Datei, und
    # bis hierher erreichte eine Aenderung an der Vorlage eine laufende Instanz **nie**:
    # `anlegen` schrieb sie einmal, `aktualisieren` fasste sie nicht an. Die
    # Mengenbegrenzung aus WP-191 waere damit auf jeder bestehenden Instanz ausgeblieben,
    # ohne dass irgendwo etwas fehlgeschlagen waere — dieselbe Klasse Fehler wie die
    # Warnung in WP-219, die den Zustand nicht aenderte.
    #
    # `host_reload` prueft mit `nginx -t` und traegt die Site bei einem Fehler wieder aus;
    # auf dieser Maschine haengen fremde Websites am selben nginx.
    if [[ "$(kante)" == "host" ]]; then
      local site_name site_port site_backend_port
      site_name="$(grep -E '^PUBLIC_HOSTNAME=' "${verzeichnis}/.env" | cut -d= -f2)"
      site_port="$(grep -E '^FRONTEND_PORT=' "${verzeichnis}/.env" | cut -d= -f2)"
      # **`|| true`, hier und nur hier.** `FRONTEND_PORT` und `PUBLIC_HOSTNAME` gibt es
      # auf jeder Instanz seit `anlegen` garantiert; `STREAM_BACKEND_PORT` ist neu (WP-261)
      # und fehlt auf jeder bestehenden Instanz beim ersten Lauf nach diesem Update —
      # `grep` liefert dann 1, und ohne `|| true` bricht `set -e` das ganze Skript genau
      # hier ab, mitten im Instanzen-Update, ohne sichtbare Fehlermeldung. Gefunden beim
      # ersten Ausrollen auf site-001: das Skript endete stumm nach "site-001", Exit 1.
      site_backend_port="$(grep -E '^STREAM_BACKEND_PORT=' "${verzeichnis}/.env" | cut -d= -f2 || true)"
      # **Nachruesten fuer Instanzen von vor WP-261/ADR-0031.** `env_ergaenzen` liefe
      # erst nach dieser Site-Schreibung (s. u.) — ohne diesen Schritt schriebe
      # `host_site_schreiben` einen leeren `__BACKEND_PORT__` in eine bestehende Site.
      # **Eine eigene Variable, nicht `BACKEND_PORT`** — die heisst schon etwas anderes
      # (Vorgabe `8000` fuer eine einzelne, lokale Installation, `.env.example`) und
      # steht darum in **jeder** bestehenden Instanz-`.env` bereits, unveraendert von
      # `anlegen` uebernommen. Mit diesem Namen gaebe der `grep` unten faelschlich einen
      # Treffer, und zwei Instanzen auf derselben Maschine haetten denselben Port 8000
      # gewollt.
      if [[ -z "${site_backend_port}" && -n "${site_port}" ]]; then
        site_backend_port="$(host_freier_port $((site_port + 1)))"
        printf 'STREAM_BACKEND_PORT=%s\n' "${site_backend_port}" >> "${verzeichnis}/.env"
        echo "  + STREAM_BACKEND_PORT=${site_backend_port}"
      fi
      if [[ -n "${site_name}" && -n "${site_port}" && -n "${site_backend_port}" ]]; then
        host_site_schreiben "${site_name}" "${site_port}" "${site_backend_port}"
        host_reload "${site_name}" && gruen "${HOST_SITES}/${site_name} neu geschrieben"
      fi
    fi
    # **Erst die Einstellungen, dann starten.** Eine neue Pflichtangabe muss in der `.env`
    # stehen, bevor der Container sie liest — sonst greift sie erst beim naechsten Update.
    env_ergaenzen "${verzeichnis}/.env"
    # Migrationen laufen beim Start des Backends (ADR-0023) — kein eigener Schritt.
    $(compose_fuer "${instanz}") up -d
    # **Nach jedem `up -d`, aber nur bei der Container-Kante.** Compose legt bei einer
    # Aenderung neue Container an, und ein neuer Frontend-Container haengt zwar wieder im
    # Instanznetz — der Proxy aber nicht, wenn *er* neu angelegt wurde. Idempotent, also
    # billig.
    #
    # Bei `EDGE=host` gibt es nichts anzuhaengen: das nginx der Maschine erreicht die
    # Instanz ueber 127.0.0.1. Ohne diese Abfrage meldete `proxy_anhaengen` „Der Proxy
    # laeuft nicht" und gab 1 zurueck — **ein Update, das durchgelaufen ist und trotzdem
    # Fehler meldet**, ist der sichere Weg dazu, dass beim naechsten Mal niemand mehr
    # hinsieht (2026-09-06 auf <VPS-IP> genau so passiert).
    if [[ "$(kante)" == "container" ]]; then
      proxy_anhaengen "${instanz}"
    fi
    # **Den Firmware-Katalog mitziehen.** Er ist Datenbankinhalt **je Instanz**, und seit
    # dem Erstflash im Browser (ADR-0026) kann ein Kunde ohne passende Firmware seinen
    # ersten Node nicht in Betrieb nehmen. Kommt ein Build-Ziel dazu — am 2026-09-07 der
    # M5Stack Atom Lite —, bekaeme es sonst nur, wer eine **neue** Instanz anlegt.
    #
    # Idempotent und billig: vorhandene Artefakte werden nicht neu gebaut, und ein Release,
    # das schon im Katalog steht, bleibt stehen.
    # **Dieselbe Funktion wie `instance.sh firmware`** (WP-214). Sie spielt ein **und**
    # liest danach den Katalog aus der Datenbank.
    #
    # Hier stand ein direkter Aufruf von `firmware_seed.sh` mit `|| rot`. Am 2026-09-07 hat
    # der Benutzer fuenfmal aktualisiert und die Atom-Firmware nie bekommen — und in der
    # Ausgabe war nicht zu sehen, warum: ein Fehlschlag war **eine rote Zeile unter
    # hundert**, und der Katalog wurde nie genannt. `instance.sh firmware site-001` hat es
    # dann in einem Lauf gezeigt.
    #
    # **Der Unterschied ist nicht die Fehlerbehandlung, sondern die Auskunft.** Ein Schritt,
    # dessen Ergebnis man nur an einer anderen Stelle nachsehen kann, gilt als gelungen,
    # solange niemand nachsieht.
    befehl_firmware "${instanz}" \
      || rot "${instanz}: Firmware-Katalog nicht aufgefrischt — Ausgabe oben."
    gruen "${instanz} aktualisiert"
  done

  cat <<'ENDE'

Ein Weg zurueck: die vorige Fassung auschecken und denselben Befehl noch einmal.
Die Datenbank kommt dabei **nicht** mit — eine Migration, die Spalten entfernt, ist
nicht ruecknehmbar. Vor einem Update mit Migration gehoert ein Backup davor
(scripts/backup.sh), und das ist keine Floskel.
ENDE
}

# ── loeschen ──────────────────────────────────────────────────────────────────

befehl_loeschen() {
  local instanz="${1:-}"
  [[ -n "${instanz}" ]] || { rot "Aufruf: instance.sh loeschen <instanz>"; exit 1; }
  [[ -d "${INSTANZEN}/${instanz}" ]] || { rot "${instanz} gibt es nicht."; exit 1; }

  local name
  name="$(grep -E '^PUBLIC_HOSTNAME=' "${INSTANZEN}/${instanz}/.env" | cut -d= -f2)"

  # **Nachfragen, und zwar mit dem Namen.** Das hier loescht die Daten eines Kunden. Ein
  # `-y`-Schalter waere die Bequemlichkeit, die genau einmal zu teuer ist.
  rot "Das loescht ALLE Daten von ${instanz} (${name}): Datenbank, Bilder, Backups."
  read -r -p "Zum Bestaetigen den Instanznamen tippen: " bestaetigung
  [[ "${bestaetigung}" == "${instanz}" ]] || { echo "Abgebrochen."; exit 1; }

  info "MQTT-Eintrag austragen"
  rm -f "${MQTT_MAPS}/${instanz}.map"

  info "Site austragen"
  if [[ "$(kante)" == "host" ]]; then
    rm -f "${HOST_AKTIV}/${name}" "${HOST_SITES}/${name}"
    nginx -t >/dev/null 2>&1 && systemctl reload nginx || true
  else
    rm -f "${SITES}/${name}.conf" "${SITES}/${name}.conf.wartet"
    docker compose -p motherplant-edge exec -T proxy nginx -s reload 2>/dev/null || true
  fi

  info "Proxy aus dem Instanznetz nehmen"
  # **Vor dem `down`.** Ein Netz mit einem fremden Container darin laesst sich nicht
  # entfernen; Compose meldet dann eine Warnung und laesst es stehen — und beim naechsten
  # Anlegen mit demselben Namen haengt der Proxy in einem Netz, das er nicht mehr kennt.
  container="$(proxy_container)"
  [[ -n "${container}" ]] && docker network disconnect "${instanz}_default" "${container}" 2>/dev/null || true

  info "Container und Volumes"
  # `-v` ist der ganze Punkt: ohne das bleiben die Daten des Kunden liegen, und ein
  # gleichnamiger Nachfolger uebernaehme sie.
  $(compose_fuer "${instanz}") down -v --remove-orphans

  info "Zertifikat"
  if [[ "$(kante)" == "host" ]]; then
    certbot delete --cert-name "${name}" --non-interactive 2>/dev/null \
      || echo "  (kein Zertifikat gefunden — schon weg)"
  else
    ${PROXY} run --rm --entrypoint certbot certbot delete --cert-name "${name}" --non-interactive \
      2>/dev/null || echo "  (kein Zertifikat gefunden — schon weg)"
  fi

  info "Verzeichnis"
  rm -rf "${INSTANZEN:?}/${instanz}"

  gruen "✓ ${instanz} geloescht"
  cat <<ENDE

Was **nicht** mitgeloescht wurde und von Hand gehoert:

  1. Der DNS-Eintrag fuer ${name}.
  2. Backups am entfernten Ziel (S3, ADR-0016) — sie liegen ausserhalb dieser Maschine
     und sind genau dafuer da, eine Loeschung zu ueberleben. Wer sie mitloeschen will,
     muss es meinen.
ENDE
}

case "${1:-}" in
  anlegen)       shift; befehl_anlegen "$@" ;;
  aktualisieren) shift; befehl_aktualisieren "$@" ;;
  loeschen)      shift; befehl_loeschen "$@" ;;
  liste)         befehl_liste ;;
  heilen)        befehl_heilen ;;
  zertifikate)   shift; befehl_zertifikate "$@" ;;
  firmware)      shift; befehl_firmware "$@" ;;
  sichern)       shift; befehl_sichern "$@" ;;
  pruefen)       befehl_pruefen ;;
  *)
    cat <<'ENDE'
Kundeninstanzen verwalten (ADR-0025, WP-185).

  instance.sh anlegen <instanz> <hostname> <e-mail>
  instance.sh liste
  instance.sh heilen              (Instanzen + Proxy nach einem Neustart wieder hochziehen)
  instance.sh pruefen             (erreichbar? fuer einen Cronjob, Rueckgabewert zaehlt)
  instance.sh zertifikate         (nach einer Erneuerung: Broker neu starten)
  instance.sh firmware [instanz]  (nur Firmware einspielen und den Katalog zeigen)
  instance.sh sichern [instanz]   (sichern UND zurueckspielen — sonst ist es kein Backup)
  instance.sh aktualisieren [instanz]
  instance.sh loeschen <instanz>

Beispiel:
  sudo bash scripts/instance.sh anlegen site-001 site-001.motherplant.io mail@example.org
ENDE
    exit 1 ;;
esac
