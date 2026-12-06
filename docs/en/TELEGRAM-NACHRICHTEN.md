# Telegram messages

The Telegram template uses the brand name **AutoFlower**, plain-language severity
levels and clearly separated sections. Example with illustrative values (the message text
itself is sent in the installation's language, here German):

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

Grow name, current phase, sensor/device name and unit come from the database.
Missing details are left out. The timestamp uses the installation's time zone. For
sensor failures the number denotes the age of the measurement in seconds, not a climate
value. Percentage deviations are absolute percentage points. Check hints are bound
firmly to the alarm type; no AI call is involved. The test message explains the
successful connection without inventing measured values.

Technically, Telegram HTML is used with link preview disabled. User input is escaped
and long fields are truncated without cutting HTML tags or entities.
Basis: [Telegram Bot API – sendMessage](https://core.telegram.org/bots/api#sendmessage).
The structured webhook payload and the plain-text e-mail format remain compatible.

Verification: transport mock for Telegram, existing SMTP and alert/notification tests,
additional assertions on HTML payload, special characters, text length, time zone, units,
sensor age and the grow/phase context passed through. No test message to a real
Telegram chat. Messages already sent are not changed; new alarms and manually
triggered test messages use the new template after the update.
