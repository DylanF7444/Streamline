# Personal Hub release runbook

For incremental sync / Companion **0.13.2 (36)**, follow the acceptance matrix in
[the sync worklog](PERSONAL_HUB_SYNC_V2_WORKLOG.md). Run the complete desktop build
script, Python 3.12 v2 suite, shared-fixture generation/conformance, Android build script
and emulator native/provider/UI suites. Never run destructive regression instrumentation
on the physical phone. Run the dedicated no-restart scratch-only provider probe there.
Exercise native two-million-point bootstrap, warm no-change exchange, more than 50,000
native deletions, exact-byte crash/retry, conflict/undo, restored writer, pinned rejoin,
archive reuse/repair and concurrent relay promotion. Measure staging/recovery storage.
Do not equate accelerated reliability with actual 24-hour interruption/collection or
seven-day growth trials. Keep the unavailable physical second-PC check pending.

Build using `scripts/build_android_steps.ps1`, verify the existing signer and incremented
versionCode, then replace only the configured stable private school-account Drive APK.
Read back file identity/name/parent/size/checksum/private sharing and mark the local
upload manifest verified uploaded. Physical upgrade is `adb install -r` with matching
signer, preserving existing histories, queues, source IDs, choices and document grant.
Installing support does not activate v2. Use the backed-up explicit migration workflow
in [Device sync](PERSONAL_HUB_DEVICE_SYNC.md); preserve old v1 files and unavailable-peer
reconciliation. Do not grant previously disabled collection/sharing/receiving categories.

The December 31 candidate binaries/unsigned installer and release evidence are in
`dist/sync-v2-candidate/`. The full desktop regression gate passes 1,110 tests; packaging
was resumed separately after the running browser helper locked its normal output path.
Use PyInstaller's `--distpath` and Inno's `/DHubBuildDirectory=<absolute candidate path>`
when building beside an active helper. The live installer lifecycle harness modifies
the application registry identity and must run in an isolated Windows environment,
not against the user's active native-helper registration. The available PC and phone
passed the explicit v2 cutover, in-place phone upgrade and initial history checks on
December 31. The installed candidate remains unsigned; second-PC, isolated uninstall
and actual timed-soak acceptance remain separate gates.

For adaptive travel in Companion **0.12.0 (33)**, run the Android JVM suite, lint and
`scripts/build_android_steps.ps1`. On a disposable emulator run `TravelStorageTest`,
`TravelUiTest`, `LocationServiceTest`, `LocationQueueTest` and `PhoneFolderIdentityTest`.
Verify schema 1→2 preserves payloads and acknowledgments, writes beyond 100,000 points,
90-day expiry, no eviction at capacity, low-disk refusal, stationary/moving thresholds,
weak-signal recovery, live settings and publication health. Run desktop location/mobile
contracts and UI checks, verify the APK signature, replace the stable private school Drive
file and read back its identity, name, folder, size, checksum and sharing before marking
the local manifest uploaded. Windows needs no new build for these Android changes.
On the real phone, compare an overnight stationary period, a known walk/drive, indoor GPS
loss, motion-sensor and sensor-unavailable departure, fixed/adaptive modes and battery use.
Confirm stationary intervals do not cause false signal warnings and check folder publication
separately from PC receipt. The 50,000-record shared-folder bound remains; check its explicit
failure without deleting phone originals. No unattended restart behavior is added.

For sensor replay in Companion **0.11.5 (31)**, run the Android JVM suite and emulator
`PhoneStepsTest`, `AppTimezoneTest`, `StepsUiTest` and `AutoSyncTest`. Check schema 1/2→3
upgrades, durable timed checkpoints, acknowledged revisions, retries, pause/reboot/reset,
midnight/timezone changes, clock discontinuities and the 1,500-interval bound on DST days.
Run the shared sensor fixture through desktop replay, then the full Hub lane. Build with
`scripts/build_android_steps.ps1`, verify the APK signature and replace the configured
private school Drive file in place. Verify size/checksum/name/folder/private permissions
and mark the local manifest uploaded. Existing Windows replay requires no new build for
sensor intervals. Install over the companion, start counting, upload the approved shared
folder and sync Windows. Physically compare a known walk with the phone screen off, verify
batched delivery, pause/resume, restart recovery and daily replay. Old daily-only counts
cannot be retimed; midnight and other ambiguous differences must remain untimed.

