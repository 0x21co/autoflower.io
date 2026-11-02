# MQTT-Schnittstelle

Verbindliches Topic- und Nutzlastformat zwischen Grow Nodes und Hub (Spec §6, §45).

Grundlage ist das Beispiel aus Spec §45. Was dort offen bleibt — Nutzlastformat, QoS,
Retained-Flag, Verfügbarkeitsmeldung — ist hier festgelegt. Nodes und Hub müssen sich
auf **dieses** Dokument beziehen, nicht auf den Code.

## Topic-Baum

Die Wurzel ist konfigurierbar (`MOTHERPLANT_MQTT_BASE_TOPIC`, Standard `grow`).

```
grow/{grow}/node/{source}/{quantity}        Messwert            Node → Hub
grow/{grow}/node/{source}/status            Heartbeat           Node → Hub
grow/{grow}/node/{source}/available         Verfügbarkeit       Node → Hub  (retained, LWT)
grow/{grow}/node/{node_id}/ota              Firmware-Update     Hub  → Node

grow/{grow}/device/{device}/state           Gerätezustand       Node → Hub  (retained)
grow/{grow}/device/{device}/available       Verfügbarkeit       Node → Hub  (retained, LWT)
grow/{grow}/device/{device}/set             Schaltbefehl        Hub  → Node

grow/{grow}/hub/status                      Hub-Heartbeat       Hub  → Nodes (retained)
```

### `{grow}`

Die **laufende Nummer** des Grows, dreistellig mit führenden Nullen: `001`. So steht
es in Spec §45, und eine Nummer ist auf einem ESP32 leichter zu konfigurieren als eine
UUID. Die vollständige UUID wird ebenfalls akzeptiert — praktisch beim Debuggen.

**Umzug in ein neues Grow:** Sendet ein Node noch unter dem Grow-Segment eines früheren Grows, wird der
Wert trotzdem dem Sensor zugeordnet, wenn Quelle (Node-ID oder Zonenschlüssel) und Größe genau einen Sensor
treffen. Bei mehreren Treffern bleibt der Wert unzugeordnet (`unresolved`). Das Topic sollte trotzdem
irgendwann auf das neue Grow umgestellt werden.

### `{source}`

Der Ursprung eines Messwerts. Aufgelöst wird in dieser Reihenfolge:

1. ein Node mit dieser ID (`node-01`)
2. eine Zone mit diesem Schlüssel im angegebenen Grow (`canopy`)

Damit funktioniert sowohl `grow/001/node/node-01/temperature` als auch
`grow/001/node/canopy/temperature` — Letzteres ist die Form aus Spec §45.

### `{quantity}` und `{device}`

`{quantity}` ist die ID eines Sensor-Typs (`temperature`, `humidity`, `co2`), also ein
Datenbankeintrag, keine feste Liste (Spec §7). `{device}` ist die Geräte-ID aus der
Device Registry (`exhaust-main`, Spec §10).

## Nutzlasten

### Messwert

Zwei Formen sind erlaubt. Ein kleiner Node darf die einfache benutzen:

```
25.4
```

Die vollständige Form entspricht Spec §14 und wird bevorzugt, weil sie den Zeitpunkt
der Messung mitbringt statt der Empfangszeit:

```json
{
  "value": 25.4,
  "timestamp": "2026-09-14T14:42:17Z",
  "unit": "celsius",
  "quality": 0.98
}
```

`unit` ist optional, wird aber geprüft: weicht sie von der Einheit des Sensor-Typs ab,
wird der Wert **abgelehnt**. Ein in Fahrenheit gesendeter Wert als Celsius gespeichert
wäre später nicht mehr erkennbar.

Mehrere Werte in einer Nachricht sind ebenfalls erlaubt — bei zwanzig Sensoren an
einem Node sind zwanzig Einzelnachrichten Verschwendung:

