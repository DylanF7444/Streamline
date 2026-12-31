# Personal Hub full mobile application plan

Date: December 30, 2026. Status: proposed implementation plan; no mobile features
implemented by this document. Planning assumption: Android first, with iPhone
feasibility assessed separately. Estimates are engineering judgments, not commitments.

Follow-up priority: revamp the current Windows/Android sync before expanding the mobile
product. [Sync revamp plan](PERSONAL_HUB_SYNC_REVAMP_PLAN.md) now owns that foundation,
including its migration and acceptance gates. Its 10–16-person-week estimate replaces
the earlier 5–8-week sync placeholder below; the original mobile phase order and total
are preliminary and must be rescheduled after sync feasibility. Do not count that work
twice in the mobile estimate.

## Recommended product and scope

Evolve the existing Kotlin/Jetpack Compose companion into a standalone Personal Hub
for Android. It should support the desktop's user workflows with its own local
database, optional provider connections, and optional two-way device sync. A PC must
not be required to create tasks, write reflections, review locally stored history,
manage local events, or restore a mobile backup. Provider features require either a
connection on the phone or an explicitly selected collector's shared snapshot.

Keep the desktop working throughout. Retain the installed Android application ID
`org.personalhub.metrics`, signing identity and existing source IDs for an in-place
upgrade. A display-name change can happen independently. Preserve all existing
phone history, permissions, sharing choices and queued work during migration.

Parity means equivalent outcomes and data semantics, adapted to touch screens. It
does not mean identical window geometry or a phone collecting Windows activity.
Separate three release claims:

- **Workflow parity:** local management and review work on the phone itself.
- **Cross-device parity:** supported shared data converges between phone and PCs.
- **Collection and timing coverage:** state exactly what each OS can observe and
  when it allows background execution. Some desktop behavior has no mobile equivalent.

No AI, Local Assistant runtime, hosted account, or publicly reachable desktop port
is required. Existing read-only provider boundaries remain, except for the already
supported explicit, separately authorized Google local-event sync.

## Verified repository starting point

The inspected Android source is Companion **0.12.0 (versionCode 33)**, with
`minSdk 28`, `compileSdk 36`, and `targetSdk 35`. These are repository settings,
not a claim that they satisfy future distribution requirements. The app already uses
Compose, Room, WorkManager, Health Connect and Android Keystore-backed secret storage.
Windows uses Python/PySide6 and separate repositories and domain services.

Current Android navigation exposes Today, Screen time, Listening, Travel and Settings.
Today is primarily step collection/review. Phone collection and shared-folder history
publication are useful foundations; full tasks, calendar, feeds, watch management,
Inbox, writing, Places, and desktop-style analytics need substantial development.

Legacy desktop review/capture code remains in `MobileWorkspace.kt` and
`src/personal_hub/mobile.py`. Its bounded display downloads and create-only capture
are not standalone domain repositories. The current UI removed paired desktop review
and LAN/cloud setup in favor of shared-folder delivery. Do not present the older
[mobile workspace guide](PERSONAL_HUB_MOBILE_WORKSPACE.md) as current full functionality
or restore the old transport as a prerequisite for mobile parity.

Primary evidence:

- [Desktop specification](PERSONAL_HUB_IMPLEMENTATION_PLAN.md),
  [user guide](PERSONAL_HUB_USER_GUIDE.md), and feature-specific documents below.
- [Current device sync](PERSONAL_HUB_DEVICE_SYNC.md) and
  [Android distribution](PERSONAL_HUB_ANDROID_DISTRIBUTION.md).
- `mobile/android/app/src/main/java/org/personalhub/metrics/MainActivity.kt`,
  `CompanionTheme.kt`, `FolderSync.kt`, `Queue.kt`, and existing collectors.
- `src/personal_hub/sync/contracts.py`, `service.py`, `history.py`, and
  `src/personal_hub/ui/desktop/` for actual desktop integration.

