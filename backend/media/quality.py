"""Bildgüte messen (WP-115, Spec §26).

**Warum die Anlage selbst hinsehen muss.** Der Anlass war eine Rückmeldung des
Sprachmodells: „zu hell und zu unscharf". Das stimmte — aber es ist der teuerste
denkbare Weg, einen Belichtungsfehler zu bemerken, und der ungenaueste: ein Modell
sagt „zu hell", keine Zahl, keine Schwelle, kein Verlauf über die Zeit.

Beides lässt sich billig und objektiv messen:

* **Ausgebrannt** — der Anteil der Bildfläche im obersten Helligkeitsbereich. Was dort
  liegt, ist nicht „hell", sondern **weg**: alle Werte über der Sättigung werden auf
  denselben Wert abgebildet, und keine Nachbearbeitung holt sie zurück. Auf einem Blatt
  heisst das, die Struktur, wegen der man das Bild macht, existiert nicht mehr.
* **Schärfe** — die Streuung nach einem Kantenfilter. Ein scharfes Bild hat viele starke
  Helligkeitssprünge auf kurzer Distanz, ein unscharfes hat sie nicht. Die Zahl ist
  nicht absolut zu lesen (sie hängt am Motiv), aber **zwischen zwei Aufnahmen desselben
  Motivs** trennt sie scharf von matschig zuverlässig — und genau das ist der Fall beim
  Einmessen.

Beide Zahlen sind bewusst einfach gehalten. Sie müssen nicht einer Norm entsprechen,
sondern eine Belichtungsreihe in eine Rangfolge bringen, und dafür genügt ein Mass, das
monoton in die richtige Richtung zeigt.

**Gerechnet wird auf einer verkleinerten Graustufenfassung.** Ein 1920×1080-Bild hat
zwei Millionen Pixel; für einen Flächenanteil und eine Kantenstreuung ist das um
Grössenordnungen mehr, als die Aussage trägt. Das Verkleinern kostet weniger, als es
spart, und macht die Zahlen zwischen verschiedenen Auflösungen vergleichbar — sonst
wäre die Schärfe einer 4K-Aufnahme systematisch anders als die derselben Szene in HD.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageFilter, ImageStat

ANALYSE_BREITE = 640
"""Breite, auf die vor dem Messen verkleinert wird."""

AUSGEBRANNT_AB = 250
"""Ab diesem Grauwert (von 255) gilt ein Pixel als ausgebrannt.

Nicht 255: die JPEG-Kompression verschiebt Werte um ein paar Stufen, und ein Pixel bei
252 ist genauso verloren wie eines bei 255. Wer nur 255 zählt, unterschätzt den Schaden
systematisch — gerade bei stark komprimierten Webcam-Bildern.
"""

ABGESOFFEN_BIS = 5
"""Bis zu diesem Grauwert gilt ein Pixel als abgesoffen.

Das Gegenstück, und im Zelt der zweite häufige Fehler: wer die Überbelichtung zu
beherzt wegregelt, verliert die Blätter im Schwarz statt im Weiss.
"""

AUSGEBRANNT_WARNUNG = 0.02
"""Ab zwei Prozent ausgebrannter Fläche ist das Bild für die Auswertung beschädigt.

