# Personal Hub storage maintenance

December 24, 2026: desktop schema 25 reduces sync-metadata overhead, backups support
lossless gzip, and Settings provides explicit storage optimization. History, source
ownership, original timestamps, suppression and durable deletion markers are retained.
Android and the shared-folder wire format are unchanged.

## Backups and recovery

**Back up database** defaults to `.db.gz`; controller-created backups default to a
unique `.sqlite.gz` name. Choosing a raw `.db`/`.sqlite` path still creates a regular
SQLite file. Both formats use SQLite's online backup API for a consistent snapshot,
then integrity/schema validation before atomic publication. New snapshots use a
self-contained SQLite journal mode and need no WAL/SHM sidecars.

Compressed files are expanded and compared byte-for-byte against their verified
snapshot before publication. Gzip headers omit the original path. Compression does
not encrypt the backup: both formats contain the same private history and settings,
and exclude credentials under the existing backup boundary.

**Restore database** accepts raw and compressed backups, including backups from older
supported schema versions. Compressed input expands into a temporary file with a
4 GiB output limit. Invalid gzip/CRC, truncation, excessive output, incompatible schema
or failed SQLite integrity checks leave the active database intact. Temporary files
are cleaned up; successful restore uses the existing atomic replacement/migration
and recorder/device recovery behavior.

## Optimize local storage

In **Settings → Local storage**, choose **Optimize local storage**. A worker:

1. Compresses regular `.db`, `.sqlite` and `.sqlite3` backups directly inside the
   Hub backups folder. Each archive is expanded, compared byte-for-byte and validated
   before its unchanged original is removed. An existing different archive is never
   overwritten. Changed, busy, invalid and unavailable backups are retained and counted
   in the result. Non-backup files and subdirectories are untouched.
2. Coordinates with shared-folder sync and local database writers, checkpoints SQLite
   and runs `VACUUM` in place. A busy external reader causes a safe retryable failure.
   History, audit records, preferences and sync/deletion metadata are retained.
3. Refreshes measured local storage and reports reclaimed space, compressed backups
   and backups retained because they could not be compressed. Running it again is safe.

The interface stays responsive during compression/compaction. Backup and restore
buttons are disabled until maintenance finishes. Recurring UI/collection timers yield
to the existing database lock; writers resume afterward. Shutdown requests cancellation
between archives and waits for the current atomic operation to finish safely.

The same operation is available without Qt, after fully quitting an existing Hub:

```powershell
python -m personal_hub.app --optimize-storage
```

It acquires the normal Hub instance lock and prints a JSON size/count result.
`--data-dir` selects an isolated Hub root using the existing isolation checks.
Compaction is explicit; automatic retention does not repeatedly rewrite the database.
SQLite's WAL will refill as normal recording continues and must not be deleted manually.

## Schema and audit growth

Schema 24 → 25 rebuilds only `hub_history_sync` as `WITHOUT ROWID`, using the existing
composite primary key as the table's B-tree. All columns and rows retain their values.
DDL, copying, rename and version advancement share an explicit SQLite transaction,
so an interrupted migration rolls back. Fresh databases use the same compact layout.
Freed pages are reusable immediately; explicit optimization returns space to the filesystem.

Paused message-refresh results are recorded as `skipped`. Repeated automatic paused
checks for the same provider/source/state are sampled at most once per hour. Actual
failures, recovery and explicit forced checks retain their audit events. Successful
automatic sync is sampled hourly; changes in peer count and every conflict are retained.
Manual sync and initial automatic-sync setup retain their existing audit events.
Sampling reads the previous retained event from SQLite, so it survives restart, never
moves a sample's original timestamp, and does not merge different source identities.
Ordinary audit retention still applies; existing audit history is not rewritten.

## Verification

`tests/test_storage_optimization.py` covers all-row backup/restore equivalence, old
schema migration and rollback, malformed/bounded archives, publication failures,
changed/conflicting backups, repeatable maintenance, writer coordination and audit
sampling. `tests/ui/test_storage_optimization_ui.py` covers native Settings actions,
compressed restore, responsive event processing and error recovery. Existing sync,
ownership, deletion replay, provider, export, recorder and UI regressions run in the
complete Hub lane. Real-provider and physical-device acceptance remain separate.
