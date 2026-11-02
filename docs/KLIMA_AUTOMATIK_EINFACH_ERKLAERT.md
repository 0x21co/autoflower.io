# Wie die Klima-Automatik wirklich funktioniert — einfach erklärt

Dieses Dokument erklärt, wie AutoFlower Ihre Geräte (Abluft, Umluft, Heizung,
Be-/Entfeuchter, Licht …) automatisch steuert. Ohne Formeln, ohne Grow-Fachjargon,
Schritt für Schritt — aber vollständig genug, dass Sie am Ende verstehen, **warum**
Ihre Anlage genau das tut, was sie tut, und **wann** sie bewusst nichts tut.

Es ist kein Ersatz für das ausführliche [Benutzerhandbuch](BENUTZERHANDBUCH.md)
(Kapitel 10–14 dort gehen technischer ins Detail), sondern der verständliche Einstieg
davor.

---

## 1. Das Grundprinzip in einem Satz

**Die Anlage schaut regelmäßig auf Ihre Messwerte, vergleicht sie mit den Zielwerten
der aktuellen Wachstumsphase, und stellt dann Ihre Geräte so ein, dass die Messwerte
sich den Zielwerten annähern — für jedes Gerät auf eine Art, die zu diesem Gerät passt.**

Der letzte Halbsatz ist der wichtigste. Es gibt nämlich **nicht eine** Automatik,
sondern für jede Aufgabe eine passende Methode. Ein Fenster, das Sie nur öffnen oder
schließen können, wird anders behandelt als eine Jalousie, die Sie auf jede
Zwischenstufe stellen können — obwohl beide dasselbe Ziel haben (Licht regulieren).
Genauso ist es bei Ihren Geräten.

---

## 2. Die drei Zutaten, aus denen jede Regel entsteht

Bevor die Anlage überhaupt eine Regel bauen kann, braucht sie drei Dinge. Fehlt eins
davon, entsteht für die betroffene Aufgabe **keine** Regel — die Anlage rät nicht,
sie lässt es dann bewusst offen und sagt Ihnen das auch (als Hinweis).

| Zutat | Beispiel | Woher kommt sie |
|---|---|---|
| **Ein Messwert** | Temperatur, Luftfeuchte | Ein angeschlossener, bereits Daten liefernder Sensor |
| **Ein Zielwert** | „22–25–27 °C" (Minimum–Ziel–Maximum) | Die gerade laufende Wachstumsphase Ihres Grows |
| **Ein Gerät mit passender Rolle** | Abluft, Umluft, Heizung, Kühlung, Luftbefeuchter, Entfeuchter, Licht | Von Ihnen bei der Geräte-Einrichtung vergeben |

Die **Rolle** eines Geräts ist entscheidend — sie sagt der Anlage, wofür das Gerät
zuständig ist. Ein Gerät ohne Rolle wird von der Automatik komplett ignoriert, egal
wie es heißt oder welcher Treiber dahintersteckt.

---

## 3. Zwei ganz verschiedene Geräte-Typen — und warum das wichtig ist

Das ist der Kernpunkt, um den es in diesem Dokument vor allem geht, weil er am
häufigsten zu Missverständnissen führt.

### 3.1 Der Schalter

Manche Geräte kennen nur zwei Zustände: **an** oder **aus**. Eine einfache
Steckdose zum Beispiel, oder ein Gerät, das zwar selbst mehrere Stufen hat, aber
nicht vom System aus gesteuert wird, sondern von Hand an einem Drehknopf am Gerät
eingestellt wurde — das System darf dann nur noch „Strom drauf" oder „Strom weg"
sagen.

**Wie die Anlage einen Schalter steuert:** mit zwei Schaltpunkten statt einem.

Stellen Sie sich eine Heizung mit Thermostat vor, die bei 18 °C angeht und erst bei
21 °C wieder ausgeht — nicht bei genau 20 °C an **und** aus. Würde sie bei ein und
demselben Wert an- und ausschalten, würde sie bei jedem kleinsten Wackler des
Messwerts ständig klackern. Zwei unterschiedliche Punkte — einer zum Einschalten,
einer zum Ausschalten, mit etwas Abstand dazwischen — verhindern das. Diese Technik
heißt in der Anlage **Hysterese**, das Grundprinzip ist einfach das eines ganz
normalen Thermostats.