For the December 27 workspace refactor, run the complete Hub lane and the focused
workspace, import-review and browser-export UI suites. Check all pages and Settings
sections at compact size, 175% text and high contrast. Verify keyboard mode switching,
failed reflection-save navigation, global pause, privacy clearing and lock. Rebuild Hub
and the browser helper; verify the archive includes the popup stylesheet and preserves
the standalone dependency boundary. Re-export/reload extension 0.1.11 without changing
browser permissions. Companion 0.11.1 (27) requires JVM, lint and emulator navigation,
history and deletion checks, followed by in-place publication to the configured private
school Drive file and metadata/checksum readback. Navigation must not enable collection,
sharing or permissions. See [UI refactor evidence](PERSONAL_HUB_UI_REFACTOR.md).

For the December 27 replay timeline, run replay/GIF/native replay UI tests followed by the
complete Hub lane. Verify click/drag and keyboard scrubbing on 23/25-hour days, independent
detail paging, per-device simultaneous app/site/media observations, exact phone intervals
across source/display timezones, bucket-end step counters and daily-only remainders. Check
source filtering, alias attribution, tombstone exclusion, stats-only GIFs, dense-day display
limits, truncation refusal and atomic cancellation on masking, lock, hiding and requery.
Rebuild the Windows executable and verify its archive/import boundary. Android is unchanged.
Real-device collection completeness and manual screen-reader/contrast review remain external
acceptance checks. No private GIF is automatically uploaded.

For the December 24 GPS/network correction, run the location-quality, location-history,
road-matching, Day Replay and Travel UI suites, then the full Hub lane. Build Companion
0.10.3 (24) with `scripts/build_android_steps.ps1`, verify its debug signature and replace
the configured private school Drive APK in place. Verify readback size, checksum, parent
and permissions, then mark the upload manifest uploaded. On the Galaxy phone, install
over the existing app and resume travel recording. Check stationary GPS, walking turns,
GPS loss/network fallback and recovery, approximate-only access and screen-off collection.
Compare Smoothed GPS with Recorded GPS after restarting the source-based Windows app;
original records must remain present. Synthetic tests and read-only historical analysis
do not establish physical GPS accuracy or battery behavior.

For website favicons (extension 0.1.9), run browser favicon Python/Qt tests and the
Node extension tests, then the full Hub lane. Rebuild Hub and its native helper.
In Chrome, Edge and Brave, re-export/reload the extension, check any added favicon
permission, revisit a public site and verify its icon appears in Websites and exact
history. Verify offline reuse, no requests to websites/icon services, missing-icon
initials, private/excluded pages, masking, lock, idle, tab changes during loads,
history deletion and active database restore. Confirm old extension/helper pairs
degrade to initials while recording continues. Fake APIs do not prove live cache
behavior or packaged browser interoperation.

For direct listening history, run playback, device-sync, replay and Qt listening tests,
then the full Hub lane. Verify frozen PyWinRT projection tables and native media API access,
not just imports. Build Android via `scripts/build_android_steps.ps1`; compile and, when a
device is available, execute the new Room instrumentation tests. Publish the versioned APK
in place using the configured school Drive account and verify metadata/checksum. Real-device
notification grant/revoke, background playback, OEM power behavior and Windows player
compatibility remain acceptance checks. See [Listening history](PERSONAL_HUB_LISTENING_HISTORY.md).

For the December 15 shared-sync responsiveness fix, add `--usage-intervals 2500 --shared-sync`
to the desktop benchmark. Compare snapshot/rebase lock duration and SQL work separately
from provider/folder timing. Run sync performance, device sync, existing sync and the UI
performance/manual-sync/weekly-review/focus tests, then the full Hub lane. Check that timers
yield to both locks, pending completion survives deferral, privacy clearing is immediate,
manual sync permits navigation and cancels on pause/context change, and edits/deletions
still rebase correctly. Restart and retest the laptop with its normal workload; desktop
synthetic timings alone do not establish that device's responsiveness.

