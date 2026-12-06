# Deleting old grows

1. Open **More → Manage grows** and select the desired grow.
2. Complete or abort a still-running grow first. This alone deletes nothing.
3. Check the scope of the deletion and enter the full grow name.
4. Choose **Delete grow and all data permanently**. With login enabled, at least the
   admin role is required for this. Assigned devices that are still switched on must
   first be switched off through the existing device control.

The deletion covers zones, phases, timeline, images including the actual files,
image analyses, measurements, computed values, stored minute/hour values,
alarms, audit logs, insights, recommendations, device effect models,
automations, grow-specific notifications and cost/device histories.
References of other grows to the deleted comparison grow are detached.

Sensors, cameras and devices are kept as reusable hardware,
are deactivated and detached from grow and zone. Shared nodes, sensor types,
templates, profiles, users and global settings are not deleted.
The history of other grows is protected via their grow ID, even with shared
hardware. The existing old DELETE API with history warning stays
compatible; the new complete cleanup happens exclusively via `/purge`.

## Using a sensor in the next grow

Select the new grow in **More → Sensors & cameras**. Under **Adopt existing
sensor** choose an unassigned sensor and click **Assign to this grow**.
The sensor is activated. ID, node assignment, external key and calibration
are kept. A zone of the new grow can then be set via Edit.
Old measurements are not rewritten into the new grow on reassignment.

## Limits and retry

Messages already sent, downloaded files and existing backups
lie outside the running application and are not changed. A restore
can therefore bring back a previously deleted grow. Server operating logs are
not rewritten retroactively. This is not a secure physical deletion of
disk sectors.

The database cleanup is one transaction. Before the commit, a file job is stored
atomically under `MEDIA_ROOT/.grow-deletions/<grow-id>.json`. After the
commit only the files named in it, restricted to the media folder,
are removed. Empty date folders are also tidied up. Missing files
are no error. A failure remains as a job; the response reports
`media_cleanup_pending=true`, and the background check tries again.
As long as the grow still exists (e.g. after a rollback), this check removes
no files. The jobs are not shown as orphaned images.

The six continuous aggregates are cleaned grow-specifically via their
materialization tables determined by Timescale. No full refresh: it
could lose aggregates of other grows whose raw data has already expired after five
years. This Timescale-specific path is secured by an integration test
with real materialized and compressed chunks; on a
Timescale upgrade this test is a required regression.

## API and verification

- `GET /api/v1/grows/{id}/deletion`: record counts and deletability.
- `POST /api/v1/grows/{id}/purge`: JSON `{"confirmation": "exact grow name"}`.
- `PATCH /api/v1/sensors/{id}`: `grow_id`, optional `zone_id`, `enabled`.
  Unknown grows and foreign zones are rejected; on a grow change the
  old zone is removed without an explicit new specification.
- `tests/test_grow_purge.py`: name/status protection, isolation, audit/alarms/images,
  sensor preservation/assignment, compressed aggregates, file errors with retry,
  preparation errors, rollback protection and denied operator access.

Since UX-023 deployment to `main` is done with `scripts/update.sh` including a
regular backup. No migration needed. The adoption into main was expressly
approved by the user.
