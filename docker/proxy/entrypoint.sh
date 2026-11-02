#!/bin/sh
# Startet den Kantenproxy (WP-184).
#
# **Er startet auch ohne eine einzige Instanz**, und das ist der Unterschied zum Proxy
# aus WP-124. Dort entscheidet `entrypoint.sh` beim Start ueber *ein* Zertifikat; hier
# kommen und gehen Instanzen im Betrieb, und ein Proxy, der zum Anlegen der ersten
# Instanz schon laufen muss (fuer die ACME-Pruefung auf Port 80), kann nicht verlangen,
# dass bereits eine da ist. Henne und Ei, und die Henne ist der Proxy.
set -eu

mkdir -p /var/www/acme/.well-known/acme-challenge /etc/nginx/sites

# **Eine Site ohne Zertifikat wuerde nginx am Start hindern** — und damit alle anderen
# Instanzen mit. Das ist der teuerste Fehler, den dieser Container machen kann: eine
# einzelne halbfertige Instanz nimmt den ganzen Server mit. Darum vorher aussortieren
# statt hinterher zu scheitern.
for datei in /etc/nginx/sites/*.conf; do
  [ -e "$datei" ] || continue
  name="$(basename "$datei" .conf)"
  if [ ! -f "/etc/letsencrypt/live/${name}/fullchain.pem" ]; then
    echo "nginx: ${name} hat noch kein Zertifikat — vorerst uebergangen." >&2
    mv "$datei" "${datei}.wartet"
  fi
done

nginx -t

# **Erneuerte Zertifikate wirken erst nach einem Reload** (dieselbe Schleife wie in
# docker/nginx/entrypoint.sh). certbot schreibt alle 60 Tage neue Dateien, nginx haelt die
# alten offen — ohne das laeuft ein oeffentlicher Server nach 90 Tagen in ein abgelaufenes
# Zertifikat, an einem Tag, an dem niemand etwas geaendert hat.
#
# **Und sie holt uebergangene Instanzen zurueck:** eine Site, die beim Start kein
# Zertifikat hatte, bekommt es waehrend der Proxy laeuft (die Pruefung braucht ihn ja).
# Ohne diesen Teil bliebe sie liegen, bis jemand den Container neu startet.
(
  while true; do
    sleep 43200 &
    wait $!
    for datei in /etc/nginx/sites/*.conf.wartet; do
      [ -e "$datei" ] || continue
      name="$(basename "$datei" .conf.wartet)"
      if [ -f "/etc/letsencrypt/live/${name}/fullchain.pem" ]; then
        mv "$datei" "/etc/nginx/sites/${name}.conf"
        echo "nginx: ${name} hat jetzt ein Zertifikat — eingebunden."
      fi
    done
    nginx -t 2>/dev/null && nginx -s reload 2>/dev/null || true
  done
) &

exec nginx -g "daemon off;"
