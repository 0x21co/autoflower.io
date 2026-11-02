# ADR-0010 — Timelapse läuft im Browser; ffmpeg ist optional

**Datum:** 2026-08-27 · **Status:** akzeptiert · **Spec:** §26, §1, §49

## Kontext

Spec §26 verlangt Timelapse und den Vergleich verschiedener Tage. Die Bilder liegen seit
ADR-0009 als Dateien in einem Volume — genau in der Form, die ffmpeg lesen will.

Nur: **ffmpeg liegt nicht im Image, und es hineinzunehmen ist keine Nebensache.**
Gemessen auf `python:3.12-slim` (arm64), `apt-get install --no-install-recommends ffmpeg`:

| | Grösse |
|---|---|
| Basis-Image | 148 MB |
| mit ffmpeg | 567 MB |
| **Zuwachs** | **419 MB** |

Das Image würde sich fast vervierfachen. Zielbetrieb ist eine Box in
Raspberry-Pi-Klasse mit SD-Karte (ADR-0001), local first, ohne betreuten Betrieb — dort
sind 419 MB für eine Funktion, die die meisten Benutzer selten brauchen, kein Detail.

Vier Möglichkeiten:

**A — ffmpeg ins Image.** Ein Endpunkt liefert eine MP4-Datei, fertig. Der Preis sind die
419 MB, und zwar für jeden, auch für den, der nie ein Video exportiert.

**B — Eine Videodatei selbst schreiben.** Technisch möglich: JPEG-Bilder lassen sich als
MJPEG in einen AVI-Container muxen, und aus PNG-Bildern liesse sich ein APNG bauen. Beides
heisst, einen Muxer zu schreiben und zu pflegen — für ein Format, das kein Browser
zuverlässig abspielt (MJPEG/AVI) oder das nur für PNG-Quellen funktioniert (APNG; echte
Kameras liefern JPEG). Der Aufwand steht in keinem Verhältnis, und ein selbstgebauter
Muxer ist eine Fehlerquelle an einer Stelle, an der niemand sie erwartet.

**C — Ein statisches ffmpeg-Binary beim Bauen herunterladen.** Kleiner (~80 MB), aber von
einer Quelle ausserhalb der Distribution. Ein Build, der ein Binary aus dem Netz zieht und
ausführt, ist ein Lieferketten-Risiko für eine Bequemlichkeit.

**D — Die Bilder im Browser abspielen; ffmpeg optional.**

## Entscheidung

**D.**

1. `GET /images/timelapse` liefert die **Bildfolge** — geordnete IDs mit Aufnahmezeit und
   Tagesnummer, nicht die Bilddaten. Die Oberfläche spielt sie ab: laden, umschalten,
   Geschwindigkeit, Schieberegler. Das braucht **nichts** ausser dem Browser, läuft auf
   einem frischen Clone und erfüllt „Timelapse ansehen" aus §26.
2. `GET /images/timelapse/video` erzeugt eine **MP4-Datei mit ffmpeg — wenn ffmpeg da
   ist.** Ist es nicht da, antwortet der Endpunkt mit **503 und sagt, was zu tun wäre**.
   Kein leerer Download, keine erfundene Datei.
3. Ob der Export möglich ist, steht **in der Antwort des Bildfolge-Endpunkts** und in
   `GET /health`. Die Oberfläche zeigt den Knopf nur, wenn er etwas tut — ein Knopf, der
   in einen Fehler führt, ist schlechter als keiner.

### Warum die Bildfolge und nicht die Bilder

Ein Endpunkt, der alle Bilder in einer Antwort schickt, wäre bei 4.500 Bildern à 2 MB
9 GB in einer HTTP-Antwort. Die Oberfläche lädt einzeln über
`GET /images/{id}/file` und hält ein Fenster im Voraus — das ist derselbe Grundsatz wie
bei der Timeline (ADR-0007: der Socket meldet, er überträgt keinen Zustand).

### Warum das Referenzbild der Standard des Timelapse ist

Ein Timelapse aus **allen** Bildern zeigt vor allem das Licht an- und ausgehen; die
Pflanze ist darin die kleinere Bewegung. Ein Timelapse aus den täglichen Referenzbildern
(§26: „Daily reference 12:00") zeigt das Wachstum, weil jede Aufnahme zur gleichen
Tageszeit entstand. Der Endpunkt filtert darum standardmässig auf `kind=reference`, und
`kind=all` ist die ausdrückliche Wahl.

Dasselbe Argument macht die **Uhrzeit-Filterung** (`hour`) nützlich: aus Intervallbildern
lässt sich nachträglich eine Referenzreihe bilden, wenn niemand vorher ein Referenzbild
eingerichtet hat.

## Folgen

- Ein frischer Clone kann ein Timelapse ansehen, ohne dass etwas installiert wird.
- Wer eine Datei zum Weitergeben will, installiert ffmpeg (`apt-get install ffmpeg` im
  Container oder ein eigenes Image mit ffmpeg). Das steht in `docs/DEVELOPMENT.md`.
- **Der ffmpeg-Pfad ist damit Code, der auf einer Standardinstallation nicht läuft.** Das
  ist die eigentliche Gefahr dieser Entscheidung — ungetesteter Code, der genau dann
  gebraucht wird, wenn niemand hinsieht. Darum: der Test läuft in **beiden** Fällen. Ohne
  ffmpeg wird geprüft, dass die Antwort 503 ist und den Grund nennt; mit ffmpeg (`skipif`)
  wird geprüft, dass eine abspielbare Datei entsteht. Wer ffmpeg im Entwicklungscontainer
  installiert, bekommt den zweiten Test automatisch dazu.
- Kommt später ein Cloud-Tarif (F-005), ist der Export dort die naheliegende Stelle: eine
  Maschine, die ohnehin betreut wird, darf ffmpeg haben.
