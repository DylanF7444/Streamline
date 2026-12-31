# Sync v2 implementation worklog

December 30–31, 2026. Active objective: verify FolderSync, then implement the remaining
[sync revamp plan](PERSONAL_HUB_SYNC_REVAMP_PLAN.md) comprehensively. This is an ongoing
implementation record; unchecked gates are not completed features.

## Confirmed environment and live evidence

- December 31 live continuation: the phone is reconnected, upgraded in place to
  **0.13.1 (35)**, and v2 is explicitly activated on this PC and phone. The user
  approved all four supported read-only receiving categories. Initial baseline,
  warm exchange, bidirectional data acknowledgements and isolated recovery pass;
  see the newest dated entry in
  [implementation status](PERSONAL_HUB_IMPLEMENTATION_STATUS.md). Earlier
  phone-version and not-yet-cut-over statements below are historical evidence.
- Follow-up background check: the original periodic Android sync job was already
  FAILED although its preference was enabled. Companion **0.13.2 (36)** repairs this
  state while preserving healthy scheduling. Its 91-test JVM build/lint and full
  72-test emulator run pass; the stable private school Drive APK is verified replaced.
  The physical 35→36 installation preserves every native/v2 row and preference;
  both previously active recorders are restarted. The job is now healthy/queued and
  completed its first run. The next unforced scheduled exchange also passes with the
  phone asleep and companion activity not resumed: two batches published, no queued
  publications/import staging, original native payloads exact, period count 1→2.
- This Windows PC and the phone were available for the physical checks below. The
  phone later disconnected from USB; reconnection was requested for final provider
  and upgrade verification. The user confirmed the
  second Windows PC is unavailable. Use two isolated Hub databases for its automated
  equivalent and leave the second physical-PC upgrade check explicitly pending.
- The phone runs Companion 0.12.0 (33), Android API 37. Its saved document-tree grant
  is Android local storage. FolderSync 4.17.0 handles the two-way **Personal Hub Data**
  pair. The pair initially had no effective schedule because the app-wide scheduler
  was off. On December 31 the user selected **every 15 minutes** and explicitly
  authorized enabling the global scheduler while keeping Obsidian unscheduled.
  The Personal Hub schedule is saved/enabled; the pair list now displays its next
  scheduled time. Obsidian's scheduling checkbox was disabled before enabling the
  global scheduler, preserving its manual-only behavior. No Obsidian sync was run.
- Separate 1 MiB synthetic markers were delivered phone→PC and PC→phone through
  FolderSync and the configured Drive-mounted folder. Both were verified byte-for-byte.
- Cleanup initially raced with delivery and the phone copies reappeared. A subsequent
  read-only probe verified both phone markers absent, and the Windows folder contains
  no matching marker. No private records were used. This reinforces the
  requirement for persistent logical deletion independent of transport deletion.
- Diagnostic runs preserve the companion PID and uninstall their temporary helper.
  The nonce/local paths for the current disposable probe are in ignored
  `.benchmark-data/foldersync-verification.json`; never commit that machine context.

## Implementation progress

- [x] S0 strict candidate batches/envelopes, immutable publication and failure harness.
- [x] Physical local SAF create/read/rename/duplicate/delete probe.
- [x] FolderSync delivery in both directions with generated 1 MiB markers.
- [x] Verify final marker cleanup after reconciliation. Existing hidden sync directory
  propagates; the pair's deletion switch stays off. Only the approved scheduling
  settings changed; transport deletion/filter behavior remains as verified.
- [x] Initial S1 schema 26 journal, exact-byte durable outbox, independent prepared/
  published/applied cursors, causal record heads and atomic native callback/receipts.
  Twelve new journal tests plus the existing fifty v2 tests pass (62 total).
- [x] Initial desktop native capture catalog, native transaction grouping, import echo
  suppression, raw-image validation and durable journal drain. Real recurring task
  completion becomes one protected task/Activity/successor family. Unknown persistent
  history suppression is captured without a native content row; native history cache
  eviction is not a shared deletion. Local settings capture uses an explicit allowlist.
