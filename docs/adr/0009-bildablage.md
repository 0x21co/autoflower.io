# ADR-0009 — Bilder liegen im Dateisystem, die Datenbank sagt, welche es gibt

**Datum:** 2026-08-27 · **Status:** akzeptiert · **Spec:** §26, §27, §41, §64

## Kontext

Spec §26 verlangt Kameras, regelmässige Aufnahmen, ein tägliches Referenzbild, Timelapse
und den Vergleich zweier Tage. Spec §27 setzt darauf später Computer Vision. Alles davon
braucht dieselbe Grundlage: einen Ort für Bilder.

Die Menge entscheidet die Frage mit. „Capture every 10 minutes" aus §26 sind bei
achtstündiger Aufzeichnung rund 50 Bilder am Tag; ein Grow über 90 Tage liegt damit bei
etwa 4.500 Bildern, im Stundentakt bei rund 2.000. Bei 2 MB je Bild sind das 4–9 GB pro
Grow. Das ist keine Nebenmenge, sondern nach kurzer Laufzeit der grösste Teil der
Installation.

Der Zielbetrieb ist eine Box in Raspberry-Pi-Klasse (ADR-0001), local first, ohne
betreuten Betrieb. Was dort mühsam ist, wird nicht gemacht.

Drei Möglichkeiten:

**A — Blobs in PostgreSQL (`bytea` oder Large Objects).** Ein Speicherort, eine
Sicherung, keine Waisen, Transaktionen umschliessen Bild und Zeile. Der Preis: `pg_dump`
bewegt 4–9 GB, ein Restore fasst jedes Bild an, und das Write-Ahead-Log schreibt jedes
Bild zweimal. Auf einer SD-Karte ist das der Unterschied zwischen einer Sicherung, die
jemand macht, und einer, die niemand macht. Dazu kommt ein praktisches Hindernis: ffmpeg
liest Bildfolgen als Dateien. Für jedes Timelapse müssten erst tausende Blobs
herausgeschrieben werden — der Vorteil „ein Speicherort" endet genau dort, wo die
Funktion beginnt.

**B — Objektspeicher (S3 oder Kompatibles).** Der übliche Weg in der Cloud und hier der
falsche: er verlangt einen Dienst, den niemand betreut, oder ein Konto im Netz. Local
first (§1) heisst, dass die Kernfunktion ohne Internet läuft. Bleibt für einen späteren
Cloud-Tarif eine Option, nicht für die Grundlage.

**C — Dateien in einem Volume, Metadaten in der Datenbank.**

## Entscheidung

**C.** Bilder liegen als Dateien unter `MOTHERPLANT_MEDIA_ROOT` (Standard `/data/media`,
im Compose-Stack ein benanntes Volume). In der Datenbank steht je Bild eine Zeile mit
Aufnahmezeit, Grow, Zone, Kamera, Art, Format, Grösse und **relativem** Pfad.

Der Pfad ist relativ, damit ein Verschieben des Volumes kein Datenbank-Update ist.

### Die Datenbankzeile ist die Wahrheit darüber, was existiert

Das ist die Regel, aus der alles Übrige folgt. Eine Datei ohne Zeile ist Müll; eine Zeile
ohne Datei ist ein kaputtes Bild. Wer Bilder auflistet, liest die Datenbank — nie das
Verzeichnis. Ein Verzeichnislisting als Wahrheit hätte bedeutet, dass ein
halb geschriebenes Bild als vorhanden gilt.

### Der Preis wird bezahlt, nicht weggewogen

Der echte Einwand gegen C ist, dass zwei Dinge auseinanderlaufen können. Das ist die
Aufgabe, nicht der Grund, es nicht zu tun:

1. **Beim Schreiben erst die Datei, dann die Zeile.** Scheitert die Zeile, wird die
   soeben geschriebene Datei entfernt. Bleibt sie liegen, ist sie Müll und wird als
   Waise gefunden — nie ein Bild, das als vorhanden gilt und nicht da ist.
2. **Beim Löschen erst die Zeile, dann die Datei.** Scheitert die Datei, wird das
   geloggt. Ein liegengebliebenes Bild ist harmlos, eine fehlende Zeile wäre Verlust.
3. **Waisen werden benannt, nicht bestritten.** `GET /images/orphans` nennt beide
   Richtungen: Dateien ohne Zeile und Zeilen ohne Datei. Ein System, das behauptet, so
   etwas könne nicht passieren, hat den Fehler nur unsichtbar gemacht.
4. **Kein Pfad kommt von aussen.** Der Dateiname wird aus der ID gebildet, das
   Verzeichnis aus Grow und Datum. Ein mitgeschickter Name wäre ein Pfad-Ausbruch mit
   Ansage; er wird höchstens als Beschriftung gespeichert.
5. **WP-037 (Backup) muss beides sichern.** Steht dort ausdrücklich in der Aufgabe, nicht
   nur hier in der Begründung.

### Grenzen gehören in die erste Fassung

Ein Endpunkt, der beliebig grosse Dateien annimmt, ist ein Ausfall mit Ankündigung —
besonders auf einer Box mit einer SD-Karte. Also von Anfang an: eine Grössenbegrenzung
(`MOTHERPLANT_MAX_IMAGE_MB`, Standard 10) und eine Liste erlaubter Formate (JPEG, PNG,
WebP), geprüft **am Inhalt** und nicht an der Endung. Eine Endung ist eine Behauptung
des Absenders.

## Folgen

- Ein Backup umfasst zwei Dinge: `pg_dump` und das Medien-Volume. Das ist der bezahlte
  Preis und muss in der Anleitung stehen, nicht in einer Fussnote.
- Timelapse kann ffmpeg direkt auf das Verzeichnis zeigen.
- Ein Export (WP-036) kann Bilder als Dateien beilegen, ohne sie erst zu entpacken.
- Löschen eines Grows berührt Bilder wie jede andere Historie: die Prüfung aus WP-043
  zählt sie mit, damit „löschen" nicht still 6 GB Aufnahmen mitnimmt.
- Wird später ein Cloud-Tarif gebaut (F-005), ist die Ablage austauschbar, weil kein
  Endpunkt einen Pfad kennt — nur die Speicherschicht.

## Nachtrag 2026-09-27 (WP-515) — die Speicherschicht wird tatsächlich getauscht

Genau die im letzten Punkt vorausgesagte Austauschbarkeit trägt jetzt eine zweite
Wurzel: `Settings.media_target` wählt zwischen `media_root` und dem geteilten
USB-Stick, den das Backup schon verwaltet (`core.usb_storage`, WP-463b) — Grund war ein
Benutzerauftrag, denselben Stick für Backup **und** Kamerabilder nutzen zu können, ohne
ihn zweimal einzurichten. `media.storage.resolve_root`/`build_store` lösen die Wurzel
bei jedem Zugriff frisch auf (nicht einmal beim Start, wie `BackupScheduler.
resolve_directory` es für Backups schon vormacht). Fehlt der Stick, wird **nicht** still
auf `media_root` ausgewichen — dieselbe Haltung wie bei `backup_target`. Eine Folge, die
hier ausdrücklich steht statt sich erst beim nächsten Vorfall zu zeigen: **Bilder
wandern beim Wechsel des Ziels nicht mit.** Wer von USB auf intern zurückschaltet, sieht
seine USB-Bilder erst wieder, wenn er zurückwechselt — genau wie ältere
Backup-Generationen am alten Ziel liegen bleiben, wenn `backup_target` wechselt.