```json
{
  "timestamp": "2026-09-14T14:42:17Z",
  "measurements": { "temperature": 25.4, "humidity": 57.8, "co2": 618 }
}
```

Dann lautet das Topic `grow/001/node/canopy` ohne `{quantity}`.

### Gerätezustand

```json
{ "power": true, "output": 47.0, "power_w": 40.1 }
```

`retained`, damit der Hub nach einem Neustart den Zustand kennt, ohne zu schalten.

### Schaltbefehl

```json
{ "power": true, "output": 55.0 }
```

Kurzformen für einfache Firmware: `55` (Prozent), `"ON"`, `"OFF"`.

Der Node **muss** nach Ausführung `.../state` veröffentlichen. Der Hub wartet auf diese
Bestätigung und meldet einen Timeout als `DeviceUnavailableError` — ein Befehl ohne
Rückmeldung gilt nicht als ausgeführt.

### Firmware-Update

```json
{
  "version": "1.5.0",
  "url": "http://192.168.1.50:8000/api/v1/firmware/releases/<id>/binary",
  "sha256": "<64 Hex-Zeichen>",
  "signature": "<DER-Signatur, Hex>"
}
```

Ausgelöst über `POST /nodes/{node_id}/ota` (WP-039b, ADR-0018), nicht automatisch: ein
Rollout ist eine bewusste Handlung, kein Nebeneffekt eines registrierten Release. Anders
als beim Schaltbefehl steht hier `{node_id}` im Topic statt `{source}` — ein Update ist
an genau eine Firmware-Installation gerichtet, nicht an eine Zone.

`sha256` und `signature` beziehen sich auf dieselbe Prüfsumme: `signature` ist die
ECDSA-Signatur (P-256, DER) über den rohen 32-Byte-Digest, den `sha256` als Hex trägt —
nicht über die Binärdatei noch einmal. Der Node prüft die Signatur **vor** jedem
Byte Download; ohne gültige Signatur wird `url` nie angefragt
(`firmware/esp32/src/ota.cpp`). Der öffentliche Schlüssel dafür steht seit WP-166a im NVS
des Nodes (`SET ota.public_key <hex>`, `node_config.h` liefert nur eine Vorbelegung) —
`GET /api/v1/firmware/signing-key` liefert ihn als `public_key_hex`. **Ein Node ohne
Schlüssel lehnt das Update ausdrücklich ab**, statt es kommentarlos zu verwerfen: sonst sähe
ein Rollout, der einen Node überspringt, nach einem Netzproblem aus.

Kein `retained`: ein später verbundener Node soll nicht rückwirkend ein Update
bekommen, das für einen bestimmten Moment gedacht war.

### Verfügbarkeit und Heartbeat

`.../available` trägt `online` oder `offline`, `retained`, und ist als **Last Will**
der Node-Verbindung eingetragen. Bricht die Verbindung weg, setzt der Broker das Topic
selbst auf `offline`.

`.../status` ist der periodische Heartbeat des Nodes:

```json
{ "uptime_s": 84213, "firmware": "1.4.3", "rssi": -61, "free_heap": 142000 }
```

Bleibt er länger als `Node.heartbeat_timeout_s` aus (Standard 60 s), gilt der Node als
offline (Spec §37).

**Diese beiden Topics sind gleichzeitig die Anmeldung.** Ein Node, den der Hub noch
nicht kennt, wird beim ersten `.../status` oder `.../available` angelegt
(`_handle_node_meta` in `backend/devices/telemetry.py`) und erscheint danach in
`GET /nodes`. Es gibt keinen anderen Weg — insbesondere kein `POST /nodes`; die
Hardware ist die Wahrheit über ihre eigene Existenz. Bevor ein Node sich gemeldet hat,
kann kein Sensor auf ihn verweisen: `POST /sensors` lehnt einen unbekannten
`node_id` ab.

