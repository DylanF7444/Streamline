# Sync v2 historical S0 decisions and experiment evidence

Date: December 30, 2026. This document preserves the original experimental Python
publication slice and its measurements. Later candidate implementation is recorded in
[the current worklog](PERSONAL_HUB_SYNC_V2_WORKLOG.md), including native journals,
desktop/Android integration, recovery, migration and relay handover. Statements below
about missing integration describe this initial slice, not current source capability.
The user's live installation has not been cut over automatically. This records
[S0 in the revamp plan](PERSONAL_HUB_SYNC_REVAMP_PLAN.md). The initial offline slice
had no connected phone. The subsequent [physical provider probe](PERSONAL_HUB_ANDROID_SYNC_PROVIDER_PROBE.md)
passed on the existing app's local document-tree grant; the user confirmed FolderSync
handles onward delivery. Later generated-marker delivery passed both directions;
physical v2 history/upgrade acceptance is tracked separately in the worklog.

## Implemented boundary

`src/personal_hub/sync/v2/` implements strict candidate contracts, protection envelopes,
streaming batch preparation, immutable publication with read-back verification, and
whole-publication verification on receipt. It has no application composition-root,
controller, scheduler, native database or Android integration. Existing v1 files,
provider relay, profiles, retention and permissions remain active and unchanged.

Prepared bytes are currently returned to the caller in bounded memory. The receiver
returns verified operations and a **proposed** next cursor. It never saves or acknowledges
that cursor and never mutates native records. Persisting prepared bytes before external
publication and committing native changes with receipts/cursors belong to S1. These
APIs must not be wired into production without that work.

The experiment reuses the cursor-shaped stream position when preparing a sender's
next unit. S1 must persist **independent** prepared, published and received/applied
positions; a sender's publication position must not depend on a peer acknowledging
its data. The synthetic benchmark immediately loads each publication for measurement,
which is not a requirement for production senders to wait for a receiver.

## Candidate contract decisions

- A stream is `(profile_id, device_id, incarnation_id, collection)`. Sequences are
  strictly contiguous positive integers, capped at `2**53 - 1` for cross-runtime JSON
  interoperability. Collection-scoped streams permit independent opt-in/backfill.
- Device, incarnation, object and commit IDs are 32 lowercase hexadecimal characters.
  Paths accept only these opaque object IDs. Record IDs preserve the existing bounded
  identifier rules. No titles, coordinates or secret URLs belong in filenames.
- Operations are `upsert`, `delete`, or `restore`. Delete requires no payload and
  cannot carry a source revision. Upsert/restore require finite, bounded JSON and an
  aware timestamp. Source revisions remain distinct from stream sequences. Native
  source ownership, restore authority and domain payload validation are still required
  during future application; passing wire validation grants none of these.
- Up to 32 unique prior record versions can describe conflict parents. A writer cannot
  reference its own current/future sequence. The publication slice does not yet resolve
  conflicts, fetch missing parents or implement causal merge; S3 must freeze those rules
  against actual domain transactions before production adoption.
- Each batch has one profile/writer/incarnation/collection and contiguous operations.
  Limits are 512 operations, 1 MiB serialized UTF-8, and 256 KiB per complete operation.
  Existing v1 payload string/depth/finite-number constraints are retained. Preparation
  accounts for the complete JSON header, commas and multibyte characters.
- A commit names immutable batches with byte counts, SHA-256 checksums, sequence ranges
  and operation counts. Checksums verify exact transferred bytes; default passphrase
  protection provides the established content protection. Explicit plaintext mode
  retains its existing lack of authenticity against folder writers.
- The candidate schema supports at most 256 references, but this implementation caps
  each prepared/accepted publication at **eight** batches (at most 4096 operations).
  This keeps a complete verification unit bounded. The engine rejects a larger unit
  rather than applying only the part it can handle.
- Batches have a 2 MiB protected-envelope ceiling. Commits have 64 KiB plaintext and
  128 KiB protected-envelope ceilings. Readers count actual bytes. Duplicate JSON keys,
  non-finite constants, nesting beyond 32 levels, unknown fields and unknown formats
  are rejected. Errors returned by the publication layer do not echo content.
