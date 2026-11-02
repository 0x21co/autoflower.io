#!/bin/sh
# Startet Mosquitto — mit Zugangsdaten, wenn welche gesetzt sind (Spec §58, WP-038b).
#
# **Warum ein Skript und keine Konfiguration:** Mosquitto liest keine Umgebungsvariablen. Die
# Wahl zwischen „anonym erlaubt" und „Zugangsdaten noetig" muss also beim Start getroffen
# werden, und sie soll an **einer** Variable haengen — sonst steht in der Konfiguration etwas
# anderes als in der Compose-Datei, und niemand merkt es.
#
# Ohne `MQTT_PASSWORD` bleibt alles wie bisher: anonymer Zugang, weil eine Box im Heimnetz
# (ADR-0001) sonst nach dem ersten `docker compose up` nicht funktioniert und die Sperre
# abgeschaltet wird, statt sie zu verstehen. Mit Passwort ist anonym **aus** — nicht
# „zusaetzlich erlaubt": ein Broker, der beides annimmt, ist ein offener Broker mit
# Zusatzaufwand.
set -eu

# `docker-compose.instance.yml` entfernt absichtlich alle direkten Broker-Ports. Erst
# eines der beiden Kanten-Overlays stellt den externen Weg wieder her. Wird es bei einem
# manuellen Compose-Aufruf vergessen, ist ein intern gesunder Broker schlimmer als ein
# harter Startfehler: Healthcheck und Backend bleiben gruen, waehrend alle Nodes
# verstummen. Entwicklungs- und Hub-Stacks setzen REQUIRED nicht und bleiben unveraendert.
if [ "${MOTHERPLANT_EDGE_OVERLAY_REQUIRED:-false}" = "true" ]; then
  case "${MOTHERPLANT_EDGE_OVERLAY:-}" in
    host|container) ;;
    *)
      echo "mosquitto: FEHLER: Kundeninstanz ohne Kanten-Overlay gestartet." >&2
      echo "mosquitto: docker-compose.edge-host.yml oder docker-compose.edge-container.yml fehlt." >&2
      exit 1
      ;;
  esac
fi

SOURCE=/mosquitto/config/mosquitto.conf
RUNTIME=/mosquitto/config/runtime.conf
PASSWD=/mosquitto/config/passwd

# Die gemountete Konfiguration ist schreibgeschuetzt (`:ro`) — also eine Arbeitskopie.
cp "$SOURCE" "$RUNTIME"

if [ -n "${MQTT_PASSWORD:-}" ]; then
  USER="${MQTT_USERNAME:-motherplant}"
  mosquitto_passwd -c -b "$PASSWD" "$USER" "$MQTT_PASSWORD"
  chmod 0600 "$PASSWD"
  # **Der Eigentuemer muss stimmen.** Mosquitto startet als root und legt die Rechte danach
  # ab (Vorgabe: Benutzer `mosquitto`) — eine Passwortdatei, die nur root lesen kann, endet
  # in „Error: Unable to open pwfile", und der Broker laeuft ohne sie weiter. Beim ersten
  # Anlauf genau so passiert.
  chown mosquitto:mosquitto "$PASSWD" "$RUNTIME" 2>/dev/null || true

  # `allow_anonymous true` aus der Vorlage entfernen und ersetzen. Die letzte Angabe gewinnt
  # bei Mosquitto zwar ohnehin, aber eine Konfiguration mit zwei widersprechenden Zeilen ist
  # eine Falle fuer den, der sie liest.
  sed -i '/^allow_anonymous /d' "$RUNTIME"
  {
    echo ""
    echo "# Von entrypoint.sh gesetzt, weil MQTT_PASSWORD gesetzt ist (WP-038b)."
    echo "allow_anonymous false"
    echo "password_file $PASSWD"
  } >> "$RUNTIME"
  echo "mosquitto: Zugangsdaten aktiv (Benutzer '$USER'), anonymer Zugang aus" >&2
else
  echo "mosquitto: ANONYMER ZUGANG — wer im selben Netz ist, kann Messwerte einspeisen." >&2
  echo "mosquitto: MQTT_PASSWORD setzen, um das zu aendern (Spec §58, WP-038b)." >&2
