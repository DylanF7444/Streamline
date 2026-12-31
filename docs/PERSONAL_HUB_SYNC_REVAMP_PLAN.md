# Personal Hub sync revamp plan

Date: December 30, 2026; updated December 31. Status: S1–S5 candidate implemented,
automatically verified and packaged; available PC/phone cutover, initial history,
acknowledgements and isolated recovery pass. Second-PC and time-based acceptance remain pending.
Priority: complete this foundation before expanding the
Android companion into the full mobile Hub.

See the [current implementation worklog](PERSONAL_HUB_SYNC_V2_WORKLOG.md) for the
implemented desktop/Android paths, controls, verification and remaining gates. The
[historical S0 decisions](PERSONAL_HUB_SYNC_V2_ADR.md) retain the initial publication
measurements. The available PC and phone were explicitly migrated to separately
named v2 storage on December 31; original v1 shards are preserved for late upgrades.
The [physical Android provider probe](PERSONAL_HUB_ANDROID_SYNC_PROVIDER_PROBE.md)
has now passed for the phone's local document tree; FolderSync handles onward transfer.
Separate generated 1 MiB markers also passed byte-for-byte phone→PC and PC→phone
FolderSync delivery and cleanup. Personal Hub is scheduled every 15 minutes; the
unrelated Obsidian pair remains unscheduled. These checks do not establish physical
complete history convergence or continuous background reliability. The physical
in-place phone upgrade has since passed; see the newest implementation status entry.

## Decision

Retain the user's private shared folder as the first transport. Replace whole-history
merged snapshots with a versioned incremental protocol: durable local change journals,
small immutable data files, validated publication records, resumable imports, and
bounded checkpoints for initial setup and recovery. Implement it together on Windows
and Android. Do not require an always-on PC or introduce a mandatory hosted service.

The immediate goal is reliable exchange of the current product's data, including
dense phone travel, with understandable status and safe recovery. The protocol should
support future phone task/event/writing features through the same typed operations;
building those screens and domain repositories remains part of the later mobile plan.

Keep Personal Hub independent of Local Assistant. Reuse established protection
libraries and existing consent boundaries. This work changes replication and storage
layout; it does not broaden provider scopes or authorize remote execution.

## Legacy v1 behavior motivating the revamp

| Observation | Evidence | Consequence |
| --- | --- | --- |
| Each Windows run reads peer snapshots, merges them, applies them, and publishes the merged result as its own shard | `FileSyncEngine.synchronize` in `src/personal_hub/sync/service.py` | Multiple peers repeatedly carry copies of the same history; processing and transfer grow with total history. |
| History export scans selected native collections and metadata; absence can produce a deletion marker | `HistorySync.export` in `src/personal_hub/sync/history.py`; controller snapshot/rebase methods | Naively adding pagination or publishing only recent records would change deletion behavior and risk loss. |
| Export is bounded at 50,000 combined history identities/deletion markers; snapshots also have 64 MiB JSON and 96 MiB envelope ceilings | `history.py`, `contracts.py`, `crypto.py`, `tests/test_sync_capacity.py` | Increasing the byte ceiling did not remove the record ceiling. Full retained phone travel cannot fit. |
| Android rebuilds its phone-history snapshot and decrypts visible peer shards to discover the profile | `PhoneFolderSync.upload`, `buildRecords`, `discoverProfile` in `FolderSync.kt` | Even a small new phone change can require large unrelated reads and full serialization; discovery has a 256 MiB actual-byte budget. |
| Android tries temporary/backup rename, then can overwrite the existing final file if rename is unavailable | `PhoneFolderSync.publish` | Do not assume POSIX/Windows atomic replacement semantics for a cloud document provider. Interrupted publication needs a protocol-level recovery path. |
| Android is a history publisher; it does not apply ordinary desktop sync collections | `PhoneFolderSnapshot.snapshot` and current app integration | Full phone participation needs receive cursors and supported local projections; a two-way label alone would be misleading. |
| Provider snapshots use a separate stable `provider.relay` file and explicit collector/consumer roles | `SyncService` relay methods and `tests/test_provider_relay_switching.py` | Provider data has different expiry and ownership from local tasks/history and must remain a separate channel. |
| Workers, pause/lock gates, domain validation, revision handling, native-edit rebase and deletion protection already exist | `automation.py`, controller `_apply_sync_rebased`, existing regression suites | Preserve these behaviors during replacement. Current sync is not an empty foundation. |