For the December 13 Metrics/Travel freeze fix, run the desktop benchmark with
`--usage-intervals 2500 --travel-fixes 598`. Include visible table population, repeated
Travel refreshes, a saved combined usage card and Qt event processing. Verify delegate
sizing work is bounded, selected-section ticks avoid hidden queries, unchanged cells
retain selection/scroll, masking clears tables and reload works after unmasking. Run
the combined-usage ownership work-budget and suppression tests before packaging.

December 13 navigation follow-up: add `--usage-intervals 2500 --online-map` to the desktop
performance benchmark to exercise populated Day Replay and actual map-widget initialization
with offline fake map responses. Check native-page response separately from online-map
readiness. Regression coverage must retain local/shared/legacy ownership totals, a bounded
SQLite work count, worker-thread TLS setup and cancellation of pending map startup on
navigation, hide, pause, masking and shutdown.

For the December 12 desktop responsiveness update, run
`scripts/benchmark_desktop_performance.py` with 300 and 10,000 synthetic tasks and the full
Hub test lane. See [Desktop responsiveness](PERSONAL_HUB_PERFORMANCE.md) for baseline
measurements and limitations. Check real-window scrolling, paging, filters, navigation,
recording and shared-folder loss/reconnection before release. Metadata-only UI sync status
shows saved configuration and the last exchange result; it does not probe connectivity.

December 12, 2026 shared-folder-only update: current phone setup uses the shared folder in
[Desktop, laptop and phone](PERSONAL_HUB_DEVICE_SYNC.md). Metrics → Shared folder replaces
Devices and transfer. Registration, pairing, per-source upload permission controls and paired
desktop review are retired from the current UI; LAN/cloud automatic delivery no longer starts.
Existing source identities, history, credentials and backend compatibility remain local. Folder
imports require the phone share choices and matching PC history categories. Companion 0.8.5
(versionCode 17) fixes slash-containing step hashes, and Windows reads verified 0.8.4 hashes.
Older transport setup instructions below describe the previous releases.


November 30, 2026 shared-device gate: follow `PERSONAL_HUB_DEVICE_SYNC.md`. Run
`tests/test_device_sync.py`, `tests/ui/test_device_sync_ui.py`, existing sync/metrics/location/
usage suites and the complete Hub lane. Verify schema 21 → 22, independent PC identities on
backup restore, category opt-out without deletion, durable deletion and explicit restoration,
mid-sync edits, vault-only automatic authority, pause/lock/masking and phone LAN/cloud receipt.
Build Android with `scripts/build_android_steps.ps1`, including ScreenTimeWire JVM coverage,
and build desktop packages. Replace the stable private Drive APK and verify metadata/manifest.
Actual two-PC folder propagation and physical-phone battery/network acceptance remain separate.

November 30, 2026 companion review/capture: follow
`PERSONAL_HUB_MOBILE_WORKSPACE.md`. Validate the new desktop API and Metrics permission
dialog, build both desktop and Android artifacts, and compile/run the new MobileProtocol,
MobileData and MobileUi test cases where a device is available. Existing phone-surface UI
tests now navigate through Phone & connection. Verify offline pages, capture/retry,
source identity, masking/pause/revocation and queue recovery. Replace the stable private
Drive APK only after the Android build gates pass. Do not claim real-device acceptance
from compilation or fake transport tests.

November 28, 2026 encrypted companion relay: run `python -m pytest tests/test_cloud_relay.py tests/ui/test_cloud_relay_ui.py -q`, then the complete Hub lane and `scripts/build_android_steps.ps1`. Deploy and test a private public-HTTPS relay with a synthetic source before real health data. Exercise Wi-Fi/cellular consent, PC offline upload/receipt recovery, source/travel revocation, lock/network pause, corrupted batches and disconnect. Review `PERSONAL_HUB_CLOUD_RELAY.md` and publish the APK using the configured private stable Drive file. Live deployment and physical-phone acceptance remain separate from offline tests.

