#!/usr/bin/env bash
# Qualitaetsgate. Muss vor jedem Commit gruen sein (siehe CLAUDE.md).
#
# Laeuft im Container (ADR-0006) — auf dem Host wird kein Python vorausgesetzt.
#
#   scripts/check.sh            alles
#   scripts/check.sh fast       alles ausser pytest (braucht keine Datenbank)
#   scripts/check.sh lint       nur ruff (check + format)
#   scripts/check.sh types      nur mypy
#   scripts/check.sh test       nur pytest
#   scripts/check.sh frontend   nur Typecheck, ESLint, Prettier, i18n-Woerterbuch, Formular-Zuklappen
#   scripts/check.sh infra      nur die host-seitigen Konfigurations-Abgleiche (Compose, Mosquitto,
#                               nginx, systemd, Dockerfile, Cloud-Instanz-Skripte — siehe unten)
#   scripts/check.sh firmware   nur die nativen Firmware-Tests
#
# **Ein Teilbereich ist ein Teilbereich** (WP-141). Bis dahin galt der Schalter nur fuer
# die vier Backend-Schritte, und `check.sh lint` fuhr Frontend und Firmware trotzdem mit —
# wer zwei Minuten anforderte, bekam zehn. Die host-seitigen Konfigurations-Abgleiche waren
# davon nicht erfasst und liefen bis WP-457 bei **jedem** Bereich mit, auch bei `lint` oder
# `types` — jetzt eigener Bereich `infra`, wie die anderen Teil der Vorgabe `fast`/`all`.
set -euo pipefail
cd "$(dirname "$0")/.."

COMPOSE=(docker compose -f docker/docker-compose.yml)

want="${1:-all}"
case "$want" in
  all|fast|lint|types|test|frontend|infra|firmware) ;;
  *)
    echo "Unbekannter Bereich '$want'. Erlaubt: all, fast, lint, types, test, frontend, infra, firmware." >&2
    exit 2
    ;;
esac

soll() {
  # `fast` ist alles ausser dem Testlauf.
  [[ "$want" == all || "$want" == "$1" || ( "$want" == fast && "$1" != test ) ]]
}

fail=0
begonnen=$(date +%s)
titel() { printf '\n\033[1m── %s\033[0m\n' "$1"; }

# **Docker laeuft nicht** und **ich darf nicht an Docker** sind zwei verschiedene Lagen,
# und die zweite als die erste zu melden schickt jeden in die falsche Richtung. Auf dem
# Server ist genau das passiert: der Daemon lief, die Gruppe fehlte.
if ! docker_fehler=$(docker info 2>&1 >/dev/null); then
  if [[ "$docker_fehler" == *"permission denied"* ]]; then
    echo "Kein Zugriff auf den Docker-Socket. Entweder 'sudo bash scripts/check.sh'," >&2
    echo "oder dauerhaft: sudo usermod -aG docker \$USER (danach neu anmelden)." >&2
  else
    echo "Docker laeuft nicht. AutoFlower wird im Container entwickelt (ADR-0006)." >&2
    echo "$docker_fehler" >&2
  fi
  exit 1
fi

# **Ein Riegel gegen zwei gleichzeitige Laeufe** (WP-141). Beide bauen `motherplant_test`
# mit `DROP DATABASE ... WITH (FORCE)` neu auf — der zweite Lauf zieht dem ersten die
# Datenbank unter den Fuessen weg. Die Fehler, die dabei entstehen, sehen aus wie
# Fehler im Code und sind keine; sie haben schon einmal eine Stunde Fehlersuche gekostet.
SPERRE="${TMPDIR:-/tmp}/motherplant-check.lock"