At continuous five-second sampling, travel alone generates 17,280 records/day. The
50,000-record allowance covers approximately 2.9 days before any other category.
Ten-second sampling yields approximately 5.8 days. Android can retain two million
points locally with 90-day expiry. Adaptive sampling reduces traffic but cannot make
the current snapshot architecture support the full local capacity.

This is source inspection, not a newly reproduced corruption or performance incident.
Provider-specific behavior and performance require the experiments below.

## Outcomes and non-negotiable invariants

1. Phone and PCs retain their own databases and work offline. Never place a live
   database or vault in the shared folder.
2. Ordinary sync transfers new or changed data; unchanged history is not downloaded,
   decrypted and republished on every run.
3. A device can resume an interrupted transfer without starting its entire archive
   again. Partial or malformed batches never become partially applied transactions.
4. Complete local history remains intact when a transfer limit, quota or provider
   error occurs. No automatic shortening of retention to make sync succeed.
5. Deletion/restoration, source revisions, Activity undo and recurrence remain correct
   across offline peers, retries, upgrades and restored backups.
6. Collection, receiving, sharing, provider access and notification permission stay
   independent. Turning off a category is not a deletion command.
7. Expose local-save, publication and peer-application progress separately. A cloud
   folder write is not proof of cloud propagation or PC import.
8. Sync never triggers provider writes, starts collection or grants source receipt
   credentials. Google event bindings and running timers remain device-local.

## Separate the three replication channels

| Channel | Content | Ownership and merge |
| --- | --- | --- |
| Hub state | Tasks/lists, local/imported calendar items, subscriptions, watch definitions, Activity, separately approved reflections, metric definitions, Places/visits and allowlisted settings | Editable from supported peers; typed upsert/delete/restore operations and collection-specific rules. |
| Observed history | App/site/phone/media intervals, metric measurements and travel samples | Original device/source and domain revision remain attached; received data is not re-originated as local observation. Mutable active intervals produce revisions. |
| Provider display snapshots | Selected calendar/message/feed/watch projections | Explicit collector owns a snapshot generation; consumers display last-good data with freshness/expiry. No credentials, private feed URLs, bodies or write bindings. |

This is a transport grouping, not permission consolidation. Existing sharing switches
remain separate, especially reflections, travel and usage. Bounded app labels/icons
can become a separate optional asset stream so the same pixels need not ride along
with repeated observations. Missing assets must not prevent importing their records.

Initially retain current feed read-state, Inbox-state, aliases, exclusions, collection
settings, device names, layout and provider binding locality. Synchronizing additional
private state requires explicit future contracts; the revamp does not silently add it.

## Proposed engine

```mermaid
flowchart LR
    MUT[Local mutation / collector] --> TX[Domain transaction + change journal]
    TX --> OUT[Durable publication queue]
    OUT --> PACK[Bounded immutable batches]
    PACK --> TR[Transport adapter]
    TR --> F[Private shared folder]
    F --> IN[Discovery and download staging]
    IN --> VAL[Schema / profile / permission validation]
    VAL --> APPLY[Domain transaction + receipt/cursor]
    APPLY --> ACK[Peer progress publication]
```

### 1. Durable change capture

Persist a change entry in the same transaction as each syncable mutation. Include
profile, writer device and installation incarnation, channel/collection, stable record
identity, operation identity, sequence, operation kind, schema version, source revision,
and prior record version where supported. UTC timestamps retain their display/domain
meaning; do not treat file modification time as record authority.

Local writes enqueue once. Applying a received operation records its identity/receipt
and native result together without emitting a fresh local operation for the same
change. Domain-generated corrections must have stable identities and documented
publication rules. Retry after process death must not allocate duplicates.

Audit every mutation path: UI, collector checkpoints, imports, timers, retention,
source deletion, shared apply, restore and migrations. Backfill legacy rows with a
resumable scan and a fixed snapshot boundary while newer changes accumulate in the
journal. A periodic reconciliation can detect missed mutation hooks; it must not be
the full-scan path for every exchange. Existing active usage intervals and daily
step totals need update revisions rather than an append-only assumption.

### 2. Immutable batches and publication records

Each device is the sole writer of its own installation stream. Write batches under
unique immutable names; close and verify them before publishing an immutable commit
that references their exact identities, ranges, counts and sizes. Publication metadata
must have the same protection mode as the content. Use opaque paths where possible
so dates, app names, coordinates and titles are not exposed in filenames.

