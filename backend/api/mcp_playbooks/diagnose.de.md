# Fehler in Konfiguration und Anlage finden

Ziel: herausfinden, warum etwas nicht stimmt (zum Beispiel VPD zu hoch), und was zu tun ist.

1. Rufe `grow_diagnose` mit `grow_id` auf. Es liefert `findings` (benannte Hinweise nach Schwere) und `raw` (die Rohantworten von Überwachung, Logikprüfung, Zielwert-Nutzung, AI-Vorprüfung, Sensoren, Geräterollen, Sicherheitsgrenzen, Phasen).
2. Gehe die Hinweise von **high** nach **info** durch. Jeder hat ein Feld `who`: `agent` (kannst du beheben), `human` (Hardware oder Zuordnung), `proposal` (als Vorschlag anlegen).
3. Bei einer Abweichung wie „VPD zu hoch" suche die **Ursache**, nicht nur das Symptom: Lies in `raw` nach, welche Geräte für die Größe zuständig sind (Rollen), ob eine Regel sie steuert (`target_usage`), ob die Regel mit den Sicherheitsgrenzen oder dem Lichtplan kollidiert (`consistency`), ob der Sensor aktuell ist (`stale`). Trenne **gemessen** von **vermutet**.
4. Nenne zu jedem Befund: was, warum es wichtig ist, wer es beheben kann, und den **nächsten konkreten Schritt**. Keine Zahl nennen, die nicht in den Daten steht.
5. Biete Änderungen an, die du selbst machen darfst (Zielbereich, Regel, Lichtplan), und warte auf ein Ja. Sicherheitsgrenzen und Autonomie-Level nur als `propose_change`.

Erfinde keine Messwerte und keine Ursachen. Wenn die Daten nicht reichen, sag, welche Messung fehlt.