This runbook produces and verifies Personal Hub independently from Local Assistant. A local
unsigned candidate is useful implementation evidence but must not be published as a release.

## Required environment

- Windows x64 with Python 3.12.
- Inno Setup 6 for the installer.
- A code-signing certificate accessible to `signtool.exe` for public releases.
- An Ed25519 private key stored outside the repository and an associated public key/key ID in
  the update trust configuration.
- A credential-free HTTPS update origin.
- Clean Windows VM snapshots with and without Local Assistant installed.
- Project-owned Google/Microsoft/Slack OAuth registrations, a non-production Canvas iCalendar
  feed, and non-production test accounts.

Never commit private keys, certificates, tokens, local databases, generated installers, or
machine-specific paths.

## Source and regression gates

For companion 0.4.0 screen time, run `scripts/build_android_steps.ps1` and the Android
instrumentation suite on an isolated emulator. Verify Usage access allow/deny/revocation,
app switching, lock/screen-off, delayed background checks, pause gaps, 30-day review and
confirmed deletion on a physical phone. Screen-time history remains phone-local. Follow
`PERSONAL_HUB_ANDROID_DISTRIBUTION.md` to replace and verify the stable private APK file.

From the repository root:

```powershell
python -m pip install -e ".[desktop,build,test,dev,ui-test]"
python -m ruff format --check .
python -m ruff check .
python scripts/check_documentation_consistency.py
python scripts/check_personal_hub_imports.py --output .benchmark-data/personal-hub-imports.json
$env:QT_QPA_PLATFORM = "offscreen"
powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane fast
powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane all
python -m pytest -q tests/test_sync.py
git diff --check
```

The import report must contain no Local Assistant namespace and no Qt module before explicit
desktop launch. All tests are offline by default. Local Assistant regression and coexistence
checks are performed from that product's repository or on the clean coexistence VM; the Hub
repository never installs Local Assistant as a test dependency.

## Reliability gates

Run the deterministic seven-day state-growth test:

```powershell
python scripts/run_personal_hub_reliability.py --mode accelerated --output .benchmark-data/personal-hub-seven-day.json
```

The report must show 168 virtual hours, six daily restarts, SQLite integrity, no duplicate
alerts, and feed/watch/message counts within configured limits. It must also show
`qualifies_as_24_hour_wall_clock_soak: false`.

Run a separate 24-hour elapsed tray soak in a release-like environment with representative
active fake or approved test sources:

```powershell
python scripts/run_personal_hub_reliability.py --mode wall-clock --hours 24 --output .benchmark-data/personal-hub-24-hour-soak.json
```

Do not accelerate or backdate this gate. Record start/end UTC, OS/build, power and
sleep/resume events, source set, refresh/failure counts, memory/database size, database
integrity, and any UI freeze or notification duplication.

## Build and package inspection

```powershell
python -m PyInstaller --clean --noconfirm packaging/personal-hub.spec
python scripts/verify_personal_hub_package.py dist/PersonalHub.exe --analysis build/personal-hub/Analysis-00.toc --output .benchmark-data/personal-hub-package.json
```

The verifier must find `personal_hub` and `PySide6` and reject any `assistant`,
`faster_whisper`, `ctranslate2`, `sounddevice`, `onnxruntime`, `openwakeword`, `playwright`,
`qasync`, `keyboard`, `numpy`, `torch`, or `transformers` entry. Inspect PyInstaller warnings;
do not waive a missing required provider/runtime module without an executable smoke test.
The same boundary excludes test/development and unrelated vision/database-driver modules such
as Hypothesis, pytest, mypy, Ruff, Pillow, pytesseract, and psycopg2.

## Sign executable and compile installer

Supply a certificate thumbprint only through the environment or command parameter:

```powershell
$env:PERSONAL_HUB_SIGNING_THUMBPRINT = "<release certificate thumbprint>"
powershell -ExecutionPolicy Bypass -File scripts/build_personal_hub.ps1 -SigningThumbprint $env:PERSONAL_HUB_SIGNING_THUMBPRINT
```

The build script timestamps and verifies `dist\PersonalHub.exe`, compiles
`packaging\personal-hub-installer.iss`, then signs and verifies the installer when Inno and
the certificate are available. Confirm the installer uses:

