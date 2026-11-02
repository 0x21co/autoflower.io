# ADR-0018 — Signiertes Firmware-Rollout: ECDSA statt Hand-Kryptografie, MQTT statt Poll

**Datum:** 2026-08-28 · **Status:** akzeptiert · **Spec:** §59 · **WP:** 039b

## Kontext

`Node.available_firmware` (WP-039a) macht ein neueres Release nur **sichtbar**. Das
tatsächliche Ausrollen fehlte noch: ein Weg, ein Update an einen konkreten Node zu schicken,
und eine Garantie, dass der Node nur echte, unveränderte Firmware vom Backend annimmt — ein
ESP32 mit offenem HTTP-Download ohne Prüfung würde jeden erreichbaren Server als Quelle
akzeptieren.

## Entscheidung: ECDSA (P-256) über `cryptography`, nicht hand-geschrieben

Anders als bei AWS SigV4 (ADR-0016, eine reine HMAC-Kette ohne Schlüsselpaar) ist eine
asymmetrische Signatur von Hand zu implementieren ein echtes Sicherheitsrisiko: ein Fehler in
der Punktarithmetik oder im Nonce kann den privaten Schlüssel aus veröffentlichten Signaturen
rekonstruierbar machen (siehe die bekannten PS3-/Bitcoin-Nonce-Wiederverwendungsfälle). Das ist
keine Fläche, auf der „erst messen, dann selbst schreiben" gilt.

Gemessen: `cryptography` kostet **15 MB** im Image — in derselben Grössenordnung wie
reportlab (8,7 MB, WP-036c, Basis-Image) und deutlich unter boto3 (32 MB, in ADR-0016
abgelehnt). Für den Funktionsumfang (ein Schlüsselpaar erzeugen, signieren, verifizieren) klein
genug fürs Basis-Image.

`scripts/firmware_key.sh` erzeugt das Schlüsselpaar über `openssl` (P-256), getrennt von der
TLS-CA (ADR-0017, `scripts/certs.sh`) — zwei verschiedene Fragen ("wer bin ich als Server"
vs. "wer hat dieses Firmware-Image erzeugt"), zwei verschiedene Schlüssel. Ein kompromittierter
TLS-Schlüssel soll keine gefälschte Firmware signieren können und umgekehrt.

## Entscheidung: die Signatur deckt den Digest, nicht die Datei

