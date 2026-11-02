# ADR-0032 — Lizenzmodell Free/Pro: eine Einstellungszeile, kein Schlüssel, kein Mandant

**Datum:** 2026-09-11 · **Status:** akzeptiert · **Spec:** — (neues Geschäftsfeld, kein
Spec-Bezug) · **WP:** 269 · **Entschieden vom Benutzer am 2026-09-11**

## Kontext

Der Benutzer will zahlende Kunden zwischen zwei Paketen unterscheiden können: **Free**
(Monitoring) und **Pro** (Automation, KI, Wärmebild). ADR-0025 hat bereits entschieden,
wie Kunden betrieben werden — **eine vollständige Instanz je Kunde**, kein gemeinsamer
Stack, kein `tenant_id`. Die naheliegende erste Überlegung war, eine Lizenzprüfung wie
bei klassischer Desktop-Software zu bauen: ein signierter Schlüssel, den der Kunde
einträgt, lokal geprüft, ohne Rückruf zum Hersteller.

**Diese Überlegung ging von der falschen Vertrauensgrenze aus.** Sie unterstellte, der
Kunde habe Root- oder Datenbankzugriff auf seine Instanz und könnte eine reine
Feature-Flag-Zeile selbst umschreiben — die Annahme hinter jedem klassischen
Self-Hosted-Lizenzmodell (der Kunde installiert die Software auf seiner eigenen
Maschine). **Das trifft hier nicht zu.** Wie schon bei `site-001` etabliert, betreibt
der Anbieter die Maschine; der Kunde sieht ausschliesslich das Web-Interface, nie eine
Shell, nie die Datenbank direkt. Die Instanz-pro-Kunde-Architektur aus ADR-0025 wurde
ausdrücklich aus Onboarding-Gründen gewählt, nicht weil der Kunde Kontrolle über seine
Maschine haben soll — im Gegenteil, er hat sie nicht.

Damit ist eine reine Datenbankzeile so sicher wie jede andere Servereinstellung dieser
Plattform: der Kunde kommt nicht heran, weil er nirgends heran kommt.

**Zweite Anforderung des Benutzers:** das Modell soll auch dann noch tragen, wenn die
Architektur später — laut ADR-0025 nur unter beiden dort genannten Bedingungen, nicht
auf Zuruf — zu echter Mandantenfähigkeit wechselt. Eine Instanz-weite Einstellung, die
schon heute wie ein Datensatz zu genau einem Kunden behandelt wird, wandert dann ohne
Konzeptwechsel in eine Tabelle mit vielen Zeilen — nur die Frage „wie viele Zeilen"
ändert sich, nicht „was steht in einer Zeile".

## Entscheidung

### 1. Kein Schlüssel, keine Signatur, kein Netzwerk-Rückruf

Die Lizenz ist eine Instanz-Einstellung, geschrieben vom Betreiber (dem Anbieter), nie
vom Kunden. Es gibt keinen kryptografischen Mechanismus, weil es keine Bedrohung gibt,
gegen die er schützen müsste — der Kunde hat keinen Weg, die Zeile zu erreichen, der
nicht auch jeden anderen Teil der Instanz erreichen würde. Ein Schlüssel oder ein
Rückruf zu einem zentralen Lizenzserver wären Komplexität ohne Gegenwert, und Letzteres
bräche mit **Local First** (ADR-0001): die Kernfunktion einer Instanz darf nicht davon
abhängen, dass ein fremder Server antwortet.

### 2. Ein eigener, vom übrigen Einstellungsmechanismus getrennter Speicherweg

`core/settings_store.py` (WP-118) speichert Laufzeit-Einstellungen bereits in der
Tabelle `app_setting` (Schlüssel/Wert, JSONB) — mit einer entscheidenden Eigenschaft:
`speichere()` verweigert jeden Schlüssel, der nicht in der abschliessenden Liste
`AENDERBAR` steht, mit `KeyError`. Diese Liste ist Code, kein Datenbankinhalt — „sie
lässt sich nicht durch einen Schreibzugriff erweitern", wie der Modulkopf selbst sagt.

Die Lizenzwerte nutzen **dieselbe Tabelle**, aber einen **eigenen Satz Schlüssel** in
einem eigenen Modul (`core/license.py`), der niemals in `AENDERBAR` auftaucht. Jede
API-Route, die Kunden erreichen können (auch mit Rolle `owner` — das ist die Rolle des
Kunden für seine **eigene** Instanz, nicht die des Anbieters), kann Lizenzwerte damit
strukturell nicht ändern, selbst wenn ein zukünftiger Bug `AENDERBAR` versehentlich
erweitert: die Lizenz liegt ausserhalb dieses gesamten Mechanismus, nicht nur ausserhalb
der heutigen Liste.