Small per-device head files can accelerate discovery, but they are hints. A corrupt,
missing or stale hint must not destroy the prior usable generation or regress an
already applied cursor. Keep a validated prior generation and a bounded discovery
fallback. Directory layout and paged indexes must avoid creating one directory
containing millions of files. Freeze exact schemas/layout in the first phase.

Readers may see a commit before some referenced files because a cloud client can
propagate out of order. Mark that generation waiting/incomplete, retry missing files,
and retain last-good data. Do not overwrite the only good copy when rename fails.
Conflicting duplicate names, altered bytes for an immutable identity, or divergent
writer sequences require explicit recovery, never an arbitrary last-file choice.

Initial engineering budgets, to validate with measurements:

| Unit | Proposed starting bound |
| --- | --- |
| Data batch | At most 1 MiB serialized plaintext or 512 operations, whichever is reached first; actual protected file also bounded at 2 MiB |
| Record | Preserve the existing maximum of 256 KiB and stricter domain limits |
| Index/commit page | At most 64 KiB and 256 references; paginate larger indexes |
| Automatic foreground/background work slice | At most 32 MiB transferred or 30 seconds of engine work before checkpoint/yield; an already-issued provider call has a bounded timeout and may finish later |
| Concurrent transfer | Start with one per device; keep local collection independent |
| Total retained history | Controlled by local retention, disk quota and supported dataset size, not the size of one all-history JSON document |

Adjust batch sizes downward when the actual serialized envelope exceeds its ceiling.
Do not trust provider-reported size; count actual bytes read. Preserve explicit
failure when one record cannot fit. Budget discovery, staging, disk and peak memory,
not only final JSON size. Foreground Catch up may run successive bounded slices;
automatic runs yield fairly and resume later. Checkpoint state and data are paged too.

Audit native import/storage ceilings as well as wire limits. Several current history
validation/export paths enforce 50,000 identities independently of the envelope. A
chunked file format alone will not allow a PC to accept a two-million-point archive;
replace snapshot-derived total limits with measured storage quotas and bounded indexed
queries, preserving domain validation and existing retention/deletion semantics.

### 3. Receive, validate, apply, acknowledge

Download into private staging outside native record tables. Validate the profile,
format/capabilities, immutable reference, identity, allowed category, source ownership,
domain schema and deletion rules before applying a batch. Apply dependency-connected
operations as a unit: for example task completion, its Activity fact and recurrence
successor cannot be exposed half-complete. Stage missing dependencies with hard limits.

Commit native changes, operation receipts, conflicts and the contiguous receive
cursor atomically. A crash afterward is an idempotent retry. A missing earlier range
must not be acknowledged merely because later ranges arrived. Once the originating
writer knows a publication already exists with identical bytes, it can safely retry
publishing the same commit after local status loss.

Track progress per writer incarnation and channel/permission scope. Skipping an
unapproved category must not falsely acknowledge its application or permanently
prevent receiving it after later opt-in. A newly enabled category uses its own
checkpoint/backfill. A device advertises applied capabilities; Android must not claim
to have applied desktop-only collections for which it has no domain repository.

Keep healthy peers/channels progressing when another peer is incomplete or invalid.
Do not apply records that depend on a failed component, or silently skip an unknown
operation in an otherwise acknowledged sequence. Report partial completion with an
actionable peer/channel reason. Own local changes can still publish independently.

### 4. Merge and conflicts

First port the existing collection-specific semantics without changing their meaning:
stable record IDs, canonical values, source revision precedence for measurements and
phone totals, persistent history suppression, explicit restoration clocks, Activity
undo, duplicate completion correction, and recurrence identity. Preserve origin and
reporting timezone even when a different PC holds the only surviving replica.

Legacy imports use the existing deterministic UTC/tie rules. Add prior-version and
operation metadata so new editable-state conflicts can be distinguished from sequential
edits. Concurrent task notes/reflections/event edits retain both versions and offer an
explicit choice. Resolution is a new operation referencing the resolved versions; do
not automatically merge prose or count a canonical JSON winner as user resolution.
Define bounded conflict storage and export before implementation.

Document the exact version ordering and causal-dependency representation in an ADR
with shared Python/Kotlin fixtures. New record versions must not rely solely on a
wall clock that can jump forward. Conflict-rule changes require both clients and
migration evidence; they are not an incidental transport optimization.

### 5. Deletion, retention and recovery checkpoints

