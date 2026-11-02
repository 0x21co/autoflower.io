#!/bin/sh
# Startet den Reverse-Proxy und waehlt dabei das Zertifikat (Spec §58, WP-038c2,
# ADR-0017, WP-124).
#
# **Bedingung sind die Dateien, nicht eine Variable** — dasselbe Prinzip wie beim
# MQTT-TLS-Listener (docker/mosquitto/entrypoint.sh, WP-038c1).
#
# Bis WP-124 endete dieses Skript mit `exit 1`, wenn keine Zertifikate dalagen. Das war
# richtig, solange die einzige Quelle die eigene CA war (scripts/certs.sh) — sie liegt
# vor dem Start bereit oder gar nicht. Mit Let's Encrypt stimmt es nicht mehr: dessen
# Zertifikat entsteht **waehrend** der Proxy laeuft, denn die Domainpruefung holt eine
# Datei ueber Port 80 ab. Ein Proxy, der ohne Zertifikat nicht startet, kann es also nie
# bekommen. Darum jetzt drei Zustaende statt zwei.
set -eu

VORLAGEN=/templates
ACME=/var/www/acme
NAME="${SERVER_NAME:-_}"

mkdir -p "$ACME/.well-known/acme-challenge"

# Reihenfolge mit Absicht: ein echtes, oeffentlich vertrautes Zertifikat schlaegt die
# Haus-CA. Wer beides hat, betreibt die Anlage oeffentlich und hat die CA nur noch fuer
# den Broker.
LE="/etc/letsencrypt/live/${NAME}"
if [ -f "$LE/fullchain.pem" ] && [ -f "$LE/privkey.pem" ]; then
  CERT="$LE/fullchain.pem"; KEY="$LE/privkey.pem"
  echo "nginx: Zertifikat von Let's Encrypt fuer ${NAME}."
elif [ -f /certs/server.crt ] && [ -f /certs/server.key ]; then
  CERT=/certs/server.crt; KEY=/certs/server.key
  echo "nginx: Zertifikat der eigenen CA (certs/server.crt)."
  echo "nginx: Im Browser gibt das eine Warnung. Fuer eine oeffentliche Adresse:" >&2
  echo "nginx:   scripts/tls.sh <domain> <e-mail>" >&2
else
  # **Kein Fehlschlag, sondern Notbetrieb.** Port 80 antwortet, damit die Domainpruefung
  # laufen kann; die Oberflaeche bleibt bewusst unerreichbar, statt sie unverschluesselt
  # anzubieten.
  echo "nginx: noch kein Zertifikat — Notbetrieb auf Port 80 fuer die Domainpruefung." >&2
  echo "nginx:   scripts/tls.sh <domain> <e-mail>  holt es." >&2
  cp "$VORLAGEN/bootstrap.conf" /etc/nginx/nginx.conf
  exec nginx -g "daemon off;"
fi

sed -e "s|__SERVER_NAME__|${NAME}|g" \
    -e "s|__CERT__|${CERT}|g" \
    -e "s|__KEY__|${KEY}|g" \
    "$VORLAGEN/nginx.conf.template" > /etc/nginx/nginx.conf

nginx -t

# **Erneuerte Zertifikate wirken erst nach einem Reload.** certbot schreibt alle 60 Tage
# neue Dateien, nginx haelt die alten offen — ohne diese Schleife laeuft ein oeffentlicher
# Server nach 90 Tagen in ein abgelaufenes Zertifikat, und zwar an einem Tag, an dem
# niemand etwas geaendert hat. Zwoelf Stunden sind reichlich Reserve auf 30 Tage Vorlauf.
(
  while true; do
    sleep 43200
    nginx -t 2>/dev/null && nginx -s reload 2>/dev/null || true
  done
) &

exec nginx -g "daemon off;"