- product `Personal Hub` and executable `PersonalHub.exe`;
- AppId `{A42B9C7D-8D03-4F7E-AD72-30DBE72F62A1}`;
- `%LOCALAPPDATA%\Programs\PersonalHub`;
- startup value `PersonalHub`;
- no Local Assistant path, AppId, registry value, or file operation.

## Installer lifecycle and coexistence

First run the isolated local harness:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/verify_personal_hub_installer.ps1 `
  -Installer dist/personal-hub/PersonalHub-0.1.0-Setup.exe `
  -AssistantExecutable "$env:LOCALAPPDATA\Programs\LocalAssistant\LocalAssistant.exe" `
  -AssistantDatabase "$env:LOCALAPPDATA\LocalAssistant\assistant.db" `
  -Output .benchmark-data/personal-hub-installer-lifecycle.json
```

Omit an optional Assistant path only when that artifact truly is absent. The harness performs
clean install, same-version upgrade, preserve-data uninstall, delete-data uninstall, startup
cleanup, and before/after Assistant hashes in a validated unique temporary directory.

Repeat on clean VM snapshots:

1. Install and launch Hub without Local Assistant, including an offline first launch.
2. Create tasks, a feed, and a watch; restart and verify them.
3. Back up the Hub database, upgrade, and confirm schema/data.
4. Exercise update staging/apply and rollback to the exact prior signed executable.
5. Uninstall preserving data, reinstall, and confirm recovery.
6. Uninstall deleting data and confirm binaries/startup/data removal.
7. On the coexistence snapshot, hash/export Local Assistant executable, database, credential
   namespace metadata, settings, startup value, and behavior before the Hub lifecycle.
8. Install, run, upgrade, rollback, and uninstall Hub; prove all Assistant artifacts and
   behavior are unchanged and both processes/mutexes coexist.

For the cross-device sync acceptance, use two isolated Hub data roots and one temporary shared
folder:

1. Configure the same folder and passphrase on both profiles, create a task, imported calendar
   item, feed subscription, and watch definition on the first device, and verify they arrive on
   the second after an explicit **Sync now**.
2. Edit records on each device, exercise a deletion while the other device is offline, and verify
   deterministic last-write-wins behavior, conflict reporting, and deletion tombstones after the
   next sync.
3. Retry with a wrong passphrase, a tampered shard, and a shard from a different profile. Each
   attempt must fail without replacing the receiving database or exposing a raw error.
4. Confirm `.sync` shard bytes do not contain recognizable task text, provider payloads, OAuth
   tokens, private iCalendar URLs, or vault material. Confirm the credential vault and raw local
   provider caches remain outside the shared folder.

For provider relay acceptance, use one collector and one consumer with isolated Hub data roots and
the same temporary shared folder:

1. Set the first device to **Provider collector**, enable the calendar, message-summary, feed, and
   watch categories, connect test accounts, then refresh its configured sources and choose **Sync
   now**. Confirm exactly one `provider.relay` file is atomically replaced.
2. Set the second device to **Snapshot consumer** and choose **Sync now**. Verify the selected
   calendar events, bounded message summaries, retained feed entries, watch observations/alerts,
   and alert Inbox rows appear. Verify message bodies, credentials, provider connection metadata,
   private iCalendar feed URLs, and Google write bindings are absent from decrypted relay data.
3. Disconnect the collector from the network and keep the consumer online. Confirm consumer
   refresh, message-body open, and Google event sync make no provider requests, while the last
   received snapshots remain visible with stale/offline status. Reconnect only the shared folder
   transport and sync again; the consumer must receive the same validated snapshot without the
   collector process running.
4. Try a wrong passphrase, modified relay bytes, multiple collector shards, a foreign-profile
   relay, malformed bounded content, and an expired relay. Each must fail or expire safely
   without replacing a previously validated consumer cache or exposing provider payloads in logs.
5. Turn off each receive category, sync, and confirm future content in that category is hidden.
   Confirm consumer role persists across restart and continues to force provider access off.
6. Update/restart both Windows peers. Promote the consumer, sync it, then sync the former
   collector. Confirm the old collector becomes a consumer, both show the new collector ID,
   and there is one active provider file. Repeat in reverse, then demote to consumer/local
   and verify only that PC's publication is retired. Repeat with an offline restart, pause,
   both protection modes, legacy per-device files and interrupted publication/cleanup.
   Run `tests/test_provider_relay_switching.py`, existing sync/device-sync/performance and
   native sync UI suites. Preserve invalid/foreign-profile files and history shards.
   Actual Drive propagation/concurrent edits require separate two-PC acceptance.

The collector must be running and online when fresh provider data needs to be collected and
published. It is not an always-on relay server. A cloud file provider remains the user's file
transport and must upload the collector shard before consumers can download it.

This acceptance is manual and offline from providers; a cloud file provider, if used, is only the
user-managed transport and does not replace the local security checks.

## SBOM, provenance, and update signatures

Keep the Ed25519 key outside the repository and use a credential-free HTTPS base URL:

```powershell
python scripts/generate_personal_hub_release.py `
  --artifact dist/PersonalHub.exe `
  --artifact dist/personal-hub/PersonalHub-0.1.0-Setup.exe `
  --output-dir dist/personal-hub/release `
  --authenticode-signed `
  --require-clean `
  --signing-key "D:\secure\personal-hub-release-key.pem" `
  --key-id "personal-hub-2026-01" `
  --artifact-url-base "https://updates.example.com/personal-hub/"