Older paragraphs in the accumulated desktop documents sometimes describe superseded
transport and collection limits. Prefer current source and the latest dated feature
update, and freeze a reviewed capability inventory before implementation begins.

## Feature parity contract

Every row requires working management actions, loading/empty/error states, restart
behavior, accessibility, privacy and offline handling where applicable. Displaying
a downloaded list alone does not satisfy an editing workflow.

| Desktop capability | Required mobile implementation | Reuse and caveats |
| --- | --- | --- |
| Home / Today | Agenda, due/overdue tasks, news, alerts, selected message counts, source problems, logged-today and metric cards; configurable card order/visibility and shortcuts | New local projections. Stack cards on phones; offer multiple columns on tablets. Keep phone layout local rather than importing desktop pixel positions. |
| Tasks | Create/edit/delete, notes, priority, lists/tags, all-day/timed due dates, recurrence, reminders, sorting/filtering, complete/reopen/undo/archive, CSV/text import with validation preview | New repositories and Compose screens. Match desktop occurrence IDs and completion semantics. |
| Task timers | Explicit start/pause/resume, effort estimates versus automatic time goals, saved progress, optional measured Activity duration | Timers remain device-local; task estimates never become worked time. Resolve remote completion while a local timer is running. |
| Calendar | Month/week/day/agenda, selected calendars and named views, task overlays, slot-to-task creation, local event editing and removal, bounded CSV/list/iCalendar import | New local event model and touch layouts. Preserve all-day exclusive end dates, timezones and DST. Imported read-only events remain distinct from editable My calendar items. |
| Google event sync | Separate write authorization, per-item link selection, explicit Sync Google, retry-safe writes and conflict choice | Device-local bindings; do not export credentials or make receiving a shared event trigger a provider write. Outlook and unlinked provider events remain read-only. |
| Sources | Google Calendar/Gmail, Microsoft Calendar/Mail, selected Slack channels/searches, RSS/Atom, iCalendar, Canvas assignment import and changedetection.io; connect/reconnect/disable/disconnect, scopes, health and freshness | Native mobile authorization/adapters or explicitly labeled collector snapshots. Canvas private URLs stay in the vault; refresh preserves completion and deletion. |
| News | Subscriptions, include/exclude terms, read/unread, filtering, safe links, retention and digest selection | Port parser/identity/sanitization rules. Existing shared state does not synchronize feed read state. |
| Watchlists | Create/edit/enable/pause/delete/test watches; text/selector changes, price thresholds/percentage drops, restock, baseline, cooldown, observations and explainable alerts | New collection/evaluation services. Preserve script-free extraction and exact-origin controls. Background latency differs from desktop. |
| Inbox and digests | Durable read/unread/dismiss/archive, task/watch/source navigation, quiet hours, reminder/digest schedules and notification preferences | New durable attention and delivery ledgers. Keep transient message attention separate from durable alerts. |
| Messages | Bounded Gmail/Outlook/Slack summaries, local category filters, explicit body opening, safe links and clear local summaries | Direct phone connection can fetch memory-only bodies. Snapshot-consumer mode cannot open a body from the existing relay, which excludes bodies. No sending, mailbox mutation or attachments. |
| Activity | Completion facts with immutable title/list/tag/occurrence snapshots; corrected undo/recompletion; manual progress with optional entered minutes | New local transactional model. Task deletion must not erase accomplishment history. |
| Reflections | Dated private writing, search/edit/delete, durable draft autosave, daily/weekly editors | Separate reflection sharing opt-in. Failed save retains the draft and prevents accidental navigation loss. |
| Daily / Weekly review | Complete counts, entered/timer minutes, separate usage charts, selected primary-source metrics, source contributions and writing | New indexed projections. Detail paging must never truncate totals; missing values stay distinct from zero. |
| Day Replay | Timezone-aware day cursor, play/speed/scrub, per-device app/site/media lanes, step intervals, source filters, scheduled layer, uncertainty/coverage labels and offline GIF export | Port behavior and fixtures; rebuild rendering. Do not interpolate untimed daily totals or turn gaps into inactivity. |
| Screen time | Phone collection controls plus all-device Apps/Websites/Timeline/history, categories, local aliases/exclusions, trends, source filters and deletion previews | Reuse Android collection. Import PC observations for review; phone cannot observe PC apps. App and site times overlap. Phone URL collection has a separate browser limitation below. |
| Listening history | Opt-in observed playback, one-minute qualification, review/filtering, retention/deletion and separate sharing | Reuse phone media-session collector. Availability depends on player metadata and permission; observation does not prove audibility. |
| Metrics | Custom definitions/units/aggregation, manual readings and CSV/JSON import/export, primary sources, revisions, deletion/restoration, combined metrics and source breakdowns | Reuse sensor/Health Connect collection, extend management and review. Never sum overlapping step sources by default. Sleep/ring integrations remain deferred as on desktop. |
| Travel | Start/stop and adaptive sampling; recording/storage/publication health; date/source review, original versus smoothed routes, uncertainty, distance, explicit estimated road matching and exports | Retain Android collector and existing consent. Port desktop analysis. No invented missing route; online basemaps and road geometry require explicit network permission. |
| Places / visits | Map and coordinate creation, edit/delete, search, categories, favorites, visited/wanted, dated repeat visits, home view and export | New local repositories and map UI. Saved data and coordinate overview work offline; street tiles require network unless a separately licensed offline feature is added. |
| Devices / sync | Phone receives and publishes allowed Hub records, PC/phone histories and provider snapshots; device names, source selection, import controls, removal/reconnection and freshness | Major expansion of today's phone publisher. Collection, receiving, sharing and provider authority remain separate. |
| Settings / recovery | Reporting timezone, week start, themes/custom colors, text scaling, reduced motion, privacy/lock, network pause, retention/deletion, export, verified backup/restore, storage maintenance, redacted diagnostics and app updates | Replace Windows startup/tray controls with honest Android lifecycle/recording status. Vaults, live databases and platform settings never become shared files. |

