"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useSyncExternalStore,
} from "react";

/**
 * Zwei Sprachen, ein Wörterbuch (WP-135a, Spec §23).
 *
 * **Kein Framework.** `next-intl` und Verwandte lösen Probleme, die diese Anwendung nicht
 * hat — eine Route je Sprache, serverseitige Verhandlung, Pluralregeln in zwanzig
 * Sprachen. Was sie mitbringen, ist eine Abhängigkeit, die bei jedem Next-Sprung
 * mitwandern muss. Für zwei Sprachen sind es fünfzig Zeilen.
 *
 * **Der deutsche Text ist der Schlüssel**, nicht ein Kürzel: `t("Überwachung")` statt
 * `t("nav.monitoring")`. Zwei Gründe, und der zweite wiegt schwerer:
 *
 * 1. Eine fehlende Übersetzung zeigt den deutschen Satz — nicht `nav.monitoring`. Der
 *    schlimmste Fall ist damit "eine Stelle noch auf Deutsch" und nicht "eine Stelle
 *    zeigt einen Bezeichner".
 * 2. Wer den Code liest, liest den Text. Ein Schlüsselname zwingt bei jeder Zeile zu
 *    einem Nachschlagen im Kopf, und genau das führt dazu, dass niemand mehr merkt, wenn
 *    an einer Stelle Unsinn steht.
 *
 * Der Preis: eine Änderung am deutschen Text bricht seine Übersetzung. Das ist bewusst so
 * — sie fällt dann sofort auf, statt still zu verschwinden.
 *
 * **Die Sprache steht im `localStorage`, nicht im Pfad.** Kein `/de/`, kein `/en/`: das
 * wäre eine Verdopplung aller Adressen für eine Oberfläche, die niemand verlinkt.
 */
export type Sprache = "de" | "en";

const SPEICHER = "motherplant.sprache";

/**
 * Deutsch → Englisch.
 *
 * Was hier fehlt, bleibt deutsch. Das ist der Rückfall, und er ist beabsichtigt: eine
 * halbe Übersetzung ist unschön, ein leeres Etikett ist kaputt.
 */
