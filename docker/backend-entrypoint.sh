#!/bin/sh
# Startpunkt des Backend-Containers.
#
# **Migrationen laufen beim Start des Servers, nicht von Hand** (ADR-0023).
#
# Bis dahin galt das Gegenteil, und die Begruendung war gut: ein Schema soll sich nicht
# unbeobachtet aendern. In der Praxis hat die Regel dreimal hintereinander dasselbe
# erzeugt — neuer Code im Arbeitsverzeichnis, altes Schema in der Datenbank, `lifespan`
# bricht ab, und **jede** Anfrage bekommt 500. Ein Neustart heilte es nicht, weil ein
# Neustart nichts migriert. Wer die Anlage benutzt, statt sie zu entwickeln, hat an dieser
# Stelle keine Entscheidung getroffen, sondern eine kaputte Anlage gehabt.
#
# **Nur beim Serverstart.** `docker compose run backend ruff|mypy|pytest` (scripts/check.sh)
# laeuft mit `--no-deps` und ohne Datenbank — dort waere eine Migration ein Fehler, kein
# Schutz. Deshalb entscheidet das erste Argument und nicht eine Umgebungsvariable.
set -e

case "$1" in
uvicorn)
    echo "── Migrationen (alembic upgrade head)"
    alembic upgrade head
    ;;
esac

exec "$@"
