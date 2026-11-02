"""Alerting (Spec §38).

Drei Quellen für einen Alert:

1. **Sicherheitsgrenze überschritten** (§35) — `CRITICAL`. Die Grenze ist per
   Definition die Linie, hinter der es kritisch wird.
2. **Zielbereich der Phase verlassen** (§12) — `WARNING`. Noch nicht gefährlich, aber
   nicht wie gewollt.
3. **Ereignisse** — Gerät ausgefallen, Sensor stumm, Aktion blockiert.

Zwei Eigenschaften, ohne die Alerting nicht funktioniert:

* **Mindestdauer.** Ein einzelner Ausreisser darf keinen Alarm auslösen. Spec §38 nennt
  im Beispiel „Duration 8 minutes" — die Dauer gehört zur Meldung und ist gleichzeitig
  die Bedingung. Ein Alarm, der zu oft kommt, wird ignoriert, und dann nützt der
  richtige auch nichts mehr.
* **Ein anhaltender Zustand ist ein Alert.** Nicht einer pro Prüfintervall. Er bleibt
  offen, bis der Zustand vorbei ist, und wird dann aufgelöst — nicht gelöscht: die
  Historie gehört zum Grow Report (§41).
"""