const EN: Record<string, string> = {
  "Filter zurücksetzen": "Reset filters",
  "Weitere laden": "Load more",
  "Ereignis eintragen": "Log event",
  Befehlspalette: "Command palette",
  "Seite oder Einstellung suchen …": "Search pages or settings …",
  Suchen: "Search",
  "Suchen …": "Search …",
  "Keine Treffer.": "No results.",
  Hauptmenü: "Main menu",
  "Dein Grow": "Your grow",
  Hardware: "Hardware",
  Sicherheit: "Safety",
  Automation: "Automation",
  System: "System",
  "Medium offen": "Medium unspecified",
  "Sortenart offen": "Cultivar type unspecified",
  Tage: "days",
  Grundlagen: "Basics",
  Zielwerte: "Targets",
  "Ungespeicherte Änderungen": "Unsaved changes",
  "Keine Änderungen": "No changes",
  "Neue Phase": "New stage",
  "Eigenschaften der Phase": "Stage properties",
  Zielwert: "Target",
  "Aktuelle Phase": "Current stage",
  Phasenvorlagen: "Growth stage templates",
  "Phasen, Zielwerte und Lichtpläne als wiederverwendbare Vorlage.":
    "Reusable growth stages, targets, and light schedules.",
  "Zum Grow": "Back to grow",
  "Keine Vorlagen vorhanden.": "No templates available.",
  "Vorlage auswählen": "Choose template",
  "Änderungen werden als eigene Kopie gespeichert. Laufende Grows bleiben unverändert.":
    "Changes are saved as your own copy. Active grows remain unchanged.",
  "Mitgelieferte Vorlage": "Built-in template",
  "Eigene Vorlage": "Custom template",
  Sortenart: "Cultivar type",
  Quelle: "Source",
  "Phasen der Vorlage": "template stages",
  "Phase hinzufügen": "Add stage",
  "Phase entfernen": "Remove stage",
  Schlüssel: "Key",
  Reihenfolge: "Order",
  "Jeder Zielbereich enthält Minimum, Zielwert und Maximum. Nachtwerte gelten nur, wenn sie ausdrücklich gesetzt sind.":
    "Each target range has a minimum, target, and maximum. Night targets apply only when explicitly set.",
  "Zielwert entfernen": "Remove target",
  "Rampen ändern nur den Zielwert innerhalb einer Phase. Die Bandgrenzen bleiben fest.":
    "Ramps change only the target within a stage. Range limits stay fixed.",
  "Stützstelle hinzufügen": "Add point",
  "Rampe hinzufügen": "Add ramp",
  "Licht an": "Lights on",
  "Licht aus": "Lights off",
  "Rampe in Minuten": "Ramp in minutes",
  "Prioritäten und Sicherheitsgrenzen": "Priorities and safety limits",
  "Bei widersprüchlichen Zielwerten entscheidet die Reihenfolge. Sicherheitsgrenzen dürfen bestehende Grenzen nur verschärfen.":
    "Order resolves conflicting targets. Safety limits may only tighten existing limits.",
  "Neue Version speichern": "Save new version",
  Abweichung: "Changed",
  "Abweichung vom gespeicherten Wert": "Changed from saved value",
  "Zielbereiche & Licht": "Targets and light",
  Feuchteführung: "Humidity control",
  Vorlagen: "Templates",
  "Grow-Daten": "Grow details",
  "Grow-Aufgaben": "Grow tasks",
  "Jüngste Ereignisse": "Recent events",
  "Phasenvorlagen vollständig bearbeiten": "Edit growth stage templates",
  "Ausgewählte Vorlage bearbeiten": "Edit selected template",
  Verbunden: "Connected",
  "Nicht verbunden": "Disconnected",
  "Ausgewählter Messwert": "Selected reading",
  "Medium filtern": "Filter by medium",
  "Sortenart filtern": "Filter by cultivar type",
  "Keine passende Vorlage gefunden.": "No matching template found.",
  "Zielbereich bearbeiten": "Edit target range",
  "Sensoren zuordnen": "Assign sensors",
  "Alle Klimakurven ansehen": "View all climate charts",
  "Der Klimaüberblick bewertet einen anderen Sensor derselben Messgröße. Der Verlauf unten gehört zum ausgewählten Messort.":
    "The climate overview assesses another sensor of this measurement. The chart below belongs to the selected location.",
  "Der verlinkte Sensor gehört nicht zu diesem Grow oder misst eine andere Größe.":
    "The linked sensor does not belong to this grow or measures another quantity.",
  Messort: "Measurement location",
  "Ganzer Grow": "Entire grow",
  "Kein Gerät": "No device",
  "Leer lassen für jetzt.": "Leave blank for now.",
  "Optional — wo ist es passiert?": "Optional — where did it happen?",
  "Optional — falls ein Gerät betroffen ist.": "Optional — if a device is involved.",
  "Messort entfernen": "Remove location",
  "Messort jetzt entfernen": "Remove location now",
  "Messort hinzufügen": "Add location",
  "Noch kein Messort angelegt.": "No location added yet.",
  "Sensoren und": "Sensors and",
  "Geräte verlieren ihre Ortszuordnung.": "devices will lose their location assignment.",
  "Technische Kennung": "Technical key",
  Ort: "Location",
  "Wähle, wo gemessen wird. Die technische Kennung wird automatisch gesetzt.":
    "Choose where readings are taken. The technical key is set automatically.",
  "Frei wählbar — so erscheint der Messort in der Anzeige.":
    "Optional — how this location appears.",
  "Messort anlegen": "Add location",
  "Alle vorgeschlagenen Messorte sind bereits angelegt.":
    "All suggested locations have been added.",
  "Ein Messort beschreibt, wo ein Sensor misst — etwa im Pflanzenbestand oder im Raum. So lassen sich gleiche Messgrößen an verschiedenen Orten unterscheiden. Bei nur einem Sensor brauchst du keine zusätzlichen Messorte.":
    "A measurement location says where a sensor reads, such as the canopy or room. This distinguishes readings of the same type at different places. With one sensor, you do not need extra locations.",
  "Änderung vor dem Anwenden prüfen": "Review before applying",
  "vorhandene Phasen werden ersetzt durch": "existing stages will be replaced by",
  "Die neue Phase startet nicht automatisch. Änderungen an der Vorlage wirken später nicht auf diesen Grow.":
    "The new stage will not start automatically. Later template changes will not affect this grow.",
  "Ersetzen und anwenden": "Replace and apply",
  "Änderung prüfen": "Review change",
  "Zusätzlichen Messort im Raum anlegen": "Add a separate room measurement location",
  Pflanzenbestand: "Canopy",
  Systemeinstellungen: "System settings",
  Einrichtungsstatus: "Setup status",
  "Offene Schritte und Zustand der Anlage auf einen Blick.":
    "Open steps and the setup status at a glance.",
  "Betriebsart, Benutzer und Datenverwaltung der Anlage.":
    "Operating mode, users, and data management for this installation.",
  "Noch keine Überwachungsdaten verfügbar.": "No monitoring data available yet.",
  "Klima im Überblick": "Climate at a glance",
  "Keine Phase": "No growth stage",
  "Im Soll": "Within range",
  "Sensor fehlt": "Sensor missing",
  "Noch nicht bewertet": "Not assessed yet",
  "Eingestellter Bereich": "Configured range",
  "Für diesen Wert ist noch kein Sollbereich eingestellt.":
    "No target range has been configured for this reading yet.",
  "der letzten 24 Stunden": "of the past 24 hours",
  "noch ohne ausreichende Daten": "not enough data yet",
  "im eingestellten Bereich": "within the configured range",
  Messdetails: "Measurement details",
  "Der aktuelle Wert wird mit dem Sollbereich verglichen, der für diese Phase und Tageszeit eingestellt ist.":
    "The current reading is compared with the target range configured for this growth stage and time of day.",
  "Letzte Messung": "Last measurement",
  "Abweichung vom Soll": "Difference from target",
  "Veränderung in 10 Minuten": "Change over 10 minutes",
  "Die Verbindung ist unterbrochen": "The connection was interrupted",
  "Ein Messwert liegt außerhalb des Sollbereichs.":
    "One reading is outside its target range.",
  "Mehrere Messwerte liegen außerhalb des Sollbereichs.":
    "Several readings are outside their target ranges.",
  "Alle gemessenen Werte liegen im Soll.": "All measured values are within range.",
  "Die Einschätzung ist noch nicht vollständig.": "The assessment is not complete yet.",
  "Die Anzeige konnte nicht aktualisiert werden. Die Werte stammen aus dem letzten erfolgreichen Abruf.":
    "The display could not be updated. The readings are from the last successful update.",
  "Mindestens ein Wert liegt außerhalb des eingestellten Bereichs. Prüfe zuerst die hervorgehobenen Karten.":
    "At least one reading is outside its configured range. Check the highlighted cards first.",
  "Aktuell musst du nichts anpassen.": "You do not need to adjust anything right now.",
  "Die vorhandenen Messwerte sind unauffällig. Für eine vollständige Einschätzung fehlen noch Daten.":
    "The available readings look normal. More data is needed for a complete assessment.",
  Lichtphase: "Lights on",
  Dunkelphase: "Lights off",
  "Noch nicht vollständig bewertet": "Not fully assessed yet",
  "Entwicklungsphase fehlt": "Growth stage missing",
  "Ohne aktuelle Phase können die passenden Sollbereiche nicht gewählt werden.":
    "Without a current growth stage, the appropriate target ranges cannot be selected.",
  "Phase prüfen": "Check growth stage",
  "Es liegen noch keine Messwerte vor. Prüfe die angeschlossenen Sensoren.":
    "There are no readings yet. Check the connected sensors.",
  "Für diesen Sollbereich fehlt ein Sensor. Ob der Wert stimmt, lässt sich deshalb noch nicht beurteilen.":
    "A sensor is missing for this target range, so the reading cannot be assessed yet.",
  "Dieser Wert wird aus Temperatur und Luftfeuchte am selben Messort berechnet. Prüfe, ob beide Sensoren aktuelle Werte liefern.":
    "This value is calculated from temperature and humidity at the same location. Check that both sensors provide current readings.",
  "Dieser Wert wird aus Temperatur, Luftfeuchte und Blatttemperatur am selben Messort berechnet. Prüfe, ob alle Sensoren aktuelle Werte liefern.":
    "This value is calculated from temperature, humidity, and leaf temperature at the same location. Check that all sensors provide current readings.",
  "Temperatur und Feuchte prüfen": "Check temperature and humidity",
  "Eingangssensoren prüfen": "Check input sensors",
  "Eingangswerte fehlen": "Input readings missing",
  "Der Sensor liefert keine aktuellen Werte. Prüfe seine Verbindung und Stromversorgung.":
    "The sensor is not providing current readings. Check its connection and power supply.",
  "Der Sensor misst, aber es ist noch kein Sollbereich eingestellt.":
    "The sensor is measuring, but no target range has been configured yet.",
  "Sollbereich einstellen": "Configure target range",
  "Sensor prüfen": "Check sensor",
  "Zuletzt aktualisiert": "Last updated",
  "Bewertung anhand deiner Sollbereiche": "Assessment based on your target ranges",
  "Bewertete Messwerte": "Assessed readings",
  "Die Werte beschreiben die gemessenen Bedingungen. Sie ersetzen keine Beurteilung der Pflanzengesundheit.":
    "These values describe the measured conditions. They do not replace an assessment of plant health.",

  // ── Kamera-Knoten am Raspberry Pi (WP-218) ─────────────────────────────────
  "Kamera-Knoten (Raspberry Pi)": "Camera node (Raspberry Pi)",
  "Kamera-Knoten einrichten": "Set up a camera node",
  "Für einen Raspberry Pi mit USB-Kamera. Legt Knoten und Kamera an, verbindet beide und erzeugt den Zugangsschlüssel — in einem Schritt, damit kein halb eingerichteter Zustand entstehen kann.":
    "For a Raspberry Pi with a USB camera. Creates the node and the camera, links them and issues the access key — in one step, so no half-configured state can arise.",
  "Kennung des Knotens": "Node identifier",
  "Kleinbuchstaben, Ziffern und Bindestriche. Lässt sich später nicht ändern.":
    "Lower case, digits and hyphens. Cannot be changed later.",
  "Name des Knotens": "Node name",
  "Pi im Zelt": "Pi in the tent",
  "Kennung der Kamera": "Camera identifier",
  "Name der Kamera": "Camera name",
  "Kamera im Zelt": "Camera in the tent",
  "noch keiner": "none yet",
  "Ohne Grow gehen keine Bilder verloren: der Knoten sammelt sie und liefert nach, sobald die Zuordnung steht.":
    "No pictures are lost without a grow: the node keeps them and delivers them once the assignment is in place.",
  "Der Knoten wird auf diese Adresse zeigen:": "The node will point at this address:",
  "Vorhandenen Zugangsschlüssel ersetzen": "Replace the existing access key",
  "Nur ankreuzen, wenn der Knoten neu eingerichtet wird. Ein neuer Schlüssel macht den alten sofort ungültig — ein Pi, der gerade läuft, hört danach auf zu senden.":
    "Only tick this when setting the node up afresh. A new key invalidates the old one at once — a Pi that is currently running will stop sending.",
  "Eingerichtete Kamera-Knoten": "Configured camera nodes",
  Kamera: "Camera",
  Zustand: "State",
  "Wartende Bilder": "Pictures waiting",
  "hat sich noch nie gemeldet": "has never reported in",
  "Noch kein Kamera-Knoten eingerichtet.": "No camera node configured yet.",
  "Fertig — jetzt auf den Pi übertragen": "Done — now transfer this to the Pi",
  "Der Zugangsschlüssel steht nur hier und lässt sich nicht noch einmal anzeigen. Jetzt kopieren — wer ihn verliert, richtet den Knoten neu ein und macht den alten damit ungültig.":
    "The access key appears here only, and cannot be shown again. Copy it now — losing it means setting the node up again, which invalidates the old key.",
  "1. Zugangsschlüssel auf dem Pi ablegen": "1. Put the access key on the Pi",
  "2. In die Konfiguration eintragen": "2. Enter it into the configuration",
  "Nach /etc/motherplant-camera-edge/config.yaml übernehmen. Die Gerätekennung der Kamera zeigt motherplant-camera-edge --cameras.":
    "Copy into /etc/motherplant-camera-edge/config.yaml. The camera's device key is shown by motherplant-camera-edge --cameras.",
  "3. Prüfen und starten": "3. Check, then start",
  "Läuft der erste Aufruf durch, steht das Bild in der Zeitleiste. Erst dann den Dienst dauerhaft starten.":
    "If the first call succeeds, the picture appears in the timeline. Only then start the service permanently.",
  // ── Bildeinstellungen einer Kamera am Edge Node (WP-233) ────────────────────
  focus_absolute: "focus_absolute",
  "Zeile hinzufügen": "Add a row",
  "Speichert …": "Saving …",
  "Nur ganze Zahlen:": "Whole numbers only:",
  "Gespeichert. Der Node übernimmt die Werte beim nächsten Abruf — spätestens nach einer Minute. Danach eine Aufnahme anfordern, um sie zu sehen.":
    "Saved. The node picks up the values on its next check-in — within a minute at most. Then request a picture to see them.",
  // ── Bisher unuebersetzte Seiten (WP-164) ───────────────────────────────────
  // Klima-Automatik (WP-376b, vorher "Regel-Assistent")
  "AutoFlower hält Temperatur, Luftfeuchte und Licht nach den Zielwerten deiner aktuellen Wachstumsphase.":
    "AutoFlower keeps temperature, humidity and light to the targets of your current growth phase.",
  Erweitert: "Advanced",
  "Schaltbare Geräte": "Switchable devices",
  "Sensor einrichten für": "Set up a sensor for",
  "Rolle wählen …": "Choose a role …",
  "Zielwerte für heute": "Today's targets",
  "Zielwert (Bereich)": "Target (range)",
  "Was AutoFlower damit macht": "What AutoFlower does with it",
  "Die Zielwerte passen sich schrittweise an den aktuellen Tag der Wachstumsphase an.":
    "Targets shift gradually with the current day of the growth phase.",
  "Wie wurde dieses Ziel berechnet?": "How was this target computed?",
  "Klima-Automatik kann noch nicht starten.": "Climate automation cannot start yet.",
  "Keine laufende Wachstumsphase.": "No growth phase is running.",
  "Phase starten": "Start phase",
  "Gerät zuweisen für:": "Assign a device for:",
  "Sicherheitsgrenzen festlegen.": "Set safety limits.",
  "Jetzt festlegen": "Set now",
  "Automatikstufe ansehen": "View automation level",
  "Vorbereitete Steuerung ansehen": "View prepared control tasks",
  "AutoFlower hat Steuerungsaufgaben vorbereitet. Auf deiner aktuellen Automatikstufe steuern sie noch keine Geräte.":
    "AutoFlower has prepared control tasks. At your current automation level they do not control any devices yet.",
  "AutoFlower überwacht diesen Grow, steuert Temperatur, Luftfeuchte und Licht aber nicht automatisch.":
    "AutoFlower monitors this grow but does not automatically control temperature, humidity or light.",
  "AutoFlower steuert diesen Grow nach den Zielwerten der Phase":
    "AutoFlower controls this grow to the targets of phase",
  "Was wird gesteuert?": "What is being controlled?",
  "Wenn du die Klima-Automatik ausschaltest, behalten die Geräte ihren aktuellen Zustand. Sie werden nicht automatisch zurückgestellt.":
    "If you switch climate automation off, devices keep their current state. They are not reset automatically.",
  "Einrichtung abschließen": "Finish setup",
  "Das ist für deinen aktuellen Zielbereich möglicherweise relevant.":
    "This may matter for your current target range.",
  "Gerät zuweisen": "Assign device",
  "So lassen": "Leave as is",
  "Diese Geräte nutzt die Klima-Automatik nicht":
    "Climate automation does not use these devices",
  "Jedes eingerichtete Gerät hat eine Rolle oder ist bewusst ausgeschlossen.":
    "Every configured device has a role or is deliberately excluded.",
  "Nicht verwenden": "Do not use",
  "Für diesen Grow läuft keine Wachstumsphase oder es fehlen Zielwerte.":
    "No growth phase is running for this grow, or targets are missing.",
  "Phasenvorlage übernehmen": "Import a phase template",
  Steuerungsaufgaben: "Control tasks",
  "Verständlich gruppiert. Ein Klick zeigt Schwellen, Priorität und Quelle.":
    "Grouped for readability. A click shows thresholds, priority and source.",
  "Technischer Name": "Technical name",
  "Aktuell sind keine Steuerungsaufgaben vorhanden. Die Klima-Automatik ist ausgeschaltet oder es läuft noch keine Wachstumsphase.":
    "There are no control tasks right now. Climate automation is switched off, or no growth phase is running yet.",
  "Alle Regeln findest du mit weiteren Details auch unter":
    "You can find all rules with more detail under",
  "Regelsatz neu aufbauen": "Rebuild the rule set",
  "Baut den Regelsatz aus Phase, Zielwerten und Geräten neu — z. B. nach einer Rollenänderung. Vorhandene, unveränderte Regeln bleiben erhalten (WP-376a: ein zweiter Aufruf mit gleichem Zustand erzeugt keine doppelten Regeln).":
    "Rebuilds the rule set from phase, targets and devices — e.g. after a role change. Existing, unchanged rules stay as they are (WP-376a: a second call with the same state does not create duplicate rules).",
  "Technische Details": "Technical details",
  "Quelle der Grenzwerte": "Source of the limits",
  "Zuletzt ausgelöst": "Last triggered",
  // Erfahrung / Digital Twin
  "Wirkung bei +10 %": "Effect at +10 %",
  "Datum und Uhrzeit": "Date and time",
  // Geräte, Energie & Kosten
  "Strom, Wasser und Material für diesen Grow":
    "Electricity, water and materials for this grow",
  "Noch keine Kosten erfasst.": "No costs recorded yet.",
  // Firmware
  // ── Knoten am Kabel einrichten (WP-166c) ──────────────────────────────────────
  Übersicht: "Overview",
  "Neuen Knoten einrichten": "Set up a new node",
  "Neuen Knoten hinzufügen": "Add a new node",
  "Firmware-Versionen": "Firmware versions",
  "Zu den Knoten": "Go to nodes",
  "Einrichtung starten": "Start setup",
  "Sensoren hängen an einem Knoten. Ihn einrichten, seinen Zustand sehen und Updates verteilen — alles an einer Stelle.":
    "Sensors are attached to a node. Set one up, check its state and roll out updates — all in one place.",
  "Steck das Board mit einem USB-Kabel an den Rechner, an dem du gerade sitzt. Der Rest passiert hier im Browser — kein Programm zum Herunterladen, keine Kommandozeile. Braucht Chrome oder Edge.":
    "Plug the board into the computer you are sitting at, with a USB cable. Everything else happens here in the browser — nothing to download, no command line. Needs Chrome or Edge.",
  "Die Platine, an die deine Sensoren angeschlossen werden — ohne Knoten kein Sensormesswert. Kameras laufen über einen eigenen, einfacheren Weg (USB am Server oder ein eigener Kamera-Knoten), nicht über die Sensor-Firmware. Deine Knoten, ihr Zustand — und hier kommt ein neuer dazu.":
    "The circuit board your sensors are attached to — no node, no sensor reading. Cameras use a different, simpler path (USB on the server or their own camera node), not the sensor firmware. Your nodes and their state — and this is where a new one is added.",
  "Der Knoten wird über das USB-Kabel eingerichtet, das am Hub steckt. Danach läuft er selbständig — er muss nie wieder ans Kabel.":
    "The node is set up over the USB cable plugged into the hub. After that it runs on its own \u2014 it never needs the cable again.",
  "1. Gerät wählen": "1. Choose a device",
  "Die Anlage läuft im Simulationsmodus. Die Geräte unten sind nachgebildet, damit sich der Ablauf ohne Hardware ausprobieren lässt.":
    "The system is running in simulation mode. The devices below are simulated so the process can be tried without hardware.",
  "2. Firmware schreiben": "2. Write the firmware",
  "Für dieses Gerät liegt keine Version mit Erstinstallations-Abbild vor. Eine Version ohne dieses Abbild taugt für ein Update, aber nicht für ein leeres Gerät.":
    "No version with a first-install image is available for this device. A version without that image works for an update, but not for a blank device.",
  "Geschrieben. Das Gerät ist neu gestartet und wartet auf seine Einstellungen.":
    "Written. The device has restarted and is waiting for its settings.",
  "3. Was ist das für ein Knoten?": "3. What kind of node is this?",
  "Quelle der Messwerte": "Source of the readings",
  "Zone oder Name, unter dem die Messwerte erscheinen.":
    "Zone or name the readings appear under.",
  "Adresse dieser Anlage im Netz": "Address of this system on the network",
  Bestückung: "Fitted sensors",
  Schaltkanäle: "Switching channels",
  "Nur für Knoten, die etwas schalten. Ein reiner Messknoten hat keine — das ist kein Mangel.":
    "Only for nodes that switch something. A pure measuring node has none \u2014 that is not a shortcoming.",
  "4. Angekommen?": "4. Did it arrive?",
  "Der Knoten meldet, dass ihm noch etwas fehlt:":
    "The node reports that something is still missing:",
  "Der Knoten hat sich bei der Anlage gemeldet. Das Kabel kann ab.":
    "The node has reported in. You can unplug the cable.",
  "Eingerichtet. Die Anlage wartet jetzt darauf, dass sich der Knoten über das WLAN meldet — erst das ist die Bestätigung. Das Kabel darf so lange stecken bleiben.":
    "Set up. The system is now waiting for the node to report in over Wi-Fi \u2014 only that is the confirmation. The cable can stay plugged in until then.",
  "Was das Gerät gerade sagt": "What the device is saying right now",
  "Feuchtesensor abgleichen": "Calibrate the moisture sensor",
  "Solange das Kabel steckt, geht das hier — sonst braucht es dafür eine Konsole und einen neuen Firmware-Bau. Der Sensor wird einmal an der Luft und einmal im Wasser gemessen; nur bis zur Markierung eintauchen.":
    "This works while the cable is plugged in \u2014 otherwise it takes a console and a new firmware build. The sensor is measured once in air and once in water; submerge it only up to the mark.",
  "Im Wasser": "In water",
  "Noch kein Knoten verbunden.": "No node connected yet.",
  "Noch keine Version hinzugefügt.": "No version added yet.",
  "Für den Typ": "For type",
  "ist noch keine Version verfügbar. Füge zuerst eine passende Version hinzu.":
    "no version is available yet. Add a matching version first.",
  "Muss zu": "Must match",
  "in der Firmware des Knotens passen, damit der Update-Befehl den richtigen Knoten erreicht.":
    "in the node's firmware, so the update command reaches the right node.",
  "Verwende die Adresse, über die der": "Use the address by which the",
  "den Hub erreicht. Diese kann von der Adresse in deinem Browser abweichen. Wenn du das Feld leer lässt, gilt der Vorschlag oben.":
    "reaches the hub. It can differ from the address in your browser. If you leave the field empty, the suggestion above applies.",
  // ── Zonennamen der Vorschlagsliste (WP-164) ────────────────────────────────
  Canopy: "Canopy",
  Wurzelraum: "Root zone",
  Raum: "Room",
  Zuluft: "Intake",
  Wassertank: "Water tank",
  // ── Messzonen und Werte ohne Zielbereich (WP-161/163) ──────────────────────
  Messorte: "Measurement locations",
  "bitte wählen": "please choose",
  // ── Kennzeichnung erzeugter Texte (WP-158) ─────────────────────────────────
  Dashboard: "Dashboard",
  Verlauf: "History",
  Pflanzenbeobachtung: "Plant observation",
  Bilder: "Images",
  Vergleich: "Comparison",
  Einstellungen: "Settings",
  "Klima-Automatik": "Climate automation",
  Kosten: "Costs",
  Erfahrung: "Learned effects",
  abmelden: "sign out",
  Deutsch: "German",
  "Alles in Ordnung.": "Everything is fine.",
  Anmelden: "Sign in",
  "Ersten Zugang anlegen": "Create the first account",
  Name: "Name",
  Passwort: "Password",
  "Anlegen und anmelden": "Create and sign in",
  "Anmeldung fehlgeschlagen": "Sign-in failed",
  "Diese Anlage hat noch keinen Benutzer. Wer sich hier einträgt, wird":
    "This installation has no user yet. Whoever registers here becomes",
  Owner: "owner",
  "und kann später weitere Zugänge anlegen.": "and can add further accounts later.",
  // ── Passwort ──────────────────────────────────────────────────────────────
  "Passwort ändern": "Change password",
  "Vorschläge von Agenten": "Agent proposals",
  "Ein Agent darf Sicherheitsgrenzen und Autonomie-Level nicht ändern, aber vorschlagen. Ein Vorschlag wirkt erst, wenn du ihn freigibst.":
    "An agent cannot change safety limits or autonomy levels, but it can propose them. A proposal takes effect only when you approve it.",
  "Keine offenen Vorschläge.": "No open proposals.",
  Freigeben: "Approve",
  Ablehnen: "Reject",
  "Vorschlag von": "Proposed by",
  heute: "now",
  vorgeschlagen: "proposed",
  "Autonomie-Level": "Autonomy level",
  "Für die Entscheidung braucht es die Rolle admin.": "Deciding needs the admin role.",

  "Agenten-Zugang (MCP)": "Agent access (MCP)",
  "Name (z. B. Claude Desktop Laptop)": "Name (e.g. Claude Desktop laptop)",
  "nur lesen": "read only",
  "lesen und schreiben": "read and write",
  "30 Tage": "30 days",
  "90 Tage": "90 days",
  "365 Tage": "365 days",
  "Token anlegen": "Create token",
  Fertig: "Done",
  Kopieren: "Copy",
  widerrufen: "revoke",
  "Dein neuer Token — er wird nur jetzt angezeigt. Kopiere ihn jetzt; wer ihn verliert, legt einen neuen an.":
    "Your new token — it is shown only now. Copy it now; if you lose it, create a new one.",
  "zuletzt benutzt": "last used",
  "läuft ab": "expires",
  "widerrufen am": "revoked on",
  "Noch keine Tokens.": "No tokens yet.",
  "Endpunkt dieser Anlage:": "Endpoint of this installation:",
  "Mit einem Token kann ein KI-Agent (MCP) diese Anlage lesen und, wenn du es erlaubst, ändern — mit deinen Rechten. Sicherheitsgrenzen, Autonomie-Level, Benutzer, Wiederherstellung und Firmware kann ein Agent nie ändern. Jede Änderung steht mit Begründung im Protokoll.":
    "A token lets an AI agent (MCP) read this installation and, if you allow it, change it — with your permissions. An agent can never change safety limits, autonomy levels, users, restore or firmware. Every change is logged with a reason.",
  "Eigenes Passwort vergeben": "Choose your own password",
  "Aktuelles Passwort": "Current password",
  "Passwort aus der Installation": "Password from the installation",
  "Neues Passwort": "New password",
  "Neues Passwort wiederholen": "Repeat new password",
  "Passwort setzen": "Set password",
  "Passwort geändert": "Password changed",
  "Das ist das alte Passwort.": "That is the old password.",
  "Die beiden Eingaben sind nicht gleich.": "The two entries do not match.",
  "Wechsel fehlgeschlagen": "Change failed",
  "Zur Anmeldung": "To sign-in",
  "Dieser Zugang wurde bei der Einrichtung erstellt. Das bisherige Passwort steht lesbar in der Installationsdatei. Vergib deshalb ein eigenes Passwort, bevor du die Anlage nutzt. Bis dahin bleibt sie gesperrt.":
    "This account was created during installation. Its current password is stored readably in the installation file. Choose your own password before you use the installation. Until then it stays locked.",
  "Dein neues Passwort ist gespeichert. Alle Sitzungen wurden beendet, auch diese. Bitte melde dich mit deinem neuen Passwort an.":
    "Your new password is saved. All sessions have ended, including this one. Please sign in with your new password.",
  "Danach bist du abgemeldet — auf allen Geräten. Das ist beabsichtigt: wer sein Passwort wechselt, tut es oft, um jemand anderen auszusperren.":
    "Afterwards you are signed out — on every device. That is intended: people change a password mostly to lock someone else out.",
  // ── Seiteninhalte (WP-135b) ───────────────────────────────────────────────
  ": Erst mit einer festgelegten Frist werden Bilder automatisch entfernt. Hinweise auf knappen Speicherplatz findest du unter":
    ": images are only removed automatically once a retention period is set. Warnings about low disk space are shown under",
  Abbrechen: "Cancel",
  "deaktiviert und bleiben gespeichert": "disabled, not deleted",
  Benachrichtigungen: "Notifications",
  Alarme: "Alerts",
  "Alle Aufnahmen": "All photos",
  "Aufnahmen, neueste zuerst. Hier siehst du bis zu 200 Bilder. Den zeitlichen Verlauf kannst du oben als Zeitraffer ansehen.":
    "photos, newest first. Up to 200 images are shown here. You can view the timeline above as a time-lapse.",
  "Die Grundeinrichtung ist abgeschlossen. Jetzt kannst du Phasen, Lichtplan, Kameras und Benachrichtigungen an deinen Grow anpassen.":
    "The basic setup is complete. You can now tailor phases, light schedule, cameras and notifications to your grow.",
  "Anlage auf einen Blick": "The installation at a glance",
  Anlegen: "Create",
  "Der Plan schaltet nichts — deine Zeitschaltuhr bleibt, wie sie ist. Er sagt der Anlage, wann bei dir Tag und wann Nacht ist. Das braucht sie, weil nachts andere Werte richtig sind: für die Nacht können eigene Zielbereiche gelten, und der Grow-Bericht wertet hell und dunkel getrennt aus. Ohne Plan gilt die Phase durchgehend als dunkel.":
    "The schedule switches nothing — your timer stays as it is. It tells the system when it is day and night for you. It needs that because different values are right at night: a phase can have its own night target ranges, and the grow report evaluates light and dark separately. Without a schedule the phase counts as dark throughout.",
  beendet: "resolved",
  Automatikstufe: "Autonomy level",
  "Vergleichs-Grow": "Baseline",
  "bei Dunkelheit": "in darkness",
  "bei Licht": "in light",
  Benutzer: "Users",
  "Bild einstellen": "Adjust image",
  "Das Bild kann nicht angezeigt werden. Die Datei fehlt oder ist beschädigt.":
    "The image cannot be displayed. The file is missing or damaged.",
  "Bilder aufbewahren": "Image retention",
  "Bleibt als Tagesbild": "Kept as the day's image",
  "Sobald du eine Frage, einen Vergleichs-Grow und eine Kennzahl festgelegt hast, siehst du das Ergebnis auf dem Dashboard.":
    "Once you have set a question, a comparison grow and a metric, you see the result on the dashboard.",
  "Das sind": "That is",
  "Daten exportieren": "Export data",
  Dauer: "Duration",
  "Die Aufbewahrungsfrist wird festgelegt über": "The retention period is set in",
  "Dein Grow erhält automatisch eine laufende Nummer. Die Automatikstufe startet bei 0: Die Anlage steuert erst Geräte, wenn du es freigibst.":
    "Your grow is given a sequence number automatically. The automation level starts at 0: the installation only controls devices once you allow it.",
  // **Zwei verschiedene Knöpfe teilen sich seit der Textüberarbeitung dasselbe
  // deutsche Wort** ("Dorthin" zu einem Bereich springen, "Erledigen" einen
  // Einrichtungsschritt abhaken wurden beide zu "Einrichten"). Der Schlüssel ist der
  // deutsche Text — es kann nur eine Übersetzung dafür geben. "Set up" passt auf
  // keinen der beiden Knöpfe perfekt, ist aber der neutralste Kompromiss.
  Einrichten: "Set up",
  "Endgültig löschen": "Delete permanently",
  Umgebung: "Environment",
  Ergebnis: "Outcome",
  "Erlaubte Bereiche je Gerät": "Permitted ranges per device",
  "Es ist noch kein Kameratreiber verfügbar. Er wird benötigt, damit eine Kamera aufnehmen kann.":
    "No camera driver is available yet. One is needed before a camera can capture.",
  Experiment: "Experiment",
  "Kamera wird abgefragt …": "Querying the camera …",
  "Für diese Messgröße und Zone gibt es bereits einen Sensor. Du kannst einen weiteren hinzufügen. Für die Kennzahlen wird einer der beiden Sensoren verwendet.":
    "There is already a sensor for this quantity and zone. You can add another one. For the metrics, one of the two sensors is used.",
  "Für diese Phase ist noch keine Messgröße mit Zielbereich festgelegt.":
    "No quantity with a target range has been set for this phase yet.",
  "Gesamten Grow herunterladen": "Download the whole grow",
  Gerät: "Device",
  "Gerät anlegen": "Create device",
  "Geräte verwalten": "Manage devices",
  "Wofür die Klima-Automatik das Gerät einsetzt. Ohne Rolle setzt sie es nicht ein.":
    "What the climate automation uses the device for. Without a role it does not use the device.",
  "Nicht für die Automatik verwenden": "Do not use for the automation",
  "Ausdrücklich: die Klima-Automatik lässt dieses Gerät in Ruhe.":
    "Explicitly: the climate automation leaves this device alone.",
  "Bestimmt, ob die Klima-Automatik eine An/Aus-Regel mit Schwellwert oder einen stetigen Regler für dieses Gerät baut. Im Zweifel: An/Aus.":
    "Decides whether the climate automation builds an on/off rule with a threshold or a continuous controller for this device. If in doubt: on/off.",
  Node: "Node",
  "Das Board, an dem das Gerät hängt (falls es eines gibt).":
    "The board the device is attached to (if there is one).",
  "kein Node": "no node",
  "Nennleistung (W)": "Rated power (W)",
  "Aufgenommene Leistung bei 100 %. Ohne Messung am Gerät rechnet die Stromkostenauswertung damit — ohne Angabe zählt dieses Gerät keinen Strom.":
    "Power draw at 100 %. Without a measurement at the device the electricity cost calculation uses it — without a value this device counts no electricity.",
  "Mindestschaltzeit (s)": "Minimum switching time (s)",
  "So lange muss ein Gerät nach dem Umschalten mindestens stehen. Schützt Relais und Geräte vor ständigem Takten. Leer beim Anlegen: Vorgabe der Rolle (Luftbefeuchter 600 s), 0 schaltet die Sperre ab.":
    "How long a device must stay put after switching. Protects relays and devices from constant cycling. Empty when creating: the role's default (humidifier 600 s), 0 turns the lock off.",
  "Höchstlaufzeit (s)": "Maximum runtime (s)",
  "Nach dieser Zeit am Stück schaltet die Anlage das Gerät ab. Leer: keine Grenze.":
    "After this much continuous time the system switches the device off. Empty: no limit.",
  Beschreibung: "Description",
  "z. B. Steckdose 3, Kabel gelb": "e.g. socket 3, yellow cable",
  Rolle: "Role",
  "Treiber-Einstellungen ausblenden": "Hide driver settings",
  "Treiber-Einstellungen anzeigen": "Show driver settings",
  "z. B. 120": "e.g. 120",
  "Die ID ist der Schlüssel des Geräts (Verlauf, MQTT-Topics) und lässt sich nicht ändern.":
    "The ID is the device's key (history, MQTT topics) and cannot be changed.",
  "Gerät hinzufügen": "Add device",
  Geräte: "Devices",
  "Gerätezustände zusammengefasst": "Device status summary",
  "nicht erreichbar": "unreachable",
  "nicht aktiv": "inactive",
  "Ein Gerät antwortet nicht": "One device is not responding",
  "Mehrere Geräte antworten nicht": "Several devices are not responding",
  "Ob diese Geräte gerade an oder aus sind, ist unbekannt.":
    "It is unknown whether these devices are currently on or off.",
  Unbekannt: "Unknown",
  "Nicht aktiv": "Inactive",
  bestätigt: "confirmed",
  "Noch keine Änderung protokolliert.": "No change has been logged yet.",
  "Bedienen & Details": "Controls & details",
  Verwalten: "Manage",
  "Keine Rolle": "No role",
  "Grenzen speichern": "Set limits",
  "Grow anlegen": "Create grow",
  "Grows wählen": "Select grows",
  Grund: "Reason",
  Messgröße: "Quantity",
  "kann die KI Geräte selbst steuern, jedoch": "the installation acts on its own, and then",
  "Jetzt aufnehmen": "Capture now",
  "Jetzt aufräumen": "Clean up now",
  "Kamera hinzufügen": "Add camera",
  Kameras: "Cameras",
  "Noch kein Gerät eingerichtet.": "No device registered.",
  "Wähle einen Grow aus.": "No grow selected.",
  "Wähle eine Messgröße aus.": "No quantity selected.",
  Kennzahl: "Metric",
  Kennzahlen: "Metrics",
  Klimastabilität: "Climate stability",
  "Wird geladen …": "Loading …",
  "Stufe 4": "Level 4",
  "Licht pro Tag.": "Light during the day.",
  Lokal: "Local",
  "Inhaltsübersicht (JSON)": "Manifest as JSON",
  Meldung: "Message",
  "Wähle mindestens zwei Grows für den Vergleich aus.": "Select at least two grows.",
  "Nach dem Anlegen mit": "After creating, with",
  NDJSON: "NDJSON",
  "nicht erfasst": "not recorded",
  "nicht verbunden": "not connected",
  "Lege zuerst einen Grow an. Danach kannst du Sensoren, Geräte und Sicherheitsgrenzen einrichten.":
    "Create a grow first. After that you can set up sensors, devices and safety limits.",
  "Noch keine Aufnahme.": "No capture yet.",
  "Noch keine Bilder vorhanden. Unter Einstellungen kannst du eine Kamera hinzufügen.":
    "No images yet. You can add a camera under Settings.",
  "Noch keine Kamera eingerichtet. Mit einer Kamera kannst du deinen Grow in Bildern festhalten. Sie ist optional und steuert keine Geräte.":
    "No camera set up yet. A camera lets you document your grow in images. It is optional and controls no devices.",
  "Füge deinen ersten Sensor hinzu, damit du Messwerte auf dem Dashboard sehen kannst.":
    "Add your first sensor so that you can see readings on the dashboard.",
  Notiz: "Note",
  "Nur die Bezeichnung in dieser Liste — sie steht in keiner Nachricht.":
    "Just the label in this list — it appears in no message.",
  "Ab welcher Dringlichkeit": "From which severity",
  "Darunter wird nichts geschickt. Der Alarm steht trotzdem in der App.":
    "Below this nothing is sent. The alert still shows in the app.",
  "Der Name darf nicht leer bleiben.": "The name cannot be left empty.",
  "Dieses Feld darf nicht leer sein.": "This field cannot be empty.",
  "Bitte eine Zahl eintragen.": "Please enter a number.",
  zugestellt: "delivered",
  abgeschaltet: "switched off",
  Abschalten: "Switch off",
  "Letzte Zustellung fehlgeschlagen": "Last delivery failed",
  "Zuletzt zugestellt": "Last delivered",
  "für alle Grows": "for all grows",
  "Ohne zugeordneten Knoten kann dieser Sensor Messwerte nur über die API mit seiner Sensor-ID empfangen, nicht über MQTT.":
    "Without an assigned node this sensor can only receive readings through the API with its sensor ID, not over MQTT.",
  Parquet: "Parquet",
  Phase: "Phase",
  Sämling: "Seedling",
  Wachstum: "Vegetative",
  Blüte: "Flowering",
  Spätblüte: "Late flower",
  Trocknung: "Drying",
  Phasen: "Phases",
  "Plan entfernen": "Remove schedule",
  Probemeldung: "Test message",
  Protokoll: "Log",
  "prüfen, ob die Nachricht bei dir ankommt.":
    "to check whether the message actually reaches you.",
  Seit: "Since",
  "Sensor anlegen": "Create sensor",
  "Sensor hinzufügen": "Add sensor",
  Sensoren: "Sensors",
  Sicherheitsgrenzen: "Safety limits",
  Speichern: "Save",
  Stand: "Updated",
  deaktiviert: "disabled",
  "Regel:": "Rule:",
  Leistung: "Power",
  Gesundheit: "Health",
  "Zuletzt gesehen": "Last seen",
  "Letzte Änderung": "Last change",
  "Noch keine Schaltung protokolliert.": "No switching recorded yet.",
  Dringlichkeit: "Severity",
  "Suche angeschlossene Kameras …": "Searching for connected cameras …",
  Zeitraffer: "Timelapse",
  "Verbindung wird hergestellt …": "connecting …",
  Vergleichen: "Compare",
  Vorlage: "Template",
  "Was den Vergleich einschränkt": "What limits the comparison",
  "Ausgelöst durch": "Who",
  "Wähle die Dringlichkeit so, dass du nur die für dich relevanten Meldungen erhältst":
    "Choose the urgency so that you only receive the messages that matter to you",
  "Zum Entfernen vorgesehen": "Would be removed",
  Zeit: "Time",
  Ziel: "Target",
  "Zugänge werden": "Accounts are",
  Zustellung: "Delivery",
  "Zwei Tage vergleichen": "Compare two days",
  Änderung: "Change",
  Öffnen: "Open",
  Übernehmen: "Apply",
  "— als ZIP-Datei mit Inhaltsübersicht, allen Tabellen und Bildern.":
    "— as a ZIP file with a table of contents, all tables and images.",
  "— enthält auch den aktuellen Grow-Bericht, der in der App bei jedem Aufruf neu berechnet wird.":
    "— also contains the current grow report, which in the app is recalculated on every request.",

  Knoten: "Nodes",
  Sensor: "Sensor",
  "noch nie": "never",
  // ── Einstellungen: Reiter, Knoepfe, Felder (WP-135c) ──────────────────────
  //
  // **Der grosse Rest der Einstellungen.** Bis hierher war `setup/page.tsx` die letzte
  // Seite, die in einer englischen Sitzung ueberwiegend deutsch dastand — sie hat mit
  // Abstand die meisten Beschriftungen. Uebersetzt wird sie nicht Zeile fuer Zeile,
  // sondern ueber die Formularbausteine (`components/Form.tsx`): `label`, `hint`,
  // `placeholder` und die Auswahllisten laufen dort durch `t()`. Was hier fehlt, bleibt
  // deutsch — wie ueberall.
  Überblick: "Overview",
  Grow: "Grow",
  Firmware: "Firmware",
  Bearbeiten: "Edit",
  Stilllegen: "Deactivate",
  "Wieder aktivieren": "Reactivate",
  "Wieder einschalten": "Switch on again",
  "Bildeinstellung zu": "Close image settings",
  Löschen: "Delete",
  Entfernen: "Remove",
  "Bild löschen": "Delete image",
  "Wirklich löschen": "Really delete",
  "Bild endgültig löschen?": "Delete this image permanently?",
  "Gespeichert.": "Saved.",
  Klima: "Climate",
  angelegt: "created",
  registriert: "registered",
  eingerichtet: "configured",
  "Grow angelegt": "Grow created",
  Zonen: "Zones",

  // Grow anlegen
  "z. B. Sommer 2026": "e.g. Summer 2026",
  Pflanzen: "Plants",
  Medium: "Medium",
  "Erde, Kokos, …": "Soil, coco, …",
  "Wachstums- und Blütephase mit Zielbereichen anlegen":
    "Create a growth and a flowering phase with target ranges",
  Zone: "Zone",
  "Ohne Angabe wird der Name aus Zone und Messgröße erstellt.":
    "If left empty, the name is built from zone and quantity.",
  Messwertkorrektur: "Calibration (offset)",
  "Zeigt der Sensor zum Beispiel 1,2 °C zu viel an, trage hier −1.2 ein.":
    "If the sensor reads 1.2 °C too high, for example, enter −1.2 here.",
  "Veraltet nach (s)": "Stale after (s)",
  "Ältere Messwerte werden für die Regelung und die Berechnung von Kennzahlen nicht mehr verwendet.":
    "Older readings are no longer used for control or for calculating metrics.",
  "ohne Zone": "without zone",
  "ohne Knoten": "without node",
  // Geraete
  "Verwende Kleinbuchstaben, Zahlen und Bindestriche. Die ID muss in der gesamten Installation eindeutig sein.":
    "Use lower-case letters, digits and hyphens. The ID must be unique across the installation.",
  Abluft: "Exhaust",
  Art: "Type",
  Treiber: "Driver",
  "Ausgang min/max %": "Output min / max %",
  "Ausgang min %": "Output min %",
  "Ausgang max %": "Output max %",
  "Minimaler und maximaler Steuerwert, den das Gerät unterstützt.":
    "Technical limits of the device.",
  Vorgabe: "Default",
  ja: "yes",
  nein: "no",

  // Sicherheit
  "Temperatur max °C": "Temperature max °C",
  "Temperatur min °C": "Temperature min °C",
  "Feuchte max %": "Humidity max %",
  "Geräteausgang max %": "Device output max %",
  "Gilt für alle Geräte.": "Applies to every device (Spec §34).",
  "Sensor-Wartezeit (s)": "Sensor timeout s",
  "min %": "min %",
  "max %": "max %",
  Stufe: "Level",
  "3 — Ausführen nach Freigabe": "3 — released by you",
  "4 — KI mit Gerätegrenzen": "4 — guarded autopilot (AI may switch)",
  "5 — KI mit allgemeinen Grenzen": "5 — full autopilot",
  Sprache: "Language",
  "Freigabeschwelle: unter (optional)": "Release threshold: below (optional)",
  "Freigabeschwelle: über (optional)": "Release threshold: above (optional)",
  "Mit Freigabeschwelle hält die Regel ihren Ausgang, bis der Wert diese Grenze erreicht — statt sofort loszulassen, sobald er knapp unter der Schwelle liegt. Sinnvoll, wenn ein Regler (PID) dasselbe Gerät steuert. Leer lassen = altes Verhalten.":
    "With a release threshold the rule keeps its output until the value reaches this limit — instead of letting go as soon as it is just below the threshold. Useful when a controller (PID) steers the same device. Leave empty = old behaviour.",
  "Die Freigabeschwelle muss eine Zahl sein.": "The release threshold must be a number.",
  "Die Freigabeschwelle muss unter der Schwelle liegen.":
    "The release threshold must be below the threshold.",
  "Die Freigabeschwelle muss über der Schwelle liegen.":
    "The release threshold must be above the threshold.",
  "Die Kamera ist stillgelegt.": "The camera is disabled.",
  "Aufnahme angefordert. Der Node holt sie beim nächsten Abruf ab — spätestens nach einer Minute erscheint das Bild.":
    "Capture requested. The node picks it up on its next poll — the image appears within a minute at most.",
  "Aufnahme gemacht.": "Image captured.",
  "Aufnahme fehlgeschlagen:": "Capture failed:",
  "Aktion fehlgeschlagen": "Action failed",
  Licht: "Light",
  "Die Analyse läuft auf jeder Stufe. Stufe 0 blockiert nur automatische Steuerung.":
    "Analysis runs on every level. Level 0 only blocks automatic control.",
  "Stufe 0 heisst: keine automatische Steuerung. Analyse und Beobachtung laufen trotzdem; Regeln dürfen erst ab Stufe 1 handeln.":
    "Level 0 means no automatic control. Analysis and observation still run; rules may only act from level 1.",
  "Die Anlage analysiert jeden aktiven Grow auf jeder Stufe — die Stufe legt nur fest, was daraus geschehen darf. Ab Stufe 1 dürfen eingerichtete Regeln Geräte schalten. Ab Stufe 2 entstehen neue Empfehlungen. Ab Stufe 3 kannst du diese per Knopfdruck freigeben und ausführen; im Protokoll wird die Änderung dir zugeordnet. Ab":
    "The system analyses every active grow on every level — the level only decides what may result from it. From level 1, rules you have set up may switch devices. From level 2, new recommendations are created. From level 3, you can approve and run them with one click; the change is attributed to you in the log. From",
  "Bitte den Grow zuerst abschließen oder abbrechen. Dabei bleiben alle seine Daten erhalten; es entstehen nur keine neuen periodischen Analyseergebnisse mehr.":
    "Please complete or abort the grow first. All its data is kept; only no new periodic analysis results are produced any more.",
  "0 — keine Steuerung": "0 — no control",
  "1 — eingerichtete Regeln handeln": "1 — set-up rules act",
  "2 — neue Empfehlungen": "2 — new recommendations",
  Aktionsprotokoll: "Action log",
  "Befristete Geräteaktionen": "Time-limited device actions",
  Beobachtungen: "Observations",
  Prognosen: "Forecasts",
  "Wirkungsmodelle (gelernte Gerätewirkungen)": "Effect models (learned device effects)",
  Pflanzenbeobachtungen: "Plant observations",
  Quittierungen: "Acknowledgements",
  "Passwort (mind. 10 Zeichen)": "Password (at least 10 characters)",
  "Name (z. B. Telefon von Thomas)": "Name (e.g. Thomas’ phone)",
  "viewer — ansehen": "viewer — read only",
  "operator — bedienen": "operator — operate",
  "admin — einrichten": "admin — configure",
  "owner — auch Benutzer verwalten": "owner — also users",
  "— Kanal wählen —": "— choose a channel —",
  "ab Info": "from info",
  "ab Warnung": "from warning",
  "nur kritisch": "critical only",
  // Phasen und Lichtplan
  "An (Ortszeit)": "On (local time)",
  "Aus (Ortszeit)": "Off (local time)",
  "Übergang (min)": "Ramp (min)",
  "Bei 0 wird das Licht sofort umgeschaltet, ohne sanften Übergang.":
    "0 means switch abruptly.",
  "Messgröße hinzufügen": "Add quantity",
  "Geplante Tage": "Planned days",
  "Alle Phasen": "All phases",
  "Leer lassen, solange die Phase läuft.": "Leave empty while the phase is running.",
  "Auf „geplant“ zurücksetzen": "Reset to planned",
  Keimung: "Germination",
  Weitere: "Other",
  "Lege eine Wachstumsphase an oder übernimm eine Vorlage, um Zielbereiche festzulegen und die Klimastabilität bewerten zu können.":
    "Create a growth phase or apply a template to set target ranges and assess climate stability.",
  "Entferne Messgrößen, die du in dieser Phase nicht überwachst. Nachtwerte gelten nur, wenn sie ausdrücklich gesetzt sind.":
    "Remove quantities you do not monitor in this phase. Night values apply only if set explicitly.",
  "Für diese Phase sind bisher keine eigenen Nacht-Zielbereiche hinterlegt — die Tageswerte werden also rund um die Uhr geprüft.":
    "This phase has no night target ranges yet, so the day values are checked around the clock.",
  "Die Uhrzeiten sind Ortszeit der Anlage. Misst ein Lichtsensor mit, gilt seine Messung und nicht dieser Plan — gemessen schlägt angenommen.":
    "Times are local to the installation. If a light sensor measures, its reading wins over this plan.",
  "Gestartet am": "Started on",
  "Beendet am": "Ended on",
  "Der Name darf nicht leer sein.": "The name must not be empty.",
  "Lichtzeiten bitte als HH:MM angeben.": "Please enter light times as HH:MM.",
  "Nicht gespeichert": "Not saved",
  Verwerfen: "Discard",
  "Alle Änderungen speichern": "Save all changes",
  "Jetzt zu dieser Phase wechseln": "Switch to this phase now",
  "Speichere oder verwirf zuerst deine Änderungen.": "Save or discard your changes first.",
  "Änderungen gelten nur für diesen Grow, an der laufenden Phase sofort beim nächsten Regelzyklus.":
    "Changes apply to this grow only; for the running phase they take effect at the next control cycle.",
  "Ohne Angabe bleibt die Dauer offen.": "Empty means: no duration planned.",
  "auswählen …": "choose …",
  "— auswählen —": "— choose —",
  keine: "none",

  // Kameras
  "Nachts nicht aufnehmen": "Do not capture at night",
  "Kameras ohne Infrarot können in der Dunkelphase keine erkennbaren Bilder aufnehmen.":
    "Cameras without infrared cannot take recognisable images during the dark phase.",
  "Nachtruhe von": "Night pause from",
  "Nachtruhe bis": "Night pause until",
  "Ortszeit der Anlage. Ab dieser Uhrzeit pausieren die Aufnahmen.":
    "Local time, inclusive.",
  "Ortszeit der Anlage. Ab dieser Uhrzeit sind Aufnahmen wieder möglich. Liegt sie vor dem Beginn, dauert die Pause über Mitternacht hinaus.":
    "Local time of the installation. Captures are possible again from this time on. If it is earlier than the start, the pause runs past midnight.",
  "aus — rund um die Uhr aufnehmen": "off — capture around the clock",
  "an — in der Nachtruhe pausieren": "on — pause during the night",
  "Kamera *": "Camera *",
  "Wähle eine angeschlossene Kamera. Ihr Anschluss wird automatisch erkannt, auch wenn du den Port wechselst.":
    "Choose a connected camera. Its port is detected automatically, even if you change ports.",
  "Verwende einen aussagekräftigen Namen in Kleinbuchstaben mit Bindestrichen, zum Beispiel cam-canopy.":
    "Use a descriptive name in lower case with hyphens, for example cam-canopy.",
  "Blätterdach von oben": "Canopy from above",
  "Aufnahme alle … Minuten": "Capture every … minutes",
  "Zustandsmeldung alle … Minuten": "Status report every … minutes",
  "Daraus ergibt sich, wann die Anlage den Knoten als offline führt — zwei verpasste Meldungen plus eine Minute. Dieselbe Zahl muss auf dem Pi stehen.":
    "This determines when the installation marks the node offline — two missed reports plus a minute. The same number has to be on the Pi.",
  "Ohne Angabe werden keine Intervallaufnahmen gemacht. Bei 10 Minuten Abstand entstehen etwa 144 Bilder pro Tag.":
    "If left empty, no interval captures are taken. At an interval of 10 minutes that is about 144 images per day.",
  "Ohne Angabe werden keine Intervallaufnahmen gemacht.": "Empty = no interval capture.",
  "Tagesbild um … Uhr": "Reference image at … o’clock",
  "Ortszeit der Anlage. Ohne Angabe wird kein tägliches Referenzbild aufgenommen.":
    "Local time. Empty = no reference image.",
  aus: "off",
  an: "on",

  // Experiment
  "Dieser Grow ist ein Experiment": "This grow is an experiment",
  Frage: "Question",
  "Was möchtest du herausfinden? Eine konkrete Frage hilft dir, die Ergebnisse später einzuordnen.":
    "What do you want to find out? A concrete question helps you make sense of the results later.",
  "Senkt früher eingeschaltete Abluft die Feuchtespitzen nach dem Ausschalten des Lichts?":
    "Does switching the exhaust on earlier reduce humidity peaks after lights-off?",
  "Wähle den Grow, mit dem du dieses Experiment vergleichen möchtest.":
    "The grow being compared against.",
  Hauptkennzahl: "Primary metric",
  "Zur Auswahl stehen die Kennzahlen, die die Anlage selbst ermitteln kann.":
    "The choices are the metrics the installation can determine by itself.",

  "Nächste Schritte": "Next steps",
  Eingerichtet: "Set up",
  gesetzt: "set",
  "nicht gesetzt": "not set",
  "keine laufende": "none running",
  "Ohne Sensoren bleibt das Dashboard leer.": "Without sensors the dashboard stays empty.",
  "Ohne Geräte kann nichts geregelt werden.": "Without devices nothing can be controlled.",
  "Ohne Grenzen läuft der Grow ungeschützt (Spec §35).":
    "Without limits the grow runs unprotected (Spec §35).",
  "Zielbereiche und Klimastabilität kommen aus der laufenden Phase.":
    "Target ranges and climate stability come from the running phase.",
  "Sensoren ohne Node bekommen keine Werte per MQTT — nur über die API mit ihrer Sensor-ID.":
    "Sensors without a node receive no values over MQTT — only through the API with their sensor ID.",
  "Richte zuerst mindestens ein Gerät und die Sicherheitsgrenzen ein. Danach kannst du die automatische Steuerung freigeben.":
    "Set up at least one device and the safety limits first. After that you can enable automatic control.",

  // Erläuternde Absätze der Einstellungen
  "Beim Speichern werden die bisherigen Sicherheitsgrenzen vollständig ersetzt. Für leere Felder entfällt die Prüfung. Erlaubte Bereiche je Gerät und das Halten eines Gerätezustands im Notfall werden über die API festgelegt. Dafür musst du die Eigenschaften der Geräte kennen.":
    "Saving replaces the previous safety limits completely. Empty fields are not checked. Permitted ranges per device and holding a device state in an emergency are set through the API. For that you need to know the properties of your devices.",
  "Noch kein Benachrichtigungskanal eingerichtet. Alarme werden in der App angezeigt, auch ohne Internetverbindung. Richte einen Kanal ein, wenn du zusätzlich außerhalb der App benachrichtigt werden möchtest.":
    "No notification channel set up yet. Alerts are shown in the app, even without an internet connection. Set up a channel if you also want to be notified outside the app.",
  "Beim Wechsel endet die aktuelle Phase. Die Zielbereiche der neuen Phase gelten sofort, und der Wechsel wird im Grow-Verlauf festgehalten.":
    "Switching ends the current phase. The target ranges of the new phase apply immediately, and the switch is recorded in the timeline.",
  "Beim Stilllegen bleiben bisherige Messwerte erhalten; neue kommen nicht mehr hinzu. Beim Löschen werden auch alle Messwerte des Sensors gelöscht. Vorher wirst du um Bestätigung gebeten und siehst, wie viele Messwerte betroffen sind.":
    "Deactivating keeps the existing readings; no new ones are added. Deleting also removes all of the sensor's readings. You are asked to confirm first and see how many readings are affected.",
  "Im Zelt kann die automatische Belichtung Blätter zu hell darstellen, weil der Hintergrund oft dunkel ist. Mit dem Knopf oben kannst du mehrere Belichtungen testen und dir eine passende Einstellung vorschlagen lassen. Übernommen wird sie erst, wenn du unten speicherst.":
    "In a tent the automatic exposure can render leaves too bright, because the background is often dark. With the button above you can try several exposures and have a suitable setting suggested. It is only applied once you save below.",

  // ── WP-149: Reiter, Formulare, Betriebsart ────────────────────────────────
  //
  // **Was hier nachgetragen wurde, hatte nie eine Uebersetzung** — nicht durch eine
  // Umformulierung verloren (das war WP-148), sondern von Anfang an keine. Betroffen
  // waren vor allem die **Reiterbeschriftungen fast jeder Seite** und die dazugehoerigen
  // `aria-label` ("Bereiche der Analyse"): sie stehen als Datenstruktur am Dateikopf,
  // nicht als Text im Formularbaustein, und sind bei WP-135c deshalb durchgefallen.
  // Dazu das komplette Kostenformular und die Karte "Betriebsart" aus WP-147.
  //
  // Ein deutscher Rueckfall ist erlaubt (siehe oben) — aber "Galerie" und "Assistent"
  // sind keine Randstellen, sondern die Navigation innerhalb einer Seite.
  "Bereiche der Bilder": "Image sections",
  "Bereiche der Alarme": "Alert sections",
  "Bereiche der Kosten": "Cost sections",
  "Bereiche der Erfahrung": "Experience sections",
  "Bereiche der Firmware": "Firmware sections",
  "Bereiche der Klima-Automatik": "Climate automation sections",
  Regeln: "Rules",
  Phasenvorlage: "Phase template",
  Offen: "Open",
  "Mit Verlauf": "With history",
  "Gesamter Grow": "Whole grow",
  "Version hinzufügen": "Add version",
  "Verfügbare Versionen": "Available versions",
  "Zwei Tage": "Two days",
  Galerie: "Gallery",
  Auswahl: "Selection",
  "Bild wählen": "Choose image",
  Tag: "Day",
  Vergleichstag: "Comparison day",
  "Tagesbilder (gleiche Uhrzeit)": "Daily images (same time)",
  Intervallaufnahmen: "Interval captures",
  "Manuelle Aufnahmen": "Manual captures",
  "Nur um … Uhr": "Only around this time",
  "Tagesbilder zur gleichen Uhrzeit machen das Wachstum gut sichtbar. Bei allen Aufnahmen zusammen fallen Lichtwechsel stärker auf.":
    "Daily images taken at the same time of day show growth clearly. Across all captures, changes in lighting stand out more.",
  "Ortszeit der Anlage. Pro Tag wird die Aufnahme ausgewählt, die dieser Uhrzeit am nächsten liegt. So entsteht eine tägliche Bildfolge.":
    "Local time of the installation. For each day, the capture closest to this time is chosen — that gives you one image per day.",
  Titel: "Title",
  "Dieser Grow": "This grow",
  Anlage: "Installation",
  Erfassen: "Record",
  "Kosten erfassen": "Record costs",
  "Gehört zu": "Belongs to",
  "Ordne Geräte und Ausstattung der Anlage zu, wenn du sie für mehrere Grows nutzt.":
    "Assign devices and equipment to the installation if you use them across several grows.",
  "diesem Grow": "this grow",
  "der Anlage": "the installation",
  Bezeichnung: "Description",
  Betrag: "Amount",
  Menge: "Quantity",
  "Optional, zum Beispiel die verbrauchte Wassermenge in Litern.":
    "Optional, for example the amount of water used in litres.",
  Einheit: "Unit",
  Datum: "Date",
  "Ohne Angabe wird das heutige Datum verwendet.": "If left empty, today's date is used.",
  Wasser: "Water",
  "Verbrauchsmaterial (Erde, Dünger, Filter)": "Consumables (soil, fertiliser, filters)",
  "Ausstattung (Lampe, Zelt, Lüfter)": "Equipment (lamp, tent, fan)",
  Sonstiges: "Other",
  Betriebsart: "Operating mode",
  "Diese Anlage": "This installation",
  "Betreibst du schaltbare Geräte, oder benutzt du die Anlage nur zum Beobachten? Steuergeräte brauchen Relais, Verkabelung und Arbeit am Strom. Wer das nicht will, bekommt eine Oberfläche ohne alles, was damit zusammenhängt.":
    "Do you operate switchable devices, or do you use the installation only for watching? Control devices need relays, wiring and work on mains electricity. If you do not want that, you get an interface without anything related to it.",
  "Gilt für die ganze Anlage, nicht je Grow — Verkabelung ist eine Eigenschaft des Zelts.":
    "Applies to the whole installation, not per grow — wiring is a property of the tent.",
  "beobachtet nur — messen, auswerten, warnen": "only watches — measure, analyse, warn",
  "beobachtet und steuert — mit schaltbaren Geräten":
    "watches and controls — with switchable devices",
  "Sobald du auf reines Beobachten umstellst, hört jede Automation auf zu handeln: jeder Grow geht auf Automatikstufe 0. Angelegte Geräte bleiben mitsamt ihrem Verlauf erhalten — schaltest du die Steuerung später wieder ein, ist alles wieder da.":
    "As soon as you switch to watching only, every automation stops acting: every grow goes to automation level 0. Devices you have created are kept along with their history — switch control back on later and everything is there again.",
  "Geschützt (Tagesbild, manuell, Ereignis)": "Protected (daily image, manual, event)",
  nur: "only",
  "Keine Messwerte im gewählten Zeitraum.": "No readings in the selected period.",
  "Grow verwalten": "Manage grow",
  "Löschumfang wird geladen …": "Loading deletion summary …",
  "Grow abschließen": "Complete grow",
  "Grow abbrechen": "Abort grow",
  "Dauerhaft löschen": "Permanently delete",
  "Diese Daten werden unwiderruflich aus der Anwendung gelöscht:":
    "The following data will be permanently deleted from the application:",
  "Sensoren, Kameras und Geräte bleiben erhalten. Ihre Grow-Zuordnung wird entfernt und sie werden deaktiviert. Sensoren kannst du danach einem neuen Grow zuweisen.":
    "Sensors, cameras and devices are kept. Their grow assignment is removed and they are disabled. You can then assign sensors to a new grow.",
  "Bereits versendete Nachrichten, heruntergeladene Exporte und bestehende Backups bleiben außerhalb dieser Löschung bestehen.":
    "Previously sent messages, downloaded exports and existing backups are not affected by this deletion.",
  "Zur Bestätigung den vollständigen Grow-Namen eingeben":
    "Enter the full grow name to confirm",
  "Wird gelöscht …": "Deleting …",
  "Grow mit allen Daten endgültig löschen": "Permanently delete grow and all data",
  "Vorhandenen Sensor übernehmen": "Reuse an existing sensor",
  "Sensoren und Geräte aus einem früheren Grow übernehmen":
    "Take over sensors and devices from an earlier grow",
  "Alle Sensoren und Geräte des gewählten Grows ziehen in diesen Grow um. Kalibrierung, Node-Zuordnung und Zonen bleiben erhalten; bisherige Messwerte bleiben beim alten Grow.":
    "All sensors and devices of the chosen grow move to this grow. Calibration, node assignment and zones are kept; existing measurements stay with the old grow.",
  "Grow auswählen": "Choose grow",
  "Wähle einen Sensor ohne Grow-Zuordnung. Er wird für diesen Grow aktiviert; seine Konfiguration und Kalibrierung bleiben erhalten.":
    "Choose an unassigned sensor. It will be enabled for this grow, keeping its configuration and calibration.",
  "Sensor auswählen": "Select sensor",
  "Diesem Grow zuweisen": "Assign to this grow",
  "Berechnete Werte": "Calculated values",
  "Timeline-Einträge": "Timeline entries",
  "Grow-Benachrichtigungen": "Grow notifications",
  Nacht: "Night",
  "Name, Zielbereiche, Saatgut, Phasen und Lichtplan — abschließen und mit den Daten dauerhaft löschen.":
    "Name, target ranges, seed, phases and light schedule — finish and permanently delete along with the data.",
  "Zurück zu": "Back to",
  Seitenpfad: "Page path",
  Klimaverlauf: "Climate history",
  Aufnahmen: "Photos",
  Aktuell: "Current",
  Abgeschlossen: "Completed",
  Geplant: "Planned",
  Minimum: "Minimum",
  Maximum: "Maximum",
  "Wird gespeichert …": "Saving …",
  "Änderungen speichern": "Save changes",
  "Die Dauer muss eine ganze Zahl größer als null sein.":
    "Duration must be a whole number greater than zero.",
  "Bitte gib gültige Zahlen für die Zielbereiche ein.":
    "Please enter valid numbers for the target ranges.",
  "Minimum, Ziel und Maximum müssen aufsteigend angeordnet sein.":
    "Minimum, target and maximum must be in ascending order.",
  Timeline: "Timeline",
  Mehr: "More",
  Hauptnavigation: "Main navigation",
  Tagen: "days",
  "Nächste Phase": "Next phase",
  Lichtzyklus: "Light cycle",
  "in ca.": "in about",
  noch: "remaining",
  "an in": "on in",
  Farbschema: "Colour scheme",
  "Verlauf heute": "Today's trend",
  "Kein Zielbereich": "No target range",
  "über dem Zielband": "above target band",
  "unter dem Zielband": "below target band",
  "im Zielband": "within target band",
  "Dein Grow beginnt hier": "Your grow starts here",
  "Willkommen bei AutoFlower": "Welcome to AutoFlower",
  "Richte deinen ersten Grow ein. Danach begleitet AutoFlower Klima, Ereignisse, Bilder und Veränderungen an einem Ort.":
    "Set up your first grow. AutoFlower will then bring climate, events, images and changes together in one place.",
  "Grow einrichten": "Set up grow",
  "Schutz noch nicht vollständig eingerichtet": "Protection is not fully set up yet",
  "Lege Sicherheitsgrenzen fest, damit AutoFlower dich bei kritischen Werten zuverlässig warnen kann.":
    "Set safety limits so AutoFlower can reliably warn you about critical values.",
  "Jetzt einrichten": "Set up now",
  "Alle Messwerte": "All readings",
  Verstehen: "Understand",
  Prüfen: "Check",
  Lösen: "Resolve",
  Zeitraum: "Time frame",
  "Ist der gemeldete Zustand vor Ort noch vorhanden?":
    "Is the reported condition still present on site?",
  "Vergleiche den betroffenen Sensor oder das Gerät mit der Meldung. So trennen wir ein aktuelles Problem von einem bereits vergangenen Zustand.":
    "Compare the affected sensor or device with the alert. This separates a current problem from a condition that has already passed.",
  "Passt die vorgeschlagene Maßnahme zu deiner Anlage?":
    "Does the proposed action fit your setup?",
  "Prüfe erwarteten Effekt und mögliches Risiko. Erst danach entscheidest du, ob die Empfehlung ausgeführt oder verworfen wird.":
    "Check the expected effect and possible risk. Only then decide whether to carry out or reject the recommendation.",
  "Setzt sich der angezeigte Trend gerade fort?":
    "Is the displayed trend continuing right now?",
  "Vergleiche den aktuellen Wert mit dem jüngsten Verlauf. Eine Prognose ist ein Frühhinweis, noch kein eingetretenes Problem.":
    "Compare the current reading with the recent history. A forecast is an early indication, not yet an actual problem.",
  "War der Anstieg auch in der letzten Nacht erkennbar?":
    "Was the rise also visible last night?",
  "Ein wiederkehrendes Muster ist aussagekräftiger als eine einzelne Nacht. Prüfe deshalb zuerst den jüngsten Verlauf.":
    "A recurring pattern is more meaningful than a single night. Check the latest history first.",
  "Passt diese Beobachtung zu deinem Grow?": "Does this observation fit your grow?",
  "Vergleiche die Aussage mit den Belegen und deiner Beobachtung vor Ort. Korrelation ist noch keine Ursache.":
    "Compare the statement with the evidence and what you see on site. Correlation is not yet causation.",
  Heute: "Today",
  von: "of",
  "Dein Grow in Bildern": "Your grow in pictures",
  "Sieh, wie sich dein Grow entwickelt — nicht nur, wie er gerade aussieht.":
    "See how your grow develops — not just what it looks like right now.",
  "Aktuellste Aufnahme": "Latest photo",
  Entwicklung: "Development",
  "Letzte Aufnahmen": "Recent photos",
  "Galerie öffnen": "Open gallery",
  "Mehr aus deinen Bildern": "More from your pictures",
  "Wachstum über Tage und Wochen ansehen.": "Watch growth across days and weeks.",
  "Entwicklung direkt nebeneinander sehen.": "See development side by side.",
  "Alle Bilder dieses Grows durchsehen.": "Browse every picture of this grow.",
  "Deine erste Aufnahme fehlt noch.": "Your first photo is still missing.",
  "Richte eine Kamera ein oder lade ein Bild hoch. Danach kann AutoFlower Entwicklung, Vergleiche und Zeitraffer an einem Ort zeigen.":
    "Set up a camera or upload an image. AutoFlower can then show development, comparisons and timelapses in one place.",
  "Kamera einrichten": "Set up camera",
  "Bilder öffnen": "Open images",
  "Bewässerungen, Fotos, Beobachtungen und automatische Ereignisse an einem Ort.":
    "Watering, photos, observations and automatic events in one place.",
  Gegossen: "Watered",
  Gedüngt: "Fed",
  "Training / Schnitt": "Training / pruning",
  "Problem entdeckt": "Issue found",
  Ernte: "Harvest",
  "Pflanzen-Update": "Plant update",
  Geräteschaltung: "Device switch",
  "Automatik-Vorschau": "Automation preview",
  "Ereignis hinzufügen": "Add event",
  "Eintrag hinzufügen": "Add entry",
  "Noch nichts festgehalten.": "Nothing recorded yet.",
  "Bewässerungen, Beobachtungen und wichtige Änderungen helfen später dabei, Klimakurven und Pflanzenentwicklung richtig einzuordnen.":
    "Watering, observations and important changes later help put climate curves and plant development into context.",
  "Lass uns deinen Grow einrichten.": "Let's set up your grow.",
  Schritt: "Step",
  "Wie soll dein Grow heißen?": "What should your grow be called?",
  "Ein Name, den du später sofort wiedererkennst.":
    "Choose a name you will recognize immediately later.",
  "Was wächst bei dir?": "What are you growing?",
  "Wenn du die Sorte noch nicht kennst, kannst du das Feld einfach leer lassen.":
    "If you do not know the cultivar yet, just leave the field empty.",
  "Auto oder Photoperiod?": "Auto or photoperiod?",
  "Damit kann AutoFlower die passende vorhandene Phasenvorlage auswählen.":
    "This lets AutoFlower select the appropriate existing phase template.",
  Photoperiod: "Photoperiod",
  "Wachstum und Blüte werden über den Lichtzyklus gesteuert.":
    "Vegetative growth and flowering are controlled through the light cycle.",
  Autoflower: "Autoflower",
  "Die Pflanze wechselt altersabhängig in die Blüte.":
    "The plant moves into flowering based on age.",
  "Ich weiß es nicht": "I don't know",
  "Kein Problem — Phasen kannst du später auswählen.":
    "No problem — you can choose phases later.",
  "Für diese Antwort gibt es keine automatisch passende Phasenvorlage. Wähle eine aus — sie bringt Phasen und Zielbereiche mit, und ohne die kann AutoFlower nicht warnen.":
    "There is no automatically matching phase template for this answer. Pick one — it brings phases and target ranges, and without those AutoFlower cannot warn you.",
  "Später entscheiden": "Decide later",
  "Der Grow entsteht ohne Phasen. Zielbereiche und Alarme fehlen dann noch.":
    "The grow is created without phases. Target ranges and alerts are then still missing.",
  "Wo wächst sie?": "Where is it growing?",
  "Wir verwenden das später für verständliche Messorte und die Grow-Dokumentation.":
    "We use this later for understandable measurement locations and grow documentation.",
  Growzelt: "Grow tent",
  "Kompakte, geschlossene Indoor-Umgebung.": "Compact, enclosed indoor environment.",
  Growraum: "Grow room",
  "Eigener Raum oder größerer Indoor-Bereich.": "Dedicated room or larger indoor area.",
  "Andere Umgebung": "Other environment",
  "Du kannst Details später ergänzen.": "You can add details later.",
  "Wie groß ist dein Zelt?": "How large is your tent?",
  "Noch zwei Angaben": "Two more details",
  "Diese Angaben helfen bei Vergleichen und späteren Empfehlungen.":
    "These details help with comparisons and later recommendations.",
  Substrat: "Medium",
  "Was soll AutoFlower tun?": "What should AutoFlower do?",
  "Du kannst das später jederzeit ändern.": "You can change this at any time later.",
  "Meinen Grow überwachen": "Monitor my grow",
  "Auch Geräte steuern": "Also control devices",
  "Zusätzlich Licht, Lüfter und andere Aktoren innerhalb deiner Sicherheitsgrenzen.":
    "Also control lights, fans and other actuators within your safety limits.",
  "Bereit.": "Ready.",
  "AutoFlower legt jetzt deinen Grow und die wichtigsten Messorte an. Hardware kannst du direkt danach oder später verbinden.":
    "AutoFlower will now create your grow and the main measurement locations. You can connect hardware immediately afterwards or later.",
  Sorte: "Cultivar",
  Typ: "Type",
  Betrieb: "Mode",
  Zurück: "Back",
  Weiter: "Continue",
  "Wird eingerichtet …": "Setting up …",
  "Grow starten": "Start grow",
  "Alles, was du nicht bei jedem Blick auf deinen Grow brauchst.":
    "Everything you do not need every time you check your grow.",
  "Neuen Grow starten": "Start a new grow",
  "Geführt durch die wichtigsten Angaben — ohne technische Einrichtung.":
    "Guided through the key details — without technical setup.",
  "Zielbereiche, Abweichungen und Messdetails.":
    "Target ranges, deviations and reading details.",
  "Reports & Vergleiche": "Reports & comparisons",
  "Grows und Ergebnisse gegenüberstellen.": "Compare grows and results.",
  "Sensoren & Kameras": "Sensors & cameras",
  "Messorte, Sensoren und Kameras einrichten und verwalten.":
    "Set up and manage measurement locations, sensors and cameras.",
  "Geräte, die sich schalten lassen (Licht, Lüfter, Pumpe …) — anlegen, Rollen zuweisen, manuell bedienen. Anders als Sensoren und Knoten: die messen nur, schalten aber nichts.":
    "Devices that can be switched (light, fan, pump …) — create them, assign roles, operate them manually. Unlike sensors and nodes: those only measure, they don't switch anything.",
  Systemzustand: "System status",
  "Sicherheit & Benachrichtigungen": "Safety & notifications",
  "Automatische Regelung innerhalb deiner Sicherheitsgrenzen.":
    "Automatic control within your safety limits.",
  "Regeln und Auslöser für steuerbare Geräte.":
    "Rules and triggers for controllable devices.",
  Logikprüfung: "Consistency check",
  "Prüft …": "Checking …",
  "Regelsatz prüfen": "Check rule set",
  "Prüft alle Regeln dieses Grows zusammen mit den Sicherheitsgrenzen und den Lichtplänen der Phasen — unabhängig vom aktuellen Messwert. Findet z. B. Regeln auf demselben Gerät, die sich nicht zuverlässig kombinieren, oder Zielwerte jenseits der Sicherheitsgrenzen.":
    "Checks all rules of this grow together with the safety limits and the phases' light schedules — independent of the current reading. Finds e.g. rules on the same device that don't combine reliably, or targets beyond the safety limits.",
  "Keine Auffälligkeiten gefunden.": "No issues found.",
  "Regeln geprüft": "rules checked",
  Blockiert: "Blocked",
  Achtung: "Note",
  Hinweis: "Hint",
  "Gelernte Wirkung ausgeführter Geräteaktionen.":
    "Learned effects of executed device actions.",
  "Energie & Kosten": "Energy & costs",
  "Verbrauch und laufende Kosten des Grows.": "Consumption and running grow costs.",
  "Aktuellste Aufnahme des Grows": "Most recent photo of the grow",
  "Aktuellste Aufnahme in Originalgröße öffnen": "Open the most recent photo at full size",
  "Name dieses Grows": "Name of this grow",
  "Name gespeichert.": "Name saved.",
  "Namen speichern": "Save name",
  "Nur die Beschriftung ändert sich. Messwerte, Bilder und Timeline bleiben an diesem Grow — sie hängen an seiner Nummer, nicht am Namen.":
    "Only the label changes. Readings, images and timeline stay with this grow — they belong to its number, not its name.",
  "Ohne Zone": "No zone",
  Messwerte: "readings",
  berechnet: "calculated",
  "Noch keine Messwerte": "No readings yet",
  "Sensoren einrichten": "Set up sensors",
  "Grows konnten nicht geladen werden:": "Grows could not be loaded:",
  "Aktualisierung fehlgeschlagen:": "Refresh failed:",
  "z. B. White Widow · Herbst 2026": "e.g. White Widow Â· autumn 2026",
  "z. B. White Widow": "e.g. White Widow",
  "Erde, Kokos …": "Soil, coco …",
  "Phasen und Zielbereiche kommen aus der Vorlage":
    "Phases and target ranges come from the template",
  "Du kannst sie danach jederzeit anpassen.": "You can adjust them at any time afterwards.",
  "Dein Grow ist bereits angelegt. Der Knopf schließt nur noch die restlichen Schritte ab.":
    "Your grow already exists. The button only completes the remaining steps.",
  "Wähle, was passiert ist.": "Choose what happened.",
  "Optional — sonst verwenden wir die Art des Ereignisses.":
    "Optional — otherwise we use the event type.",
  "Optional. Nur das festhalten, was später noch wichtig ist.":
    "Optional. Note only what still matters later.",
  Foto: "Photo",
  "Optional: JPEG, PNG oder WebP.": "Optional: JPEG, PNG or WebP.",
  "Dein Grow-Verlauf beginnt hier": "Your grow story starts here",
  Gast: "Guest",
  "Diese Verbindung ist nicht mit HTTPS verschlüsselt. Wenn du die Anlage außerhalb deines Heimnetzes erreichbar machst, richte eine verschlüsselte Verbindung (TLS) ein und MOTHERPLANT_SESSION_COOKIE_SECURE=true setzen.":
    "This connection is not encrypted with HTTPS. If you make the installation reachable outside your home network, set up an encrypted connection (TLS) and set MOTHERPLANT_SESSION_COOKIE_SECURE=true.",
  // ── WP-182a: Texte, die bisher an der Uebersetzung vorbeiliefen ─────────────
  // Sie standen im JSX neben einem Ausdruck oder mehrzeilig in einem Knopf und
  // waren damit fuer `scripts/i18n_check.py` unsichtbar (Muster erweitert).
  "Status konnte nicht geladen werden:": "Status could not be loaded:",
  "Geräte konnten nicht geladen werden:": "Devices could not be loaded:",
  "Knoten konnten nicht geladen werden:": "Nodes could not be loaded:",
  "Versionen konnten nicht geladen werden:": "Versions could not be loaded:",
  "Quelle der Werte:": "Source of the values:",
  // Klima-Automatik / Phasenvorlage (WP-376b)
  "Regeln neu erstellen": "Recreate rules",
  "Mit einer Vorlage übernimmst du die Abfolge der Wachstumsphasen samt Zielwerten, Lichtplänen und Werteverläufen. Die Phasen werden dabei":
    "A template brings the sequence of growth phases along with targets, light schedules and value curves. The phases are",
  "Die Werte sind vorsichtig gewählt und für Grows ohne zusätzliche CO₂-Zufuhr gedacht. Nutze sie als Ausgangspunkt und passe sie bei Bedarf in der jeweiligen Phase an.":
    "The values are deliberately conservative and meant for grows without added CO₂. Use them as a starting point and adjust them per phase where needed.",
  "Dabei werden alle vorhandenen Phasen dieses Grows ersetzt.":
    "All existing phases of this grow are replaced.",
  // Alarme
  "Noch kein Alarm aufgetreten.": "No alert has occurred yet.",
  "Kein Alarm passt zur Suche.": "No alert matches the search.",
  "Kein offener Alarm.": "No open alert.",
  offen: "open",
  "— nicht zugestellt:": "— not delivered:",
  // Automationen und Geräte
  "Noch keine Regeln angelegt. Mit Regeln kannst du angeschlossene Geräte automatisch steuern. Dafür brauchst du mindestens ein eigenes Gerät.":
    "No rules yet. Rules let you control connected devices automatically. You need at least one device of your own for that.",
  "Jede Geräteänderung wird auf deine Sicherheitsgrenzen geprüft und protokolliert. Wird eine Änderung begrenzt oder blockiert, schützt die Anlage damit deine festgelegten Grenzen. Den Grund findest du oben.":
    "Every device change is checked against your safety limits and logged. When a change is capped or blocked, the installation is protecting the limits you set. The reason is shown above.",
  // Bilder und Kamera
  "Für diese Auswahl gibt es noch keine Aufnahmen. Unter Einstellungen kannst du Kameras und ihre Aufnahmepläne einrichten. Für automatische Aufnahmen ist ein Zeitplan nötig.":
    "There are no photos for this selection yet. Settings is where you set up cameras and their capture schedules. Automatic photos need a schedule.",
  "Als Videodatei herunterladen (MP4)": "Download as a video file (MP4)",
  "Tage zwischen den Aufnahmen.": "days between the photos.",
  // Verlauf und Vergleich
  "Die senkrechten Linien markieren Schaltvorgänge aus dem Protokoll. So kannst du nachvollziehen, wie sich eine Änderung auf die Messwerte ausgewirkt hat.":
    "The vertical lines mark switching events from the log. That lets you see how a change played out in the readings.",
  "Dieses Gerät ist bereits eingerichtet als": "This device is already set up as",
  "Ein erneuter Durchgang überschreibt seine Einstellungen.":
    "Another run overwrites its settings.",
  "Angeboten wird nur, was zu diesem Gerät passt. Ein unpassendes Abbild ergibt ein Gerät, das nicht startet.":
    "Only images that fit this device are offered. A mismatched image leaves a device that will not start.",
  "Muss sich von jedem anderen Knoten unterscheiden. Zwei Knoten mit derselben Kennung überschreiben sich gegenseitig, ohne Fehlermeldung.":
    "Must differ from every other node. Two nodes with the same id overwrite each other, without an error message.",
  "Zelt A": "Tent A",
  "Nur 2,4 GHz. Ein reines 5-GHz-Netz sieht der Knoten nicht.":
    "2.4 GHz only. A 5 GHz-only network is invisible to the node.",
  "Die IP-Adresse des Rechners, auf dem die Anlage läuft — so, wie ein Knoten im WLAN sie erreicht. Sie lässt sich nicht erraten: ein Knoten mit falscher Adresse sieht richtig eingerichtet aus und meldet sich nie.":
    "The IP address of the machine the installation runs on — as a node on the Wi-Fi reaches it. It cannot be guessed: a node with the wrong address looks correctly set up and never reports in.",
  "Den Takt bestimmt der Pi — die Anlage kann eine Kamera, die an einem anderen Rechner hängt, nicht auslösen. Diese Zahl geht in seine Konfiguration.":
    "The Pi sets the pace — this installation cannot trigger a camera attached to another machine. This number goes into its configuration.",
  "Von … bis, in Ortszeit. Über Mitternacht ist erlaubt (22:00 bis 06:00). Bei Licht aus entstehen sonst schwarze Bilder, die Platz und Bildauswertung kosten.":
    "From … to, in local time. Across midnight is allowed (22:00 to 06:00). With the lights off you would otherwise collect black frames that cost storage and skew image analysis.",
  "Temperatur und Luftfeuchte (DHT22)": "Temperature and humidity (DHT22)",
  "Temperatur und Luftfeuchte (SHT3x / M5Stack ENV II+III)":
    "Temperature and humidity (SHT3x / M5Stack ENV II+III)",
  "SDA und SCL — am Grove-Stecker des Atom Lite 26 und 32":
    "SDA and SCL — on the Atom Lite Grove connector, 26 and 32",
  "Nur GPIO 32 bis 39. An anderen Anschlüssen misst der Sensor am Schreibtisch und schweigt im Betrieb — der Knoten weist sie deshalb ab.":
    "GPIO 32 to 39 only. On other pins the sensor measures on the bench and goes silent in operation — which is why the node rejects them.",
  "Gewicht (Wägezelle am HX711)": "Weight (load cell on an HX711)",
  "Datenleitung (DOUT) des HX711.": "Data line (DOUT) of the HX711.",
  "Taktleitung (SCK). Muss ein Anschluss sein, der ausgeben kann — GPIO 34 bis 39 können das nicht.":
    "Clock line (SCK). Must be a pin that can drive an output — GPIO 34 to 39 cannot.",
  "Vier 50-kg-Halbbrücken gehören zu einer vollen Brücke verschaltet. Eine einzelne Zelle allein liefert keinen brauchbaren Wert.":
    "Four 50 kg half-bridges belong wired into one full bridge. A single cell on its own gives no usable value.",
  "Muss mit der Kennung des Geräts in der Anlage übereinstimmen, sonst gehen die Schaltbefehle ins Leere.":
    "Must match the device id in the installation, otherwise switching commands go nowhere.",
  "Schaltkanal hinzufügen": "Add a switching channel",
  "Zuletzt gemessen:": "Last measured:",
  "An der Luft": "In air",
  "Waage abgleichen": "Calibrate the scale",
  "Zuerst die leere Waage tarieren, dann ein Gewicht auflegen, dessen Masse du kennst. Ohne beides veröffentlicht der Knoten nichts — eine Zahl in Kilogramm sieht plausibel aus, auch wenn sie es nicht ist.":
    "First tare the empty scale, then put on a weight whose mass you know. Without both the node publishes nothing — a number in kilograms looks plausible even when it is not.",
  "Leer tarieren": "Tare empty",
  "Bekanntes Gewicht in kg": "Known weight in kg",
  "Gewicht liegt auf": "Weight is on the scale",
  // Firmware
  "Verwende nur Zahlen mit Punkten dazwischen, damit die Versionen vergleichbar bleiben.":
    "Use digits with dots between them so versions stay comparable.",
  "Update verfügbar:": "Update available:",
  "Wirklich entfernen": "Really remove",
  "Knoten entfernen": "Remove node",
  "Nimmt den Knoten nur aus dieser Liste. Meldet er sich wieder, erscheint er erneut — mit derselben Kennung.":
    "Only takes the node out of this list. If it reports in again it reappears — with the same id.",
  // Insights und Assistent
  "Geräte und Ausstattung, die du für mehrere Grows nutzt":
    "Devices and equipment you use across several grows",
  "Stromkosten werden automatisch berechnet. Du brauchst sie hier nicht einzutragen.":
    "Electricity costs are calculated automatically. You do not need to enter them here.",
  "Je Gerät": "By device",
  // Einrichtung
  "Automatikstufe 4: die Anlage schaltet selbst — aber nur Geräte, für die hier ein Bereich steht, und nur innerhalb davon.":
    "Automation level 4: the installation switches on its own — but only devices that have a range here, and only within it.",
  "Ab Automatikstufe 4 handelt die Anlage innerhalb dieser Bereiche selbst (§3). Bis dahin begrenzen sie nur, was Regeln und Freigaben schalten dürfen.":
    "From automation level 4 the installation acts within these ranges on its own (§3). Until then they only cap what rules and approvals may switch.",
  "Du kannst aus den installierten Benachrichtigungskanälen wählen. Vertrauliche Angaben wie Bot-Token und Webhook-URL werden nach dem Speichern nicht mehr angezeigt.":
    "You can choose from the notification channels that are installed. Confidential details such as bot tokens and webhook URLs are not shown again after saving.",
  "— so bleiben kritische Alarme leichter im Blick.":
    "— that keeps critical alerts easier to see.",
  "und ist standardmäßig": "and is by default",
  "Letzte Aufnahme fehlgeschlagen:": "Last capture failed:",
  "Was nicht enthalten ist": "What is not included",
  "% der Bildfläche überbelichtet": "% of the image overexposed",
  "% unterbelichtet": "% underexposed",
  "Du kannst diese Einstellungen auch über die Programmierschnittstelle (API) vornehmen. Die Dokumentation findest du unter":
    "You can also make these settings through the programming interface (API). The documentation is at",
  "Zur Übersicht deiner Anlage:": "To the overview of your installation:",
  // Zustaende — sie stehen als Wert in einer Tabelle und laufen ueber `<T>{…}</T>`,
  // darum sieht `i18n_check.py` sie nicht als Text im Code.
  "Zu hoch": "Too high",
  "Zu niedrig": "Too low",
  "Nicht aktuell": "Not current",
  "je Balken, älteste Werte links. Graue, flache Abschnitte markieren Zeiträume ohne Messwerte.":
    "per bar, oldest values on the left. Grey, flat sections mark periods without readings.",
  // Passwort
  Mindestens: "At least",
  "Zeichen. Wähle ein langes, schwer zu erratendes Passwort. Vermeide gängige Muster wie":
    "characters. Choose a long password that is hard to guess. Avoid common patterns such as",
  Noch: "Another",
  "Zeichen.": "characters.",
  // ── Saatgutprofil einem Grow zuordnen (WP-257) ─────────────────────────────
  Priorität: "Priority",
  niedrig: "low",
  hoch: "high",
  kritisch: "critical",

  // ── Automationen (fehlende Übersetzungen aus WP-164 ff) ─────────────────────
  "Ein Alarm bleibt aktiv, bis die Anlage erkennt, dass die Ursache nicht mehr besteht.":
    "An alert stays active until the system detects that the cause no longer exists.",
  "Suche nach Meldung oder Alarmtyp …": "Search messages or alert type …",
  Bis: "Until",
  "Wenn diese Messgröße": "If this quantity",
  "In dieser Zone": "In this zone",
  "Ohne Auswahl gilt der erste gefundene Wert.":
    "Without selection, the first found value applies.",
  "Beliebige Zone": "Any zone",
  "Reagiert auf": "Reacts to",
  "einen zu hohen Wert": "a reading that is too high",
  "einen zu niedrigen Wert": "a reading that is too low",
  "Art der Aktion": "Type of action",
  "Schalten (an/aus)": "Switch (on/off)",
  "Auf Prozentwert stellen": "Set to percent value",
  "Ein Gerät": "One device",
  "Alle Geräte einer Rolle": "All devices with this role",
  "Ziel-Gerät": "Target device",
  "Ziel-Rolle": "Target role",
  "Wirkt auf jedes Gerät mit dieser Rolle, unabhängig voneinander — auch auf eines, das später dazukommt.":
    "Affects each device with this role independently — including one added later.",
  "Getrennte Ein-/Ausschaltschwelle ist Pflicht — sonst flattert das Gerät um den Grenzwert.":
    "Separate on/off thresholds are required — otherwise the device chatters around the limit.",
  "Zweite Bedingung": "Second condition",
  "Bestimmt, wie die zweite Messgröße mit der ersten verknüpft wird.":
    "Determines how the second quantity combines with the first.",
  "Zusätzlich diese Messgröße verlangen": "Also require this quantity",
  Verknüpfung: "Link",
  "UND fürs Einschalten / ODER fürs Ausschalten": "AND to switch on / OR to switch off",
  "ODER fürs Einschalten / UND fürs Ausschalten": "OR to switch on / AND to switch off",
  "Und diese zweite Messgröße": "And this second quantity",
  "Getrennte Ein-/Ausschaltschwelle ist auch hier Pflicht.":
    "Separate on/off thresholds are required here too.",
  "Ausgang in %": "Output in %",
  Mindestpause: "Minimum interval",
  "Wartezeit vor erneutem Auslösen, in Sekunden.":
    "Wait time before triggering again, in seconds.",
  "Jetzt prüfen": "Check now",
  "Kein Ergebnis.": "No result.",
  "Würde jetzt nicht auslösen:": "Would not trigger now:",
  "Regel anlegen": "Create rule",
  "Für eine Regel wird mindestens ein eigenes Gerät gebraucht — lege eines unter":
    "A rule needs at least one device — create one under",
  "Für Vorschläge fehlt noch:": "For suggestions we still need:",
  "Ausgang %": "Output %",
  "— Sollwert kommt aus dem Wachstumsstadium, keine feste Schwelle zum Anpassen.":
    "— target comes from the growth stage, not a fixed threshold.",
  "Automatisierungs-Wizard": "Automation wizard",
  Niedrig: "Low",
  Normal: "Normal",
  Hoch: "High",
  Kritisch: "Critical",
  Auslöser: "Trigger",
  "Ein Messwert": "A reading",
  "Ein Uhrzeitfenster": "A time window",
  "Das Fenster darf über Mitternacht gehen, z. B. 22:00 bis 06:00.":
    "The window may span midnight, e.g. 22:00 to 06:00.",
  "Gerade im Zelt": "Just now in the tent",
  "Live-Ansicht": "Live view",
  "Live ansehen": "Watch live",
  "Von dieser Kamera kam gerade kein Live-Bild. Steckt sie noch am Rechner?":
    "This camera did not send a live image just now. Is it still plugged in?",
  "Live-Ansicht der Kamera": "Camera live view",
  "Ein Bild alle paar Sekunden, kein Video — die Kamera hängt an keiner schnelleren Leitung.":
    "One image every few seconds, not a video — the camera is not on a fast connection.",
  "Vollbild verlassen": "Exit fullscreen",
  Vollbild: "Fullscreen",
  Stopp: "Stop",
  "Zoom −": "Zoom −",
  "Zoom stopp": "Zoom stop",
  "Zoom +": "Zoom +",
  "Dimmbare Geräte": "Dimmable devices",
  "An/Aus-Geräte": "On/off devices",
  stillgelegt: "deactivated",
  Verringern: "Decrease",
  "Wert direkt eingeben": "Enter value directly",
  Erhöhen: "Increase",
  "Erfahrung deiner Anlage": "Your installation's experience",
  "AutoFlower hat aus": "AutoFlower has learned from",
  "bewerteten Geräteaktionen": "rated device actions",
  "belastbare Zusammenhänge gelernt.": "reliable connections.",
  "Grundlage:": "Basis:",
  Aktionen: "actions",
  "AutoFlower sammelt noch Erfahrung": "AutoFlower is still gathering experience",
  "von mindestens": "of at least",
  "Du musst nichts auslösen.": "You do not need to trigger anything.",
  "Details je gelernter Wirkung": "Details for each learned effect",
  Unsicherheit: "Uncertainty",
  Messungen: "Measurements",
  Einschätzung: "Assessment",
  Modellgewicht: "Model weight",
  Verfahren: "Method",
  "Erfahrung aus Protokoll neu berechnen": "Recalculate experience from log",
  "Neu:": "New:",
  "Verändert:": "Changed:",
  "Entfernt:": "Removed:",
  // ── Weitere fehlende Übersetzungen (Alerts, Insights, Nodes, Setup) ────────
  Deaktivieren: "Disable",
  Aktivieren: "Enable",
  Von: "From",
  Beenden: "Exit",
  "Zugangsdaten für den Broker": "Credentials for the broker",
  "Preis je kWh": "Price per kWh",
  "Leer lassen, um den Preis wieder zu entfernen.":
    "Leave empty to remove the price again.",
  "Sobald ein Sensor liefert, erscheinen seine aktuellen Werte hier.":
    "As soon as a sensor delivers, its current readings appear here.",
  Gezeigt: "Shown",
  "Sensor gemeldet": "Sensor reported",
  "Noch kein Verlauf": "No history yet",
  "Alle Geräte": "All devices",
  "Noch keine Geräte eingerichtet.": "No devices set up yet.",
  "Geräte einrichten": "Set up devices",
  "In diesem Zeitraum ist nichts passiert.": "Nothing happened in this period.",
  "Automatische und manuelle Ereignisse erscheinen hier mit ihrer Begründung.":
    "Automatic and manual events appear here with their reasons.",
  "Vollständiger Verlauf": "Full history",
  canopy: "canopy",
  "Am selben Knoten:": "On the same node:",
  "AC Infinity": "AC Infinity",
  "Eingerichtet für": "Set up for",
  "Verbindung funktioniert.": "Connection works.",
  "Verbindung fehlgeschlagen.": "Connection failed.",
  "E-Mail": "Email",
  "deine@email.de": "your@email.de",
  Aktualisieren: "Refresh",
  "Konto entfernen": "Remove account",
  "Controller anzeigen": "Show controllers",
  "Keine Controller in diesem Konto gefunden.": "No controllers found in this account.",
  online: "online",
  offline: "offline",
  "Ereignisse der Timeline": "Timeline events",
  "Suche nach Titel oder Notiz …": "Search title or note …",
  "Kein Ereignis passt zur Suche.": "No event matches the search.",
  "Keine Ereignisse in diesem Reiter.": "No events in this tab.",
  Alle: "All",
  Automatisiert: "Automated",
  "Von dir": "By you",
  "Lebenszeichen des liefernden Sensors": "Heartbeat from the delivering sensor",
  Steuerungsart: "Control type",
  "An/Aus (Relais, Steckdose, Schaltrelais)": "On/off (relay, socket, switch relay)",
  "Stufenlos regelbar (Dimmer, 0–100 %)": "Continuously adjustable (dimmer, 0–100%)",
  "Analog 0–10 V": "Analog 0–10 V",
  "Eigene Befehle": "Custom commands",
  // Backup: Zeitplan, USB-Stick, Wiederherstellung (WP-463)
  "Alarmieren, wenn ein Backup fehlschlägt": "Alert when a backup fails",
  "Der Alarm geht über dieselben Kanäle wie die übrigen Meldungen der Anlage (Mehr → Benachrichtigungen).":
    "The alert goes out through the same channels as the system's other alerts (More → Notifications).",
  Backup: "Backup",
  Zeitplan: "Schedule",
  Backups: "Backups",
  "USB-Stick": "USB stick",
  Wiederherstellen: "Restore",
  "Backup-Stand konnte nicht geladen werden:": "Could not load backup status:",
  "Die Sicherung konnte wegen eines internen Fehlers nicht erstellt werden. Bitte erneut versuchen; Details stehen im Serverprotokoll.":
    "The backup could not be created because of an internal error. Please try again; details are in the server log.",
  "AutoFlower sichert sich selbst — nach deinem Zeitplan, auf die interne Platte oder auf einen USB-Stick. Auf einer neuen Anlage spielst du ein Backup ein, und alles ist wieder da.":
    "AutoFlower backs itself up — on your schedule, to the internal disk or to a USB stick. On a new system you restore a backup and everything is back.",
  "Zeitplan und Ziel": "Schedule and destination",
  "Automatisch sichern": "Back up automatically",
  "Wie oft": "How often",
  Täglich: "Daily",
  Wöchentlich: "Weekly",
  "Alle paar Stunden": "Every few hours",
  "Eigener Zeitplan (Cron)": "Custom schedule (cron)",
  Uhrzeit: "Time of day",
  Wochentag: "Weekday",
  "Alle wie viele Stunden": "Every how many hours",
  "Zeitplan (Cron)": "Schedule (cron)",
  "Fünf Felder: Minute Stunde Tag Monat Wochentag — z. B. „30 2 * * 1-5“ = werktags 02:30.":
    "Five fields: minute hour day month weekday — e.g. “30 2 * * 1-5” = weekdays at 02:30.",
  "Zeitplan als Cron-Ausdruck:": "Schedule as cron expression:",
  Wohin: "Destination",
  "Interne Platte dieser Anlage": "Internal disk of this system",
  Kamerabilder: "Camera pictures",
  Speicherort: "Storage location",
  "Derselbe Stick kann auch Kamerabilder aufnehmen — eine Verwaltung für beides, hier auf dieser Seite. Steckt kein Stick, scheitert eine Aufnahme mit einem Grund statt sie woanders abzulegen.":
    "The same stick can also hold camera pictures — one place to manage both, right here. Without a stick plugged in, a capture fails with a reason instead of landing somewhere unexpected.",
  "Wie viele Backups behalten": "How many backups to keep",
  "Ältere werden automatisch gelöscht.": "Older ones are deleted automatically.",
  "Fotos mitsichern (macht das Backup deutlich größer)":
    "Include photos (makes the backup much larger)",
  "Ein FAT32-Stick nimmt keine Datei über 4 GB auf. Mit vielen Fotos kann ein verschlüsseltes Backup daran scheitern.":
    "A FAT32 stick cannot hold a file over 4 GB. With many photos an encrypted backup can fail because of that.",
  "Nächstes Backup:": "Next backup:",
  "Es gilt der Abstand aus der Konfiguration (kein Cron-Zeitplan gesetzt).":
    "The configured interval applies (no cron schedule set).",
  "Ziel:": "Destination:",
  "Jetzt sichern": "Back up now",
  "Backup erstellt.": "Backup created.",
  "Vorhandene Backups": "Existing backups",
  "Noch kein Backup am Ziel.": "No backup at the destination yet.",
  verschlüsselt: "encrypted",
  unverschlüsselt: "unencrypted",
  "Auf dem Gerät fehlen Werkzeuge:": "Tools missing on the device:",
  "Angeschlossene USB-Datenträger": "Connected USB drives",
  "Kein USB-Stick erkannt. Stecke einen am Gerät ein.":
    "No USB stick detected. Plug one into the device.",
  "Eingerichtet und bereit": "Set up and ready",
  frei: "free",
  "Eingerichtet, aber nicht eingehängt": "Set up, but not mounted",
  "Noch nicht für AutoFlower eingerichtet": "Not yet set up for AutoFlower",
  "Sicher entfernen": "Safely remove",
  Einhängen: "Mount",
  "Neu einrichten (formatieren)": "Set up again (format)",
  "Als Backup-Stick einrichten": "Set up as backup stick",
  "Achtung: Alle Daten auf diesem Stick werden gelöscht. Er wird mit FAT32 formatiert — so lässt er sich auch an jedem anderen Rechner lesen, etwa bei einem Notfall-Umzug.":
    "Warning: all data on this stick will be erased. It is formatted as FAT32 so any other computer can read it, e.g. during an emergency move.",
  "Zur Bestätigung „FORMATIEREN“ eintippen": "Type “FORMATIEREN” to confirm",
  "Jetzt formatieren": "Format now",
  Läuft: "Running",
  "Backup einspielen": "Restore a backup",
  "Ersetzt die gesamte Anlage: Geräte, Regeln, Grows, Messwerte, Benutzer und Einstellungen. Danach müssen sich alle neu anmelden. Nur die Nodes brauchen gegebenenfalls eine neue Zieladresse.":
    "Replaces the entire system: devices, rules, grows, measurements, users and settings. Everyone has to log in again afterwards. Only the nodes may need a new destination address.",
  "Grow(s) sind auf dieser Anlage vorhanden und gehen verloren.":
    "grow(s) exist on this system and will be lost.",
  "Kein Backup gefunden. Stecke den Backup-Stick ein oder lade unten eine Backup-Datei hoch.":
    "No backup found. Plug in the backup stick or upload a backup file below.",
  "Welches Backup": "Which backup",
  "Passphrase des Backups": "Backup passphrase",
  "Leer lassen, um die Passphrase dieser Anlage zu benutzen.":
    "Leave empty to use this system's passphrase.",
  "Die Passphrase, mit der das Backup verschlüsselt wurde.":
    "The passphrase the backup was encrypted with.",
  "Jetzt wiederherstellen": "Restore now",
  "Backup-Datei hochladen": "Upload backup file",
  "Für eine Anlage ohne USB-Stick (z. B. in der Cloud): die verschlüsselte Datei (…tar.gpg) und ihre …manifest.json vom Stick oder aus dem Backup-Ordner wählen. Bis 64 MB; größere Dateien gehören per scp in den Backup-Ordner (Handbuch, Abschnitt 10.3).":
    "For a system without a USB stick (e.g. in the cloud): choose the encrypted file (…tar.gpg) and its …manifest.json from the stick or the backup folder. Up to 64 MB; larger files belong in the backup folder via scp (manual, section 10.3).",
  "Zeitplan, USB-Stick, Aufbewahrung — und alles auf einer neuen Anlage wiederherstellen.":
    "Schedule, USB stick, retention — and restore everything on a new system.",
  Sonntag: "Sunday",
  Montag: "Monday",
  Dienstag: "Tuesday",
  Mittwoch: "Wednesday",
  Donnerstag: "Thursday",
  Freitag: "Friday",
  Samstag: "Saturday",
  "Bereiche des Backups": "Backup sections",
  "VPD für alle Klimaaktoren — Temperatur und Feuchte gemeinsam aus dem VPD-Ziel berechnet":
    "VPD for all climate actuators — temperature and humidity both derived from the VPD target",
  "Wonach Temperatur und Feuchte geregelt werden":
    "What temperature and humidity are controlled by",
  "Bei VPD weicht das tatsächliche Feuchteband vom eingetragenen Zielwert der Phase ab — es wird aus dem VPD-Ziel bei der aktuellen Temperatur zurückgerechnet. VPD für alle Klimaaktoren geht einen Schritt weiter: auch das Temperaturband wird aus demselben VPD-Ziel hergeleitet, dabei bleibt das Temperaturband dieser Phase die harte Grenze. Referenzgeräte ohne VPD-Rückrechnung (z. B. AC Infinity im Grundmodus) regeln stattdessen direkt auf die eingetragenen Bänder.":
    "With VPD, the actual humidity band deviates from the value entered for this growth stage — it is derived from the VPD target at the current temperature. VPD for all climate actuators goes a step further: the temperature band is also derived from the same VPD target, while this stage's temperature band remains the hard limit. Reference devices without VPD back-calculation (e.g. AC Infinity in its base mode) instead control directly on the entered bands.",
  "Diese Phase hat noch kein VPD-Ziel hinterlegt — bis dahin regelt diese Einstellung wie „Temperatur + Feuchte getrennt“, ohne Fehlermeldung.":
    "This growth stage has no VPD target configured yet — until then, this setting behaves like “Temperature + humidity separately”, without an error.",
};