Geschrieben wird ausschliesslich über ein Kommandozeilenwerkzeug
(`scripts/license_set.py`, Muster wie `scripts/backup_cli.py`), aufgerufen vom Anbieter
mit Zugriff auf `docker compose exec` — demselben Zugriff, den ADR-0025 bereits als
alleinige Kontrolle über die Instanz voraussetzt.

### 3. Zahlen sind Konfiguration, keine Tier-Fallunterscheidung im Code

`max_grows`, `max_nodes`, `max_sensors_per_node` sind **Werte**, die zu jeder Instanz
gehören, nicht Ergebnisse eines `if tier == "pro"` an jeder Prüfstelle. Der `tier`
selbst bleibt nur für die drei reinen Freischaltungen (`automations_enabled`,
`ai_mode_enabled`, `thermal_enabled`) massgeblich — auch die liegen als eigene Werte in
derselben Zeile, nicht als Herleitung aus `tier`. Ein künftiges drittes Paket oder ein
Sondervertrag mit einem einzelnen Kunden („5 Nodes für dieses eine Zelt") ändert dann
eine Zahl, keine Verzweigung. Dieselbe Haltung wie überall sonst in `CLAUDE.md`:
„Zielwerte, Grenzen, Profile: niemals hardcoden, immer Konfiguration."

### 4. Fehlt die Zeile, gilt Free — nie ein Absturz, nie versehentlich Pro

Eine frische Instanz ohne gesetzte Lizenz verhält sich wie Free (siehe Vorgabewerte
unten). Eine fehlende oder unlesbare Einstellung darf niemals dazu führen, dass mehr
freigeschaltet ist als bezahlt — und ebenso wenig darf sie eine laufende Instanz aus
der Kernfunktion aussperren. Das ist dieselbe Vorsicht wie bei jeder anderen
Konfiguration dieser Plattform (Spec §2: nichts wird erfunden, aber auch nichts bricht
grundlos).

### 5. Kein `tenant_id`, kein Wort „Mandant" im Code

ADR-0025, Entscheidung 2, gilt unverändert: **eine Instanz je Kunde**, keine
Mandantengrenze im Code. Dieses ADR fügt keine Ausnahme hinzu — die Lizenzzeile ist eine
gewöhnliche Instanz-Einstellung wie jede andere in `app_setting`, keine
mandantenfähige Tabelle. Wechselt die Plattform jemals zu echter Mandantenfähigkeit
(eigenes künftiges ADR, an die in ADR-0025 genannten Bedingungen gebunden), bekommt
diese eine Zeile dort einen Fremdschlüssel zu einer Mandanten-Tabelle — eine additive
Erweiterung, keine Neukonstruktion.

## Die Pakete (Stand 2026-09-11, Benutzerentscheidung)

| | **Free** | **Pro** |
|---|---|---|
| Grows | 1 | unbegrenzt |
| Nodes | bis 3 | unbegrenzt |
| Sensoren je Node | bis 3 | unbegrenzt |
| Dashboard, Zeitreihen, Zeitraffer (ESP32-Cam) | ✓ | ✓ |
| Alerts (Telegram, E-Mail) | ✓ | ✓ |
| Backup | ✓ | ✓ |
| Automationen (Regel-Editor, WP-264, Aktor-Schaltung) | – | ✓ |
| AI-Modus (autonome Regelsynthese, Empfehlungen) | – | ✓ |
| Wärmebild (MLX90640, WP-252/253) | – | ✓ |

Raspberry-Pi-Kamera ist unabhängig von diesem ADR — eine Frage, was unterstützt wird,
keine Lizenzfrage (Stand heute: nicht unterstützt, WP-189 offen).

## Konsequenzen

- Neues Modul `core/license.py`, neue, von `AENDERBAR` getrennte Schlüssel in
  `app_setting`, ein Kommandozeilenwerkzeug für den Anbieter, ein `GET /license` für die
  Oberfläche (Kunde sieht seinen Stand, kann ihn nicht ändern).
- Prüfpunkte an vier bestehenden Stellen: `POST /grows`, Node-Registrierung,
  `POST /sensors`, `POST /automations`, AI-Modus-Einschalten, `POST /thermal-sensors`.
- Keine Migration einer bestehenden Tabelle, keine Änderung an ADR-0025.
