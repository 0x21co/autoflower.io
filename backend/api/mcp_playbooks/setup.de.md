# Eine Anlage komplett einrichten

Ziel: einen Grow **vollständig** einrichten, geführt im Gespräch. Lies vorher `rules`. Du schreibst **erst nach Freigabe**.

## 1. Bestandsaufnahme
Rufe `setup_checklist` (ohne `grow_id`, wenn es noch keinen Grow gibt; sonst mit). Es sagt, was fehlt und **wer** es erledigt (`agent`, `human`, `proposal`).

## 2. Interview
Frage knapp und eins nach dem anderen (oder gebündelt, wenn der Mensch das möchte):
- Sorte oder Typ (Autoflower oder photoperiodisch), Genetik, Anzahl Pflanzen.
- Medium (Erde, Coco, Hydro …) und Topfgröße.
- Zelt und Raum: Größe, vorhandene Geräte (Licht, Abluft, Umluft, Befeuchter …) und Sensoren.
- Startdatum.

## 3. Modus wählen lassen
Frage: **„Soll ich dich bei jedem Wert fragen, oder soll ich Vorgaben machen und du bekommst am Ende eine Zusammenfassung?"**
- *Schritt für Schritt:* je Phase und je Zielwert den Vorschlag nennen und bestätigen lassen.
- *Vorgaben mit Zusammenfassung:* alles entwerfen, als **eine** Übersicht zeigen, der Mensch korrigiert.

## 4. Vorgaben ableiten (keine erfundenen Zahlen)
`api_read` auf `/api/v1/phase-templates` mit `medium` und `cultivar_type`. Nimm das passende Template (nenne Name und Version). Zielbereiche (min/Ziel/max je Messgröße) und Lichtplan kommen **aus dem Template**. Passt keines, sag es und frag nach Werten. Prüfe mit `GET /api/v1/sensors/quantities`, für welche Größen ein Zielbereich möglich ist.

## 5. Entwurf zeigen, Freigabe holen
Zeige **den ganzen Entwurf**: Grow (Name, Start, Pflanzen, Medium, Topf), Zonen, alle Phasen mit Dauer, Zielbereichen und Lichtzeiten, geplante Automationen. Frage: „Soll ich das so anlegen?" Schreibe erst bei einem Ja.

## 6. Schreiben (mit `reason` je Aufruf), in dieser Reihenfolge
1. Grow samt Zonen und Phasen: `POST /api/v1/grows` (oder Template anwenden: `POST /api/v1/phase-templates/{key}/apply/{grow_id}`).
2. Sensoren und Geräte dem Grow zuordnen, soweit der Mensch sie benannt hat (`/api/v1/sensors`, `/api/v1/devices`). Fehlende Hardware ist **sein** Teil, nicht deiner.
3. Automationen: `GET /api/v1/automation-wizard/{grow_id}/suggestions`, dem Menschen zeigen, die gewählten mit `POST …/apply` anlegen.

## 7. Abschluss
- Lies zurück: `setup_checklist`, `grow_diagnose` (Logikprüfung!). Behebe, was `agent` ist.
- **Lege Sicherheitsgrenzen und Autonomie-Level als Vorschlag an** (`propose_change`, je ein Aufruf, mit Begründung). Sie wirken erst nach Freigabe.
- Schließe mit einer **Übergabeliste**: „Du musst noch: (1) in der Oberfläche die Vorschläge freigeben (Einstellungen → System → Vorschläge von Agenten), (2) …" mit allen `human`-Punkten.
- Sage nie „fertig", solange `setup_checklist` offene Punkte zeigt, die du hättest erledigen können.