interface Kontext {
  sprache: Sprache;
  setzeSprache: (sprache: Sprache) => void;
  t: (text: string) => string;
}

const SprachKontext = createContext<Kontext>({
  sprache: "de",
  setzeSprache: () => {},
  t: (text) => text,
});

/**
 * Der Sprachspeicher als externe Quelle.
 *
 * **`useSyncExternalStore` und nicht `useState` plus Effekt.** Der naive Weg — im Effekt
 * aus `localStorage` lesen und `setState` rufen — erzeugt eine zweite Renderrunde bei
 * jedem Seitenaufruf, und React lehnt ihn inzwischen ab
 * (`react-hooks/set-state-in-effect`). Dieser Hook ist genau fuer den Fall gebaut: eine
 * Quelle ausserhalb von React, die serverseitig anders aussieht als im Browser.
 *
 * `serverSnapshot` liefert `"de"`. Damit stimmt der vorgerenderte HTML immer mit dem
 * ersten Client-Render ueberein — ohne diese Trennung waere jede englische Sitzung ein
 * Hydration-Fehler, und React wirft dabei die ganze Seite weg.
 */
const zuhoerer = new Set<() => void>();

function abonniere(rueckruf: () => void): () => void {
  zuhoerer.add(rueckruf);
  // Auch auf Aenderungen in einem anderen Tab hoeren: zwei offene Fenster derselben
  // Anlage sollen nicht in verschiedenen Sprachen dastehen.
  window.addEventListener("storage", rueckruf);
  return () => {
    zuhoerer.delete(rueckruf);
    window.removeEventListener("storage", rueckruf);
  };
}