# **Die Sperre darf nicht daran scheitern, wem die Datei gehoert.** Nach einem
# `sudo bash scripts/check.sh` gehoert sie `root`; ein spaeterer Lauf als normaler Benutzer
# stirbt dann an `exec 9>` mit "Keine Berechtigung" — **bevor** `flock` ueberhaupt drankommt.
# Der Riegel ist damit weg, ohne dass jemand es merkt, und genau das ist am 2026-09-05
# passiert: zwei Laeufe 47 Minuten parallel, ein Sturm aus Fehlern, der nach einer
# Regression aussah und keine war.
if [[ -e "$SPERRE" && ! -w "$SPERRE" ]]; then
  echo "Die Sperrdatei $SPERRE gehoert jemand anderem (vermutlich root, aus einem" >&2
  echo "frueheren 'sudo bash scripts/check.sh'). Damit greift der Riegel gegen zwei" >&2
  echo "gleichzeitige Laeufe nicht." >&2
  echo >&2
  echo "**Erst nachsehen, ob wirklich keiner laeuft** — sonst zerlegen sich beide die" >&2
  echo "Testdatenbank, und die Fehler sehen aus wie Fehler im Code:" >&2
  echo "  ps -eo pid,etime,cmd | grep -E '[p]ytest|[c]heck\.sh'" >&2
  echo "Danach: sudo rm -f $SPERRE" >&2
  exit 1
fi
exec 9>"$SPERRE"
chmod 0666 "$SPERRE" 2>/dev/null || true  # damit der naechste Benutzer sie wieder oeffnen kann
if ! flock -n 9; then
  echo "Es laeuft bereits ein Check (Sperre: $SPERRE)." >&2
  echo "Warten, oder den anderen Lauf beenden — parallel zerlegen sie sich die Testdatenbank." >&2
  echo "  ps -eo pid,etime,cmd | grep -E '[p]ytest|[c]heck\.sh'" >&2
  exit 1
fi

if soll lint || soll types || soll test; then
  # Nur bauen, wenn tatsaechlich ein Backend-Container laeuft — `frontend`, `infra` und
  # `firmware` brauchen ihn nicht, und der Bau kostet bei kaltem Cache spuerbar Zeit (WP-457).
  titel "Image bauen (dev)"
  BACKEND_TARGET=dev "${COMPOSE[@]}" build --quiet backend
fi

