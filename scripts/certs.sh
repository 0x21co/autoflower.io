#!/usr/bin/env bash
# Zertifikate für den lokalen Hub erzeugen (Spec §58, WP-038c1, Entscheidung F-007).
#
# **Eine kleine eigene CA, kein einzelnes selbst signiertes Zertifikat.** Der Unterschied ist
# der Aufwand danach: ein selbst signiertes Serverzertifikat muss auf jedem Gerät einzeln
# eingetragen werden — und **wieder**, sobald es abläuft oder der Hub eine neue Adresse
# bekommt. Mit einer CA wird einmal die CA verteilt; jedes neue Serverzertifikat gilt dann
# sofort. Bei einem Zelt voller ESP32-Nodes ist das der Unterschied zwischen einmal und
# jedesmal.
#
#   scripts/certs.sh                      Standard: localhost, 127.0.0.1, mqtt, Hostname
#   HOSTS="growbox.local,192.168.1.50" scripts/certs.sh
#   DAYS=825 scripts/certs.sh
#
# Ergebnis in certs/ (per .gitignore ausgeschlossen — ein privater Schlüssel im Repository
# wäre ein Verstoß gegen §58):
#
#   ca.crt      Diese Datei kommt in den Browser und auf die Nodes.
#   ca.key      Bleibt hier. Wer sie hat, kann Zertifikate für alles ausstellen.
#   server.crt  Für Mosquitto (und später den Reverse Proxy).
#   server.key
#
# **Nach dem Einschalten von TLS schweigen Nodes, die die CA nicht kennen** — das sieht aus
# wie eine kaputte Anlage. Erst verteilen, dann umschalten.
set -euo pipefail
cd "$(dirname "$0")/.."

CERT_DIR="${CERT_DIR:-certs}"
DAYS="${DAYS:-825}"   # 825 Tage: die Obergrenze, die Browser für Serverzertifikate akzeptieren
HOSTS="${HOSTS:-}"

mkdir -p "$CERT_DIR"
cd "$CERT_DIR"

# Namen, unter denen der Hub erreichbar ist. Ein Zertifikat gilt nur für die Namen, die
# drinstehen — deshalb sind `localhost`, der Containername und die eigene Adresse dabei.
names=("localhost" "mqtt" "backend" "$(hostname)")
ips=("127.0.0.1")
if [[ -n "$HOSTS" ]]; then
  IFS=',' read -r -a extra <<< "$HOSTS"
  for entry in "${extra[@]}"; do
    entry="$(echo "$entry" | xargs)"
    [[ -z "$entry" ]] && continue
    if [[ "$entry" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then ips+=("$entry"); else names+=("$entry"); fi
  done
fi

alt=""
index=1
for name in "${names[@]}"; do alt+="DNS.${index} = ${name}"$'\n'; ((index++)); done
index=1
for ip in "${ips[@]}"; do alt+="IP.${index} = ${ip}"$'\n'; ((index++)); done

if [[ -f ca.key && -f ca.crt ]]; then
  echo "CA vorhanden — wird weiterbenutzt (Geräte behalten ihr Vertrauen)."
else
  echo "── Eigene CA erzeugen"
  openssl req -x509 -newkey rsa:4096 -sha256 -days 3650 -nodes \
    -keyout ca.key -out ca.crt \
    -subj "/CN=AutoFlower Local CA/O=AutoFlower" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" 2>/dev/null
  chmod 600 ca.key
fi

echo "── Serverzertifikat erzeugen für: ${names[*]} ${ips[*]}"
cat > server.cnf <<CNF
[req]
distinguished_name = dn
prompt = no
[dn]
CN = ${names[0]}
O = AutoFlower
[ext]
subjectAltName = @alt
basicConstraints = CA:FALSE
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
[alt]
${alt}
CNF

openssl req -new -newkey rsa:2048 -nodes -keyout server.key -out server.csr \
  -config server.cnf 2>/dev/null
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
  -out server.crt -days "$DAYS" -sha256 -extfile server.cnf -extensions ext 2>/dev/null
rm -f server.csr server.cnf ca.srl 2>/dev/null || true

# Mosquitto liest die Dateien als Benutzer `mosquitto` (UID 1883) — ein Schlüssel, den nur
# root lesen kann, endet in „Unable to load server key file", und der Broker startet dann
# **ohne** TLS-Listener. Genau dieser Fall ist in WP-038b schon einmal passiert.
chmod 644 server.crt ca.crt
chmod 644 server.key

echo
echo "Fertig in ${CERT_DIR}/:"
openssl x509 -in server.crt -noout -dates -ext subjectAltName | sed 's/^/  /'
echo
echo "Nächste Schritte:"
echo "  1. MQTT_TLS_PORT setzen und den Stack neu starten — Listener 8883 kommt dazu, 1883"
echo "     bleibt. Erst umstellen, wenn alle Nodes die CA kennen."
echo "  2. ${CERT_DIR}/ca.crt auf die Nodes und in den Browser bringen."
echo "  3. Prüfen:"
echo "     docker compose -f docker/docker-compose.yml exec mqtt \\"
echo "       mosquitto_pub -h localhost -p 8883 --cafile /mosquitto/certs/ca.crt \\"
echo "       -t test/tls -m hallo"