fi

# ── TLS (Spec §58, WP-038c1, Entscheidung F-007) ────────────────────────────────
#
# Der TLS-Listener kommt **neben** 1883, nicht anstelle. Das ist der Punkt, an dem eine
# Anlage sonst verstummt: bestehende Nodes kennen die CA noch nicht, und ein Broker, der nur
# noch TLS annimmt, sieht dann aus wie ein Broker, der abgestuerzt ist. Erst verteilen, dann
# 1883 abschalten — und das ist eine Entscheidung des Betreibers, keine dieses Skripts.
#
# Bedingung sind die **Dateien**, nicht eine Variable: ein Listener, der eingeschaltet ist,
# aber kein Zertifikat findet, laesst Mosquitto gar nicht starten.
# ── Ein oeffentliches Zertifikat (Let's Encrypt), falls eines eingehaengt ist ───
#
# **Der Weg fuer eine Cloud-Instanz** (WP-211). Dort gibt es keine Haus-CA — die gehoert zum
# Hub (ADR-0017) —, sondern ein Let's-Encrypt-Zertifikat je Hostname, das certbot im
# Kantenprojekt verwaltet. `MQTT_TLS_DIR` zeigt auf dessen `live/<hostname>/`.
#
# **Kein `cafile`.** Der pruefte *Client*-Zertifikate, und die verlangt dieser Listener
# nicht (`require_certificate false`) — die Nodes weisen sich mit Benutzer/Passwort aus. Ein
# `cafile` waere hier eine Zeile, die aussieht wie Sicherheit und keine ist.
#
# **Warum der Broker das Zertifikat selbst haelt**, obwohl ein Proxy davor steht: der
# verteilt nach dem Namen aus dem TLS-Handshake (`ssl_preread`) und **entschluesselt
# nicht**. Er kann es also nicht fuer den Broker vorhalten.
if [ -n "${MQTT_TLS_DIR:-}" ] && [ -f "$MQTT_TLS_DIR/fullchain.pem" ] \
   && [ -f "$MQTT_TLS_DIR/privkey.pem" ]; then
  # Kopie, nicht Mount: der Mount ist schreibgeschuetzt, und Mosquitto laeuft nach dem
  # Start als `mosquitto` und muss den Schluessel lesen koennen. Dieselbe Falle wie bei der
  # Passwortdatei, nur mit einem stilleren Ende.
  install -d -m 0755 /mosquitto/tls
  cp "$MQTT_TLS_DIR/fullchain.pem" /mosquitto/tls/server.crt
  cp "$MQTT_TLS_DIR/privkey.pem" /mosquitto/tls/server.key
  chmod 0644 /mosquitto/tls/server.crt
  chmod 0640 /mosquitto/tls/server.key
  chown -R mosquitto:mosquitto /mosquitto/tls 2>/dev/null || true
  {
    echo ""
    echo "# Von entrypoint.sh gesetzt, weil MQTT_TLS_DIR ein Zertifikat enthaelt (WP-211)."
    echo "listener 8883"
    echo "certfile /mosquitto/tls/server.crt"
    echo "keyfile /mosquitto/tls/server.key"
    echo "require_certificate false"
    echo "tls_version tlsv1.2"
  } >> "$RUNTIME"
  echo "mosquitto: TLS-Listener 8883 mit oeffentlichem Zertifikat ($MQTT_TLS_DIR)" >&2

  # **Die Kopie veraltet, wenn certbot erneuert** — Mosquitto liest Zertifikate nicht neu.
  # Alle 90 Tage laeuft ein Broker sonst in ein abgelaufenes Zertifikat, an einem Tag, an
  # dem niemand etwas geaendert hat. `scripts/instance.sh zertifikate` startet die Broker
  # neu; der Cronjob-Eintrag steht in `docs/CLOUD.md`. **Das ist eine bekannte Luecke und
  # kein Entwurf** (WP-212).
  TLS_FERTIG=1
fi