Reference semantics: [task timers](PERSONAL_HUB_TASK_TIMERS.md),
[Logging](PERSONAL_HUB_LOGGING_IMPLEMENTATION.md),
[weekly review](PERSONAL_HUB_WEEKLY_REVIEW.md),
[Replay](PERSONAL_HUB_DAY_REPLAY_PLAN.md),
[screen time](PERSONAL_HUB_SCREEN_TIME.md),
[listening](PERSONAL_HUB_LISTENING_HISTORY.md),
[metrics](PERSONAL_HUB_METRICS.md),
[travel](PERSONAL_HUB_LOCATION_HISTORY.md), and
[Places](PERSONAL_HUB_PLACES_IMPLEMENTATION.md).

## Mobile navigation and interaction

Use five primary destinations: **Today, Tracking, Logging, Inbox, More**.
Tracking opens Tasks, Calendar, News and Watchlists. Logging opens Daily overview,
Weekly review, Activity, Reflection, Screen time, Listening, Metrics, Travel and
Places. More contains Sources, Devices, Sync, Settings and Help. Preserve shortcuts
to frequently used lists/calendars and remember the selected subpage locally.

Provide a context-sensitive Add action, explicit date/source filters, durable drafts,
and detail screens or sheets. Tablets/foldables use a navigation rail and list/detail
panes. Support TalkBack, large text, landscape, keyboard input and reduced motion.
Charts require equivalent accessible totals and lists. Opening a page never starts
collection, sharing, a map download or a provider connection.

Show distinct **saved locally**, **waiting to sync**, **published**, **received** and
**conflict** states. A successful folder write does not prove another device imported
it. Surface data freshness, recording gaps and the source's reporting timezone.

## Architecture and data ownership

