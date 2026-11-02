# Entwurf — AI-Modus mit Phasen-Templates

Stand: 2026-09-01 · Historischer Beschluss vom 2026-09-01; seit 2026-09-08
für die aktuelle Pflanzenintelligenz **überholt, nicht als Steuerungsauftrag umsetzen**.

> Die aktuelle Produktgrundlage ist das
> [Pflanzenintelligenz-Produktkonzept](../PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md),
> konkretisiert durch den [Hardwareplan](../KI_VISION_HARDWAREPLAN.md).
> Regelsynthese, Aktorzugriff und adaptive Sollwertänderungen gehören nicht dazu.
> Der folgende Entwurf bleibt als Entscheidungshistorie erhalten. Phasenkontext,
> versionierte Templates und Quellen können für Beobachtung und Vergleich weitergenutzt
> werden; daraus folgt keine Steuerungsbefugnis. Bereits umgesetzte Pakete und ADR-0020
> werden durch diese Dokumentkorrektur nicht rückwirkend als ungebaut behandelt.
Spec: §3, §11, §12, §13, §17–§21, §35, §36, §49, §51, §56

Der Benutzer will Folgendes sagen können: *„Ich habe den Samen eingesetzt, ich bin in der
Keimlingsphase"* — und die Anlage weiss ab da, welche Werte gelten, und hält sie selbst.
Dieses Dokument beschreibt, wie das gebaut wird, welche Zahlen dahinterstehen und woher
sie stammen.

---

## 1. Was schon da ist, und was fehlt

Die Bausteine liegen fast alle. Das ist die wichtigste Erkenntnis dieses Entwurfs — es
wird **kein zweiter Steuerpfad** gebaut.

| Vorhanden | Wo |
|---|---|
| `GrowPhase` mit `targets` (min/target/max je Messgrösse) und `light_schedule` | `grow/models.py` |
| Phasenwechsel als API + Timeline-Event | `api/v1/grows.py` — `POST /grows/{id}/phases/activate` |
| `GrowProfile` mit `is_template`, Import/Export als YAML | `grow/profiles.py` |
| Deterministische Rule Engine mit Hysterese, PID, Konfliktauflösung | `automation/engine.py`, `rules.py` |
| Safety Policy Engine + Actuation Gateway + Audit | `automation/safety.py`, `gateway.py` |
| Autonomie-Level 0–5 am Grow, Autopilot ab Level 4 | `Grow.autonomy_level`, `ai/recommendations.py:autopilot` |
| Zielbereiche werden bereits gelesen — Alerts, Stability Score, PID-Sollwert | `sensors/metrics.py:parse_targets` |

**Die vier Lücken:**

1. **Zielwerte sind je Grow von Hand einzutippen.** Es gibt keine wiederverwendbare,
   fachlich belegte Phasenbibliothek. Der Beispiel-Grow in `core/seed.py` hat fünf Phasen
   mit brauchbaren Werten — die sind aber Seed-Daten für *einen* Grow, kein Katalog.
2. **Zwischen Zielwert und Gerät liegt Handarbeit.** Die Phase sagt „rF 45–62 %".
   Damit daraus die Abluft hochfährt, muss jemand eine `Automation` schreiben und dort
   die Geräte-ID eintragen. Genau dieser Schritt soll wegfallen.
3. **Es fehlt der Begriff „Rolle".** `grow/profiles.py` sagt im Modulkopf ausdrücklich,
   warum Geräte nicht ins Profil gehören: sie haben Installations-IDs. Für ein Rezept,
   das schalten soll, braucht es die Zuordnung *„Rolle im Rezept" → „Gerät in dieser Box"*.
   Der Modulkopf nennt das „ein eigenes Paket". Das ist dieses hier.
4. **Der Autopilot handelt nur auf Empfehlungen**, nicht auf einem Sollwert. Er führt
   `Recommendation`-Objekte aus, die aus Mustererkennung entstehen — er regelt nicht.

---

## 2. Strategie — die eine Entscheidung, die alles andere bestimmt

> **Der AI-Modus erzeugt keine Schaltbefehle. Er erzeugt Regeln.**

Aus *Phase + Zielwerte + Rollenzuordnung* wird ein vollständiger, lesbarer Regelsatz
synthetisiert und als ganz normale `Automation`-Zeilen abgelegt. Ab da läuft alles über
den Weg, den es schon gibt:

```
Phase-Template  ──►  Zielwerte der Phase  ─┐
Rollenzuordnung ─────────────────────────┬─┴─►  Regelsynthese
                                         │           │
                                         │           ▼
Messwerte ──► Kennzahlen ──► Rule Engine ◄───── Automation-Zeilen
                                 │
                                 ▼
                      Safety Policy ──► Gateway ──► Treiber ──► Audit
```

Warum so und nicht als eigener Regler:

