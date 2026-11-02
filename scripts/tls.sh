#!/usr/bin/env bash
# Ein oeffentlich vertrautes Zertifikat holen und die Anlage darauf umstellen (WP-124).
#
#   sudo bash scripts/tls.sh app.motherplant.io betreiber@example.org
#
# Danach ist die Oberflaeche unter https://<domain> erreichbar, Port 80 leitet dorthin um,
# und das Sitzungscookie traegt `Secure`. Die Verlaengerung uebernimmt der `certbot`-Dienst.
#
# **Warum das nicht in install.sh steckt.** install.sh richtet einen Server ein, der
# nichts ins Internet oeffnet — eine Entscheidung, die der Betreiber treffen muss. Dieses
# Skript ist genau diese Entscheidung, und es verlangt zwei Angaben, die niemand raten
# kann: die Domain und eine E-Mail-Adresse fuer Let's Encrypts Ablaufwarnungen.
set -euo pipefail

DOMAIN="${1:-}"
EMAIL="${2:-}"
COMPOSE="docker compose -f docker/docker-compose.yml --profile tls"

rot()  { printf '\033[31m%s\033[0m\n' "$*"; }
gruen(){ printf '\033[32m%s\033[0m\n' "$*"; }
info() { printf '\n\033[1m── %s\033[0m\n' "$*"; }

if [[ -z "${DOMAIN}" || -z "${EMAIL}" ]]; then
  rot "Aufruf: sudo bash scripts/tls.sh <domain> <e-mail>"
  exit 1
fi
if [[ "${EUID}" -ne 0 ]]; then
  rot "Bitte als root ausfuehren."
  exit 1
fi
cd "$(dirname "${BASH_SOURCE[0]}")/.."
[[ -f .env ]] || { rot "Keine .env — erst scripts/install.sh ausfuehren."; exit 1; }

# ── 1. Zeigt die Domain ueberhaupt hierher? ─────────────────────────────────────
#
# Die Pruefung vorweg, weil Let's Encrypt bei Fehlschlaegen **Kontingente pro Woche**
# fuehrt. Ein falscher DNS-Eintrag kostet sonst fuenf Versuche und danach eine Stunde
# Wartezeit, in der niemand versteht, warum es nicht weitergeht.
info "DNS pruefen"
ZIEL_IP="$(getent ahostsv4 "${DOMAIN}" | awk 'NR==1{print $1}')"
EIGENE_IP="$(curl -fsS --max-time 10 https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}')"
if [[ -z "${ZIEL_IP}" ]]; then
  rot "${DOMAIN} loest nicht auf. A-Record setzen und ein paar Minuten warten."
  exit 1
fi
if [[ "${ZIEL_IP}" != "${EIGENE_IP}" ]]; then
  rot "${DOMAIN} zeigt auf ${ZIEL_IP}, dieser Server ist ${EIGENE_IP}."
  rot "Let's Encrypt holt die Pruefdatei bei ${ZIEL_IP} ab und wird sie nicht finden."
  exit 1
fi
gruen "${DOMAIN} → ${ZIEL_IP}, das ist dieser Server"

# ── 2. .env ─────────────────────────────────────────────────────────────────────
#
# Beides gehoert zusammen und wird darum zusammen gesetzt: der Proxy braucht den Namen
# fuer das Zertifikat, und das Sitzungscookie darf ab jetzt nur noch verschluesselt
# hinausgehen. Ein `Secure`-Cookie ohne TLS meldet sich nicht ab — es wird schlicht nie
# gesetzt, und die Anmeldung scheitert ohne erkennbaren Grund. Darum in dieser Reihenfolge.
info ".env ergaenzen"
setze() {
  if grep -qE "^${1}=" .env; then
    sed -i "s|^${1}=.*|${1}=${2}|" .env
  else
    printf '%s=%s\n' "$1" "$2" >> .env
  fi
}
setze PUBLIC_HOSTNAME "${DOMAIN}"
setze MOTHERPLANT_SESSION_COOKIE_SECURE true
# **Ohne diese Zeile blockiert Next.js seine eigenen JS-Dateien** (WP-067, erneut in
# WP-124). Die Oberflaeche laeuft als Dev-Server, und der erlaubt seine Dev-Ressourcen nur
# Hosts aus `allowedDevOrigins`; die Vorgaben in `frontend/next.config.ts` decken die
# privaten Netzbereiche und `*.local` ab — ein oeffentlicher Hostname faellt durch.
#
# Der Fehler ist deshalb so teuer, weil er nicht wie einer aussieht: das serverseitig
# gerenderte HTML kommt mit 200 an, die Seite steht vollstaendig da — und reagiert auf
# nichts. Keine Anmeldemaske, obwohl die Anmeldepflicht an ist, denn die Abfrage des
# Anmeldezustands laeuft im Browser und kommt nie dazu. Genau so gemeldet: „ich werde da
# nicht mal nach einem user/pw gefragt."
setze MOTHERPLANT_DEV_ORIGINS "${DOMAIN}"
gruen "PUBLIC_HOSTNAME=${DOMAIN} · Sitzungscookie nur noch ueber TLS · Dev-Origin gesetzt"