function lies(): Sprache {
  try {
    const gemerkt = window.localStorage.getItem(SPEICHER);
    if (gemerkt === "de" || gemerkt === "en") return gemerkt;
  } catch {
    // Privates Fenster, gesperrte Site-Daten: kein Grund, die Oberflaeche aufzugeben.
  }
  return navigator.language?.toLowerCase().startsWith("de") ? "de" : "en";
}

function serverSnapshot(): Sprache {
  return "de";
}

export function SprachProvider({ children }: { children: React.ReactNode }) {
  const sprache = useSyncExternalStore(abonniere, lies, serverSnapshot);

  // `<html lang>` nachziehen: Vorleseprogramme und die Rechtschreibpruefung des Browsers
  // richten sich danach, und ein englischer Text mit `lang="de"` wird vorgelesen, als
  // waere er deutsch.
  useEffect(() => {
    document.documentElement.lang = sprache;
  }, [sprache]);

  const setzeSprache = useCallback((neu: Sprache) => {
    try {
      window.localStorage.setItem(SPEICHER, neu);
    } catch {
      // Dann gilt sie eben nur bis zum Neuladen.
    }
    for (const rueckruf of zuhoerer) rueckruf();
  }, []);

  const wert = useMemo<Kontext>(
    () => ({
      sprache,
      setzeSprache,
      t: (text: string) => (sprache === "de" ? text : (EN[text] ?? text)),
    }),
    [sprache, setzeSprache],
  );

  return <SprachKontext.Provider value={wert}>{children}</SprachKontext.Provider>;
}

