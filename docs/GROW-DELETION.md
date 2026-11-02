# Alte Grows löschen

1. **Mehr → Grows verwalten** öffnen und den gewünschten Grow auswählen.
2. Einen noch laufenden Grow zuerst abschließen oder abbrechen. Dies allein löscht nichts.
3. Den Löschumfang prüfen und den vollständigen Grow-Namen eingeben.
4. **Grow mit allen Daten endgültig löschen** wählen. Bei aktivierter Anmeldung ist dafür
   mindestens die Admin-Rolle nötig. Noch eingeschaltete zugeordnete Geräte müssen
   zuvor über die vorhandene Gerätesteuerung ausgeschaltet werden.

Die Löschung umfasst Zonen, Phasen, Timeline, Bilder inklusive tatsächlicher Dateien,
Bildanalysen, Messwerte, berechnete Werte, gespeicherte Minuten-/Stundenwerte,
Alarme, Audit-Protokolle, Insights, Empfehlungen, Gerätewirkungsmodelle,
Automationen, grow-spezifische Benachrichtigungen und Kosten-/Geräteverläufe.
Verweise anderer Grows auf den gelöschten Vergleichs-Grow werden gelöst.

Sensoren, Kameras und Geräte bleiben als wiederverwendbare Hardware erhalten,
werden deaktiviert und von Grow und Zone gelöst. Gemeinsame Nodes, Sensor-Typen,
Vorlagen, Profile, Benutzer und globale Einstellungen werden nicht gelöscht.
Die Historie anderer Grows wird anhand ihrer Grow-ID geschützt, auch bei gemeinsam
verwendeter Hardware. Die vorhandene alte DELETE-API mit Historienwarnung bleibt
kompatibel; die neue vollständige Bereinigung erfolgt ausschließlich über `/purge`.

## Sensor im nächsten Grow verwenden

Den neuen Grow in **Mehr → Sensoren & Kameras** auswählen. Unter **Vorhandenen Sensor
übernehmen** einen unzugeordneten Sensor wählen und **Diesem Grow zuweisen** anklicken.
Der Sensor wird aktiviert. ID, Node-Zuordnung, externer Schlüssel und Kalibrierung
bleiben bestehen. Eine Zone des neuen Grows lässt sich anschließend über Bearbeiten
setzen. Alte Messwerte werden beim Wiederzuordnen nicht in den neuen Grow umgeschrieben.

## Grenzen und Wiederholung

Bereits versendete Nachrichten, heruntergeladene Dateien und vorhandene Backups
liegen außerhalb der laufenden Anwendung und werden nicht verändert. Ein Restore
kann deshalb einen zuvor gelöschten Grow wiederbringen. Server-Betriebslogs werden
nicht nachträglich umgeschrieben. Das ist keine sichere physische Löschung von
Datenträgersektoren.

Die Datenbank-Bereinigung ist eine Transaktion. Vor dem Commit wird unter
`MEDIA_ROOT/.grow-deletions/<grow-id>.json` ein Dateiauftrag atomar abgelegt. Nach dem
Commit werden ausschließlich die darin genannten, auf den Medienordner begrenzten
Dateien entfernt. Leere Datumsordner werden ebenfalls aufgeräumt. Fehlende Dateien
sind kein Fehler. Ein Fehlschlag bleibt als Auftrag erhalten; die Antwort meldet
`media_cleanup_pending=true`, und die Hintergrundprüfung versucht es erneut.
Solange der Grow noch existiert (z.B. nach einem Rollback), entfernt diese Prüfung
keine Dateien. Die Aufträge werden nicht als verwaiste Bilder angezeigt.

Die sechs Continuous Aggregates werden grow-spezifisch über ihre von Timescale
ermittelten Materialisierungstabellen bereinigt. Kein vollständiger Refresh: Dieser
könnte Aggregate anderer Grows verlieren, deren Rohdaten bereits nach fünf Jahren
abgelaufen sind. Dieser Timescale-spezifische Weg ist durch einen Integrationstest
mit echten materialisierten und komprimierten Chunks abgesichert; bei einem
Timescale-Upgrade ist dieser Test eine erforderliche Regression.

## API und Prüfung

- `GET /api/v1/grows/{id}/deletion`: Datensatzzahlen und Löschbarkeit.
- `POST /api/v1/grows/{id}/purge`: JSON `{"confirmation": "exakter Grow-Name"}`.
- `PATCH /api/v1/sensors/{id}`: `grow_id`, optional `zone_id`, `enabled`.
  Unbekannte Grows und fremde Zonen werden abgelehnt; beim Grow-Wechsel wird die
  alte Zone ohne explizite neue Angabe entfernt.
- `tests/test_grow_purge.py`: Namens-/Statusschutz, Isolation, Audit/Alarme/Bilder,
  Sensorerhaltung/-zuordnung, komprimierte Aggregate, Dateifehler mit Wiederholung,
  Vorbereitungsfehler, Rollback-Schutz und verweigerter Operator-Zugriff.

Seit UX-023 erfolgt das Deployment auf `main` mit `scripts/update.sh` inklusive
regulärer Sicherung. Keine Migration nötig. Die Übernahme nach main wurde ausdrücklich
vom Benutzer freigegeben.