# **Die systemd-Unit aus WP-277 kennt PUBLIC_HOSTNAME noch nicht**, falls sie vor diesem
# Lauf entstanden ist (der Normalfall: install.sh legt sie ohne TLS an, TLS kommt meist
# erst danach dazu). Ohne dieses Nachziehen wuerde ein Neustart des Hosts den Stack ohne
# `--profile tls` starten — der Proxy bliebe aus, genau das Problem, das WP-277 beheben
# sollte, nur fuer den TLS-Fall. Nur ausgefuehrt, wenn die Unit ueberhaupt existiert
# (auf einer Cloud-Maschine, ROLLE=cloud in install.sh, legt niemand sie an — WP-279).
if [[ -f /etc/systemd/system/motherplant-compose.service ]]; then
  info "systemd-Unit aktualisieren"
  source "$(dirname "${BASH_SOURCE[0]}")/lib/systemd_unit.sh"
  motherplant_compose_unit_einrichten "$(pwd)"
  gruen "motherplant-compose.service jetzt mit --profile tls"
fi

# ── 3. Proxy im Notbetrieb starten ──────────────────────────────────────────────
#
# Ohne Zertifikat faehrt er auf Port 80 hoch und liefert nur die Pruefdatei aus
# (docker/nginx/bootstrap.conf). Genau dafuer ist der Notbetrieb da.
info "Proxy starten"
${COMPOSE} up -d proxy
sleep 3

# ── 4. Zertifikat holen ─────────────────────────────────────────────────────────
info "Zertifikat anfordern"
${COMPOSE} run --rm --entrypoint certbot certbot \
  certonly --webroot -w /var/www/acme \
  -d "${DOMAIN}" --email "${EMAIL}" \
  --agree-tos --no-eff-email --non-interactive

# ── 5. Proxy neu starten, jetzt mit Zertifikat ──────────────────────────────────
#
# Ein Neustart, kein Reload: der Notbetrieb hat eine voellig andere Konfigurationsdatei
# geladen, und `entrypoint.sh` waehlt erst beim Start zwischen beiden.
info "Proxy neu starten"
${COMPOSE} up -d --force-recreate proxy certbot

# Das Backend muss das neue Cookie-Verhalten uebernehmen.
info "Backend und Oberflaeche neu starten"
# Die Oberflaeche muss mit, nicht nur das Backend: `allowedDevOrigins` wird beim Start des
# Dev-Servers gelesen, ein Neuladen im Browser hilft nicht.
docker compose -f docker/docker-compose.yml up -d --force-recreate backend frontend

cat <<ENDE

$(gruen '✓ TLS steht')

  https://${DOMAIN}

  Port 80 leitet dorthin um, das Zertifikat erneuert sich selbst (certbot-Dienst,
  Pruefung alle 12 h, Erneuerung ab 30 Tagen Restlaufzeit).

$(printf '\033[1m%s\033[0m' 'Was jetzt noch zu tun ist:')

  1. ANMELDEN UND DAS PASSWORT WECHSELN. Benutzer und Einmalschluessel nennt
     `scripts/install.sh` am Ende seines Laufs; sie stehen auch in der .env. Bis zum
     Wechsel beantwortet die Anlage nichts anderes.

     Hat diese Installation noch gar keinen Benutzer, legt die Oberflaeche beim ersten
     Aufruf einen an — und wer sich dort eintraegt, wird owner. **Dann als Allererstes**,
     bevor die Adresse bekannt wird.

  2. Firewall pruefen: nach aussen muessen nur 80, 443 und SSH offen sein. Alles andere
     haengt seit WP-124 an 127.0.0.1 (BIND_ADDRESS in der .env).

ENDE