# **Der Haus-CA-Weg bleibt unveraendert** — er gilt fuer den Hub (ADR-0017). Er kommt nur
# dran, wenn oben kein oeffentliches Zertifikat lag: zwei `listener 8883` waeren ein
# Startfehler, und der sah bei Mosquitto schon einmal wie ein TLS-Problem aus statt wie
# eine doppelte Zeile (WP-124).
CERTS=/mosquitto/certs
if [ "${TLS_FERTIG:-0}" = "0" ] && [ -f "$CERTS/server.crt" ] && [ -f "$CERTS/server.key" ] && [ -f "$CERTS/ca.crt" ]; then
  # Mosquitto laeuft nach dem Start als `mosquitto` und muss den Schluessel lesen koennen.
  # Der Mount ist schreibgeschuetzt, `chown` geht darauf also nicht — deshalb eine Kopie.
  # Genau dieselbe Falle wie bei der Passwortdatei, nur mit einem stilleren Ende: der Broker
  # startet, der TLS-Listener fehlt, und der Fehler steht in Zeile 4 des Logs.
  install -d -m 0755 /mosquitto/tls
  cp "$CERTS/server.crt" "$CERTS/ca.crt" /mosquitto/tls/
  cp "$CERTS/server.key" /mosquitto/tls/server.key
  chmod 0644 /mosquitto/tls/server.crt /mosquitto/tls/ca.crt
  chmod 0640 /mosquitto/tls/server.key
  chown -R mosquitto:mosquitto /mosquitto/tls 2>/dev/null || true

  {
    echo ""
    echo "# Von entrypoint.sh gesetzt, weil $CERTS Zertifikate enthaelt (WP-038c1)."
    echo "listener 8883"
    echo "cafile /mosquitto/tls/ca.crt"
    echo "certfile /mosquitto/tls/server.crt"
    echo "keyfile /mosquitto/tls/server.key"
    # Keine Client-Zertifikate: die Nodes weisen sich mit Benutzer/Passwort aus (WP-038b),
    # und ein Zertifikat pro Node auszurollen ist eine eigene Entscheidung, nicht ein
    # Nebeneffekt davon, dass hier Dateien liegen.
    echo "require_certificate false"
    # TLS 1.2 als Untergrenze. Die ESP32-Bibliotheken (mbedTLS) koennen 1.2; alles darunter
    # ist seit Jahren gebrochen.
    echo "tls_version tlsv1.2"
    # **Hier stand bis WP-124 `allow_anonymous false` und `password_file` ein zweites Mal.**
    # Beides ist bei Mosquitto global, solange `per_listener_settings` aus ist — es gilt
    # also ohnehin fuer jeden Listener. Doppelt angegeben ist `password_file` ein Fehler,
    # und zwar ein toedlicher: „Duplicate password_file value in configuration", der Broker
    # startet nicht.
    #
    # Getroffen hat das genau die Kombination, die `scripts/install.sh` erzeugt — ein
    # zufaelliges MQTT-Passwort **und** Zertifikate. Jede Anlage nach Anleitung eingerichtet
    # hatte danach einen Broker in der Absturzschleife, und das sah aus wie ein Problem mit
    # TLS, nicht wie eine doppelte Zeile.
  } >> "$RUNTIME"
  echo "mosquitto: TLS-Listener 8883 aktiv (1883 bleibt offen — erst die CA verteilen)" >&2
else
  echo "mosquitto: kein TLS. scripts/certs.sh erzeugt die Zertifikate (WP-038c1)." >&2
fi

# ── Zugangsdaten je Node (WP-213, ADR-0028) ─────────────────────────────────────
#
# **Das Backend schreibt, dieser Broker liest.** Liegt die Passwortdatei da, gilt sie
# **anstelle** der oben erzeugten: sie enthaelt den Dienstbenutzer und jeden Node mit
# eigenem Konto (das Backend rechnet beide Hashes, `devices/mqtt_auth.py`). Zwei
# `password_file`-Zeilen waeren ein Startfehler — genau der aus WP-124, der wie ein
# TLS-Problem aussah.
#
# **Fehlt die Datei, bleibt alles wie vorher.** Ein Broker, der wegen fehlender
# Zugangsdaten je Node nicht startet, waere ein Ausfall aus Vorsicht.
AUTH=/mosquitto/auth
EIGEN=/mosquitto/authpriv