* **Explainable (§2, CLAUDE.md).** Der Benutzer kann sich ansehen, *was* der AI-Modus
  gerade tut — als Regel im Klartext (`Rule.describe()` gibt es schon), nicht als
  Blackbox. „Warum lief die Abluft?" hat eine Antwort, die man aufschreiben kann.
* **Safety first.** Es entsteht kein neuer Pfad zur Hardware. Die Safety Policy Engine
  bleibt der einzige Durchgang, und sie wird nicht umgangen, sondern benutzt.
* **Testbar ohne Hardware (§49).** Regelsynthese ist eine reine Funktion:
  `(Phase, Rollen, Geräte) → list[Rule]`. Sie lässt sich mit Tabellen prüfen.
* **Kein Sprachmodell im Regelkreis.** Bewusst. §17 verlangt eine deterministische
  Engine, und eine Anlage, die eine Heizung schaltet, weil ein Modell einen Satz
  fortgeschrieben hat, ist nicht begründbar. Wo die AI wirklich hilft, steht in §7.

---

## 3. Die Phasen — recherchierte Grundlage

Die Werte unten sind der Konsens aus Kultivierungsliteratur und LED-Herstellerangaben,
gegengeprüft gegen die Werte, die in `core/seed.py` bereits stehen (sie decken sich).
Quellen stehen in §9.

**Zwei Vorgaben, die für die ganze Tabelle gelten:**

* **Basislinie ohne CO₂-Anreicherung.** Alle Temperatur- und PPFD-Werte gelten für einen
  Raum mit Umgebungs-CO₂ (400–600 ppm). Wer anreichert, fährt heisser und heller — das
  ist ein **eigenes Template** (`*-co2`), keine Fussnote, weil sonst jemand die hohen
  Temperaturen ohne die CO₂-Anlage übernimmt.
* **rF-Werte sind Tageswerte (Licht an).** Nachts liegt die Feuchte naturgemäss höher;
  die Templates führen deshalb `humidity_night` getrennt.

### 3.1 Photoperiodisch (Standard)

| # | Phase (Schlüssel) | Tage | Licht | Temp Tag °C<br>min/ziel/max | Temp Nacht °C | rF % Tag<br>min/ziel/max | VPD kPa | PPFD<br>µmol/m²s | DLI<br>mol/m²d | EC<br>mS/cm | pH Erde |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `germination` Keimung | 3–10 | dunkel/18 h schwach | 22 / 24 / 26 | 21–24 | 70 / 75 / 85 | 0,4–0,6 | 0–100 | – | 0,0–0,4 | 6,0–6,5 |
| 2 | `seedling` Keimling | 14–21 | 18/6 | 22 / 24 / 27 | 20 / 22 / 24 | 60 / 70 / 80 | 0,4–0,8 | 150–300 | 12–20 | 0,4–0,8 | 6,0–6,5 |
| 3 | `vegetative_early` Wachstum früh | 14–21 | 18/6 | 22 / 25 / 28 | 20 / 22 / 24 | 58 / 65 / 75 | 0,8–1,0 | 300–500 | 22–30 | 0,8–1,4 | 6,0–6,5 |
| 4 | `vegetative_late` Wachstum spät | 7–28 | 18/6 | 23 / 26 / 28 | 21 / 23 / 25 | 55 / 62 / 70 | 1,0–1,2 | 500–700 | 30–40 | 1,2–1,8 | 6,0–6,5 |
| 5 | `stretch` Übergang / Streckung (Blütewoche 1–3) | 21 | 12/12 | 23 / 25 / 28 | 20 / 22 / 24 | 55 / 60 / 70 | 1,0–1,2 | 600–800 | 30–40 | 1,4–1,8 | 6,0–6,5 |
| 6 | `flowering` Blüte (Woche 4–6) | 21 | 12/12 | 22 / 24 / 27 | 19 / 21 / 23 | 45 / 52 / 60 | 1,2–1,4 | 700–1000 | 35–45 | 1,8–2,2 | 6,0–6,5 |
| 7 | `late_flowering` Späte Blüte / Reife (Woche 7 → Ernte) | 14–21 | 12/12 | 20 / 22 / 25 | 17 / 19 / 21 | 38 / 45 / 52 | 1,2–1,6 | 600–900 | 30–40 | 1,8–2,2 →&nbsp;Flush 0,0–0,4 | 6,0–6,5 |
| 8 | `drying` Trocknung | 7–14 | dunkel | 15 / 18 / 20 | = Tag | 55 / 60 / 65 | 0,7–0,9 | 0 | – | – | – |
| 9 | `curing` Fermentation | 21+ | dunkel | 15 / 18 / 21 | = Tag | 58 / 62 / 65 | – | 0 | – | – | – |

Für Hydro/Coco gilt **pH 5,6–6,0** statt 6,0–6,5 — deshalb ist das Medium ein Merkmal
des Templates (`medium: soil | coco | hydro`), keine freie Notiz.

### 3.2 Automatik (Autoflower)

