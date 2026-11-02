# ADR-0016 — Entferntes Backup-Ziel: eigener S3-Client, kein boto3

**Datum:** 2026-08-28 · **Status:** akzeptiert · **Spec:** §65 · **WP:** 037c2

## Kontext

WP-037c (NAS, ADR-0012) deckt ein entferntes Ziel bereits über einen blossen Verzeichnis-Mount
ab. S3 ist der zweite in Spec §65 genannte Weg und braucht eine Entscheidung: eine
Abhängigkeit (`boto3`) oder ein selbst geschriebener, schlanker Client über `httpx` (das
ohnehin schon im Image liegt) mit eigener AWS-Signaturversion-4-Signierung.

Dieselbe Frage wie bei ffmpeg (ADR-0010) und `pg_dump` (ADR-0012): erst messen.

## Entscheidung

**Ein eigener Client (`backend/core/s3.py`), kein `boto3`.**

Gemessen: `boto3` + `botocore` kosten zusammen **32 MB** im Image. Das liegt zwischen
reportlab (8,7 MB, WP-036c, Teil des Basis-Images) und pyarrow (197 MB, WP-036b, optional
mit 503-Antwort) — aber die AWS-Signaturversion 4 ist ein klar dokumentierter, überschaubarer
Algorithmus (Canonical Request → String to Sign → HMAC-Kette → Signatur), und gebraucht werden
nur drei HTTP-Methoden: ein Objekt hochladen, herunterladen, unter einem Präfix auflisten.
Kein Multipart-Upload, keine Bucket-Verwaltung, kein IAM. Für diesen schmalen Ausschnitt ist
32 MB für eine Bibliothek, die den grössten Teil ihrer Fläche (EC2, Lambda, IAM, hunderte
weitere Dienste) nie benutzt wird, der falsche Handel.

Funktioniert dadurch auch gegen S3-kompatible Anbieter (MinIO, Backblaze B2, Hetzner Object
Storage) über einen eigenen Endpunkt — derselbe Client, nur ein anderer Host.

**Die Signatur ist gegen die AWS-Dokumentation geprüft, nicht gegen ein aus dem Gedächtnis
abgetipptes Beispiel.** Ein „bekanntes" AWS-Testbeispiel auswendig zu reproduzieren wäre genau
die Art unbelegter Behauptung, die dieses Projekt vermeidet. Stattdessen rechnet jeder Test in
`tests/test_s3_signing.py` die erwartete Signatur **unabhängig** aus den in der AWS-Dokumentation
festgelegten Formeln nach (rohe `hashlib`/`hmac`-Aufrufe, nicht dieselben Funktionen wie
`core/s3.py`). Dabei fand sich ein echter Fehler: Header-Namen müssen klein geschrieben in die
kanonische Form, und die erste Fassung tat das nicht — ein `Content-Length`-Header hätte jede
echte S3-Anfrage mit einer falschen Signatur scheitern lassen. Ein zweiter Fund: `httpx.AsyncClient`
akzeptiert kein synchrones Dateiobjekt als Streaming-Content (`RuntimeError` erst zur Laufzeit,
nicht beim Schreiben) — behoben mit einem async-Generator über Dateiblöcke.

## Zwei weitere Entscheidungen, beide aus §65 selbst begründet

**Nur verschlüsselte Backups verlassen das Haus.** `upload_if_configured`
(`core/backup_remote.py`) verweigert den Upload eines unverschlüsselten Backups, ohne
Ausnahme-Schalter. Ein Backup, das die Anlage verlässt, ist ausserhalb der eigenen Kontrolle —
„diesmal ohne Verschlüsselung" ist keine Option, die angeboten wird.

**Die Kostenobergrenze ist Pflicht, sobald ein Bucket gesetzt ist.** `S3Target.from_settings`
verweigert die Konfiguration mit einer klaren Fehlermeldung, wenn `MOTHERPLANT_BACKUP_S3_BUCKET`
gesetzt ist, aber `MOTHERPLANT_BACKUP_S3_MAX_MONTHLY_GB` fehlt — lieber ein Fehler beim Start als
eine Rechnung am Monatsende, die niemand erwartet hat. Gezählt wird die **tatsächliche** Grösse
der Objekte im Bucket unter dem aktuellen Monatspräfix (`{prefix}/{YYYY-MM}/`), nicht ein
Zähler im Prozess, der einen Neustart nicht überlebt — dieselbe Haltung wie
`ImageStore.used_bytes()`.

## Grenzen, ausdrücklich benannt

- Kein Multipart-Upload. Ein einzelnes `PUT` funktioniert bis 5 GB (S3-Grenze); grössere
  Backups (viele Bilder, ADR-0009) sind mit dieser Fassung nicht abgedeckt und brauchen eine
  eigene Erweiterung, wenn der Bedarf entsteht.
- Kein Lebenszyklus/keine Aufräumregel im Bucket selbst — `backup_keep` (WP-037b) räumt nur
  lokal auf. Alte Objekte im Bucket bleiben, bis der Betreiber sie entfernt oder eine
  Bucket-Lifecycle-Regel einrichtet.
- Live gegen einen echten S3-kompatiblen Server (z. B. MinIO) ist dieser Client **nicht**
  geprüft — nur gegen die AWS-Dokumentation (Signatur) und gegen einen simulierten Transport
  (Upload-/Cap-/Fehlerlogik). Vor dem ersten echten Einsatz: `backup_cli.py fetch-s3` und ein
  echter Upload gegen das konfigurierte Ziel von Hand ausprobieren.

## Konsequenzen

- Wer den Client erweitert (Multipart, Lifecycle), schreibt zuerst einen Test gegen die
  AWS-Dokumentation, nicht gegen ein Gedächtnisbeispiel.
- `backup_cli.py fetch-s3 --key … --target …` lädt ein Objekt herunter; `check-encrypted` und
  `restore` funktionieren danach unverändert auf dem lokalen Pfad — kein zweiter Restore-Weg.