# **Eine Kopie, nicht der Mount — genau wie beim Zertifikat oben.** Das Backend schreibt die
# Dateien als sein eigener Benutzer (UID 10001) mit `0640`; Mosquitto laeuft nach dem Start
# als `mosquitto` und koennte sie **nicht lesen**. Der Fehler dafuer heisst „Unable to open
# pwfile", und der Broker laeuft dann ohne Zugangsdaten weiter oder startet nicht — dieselbe
# Falle wie bei der Passwortdatei in WP-038b und beim Signierschluessel in WP-186b, jetzt
# zum dritten Mal.
#
# **Und es ist zugleich die Antwort auf eine Warnung des Brokers:** „File has world readable
# permissions / owner is not mosquitto. Future versions will refuse to load this file."
# Am 2026-09-07 an `eclipse-mosquitto:2.0.20` gesehen, bevor es zugeschlagen hat.
#
# **2026-09-08, echter Ausfall auf site-001 (mehrere Minuten ohne Messwerte):** die
# Zeilen unten standen vorher auf `chmod 0700`/`0600`. Die erste, naheliegende Spur war
# ein stiller `chown`-Fehlschlag — stimmt so nicht ganz: die eigentliche Ursache ist die
# Race Condition beim Beobachter weiter unten (`vorher=""`), der beim Start **gleichzeitig**
# mit `exec mosquitto` dieselbe Datei neu schrieb. `0700`/`0600` machte diese Race nur
# **sichtbar** als harten Absturz, weil eine Kopie mitten im zweiten Schreibvorgang
# vorübergehend falsch berechtigt sein konnte. Mit der Race-Fix bleibt das hier trotzdem
# auf grosszügigeren Rechten (0644 statt 0600) — nicht als Ersatz für die eigentliche
# Behebung, sondern als zweite, unabhängige Absicherung nach demselben Prinzip wie beim
# TLS-Schluessel.
#
# **Derselbe Fall stand hier schon einmal, beim TLS-Schluessel oben** (Zeile ~90): dort
# sind Verzeichnis und Dateien bewusst so weit offen (`0755`/`0644`/`0640`), dass sie
# auch **ohne** einen erfolgreichen `chown` fuer `mosquitto` lesbar bleiben — der
# `chown` ist dort nur die zusaetzliche Praezisierung, nie die Voraussetzung. Dasselbe
# jetzt hier: dieses Verzeichnis existiert ausschliesslich innerhalb dieses einen
# Containers, nie als Mount nach aussen — welt-lesbar heisst hier „lesbar fuer den
# Container selbst", nicht „lesbar fuer irgendjemanden ausserhalb".
auth_kopieren() {
  [ -f "$AUTH/passwd" ] || return 1
  install -d -m 0755 "$EIGEN"
  cp "$AUTH/passwd" "$EIGEN/passwd"
  [ -f "$AUTH/acl" ] && cp "$AUTH/acl" "$EIGEN/acl"
  chmod 0644 "$EIGEN/passwd"
  [ -f "$EIGEN/acl" ] && chmod 0644 "$EIGEN/acl"
  chown -R mosquitto:mosquitto "$EIGEN" 2>/dev/null || true
  return 0
}

# Die Konfiguration auf die Kopie zeigen lassen. **Erst loeschen, dann schreiben:** zwei
# `password_file`-Zeilen sind ein Startfehler, und zwar der aus WP-124, der wie ein
# TLS-Problem aussah.
auth_eintragen() {
  sed -i '/^password_file /d;/^acl_file /d' "$RUNTIME"
  {
    echo ""
    echo "# Von entrypoint.sh gesetzt, weil $AUTH/passwd vorliegt (WP-213)."
    echo "password_file $EIGEN/passwd"
    [ -f "$EIGEN/acl" ] && echo "acl_file $EIGEN/acl"
  } >> "$RUNTIME"
}