- [x] Audit supported native mutation paths transactionally, suppress import
  echoes, preserve task-completion/Activity/recurrence transaction families, and test
  real repository operations and migrations/backup/reopen.
- [x] S2 candidate discovery, resumable transfer slices, checkpoints/bootstrap, cloud-safe object
  adapter, history scaling and dataset limits independent of individual wire pages.
- [x] S3 candidate native incremental apply, deletion/restoration and source revision precedence,
  concurrent editable-state conflicts with visible resolution and dependency handling.
- [x] S4 candidate Kotlin conformance, phone durable sending/receiving for supported collections,
  status/retry/repair controls, permission-scoped progress and scheduler integration.
- [x] S5 candidate isolated v1→v2 migration, unavailable-peer upgrade handling,
  backup/rejoin/recovery and provider-relay isolation/handover.
- [x] Complete large native and delete-heavy workloads, pinned checkpoint recovery,
  final repository regression and unsigned candidate packaging/release evidence.
- [ ] Production Windows signing and live installer lifecycle in an isolated Windows
  environment. The user's running helper/registration were preserved during packaging.
- [x] Physical v2 upgrade and initial history verification on the available PC/phone:
  originals retained, separately approved receiving, real FolderSync scheduled delivery,
  native imports, durable peer acknowledgements, warm exchange and pinned recovery.
- [ ] Actual second-PC upgrade/acceptance remains unavailable. Do not retire that peer.
- [ ] Actual 24-hour interruption/collection and seven-day growth trials. Accelerated
  deterministic reliability tests are separate evidence.
- [x] Build Companion 0.13.0 (34), verify APK signature, publish to the existing private
  school-account Drive APK file, read back metadata/checksum/private sharing and mark
  the local upload manifest verified uploaded.
- [x] Verify the signed in-place physical phone upgrade after USB reconnection.
  Every original native row and saved preference survived package replacement;
  the read/write folder grant and previously active recorders are preserved.
- [x] Install delivered version 36 in place, preserve native/v2 data and preferences,
  restart the previously active recorders and verify the failed job is replaced.
- [x] Verify an unforced scheduled exchange from the repaired worker with the
  companion backgrounded and phone asleep.

## Current implementation boundaries

The available PC and phone now use v2; their initial baseline and data checks pass.
Schema 26 introduces journal/outbox,
transactional native capture, private fixed-boundary bootstrap, atomic families,
inbox, registration, acknowledgements, causal heads and sealed recovery catalogs.
Desktop controls expose explicit backed-up upgrade, conflict/restoration review,
writer retirement and checkpoint rejoin. Task/Activity/recurrence effects apply as
whole families; missing members expose no partial completion. Independent supported
channels continue around invalid peers or unapproved families. Unchanged exchanges
read metadata without replaying archive batches. The unavailable second PC has
not been upgraded or retired.

The shared-folder adapter resumes only a verified prefix of exact durable publication
bytes, checks readback, and never truncates divergent immutable objects. Protected
writer registration and next-commit indexes support constant archive work on an
unchanged run. Private download staging is separately bounded; published state and
applied acknowledgements are separate. Checkpoints retain original protected operation
objects and complete coverage; newer roots reuse byte-verified older archive objects.
Corrupt originals receive fresh immutable copies without overwriting the old bytes.
No destructive archive/tombstone garbage collection is enabled. Desktop quotas count
private SQLite/bootstrap/rejoin files and known owned recovery copies; Android counts
all retained central journal incarnations. Full disk/quota holds preserve native data.

Companion 0.13.2 (36) implements the same wire fixtures, seekable SAF
publication, durable native capture/bridge/outbox, independent supported-history
receive storage, acknowledgements, recovery and explicit rejoin. It does not implement
mobile task/calendar/reflection repositories or acknowledge those unsupported streams.
Receiving never grants collection permissions. WorkManager and FolderSync are separate
best-effort 15-minute schedules; one Sync now request runs one bounded slice, so a large
initial archive can need many requests/cycles. No always-on upload service is added.