### 3.2 Der Dimmer

Andere Geräte lassen sich stufenlos oder in vielen kleinen Schritten einstellen —
zum Beispiel 0 bis 100 Prozent, oder bei manchen Herstellern (etwa AC Infinity)
in Stufen von 0 bis 10. Bei so einem Gerät wäre es Verschwendung, es nur an und aus
zu schalten: Die Anlage kann viel feiner nachsteuern.

**Wie die Anlage einen Dimmer steuert:** mit einem **stetigen Regler**, der ständig
nachrechnet, wie weit der Messwert vom Ziel entfernt ist, und die Leistung
entsprechend anpasst — nicht nur „an/aus", sondern jede Zwischenstufe. Das Prinzip
dahinter nennt man PID-Regler; die Details dazu stehen in Abschnitt 5.

### 3.3 Woher weiß die Anlage, welcher Typ ein Gerät ist?

**Das legen Sie fest**, bei der Einrichtung des Geräts, mit der Einstellung
„Steuerungsmodus" (im Code `control_mode`, entweder „Ein/Aus" oder „Prozent/Stufen").
Es hängt **nicht** vom Hersteller oder Treiber ab — ein AC-Infinity-Gerät kann
genauso als reiner Schalter eingerichtet werden wie ein einfaches Steckdosenrelais
als „Prozent" (auch wenn Letzteres wenig Sinn ergibt). Die Anlage fragt bei jeder
Regel-Erzeugung genau diese eine Einstellung ab und entscheidet danach, welche der
beiden Methoden aus 3.1/3.2 sie für dieses Gerät baut.

**Zur Sicherheit gibt es ein Netz darunter:** Selbst wenn bei einem Gerät versehentlich
„Prozent" eingestellt wäre, obwohl es technisch gar nicht dimmen kann, würde die
Anlage vor dem Senden an die Hardware trotzdem auf 0 % oder 100 % runden — sie fragt
zusätzlich beim technischen Treiber nach, was das Gerät tatsächlich kann, und richtet
sich danach. Falsche Prozentwerte an ein Relais zu schicken, kann also nicht passieren.

---

## 4. Der stetige Regler (PID) — das Herzstück bei Dimmern

Das klingt zunächst kompliziert, ist aber ein sehr altes, sehr einfaches Prinzip —
dasselbe, das in jedem Haushalts-Thermostat mit Stellventil oder in einem
Tempomat im Auto steckt.

### 4.1 Die Grundidee: je weiter weg vom Ziel, desto stärker gegensteuern

Stellen Sie sich vor, Sie duschen und wollen die Wassertemperatur einstellen:

- Ist das Wasser **sehr** kalt, drehen Sie kräftig auf.
- Ist es nur **ein kleines bisschen** zu kalt, drehen Sie nur ein kleines bisschen.
- Passt die Temperatur, lassen Sie den Hahn stehen.

Genau das macht der Regler mit Ihrer Abluft, Heizung oder Ihrem Luftbefeuchter: Er
schaut regelmäßig (typischerweise alle 60 Sekunden) auf den Messwert, berechnet den
Abstand zum Zielwert und stellt die Leistung entsprechend proportional ein — nicht
sprunghaft zwischen zwei festen Werten, sondern fein abgestuft.

### 4.2 Die Toleranz: nicht bis auf die Nachkommastelle genau

Würde die Anlage exakt auf den Zielwert regeln (zum Beispiel genau 24,00 °C), müsste
sie bei jeder winzigen Abweichung sofort mit voller Kraft gegensteuern — das
Gerät würde ständig auf Anschlag fahren, nur um am Ende doch nur 24,3 °C statt
24,0 °C zu erreichen, weil mehr physikalisch gar nicht drin ist. Deshalb regelt die
Anlage stattdessen auf den **Rand eines kleinen Toleranzbands** um den Zielwert
(zum Beispiel ±0,3 °C bei der Temperatur, ±1,0 Prozentpunkte bei der Feuchte).
Das findet von selbst die kleinste Leistung, die reicht, um innerhalb dieses
Bands zu bleiben — leiser, sparsamer, ohne ständiges Auf-und-Ab.

