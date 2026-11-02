# Telegram-Nachrichten

Die Telegram-Vorlage verwendet den Markennamen **AutoFlower**, verständliche
Schweregrade und klar getrennte Abschnitte. Beispiel mit illustrativen Werten:

> **🟠 Bitte prüfen · AutoFlower**
>
> **Außerhalb des Zielbereichs**
>
> 🌱 #001 Sommergrow<br>
> Phase: Blüte
>
> Luftfeuchtigkeit 68 außerhalb des Zielbereichs der Phase
>
> Messgröße / Quelle: **Luftfeuchtigkeit**<br>
> Messwert: **68 %**<br>
> Zielgrenze: 60 %<br>
> Abweichung: +8 Prozentpunkte<br>
> Besteht seit: 8 Min.
>
> **Was jetzt?**
>
> Prüfe den aktuellen Messwert und Verlauf in der App sowie den Zustand vor Ort.
>
> *Gemeldet am 04.09.2026 · 07:30:00 (CEST)*

Grow-Name, laufende Phase, Sensor-/Gerätename und Einheit stammen aus der Datenbank.
Fehlende Angaben werden weggelassen. Der Zeitstempel verwendet die Zeitzone der
Installation. Bei Sensorausfällen bezeichnet der Zahlenwert das Alter der Messung in
Sekunden, nicht einen Klimawert. Prozent-Abweichungen sind absolute Prozentpunkte.
Prüfhinweise sind fest an den Alarmtyp gebunden; es gibt dafür keinen KI-Aufruf.
Die Probe-Nachricht erklärt die erfolgreiche Verbindung, ohne Messwerte zu erfinden.

Technisch wird Telegram-HTML mit deaktivierter Link-Vorschau verwendet. Nutzereingaben
werden escaped und lange Felder begrenzt, ohne HTML-Tags oder Entities abzuschneiden.
Grundlage: [Telegram Bot API – sendMessage](https://core.telegram.org/bots/api#sendmessage).
Die strukturierte Webhook-Nutzlast und das E-Mail-Klartextformat bleiben kompatibel.

Prüfung: Transport-Mock für Telegram, bestehende SMTP- und Alert-/Notification-Tests,
zusätzliche Assertions zu HTML-Payload, Sonderzeichen, Textlänge, Zeitzone, Einheiten,
Sensoralter und durchgereichtem Grow-/Phasenkontext. Kein Testversand an einen echten
Telegram-Chat. Bereits versendete Nachrichten werden nicht verändert; neue Alarme und
manuell ausgelöste Probe-Nachrichten verwenden nach dem Update die neue Vorlage.