Autoflowering-Sorten wechseln **nach Alter**, nicht nach Lichtlänge. Das Template heisst
`autoflower-standard`, hat **durchgehend 18/6 oder 20/4**, überspringt `stretch` als
eigenen Lichtwechsel und ist kürzer:

`germination` 3–7 d · `seedling` 14 d · `vegetative_early` 14 d · `flowering` 28 d ·
`late_flowering` 14–21 d · `drying` · `curing` — insgesamt unter 10 Wochen ab Saat.

**Der wichtige Unterschied im Code:** Bei Autoflower darf der Phasenwechsel *nicht* den
Lichtplan von 18/6 auf 12/12 stellen. Ein Template, das das täte, würde den Ertrag
kosten. Deshalb trägt jede Phase ihren Lichtplan selbst, statt ihn aus der Phasenart
abzuleiten.

### 3.3 Rampen innerhalb einer Phase

Die Recherche ist an einer Stelle eindeutig, die ein starres min/ziel/max nicht abbildet:
in der **späten Blüte werden Temperatur und Feuchte über die Wochen abgesenkt** — etwa
von 26 °C / 60 % auf 20 °C / 45 % in der letzten Woche. Ein Sprung beim Phasenwechsel
wäre ein Kälteschock.

Deshalb bekommt eine Phase optional `ramps`: Stützstellen über den Phasentag, zwischen
denen linear interpoliert wird.

```yaml
- key: late_flowering
  planned_days: 21
  targets:
    temperature: { min: 20, target: 22, max: 25 }
  ramps:
    temperature: [{ day: 0, target: 25 }, { day: 14, target: 22 }, { day: 21, target: 20 }]
    humidity:    [{ day: 0, target: 52 }, { day: 21, target: 45 }]
```

Fehlt `ramps`, gilt `targets` konstant. Die Rampe verschiebt **nur** `target`; `min`/`max`
bleiben die Bandgrenzen der ganzen Phase, damit der Alert-Rand nicht mitwandert.

---

## 4. Datenmodell

Vier Ergänzungen. Drei davon sind neue Spalten auf bestehenden Tabellen — der Katalog ist
die einzige neue Tabelle.

### 4.1 `phase_template` — der Katalog (neu)

```
phase_template
  id            uuid
  key           text        # "photoperiod-soil-standard"
  version       int
  name          text        # "Photoperiodisch · Erde · Standard"
  description   text
  medium        text        # soil | coco | hydro | null
  cultivar_type text        # photoperiod | autoflower
  is_system     bool        # mitgeliefert, nicht löschbar
  source        text        # Herkunft/Beleg, siehe §9
  data          jsonb       # Phasenliste, Format unten
  unique(key, version)
```

**Warum eine eigene Tabelle statt `GrowProfile(is_template=True)`?** Ein `GrowProfile`
ist laut seinem Modulkopf ein *Rezept für eine Anlage* — es bringt Zonen und
Sicherheitsgrenzen mit. Ein Phasen-Template ist enger und wird anders benutzt: es wird
mitgeliefert, versioniert, und man wählt beim Anlegen eines Grows genau eines aus.
Beides in eine Tabelle zu legen hiesse, `data` je nach `kind` anders zu lesen.

Alternative, falls sich das im Bau als Doppelung erweist: `ProfileKind.PHASES` ergänzen.
Wird beim Bau von WP-082 entschieden und als ADR festgehalten.

### 4.2 `device.role` — die fehlende Zuordnung (neue Spalte)

```
device.role  text | null
```

Eine geschlossene Liste, anders als `device.type` (freier Text):

`exhaust` · `intake` · `circulation` · `heater` · `cooler` · `humidifier` ·
`dehumidifier` · `light` · `pump` · `co2` · `dehumidifier_passive`

Geschlossen sein **muss** sie, weil die Regelsynthese daraus ableitet, in welche Richtung
ein Gerät wirkt. Bei freiem Text hätte man „Abluft", „abluft" und „exhaust-main" als drei
Rollen, und die Anlage würde raten. Wer eine Rolle nicht vergeben hat, bekommt sie beim
Einschalten des AI-Modus als offenen Punkt gemeldet — nicht geraten.

Mehrere Geräte je Rolle sind erlaubt (zwei Umluftventilatoren). Eine Rolle je Gerät.

### 4.3 `grow` — der Modus selbst (neue Spalten)

```
grow.ai_mode_enabled        bool   default false
grow.phase_template_id      text | null   # woraus die Phasen entstanden sind
grow.ai_mode_config         jsonb  default {}
```

`autonomy_level` bleibt, was es ist, und wird **nicht** ersetzt. Der AI-Modus ist kein
sechstes Level, sondern die Frage *„woher kommen die Sollwerte"*. Beide zusammen:

| `ai_mode_enabled` | `autonomy_level` | Verhalten |
|---|---|---|
| aus | 0–5 | wie heute |
| **an** | 0–2 | Regeln werden erzeugt und **angezeigt**, aber nichts geschaltet — der Trockenlauf |
| **an** | 3 | jede synthetisierte Aktion braucht Freigabe |
| **an** | **4–5** | **das, was der Benutzer beschreibt**: die Anlage hält die Phase selbst |