In v2, only an explicit typed delete/suppression operation means shared deletion.
Absence from a page, incremental batch, disabled category or missing cloud file does
not. Preserve existing per-action semantics: phone-local clearing currently does not
erase delivered PC copies; a confirmed shared-history deletion does propagate. Audit
each retention path and label whether it evicts a local cache, expires local originals,
or creates a shared deletion. Do not broaden these effects during conversion.

Deletion knowledge must outlive compacted history and source revisions. Never delete
tombstones after an arbitrary number of days. Publish paged checkpoints with record
versions, suppression/restoration state and covered stream ranges. A recovering peer
can bootstrap from a verified checkpoint plus subsequent changes, including when
the original recording device is offline or lost. Replicas preserve original operation
and source ownership instead of inventing new observations.

Use a catalog of validated recovery replicas/checkpoints so an archive does not depend
on one removable phone's files forever. Checkpoint creation reads a consistent local
boundary while later changes continue to journal. Eligibility to compact requires a
complete usable checkpoint and verified coverage of relevant active peers. Delay
destructive garbage collection for the first v2 release until recovery evidence exists.
Also set storage warning/stop thresholds so delayed cleanup is not unbounded growth.

An indefinitely offline device cannot both block cleanup forever and rejoin later by
replaying arbitrary stale history. Give removal/retirement explicit semantics: exclude
the retired incarnation from cleanup requirements, require a new incarnation and
checkpoint-based rejoin, and quarantine unsynced local changes for explicit reconciliation.
Never silently discard those changes or reuse an old writer sequence. Removing a peer
does not revoke already held plaintext or erase backups; the file transport has no
central remote-wipe authority.

## Transport, security and background behavior

Define a small transport interface for bounded list/read, create immutable object,
read-back verification, advisory head update, and explicit cleanup. Keep schema,
domain merge and scheduling independent of filesystem versus Android URI handling.
Every operation must honor timeout/cancellation and context changes.