Rejoin explicitly chooses a sealed checkpoint as the new incarnation's state. All old
drafts and queues remain in a private original backup/journal; automatic carry-forward
and incompatible legacy recurrence-ID remapping are not implemented. Review before
activation and reconcile retained drafts explicitly. Old v1 shards are preserved.
Storage limits stop replication without shortening native retention; they do not prove
indefinite growth is sustainable. Actual long-running trials remain release gates.

The available devices were explicitly cut over; retention is unchanged.
Native capture must not be mistaken for a periodic full-history
export, and journal callbacks must share the caller's transaction. Prepared bytes must
be persisted before transport, with no receiver acknowledgement needed to publish
subsequent local data.

The missing second PC is an external acceptance limit, not a reason to stop the
remaining implementation or to retire its data/identity automatically. Preserve old
shards and an explicit late-upgrade reconciliation route. Keep destructive Android
regression instrumentation emulator-only; the phone uses dedicated non-reset probes.

## December 31 implementation continuation

- Native desktop capture now freezes the causal versions visible at the actual
  mutation, with pending-raw links resolved through durable receipts. Regression
  tests distinguish a local edit during download from queued sequential local edits.
- Fixed private bootstrap snapshots use captured head versions, dependency ordering,
  paged native projection and resumable positions. Legacy tombstones are imported
  during an explicitly backed-up upgrade; version 2 uses a sibling format directory.
- The controller and desktop Devices/Sync panel have an explicit upgrade action,
  per-slice publication/application status and editable conflict review. These are
  implemented but still undergoing integration/release checks; the user's active
  installation has not been cut over.
- Android candidate **0.13.0 (34)** now has a strict v2 wire codec/schema validator,
  SAF exact-name/prefix/readback adapter, native transaction journals in the existing
  Room stores, a durable deduplicating central journal/outbox, separately staged
  receiving, and a separate read-only shared-history projection. Sharing and phone
  receiving switches are distinct. Unsupported companion collections are not applied
  or acknowledged. The phone still runs 0.12.0 (33); no physical upgrade occurred yet.
- JVM protocol tests and emulator native tests pass. The emulator tests cover a
  50,001-row native seed, native/capture rollback, duplicate bridge consumption,
  exact-byte outbox restart, separate received state and invalid-domain rollback.
  They ran only on `emulator-5554`, never the USB phone. The emulator was cold-booted
  without loading/saving its incompatible prior snapshot.
- Peer-application acknowledgements are published only after native commit. Desktop
  sender-side confirmation and progress are implemented and under focused testing.
- Remaining work includes fully bounded conflict/recovery controls, verified paged
  recovery replicas/checkpoints, retirement/rejoin quarantine, provider relay upgrade
  isolation, fair progress under damaged channels, storage quotas, cross-runtime/live
  provider acceptance, broad regression checks, final APK build and verified delivery.

### Further implementation and acceptance evidence

- FolderSync scheduling is now verified: Personal Hub every 15 minutes, global
  scheduling enabled with the user's explicit approval, Obsidian unscheduled.
- Desktop paged legacy reconciliation avoids a native all-history export on dense
  libraries. A real 50,001-task native database upgrades into private paged bootstrap
  without invoking the legacy full-snapshot builder. Legacy deletion clocks are
  staged in SQLite and seeded through bounded bootstrap pages.
- Atomic families support up to 50,000 operations / 64 MiB staged JSON while each
  publication remains bounded to eight batches / 4,096 operations. The actual
  5,000-event calendar import test passes across multiple publications. Initial
  completed task/Activity/recurrence and calendar baselines are grouped from the
  same private fixed snapshot. Missing initial Activity exposes no half-completion.
- Local edits committed during downloading drain within the native apply transaction
  before incoming provisional projection. Failed raw transactions and bootstrap
  collections remain queued while independent valid channels continue.
- Conflict review uses a transactional metadata index and bounded, paged payload
  reads. Identical legacy branches remain durable without creating false prose
  conflicts. Explicit retained-history restoration has a private paged review UI,
  typed restore operation, original content, and regression coverage through a peer.
- Desktop native commits wake coalesced automatic work; periodic fallback remains,
  with failure backoff/jitter and bounded catch-up slices. Sharing/pause/privacy gates
  remain checked before unattended vault and transport access.
