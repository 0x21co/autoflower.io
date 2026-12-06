# ADR-0018 — Signed firmware rollout: ECDSA instead of hand-rolled cryptography, MQTT instead of polling

**Date:** 2026-08-28 · **Status:** accepted · **Spec:** §59 · **WP:** 039b

## Context

`Node.available_firmware` (WP-039a) only makes a newer release **visible**. The actual
rollout was still missing: a way to send an update to a specific node,
and a guarantee that the node accepts only genuine, unmodified firmware from the backend; an
ESP32 with an open HTTP download without verification would accept any reachable server as a source.

## Decision: ECDSA (P-256) via `cryptography`, not hand-written

Unlike AWS SigV4 (ADR-0016, a pure HMAC chain without a key pair), implementing an
asymmetric signature by hand is a real security risk: an error in
the point arithmetic or in the nonce can make the private key reconstructible from published
signatures (see the known PS3/Bitcoin nonce-reuse cases). That is
no area where "measure first, then write it yourself" applies.

Measured: `cryptography` costs **15 MB** in the image, the same order of magnitude as
reportlab (8.7 MB, WP-036c, base image) and clearly below boto3 (32 MB, rejected in ADR-0016).
For the functionality (generate a key pair, sign, verify) small
enough for the base image.

`scripts/firmware_key.sh` generates the key pair via `openssl` (P-256), separate from the
TLS CA (ADR-0017, `scripts/certs.sh`): two different questions ("who am I as a server"
vs. "who produced this firmware image"), two different keys. A compromised
TLS key must not be able to sign forged firmware, and vice versa.

## Decision: the signature covers the digest, not the file

`sign_digest()` signs the 32 bytes of the SHA-256 digest (`ec.ECDSA(Prehashed(SHA256()))`),
not the binary file itself again. The MQTT command (`docs/MQTT.md`, "Firmware update")
carries `sha256` and `signature` as hex; the node verifies the signature over the claimed
digest **before** it requests even one byte via `url` (`firmware/esp32/src/ota.cpp`,
`VerifySignature`). A malicious or compromised `url` can thereby at most deliver
rejected bytes, never an accepted forgery: the stream actually downloaded
is additionally hashed along with `mbedtls_sha256` and checked against the same digest that the signature
has already attested.

## Decision: raw uncompressed EC point (65 bytes) instead of PEM on the node

`public_key_raw_point()` delivers `0x04||X||Y` (`Encoding.X962`,
`PublicFormat.UncompressedPoint`) instead of a PEM file. A PEM parser on the ESP32 would be
another third-party dependency for a single, hard-wired value; `node_config.h.example`
carries the 65 bytes directly as a `GM_FIRMWARE_PUBLIC_KEY` array, and `mbedtls_ecp_point_read_binary`
loads them without a detour. `GET /api/v1/firmware/signing-key` delivers both forms (`public_key_hex`
for entering, `public_key_pem` for human inspection); the endpoint is deliberately without
access protection because a public key may by definition be public.

## Decision: MQTT command with explicit source address, no polling

`POST /nodes/{node_id}/ota` (role `admin`, like registering a release) publishes
a command on `grow/{grow}/node/{node_id}/ota` instead of letting the node itself regularly ask
for new firmware. A rollout is a deliberate, logged action (Spec §2:
every automatic action needs a reason), not background polling that unnoticed
starts an update.

`Node` has no `grow_id` (unlike `Sensor`/`Device`), so `OtaTriggerIn` requires `grow`
and `base_url` from the caller instead of guessing them: the backend knows neither its own address reachable
from outside nor which grow a node belongs to in an individual case.

`GET /firmware/releases/{id}/binary` is deliberately without access protection of its own, the same
attitude as with MQTT credentials for nodes (ADR-0008): the security guarantee is the
signature, not the transport path. A second token just for this download would be additional
complexity without additional protection that the signature does not already offer.

## Decision: flash safety via `Update.end()` semantics, no scratch partition

`Apply()` calls `Update.begin()` only **after** the signature check has passed, writes streaming
(no full copy buffer in RAM), and calls `Update.end()` only after a complete download **and**
a confirmed checksum. Every error path before that ends in `Update.abort()` or a mere
`return` before `Update.begin()`. The ESP32 OTA partitioning marks a firmware as bootable only
with `Update.end()`: a failed update leaves the currently running firmware
untouched without needing a scratch partition of its own.

## Limits, named explicitly

- No automatic rollback after a failed **boot** of the new firmware (no
  watchdog-assisted "back to the previous partition if the new start does not complete").
  This version covers only the error case **during** the update. A boot rollback would be an
  extension of its own (`esp_ota_mark_app_valid_cancel_rollback` or similar) if the need arises.
- `src/ota.cpp`, like the rest of `src/`, is checked only for compilability (ADR-0014), not natively
  tested: `mbedtls` and `Update`/`HTTPClient` are ESP32 silicon. The pure parsing logic
  (`ParseOtaCommand`, `core/mqtt_codec.cpp`) is natively tested.
- No rollout to several nodes at once; `POST /nodes/{id}/ota` takes exactly one node.
  A multi-selection would be an extension of the API of its own, not a change to this contract.

## Consequences

- A release without a configured signing key is not created (503 on
  `POST /firmware/releases`), the same attitude as with the encryption requirement for
  S3 backups (ADR-0016): no exception switch.
- If the signing key changes, all nodes with the old `GM_FIRMWARE_PUBLIC_KEY`
  accept no update until the value in `node_config.h` is updated. That is intended,
  not an error to be fixed.
