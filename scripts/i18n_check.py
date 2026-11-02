#!/usr/bin/env python3
"""Prueft das Woerterbuch in `frontend/lib/i18n.tsx` gegen die Texte im Code.

**Warum es dieses Skript gibt.** Der deutsche Text *ist* der Schluessel (Begruendung
im Kopf von `i18n.tsx`). Der Preis dafuer: wer einen deutschen Satz umformuliert,
laesst seine Uebersetzung als Waise zurueck — der Eintrag bleibt heil im Woerterbuch
stehen, greift aber nie mehr. In einer deutschen Sitzung faellt das niemandem auf,
und in einer englischen steht eine Stelle wieder deutsch da. Genau das ist bei der
grossen Textueberarbeitung passiert: 45 Saetze wurden neu formuliert, 45 englische
Werte zeigten danach ins Leere.

**Drei Befunde, drei Gewichte:**

* **Doppelt** (`--strict` scheitert daran): derselbe Schluessel zweimal. Der spaetere
  Eintrag gewinnt, der fruehere wird still uebergangen.
* **Waise** (`--strict` laesst das Skript daran scheitern): ein Eintrag im
  Woerterbuch, dessen deutscher Schluessel im Code nicht mehr vorkommt. Das ist
  immer ein Fehler — entweder ist der Text umformuliert worden (dann muss der
  Schluessel mitwandern) oder die Stelle ist weg (dann muss der Eintrag weg).
* **Nicht angeschlossen** (nur Hinweis): deutscher Text, der als freier JSX-Text
  dasteht, ohne `<T>` und ohne `t()`. Er kann nie uebersetzt werden, auch wenn ein
  Eintrag dafuer existiert — in `PasswordForm.tsx` war das dreimal der Fall, nachdem
  jemand die Saetze umformuliert und dabei das `<T>` verloren hatte (WP-148).
* **Ohne Uebersetzung** (nur Hinweis): ein Text, der durch `t()`/`<T>` laeuft und
  keinen Eintrag hat. Das ist laut Entwurf erlaubt — der Rueckfall ist der deutsche
  Satz, und der ist besser als ein leeres Etikett.

**Was gar keine Uebersetzung braucht, steht in keiner der drei Listen.** Platzhalter
(`10`, `06:00`, `2026-08-27`), Bezeichner (`cam-canopy`), Einheiten, Zeitspannen
(`24 h`), Abkuerzungen (`CSV`, `NDJSON`) und Eigennamen (`OpenAI`, `Ollama`) lauten auf
Englisch gleich. Sie ins Woerterbuch zu schreiben hiesse, `"10": "10"` zu pflegen — und
der Bericht wuerde zwischen ihnen das Wesentliche verstecken. `braucht_uebersetzung()`
sortiert sie mit Regeln aus, `OHNE_UEBERSETZUNG_NOETIG` nennt die Einzelfaelle, auf die
keine Regel passt.

Kein Node, kein TypeScript-Compiler: das Skript ist reines Python und laeuft damit
auch auf einem Host ohne Frontend-Werkzeug.

    scripts/i18n_check.py           Bericht
    scripts/i18n_check.py --strict  Exit 1, wenn es Waisen gibt
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
FRONTEND = WURZEL / "frontend"
I18N = FRONTEND / "lib" / "i18n.tsx"
# **Ein Woerterbuch, und die Pruefung haelt es dabei.** Der Grow-Companion-Umbau hatte
# eine zweite Datei danebengestellt, die `SprachProvider` zuerst befragte. Das Skript
# kannte sie nicht: 26 Schluessel standen in beiden (der zweite Eintrag gewann still),
# 24 waren Waisen, und jeder neue Text galt als „ohne Uebersetzung". Zusammengefuehrt.
# Wer wieder eine Datei danebenstellt, traegt sie hier ein — sonst prueft sie niemand.
WOERTERBUECHER = ((I18N, "const EN: Record<string, string> = {"),)

# `<T>Text</T>` — nur wenn wirklich Text drinsteht. Steht ein Ausdruck drin
# (`{...}`) oder ein weiteres Element (`<b>`), kommt der Text nicht als Schluessel
# beim Woerterbuch an und wird hier separat behandelt.
T_ELEMENT = re.compile(r"<T>(.*?)</T>", re.S)
# `<T>{bedingung ? "a" : "b"}</T>` — beide Zweige sind Schluessel.
T_TERNAER = re.compile(r'^\{[^"}]*\?\s*"((?:[^"\\]|\\.)*)"\s*:\s*"((?:[^"\\]|\\.)*)"\s*\}$', re.S)
T_AUFRUF = re.compile(r'\bt\(\s*"((?:[^"\\]|\\.)*)"')
# Formularbeschriftungen: `components/Form.tsx` uebersetzt `label`, `hint`, `titel`,
# `placeholder`, `done` und die `label` der Auswahloptionen selbst — im Code stehen sie
# darum nur als Eigenschaft, nicht in `t()`. Ohne diese beiden Muster faende die
# Waisensuche sie zwar (jedes Literal zaehlt als Fundstelle), aber die Liste „ohne
# Uebersetzung" liesse die Haelfte aller Formulartexte aus.
PROP = re.compile(r'\b(?:label|hint|titel|placeholder|done)\s*[=:]\s*"((?:[^"\\\n]|\\.)*)"')
STRING = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
# Freier Text zwischen zwei Elementen (`<h2>Eigenes Passwort vergeben</h2>`). Er laeuft
# nicht durch die Uebersetzung — aber er *existiert*, und darum ist eine Uebersetzung
# dafuer keine Waise, sondern nur (noch) nicht angeschlossen. Ohne dieses Muster meldet
# das Skript jede unverpackte Stelle als toten Eintrag und schickt einen auf die Suche
# nach einem Text, der laengst da ist.
# Ein Text grenzt an ein Tag (`>` … `<`) oder an einen Ausdruck: `{data.length} Aufnahmen,
# neueste zuerst.` steht zwischen `}` und `<`. Das fruehere Muster verlangte ein `>` davor,
# ein `<` dahinter **und** ein Nicht-Zeilenende als erstes Zeichen — und uebersah damit
# beides: 21 Texte neben einem Ausdruck und jeden mehrzeilig gesetzten Knopf
# (`<button>\n  Als gesehen markieren\n</button>`). Gefunden hat das niemand, weil ein
# uebersehener Text keine Meldung erzeugt, sondern nur in einer englischen Sitzung deutsch
# dasteht.
#
# **`}` … `{` ist bewusst nicht dabei.** Zwischen dem Ende einer Funktion und dem Beginn
# der naechsten steht genau das — und dann meldet die Pruefung `function GrowHero(` als
# unuebersetzten Text. Ein Text zwischen zwei Ausdruecken faellt damit durch; ein Bericht
# mit 256 Zeilen, von denen 200 Code sind, faellt ganz.
JSX_TEXT = re.compile(r"(?:>([^<>{}]+)[<{]|\}([^<>{}]+)<)", re.S)

# Einzelfaelle, auf die keine Regel passt: Beispielwerte in Platzhaltern und Namen, die
# auf Englisch genauso stehen. Wer hier etwas eintraegt, sagt damit „dieser Text bleibt
# in jeder Sprache gleich" — nicht „das uebersetze ich spaeter".
OHNE_UEBERSETZUNG_NOETIG = {
    "Erde 50 l",          # Beispiel im Platzhalter des Kostenformulars
    "Blätter hängen",     # Beispiel im Platzhalter einer Notiz
    "Grow OS",             # der Produktname
    "Grow Companion",      # der Produktname, englisch auch im deutschen Text
    "AutoFlower AI",    # Marke plus Kuerzel, in jeder Sprache gleich
    "Text",                # lautet auf Englisch gleich
    "Google Gemini",
    "OpenAI",
    "Anthropic",
    "Ollama",
    "JPEG, PNG oder WebP. Optional.",  # nur Dateiformate und ein Wort
    "/ 10 min",            # Einheit einer Trendangabe, in beiden Sprachen gleich
    "kWh · berechnet",     # Einheit und ein Wort, das die Anlage selbst uebersetzt
}

# Zahl, Uhrzeit, Datum, Betrag, Version — mit oder ohne Einheit dahinter.
ZAHL = re.compile(r"^[\d.,:\-]+\s*(?:h|d|min|s|l|ml|kg|g|W|kWh|°C|%|€)?$")
# Bezeichner und Beispielkennungen: klein, mit Bindestrich oder Punkt (`cam-canopy`).
KENNUNG = re.compile(r"^[a-z][a-z0-9]*(?:[-.][a-z0-9]+)+$")
# Abkuerzungen und Formatplatzhalter (`CSV`, `NDJSON`, `HH:MM`, `ID`, `VPD`).
ABKUERZUNG = re.compile(r"^[A-Z][A-Z0-9]*(?::[A-Z0-9]+)*$")


def braucht_uebersetzung(text: str) -> bool:
    """Ist das ein Satz oder Wort, das auf Englisch anders lautet?

    Die Regeln sind absichtlich grob. Ein Fehlschluss in die eine Richtung kostet eine
    Zeile im Bericht, in die andere eine Uebersetzung, die niemandem auffaellt — darum
    faellt nur heraus, was ohne Zweifel gleich bleibt.
    """
    text = text.strip()
    if len(text) < 2:                      # „l", „—", „…"
        return False
    if text in OHNE_UEBERSETZUNG_NOETIG:
        return False
    if not re.search(r"[A-Za-zÄÖÜäöüß]{2}", text):
        return False
    return not (ZAHL.match(text) or KENNUNG.match(text) or ABKUERZUNG.match(text))


# Was zwischen `>` und `<` steht, ist nicht immer JSX-Text: `useState<Antwort | null>(null)`
# sieht fuer ein Muster genauso aus. TypeScript-Generics unterscheiden sich aber
# zuverlaessig durch Satzzeichen, die in einem Oberflaechentext nicht vorkommen — ein
# Semikolon, ein Gleichheitszeichen, ein Schluesselwort. Der Preis: ein Satz mit „="
# darin (`Leer = keine Intervallaufnahme`) faellt mit heraus. Er waere hier ein Hinweis,
# kein Fehler, und die Alternative — jede Generic im Bericht — macht ihn unlesbar.
CODE = re.compile(
    r"[;=`*]|//|&&|\|\||\.\.\.|\bconst\b|\breturn\b|\bfunction\b|\basync\b"
    r"|\bvoid\b|\buse[A-Z]\w+\b|\bapi\."
)


def freier_text(quelle: str) -> list[tuple[str, int]]:
    """Deutscher JSX-Text, der *nicht* in `<T>` steht — also nie uebersetzt wird.

    `<T>`-Bloecke werden vorher weggeschnitten (durch Zeilenumbrueche ersetzt, damit
    die Zeilennummern stimmen). Uebrig bleibt, was ein Element unmittelbar umschliesst.
    """
    ohne_t = T_ELEMENT.sub(lambda m: "\n" * m.group(0).count("\n"), quelle)
    treffer = []
    for m in JSX_TEXT.finditer(ohne_t):
        text = jsx_text(m.group(1) or m.group(2) or "")
        if not braucht_uebersetzung(text) or len(text.split()) < 2:
            continue
        if CODE.search(text) or text[0] in "([{(),;:":
            continue
        treffer.append((text, ohne_t[: m.start()].count("\n") + 1))
    return treffer


def jsx_text(rohtext: str) -> str:
    """Wie JSX mehrzeiligen Text zusammenfasst: Zeilen trimmen, mit Leerzeichen fuegen.

    Ohne diesen Schritt sieht ein umgebrochener Satz im Code anders aus als der
    Schluessel im Woerterbuch — und jede Uebersetzung ueber zwei Zeilen waere eine
    Waise, ohne es zu sein.
    """
    return " ".join(zeile.strip() for zeile in rohtext.split("\n") if zeile.strip())


def schluessel_aus(pfad: Path, anfang: str) -> list[str]:
    """Die deutschen Schluessel eines Woerterbuchs, in Dateireihenfolge."""
    quelle = pfad.read_text()
    beginn = quelle.index(anfang)
    ende = quelle.index("\n};", beginn)
    rumpf = quelle[beginn:ende]
    schluessel = []
    for treffer in re.finditer(
        r'^  (?:"((?:[^"\\]|\\.)*)"|([A-Za-zÄÖÜäöüß]\w*)):', rumpf, re.M
    ):
        schluessel.append(treffer.group(1) if treffer.group(1) is not None else treffer.group(2))
    return schluessel


def woerterbuch() -> tuple[list[str], list[str]]:
    """Alle Schluessel beider Woerterbuecher — und die, die in beiden stehen.

    Ein doppelter Schluessel ist kein harmloses Duplikat: der spaetere Eintrag gewinnt,
    der fruehere wird still uebergangen. Wer den falschen aendert, aendert nichts —
    weder der Compiler noch das Auge melden das.
    """
    alle: list[str] = []
    doppelt: list[str] = []
    for pfad, anfang in WOERTERBUECHER:
        for text in schluessel_aus(pfad, anfang):
            (doppelt if text in alle else alle).append(text)
    return alle, doppelt


def benutzte_texte() -> tuple[dict[str, str], set[str]]:
    """Alle Texte, die durch die Uebersetzung laufen — und alle Stringliterale.

    Das zweite Ergebnis ist die weitere Menge: Formularbeschriftungen wandern als
    `label`/`hint`-Eigenschaft durch `components/Form.tsx` und werden erst dort
    uebersetzt. Sie sind im Code nur ein Stringliteral. Fuer die Waisensuche zaehlt
    darum jedes Literal als Fundstelle — sonst waere jede Formularbeschriftung ein
    falscher Alarm.
    """
    durch_uebersetzung: dict[str, str] = {}
    literale: set[str] = set()
    for pfad in sorted(FRONTEND.rglob("*.ts*")):
        if set(pfad.parts) & {"node_modules", ".next"} or pfad == I18N:
            continue
        quelle = pfad.read_text()
        rel = pfad.relative_to(WURZEL)
        for treffer in T_ELEMENT.finditer(quelle):
            innen = treffer.group(1)
            zeile = quelle[: treffer.start()].count("\n") + 1
            ternaer = T_TERNAER.match(innen.strip())
            if ternaer:
                for text in ternaer.groups():
                    durch_uebersetzung.setdefault(text, f"{rel}:{zeile}")
            elif "{" not in innen and "<" not in innen:
                durch_uebersetzung.setdefault(jsx_text(innen), f"{rel}:{zeile}")
        for muster in (T_AUFRUF, PROP):
            for treffer in muster.finditer(quelle):
                zeile = quelle[: treffer.start()].count("\n") + 1
                durch_uebersetzung.setdefault(treffer.group(1), f"{rel}:{zeile}")
        for treffer in STRING.finditer(quelle):
            literale.add(treffer.group(1))
        for treffer in JSX_TEXT.finditer(quelle):
            literale.add(jsx_text(treffer.group(1) or treffer.group(2) or ""))
    return durch_uebersetzung, literale


def unverpackt() -> dict[str, str]:
    """Freier deutscher JSX-Text je Datei — der dritte Befund."""
    gefunden: dict[str, str] = {}
    for pfad in sorted(FRONTEND.rglob("*.ts*")):
        if set(pfad.parts) & {"node_modules", ".next"} or pfad == I18N:
            continue
        rel = pfad.relative_to(WURZEL)
        for text, zeile in freier_text(pfad.read_text()):
            gefunden.setdefault(text, f"{rel}:{zeile}")
    return gefunden


def main() -> int:
    schluessel, doppelt = woerterbuch()
    durch_uebersetzung, literale = benutzte_texte()
    vorhanden = set(durch_uebersetzung) | literale

    waisen = [k for k in schluessel if k not in vorhanden]
    ohne = {
        k: v
        for k, v in durch_uebersetzung.items()
        if k not in set(schluessel) and braucht_uebersetzung(k)
    }
    frei = unverpackt()

    print(f"{len(schluessel)} Eintraege im Woerterbuch, {len(durch_uebersetzung)} Texte im Code.")
    if waisen:
        print(f"\nWaisen — Uebersetzung ohne Text im Code ({len(waisen)}):")
        for text in waisen:
            print(f"  {text[:120]!r}")
    if doppelt:
        print(f"\nDoppelt — Schluessel in beiden Woerterbuechern ({len(doppelt)}):")
        for text in doppelt:
            print(f"  {text[:120]!r}")
    if frei:
        print(f"\nNicht angeschlossen — deutscher Text ohne <T>/t() ({len(frei)}):")
        for text, fundstelle in sorted(frei.items(), key=lambda p: p[1]):
            print(f"  {fundstelle}  {text[:100]!r}")
    if ohne:
        print(f"\nOhne Uebersetzung — bleibt deutsch ({len(ohne)}):")
        for text, fundstelle in sorted(ohne.items(), key=lambda p: p[1]):
            print(f"  {fundstelle}  {text[:100]!r}")
    if not waisen:
        print("\nKeine Waisen.")
    return 1 if ((waisen or doppelt) and "--strict" in sys.argv) else 0


if __name__ == "__main__":
    raise SystemExit(main())