GESTARTET_MIT="$(stat -c '%Y %s' "$AUTH/passwd" "$AUTH/acl" 2>/dev/null || true)"
if auth_kopieren; then
  auth_eintragen
  echo "mosquitto: Zugangsdaten je Node aus $AUTH (ACL: $([ -f "$EIGEN/acl" ] && echo ja || echo nein))" >&2
else
  echo "mosquitto: keine Zugangsdaten je Node in $AUTH — es gilt das gemeinsame Konto (WP-213)." >&2
fi

# **Der Broker sieht selbst nach, statt sich anstossen zu lassen** (ADR-0028, Entscheidung 3).
# Mosquitto liest seine Konfiguration und damit `password_file`/`acl_file` bei `SIGHUP` neu;
# das Backend kann aber kein Signal in einen anderen Container schicken — und soll es nicht
# koennen, denn dafuer braeuchte es den Docker-Socket, also den Zugang zur ganzen Maschine
# (dieselbe Ueberlegung wie in WP-212).
#
# **Die Schleife laeuft unbedingt, nicht nur wenn die Dateien schon da sind.** Beim ersten
# Start einer Instanz gewinnt der Broker das Rennen gegen das Backend, das sie schreibt —
# am 2026-09-07 genau so beobachtet. Ohne diesen Fall haette die erste Instanz dauerhaft
# ohne Konten je Node gelaufen, bis irgendwann jemand den Broker neu startet, und **nichts**
# haette darauf hingewiesen.
#
# 5 s: schnell genug, dass ein frisch eingerichteter Node bei seinem ersten Verbindungsversuch
# schon durchkommt, und selten genug, dass es nichts kostet.
#
# **2026-09-08, echte Ursache des Ausfalls, nicht nur das Symptom vom Nachmittag.**
# `vorher=""` liess die erste Runde dieser Schleife **immer** sofort auslösen — ohne die
# `sleep 5` am Ende abzuwarten, weil die Prüfung vor dem Schlaf steht. Diese erste Runde
# lief also nahezu **zeitgleich** mit dem `exec mosquitto` weiter unten: der
# Hintergrundprozess kopierte die Zugangsdaten ein zweites Mal (Verzeichnis anlegen,
# Datei schreiben, Rechte setzen), während Mosquitto im selben Augenblick genau diese
# Datei zum ersten Mal öffnete — eine echte Race Condition zwischen zwei Prozessen, kein
# Berechtigungsproblem (das vorher vermutete `chmod 0700`/`chown` war eine Spur, aber
# nicht die Ursache; das grosszügigere `chmod 0644` blieb trotzdem sinnvoll, weil ein
# zweiter Kopiervorgang mitten im Schreiben sonst je nach Ausgang wieder auf `0600`
# hätte enden können). Der Vergleichswert startet jetzt mit dem Stand, den die
# synchrone Kopie oben bereits gesetzt hat — die erste Runde meldet dann korrekt „keine
# Änderung" und wartet die vollen 5 Sekunden, bevor sie das erste Mal wirklich prüft.
(
  vorher="$GESTARTET_MIT"
  while :; do
    jetzt="$(stat -c '%Y %s' "$AUTH/passwd" "$AUTH/acl" 2>/dev/null || true)"
    if [ -n "$jetzt" ] && [ "$jetzt" != "$vorher" ]; then
      # **Erst die Kopie erneuern, dann anstossen.** Ein `SIGHUP` auf die alte Kopie laedt
      # genau das, was schon geladen war — und der neue Node bliebe draussen, ohne dass
      # irgendwo ein Fehler steht.
      if auth_kopieren; then
        auth_eintragen
        pid="$(pidof mosquitto 2>/dev/null || true)"
        if [ -n "$pid" ]; then
          kill -HUP $pid 2>/dev/null \
            && echo "mosquitto: Zugangsdaten je Node neu gelesen" >&2
        fi
      fi
    fi
    vorher="$jetzt"
    sleep 5
  done
) &

exec /usr/sbin/mosquitto -c "$RUNTIME"
