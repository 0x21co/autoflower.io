# Sicherheit

AutoFlower steuert Geräte wie Licht, Lüftung und Heizung. Sicherheitsprobleme können deshalb
auch Folgen außerhalb der Software haben. Bitte melde Lücken verantwortungsvoll.

## Eine Lücke melden

**Bitte kein öffentliches Issue.** Nutze stattdessen die vertrauliche Meldung auf GitHub:
im Repository unter **Security → Report a vulnerability**
(<https://github.com/0x21co/autoflower.io/security/advisories/new>).
Steht dieser Weg nicht zur Verfügung, schreibe eine E-Mail an **mail@0x21.co** mit dem Betreff
„AutoFlower Sicherheit". Bitte beschreibe das Problem darin, ohne es vorab öffentlich zu machen.

Schreibe, was betroffen ist (Version oder Commit, Komponente), wie man das Problem
nachstellt und welche Auswirkung du erwartest. Ich bestätige den Eingang in der Regel binnen
einer Woche. Das Projekt wird in der Freizeit gepflegt, eine feste Reaktionszeit kann ich nicht
zusagen. Bitte gib mir angemessen Zeit für eine Korrektur, bevor du Einzelheiten veröffentlichst.

## Unterstützte Versionen

Es gibt keine Versionszweige mit Langzeitpflege. Korrekturen landen auf `main`.

## Hinweise zum sicheren Betrieb

- Die Vorgabe `MOTHERPLANT_REQUIRE_NODE_TOKEN=false` ist für das Ausprobieren im Simulationsmodus
  gedacht. In einem Netz mit anderen Geräten und für jede Anlage mit Hardware auf `true` setzen
  und je Node ein Token erzeugen (`.env.example`, ADR-0008). `GET /health` zeigt den aktuellen Wert.
- Die Anlage nicht ohne TLS und Anmeldung ins Internet stellen. Der Weg dafür steht in
  [`docs/BETRIEB.md`](docs/BETRIEB.md), Abschnitt 4.
- Die echte `.env` mit den Passwörtern gehört nicht ins Repository und nicht in Backups ohne
  Verschlüsselung.
- Die Software ist kein Ersatz für Schutzeinrichtungen. Thermische oder elektrische Absicherung
  (Sicherungen, Übertemperaturschutz, Fehlerstromschutz) gehört in die Hardware, nicht allein in
  die Regelung.
