# ADR-0009 — Images live in the file system, the database says which ones exist

**Date:** 2026-08-27 · **Status:** accepted · **Spec:** §26, §27, §41, §64

## Context

Spec §26 demands cameras, regular captures, a daily reference image, timelapse
and the comparison of two days. Spec §27 later builds computer vision on top of that. All of it
needs the same foundation: a place for images.

The volume helps decide the question. "Capture every 10 minutes" from §26 is, with
eight hours of recording, around 50 images a day; a 90-day grow thus comes to
about 4,500 images, at an hourly rhythm around 2,000. At 2 MB per image that is 4–9 GB per
grow. That is not a side quantity but, after a short runtime, the largest part of the
installation.

The target deployment is a Raspberry-Pi-class box (ADR-0001), local first, unattended.
What is laborious there does not get done.

Three possibilities:

**A: Blobs in PostgreSQL (`bytea` or large objects).** One storage location, one
backup, no orphans, transactions enclose image and row. The price: `pg_dump`
moves 4–9 GB, a restore touches every image, and the write-ahead log writes every
image twice. On an SD card that is the difference between a backup someone
makes and one nobody makes. In addition there is a practical obstacle: ffmpeg
reads image sequences as files. For every timelapse, thousands of blobs would first have to be
written out; the advantage "one storage location" ends exactly where the
function begins.

**B: Object storage (S3 or compatible).** The usual route in the cloud and the wrong one here: it
requires a service nobody maintains, or an account on the internet. Local
first (§1) means the core function runs without internet. Remains an option for a later
cloud plan, not for the foundation.

**C: Files in a volume, metadata in the database.**

## Decision

**C.** Images are stored as files under `MOTHERPLANT_MEDIA_ROOT` (default `/data/media`,
a named volume in the Compose stack). The database holds one row per image with
capture time, grow, zone, camera, kind, format, size and **relative** path.

The path is relative so that moving the volume is not a database update.

### The database row is the truth about what exists

That is the rule everything else follows from. A file without a row is garbage; a row
without a file is a broken image. Whoever lists images reads the database, never the
directory. A directory listing as the truth would have meant that a
half-written image counts as present.

### The price is paid, not argued away

The real objection to C is that two things can drift apart. That is the
task, not a reason not to do it:

1. **When writing, first the file, then the row.** If the row fails, the
   file just written is removed. If it stays, it is garbage and is found as an
   orphan, never an image that counts as present and is not there.
2. **When deleting, first the row, then the file.** If the file fails, it is
   logged. A leftover image is harmless, a missing row would be loss.
3. **Orphans are named, not denied.** `GET /images/orphans` names both
   directions: files without a row and rows without a file. A system that claims such
   a thing cannot happen has merely made the error invisible.
4. **No path comes from outside.** The file name is built from the ID, the
   directory from grow and date. A name sent along would be a path escape with
   advance notice; at most it is stored as a label.
5. **WP-037 (backup) must back up both.** That stands expressly in the task, not
   only here in the rationale.

### Limits belong in the first version

An endpoint that accepts files of any size is an outage with advance notice,
especially on a box with an SD card. So from the start: a size limit
(`MOTHERPLANT_MAX_IMAGE_MB`, default 10) and a list of permitted formats (JPEG, PNG,
WebP), checked **against the content** and not the extension. An extension is a claim
by the sender.

## Consequences

- A backup comprises two things: `pg_dump` and the media volume. That is the price
  paid and must be in the guide, not in a footnote.
- For timelapse, ffmpeg can point directly at the directory.
- An export (WP-036) can include images as files without first unpacking them.
- Deleting a grow touches images like any other history: the check from WP-043
  counts them so that "delete" does not silently take 6 GB of recordings along.
- If a cloud plan is built later (F-005), the storage is interchangeable because no
  endpoint knows a path, only the storage layer.

## Addendum 2026-09-27 (WP-515): the storage layer is actually swapped

Exactly the interchangeability predicted in the last point now carries a second
root: `Settings.media_target` chooses between `media_root` and the shared
USB stick that the backup already manages (`core.usb_storage`, WP-463b); the reason was a
user request to be able to use the same stick for backup **and** camera images without
setting it up twice. `media.storage.resolve_root`/`build_store` resolve the root
freshly on every access (not once at startup, as `BackupScheduler.
resolve_directory` already does for backups). If the stick is missing, there is **no** silent
fallback to `media_root`, the same attitude as with `backup_target`. One consequence, stated
here expressly instead of only showing up at the next incident: **images
do not move along when the target changes.** Whoever switches from USB back to internal sees
their USB images again only when switching back, just as older
backup generations stay at the old target when `backup_target` changes.