Der Trockenlauf ist Absicht: man will sehen, was die Anlage *täte*, bevor man ihr die
Geräte gibt. Das ist auch der Weg, wie ein Benutzer Vertrauen aufbaut (§2,
„Progressive Autonomy").

### 4.4 `grow_phase` — Rampen und Herkunft (neue Spalten)

```
grow_phase.ramps        jsonb default {}
grow_phase.template_key text | null   # aus welcher Template-Phase sie entstand
```

Die Phasen bleiben **Kopien** im Grow, keine Verweise ins Template. Ein laufender Grow
darf sich nicht ändern, weil jemand ein Template bearbeitet oder eine neue Version
einspielt. Genau deshalb ist der Katalog versioniert und `template_key` nur Herkunft.

---

## 5. Konfiguration — wie ein Template aussieht

Ein Template ist YAML, im selben Stil wie die Grow-Profile (`grow/profiles.py`), damit
Import/Export/Teilen denselben Weg gehen.

```yaml
format_version: 1
kind: phase_template
key: photoperiod-soil-standard
version: 1
name: Photoperiodisch · Erde · Standard
description: >
  Basislinie ohne CO2-Anreicherung, LED, Topf in Erde. Konservativ ausgelegt:
  die Werte sind der Konsensbereich, nicht das Maximum.
medium: soil
cultivar_type: photoperiod
source: siehe docs/design/AI-MODUS-PHASEN.md §9

# Was in diesem Template als führend gilt, wenn Ziele sich widersprechen.
# Abluft senkt Feuchte UND Temperatur - irgendwer muss gewinnen.
priority:
  default: [humidity, temperature, vpd, co2]
  late_flowering: [humidity, temperature, vpd]   # Schimmel schlaegt Waerme

phases:
  - key: seedling
    name: Keimling
    ordinal: 1
    planned_days: 18
    light_schedule: { on: "06:00", off: "00:00", ramp_min: 15 }
    targets:
      temperature:       { min: 22, target: 24, max: 27 }
      temperature_night: { min: 20, target: 22, max: 24 }
      humidity:          { min: 60, target: 70, max: 80 }
      vpd:               { min: 0.4, target: 0.6, max: 0.8 }
      ppfd:              { min: 150, target: 220, max: 300 }
      co2:               { min: 400, target: 600, max: 900 }
      ec:                { min: 0.4, target: 0.6, max: 0.8 }
      ph:                { min: 6.0, target: 6.3, max: 6.5 }
    irrigation:
      per_event_ml: 100
      max_daily_ml: 300
      substrate_moisture: { min: 45, target: 55, max: 70 }
    notes: >
      Wenig Licht, viel Feuchte. Duenger fast nicht - der Keimling zehrt vom Samen.

  - key: late_flowering
    name: Späte Blüte
    ordinal: 6
    planned_days: 21
    light_schedule: { on: "08:00", off: "20:00", ramp_min: 15 }
    targets:
      temperature: { min: 20, target: 22, max: 25 }
      humidity:    { min: 38, target: 45, max: 52 }
      vpd:         { min: 1.2, target: 1.4, max: 1.6 }
    ramps:
      temperature: [{ day: 0, target: 25 }, { day: 21, target: 20 }]
      humidity:    [{ day: 0, target: 52 }, { day: 21, target: 45 }]
```

Und die Konfiguration am Grow (`grow.ai_mode_config`) — was der Benutzer je Anlage
einstellt, nicht je Rezept:

```yaml
leading_metric: vpd          # BESCHLOSSEN als Standard. Alternative: temperature+humidity
night_control: true          # nachts eigene Sollwerte fahren
phase_advance: confirm       # BESCHLOSSEN als Standard. Alternativen: automatic | manual
roles_required: [exhaust, circulation]   # ohne die geht der Modus nicht an
excluded_roles: [pump, co2]  # erster Wurf: nur Klima (siehe §6.4)
regeneration: on_phase_change   # wann Regeln neu erzeugt werden
```

**`leading_metric: vpd` ist beschlossen.** Temperatur und Feuchte sind bei fester VPD
nicht unabhängig — wer beide getrennt regelt, bekommt zwei Regler, die gegeneinander
arbeiten.

Was „VPD führt" für die Synthese konkret heisst, siehe §6.2.1: die VPD ist die
**Regelgrösse**, Temperatur und Feuchte sind **Stellmittel**, und ihre min/max aus dem
Template bleiben **Randbedingungen**, die der Regler nicht verlassen darf. Umstellbar auf
`temperature+humidity`, dann regeln zwei getrennte Kreise wie bisher.

---

## 6. Der Regelkreis

### 6.1 Was beim Einschalten passiert

`POST /api/v1/grows/{id}/ai-mode` mit `{"enabled": true, "template_key": "..."}`:

1. **Prüfen** — gibt es Phasen? Ist eine aktiv? Sind die Rollen in `roles_required`
   besetzt? Gibt es für jede geregelte Grösse einen Sensor, der aktuelle Werte liefert?
   Sind Sicherheitsgrenzen gesetzt (§35)? Fehlt etwas, geht der Modus **nicht** an und
   der Bericht sagt, was fehlt — wie `ApplyReport` bei den Profilen.
2. **Regeln synthetisieren** aus aktiver Phase + Rollen + Geräteeigenschaften.
3. **Alte synthetisierte Regeln ersetzen**, von Hand angelegte bleiben unangetastet.
4. **Timeline-Event** `ai_mode_enabled` mit dem erzeugten Regelsatz im Payload (§16, §56).

### 6.2 Regelsynthese — die Kernfunktion

```python
def synthesize(phase: GrowPhase, day: int, devices: Sequence[Device],
               config: AiModeConfig) -> list[Rule]:
    """(Phase, Phasentag, Geräte, Konfiguration) -> Regelsatz. Rein, ohne DB."""
```

Für jede Zielgrösse und jede passende Rolle entsteht eine Regel. Die Bauart hängt am
`ControlMode` des Geräts, den es schon gibt:

| `ControlMode` | Regelart | Beispiel |
|---|---|---|
| `ON_OFF` | **Hysterese** (Pflicht, §19) | Entfeuchter EIN über `max`, AUS unter `target` |
| `PERCENT` / `PWM` | **PID** auf `target` | Abluft, Sollwert = interpolierter Zieltemperatur |
| `COMMAND` | Zeitplan | Licht aus `light_schedule` |

Die Hysterese fällt aus dem Zielband ab: `on_above = max`, `off_below = target`. Der
Abstand ist damit automatisch `max - target` — bei allen Templates in §3 grösser als
`MIN_HYSTERESIS_GAP = 1.0`, ausser bei pH. **pH und EC werden nicht geregelt**, sondern
nur überwacht (siehe §6.4).

Bei Rollen, die sich widersprechen, entscheidet `priority` aus dem Template über
`Rule.priority` — die Konfliktauflösung in `RuleEngine._resolve_conflicts` gibt es schon.

Beispiel, späte Blüte, Tag 14, Zieltemperatur interpoliert 22,3 °C:

```
[AI] Abluft — PID auf temperature=22.3 °C, Ausgang 20–90 %, Priorität normal
[AI] Entfeuchter — EIN wenn humidity > 52 %, AUS wenn < 45 %, Priorität hoch
[AI] Umluft — dauerhaft 40 %, Priorität niedrig
[AI] Heizung — EIN wenn temperature < 19 °C (Nacht), AUS wenn > 21 °C
[AI] Licht — 08:00–20:00, Rampe 15 min
```

Diese fünf Zeilen sind das, was der Benutzer sieht. Das ist die Antwort auf „was macht
der AI-Modus gerade".

### 6.2.1 Wie „VPD führt" konkret funktioniert

Ein einzelner PID auf die VPD, dessen Ausgang auf Heizung, Abluft, Be- und Entfeuchter
gleichzeitig geht, wäre ein Regler mit vier Stellmitteln und keiner Konfliktauflösung.
Stattdessen eine **Kaskade** — zwei Kreise, beide mit vorhandenen Bausteinen:

**Äusserer Kreis — aus VPD wird ein Feuchte-Sollband.**

Die Temperatur ist in einer Phase ohnehin eng gebunden (Licht, Wurzelzone, Trägheit) und
ist das teure, langsame Stellmittel. Die Feuchte ist das schnelle und billige. Also wird
die Temperatur auf ihr Phasen-`target` geregelt, und aus dem VPD-Zielband bei der
**tatsächlichen** Blatttemperatur das dazu passende rF-Band zurückgerechnet:

```
rF_soll = 100 · (1 − VPD_soll / SVP(T_blatt))
```

`SVP` ist die Sättigungsdampfdruckkurve; die Formel steckt bereits in `sensors/metrics.py`,
wo die VPD als abgeleitete Kennzahl berechnet wird — sie wird nur umgestellt, nicht neu
erfunden.

**Blatttemperatur:** Gibt es einen `leaf_temperature`-Sensor (der Beispiel-Grow in
`core/seed.py` hat einen), wird er genommen. Sonst Lufttemperatur minus Offset, Standard
**2 K**, konfigurierbar. Der Offset wird **gemeldet, wenn er geschätzt ist** — eine VPD
aus einer geratenen Blatttemperatur ist eine Schätzung, und sie soll nicht aussehen wie
eine Messung.

**Innerer Kreis — Randbedingung schlägt Sollwert.**

Das errechnete rF-Band wird mit dem rF-Band des Templates **geschnitten**:

```
rF_effektiv = [max(rF_soll_min, rF_template_min), min(rF_soll_max, rF_template_max)]
```

Warum der Schnitt und nicht einfach der VPD-Wert: das rF-Band des Templates ist keine
Bequemlichkeit, sondern eine Grenze aus anderen Gründen — 70 % in der späten Blüte ist
ein Schimmelrisiko, auch wenn die VPD bei der gerade herrschenden Temperatur rechnerisch
passt. **Die Randbedingung gewinnt.**

**Ist der Schnitt leer, wird nicht geraten.** Dann sind VPD-Ziel und rF-Ziel bei dieser
Temperatur unvereinbar — meist, weil die Temperatur weit vom Ziel weg ist. Der Modus
regelt dann auf das rF-Band des Templates, meldet den Konflikt als Alert und schreibt
ihn in die Begründung. Ein Regler, der sich in so einem Fall selbst einen Zwischenwert
ausdenkt, produziert eine Zahl, die niemand erklären kann.

Der Regelsatz aus §6.2 sieht damit in der späten Blüte, Tag 14, bei 22,3 °C so aus:

```
[AI] Abluft      — PID auf temperature = 22,3 °C, Ausgang 20–90 %
[AI] Entfeuchter — EIN wenn humidity > 51 %, AUS wenn < 44 %
                   (aus VPD 1,4 kPa bei T_blatt 20,3 °C → rF 41–52 %,
                    geschnitten mit Template 38–52 %)
[AI] Umluft      — dauerhaft 40 %
[AI] Heizung     — EIN wenn temperature < 19 °C (Nacht), AUS wenn > 21 °C
[AI] Licht       — 08:00–20:00, Rampe 15 min
```

Die Klammer ist der Punkt: **jede Schwelle ist bis zu ihrer Herkunft rückverfolgbar.**

### 6.3 Phasenfortschritt

Der Scheduler prüft je Zyklus: `phase_day >= planned_days`?

* `phase_advance: confirm` (Standard) — es entsteht eine `Recommendation`
  („Tag 21 der Blüte erreicht — auf Späte Blüte wechseln?"). Der Mensch entscheidet.
* `automatic` — Wechsel wird ausgeführt, mit Timeline-Event.
* `manual` — nichts; der Benutzer wechselt selbst.

**`confirm` ist der Standard, und das ist eine fachliche Entscheidung, keine
Bequemlichkeit.** Eine Pflanze ist kein Kalender: der Wechsel in die Blüte hängt an ihrer
Grösse, das Ende der Blüte an den Trichomen. Ein Kalendertag ist ein Vorschlag, kein
Befund. Bei `automatic` steht das in der Bestätigung.

Bei jedem Wechsel: Regeln neu synthetisieren, Event `grow_phase_changed` (gibt es schon),
PID-Zustände zurücksetzen (sonst trägt der Integralanteil den alten Sollwert mit).

### 6.4 Was der AI-Modus **nicht** anfasst — und warum

Diese Liste ist der wichtigste Teil des Entwurfs.

* **Die Pumpe / Bewässerung.** **Beschlossen: erster Wurf ist nur Klima, Bewässerung
  bleibt von Hand** und wird später nachgezogen (WP-087). Das ist ohnehin die einzig
  vertretbare Reihenfolge, denn **WP-079 ist offen**: die Höchstlaufzeit *blockiert nur
  den nächsten Wunsch* und schaltet eine laufende Pumpe **nicht ab**; `duration_s` wird
  nirgends ausgewertet. Eine autonome Bewässerung auf dieser Grundlage hiesse, dass eine
  klemmende Regel den Topf überlaufen lässt und das Sicherheitsnetz zusieht. WP-087 hängt
  deshalb an WP-079. Bis dahin sagt der Modus beim Einschalten, dass Bewässerung von Hand
  läuft — er verschweigt die Lücke nicht.
* **pH und EC.** Sie stehen in den Templates als **Zielbereiche zur Überwachung** — der
  Alert greift, wenn sie rausdriften. Geregelt werden sie nicht: dafür bräuchte es
  Dosierpumpen als Rolle, ein Rührwerk, eine Verweilzeit und eine Sicherheitsbetrachtung
  („was, wenn der pH-Sensor eingetrocknet ist"), die eigene Pakete sind. Ein Zielbereich,
  der nur beobachtet wird, ist ehrlich; einer, der halb geregelt wird, ist gefährlich.
* **Sicherheitsgrenzen.** Ein Template darf `safety_limits` **nur enger** setzen, nie
  weiter. Das ist eine harte Prüfung beim Anwenden, kein Hinweis. Sonst wäre ein
  importiertes Template ein Weg, §35 auszuhebeln — und importierbar sollen sie sein.
* **CO₂-Anreicherung.** **Beschlossen: nicht im ersten Wurf.** Die CO₂-Zielbereiche
  stehen in den Templates und werden **überwacht**, aber nicht dosiert. Wenn später doch:
  nur bei besetzter Rolle `co2` **und** vorhandenem CO₂-Sensor — ohne Messung dosieren ist
  bei CO₂ eine Personengefahr, kein Ertragsthema.

**Die Rollen im ersten Wurf sind damit:** `exhaust`, `intake`, `circulation`, `heater`,
`cooler`, `humidifier`, `dehumidifier`, `light`. Die Liste in §4.2 wird trotzdem
vollständig angelegt — eine geschlossene Enum später zu erweitern kostet eine Migration,
und `pump` und `co2` sind als Rolle schon jetzt richtig, auch wenn der Modus sie nicht
anfasst.

### 6.5 Ausfall

Fällt der führende Sensor aus (`sensor_stale_timeout_s`, §36), greift der bestehende
Notlauf im Gateway. Zusätzlich: der AI-Modus **schaltet sich nicht ab**, sondern meldet
und fährt die betroffene Grösse auf den letzten bekannten sicheren Ausgang. Ein Modus,
der sich bei einem Sensorfehler stillschweigend beendet, hinterlässt eine Anlage ohne
Regelung und ohne Meldung — schlechter als beides.

---

## 7. Wo die AI tatsächlich sitzt

Nicht im Regelkreis. Sie sitzt an drei Stellen darum herum, und alle drei gibt es schon
als Baustein:

1. **Zielwertkorrektur** — `ai/digital_twin.py` weiss, wie *diese* Box reagiert. Nach
   genügend Zyklen kann sie vorschlagen: „In dieser Box liegt die Nachtfeuchte in der
   Blüte dauerhaft am oberen Rand; Zielband um 3 % absenken?" Das ist eine
   `Recommendation` (§55) — der Mensch entscheidet, und ab Level 4 der Autopilot. **Das
   Template wird dabei nie überschrieben**, nur die Phase dieses Grows.
2. **Erklärung** — `ai/assistant.py` beantwortet „warum lief die Abluft heute Nacht
   80 %?" aus Audit-Log und Wirkungsmessung (§51). Der Regelsatz macht diese Frage
   überhaupt beantwortbar.
3. **Vorhersage** — `ai/forecast.py` sieht den Feuchteanstieg nach Lights-Off kommen und
   erhöht die Abluft *vorher*. Genau das Level-2-Beispiel aus §3. Als Vorsteuerung auf
   den synthetisierten Regelsatz, nicht daneben.

---

## 8. Arbeitspakete

| WP | Titel | Dep | Inhalt |
|---|---|---|---|
| **WP-082** | Phasen-Template-Bibliothek | 078 | `phase_template`-Tabelle + Migration, YAML-Format, Import/Export, Seed der zwei Templates aus §3 (`photoperiod-soil-standard`, `autoflower-standard`), API `GET/POST /phase-templates`, Anwenden auf einen Grow, ADR „eigene Tabelle statt GrowProfile" |
| **WP-083** | Geräterollen | 082 | `device.role` + Migration, geschlossene Rollenliste (vollständig, §6.4), Zuordnung in der Oberfläche, Prüfbericht „welche Rolle fehlt" |
| **WP-084** | Regelsynthese Klima | 083 | `automation/synthesis.py` — reine Funktion `(Phase, Tag, Geräte, Config) → list[Rule]`, VPD-Kaskade aus §6.2.1, Rampen-Interpolation, Kennzeichnung synthetisierter `Automation`-Zeilen, Tabellentests |
| **WP-085** | AI-Modus als Betriebsart | 084 | `grow.ai_mode_*` + Migration, Ein-/Ausschalten mit Prüfbericht, Trockenlauf auf Level 0–2, Phasenfortschritt (`confirm`), Regenerierung beim Phasenwechsel, Timeline/Audit, Ansicht „was tut der Modus gerade", Simulation Driver (§49) |
| **WP-086** | Adaptive Zielwerte | 085 | Digital Twin schlägt Bandkorrekturen als `Recommendation` vor — nachgelagert |
| **WP-087** | Bewässerung im AI-Modus | 085, **079** | Rolle `pump` im Regelsatz, Substratfeuchte als Zielgrösse, Giessereignisse in die Timeline. **Erst nach WP-079** (§6.4) |

**WP-079 ist damit entkoppelt.** Es bleibt ein eigenständiger Sicherheitsbefund und muss
gemacht werden — aber weil der erste Wurf die Pumpe nicht anfasst, blockiert es
WP-082 bis WP-085 nicht mehr. Es ist Voraussetzung nur für WP-087.

Jedes Paket folgt dem Feature-Prozess aus CLAUDE.md §3a. Der erste sichtbare Nutzen
entsteht nach **WP-085**; WP-082 allein bringt schon den Katalog beim Anlegen eines Grows.

---

## 9. Quellen

Umgebungswerte und Phasen:

- [VPD-basierte Umgebungsparameter je Stadium (LED und HPS, Tag/Nacht getrennt)](https://www.rvlsmo.com/blogs/news/environmental-parameter-suggestions)
- [VPD-Tabelle und Rechner je Wachstumsphase](https://www.norddampf.com/en/vaporizer-blog/vpd-rechner-und-tabelle/)
- [VPD-Grundlagen und Zielbereiche je Phase (Atami)](https://atami.com/usa/blog/cultivation/what-is-vpd-perfect-your-cannabis-growing-with-ideal-humidity-and-temperature-settings)
- [Optimale VPD-Werte für Keimling, Wachstum, Blüte](https://marijuanapackaging.com/blogs/resources/optimal-vpd-levels-for-different-plant-growth-stages-seedlings-vegetative-and-flowering)
- [Temperatur- und Feuchtetabelle für den Growraum](https://trimleaf.com/blogs/articles/grow-room-temp-and-humidity-chart-for-perfect-climate-control)

Licht:

- [PPFD-Ziele für Keimling, Wachstum, Blüte](https://www.thriveagritech.com/blog-posts/cannabis-ppfd-guide-seedling-veg-flower-targets)
- [DLI und PPFD je Wachstumsphase](https://loyaltothesoil.neocities.org/cannabis-light-requirements)
- [Ertrag, Potenz und Blattphotosynthese bei steigender Lichtstärke (peer-reviewed)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC8144505/)
- [Hohe Lichtintensität und Cannabinoid-Biosynthese (peer-reviewed)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12583074/)

CO₂:

- [CO₂ in den Phasen des Lebenszyklus](https://mgmagazine.com/products-innovation/flower-cultivation/harnessing-co2-for-potency-and-yield/)
- [CO₂ für die Cannabiskultur (Fluence)](https://fluence-led.com/resources/co2-for-cannabis-cultivation/)

pH und EC:

- [pH- und EC-Werte je Wachstumsphase](https://www.greengenius.com.au/blogs/news/ph-and-ec-levels-by-growth-stage-chart)
- [EC je Phase für Erde, Coco und Hydro](https://www.greenavengerseeds.com/dialing-ec-by-phase-seedling-veg-flower-flush-no-guesswork/)

Phasen, Dauer, Autoflower:

- [Lebenszyklus und Phasendauer](https://growithjane.com/cannabis-plant-life-cycle-stages/)
- [Morphologische Charakterisierung über den vollständigen Lebenszyklus (peer-reviewed)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC10610221/)
- [Blütenentwicklung, gesteuert über Photoperiode und Gibberellin (peer-reviewed)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC11560369/)
- [Autoflowering Cannabis — Wechsel nach Alter statt Lichtlänge](https://en.wikipedia.org/wiki/Autoflowering_cannabis)

Trocknung und Fermentation:

- [Die 60/60-Methode zum Trocknen](https://www.planacan.io/post/a-quick-guide-to-the-60-60-drying-method-for-cannabis)
- [Richtige rF beim Trocknen und Fermentieren](https://thehouseofhydro.com/blogs/fog-blog/cannabis-drying-curing-humidity)
- [Erhöhte rF senkt Cannabinoidgehalt und verzögert die Blüte (peer-reviewed)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12666426/)

**Zur Belastbarkeit:** Die peer-reviewten Arbeiten decken Licht, Feuchtewirkung und
Phasenmorphologie ab. Temperatur-, VPD- und EC-Bänder stammen aus übereinstimmender
Praxisliteratur — sie sind Konsensbereiche, keine Messergebnisse. Die Templates sind
deshalb **konservativ** ausgelegt (Mitte des Konsensbereichs, nicht Rand), tragen ihre
Herkunft in `source`, und **jeder Wert ist überschreibbar** (CLAUDE.md §6: nichts hart
im Code).

---

## 10. Beschlossener Rahmen

Vom Benutzer am 2026-09-01 entschieden:

| Frage | Entscheidung | Wirkt sich aus auf |
|---|---|---|
| Führende Grösse | **VPD** | §5 `leading_metric`, §6.2.1 Kaskade |
| Bewässerung | **erst mal von Hand**, später nachziehen | §6.4, WP-087 (dep 079) |
| Umfang erster Wurf | **nur Klima** — kein CO₂ dosieren | §6.4, Rollenliste, WP-084 |
| Templates zum Start | **`photoperiod-soil-standard` + `autoflower-standard`** | WP-082 |
| Phasenfortschritt | **`confirm`** | §6.3 |

**Was daraus offen bleibt und im jeweiligen Paket entschieden wird:**

* WP-082 — eigene Tabelle oder `ProfileKind.PHASES`? Als ADR festhalten (§4.1).
* WP-084 — Standard-Offset Luft→Blatt: 2 K angesetzt (§6.2.1). Beim Bau gegen die
  Simulation prüfen und bei Bedarf korrigieren.
* WP-085 — was geschieht mit von Hand angelegten Regeln, die derselben Rolle gelten wie
  eine synthetisierte? Vorschlag: stehen lassen, Konflikt melden, nicht überschreiben.
