# ADR-0016 — Remote backup target: own S3 client, no boto3

**Date:** 2026-08-28 · **Status:** accepted · **Spec:** §65 · **WP:** 037c2

## Context

WP-037c (NAS, ADR-0012) already covers a remote target via a plain directory mount.
S3 is the second way named in Spec §65 and needs a decision: a
dependency (`boto3`) or a self-written, slim client over `httpx` (which already
sits in the image) with its own AWS Signature Version 4 signing.

The same question as with ffmpeg (ADR-0010) and `pg_dump` (ADR-0012): measure first.

## Decision

**Our own client (`backend/core/s3.py`), no `boto3`.**

Measured: `boto3` + `botocore` together cost **32 MB** in the image. That lies between
reportlab (8.7 MB, WP-036c, part of the base image) and pyarrow (197 MB, WP-036b, optional
with a 503 response), but AWS Signature Version 4 is a clearly documented, manageable
algorithm (canonical request → string to sign → HMAC chain → signature), and only
three HTTP methods are needed: upload an object, download, list under a prefix.
No multipart upload, no bucket management, no IAM. For this narrow slice, 32 MB for a
library whose largest part (EC2, Lambda, IAM, hundreds of
other services) is never used is the wrong trade.

It thereby also works against S3-compatible providers (MinIO, Backblaze B2, Hetzner Object
Storage) via an endpoint of their own: the same client, just a different host.

**The signature is verified against the AWS documentation, not against an example
typed from memory.** Reproducing a "well-known" AWS test example by heart would be exactly
the kind of unsubstantiated claim this project avoids. Instead, every test in
`tests/test_s3_signing.py` recomputes the expected signature **independently** from the formulas
fixed in the AWS documentation (raw `hashlib`/`hmac` calls, not the same functions as
`core/s3.py`). That uncovered a real bug: header names must go into the
canonical form in lowercase, and the first version did not do that; a `Content-Length` header would have
made every real S3 request fail with a wrong signature. A second finding: `httpx.AsyncClient`
accepts no synchronous file object as streaming content (`RuntimeError` only at runtime,
not at writing time); fixed with an async generator over file blocks.

## Two further decisions, both justified by §65 itself

**Only encrypted backups leave the house.** `upload_if_configured`
(`core/backup_remote.py`) refuses to upload an unencrypted backup, without an
exception switch. A backup that leaves the installation is outside your own control;
"this time without encryption" is not an option that is offered.

**The cost cap is mandatory as soon as a bucket is set.** `S3Target.from_settings`
refuses the configuration with a clear error message if `MOTHERPLANT_BACKUP_S3_BUCKET`
is set but `MOTHERPLANT_BACKUP_S3_MAX_MONTHLY_GB` is missing: better an error at startup than
a bill at the end of the month that nobody expected. What is counted is the **actual** size
of the objects in the bucket under the current month prefix (`{prefix}/{YYYY-MM}/`), not a
counter in the process that does not survive a restart, the same attitude as
`ImageStore.used_bytes()`.

## Limits, named explicitly

- No multipart upload. A single `PUT` works up to 5 GB (S3 limit); larger
  backups (many images, ADR-0009) are not covered by this version and need an
  extension of their own if the need arises.
- No lifecycle/cleanup rule in the bucket itself; `backup_keep` (WP-037b) cleans up only
  locally. Old objects in the bucket stay until the operator removes them or sets up a
  bucket lifecycle rule.
- This client has **not** been tested live against a real S3-compatible server (e.g. MinIO),
  only against the AWS documentation (signature) and against a simulated transport
  (upload/cap/error logic). Before first real use: try `backup_cli.py fetch-s3` and a
  real upload against the configured target by hand.

## Consequences

- Whoever extends the client (multipart, lifecycle) first writes a test against the
  AWS documentation, not against an example from memory.
- `backup_cli.py fetch-s3 --key … --target …` downloads an object; `check-encrypted` and
  `restore` then work unchanged on the local path: no second restore path.