Windows local folders, cloud-synced folders and SMB are adapters to test separately.
Android uses the existing user-selected document tree initially. SAF providers expose
different document capabilities; verify the actual provider's directory, duplicate-name,
replacement, listing, offline and read-after-write behavior. See the
[Android Storage Access Framework documentation](https://developer.android.com/guide/topics/providers/document-provider).
A closed output stream does not prove the remote service has durably propagated it.

No filesystem lock can elect one writer across independently synced cloud folders.
Use single-writer device streams and explicit conflicts rather than a shared lock file.
If a restored/copied installation produces the same writer sequence on two machines,
stop that stream and offer a new-incarnation recovery workflow.

Retain default passphrase protection and explicit unencrypted mode; never interpret
an empty passphrase as opting out. Reuse established envelope components and libraries
with explicit v2 format tags and strict validation. Do not invent a new cipher or key
exchange protocol. Context-bound secrets stay in the Windows vault/Android Keystore;
credentials, precise data and secret-bearing URLs stay out of logs/status. Protection
mode/profile changes invalidate saved automatic authority until reconfigured.

Recheck network pause, privacy, lock, category permissions and folder/profile context
before vault access, document-provider I/O, application and publication. Cloud URI
operations can network outside the app's HTTP client. Pause prevents new work and
commit/publication after cancellation; it cannot promise immediate interruption of
every already-issued OS call. Document manual versus automatic behavior consistently
across clients. Local collection remains independently controlled.

Use change-triggered/coalesced desktop work with backoff and jitter; keep a periodic
reconciliation fallback. Android supports Sync now and best-effort scheduled exchange,
not guaranteed desktop timing. WorkManager periodic work has a 15-minute minimum and
can be delayed; see [PeriodicWorkRequest](https://developer.android.com/reference/androidx/work/PeriodicWorkRequest).
Do not promise one-minute phone background sync or keep a foreground service running
solely to disguise delayed uploads.

A dedicated Drive API adapter or hosted relay is optional follow-up only if the actual
folder provider fails the feasibility gate. The connected Drive plugin for APK delivery
is not the runtime sync backend. Never use the APK delivery folder for private history.

## Provider relay and health UI

Keep one explicit collector, consumer mode with provider networking disabled, current
snapshot expiry and independent publication permissions. Initially keep the stable
v1 provider relay working independently while history v2 is proven. Then adopt immutable
snapshot generations and a small active-generation reference using the same transport.

Collector handover needs an explicit generation/base reference and conflict status.
With an eventually consistent folder and no coordination service, two offline PCs can
both request promotion; do not promise immediate exclusive election. A consumer keeps
its last validated snapshot and requests resolution when competing promotions appear.
Never combine unrelated collector generations as if they were one current refresh.
Provider failure must not hide successful history/state exchange, or the reverse.

The revised Sync page should show:

- Setup: folder/provider, profile, protection, device name, supported versions and
  test connection; collection and sharing controls remain separate.
- Pending work: records/bytes queued, initial backfill progress and categories.
- This device: last durable local save, last folder publication, retry/backoff and
  whether OS scheduling or a permission is holding work.
- Peers: last publication seen and highest applied acknowledgement for enabled
  channels; last-seen time does not claim that a peer is currently online.
- Problems: waiting for missing files, storage quota, unsupported version, expired
  grant, conflicting edits, divergent writer, or unavailable collector, with Retry,
  Reconnect, Review conflict and Repair actions.
- Maintenance: export diagnostics, checkpoint/rebuild local cache, and explicit
  retirement/rejoin. No generic Delete sync folder repair button.

## Migration and rollout

1. **Add support without switching.** Ship v2-capable Windows and Android clients
   with local journaling and offline verification; v1 stays active. Validate signers,
   backups, restored identity and existing queued phone data. Avoid doubling retention
   or enabling previously disabled categories.
2. **Inventory participants.** List registered/observed devices and versions from
   recent validated reports; stale reports are not proof of an upgrade. Require an
   explicit decision for unavailable devices and preserve a recovery path for their
   unsynced local records. One designated migration device coordinates the transition.
3. **Create isolated v2 storage.** Use a new v2 profile in a separate private folder,
   recording the old profile mapping locally. Old clients cannot enforce a new minimum
   version and must never write into the new destination. A v2 marker beside old files
   is not protection against an old executable ignoring it.
4. **Baseline and reconcile.** Stop v1 exchanges on upgraded devices, not local
   collection. Import a validated union of the final v1 shards and each device's
   retained local data in bounded pages. This includes phone history that never fit
   v1. Preserve existing IDs/revisions/deletions; deduplicate by record identity.
   Already expired/unrecorded data cannot be recovered. Later local changes remain
   queued behind each baseline boundary.
5. **Verify before activation.** Compare per-collection/source counts, domain totals,
   revision and deletion coverage; validate representative dense days and historical
   periods. Create and restore a portable backup/checkpoint. Activate a complete v2
   generation only after checks pass. Profile publication must tolerate interruption.
6. **Cut over and observe.** Enable v2 exchanges, then Android automatic work through
   existing consent. Keep v1 files and backups preserved for a documented recovery
   window; do not dual-write v1 indefinitely or publish a truncated v1 mirror.
7. **Handle rollback honestly.** Before v2-only edits, rollback can restore the
   verified v1 baseline. After v2 edits, prefer fixing forward; reverting requires
   replaying/exporting v2 changes into a compatible recovery build. Never silently
   open an older database/executable and call the result lossless rollback.

Late legacy devices import through a bounded migration/reconciliation workflow after
upgrade; their stale full snapshot is not accepted as a new authoritative baseline.
Revocation through folder access controls is separate from retiring a sync incarnation.

## Implementation phases

These were preliminary person-week ranges for one experienced engineer, including
related Windows/Android tests and UI. They describe the original scope rather than
remaining effort. Current candidate evidence is recorded in the worklog linked above;
implemented paths and external acceptance are tracked separately.

| Phase | Deliverables | Acceptance gate | Effort |
| --- | --- | --- | --- |
| S0: Freeze specification and measure | Current semantics matrix, provider capability spike, two-PC/phone synthetic workload, protocol/causality/deletion ADRs, migration design | Demonstrate target folder operations on the actual provider; establish startup/sync RAM/time/bytes baseline and exact shared fixtures | 1–2 weeks |
| S1: Journal and adapters | Transactional change capture, receipts, incarnation/sequence persistence, staging and bounded transport interfaces | Crash/retry never loses a committed mutation or emits a duplicate; collectors and UI edits continue during transfer | 2–3 weeks |
| S2: Incremental history | Batch/commit discovery, resumable phone→PC and PC↔PC history, paged bootstrap/checkpoints, actual-byte budgets | Exchange the two-million-point workload without all-history snapshots; interrupted runs resume; warm no-change runs transfer no history payloads | 2–3 weeks |
| S3: Shared state and deletion | Editable-state deltas, domain transaction groups, conflicts, suppression/restoration, late-category backfill, returning-peer rules | Two PCs converge through concurrent edits/completion/undo and offline deletion; retained versions prevent silent prose loss; existing regression semantics pass | 2–3 weeks |
| S4: Android receiving and status | Receive engine for currently supported phone repositories, permission-scoped cursors, clear progress/retry/repair, scheduling and relay-channel isolation | Phone applies supported revisions/deletions without acquiring collection authority; unsupported collections stay explicitly unacknowledged; real grant/pause/idle tests pass | 2–3 weeks |
| S5: Migration and release | v1 conversion, participant/version handling, backup/rejoin/recovery, relay handover hardening, measured soak and stable private APK publication | Two real PCs and the phone upgrade without lost history; recovery verified; failures remain actionable; no silent truncation or unbounded queues | 1–2 weeks |

Total planning range: **10–16 person-weeks** for the current-sync revamp. S0–S2
provide the first focused milestone for reliable large-history delivery, approximately
**5–8 person-weeks**. Do not call that first milestone complete two-way mobile Hub
support: task/event/reflection receiving depends on future mobile domain repositories.

This replaces the earlier mobile plan's 5–8-week placeholder for a full sync phase.
The revamp now happens first; it must not be added twice when rescheduling the wider
mobile project. Re-estimate remaining mobile work after S0 and cutover evidence.

## Verification and completion criteria

Retain desktop tests in `tests/test_sync.py`, `test_device_sync.py`,
`test_sync_capacity.py`, `test_sync_performance.py` and
`test_provider_relay_switching.py`, plus their UI coverage. Extend Android JVM,
Room/emulator and folder-provider integration tests. Share synthetic protocol fixtures
and schedules between Kotlin and Python; tests remain offline/deterministic unless
explicitly designated manual acceptance.

Required fault scenarios:

- Process termination before/after domain commit, batch close, commit publication,
  native apply, receipt and acknowledgement; retry is idempotent at every point.
- Reordered/missing/duplicate files, stale head, partial download, duplicate filenames,
  provider conflict copies, revoked grants, zero/stale reported sizes, full disk,
  quotas, network loss and permission changes mid-run.
- Concurrent task edits, recurring completion and undo, reflection branches,
  active usage revisions, higher source revisions despite clock skew, deletion and
  explicit restoration, and a returning long-offline peer.
- Two installations restored from the same backup, new-device restore, source-device
  loss with recovery from another replica, and an unavailable old client at cutover.
- Category opt-out mid-transfer, opt-in after cursors advanced elsewhere, wrong profile,
  unsupported operation version and invalid peer isolation. No secret/private payload
  in diagnostic output and no network/document access before pause gates.
- No-change exchanges, one small change against a large archive, initial bootstrap,
  two million travel points, multiple device histories, and delete-heavy workloads
  beyond 50,000 suppression identities. Measure total staging/checkpoint storage too.

Initial measured targets: no history payload reads/writes on a warm no-change exchange;
a single changed record rewrites no unchanged archive chunk; network/document calls
never run on the UI thread; automatic work obeys bounded slices; local edits/collection
remain responsive during backfill. Set reference-device RAM, latency, battery and disk
budgets in S0, and record actual numbers instead of claiming universal speedups.

Release requires offline contract/unit/integration/UI checks, privacy/architecture
checks, a 24-hour interruption/collection soak and seven-day bounded-growth evidence,
then actual phone/two-PC cloud propagation acceptance. Emulator/fake tests do not
establish physical-provider durability or battery behavior. Destructive instrumentation
must never reset the user's physical phone.

For each Android distributable, increment `versionCode`, build using
`scripts/build_android_steps.ps1`, and follow `AGENTS.md` and
`packaging/android-drive-publication.json`: verified Drive account, replace the stable
APK in place, verify metadata/private sharing, mark the upload manifest uploaded only
after verification, and include its existing download link. Preserve APK/manifest and
report delivery pending if the connector is unavailable.

## Original first implementation task (historical)

Start with S0: capture current behavior in a concise contract matrix, add a deterministic
fake document provider that can reorder and interrupt writes, measure full versus
incremental candidate exchange on synthetic data, and freeze schemas plus deletion/
checkpoint/rejoin rules. Implement S1 only once those semantics and the actual target
provider's capabilities are concrete. Keep the existing sync usable until v2 cutover.

The original plan was based on source/test inspection and linked official Android
documentation. Subsequent implementation and release evidence belong in the worklog;
the original S0 experiment alone did not migrate user data or update Android.