Retain Kotlin and Compose, with feature modules over domain use cases and repositories.
Use Room for Android-owned schemas, coroutines for workers, and indexed/paged local
queries. Refactor the current large activity gradually as complete feature slices land.
Keep collectors running through their existing services, independent of navigation.

```mermaid
flowchart TD
    UI[Compose feature screens] --> UC[Typed queries and mutations]
    UC --> DB[Android local repositories / Room]
    COL[Opt-in phone collectors] --> DB
    JOB[Scheduler and reminders] --> UC
    AD[Provider adapters] --> UC
    DB <--> SY[Validated sync and durable outbox]
    SY <--> FILE[User-selected private shared-folder transport]
    FILE <--> PC[Windows Hub peers]
    AD --> GATE[Permission / privacy / network gate]
    SY --> GATE
    GATE --> NET[Provider HTTPS or document-provider access]
```

Share versioned JSON schemas, enum definitions, synthetic fixtures and behavior tests
with Python. Port domain behavior rather than importing Python controllers into Android
or sharing the live SQLite database. Existing Room schemas and desktop schemas are
different; copying one database into the other is not a migration strategy. Avoid a
desktop rewrite or a new cross-platform framework as part of this project.

Keep credentials and secret URLs in Android Keystore-backed storage. Select a maintained
storage encryption integration for expanded private writing/message/history storage and
benchmark its queries and migrations before adoption. Do not assume Room alone encrypts
content. Keep bodies memory-only and notifications redacted when locked/masked. Backups
must be explicitly exported and recoverable on a new device using user-held protection;
Keystore-bound ciphertext alone is not a portable backup. Exclude credentials and require
reauthorization after restore. Use established protection formats/libraries.

## Sync: the largest engineering dependency

### Reuse existing semantics first

Port the allowed collections in `sync/contracts.py` and their actual merge behavior:
tasks/lists, calendar imports/events, subscriptions, watches, Activity, separately
approved reflections, metric definitions/sources/measurements, locations, app/site/phone/
media usage, Places and visits, and allowlisted settings. Preserve stable identities,
origin ownership, reporting dates/timezones, revisions, restoration rules, canonical
serialization, deterministic last-write-wins and durable deletion markers.

Apply incoming data transactionally, then publish the phone's shard. Mutations and
their pending-sync state must commit together. Retries, process death and missing
acknowledgements must not duplicate tasks, completions, recurring occurrences or
measurements. Never overwrite a newer unknown-format shard with a partial old-client
view; report an upgrade requirement. Clock skew and current last-write-wins can lose
concurrent edits: show conflict counts and retain an explicitly bounded local revision
history. Any new conflict protocol requires coordinated desktop compatibility.

Retain the single provider collector / snapshot consumer model. A consumer never
contacts providers or routes write commands through the collector. Offer the phone's
independent direct-provider mode for use without a PC. Initially make phone relay
consumption the shared-provider path; phone collector publication can follow only with
the existing takeover/release semantics implemented and tested. Switching modes must
not silently combine two collectors, stale snapshots and duplicate provider items.

Device-local feed read state, Inbox dismissal state, aliases, exclusions, layout,
running timers, credentials and Google write bindings remain device-local under the
existing contract. Equivalent features do not imply that every preference/state already
syncs. Synchronizing new collections is a separate versioned desktop-and-phone extension.

### Solve capacity before claiming full history parity

Current shared history is limited to **50,000 records and 50,000 deletion markers**,
**64 MiB JSON**, **96 MiB file envelopes**, and a **256 MiB Android discovery read
budget**. Provider relay is separate at **16 MiB payload / 20 MiB file**. Local Android
travel supports **2,000,000 points** and 90-day expiry. These limits are incompatible
with assuming all local history can be exchanged in one snapshot.

At uninterrupted fixed five-second sampling, travel alone produces 17,280 points/day:
50,000 records cover about **2.9 days** before other categories. At ten seconds it is
about **5.8 days**. Adaptive stationary sampling reduces volume but does not remove
the capacity problem. Do not discard records, simplify originals, or shorten retention
silently to make synchronization succeed.

