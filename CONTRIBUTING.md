# Mitarbeit

Danke für dein Interesse an AutoFlower. Das Projekt wird von einer Einzelperson in der
Freizeit gepflegt. Antworten können deshalb dauern, und nicht jeder Vorschlag passt zur
Ausrichtung.

## Bevor du anfängst

- **Issues** sind der richtige Ort für Fehler, Fragen und Ideen. Schreibe, was du erwartet hast,
  was passiert ist und wie man es nachstellt (Version oder Commit, Betriebsmodus, Logauszug).
  Deutsch und Englisch sind willkommen.
- **Größere Änderungen** bitte zuerst als Issue besprechen. Das spart dir Arbeit, falls die
  Richtung nicht passt. Architekturentscheidungen stehen in [`docs/adr/`](docs/adr/) und gelten,
  bis jemand mit Begründung eine neue ADR vorschlägt.
- **Sicherheitslücken** bitte nicht als öffentliches Issue melden, siehe [`SECURITY.md`](SECURITY.md).

## Lizenz deiner Beiträge

Das Projekt steht unter der [AGPL-3.0](LICENSE). Mit einem Pull Request erklärst du dich
einverstanden, dass dein Beitrag unter derselben Lizenz veröffentlicht wird. Reiche nur Code
ein, den du selbst geschrieben hast oder dessen Lizenz das erlaubt, und nenne Quellen.

## Entwickeln

Alles läuft im Container, auf dem Rechner wird nur Docker vorausgesetzt. Die Einführung steht in
[`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md), der Überblick im [`README.md`](README.md).

```bash
docker compose -f docker/docker-compose.yml up -d     # Simulationsmodus, keine Hardware nötig
scripts/check.sh fast                                   # Lint, Typen, Frontend, Konfigurations-Abgleiche
scripts/check.sh test                                   # pytest gegen eine echte Datenbank
```

**Achtung bei den Tests:** `scripts/check.sh test` startet die Compose-Dienste `db` und `mqtt`.
Läuft auf demselben Rechner schon eine echte Anlage, setze eine eigene Projekt-ID und eigene
Ports, damit die Tests ihre Datenbank nicht berühren:

```bash
COMPOSE_PROJECT_NAME=autoflower-test POSTGRES_PORT=55432 MQTT_PORT=51883 \
  MQTT_TLS_PORT=58883 MQTT_WS_PORT=59001 scripts/check.sh test
```

## Pull Requests

- Eine Änderung pro Pull Request, mit kurzer Begründung, **warum** sie nötig ist.
- `scripts/check.sh fast` und, wenn du Backend-Code geändert hast, `scripts/check.sh test`
  müssen grün sein.
- Neues Verhalten braucht einen Test, ein behobener Fehler einen Test, der ohne die Korrektur
  fehlschlägt.
- Betroffene Dokumentation anpassen (README, `docs/`, ggf. eine neue ADR) und einen Eintrag in
  [`docs/CHANGELOG.md`](docs/CHANGELOG.md) ergänzen.
- Gerätetreiber gehören ausschließlich nach `drivers/`. Zwischen KI und Hardware liegt immer die
  Safety Policy Engine; Änderungen daran sind besonders sorgfältig zu begründen.
- Keine Zugangsdaten, Tokens, echten IP-Adressen oder Hostnamen in Code, Tests, Doku oder
  Commit-Nachrichten.

## Mit KI-Agenten arbeiten

[`CLAUDE.md`](CLAUDE.md) (und `AGENTS.md` als Verweis darauf) beschreibt, wie das Projekt mit
KI-Agenten bearbeitet wird. Für menschliche Beiträge gelten dieselben Qualitätsanforderungen.
Ein Beitrag, den ein Agent geschrieben hat, trägt der Mensch, der ihn einreicht: bitte lies und
teste ihn selbst, bevor du ihn einreichst.
