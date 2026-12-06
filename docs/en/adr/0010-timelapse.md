# ADR-0010 — Timelapse runs in the browser; ffmpeg is optional

**Date:** 2026-08-27 · **Status:** accepted · **Spec:** §26, §1, §49

## Context

Spec §26 demands timelapse and the comparison of different days. Since ADR-0009 the images are
files in a volume, exactly the form ffmpeg wants to read.

Only: **ffmpeg is not in the image, and adding it is no side matter.**
Measured on `python:3.12-slim` (arm64), `apt-get install --no-install-recommends ffmpeg`:

| | Size |
|---|---|
| Base image | 148 MB |
| with ffmpeg | 567 MB |
| **Increase** | **419 MB** |

The image would nearly quadruple. The target deployment is a Raspberry-Pi-class box with
an SD card (ADR-0001), local first, unattended; there
419 MB for a function most users rarely need is no detail.

Four possibilities:

**A: ffmpeg in the image.** One endpoint delivers an MP4 file, done. The price is the
419 MB, for everyone, even those who never export a video.

**B: Write a video file yourself.** Technically possible: JPEG images can be muxed as
MJPEG into an AVI container, and an APNG could be built from PNG images. Both
mean writing and maintaining a muxer, for a format that no browser
plays reliably (MJPEG/AVI) or that works only for PNG sources (APNG; real
cameras deliver JPEG). The effort is out of proportion, and a home-built
muxer is a source of errors in a place where nobody expects one.

**C: Download a static ffmpeg binary at build time.** Smaller (~80 MB), but from
a source outside the distribution. A build that pulls a binary from the net and
executes it is a supply-chain risk for a convenience.

**D: Play the images in the browser; ffmpeg optional.**

## Decision

**D.**

1. `GET /images/timelapse` delivers the **image sequence**: ordered IDs with capture time and
   day number, not the image data. The interface plays it: load, switch,
   speed, slider. That needs **nothing** but the browser, runs on
   a fresh clone and fulfills "watch timelapse" from §26.
2. `GET /images/timelapse/video` produces an **MP4 file with ffmpeg, if ffmpeg
   is there.** If it is not, the endpoint answers with **503 and says what would have to be done**.
   No empty download, no invented file.
3. Whether the export is possible is stated **in the response of the image-sequence endpoint** and in
   `GET /health`. The interface shows the button only if it does something; a button that
   leads to an error is worse than none.

### Why the image sequence and not the images

An endpoint that sends all images in one response would, at 4,500 images of 2 MB,
be 9 GB in one HTTP response. The interface loads individually via
`GET /images/{id}/file` and keeps a window ahead; that is the same principle as
with the timeline (ADR-0007: the socket notifies, it does not transmit state).

### Why the reference image is the timelapse default

A timelapse from **all** images mainly shows the light going on and off; the plant
is the smaller movement in it. A timelapse from the daily reference images
(§26: "Daily reference 12:00") shows growth because every capture was made at the same
time of day. The endpoint therefore filters by default to `kind=reference`, and
`kind=all` is the explicit choice.

The same argument makes the **time-of-day filter** (`hour`) useful: from interval images
a reference series can be built afterwards if nobody set up a reference image
beforehand.

## Consequences

- A fresh clone can watch a timelapse without anything being installed.
- Whoever wants a file to pass on installs ffmpeg (`apt-get install ffmpeg` in the
  container or an own image with ffmpeg). That is in `docs/DEVELOPMENT.md`.
- **The ffmpeg path is thus code that does not run on a standard installation.** That
  is the real danger of this decision: untested code that is needed exactly when
  nobody is looking. Hence the test runs in **both** cases. Without
  ffmpeg it checks that the response is 503 and names the reason; with ffmpeg (`skipif`)
  it checks that a playable file is produced. Whoever installs ffmpeg in the development container
  gets the second test automatically.
- If a cloud plan comes later (F-005), the export is the obvious place there: a
  machine that is maintained anyway may have ffmpeg.