- Phone code reads sealed recovery catalogs/coverage and replays original writers,
  independently verifies peer-application acknowledgements, limits private journal
  storage, and isolates invalid local channels. Received-history review is paged,
  scoped to the active folder/profile and currently approved collections.
- Phone capture preserves disabled categories' raw queues when sharing is revoked or
  the folder is disconnected. SQLite builds without JSON support do not install
  usage/playback triggers that could break native collectors. Pending-flag-only
  updates do not create fresh step/travel observations.
- Shared encrypted Python fixture decryption passes on Kotlin. Emulator-only native
  tests still pass (three tests, 0.862 s); Python focused runs include 44 tests in
  75.38 s, 23 journal/engine/runtime tests in 53.67 s, and 37 device-sync/capture
  tests in 54.21 s. These are focused intermediate checks, not final release evidence.
- The physical phone remains on 0.12.0 (33). No user-data cutover, final APK build
  script execution, in-place phone upgrade or Drive byte replacement has occurred.
  Retirement/rejoin quarantine, relay handover, broader scale/fault/soak checks,
  final regression/release gates and delivery remain outstanding. The second PC is
  unavailable and has not been retired automatically.

- Additional recovery hardening removes the 64-generation creation ceiling: a
  replaceable, optional latest-root discovery hint points only to a sealed verified
  root. Immutable announcements and original envelopes remain authoritative. Stale,
  partial hints and damaged replicas cannot advance cursors or block healthy copies.
  Automatic recovery is queued on a six-hour cadence once local bootstrap/publication
  is complete; manual checkpoint creation remains available.
- A generated, public synthetic history/recovery fixture now exercises Python-origin
  definitions, source, measurements and an unsupported task on Android. Emulator-only
  document-provider tests pass (two tests, 6.824 s): real seekable prefix resume,
  divergence without truncation, pause before provider access, sealed replica replay,
  exactly three native receipts/ACKs and no unsupported task acknowledgement.
  The provider exists only in the test APK and refuses non-emulator hardware. It
  uses framework/Java code because its separate test process does not load the
  target APK's deduplicated Kotlin runtime.
- V2-generated recurrence successors now use a deterministic occurrence UUID while
  existing occurrences retain their IDs. Concurrent offline completions keep one
  active Activity fact, with durable correction operations retaining original fact
  provenance and concurrent notes. Remote successor deletion clears local recurrence
  links so completing again after a remote undo can generate the next occurrence.
  Legacy incompatible occurrence aliases currently fail safely pending explicit
  reconciliation; a complete retirement/rejoin/alias workflow is still outstanding.

### December 31 recovery, fairness and native scale continuation

- Desktop checkpoint recovery now constructs a separate private candidate from a
  verified full original backup. It clears/rebuilds only the approved shared native
  collections in that clone, replays exactly one sealed root, and assigns a fresh
  incarnation. No live primary, registration, ACK or publication is written during
  staging. Local differences have a bounded private review page. Explicit activation
  chooses the checkpoint and retains all old versions/queues in the original backup;
  it does not automatically carry old drafts or remap incompatible recurrence IDs.
  Any intervening local transaction invalidates activation. Runtimes stop outside
  the database lock, and a final callback checks for a last-flush mutation and changed
  permission immediately before install. Automatic sync stays off afterward.
- The phone has a separate private checkpoint candidate, pinned-prefix replay,
  acknowledgement-free staging and explicit new-incarnation activation. Old central
  journals and native queues remain private, recorder originals remain native, and
  old observations are not reseeded automatically after rejoin. A multi-database
  activation hold makes an interrupted binding resumable. Receiving approval is
  required for the categories already selected for sharing.
- Desktop provider relay v2 now uses immutable collector-generation ancestry and
  immutable chunked snapshots. Concurrent offline promotions remain conflicting
  tips, retaining the last validated consumer snapshot. Explicit selection of this
  PC consumes all observed competing tips. The legacy v1 relay path remains separate.
  A focused relay regression run passed 28 tests before later budget hardening.