### 4.3 Warum bei Temperatur und Feuchte unterschiedlich „scharf" geregelt wird

Bei der Temperatur ist dieses Toleranzband an einer echten, gemessenen Anlage
eingemessen worden (siehe Benutzerhandbuch, Abschnitt 10.3) — die Werte sind also
keine Vermutung, sondern beobachtetes Verhalten einer echten Box. Bei der Feuchte
gibt es diese Einmessung an echten Daten bislang **nicht** — die Startwerte dort
sind plausibel gewählt, aber noch nicht an einer echten Anlage überprüft. Das wird
sich mit der Zeit verbessern, sobald genug Erfahrungswerte vorliegen.

### 4.4 Wichtig: Der Zielwert steht nicht fest in der Regel

Der Regler liest den Zielwert bei **jeder** Berechnung frisch aus der gerade
laufenden Wachstumsphase — er merkt sich ihn nicht. Wechseln Sie die Phase (z. B.
von „vegetativ" zu „Blüte") oder verläuft gerade eine Rampe (ein sanfter Übergang
von einem Zielwert zum nächsten über mehrere Tage), rechnet der Regler beim
nächsten Durchlauf automatisch mit dem dann gültigen, neuen Wert weiter — ohne dass
irgendjemand die Regel selbst anfassen muss.

### 4.5 Wenn mehr Abluft nichts mehr bringt

Ist das Zelt so warm, dass die Abluft es nicht mehr nennenswert kühlen kann (zum Beispiel
weil die Lampe mehr Wärme erzeugt, als die Abluft abführt), bleibt die Temperatur über dem
Toleranzband — egal wie stark die Abluft läuft. Früher stand die Abluft dann stundenlang auf
80 % und mehr, ohne dass es etwas brachte (Nacht vom 01. auf den 02.10.: 80 % bei 26,5 °C,
danach Stufe 2 bei 26,6–27,0 °C).

Seit WP-538 erkennt der Temperaturregler der Abluft das selbst: war der Ausgang eine halbe
Stunde lang mindestens 80 %, ohne dass die Abweichung um 0,2 K kleiner wurde, **hält** er die
Abluft bei 50 %. Freigegeben wird, sobald die Temperatur wieder an die Bandkante kommt, sich
die Abweichung um 1,5 K verschlechtert oder drei Stunden um sind — dann wird neu geprüft, ob
mehr Abluft inzwischen wieder etwas bringt. Im Aktionsprotokoll steht dann „Mehr Ausgang
bringt nichts … gehalten bei 50 %“, und der Wächter meldet das Ziel weiter als unerreichbar.
Die Werte (`temperature_futile_*`) stehen in der Synthese-Konfiguration; `0` bei
`temperature_futile_after_s` schaltet die Funktion ab. Für Heizungen gilt sie nicht. Sie wirkt
erst nach einem Neuaufbau des Regelsatzes (Abschnitt 9).

---

## 5. Der Schwellwert-Schalter (Hysterese) — das Herzstück bei An/Aus-Geräten

### 5.1 Zwei Schaltpunkte statt einem