Design a new versioned history transport with bounded per-device/date chunks, incremental
publication/import, resumable cursors, deletion/restoration propagation, and a validated
manifest published only after its referenced chunks are available. Define behavior for
out-of-order cloud propagation, missing chunks, concurrent writers and interrupted writes.
Keep small mutable Hub state separately bounded. Specify safe compaction and returning
offline peers so deleted records cannot resurrect. Preserve current protection choices;
changing record partitioning must not weaken validation or protection.

Build coordinated Windows readers/writers and Android readers/writers, with migration,
rollback and an old-peer compatibility matrix before enabling the new format. This is a
cross-platform prerequisite, not an Android-only setting change. Benchmark parsing,
temporary copies and peak memory: a 96 MiB JSON envelope can require much more RAM than
its file size. Do not simply increase every bound.

### Validate the transport on actual providers

Android's [Storage Access Framework](https://developer.android.com/guide/topics/providers/document-provider)
supports participating local/cloud document providers. It does not establish that the
user's particular installed provider supports directory selection, reliable replacement,
fresh listings, atomic rename or offline access. Verify the intended folder provider on
the real phone early. Handle revoked grants, account removal and delayed propagation.

If directory operations are insufficient, evaluate a dedicated provider adapter with
minimal scopes and conditional writes, or a user-managed folder-sync app. These introduce
setup/maintenance costs; a hosted relay is a separate optional project. The connected
Drive plugin used to deliver APKs is an agent delivery tool, not an embedded app sync
backend. Keep the APK distribution folder separate from private history storage.

## Background behavior, providers and permissions