- A commit links its predecessor identity and last sequence. A fresh stream begins at
  sequence one. A later commit cannot skip a missing predecessor. The same sequence
  under a different commit identity is a divergence, not an acknowledged retry.
- A caller with the exact already-applied cursor can verify the known commit and skip
  all its history objects. An empty change iterator produces no publication.

Wire tags are `personal-hub-sync-operations-v2` and `personal-hub-sync-commit-v2`.
Envelopes have separate v2 encrypted/plaintext tags and reuse the existing sync
Scrypt/AES-256-GCM policy and established cryptography library. There is no automatic
protection downgrade or v1 decoder compatibility. The current codec shares the existing
sync module's key derivation/base64 helpers; a future refactor must retain compatibility.

[Candidate schemas](../contracts/sync-v2.schema.json) and the
[synthetic fixture](../contracts/sync-v2.fixture.json) include canonical UTF-8 JSON,
Unicode, deletion and restoration. Python conformance is implemented. Kotlin conformance
is pending. These are candidate object schemas, not a complete/frozen checkpoint,
membership, head-discovery or migration protocol.

## Publication and failure rules

1. Prepare a bounded unit. Validate all prepared objects before its first transport
   write. Future outbox integration must persist these exact bytes and IDs.
2. Create each batch as immutable data and verify its complete bytes through the
   transport. Only then create and read back the commit.
3. A successful identical create is an idempotent retry. Existing different bytes
   under the same ID raise a conflict and are never overwritten.
4. A consumer downloads the commit, checks its stream and predecessor, then verifies
   every referenced batch before returning any operations. A missing cloud object
   means wait; the input cursor and native state remain unchanged.
5. Incomplete provider writes are not silently repaired by truncating a final file.
   The previous complete publication remains valid. S1/S2 must define persisted
   orphan cleanup/reprepare and retry backoff; the experiment deliberately stops on
   an occupied identity with incomplete bytes.

The local filesystem adapter stages a file, flushes/fsyncs it, then uses a no-replace
hard link. It fails safely where that primitive is unavailable. It does not claim cloud
durability, SMB compatibility or SAF atomicity. Each read/write checks its supplied
permission/context gate, with rechecks after reads and before publication. Construction
does not probe the selected root. Symlink/junction roots, buckets and target paths are
rejected. This adapter is exercised only against disposable temporary directories.

`tests/test_sync_v2_publication.py` includes a deterministic fake document provider with
explicit missing-object visibility, interrupted creates, partial writes, changed reads,
revoked access and misleading reported size. It has no live credentials/network.

## Existing semantics that the next slices must preserve

| Area | Existing contract | Required treatment |
| --- | --- | --- |
| Ordinary editable state | UTC last-write-wins and canonical tie breaking | Preserve legacy import ordering; retain concurrent prose branches before any new conflict policy ships. |
| Measurements / phone totals | Domain revision precedence, including equivalent UTC spellings | Never replace with stream-sequence or wall-clock precedence. |
| Activity | Undo corrections and one active completion per occurrence | Completion/Activity/recurrence effects must form a native transaction group. |
| History deletion | Persistent suppression; explicit restore required | A new observation revision cannot silently recreate a suppressed identity. |
| Source deletion / authority | Received source metadata is history-only | Never receive credentials or enable recording/authentication from metadata. |
| Category opt-out | Stops receiving/publishing; is not deletion | Separate cursor scopes; do not acknowledge unsupported/unapproved collections. |
| Phone-local clear | Does not erase delivered PC copies | Conversion must not broaden this into shared delete. |
| v1 absence | Missing rows may be interpreted as deletion | Do not paginate v1 snapshots; v2 page/batch absence never means deletion. |
| Pause / lock / context | Gate vault, transport, apply and publish | A supplied local transport gate is only the lowest layer, not complete future app authorization. |
| Provider relay | One explicit collector, consumers cannot contact providers | Remains separate; none of its ownership/handover behavior changed here. |