Wie in Abschnitt 3.1 beschrieben: ein Gerät geht am **Rand** des erlaubten Bereichs
an (zum Beispiel „Feuchte über 60 %" bei einem Entfeuchter) und erst am **Zielwert**
wieder aus (zum Beispiel „Feuchte unter 52 %"), nicht an derselben Stelle. Der
Abstand zwischen beiden Punkten verhindert das Klackern, das ein Thermostat mit nur
einer Schaltschwelle hätte.

### 5.2 Das „Halten": wenn zwei Regler sich in die Quere kommen

Manchmal steuern **zwei** Regeln dasselbe Gerät — zum Beispiel regelt die
Temperaturregel normalerweise die Abluft, aber wenn die Feuchte zu hoch wird, soll
kurzzeitig **die Feuchte** das Sagen haben, nicht die Temperatur.

**Das Problem ohne „Halten":** Sobald die Feuchte durch die höher gestellte Abluft
kurz unter die Schaltschwelle sinkt, würde die Feuchteregel sofort verstummen — und
im selben Moment die Temperaturregel die Abluft wieder zurückdrehen. Die Feuchte
steigt sofort wieder, die Feuchteregel greift erneut ein, und so weiter. Das Gerät
pendelt im Minutentakt hin und her.

**Die Lösung:** eine zweite, etwas niedrigere Schwelle — die **Freigabeschwelle**.
Die Feuchteregel schaltet zwar bei derselben oberen Grenze ein, **hält** die höhere
Leistung aber so lange, bis die Feuchte spürbar unter diese niedrigere
Freigabeschwelle gefallen ist — erst dann gibt sie das Gerät wieder an die
Temperaturregel zurück. Ein ausführliches Beispiel mit echten Anlagenwerten finden
Sie im [Benutzerhandbuch, Abschnitt 12.2a](BENUTZERHANDBUCH.md).

---

## 6. Wer gewinnt, wenn zwei Regeln dasselbe Gerät wollen?

Jede Regel hat eine **Priorität**. Bei einem Konflikt gewinnt zunächst die Regel mit
der höheren Priorität. In den meisten Phasen steht die Feuchte vor der Temperatur —
70 % Luftfeuchte in der späten Blüte ist ein echtes Schimmelrisiko, zwei Grad zu
warm dagegen meist nicht. Diese Rangfolge lässt sich pro Phase in der
Phasenvorlage anders einstellen.

Bei **gleicher** Priorität gewinnt die Regel, die die höhere Leistung fordert —
lieber einmal zu viel gekühlt als einmal zu wenig.

---

## 7. Die Sicherheitsbremsen: was die Automatik bewusst NICHT tut

Das ist der Teil, nach dem Sie ausdrücklich gefragt haben — wann darf ein Gerät
eine Zeit lang **gar nicht** neu geregelt werden?

### 7.1 Mindestschaltzeit — „nach dem Schalten erstmal Ruhe"

Jeder Ein/Aus-Wechsel (also wirklich nur **aus → an** oder **an → aus**, nicht eine
reine Leistungsänderung wie „40 % auf 45 %") verschleißt ein Relais ein kleines
Stückchen. Deshalb kann jedes Gerät eine **Mindestschaltzeit** in Sekunden haben
(einstellbar unter „Geräte" → „Verwalten"): Ist ein Gerät gerade erst umgeschaltet
worden, blockiert die Anlage einen erneuten Schaltwunsch **in die andere
Richtung**, bis diese Zeitspanne verstrichen ist.

**Konkret:** Steht die Mindestschaltzeit auf 600 Sekunden (10 Minuten) und ein
Luftbefeuchter ist gerade erst angegangen, kann er frühestens 10 Minuten später
wieder ausgeschaltet werden — selbst wenn die Feuchte schon vorher wieder passt. Neu
angelegte An/Aus-Luftbefeuchter bekommen automatisch 600 Sekunden als Vorgabe (weil
genau dieses Problem — ein Befeuchter, der alle paar Minuten klackert — auf einer
echten Anlage beobachtet wurde); Sie können den Wert ändern oder mit `0` ganz
abschalten.

**Wichtig:** Das gilt nur für Automatik- und KI-Modus-Regeln, nie für den
Notlauf/Fail-Safe der Anlage (siehe 7.3) — der darf immer sofort eingreifen, auch
wenn ein Gerät gerade erst geschaltet hat. Ein Relais ist ersetzbar, ein überhitztes
Zelt nicht.

### 7.2 Höchstlaufzeit — „nicht endlos am Stück"

Manche Geräte (typischerweise Pumpen) dürfen eine festgelegte Höchstzeit am Stück
nicht überschreiten — das schützt zum Beispiel vor einem überlaufenden Wassertopf,
falls eine Regel einmal „hängen bleibt". Läuft ein Gerät länger als erlaubt, greift
ein eigener Wächter ein und schaltet es unabhängig von der eigentlichen Regel ab.

### 7.3 Die Blindflug-Sperre — „kein Regeln nach veralteten Werten"

Liefert ein Sensor schon eine Weile keine neuen Werte mehr, blockiert die Anlage
automatische Schaltvorgänge, die auf diesem Messwert beruhen — sie regelt nicht
„blind" auf einen Wert, der vielleicht längst nicht mehr stimmt. Ein Mensch darf in
so einem Fall trotzdem von Hand eingreifen (er sieht ja auf dem Bildschirm, dass die
Daten alt sind), eine automatische Regel nicht.

### 7.4 Der Notlauf (Fail-Safe) — die einzige Ausnahme von allem oben

Es gibt einen einzigen Akteur, für den **keine** der oben genannten Bremsen gilt:
das System selbst, im echten Notfall (zum Beispiel eine Sicherheitsgrenze wird
drastisch überschritten). Dieser Notlauf darf sofort eingreifen, unabhängig von
Mindestschaltzeit oder Blindflug-Sperre — genau deshalb, damit eine
Verschleiß-Schutzregel nicht ausgerechnet in dem Moment verhindert, dass die Abluft
angeht, wenn es im Zelt gefährlich heiß wird.

---

## 8. Wie viel Freiheit hat die Automatik? Die Automatikstufen

Die Anlage kennt sechs Stufen (0 bis 5), die bestimmen, was automatisch passieren
darf. Grob zusammengefasst:

| Stufe | Was passiert automatisch |
|---|---|
| **0** | Nichts. Reine Beobachtung, nur Sie schalten von Hand. |
| **1–2** | Bereits eingerichtete Regeln dürfen schalten. Ab Stufe 2 erscheinen zusätzlich Vorschläge, die Sie sich anschauen können. |
| **3** | Sie können vorgeschlagene Einzelaktionen und Regeln mit einem Klick übernehmen. |
| **4–5** | Bestimmte, klar eingegrenzte Vorschläge kann die Anlage auch ganz ohne Ihren Klick umsetzen. |

**Wichtig:** Eine höhere Stufe baut nicht automatisch neue Regeln oder rechnet
bestehende neu. Wenn Sie zum Beispiel den „KI-Modus" (die automatische
Klimaregelung nach Phasenzielen) unterhalb von Stufe 3 eingeschaltet hatten,
bleiben seine Regeln auch nach dem Hochstellen zunächst **deaktiviert** — Sie
müssen den KI-Modus dafür einmal aus- und wieder einschalten (oder die Phase
wechseln), damit er sich mit dem neuen Stand neu aufbaut. Details und eine
Fehlersuche-Tabelle („Warum passiert nichts?") stehen im
[Benutzerhandbuch, Abschnitt 13](BENUTZERHANDBUCH.md).

---

## 9. Wann wird der Regelsatz überhaupt neu gebaut?

Das ist eine häufige Verwechslung: **Ein neuer Code auf dem Server ändert
bestehende, bereits gespeicherte Regeln nicht automatisch.** Der Regelsatz wird nur
in diesen Fällen neu erzeugt:

- Sie schalten den KI-Modus aus und wieder ein.
- Sie stoßen ausdrücklich einen „Regelsatz neu bauen" an.
- Ihre Anlage wechselt automatisch in die nächste Wachstumsphase.

Ändert sich also zum Beispiel, wie ein Gerät geregelt wird (etwa weil eine
Verbesserung eingespielt wurde), wirkt das erst, sobald einer dieser drei Auslöser
eintritt — nicht sofort beim Hochfahren des Servers.

---

## 10. Wo sehen Sie, was die Anlage gerade tut?

| Wo | Was Sie dort finden |
|---|---|
| **Aktionsprotokoll / Verlauf** | Jede tatsächliche Schaltung, mit der auslösenden Regel und einer Begründung im Klartext (z. B. „Feuchte über 66,6 %, gehalten bis unter 63,6 % — aktuell 65,1 %"). |
| **Automatisierungen** | Ihre eingerichteten Regeln, ob aktiv, Bedingungen und Aktion. |
| **KI-Modus** | Phase, Zielwerte, die daraus erzeugten Regeln, sowie Hinweise, falls für eine Aufgabe keine Regel gebaut werden konnte. |
| **Empfehlungen** | Vorschläge, die (noch) keine feste Regel sind, mit Begründung, erwarteter Wirkung und Ihrem Entscheidungsstatus. |

Wenn eine Regel **nicht** eingegriffen hat, lohnt sich diese Reihenfolge beim
Nachschauen: Ist die Regel überhaupt aktiv? Ist die Automatikstufe hoch genug? Ist
der Auslöser/die Bedingung erfüllt? Ist das Gerät erreichbar? Greift gerade eine der
Sicherheitsbremsen aus Abschnitt 7?

---

## 11. Ehrlich gesagt: was die Automatik NICHT tut

Damit keine falschen Erwartungen entstehen:

- **Eine Ausgangsgrenze ist kein Erfolgsversprechen.** Wenn Sie einen Lüfter auf
  „maximal 80 %" begrenzen, dieser aber selbst bei 100 % zu schwach für Ihr Zelt
  wäre, wird das Ziel trotzdem nicht erreicht — die Anlage begrenzt nur, was
  angefordert wird, sie kann keine Physik überlisten.
- **Eine „für 30 Minuten" freigegebene Empfehlung stellt das Gerät danach nicht
  garantiert automatisch zurück.** Es gibt aktuell keinen allgemeinen Timer dafür,
  der den vorherigen Zustand wiederherstellt — eine andere aktive Regel, Ihr eigenes
  Eingreifen, oder eine Schutzfunktion können den Zustand in der Zwischenzeit ändern.
- **Ein Alarm schaltet von sich aus nichts.** Eine Warnmeldung (z. B. „Feuchte zu
  hoch") ist eine Information für Sie — ob und wie stark gegengesteuert wird,
  entscheidet weiterhin die jeweilige Regel, nicht der Alarm selbst.
- **Bewässerung, CO₂-Dosierung und pH-/EC-Steuerung** entstehen aktuell nicht aus
  dieser automatischen Klimaregelung.

---

## 12. Kurzglossar

| Begriff | Bedeutung in einfachen Worten |
|---|---|
| **Rolle** | Wofür ein Gerät zuständig ist (Abluft, Heizung, Luftbefeuchter …) |
| **Zielband** | Minimum–Ziel–Maximum einer Messgröße in der aktuellen Wachstumsphase |
| **Stetiger Regler (PID)** | Rechnet den Abstand zum Ziel und stellt die Leistung fein abgestuft ein (nur bei dimmbaren Geräten) |
| **Toleranzband** | Wie nah am Zielwert „gut genug" ist, damit der Regler nicht ständig nachjustiert |
| **Hysterese** | Zwei getrennte Schaltpunkte (ein/aus) statt einem, gegen ständiges Klackern |
| **Halten / Freigabeschwelle** | Eine Regel behält ein Gerät, bis der Messwert spürbar besser ist, nicht nur „knapp im grünen Bereich" |
| **Priorität** | Legt fest, welche Regel gewinnt, wenn zwei dasselbe Gerät wollen |
| **Mindestschaltzeit** | Zeit, die nach einem Ein/Aus-Wechsel vergehen muss, bevor wieder umgeschaltet werden darf |
| **Blindflug-Sperre** | Verhindert automatisches Regeln nach zu alten Messwerten |
| **Notlauf/Fail-Safe** | Der einzige Weg, der alle Bremsen übergehen darf, im echten Notfall |
| **Automatikstufe** | Wie viel die Anlage ohne Ihren Klick darf (0 = nichts, 5 = am meisten) |

---

*Für die technischen Details, Grenzfälle und den genauen Code hinter jeder Aussage
dieses Dokuments: [Benutzerhandbuch](BENUTZERHANDBUCH.md), Kapitel 10–15, sowie
`backend/automation/synthesis.py` (Regel-Erzeugung), `backend/automation/pid.py`
(stetiger Regler) und `backend/automation/safety.py` (Sicherheitsbremsen).*