```

Verify every SHA-256 checksum, detached signature, CycloneDX component list, source commit/tree
identity, SLSA/in-toto provenance subject, product/channel, semantic version, schema minimum,
and HTTPS artifact URL. Exercise wrong-key, tamper, downgrade, truncated artifact, apply
failure, and rollback tests. An ephemeral test signature never satisfies this gate.

## Live-provider acceptance

For the optional Google calendar sync extension, use a non-production account and calendar:
verify read-only setup by default, explicitly enable local-event sync and reauthorize, create
one local-only and one linked item offline, restart, then use **Sync Google**. Confirm only
the linked item uploads. Edit it at Google and sync to verify local persistence; edit it in
both places to verify conflict review and each resolution choice. Retry an uncertain insert
without duplicates, pause network refresh to verify no token or API access, and remove
items in each direction to confirm the documented retained-copy behavior. Capture consent
for `calendar.events` and fixed event POST/PATCH requests with `sendUpdates=none`; confirm
no invitation, response, or remote DELETE request. This manual account check is distinct
from deterministic fake-provider coverage.

Use synthetic accounts with no private production content:

- Google Calendar and Outlook Calendar: authorize exact read scopes, select one calendar,
  verify bounded events/Today/masking/offline/stale/disconnect, and confirm no write grant.
- Gmail and Outlook Mail: select one unread folder/query, prove summary listing makes no body
  calls, explicitly open one sanitized body, verify remote content is blocked, clear local
  summaries, and prove provider mail is unchanged.
- Slack: select only approved channels or a saved query, verify bounded results, and confirm
  no post/reaction/upload scope or operation.
- Canvas Student: paste a rotated non-production private iCalendar URL, verify every concrete
  feed item creates one due-dated task and appears in Calendar, refresh without duplicates,
  complete a task and confirm refresh does not reopen it, then enable **Remove completed tasks
  after due date**. Confirm local maintenance removes a completed past-due local task and a
  Canvas task, retains open/undated tasks, and keeps a durable Personal Hub marker that prevents
  the Canvas task from returning after refresh or restart. Disconnect and confirm the feed URL
  is removed while other local tasks remain; Canvas itself must be unchanged.
- RSS/watch: include hostile redirect/private-address/oversize/malformed cases against a
  controlled server and confirm one source failure does not stale successful sources.

Capture provider consent screens/scopes, request method/endpoints, result counts, disconnect
behavior, and redacted logs. Never record tokens or real message content.

## Accessibility review

For Places acceptance, open **Logging → Places** online with a temporary Hub profile; pan
from world view to a campus, verify attribution, create pins, cluster/expand several nearby
places, save/return to a home view, edit a place and log/backdate repeat visits. Verify local
search and all category/status/favorite filters, visit deletion, cascading place deletion,
restart, backup/restore and JSON export. Confirm no names/notes/visits enter provider requests
or shared-folder/relay snapshots. Pause network refresh, mask, and lock while tiles load;
verify no new resource requests and native offline access. Leave Places, hide to tray and
quit during loads; check cancellation and shutdown. Test a blocked/unavailable provider and
unsupported WebGL recovery without losing local data. Review keyboard-only alternatives,
map graphics, attribution/credits and minimum-size/high-contrast layouts at 100–175% text.

For Tracking/Logging acceptance, also verify mode and per-mode page memory across restart;
completion/retry/recurrence/undo/recompletion without duplicate active history; preserved
snapshots after task edits and cleanup; manual progress on open tasks; dated reflection
autosave, search, edit, deletion, and failed-save recovery; local date and list/tag filters;
duration-not-tracked labeling; and the optional Logged today widget. Test masking and lock
with an active draft and capture dialog. Back up, export, delete, and restore both record
types. Review explicit history deletion counts before applying. With two temporary roots,
verify Activity sync, separate reflection opt-in on both devices, opt-out without inferred
deletions, correction/tombstone merging, and no Logging data in the collector relay. No real
provider account is required for these checks.

For Weekly review, use synthetic local records to verify Monday–Sunday navigation across
month/year and DST boundaries, This week rollover, retained historical selection, full totals
with paginated details, undone completion exclusion and day links into Daily overview.
Check that entered/timed work, app usage and site usage stay separate; missing observations
must not imply zero time worked. Choose primary-source metrics with sum/latest/mean and
missing/zero values. Write multiple weekly reflections, select existing dated writing,
exercise failed-save navigation guards and mask/lock recovery, and verify backup/export/
restore/deletion and the existing separate reflection-sync opt-in. Review keyboard focus,
minimum-size/175% layouts and minute refresh without enabling recording or provider access.

Run automated UI tests, then manually review at 720×460, 100–175% Hub text scale, Windows
high contrast, keyboard-only operation, reduced motion, Narrator, and at least one additional
screen reader. Confirm navigation order, visible focus, names/roles/states, list/action
relationships, masked-state announcements, no color-only status, and no refresh-induced focus
loss. Record findings in `PERSONAL_HUB_ACCESSIBILITY_REVIEW.md` and block release on critical
or high-severity issues.

## Release approval checklist

A public 1.0 is approved only when all of the following are recorded against the same clean
commit and artifact hashes:

- every Phase 0–7 deterministic and regression gate passes;
- actual 24-hour tray soak and accelerated seven-day growth pass;
- clean-VM fresh install, upgrade, backup/restore, update rollback, both uninstall choices,
  and coexistence pass;
- live-provider minimum-scope workflows pass;
- executable and installer Authenticode signatures verify;
- update/release/SBOM/provenance detached signatures verify with the release public key;
- manual accessibility review has no blocking findings;
- user/privacy documentation matches the candidate.

Phase 8 AI work is optional, disabled, and not a condition of non-AI 1.0.

## Metrics extension gate

For interval LAN sync (Companion 0.4.2), pair each source once, enable the desktop receiver
startup option, and restart both apps/devices. Confirm the saved pin/credentials and address/
port are reused without a new pairing string. Check 15/30/60 minute settings, pause and
reopening persistence, unique worker updates and queued delivery without background Health
Connect read access. Verify local Wi-Fi without internet, unreachable PC, cellular/VPN skips,
snapshot mode, independent travel consent, receiver lock/network pause/resume and explicit
Stop disabling startup. Android scheduling/force-stop and battery behavior require a physical
phone; emulator cases do not establish exact interval timing or reboot/battery acceptance.

The November 24 location extension additionally requires `tests/test_location_history.py`,
`tests/ui/test_travel_ui.py`, location receiver tests and the Kotlin location tests. Build
both applications and verify schema 19 → 20 migration, backup/restore, separate receipt
permission, duplicate-safe LAN/file delivery, retention/deletion suppression, daily/weekly
timezone/DST queries and renderer privacy/pause/shutdown. Actual all-day recording requires
a physical phone walk/drive, screen-off/battery, coarse/fine/revoked permissions, provider
loss and reboot checks. Follow `PERSONAL_HUB_LOCATION_HISTORY.md`; emulator GPS injection
is synthetic evidence and never proves physical accuracy or battery life.

Browser site tracking additionally requires the packaged PersonalHubBrowserHost.exe and
the bundled extension assets. Run the browser Python/UI and Node tests and perform the
Chrome/Edge/Brave setup, permission, focus, idle, lock, restore, disconnect and uninstall checks
in `PERSONAL_HUB_BROWSER_TIME.md`. Sign the helper with the desktop executable.


Run tests/test_metrics.py, tests/test_metrics_receiver.py and tests/ui/test_metrics_ui.py,
then the complete Hub lane. Build the Android companion and run its JVM tests using the
commands in PERSONAL_HUB_METRICS.md. Actual step collection, Android permission UI and
battery restrictions require device acceptance; record those separately from loopback and
fixture evidence. Verify snapshots and LAN delivery of the same records deduplicate.
For Personal Hub Steps 0.2.0, also verify motion permission denial/revocation, the ongoing
counting notification, actual phone walking with screen off, pause/resume, phone reboot,
midnight and queue recovery. Verify a 0.1.0 upgrade retains Health Connect history and
source identity, and switching phone/Health Connect sources keeps totals separate. Follow
PERSONAL_HUB_ANDROID_STEPS.md; sensor accuracy and battery behavior require a real phone.
Do not include device credentials, TLS private keys, SDK installations or signing keys in
release/source artifacts. Inspect the desktop package after adding aiohttp.


### Background recording indicators (November 15, 2026)

In a packaged build, verify both tray marks at Windows display scales and with Narrator.
Apps are left, sites right; letters and menu text supplement colors. Test independent
starts/pauses from the tray, Review screen time, idle/exclusion gaps, sleep/wake, privacy
mask and lock/unlock, storage failure and shutdown. Check the tooltip fits and contains
no app/site identity. Ensure last-save times disappear during privacy masking and lock.

With extension 0.1.3 and the rebuilt helper in Chrome, Edge and Brave, pin the extension
and verify REC follows a saved matching foreground site interval. Check WAIT on tab switch,
internal/private/excluded pages, browser focus loss and idle; OFF on extension pause;
! on missing/unauthorized/crashed or unresponsive helper. Withhold native responses and
verify REC clears after the twelve-second response deadline plus at most one two-second
timer tick. Verify Hub pause/lock/exit clears REC, reload/reconnect starts at WAIT, old
helpers never claim REC, and no popup opens automatically. These live checks are separate
from the offline fake-browser and Qt regression tests.

With extension 0.1.6 and the updated Hub/helper, confirm the badge shows saved daily
focused-site time with the green recording icon. Open the popup and compare its daily
total, top-eight distribution, Other subtotal and current-site duration against Hub's
same-day site summary in the configured timezone. Check a site outside the top eight,
switch sites with native replies in flight, and exercise midnight/DST, zero history,
privacy masking/unmasking, idle, pause, exclusions, disconnect and stale responses.
Masking must clear usage on the next heartbeat while retaining collection. Confirm
extension storage has no hostname/time summaries and old helpers degrade to REC/WAIT.
Re-export/reload the extension and restart the updated Hub after rebuilding the helper.


### Automatic recording on launch (November 15, 2026)

On Windows, launch with no recording preferences: app and browser recording should be
enabled, with each indicator reflecting eligible samples or a waiting reason. Browser
permissions and extension enablement are still required. Uncheck either visible startup
option, quit normally and relaunch; only that recorder should stay paused. Verify an
explicit saved false survives upgrades, exclusions/rules survive changing startup options,
and controls save immediately without changing the current recording state. Pause must
remain paused until an explicit Start or the next launch with startup enabled. Check
privacy masking, lock, database restore and unsupported-platform behavior. These controls
do not change whether Hub starts with Windows; that is the separate existing preference.