- Initial native location bootstrap and first native receive use batched insertion
  only for proven first versions. Existing heads, updates, deletions and restores
  use the normal causal/domain paths. A 1,000-point native regression verifies input
  validation, atomic rollback and stale replay after deletion. Local and received
  mutations retain their original source ownership and operation identities.
- The two-million-point native SQLite benchmark is in progress using only generated
  zero coordinates. Interrupted runs retained their private SQLite state. It exposed
  a metadata publication starvation bug, now fixed with dependency-first ordering,
  alternating send/receive priority, rotating collections and bounded per-stream
  publication/download work. Its partial progress is not completed scale evidence.
  The earlier 1,200-point smoke test completed with both native counts exact, four
  publications, 3,484,242 actual transfer bytes and 5,140 warm metadata bytes.
- The updated Android JVM build passes. Ten emulator native/provider tests pass in
  7.099 seconds, including pinned replay without outgoing ACKs and rejoin binding
  without deleting or reseeding recorder originals. The Python 3.12 v2 suite passes
  104 tests in 135.87 seconds. A full repository run is still in progress and has
  reported failures requiring inspection; this is not final release evidence.
- The diagnostic provider probe now includes actual seekable matching-prefix resume
  and divergent-prefix preservation. Host safety checks pass 18 tests. The physical
  phone disconnected from USB before that new probe could run; reconnection was
  requested. The installed phone remains 0.12.0 (33), with no live v2 cutover or
  in-place upgrade yet. Final build/lint, stable private APK replacement, physical
  upgrade verification, broader fault/scale checks and timed soak gates remain.


### December 31 release verification continuation

- The current Python 3.12 sync-v2 suite passes **108 tests in 160.75 seconds**.
  Repository Ruff formatting/lint and documentation consistency pass. The official
  full desktop build's regression lane passes **1,110 tests in 1,209.68 seconds**,
  with one existing Qt calendar deprecation warning. Its accelerated seven-day
  feed/watch/message growth harness also passes; that harness is not a v2 live sync
  or wall-clock soak. Packaging encountered the running native browser helper's file
  lock. Both binaries were built in `dist/sync-v2-candidate/`, preserving the recording
  process, and their archive/dependency boundary checks pass.
- The first full regression run found four legacy migration/rebuild failures from
  unconditional v2 capture triggers. Migration now drops the capture triggers before
  schema work and reinstalls them only for an explicitly active capture context.
  Default v1 databases do not install them. The affected 88 tests pass.
- The final Android build script passes **86 JVM tests**, lint and assembly. The
  complete emulator run reports **OK (67 tests), 103.334 seconds**. Two optional
  live-desktop transport fixtures were skipped without their private harnesses.
  Stale Settings selectors were corrected. The mock-location test now waits until
  provider registration, rather than only the earlier saved request flag, before
  injecting a synthetic fix. The emulator was shut down after successful testing.
- APK 0.13.0 (34) passes v2 signature verification with the existing development
  certificate. The connected Google Drive plugin replaced the original stable
  school-account file; metadata readback verifies owner-only sharing, the original
  name/parent/ID, **40,736,729 bytes**, and SHA-256
  `0832a858c815b314982eb489a0269079793c152efa6cebf90a372d585a5b2767`.
  `dist/android/drive-upload.json` is marked uploaded with verification time.
  [Existing download link](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk).
  The physical phone remains on version 33; delivery is separate from installation.
- Native-scale acceptance scripts use only generated zero coordinates, explicitly
  marked disposable data roots and local folder transport. Reproducible commands:

```powershell
python scripts/benchmark_sync_v2_native.py --directory .benchmark-data/native-scale-2000000 --records 2000000 --parallel
python scripts/benchmark_sync_v2_native.py --directory .benchmark-data/native-protected-1200 --records 1200 --encrypted --parallel
python scripts/benchmark_sync_v2_deletions.py --directory .benchmark-data/native-deletions-50001-final
python scripts/benchmark_sync_v2_checkpoints.py --directory .benchmark-data/native-deletions-50001-final
```