`sign_digest()` signiert die 32 Byte des SHA-256-Digests (`ec.ECDSA(Prehashed(SHA256()))`),
nicht die Binärdatei selbst noch einmal. Der MQTT-Befehl (`docs/MQTT.md`, „Firmware-Update")
trägt `sha256` und `signature` als Hex — der Node prüft die Signatur über den behaupteten
Digest, **bevor** er auch nur ein Byte über `url` anfragt (`firmware/esp32/src/ota.cpp`,
`VerifySignature`). Eine böswillige oder kompromittierte `url` kann damit höchstens verworfene
Bytes liefern, nie eine akzeptierte Fälschung: der tatsächlich heruntergeladene Strom wird
zusätzlich mit `mbedtls_sha256` mitgehasht und gegen denselben Digest geprüft, den die Signatur
bereits bezeugt hat.

## Entscheidung: roher unkomprimierter EC-Punkt (65 Byte) statt PEM auf dem Node

`public_key_raw_point()` liefert `0x04||X||Y` (`Encoding.X962`,
`PublicFormat.UncompressedPoint`) statt einer PEM-Datei. Ein PEM-Parser auf dem ESP32 wäre eine
weitere Fremdabhängigkeit für einen einzigen, fest verdrahteten Wert — `node_config.h.example`
trägt die 65 Byte direkt als `GM_FIRMWARE_PUBLIC_KEY`-Array, `mbedtls_ecp_point_read_binary`
lädt sie ohne Umweg. `GET /api/v1/firmware/signing-key` liefert beide Formen (`public_key_hex`
zum Eintragen, `public_key_pem` zur menschlichen Prüfung) — der Endpunkt ist bewusst ohne
Zugriffsschutz, weil ein öffentlicher Schlüssel per Definition öffentlich sein darf.

## Entscheidung: MQTT-Befehl mit expliziter Bezugsadresse, kein Poll

`POST /nodes/{node_id}/ota` (Rolle `admin`, wie das Registrieren eines Release) veröffentlicht
einen Befehl auf `grow/{grow}/node/{node_id}/ota` statt den Node selbst regelmässig nach neuer
Firmware fragen zu lassen. Ein Rollout ist eine bewusste, protokollierte Handlung (Spec §2:
jede automatische Aktion braucht eine Begründung) — kein Hintergrund-Polling, das unbemerkt
ein Update startet.

`Node` hat kein `grow_id` (anders als `Sensor`/`Device`), darum verlangt `OtaTriggerIn` `grow`
und `base_url` vom Aufrufer statt sie zu erraten: das Backend kennt weder seine eigene von
aussen erreichbare Adresse noch, zu welchem Grow ein Node im Einzelfall gehört.

`GET /firmware/releases/{id}/binary` ist bewusst ohne eigenen Zugriffsschutz — dieselbe
Haltung wie bei MQTT-Zugangsdaten für Nodes (ADR-0008): die Sicherheitsgarantie ist die
Signatur, nicht der Transportweg. Ein zweiter Token nur für diesen Download wäre zusätzliche
Komplexität ohne zusätzlichen Schutz, den die Signatur nicht schon böte.

## Entscheidung: Flash-Sicherheit über `Update.end()`-Semantik, kein Scratch-Partition

`Apply()` ruft `Update.begin()` erst **nach** bestandener Signaturprüfung, schreibt streamend
(kein voller Kopiepuffer im RAM), und ruft `Update.end()` nur nach vollständigem Download **und**
bestätigter Prüfsumme auf. Jeder Fehlerpfad davor endet in `Update.abort()` oder einem blossen
`return` vor `Update.begin()`. Die ESP32-OTA-Partitionierung markiert eine Firmware erst mit
`Update.end()` als bootfähig — ein gescheitertes Update lässt die aktuell laufende Firmware
unangetastet, ohne dass eine eigene Scratch-Partition nötig wäre.

## Grenzen, ausdrücklich benannt

- Kein automatisches Rollback nach einem fehlgeschlagenen **Boot** der neuen Firmware (kein
  Watchdog-gestütztes „zurück zur vorigen Partition, wenn der neue Start nicht durchläuft").
  Diese Fassung deckt nur den Fehlerfall **während** des Updates ab. Ein Boot-Rollback wäre eine
  eigene Erweiterung (`esp_ota_mark_app_valid_cancel_rollback` o. ä.), wenn der Bedarf entsteht.
- `src/ota.cpp` ist wie der Rest von `src/` nur kompilierbar geprüft (ADR-0014), nicht nativ
  getestet — `mbedtls` und `Update`/`HTTPClient` sind ESP32-Silizium. Die reine Parsing-Logik
  (`ParseOtaCommand`, `core/mqtt_codec.cpp`) ist nativ getestet.
- Kein Rollout an mehrere Nodes gleichzeitig — `POST /nodes/{id}/ota` nimmt genau einen Node.
  Eine Mehrfachauswahl wäre eine eigene Erweiterung der API, keine Änderung an diesem Vertrag.

## Konsequenzen

- Ein Release ohne konfigurierten Signierschlüssel entsteht nicht (503 bei
  `POST /firmware/releases`) — dieselbe Haltung wie bei der Verschlüsselungspflicht für
  S3-Backups (ADR-0016): kein Ausnahme-Schalter.
- Ändert sich der Signierschlüssel, nehmen alle Nodes mit dem alten `GM_FIRMWARE_PUBLIC_KEY`
  kein Update mehr an, bis der Wert in `node_config.h` nachgezogen ist. Das ist beabsichtigt,
  nicht ein zu behebender Fehler.