Use immediate refresh while the app is visible and best-effort constrained workers
when it is not. WorkManager periodic work has a **15-minute minimum** and may be
delayed by Doze/battery constraints; desktop one/five-minute sync and five-minute mail
polling cannot be promised in Android background mode.
See [periodic work](https://developer.android.com/reference/androidx/work/PeriodicWorkRequest).

Continuous travel/step recording uses appropriate user-started foreground services,
visible recording state and stop actions. Permission revocation, force-stop, reboot,
power restrictions and OEM behavior can create gaps. Retain explicit restart behavior
unless a separately validated design changes it. A foreground service is not permission
to run every provider poll permanently. Android restricts background service starts and
while-in-use location access; see
[foreground-service restrictions](https://developer.android.com/develop/background-work/services/fgs/restrictions-bg-start).

Persist reminders and digest delivery identities; reconcile restart/timezone changes
without replaying every missed poll. If exact task reminders are a product requirement,
validate eligibility and permission for
[exact alarms](https://developer.android.com/develop/background-work/services/alarms).
Show an approximate-delivery fallback when unavailable. Exact alarms do not guarantee
fresh remote watch data; push alerts would require separately operated infrastructure
and optional provider integrations. Do not claim instant background restock alerts.

Register mobile OAuth clients and use provider-supported native authorization flows.
Never reuse desktop loopback callbacks on Android, embed a confidential client secret,
or sign in inside an untrusted content WebView. Google documents mobile redirect and
embedded-agent restrictions in its
[installed-app OAuth guidance](https://developers.google.com/identity/protocols/oauth2/native-app).
Microsoft/Slack adapters need their own registration, tenant/workspace policies and live
account acceptance. School/work administrators may block consent independently of code.

Gmail scope verification can become a release dependency. Metadata-only access cannot
provide bodies; body opening needs an appropriate read scope. Public distribution and
any server handling of restricted data require assessment against the actual architecture.
See [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) and
[restricted-scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification).
Do not assume private testing approval covers general distribution.

Request collection permissions only when the user enables that feature. Usage access
is a separate Settings grant, as documented for
[UsageStatsManager](https://developer.android.com/reference/android/app/usage/UsageStatsManager).
Health Connect background and older-history reads have additional permissions and
availability checks; denial must preserve other app functions. See
[Health Connect reads](https://developer.android.com/health-and-fitness/health-connect/read-data).
Media observation depends on published sessions and enabled notification-listener access;
see [MediaSessionManager](https://developer.android.com/reference/android/media/session/MediaSessionManager).

Preserve SSRF defenses, DNS/redirect validation, bounded payloads and pagination,
safe HTML/XML parsing, conditional requests, concurrency limits and backoff in the
Kotlin adapters. A successful desktop adapter does not make a new mobile port safe
automatically. Webpage login walls, script-only pages and changed selectors remain
unsupported/failure cases just as they are on desktop; prefer feeds and structured data.

## Privacy and lifecycle requirements

Expose independent collection, sharing, provider access and notification controls.
Masking clears visible private data and cancels sensitive render/export work; it must
not silently change previously authorized local recording. Lock/unlock must not require
reauthorizing every source. Biometrics can protect opening the app without making every
background collection dependent on a foreground biometric prompt.

Gate networking before credentials/token refresh, DNS, provider HTTP, map assets and
document-provider operations. A cloud document-provider call can cause networking outside
the app's HTTP client. Check again before applying/publishing results after pause, lock,
source revocation or context change. Retain separate local-data actions while paused.
For mobile, propose persisting the user's transfer pause across process recreation;
document this explicit difference from the desktop's session-only refresh pause.

Defaults must not start new collection or sharing during upgrade. Carry forward existing
retention choices, bounded cleanup, deletion previews and source attribution. Explain that
turning off sharing or revoking a peer cannot erase already downloaded offline copies,
provider version history, exported GIFs or backups. App uninstall can destroy unsynced
local records and Keystore access; provide a visible backup/export path before reset.

## Platform limits and obstacle register

| Obstacle | Consequence | Planned response / release gate |
| --- | --- | --- |
| Mobile OS background scheduling | Delayed polls, uploads and notifications | Publish realistic freshness states; test locked/idle/low-power/force-stop/reboot behavior on real phones. Optional push is a later service decision. |
| History transport capacity and cloud file semantics | Large travel/usage histories cannot converge reliably today | Complete chunked protocol and provider spike before full-history parity claim. |
| Two editable databases and long offline periods | Lost edits, duplicate recurrence/completions, stale deletions returning | Preserve merge rules; test concurrent operations, clock skew, deletion/restoration, retries and returning peers across Python/Kotlin. |
| Shared Google events with local write bindings | Duplicate remote events or unintended writes | Incoming sync never triggers external writes; explicit binding/conflict/relink UI and multi-device provider tests. |
| Phone browser website tracking | Desktop native-messaging extension cannot simply run on the phone | Imported PC website history remains reviewable. Chrome mobile does not support the desktop extension path; any supported alternative browser needs a separately designed adapter. Do not substitute VPN/accessibility collection silently. |
| App/website/media observation differs by OS and app | Incomplete activity coverage | Label measured, daily-only, missing and unsupported data. No inferred work hours, background URL access, or reconstructed history. |
| Maps, road matching and GIF rendering | CPU/RAM/battery pressure and tile-network exposure | Port in cancellable workers; page raw points; bound display geometry without changing originals; keep online loading explicit and verify map licenses/attribution. |
| Provider setup, quotas and organization policy | Working code may still fail real authorization | Begin registration/consent validation early; distinguish fake-provider evidence from live-account acceptance. |
| Device loss, key loss and failed upgrades | Private writing/history loss or disclosure | Portable protected backups, migration rollback, minimum-data diagnostics and recovery tests before release. |
| Signing, target SDK and store policy | Existing debug delivery may not become a store release directly | Preserve upgrade signer; determine whether release signing needs a deliberate data-transfer migration; recheck policies/SDK at release. Never require uninstall without recovery. |
| Separate Python and Kotlin implementations | Behavioral drift and ongoing maintenance | Shared contracts/fixtures and cross-runtime acceptance cases; feature changes update both sides where needed. |

Chrome's mobile extension limitation is documented in
[Chrome Web Store compatibility help](https://support.google.com/chrome_webstore/answer/1698338?hl=en).
This does not prevent reviewing synchronized PC website records on the phone.

## iPhone feasibility

Ordinary Hub workflows (tasks, calendar, writing, feeds, watches, messages, metrics
review, Places and received PC history) are feasible candidates for a later iOS app.
Plan native SwiftUI/storage/platform adapters or evaluate Kotlin Multiplatform for
proven domain code only after Android boundaries stabilize. A new UI toolkit cannot
remove OS restrictions. iOS requires separate build/signing hardware/tooling, provider
registration, notification behavior, location/health integration and distribution work.

Do not promise identical iPhone collection parity:

- Screen Time integration requires the Family Controls distribution entitlement and
  appropriate authorization. Apple describes DeviceActivityReport as a sandboxed,
  privacy-preserving view that cannot move sensitive report content outside its
  extension or make network requests. An Android-style export of arbitrary app usage
  into Hub sync must not be assumed. See
  [entitlement approval](https://developer.apple.com/documentation/familycontrols/requesting-the-family-controls-entitlement)
  and [report restrictions](https://developer.apple.com/documentation/deviceactivity/deviceactivityreport).
- Background refresh is system scheduled. It is not an always-running desktop poller;
  see [Apple background strategies](https://developer.apple.com/documentation/backgroundtasks/choosing-background-strategies-for-your-app).
- Apple's public Music player API describes Music-app playback, not a universal
  observer of every other app. Treat cross-app listening observation as unsupported
  until an approved API with the required coverage is demonstrated. See
  [MPMusicPlayerController](https://developer.apple.com/documentation/mediaplayer/mpmusicplayercontroller).
- Health and background travel require separate consent, lifecycle and battery work;
  received PC/Android records can still be reviewed without collecting equivalent
  iPhone observations. Mobile-browser website collection needs its own scoped feasibility
  decision rather than an assumption of desktop extension compatibility.

If iPhone is required at launch, revise scope and estimates after entitlement and
collection spikes. Describe the outcome as workflow parity with declared observation
limits, rather than identical Android/iPhone tracking.

## Delivery phases and acceptance gates

Effort below assumes one experienced engineer with review and periodic access to
real Android devices/accounts. Ranges are person-weeks of implementation/verification,
include related desktop protocol work, and exclude unpredictable provider/store approval
waiting. They are deliberately preliminary; re-estimate after Phase A.

| Phase | Scope | Exit gate | Effort |
| --- | --- | --- | --- |
| A: Inventory and feasibility | Freeze parity checklist; test target folder provider, mobile OAuth, signer upgrade and large-history transport; benchmark reference phones | Running read/write folder and authorization spikes; migration design, protocol ADR, measured dataset budgets, explicit unsupported collection list | 2–3 weeks |
| B: Local foundation | Modular shell, local schemas/migrations, secure storage, privacy/network gates, diagnostics, portable backup/restore | Existing companion upgrades without loss; fully offline shell; paused operations produce zero new app-initiated network/document-provider access; backup restores on a fresh test installation | 3–5 weeks |
| C: Tasks and writing | Complete tasks/lists/recurrence/timers, local reminders, Activity, Reflection, Today and initial daily/weekly review | Airplane-mode add/edit/complete/undo/restart; exactly one recurrence successor and corrected Activity; drafts survive process death; timezone/DST tests pass | 4–6 weeks |
| D: Cross-device state and history | Two-way allowed-state sync, history chunks, PC compatibility, deletion/recovery/conflicts, existing phone collector integration | Phone and two PCs converge after independent edits, offline deletion and interrupted exchange; large retained travel fits without truncation or unbounded memory | 5–8 weeks |
| E: Calendar and providers | Local calendar, imports, Canvas, Google/Microsoft reads, RSS/news, health/reconnect flows, provider relay consumption | PC off: directly connected sources refresh; offline local events/tasks work; relay consumers stay network-inert toward providers; real-account smoke checks recorded | 4–6 weeks |
| F: Attention and writes | Watches/changedetection, Inbox/digests, Gmail/Outlook/Slack summaries/bodies, explicit Google event sync | Hostile content and SSRF cases fail safely; transitions alert once; no unintended provider mutations; actual reminder/background limits shown | 4–7 weeks |
| G: Complete Logging | Combined/custom metrics, cross-device usage/listening review, full charts/replay, Places/visits, travel analysis, road estimates, GIF/GeoJSON/data exports | Same synthetic day produces matching desktop/mobile totals, source lanes, gaps and timezone boundaries; map/export workers cancel on privacy/context changes | 5–8 weeks |
| H: Release hardening | Accessibility, battery/performance tuning, retention/storage maintenance, clean install/upgrade/recovery, real-phone soak, documentation and delivery | All parity rows have evidence or explicitly approved OS limitations; 24-hour collection and seven-day bounded-growth evidence; verified private APK delivery | 3–5 weeks |

Total: approximately **30–48 person-weeks**, roughly **7–11 months** for a solo
implementation before approval delays or major discoveries. This is a full product
port plus sync work, not a short UI reskin. The local offline task/writing release at
the end of C is approximately **9–14 person-weeks** and must be labeled partial parity.
Provider feasibility from A continues early even though complete adapters arrive later.

Critical path: transport/signing/provider feasibility → durable local model → two-way
state and scalable history → provider/analytics integration → physical-device evidence.
iOS and any hosted push/sync service are additional projects outside this estimate.

## Verification and definition of done

Use offline deterministic JVM tests and desktop pytest with fake providers, temporary
data roots and shared synthetic contract fixtures. Add Compose/emulator tests for real
workflows and database upgrades; never run destructive reset instrumentation on the
user's physical phone. Use a dedicated test device/profile for manual acceptance.

Required scenarios include concurrent task edit/complete/undo, recurrence and timer
handoff conflicts, deleted-record replay, restored backups, clock skew, source timezone
changes, DST, malformed/oversized sync files, unsupported versions, cloud partial writes,
revoked folder grants, wrong profile/protection, provider expiry/rate limits, and pause
during in-flight work. Verify sensitive content stays out of logs, crash reports,
notifications and ordinary exports. Retain architecture isolation from Local Assistant.

Use generated workloads including 10,000 tasks, 90 days of usage, dense replay days,
and the 2,000,000-point local travel bound. Measure startup, query/render latency, peak
RAM, storage growth, sync throughput and battery separately on named reference phones.
Initial proposed UX targets are local mutation p95 under 100 ms and usable warm launch
under two seconds, with no blocking network/parsing/export work on the main thread.
Battery targets must be set from the Phase A device baseline for idle, steps, adaptive
GPS and detailed GPS modes; a single universal battery percentage is not evidence.

Full mobile completion requires all feature rows and security/recovery gates to pass;
independent operation without a PC; supported cross-device convergence; preserved
companion history; explicit permission-denied and offline behavior; documented OS
limitations; and no claim of real-device/provider acceptance based only on fakes.

For each actual Android distributable update, increment `versionCode`, run
`scripts/build_android_steps.ps1`, and follow the standing private Drive publication
instructions in `AGENTS.md` and `packaging/android-drive-publication.json`. Replace the
configured APK file in place using the verified account, verify metadata, retain private
sharing, and mark `dist/android/drive-upload.json` uploaded only after verification.
If delivery is unavailable, preserve the artifact/manifest and report delivery pending.
This planning-only document does not create a distributable update.

## Planning validation

This assessment used repository source/document inspection and the linked official
platform/provider documentation. It includes no prototype measurements, live provider
authorization, physical-phone verification or implemented parity features. External
platform rules should be checked again at implementation and release time.