Checkpoints must retain suppression/restoration state and covered ranges. Tombstones
cannot expire merely due to age. A retired incarnation rejoins from a checkpoint;
its unsynced local edits require explicit reconciliation. These are agreed design
constraints from the plan, not implemented recovery behavior. Full checkpoint schemas,
dependency groups, late-category bootstrap, discovery, acknowledgements and migration
remain required before a complete v2 engine exists.

## Reproducible synthetic measurements

Commands:

```powershell
python scripts/benchmark_sync_v2.py --records 2000
python scripts/benchmark_sync_v2.py --records 256 --encrypted
```

The script generates valid-shaped zero-coordinate location observations and uses new
temporary folders that are removed on exit. V1 performs real `FileSyncEngine` exchange
between two temporary peers. V2 prepares, protects, publishes and fully verifies its
candidate batches. It includes sender read-back and receiver reads, not merely final
file sizes. No real Hub data root is opened. The default is 10,000 records; larger
experiments up to two million are supported, but were not run in this first slice.

Observed logical I/O on Windows / Python 3.13.13:

| Workload | Current v1 bytes read / written | Candidate v2 bytes read / written |
| --- | --- | --- |
| 2,000 generated records, plaintext, initial exchange | 952,246 / 1,904,492 | 2,714,348 / 1,357,174 |
| Same plaintext archive, no changes | 1,904,492 / 952,246 | 1,157 / 0 |
| Same plaintext archive, one new record | 3,809,460 / 1,905,444 | 3,038 / 1,519 |
| 256 generated records, protected, initial exchange | 162,907 / 325,814 | 464,440 / 232,220 |
| Same protected archive, no changes | 325,814 / 162,907 | 806 / 0 |
| Same protected archive, one new record | 652,260 / 327,078 | 4,448 / 2,224 |

The candidate initial exchange reads more wire bytes in these small samples because
operations carry additional metadata and publication verifies every written object.
The demonstrated benefit is avoiding unchanged-history transfer on later exchanges.
These are single local samples, not release performance claims. Timings and Python
`tracemalloc` peaks are printed by the script; they exclude process-tree/native RAM,
native database apply, discovery across peers, Android, cloud clients and network
latency. No-change measurement uses a known applied commit, not a full discovery pass.

## Progress and remaining gate

Implemented: executable Python candidate publication path, strict schemas/fixtures,
failure harness, 50,001-operation bounded streaming case, actual temporary-filesystem
publication, existing protection-mode isolation, and synthetic baseline/changed/no-change
measurements. A large-history wire stream does not remove current native storage caps.

Pending: end-to-end FolderSync propagation, Kotlin conformance,
two-million-point/native-apply measurements, durable outbox/receipts,
domain mutation capture, discovery/checkpoints, conflict resolution and migration.
The local physical-provider evidence is now available for the S1 transaction/outbox
design. Do not mark the entire S0 or sync revamp complete based on the publication
experiment and local capability probe: full checkpoint/membership schemas and
cross-device propagation still need their own evidence.

## Validation record

- `powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane all`:
  **1,033 passed** on Python 3.13.13 in 1,244.38 seconds. One Qt calendar-constructor
  deprecation warning; no failures. This includes UI and release checks, not a new
  installer build or physical-device acceptance.
- `python -m pytest tests/test_sync_v2_contracts.py tests/test_sync_v2_publication.py -q`:
  **50 passed** on Python 3.13.13.
- Focused v1/v2 sync, capacity, device-history, performance, provider-handover and
  architecture/isolation regression run: **146 passed** on Python 3.13.13.
- An isolated Python 3.12 environment installed editable `.[test,dev]`; the same two
  new test modules passed **50 tests**, and `pip check` reported no broken requirements.
  The environment is under ignored `.benchmark-data/`, not release artifacts.
- Repository Ruff format/check and documentation consistency checks pass. Local
  documentation links and candidate JSON files validate.
