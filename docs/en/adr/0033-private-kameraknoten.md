# ADR-0033 — Private video device nodes in the production container

**Date:** 2026-09-12 · **Status:** accepted · **WP:** 092 · **Spec:** §26, §49

## Cause

WP-275 already gives the Python interpreter CAP_MKNOD. That, however, does not replace write
permissions on `/dev`: UID 10001 still cannot create nodes there.
The USB identifier is detected correctly, but the capture reported "not found".

## Decision

The production image creates `/run/motherplant-camera` with owner UID 10001 and
mode 0700 and sets `MOTHERPLANT_CAMERA_DEVICE_ROOT` to this path. The shared
camera core uses it for the device files. On edge nodes and in the development image
`/dev` remains the default. The camera identity and API configuration do not change.

The existing CAP_MKNOD and device cgroup remain. The server does not run
as root, nor is host `/dev` mounted or an additional device type released.
The private folder lies in the container's writable layer, not in the image source-code mount.
After recreation the first search creates the nodes again; every connection reads
sysfs freshly and thereby also finds cameras plugged in later.

Missing access to a detected camera is a driver error of its own and is not
reported as an unplugged cable. Without a camera the detection stays empty;
simulation operation needs no device files.

## Limits

The already existing capability on the Python interpreter remains a broader
permission than a narrow native helper program. This WP does not extend it.
Serial ESP32 device files are a separate path and are not changed here.