Ein paar Reflexe auf nassen Blättern oder eine direkt sichtbare Lampe sind normal und
liegen darunter. Zwei Prozent erreicht man nicht mehr durch Glanzlichter, sondern nur
durch eine falsch eingestellte Belichtung.
"""


@dataclass(frozen=True, slots=True)
class Bildguete:
    """Was an einem Bild messbar ist, ohne zu wissen, was darauf zu sehen ist."""

    helligkeit: float
    """Mittlere Helligkeit, 0 bis 1."""

    ausgebrannt: float
    """Anteil der Fläche im obersten Helligkeitsbereich, 0 bis 1."""

    abgesoffen: float
    """Anteil der Fläche im untersten Helligkeitsbereich, 0 bis 1."""

    schaerfe: float
    """Kantenstreuung. Grösser ist schärfer; nur im Vergleich zu lesen."""

    @property
    def brauchbar(self) -> bool:
        """Ob das Bild für eine Auswertung taugt."""
        return self.ausgebrannt < AUSGEBRANNT_WARNUNG and self.abgesoffen < AUSGEBRANNT_WARNUNG

    def beschreiben(self) -> str:
        """Ein Satz für den Benutzer — ohne Zahlen, die er nicht einordnen kann.

        Der Kunde ist Laie (WP-110). „2,4 % ausgebrannt bei einer Kantenstreuung von
        11,7" sagt ihm nichts; „zu hell, die Blätter sind ausgebrannt" sagt ihm, was er
        am Regler tun soll.
        """
        if self.ausgebrannt >= AUSGEBRANNT_WARNUNG:
            return "Zu hell — auf den hellen Stellen ist keine Struktur mehr zu erkennen."
        if self.abgesoffen >= AUSGEBRANNT_WARNUNG:
            return "Zu dunkel — in den Schatten ist nichts mehr zu erkennen."
        if self.helligkeit > 0.75:
            return "Recht hell, aber noch ohne Verluste."
        if self.helligkeit < 0.2:
            return "Recht dunkel, aber noch ohne Verluste."
        return "Belichtung in Ordnung."


def messen(data: bytes) -> Bildguete:
    """Misst ein Bild. Wirft `OSError`, wenn es keines ist."""
    with Image.open(io.BytesIO(data)) as bild:
        grau = bild.convert("L")
        if grau.width > ANALYSE_BREITE:
            hoehe = max(1, round(grau.height * ANALYSE_BREITE / grau.width))
            grau = grau.resize((ANALYSE_BREITE, hoehe))

        pixel = grau.width * grau.height
        histogramm = grau.histogram()
        ausgebrannt = sum(histogramm[AUSGEBRANNT_AB:]) / pixel
        abgesoffen = sum(histogramm[: ABGESOFFEN_BIS + 1]) / pixel
        helligkeit = sum(i * n for i, n in enumerate(histogramm)) / (pixel * 255)

        # `FIND_EDGES` statt eines echten Laplace-Operators: dasselbe Prinzip, aber ohne
        # numpy. Die Streuung der Kantenantwort ist das Mass — ein scharfes Bild hat
        # viele starke Sprünge, ein unscharfes wenige schwache.
        kanten = grau.filter(ImageFilter.FIND_EDGES)
        schaerfe = float(ImageStat.Stat(kanten).stddev[0])

    return Bildguete(
        helligkeit=round(helligkeit, 4),
        ausgebrannt=round(ausgebrannt, 4),
        abgesoffen=round(abgesoffen, 4),
        schaerfe=round(schaerfe, 3),
    )


def bewerten(guete: Bildguete) -> float:
    """Punktzahl für eine Belichtungsreihe. Grösser ist besser.

    **Kein Schönheitsurteil, sondern eine Rangfolge.** Das automatische Einmessen macht
    acht Aufnahmen und muss die beste benennen können; dafür braucht es eine einzelne
    Zahl, keine Tabelle.

    Verlorene Fläche wiegt schwer und nichtlinear: der Sprung von null auf zwei Prozent
    ausgebrannt ist ein anderer als der von zwanzig auf zweiundzwanzig — im ersten Fall
    verliert man gerade die Blätter, im zweiten war das Bild ohnehin hin. Die Schärfe
    geht nur schwach ein: sie hängt beim Einmessen der Belichtung kaum an der
    Belichtung, würde aber ohne jedes Gewicht ein völlig flaues Bild gleichwertig
    erscheinen lassen.

    Der Zielwert für die mittlere Helligkeit liegt bei 0,45 und nicht bei 0,5: eine
    Zeltszene ist überwiegend dunkler Hintergrund mit hell angestrahlten Blättern, und
    ein auf die Bildmitte optimiertes Histogramm brennt genau die Blätter aus.
    """
    verlust = (guete.ausgebrannt * 12.0) ** 2 + (guete.abgesoffen * 8.0) ** 2
    abstand = abs(guete.helligkeit - 0.45)
    return round(-verlust - abstand * 2.0 + min(guete.schaerfe, 40.0) * 0.01, 5)