# ── Backend: ruff, ruff format, mypy ────────────────────────────────────────────
#
# **Alle drei in einem Container.** Vorher war jeder Schritt ein eigenes
# `docker compose run` — drei Containerstarts fuer drei Kommandos, die dieselbe Umgebung
# brauchen. Der Start kostet auf dieser Maschine mehr als die Pruefung selbst.
statisch=()
soll lint  && statisch+=("ruff check ." "ruff format --check .")
soll types && statisch+=("mypy .")
if [[ ${#statisch[@]} -gt 0 ]]; then
  titel "ruff, mypy"
  skript='rc=0
'
  for befehl in "${statisch[@]}"; do
    skript+="printf '\n\033[1m· %s\033[0m\n' '$befehl'
$befehl || rc=1
"
  done
  skript+='exit $rc'
  "${COMPOSE[@]}" run --rm --no-deps -T backend sh -c "$skript" || fail=1
fi

# ── Backend: pytest ─────────────────────────────────────────────────────────────
#
# **WP-457: vorher standen hier zwei fast identische Bloecke.** Der erste war ein
# Merge-Rest, der trotz "pytest"-Titel `sh -c "$skript"` ausfuehrte — dasselbe
# ruff/mypy-Kommando wie im Abschnitt darueber, kein `pytest`-Aufruf. Bei `check.sh test`
# allein blieb `$skript` sogar unbelegt (die ruff/mypy-Sektion laeuft dann nicht) und
# `set -u` liess das Skript mit "unbound variable" abbrechen. Nur weil `check.sh` meist
# als `all`/`fast` lief, wo `$skript` durch die Lint-Sektion vorbelegt war, ist das nicht
# frueher aufgefallen. Der zweite Block war der tatsaechlich wirksame — dieser hier.
if soll test; then
  titel "pytest"
  # `PYTHONUNBUFFERED`: ohne Terminal puffert pytest seine Ausgabe, und ein laufender
  # Test sieht minutenlang aus wie ein haengender. `--durations` beantwortet die Frage,
  # die man danach immer stellt. `nice`, weil auf dem Server die Produktivinstanz
  # daneben laeuft und ein Testlauf sie nicht ausbremsen soll.
  #
  # Datenbank und Broker muessen hier laufen: die MQTT-Tests gehen gegen den echten
  # Mosquitto. Fehlt er, ueberspringen sie sich selbst — aber dann fehlt Abdeckung.
  #
  # **Erst starten, dann ohne Abhaengigkeiten fahren** (WP-141). `run` ohne `--no-deps`
  # baut laufende Dienste bei der kleinsten Abweichung neu auf — auf diesem Server sind
  # das Broker und Backend der **Produktivinstanz**, mitten im Testlauf. `--no-recreate`
  # startet, was steht, und laesst in Ruhe, was laeuft.
  "${COMPOSE[@]}" up -d --no-recreate db mqtt >/dev/null
  # **Vorgabe: alle Kerne** (CLAUDE.md §7 — jede Sitzung, egal welcher Agent, nutzt die
  # Maschine voll aus; die Produktivinstanz laeuft nicht auf dieser Entwicklungsmaschine).
  # `CHECK_JOBS` ueberschreibt das weiterhin: `0` schaltet die Verteilung ab (ein Prozess),
  # eine Zahl erzwingt genau so viele. Vor WP-457 halbierte der zweite der beiden
  # damaligen Bloecke das versehentlich wieder auf hoechstens 8 — ein Merge-Rest aus einer
  # aelteren Zwei-Kern-Maschine, der die aktuelle Vorgabe im Kommentar zwar nannte, aber
  # nicht umsetzte.
  jobs_vorgabe="$(nproc 2>/dev/null || echo 2)"
  "${COMPOSE[@]}" run --rm --no-deps -T -e PYTHONUNBUFFERED=1 backend \
    nice -n 10 pytest -p no:cacheprovider --durations=20 -n "${CHECK_JOBS:-$jobs_vorgabe}" || fail=1
fi

# ── Oberflaeche ─────────────────────────────────────────────────────────────────
if soll frontend; then
  titel "frontend: typecheck, lint, format"
  # Neuinstallation, wenn die Lockdatei neuer ist als node_modules — die Pruefung auf
  # ein einzelnes Binary reicht nicht: eine neu hinzugefuegte Abhaengigkeit faellt so
  # erst auf, wenn sie fehlt.
  #
  # **Und `-nt` allein reicht auch nicht** (WP-229): ein **leeres** `node_modules` ist
  # neuer als die Lockdatei, also galt es als aktuell — `npm ci` blieb aus, `tsc` fehlte,
  # und der ganze Frontend-Teil des Gates meldete `sh: tsc: not found` und lief weiter.
  # Am 2026-09-07 auf dieser Maschine genau so passiert: das Volume `frontend-modules` war
  # leer und trug ein frisches Datum. **Ein Gate, dessen Frischepruefung ein leeres
  # Verzeichnis besteht, prueft nichts** — und es faellt nicht auf, weil es rot wird, ohne
  # zu sagen warum.
  #
  # `node_modules/.package-lock.json` schreibt npm erst, wenn eine Installation
  # durchgelaufen ist. Damit ist die Bedingung „installiert **und** aktuell".
  "${COMPOSE[@]}" run --rm --no-deps -T --entrypoint sh frontend -c \
    "[ -f node_modules/.package-lock.json ] && [ node_modules -nt package-lock.json ] \
       || npm ci --no-audit --no-fund >/dev/null; npm run --silent test" || fail=1

  # **Waisen im Woerterbuch** — Uebersetzungen, deren deutscher Schluessel im Code nicht
  # mehr vorkommt, damit ein umformulierter Satz nicht wieder eine stille
  # Uebersetzungsluecke hinterlaesst (siehe Kopf von `scripts/i18n_check.py`).
  #
  # **Der einzige Schritt, der auf dem Host laeuft.** Alles andere geht durch den
  # Container (ADR-0006), weil es Node oder eine Datenbank braucht; dieser braucht nur
  # Python und liest Dateien. Fehlt Python auf dem Host, wird er uebersprungen statt
  # zu scheitern — ein fehlendes Werkzeug ist kein Befund.
  titel "frontend: i18n-Woerterbuch"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/i18n_check.py --strict || fail=1
  else
    echo "python3 fehlt auf dem Host — Woerterbuchpruefung uebersprungen."
  fi

  # **Klappen Formulare nach dem Speichern zu?** (WP-205)
  #
  # Auf dem Host wie die Woerterbuchpruefung: es liest `.tsx`-Dateien und braucht nur
  # Python, kein laufendes Frontend. Bis WP-457 lief das unbedingt bei **jedem** Bereich
  # mit, auch bei `check.sh lint` oder `check.sh types` — hierher gehoert es, weil es
  # Frontend-Quellen prueft.
  titel "frontend: Formulare klappen nach dem Speichern zu"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/form_klappe_check.py || fail=1
  else
    echo "python3 fehlt auf dem Host — Pruefung uebersprungen."
  fi
fi

# ── Infrastruktur: Konfigurationsabgleiche ───────────────────────────────────────
#
# **Eigener Bereich seit WP-457.** Diese Pruefungen vergleichen Compose-, Mosquitto-,
# nginx-, systemd- und Dockerfile-Konfiguration sowie Cloud-Instanz-Skripte gegen das,
# was der Code tatsaechlich braucht — reines Python/Bash, kein Docker-Container noetig
# (Begruendung je Pruefung einzeln, siehe unten). Sie liefen vorher **unbedingt bei jedem
# Bereich** mit, auch bei `check.sh lint` — das widersprach dem eigenen Grundsatz "ein
# Teilbereich ist ein Teilbereich" (WP-141), kostete aber praktisch nichts (alle
# zusammen unter einer Sekunde): der Fund war ein Vertragsbruch, kein Performance-Problem.
if soll infra; then
  titel "Automatikstufen: Doku gegen gemeinsame Matrix"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/automation_levels_check.py || fail=1
  else
    echo "python3 fehlt auf dem Host — Pruefung uebersprungen."
  fi

  # **Kommen die Einstellungen im Container an?** (WP-185)
  #
  # Auf dem Host: `docker compose run` haengt nur `backend/` ein, ein Test im Container
  # saehe `docker-compose.yml` gar nicht. Er wuerde sich selbst ueberspringen und gruen
  # dastehen.
  titel "Compose: Einstellungen erreichen den Container"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/compose_env_check.py || fail=1
  else
    echo "python3 fehlt auf dem Host — Pruefung uebersprungen."
  fi

  # **Stehen die Broker-Grenzen aus S6/S7 noch, und mit einem brauchbaren Wert?**
  # Auf dem Host aus demselben Grund: `docker/mosquitto/mosquitto.conf` erreicht keinen
  # pytest-Lauf im Container.
  titel "MQTT: Broker-Grenzen"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/mosquitto_conf_check.py || fail=1
  else
    echo "python3 fehlt auf dem Host — Pruefung uebersprungen."
  fi

  # **Ueberlebt ein importierter GPG-Schluessel den naechsten Deploy?**
  # Auf dem Host aus demselben Grund: `docker/docker-compose.yml` erreicht keinen
  # pytest-Lauf im Container.
  titel "Backup: GNUPGHOME liegt auf einem Volume"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/gnupg_home_check.py || fail=1
  else
    echo "python3 fehlt auf dem Host — Pruefung uebersprungen."
  fi

  # **Stehen die Verbindungslimits je Kundeninstanz aus S6 noch, und mit einem
  # brauchbaren Wert?** Auf dem Host aus demselben Grund: `docker/proxy/site.conf.template`
  # erreicht keinen pytest-Lauf im Container.
  titel "Proxy: Verbindungslimits je Instanz"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/proxy_conf_check.py || fail=1
  else
    echo "python3 fehlt auf dem Host — Pruefung uebersprungen."
  fi

  # **Laufen die drei Fassungen der Protokoll-Grammatik auseinander?** (WP-186b, ADR-0026)
  #
  # Auf dem Host aus demselben Grund wie die zwei Pruefungen darueber: der Vergleich braucht
  # `firmware/` und `frontend/`, und `docker compose run` haengt nur `backend/` ein. Ein Test
  # im Container wuerde sich selbst ueberspringen und gruen dastehen.
  titel "Node-Protokoll: Firmware, Python und TypeScript"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/node_protocol_check.py || fail=1
  else
    echo "python3 fehlt auf dem Host — Pruefung uebersprungen."
  fi

  # **Liefert die systemd-Unit fuer den Compose-Stack in allen vier Kombinationen aus
  # BACKEND_TARGET/PUBLIC_HOSTNAME die richtigen Flags?** (WP-277). Auf dem Host, braucht
  # nur bash — kein Docker, kein pytest-Container.
  titel "systemd-Unit: Compose-Stack nach einem Neustart"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/systemd_unit_check.py || fail=1
  else
    echo "python3 fehlt auf dem Host — Pruefung uebersprungen."
  fi

  # **Formatiert der USB-Dienst je etwas anderes als einen USB-Stick?** (WP-463b). Prueft
  # `scripts/usb_agent.py` gegen `lsblk`-Ausgaben, ohne Hardware und ohne root.
  titel "USB-Dienst: nie die Systemplatte"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/usb_agent_check.py || fail=1
  else
    echo "python3 fehlt auf dem Host — Pruefung uebersprungen."
  fi

  # **Loest der lokale TLS-Proxy seinen Upstream weiterhin nur einmal beim Start auf?**
  # (WP-278). Auf dem Host aus demselben Grund: `docker/nginx/nginx.conf.template`
  # erreicht keinen pytest-Lauf im Container.
  titel "nginx: Hub-Proxy loest Upstream laufzeitseitig auf"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/nginx_hub_conf_check.py || fail=1
  else
    echo "python3 fehlt auf dem Host — Pruefung uebersprungen."
  fi

  # **Kann der Backend-Container sich als Nicht-root noch selbst Geraeteknoten anlegen?**
  # (WP-275). Auf dem Host aus demselben Grund: `docker/Dockerfile.backend` erreicht
  # keinen pytest-Lauf im Container.
  titel "Dockerfile: CAP_MKNOD fuer Geraeteknoten (Nodes/Kameras)"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/dockerfile_mknod_check.py || fail=1
  else
    echo "python3 fehlt auf dem Host — Pruefung uebersprungen."
  fi

  # **Startet 'instance.sh heilen' nach einem Neustart auch die Kundeninstanzen selbst
  # neu, nicht nur den Kantenproxy?** (WP-280). Auf dem Host aus demselben Grund:
  # `docker compose run` haengt nur `backend/` ein, `scripts/instance.sh` erreicht keinen
  # pytest-Lauf im Container.
  titel "Cloud-Instanzen: 'heilen' startet auch die Instanzen selbst neu"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/instance_heal_check.py || fail=1
  else
    echo "python3 fehlt auf dem Host — Pruefung uebersprungen."
  fi

  # **Liest `instance.sh firmware` den Katalog mit der Identitaet der echten DB?**
  # Die Instanz-`.env` ist Compose-Eingabe, keine exportierte Host-Umgebung. Ein
  # Host-Fallback kann bei einer migrierten Datenbank auf eine nicht vorhandene Rolle
  # zeigen, obwohl Einspielen und Anwendung selbst erfolgreich laufen (WP-388).
  titel "Cloud-Instanzen: Firmware-Katalog mit DB-Container-Identitaet lesen"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/instance_firmware_check.py || fail=1
  else
    echo "python3 fehlt auf dem Host — Pruefung uebersprungen."
  fi

  # **Warten install.sh/update.sh auf das Backend an der Adresse, die BIND_ADDRESS
  # tatsaechlich published, statt fest auf 127.0.0.1?** (WP-287). Auf dem Host aus
  # demselben Grund: reines Bash, kein pytest-Lauf im Container erreicht diese Skripte.
  titel "Health-Check: install.sh/update.sh respektieren BIND_ADDRESS"
  if command -v python3 >/dev/null 2>&1; then
    python3 scripts/bind_address_healthcheck_check.py || fail=1
  else
    echo "python3 fehlt auf dem Host — Pruefung uebersprungen."
  fi
fi # soll infra

# ── Firmware ────────────────────────────────────────────────────────────────────
if soll firmware; then
  titel "firmware: native Tests"
  # Eigenes, gepinntes Image (ADR-0014) — kein ESP32-Toolchain noetig, nur die
  # hardwareunabhaengige Kernlogik in firmware/esp32/core.
  docker build -q -f firmware/esp32/Dockerfile.native -t motherplant-firmware-native firmware/esp32 \
    && docker run --rm motherplant-firmware-native || fail=1
fi

dauer=$(( $(date +%s) - begonnen ))
if [[ "$fail" -eq 0 ]]; then
  printf '\n\033[32m✓ alle Checks gruen\033[0m (%dm %ds)\n' $((dauer / 60)) $((dauer % 60))
else
  printf '\n\033[31m✗ Checks fehlgeschlagen\033[0m (%dm %ds)\n' $((dauer / 60)) $((dauer % 60))
  exit 1
fi