/**
 * Ein Text, der sich selbst übersetzt: `<T>Zielbereich der Phase</T>` (WP-135b).
 *
 * **Der Grund, warum es diese Komponente gibt und nicht nur `t()`.** Eine Übersetzung muss
 * sich beim Umschalten erneuern, und das heisst in React: die Stelle muss den Context
 * *lesen*. Mit `t()` braucht dazu jede umgebende Funktion ihren eigenen `useSprache()` —
 * bei rund fünfzig Komponenten in `setup/page.tsx` sind das fünfzig Einfügungen an genau
 * der richtigen Zeile, und jede davon kann danebengehen.
 *
 * `<T>` abonniert sich selbst. Damit ist das Übersetzen eines Textknotens eine rein
 * örtliche Änderung — sie hängt an nichts ausserhalb der Zeile, und ein Fehler dabei
 * bleibt eine Zeile gross.
 *
 * Für Attribute (`placeholder`, `title`) geht das nicht — dort steht eine Zeichenkette und
 * kein Knoten. Da bleibt `t()` samt Hook, aber das sind wenige Stellen.
 */
export function T({ children }: { children: string }) {
  const { t } = useSprache();
  return <>{t(children)}</>;
}

/** `const { t } = useSprache();` und dann `t("Überwachung")`. */
export function useSprache(): Kontext {
  return useContext(SprachKontext);
}