`grow/{grow}/hub/status` ist die Gegenrichtung: der Hub meldet sich periodisch. Bleibt
er aus, fährt der Node sein lokales Fallback-Profil (Spec §36) — das ist die einzige
Sicherung, die auch bei einem Ausfall des Hubs noch greift.

## QoS und Retained

| Topic | QoS | Retained | Begründung |
|-------|-----|----------|------------|
| Messwert | 0 | nein | Bei 10-Sekunden-Takt ist ein verlorener Wert unkritisch. QoS 1 würde den Verkehr verdoppeln und den Broker auf einem Pi belasten. |
| Gerätezustand | 1 | **ja** | Der Hub muss den Zustand nach einem Neustart kennen, ohne zu schalten. |
| Schaltbefehl | 1 | **nein** | Muss ankommen. Retained wäre gefährlich: ein Node würde beim Verbinden den letzten Befehl erneut ausführen — womöglich Tage später. |
| Verfügbarkeit | 1 | **ja** | Muss den aktuellen Stand tragen, auch für einen später verbundenen Hub. |
| Heartbeat | 0 | nein | Der nächste kommt gleich. |
| Firmware-Update | 1 | **nein** | Muss ankommen — dieselbe Begründung wie beim Schaltbefehl. Retained hätte hier eine schärfere Folge: ein neu verbundener Node würde ein Update erneut ausführen, das er längst installiert hat. |

## Node-Discovery

Ein unbekannter Node, der veröffentlicht, wird als `Node` mit Status `offline`
angelegt und löst ein Event aus. **Geräte werden nicht automatisch registriert** —
Spec §10 verlangt eine bewusste Registrierung mit Grenzen und Zone. Der Hub kann sie
vorschlagen, anlegen muss der Benutzer.

Sensoren werden ebenfalls nicht automatisch angelegt. Ein Messwert ohne passenden
Sensor wird mit dem Grund `unknown_sensor` abgelehnt und gezählt — sichtbar, nicht
stillschweigend verworfen.

## Sicherheit

Für die Entwicklung läuft der Broker offen (`allow_anonymous true`) — eine Entscheidung,
damit eine frische Installation nach dem ersten `docker compose up` funktioniert (ADR-0001).

Im Betrieb gilt Spec §58, und zwei der drei Teile stehen:

* **Benutzer und Passwort** (WP-038b): `MQTT_PASSWORD` setzen, dann lehnt der Broker anonyme
  Verbindungen ab und der Hub meldet sich mit denselben Werten an.
* **TLS** (WP-038c1): `scripts/certs.sh` erzeugt eine eigene CA und ein Serverzertifikat;
  liegen die Dateien in `certs/`, bietet der Broker **8883 zusätzlich zu 1883** an. Der Hub
  wird mit `MQTT_TLS=8883` umgestellt. Anleitung in
  [`DEVELOPMENT.md`](DEVELOPMENT.md#mqtt-über-tls-wp-038c1) — **die Nodes müssen die CA
  vorher kennen**, sonst schweigen sie nach der Umstellung.
* **Ein Token pro Node** gilt bislang nur für den HTTP-Ingest (ADR-0008). Über MQTT weist sich
  ein Node mit den Broker-Zugangsdaten aus, nicht mit seinem eigenen Token; `Node.token_hash`
  ist dafür vorgesehen, aber nicht angeschlossen.

## Beispiel

Ein Node im Canopy veröffentlicht alle zehn Sekunden:

```
grow/001/node/canopy           {"measurements":{"temperature":25.4,"humidity":57.8}}
grow/001/node/canopy/status    {"uptime_s":84213,"firmware":"1.4.3","rssi":-61}
```

Der Hub schaltet die Abluft:

```
grow/001/device/exhaust-main/set     {"power":true,"output":55.0}
```

Der Node bestätigt:

```
grow/001/device/exhaust-main/state   {"power":true,"output":55.0,"power_w":48.2}
```