The checkpoint command requires a completed deletion report. Each report records its
own invocation scope. A resumed two-million-point run must not be quoted as a fresh
full-run time/byte measurement. The first deletion attempt exposed an equal-boundary
millisecond/microsecond string difference in the generated SQL fixture; the final
workload places time bounds between observations and uses a fresh directory. No
production deletion rule was changed for the benchmark. Active experiments remain
in progress until their final native-count/reopen/metadata assertions pass.

The two-million-point native test has now passed: both native databases contain
**2,000,000 points** and warm no-change exchange transfers **5,605 metadata bytes**.
The last invocation resumed from **693,248** received points, applied the remaining
**1,306,752**, and recorded **3,251.53 seconds**, **3,755,545,959 actual transfer bytes**
and 386 slices. These are resumed-segment values under concurrent local test load,
not fresh full-run latency/bytes, cloud delivery, phone RAM or battery measurements.
The protected native smoke run separately passes with **1,200 points** each,
**7.88 seconds**, **4,653,462 transfer bytes** and **10,022 warm metadata bytes**.


The delete-heavy native run passes with **50,001** suppressed native records and
**50,001** durable suppression markers on each peer, verified again after reopening
both databases. It publishes 22 units in 42 slices and transfers **101,279,320 bytes**;
the post-baseline segment takes **1,476.83 seconds** under concurrent local load.
Warm metadata exchange is **5,140 bytes**. Bulk deletion remains an expensive queued
operation; these timings are recorded rather than presented as a universal speed claim.

The completed two-million-point workload occupies **8,261,550,080 bytes** in the sender
SQLite database, **6,983,913,472 bytes** on the receiver and **1,441,752,591 bytes** in
shared original objects. Both private bootstrap snapshot directories have **zero**
remaining database bytes. These figures exclude recovery replicas/rejoin candidates.
A full private recovery preparation can require several times the database size and
may need a higher explicitly selected storage limit. Native capture remains local
while exchange is paused or quota-held; extended offline raw-journal growth still
needs the real growth/soak acceptance gate. No old archive is automatically erased.

Both Windows binaries and `PersonalHub-0.1.0-Setup.exe` are built under
`dist/sync-v2-candidate/`. Packaged v2 modules are present; archive/analysis checks find
no forbidden dependency. The isolated packaged app storage command exits successfully,
and the native helper silently refuses an unregistered browser origin. The installer
can take an explicit `HubBuildDirectory` at compile time so a candidate can be packaged
without replacing the currently running browser helper. The existing helper remains
running. The focused release/installer checks pass **10 tests** after this packaging
parameter change. Inno Setup was installed as a per-user build dependency when no
compiler was available. Installer compilation passes and checksums/SBOM/provenance are
generated. Windows artifacts are unsigned local candidates; no production update or
live user-data cutover is claimed. The live installer lifecycle harness was not run
against this user's existing app/registry identity.

The final large checkpoint test passes. A sealed catalog of **286 original objects**
adds **61,212,950 archive bytes**; a second fresh sealed checkpoint adds **zero** new
original-copy bytes. Pinned replay into an isolated native database applies **100,005
operations**, recovers all **50,001** deletion markers/suppressed records, transfers
**62,142,735 actual bytes** and completes in six bounded slices / **171.76 seconds**.
The replica's inspected storage is **303 MiB**, including **59 MiB** of known recovery
copies, below its selected 16 GiB limit. This run uses generated plaintext local
transport; protected codec/native smoke and Kotlin protected fixtures are separate
checks. It is not a physical cloud, phone battery or wall-clock growth trial.

Available automated/candidate delivery work is complete. The phone is absent from the
current USB inventory, so the added physical seek probe and signed in-place upgrade
cannot proceed. Both user installations remain on v1 pending coordinated upgrade;
there was no live history cutover and the unavailable second PC was not retired.
After phone reconnection, verify source identities/history/queues/choices/grant before
and after `adb install -r`, run the dedicated scratch probe, then complete the live
phone/PC v2 migration and convergence checks. Keep second-PC and actual 24-hour/seven-day
acceptance open. No generic installer/uninstaller lifecycle harness was run against
the user's existing registry identity.
