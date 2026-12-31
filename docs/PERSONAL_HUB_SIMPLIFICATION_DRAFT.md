# Personal Hub simplification draft

Date: December 27, 2026

Status: Revised draft incorporating the user's decisions to retain both provider-access
options and archive retired data. No application changes are made by this document.

## Intended result

Simplify provider sharing while retaining independent connections and one-PC-to-other-PC
provider delivery. Remove legacy phone networking, News/RSS and Watchlists. Keep the
desktop, laptop and Android companion useful through the existing shared folder.
Replace Daily overview and Weekly review with one Overview offering Day, Week, Month and
Year. Preserve tasks, calendars, messages, Activity, Reflection, recording and retained
device histories.

The documented device arrangement is two full Windows hubs and one Android companion,
using a user-managed shared folder. This draft preserves that arrangement; it does not
claim to have inspected live settings, account connections or private device files.

## Confirmed decisions

| Decision | User choice | Consequence |
| --- | --- | --- |
| Provider access | Maintain both options | A PC can connect directly to providers, or use calendar/message summaries supplied by another PC through the shared folder. Replace technical role controls with a simpler setup. |
| Existing News/Watchlists data | Archive | Preserve definitions, retained history and related attention records in an inactive local archive before removing them from active data. Archives remain available for export or explicit deletion. |

This revises the original collector-removal scope: the provider-sharing capability stays.
Its technical collector/consumer vocabulary and unnecessary setup controls are simplified;
the minimum shared-folder snapshot mechanism remains because one-PC provider delivery
requires it. It is separate from the legacy phone LAN/cloud transports being removed.

Other proposed defaults: calendar months and years, Monday–Sunday weeks, Day Replay in
Day mode, ordinary dated reflections for period writing, and retained file-based recovery
exports. These defaults can be changed while reviewing the draft.

## 1. Keep one device synchronization model

### User experience

Settings → Sync contains the shared folder, protection, Sync now, automatic sync schedule,
data categories, last result and device snapshot ages. Settings → Devices retains local
names, device/source identity, peer import controls, source choices and confirmed deletion.
Provider setup offers two plain-language choices: **Connect accounts on this PC** and
**Use shared provider data from another PC**. A directly connected PC can separately enable
**Share calendars and message summaries with my other PC**. Show the supplying device,
last update and a clear connection/sharing status without a separate role-management panel.

Keep the existing folder and profile identity, device/source IDs, passphrase/protection,
saved automatic schedules and permitted sharing categories. The target upgrade should
not require choosing a new folder, resetting a phone, re-pairing, or granting collection
permission again. Validate upgrade compatibility before release rather than promising
that deleting the role controls alone achieves it.

### Transfers that remain

- Desktop ↔ laptop: tasks/lists, local authored/imported calendar records, Activity,
  separately opted-in reflections, and permitted app/site/phone usage, listening,
  metrics, travel, Places and visits.
- Android → shared folder → either PC: separately approved steps, app usage including
  exact intervals where available, listening and travel, with original source identities.
- Manual and scheduled PC exchanges, plus manual and scheduled Android folder uploads.
- Optional PC-to-PC provider calendar and message-summary snapshots through that same
  folder, independent of the local task/history sharing categories.
- Original timestamps/timezones, source revisions, deduplication, deletion suppression,
  explicit restoration, conflict reporting, source icons and existing size/record bounds.
- Independent local databases, credentials, recording controls and provider permissions.

Phone delivery must work when both PCs are offline, with import after the folder client
delivers the phone shard. Either PC can collect and work while the other is unavailable.
Overview reads histories already on that PC; it does not poll the phone or another PC.

### Simplify provider access while keeping both options

**Connect accounts on this PC:** preserve direct Google/Outlook calendar and
Gmail/Outlook/Slack connections. Each PC may use this option independently. Sharing is
optional and limited to already loaded calendar snapshots and retained message summaries.
Preserve the existing calendar/message sharing consent; omit News and Watchlists choices.

**Use shared provider data from another PC:** select the supplying PC and read its permitted
snapshots during existing folder sync, without requiring provider credentials on this PC.
The supplying PC refreshes/publishes while running; the receiving PC keeps last-received
data with explicit age/stale/expired states while that PC is offline. Preserve existing
snapshot retention/expiry limits. Do not add a live connection, public service or phone relay.

Retain a single selected publisher for shared provider snapshots, using the existing
`provider.relay` mechanism and safe ownership/conflict checks. Default receiving setup to
the current known publisher so upgrading does not require reconfiguration. Changing the
supplying PC is one explicit action with status; avoid automatic elections, silent fallback
to local credentials or two competing publishers. A failed change preserves the last usable
snapshot. Another directly connected PC may refresh its own providers without publishing.

The provider-view choice applies to provider data on that PC; keep one authoritative path
for those views at a time. Do not merge local and shared copies of the same provider items
into duplicate Calendar/Messages rows. Local authored/imported calendars and ordinary shared
Hub records remain visible in either choice. Do not forward received snapshots as if locally
collected, and do not fetch full message bodies from the publishing PC. Shared summaries
offer safe provider links; full-body fetching remains a direct-connection capability.

Provider passwords/tokens, private feed URLs, full message bodies, connection grants and
Google event-write bindings remain local. Existing selected local Google event sync remains
explicit and separately authorized on a directly connected PC. Reading a shared event grants
no provider-write authority. Lock, privacy and network-pause gates remain in force.

Migrate existing local/collector/consumer settings into these simpler choices without
launching sign-in, enabling a new provider, expanding sharing or changing the selected source
of provider data. Preserve existing sharing state and device identity. Already received
summaries keep their originating PC and original freshness rather than looking newly fetched.

Local Hub records originally created from a provider, such as Canvas tasks, continue
through ordinary record sync. Before enabling the same Canvas feed on both PCs, verify
that existing source/assignment identities update those records without duplicates or
overwriting local completion. Keep it configured on one PC if that is the working setup.

Keep bounded compatibility for existing relay files during the coordinated upgrade. Retire
obsolete legacy filenames only after validating a usable current publication, using existing
safe migration behavior. Remove News/Watchlists payloads from future provider publications;
legacy payloads go through the retirement policy rather than appearing in the active app.

## 2. Retire legacy phone transports

Remove the following from production startup, execution paths, UI, settings, packaging,
scripts and active setup documentation:

- Phone LAN receiver/server, pairing codes, certificate-pin enrollment, saved paired
  sessions, LAN upload endpoints and automatic LAN jobs.
- Self-hosted phone cloud-relay server/client, mailbox polling, acknowledgments and jobs.
- Paired phone desktop-review downloads and mobile task/progress/reflection capture.
- Old device receipt/read/capture grants whose only purpose was those transports.

Remove unused Android network jobs/services and stale enrollment credentials once their
ownership is verified. Preserve the Android shared-folder grant, its protected passphrase,
phone database, device/source IDs, recording settings and independent share toggles.
Do not equate a legacy delivery queue with the only copy of recorded history: verify that
retained originals remain exportable and publishable through the shared folder first.

Keep collection permissions required by step sensing/Health Connect, Usage access, media
sessions and GPS. Keep Android's document-provider folder access and background folder
upload scheduling. Remove only manifest permissions/services proven unused afterward.

Manual encrypted snapshot files are file-based recovery, not LAN/cloud pairing. The
proposed scope preserves existing useful recovery exports without rebuilding a second
phone setup flow. Normal database backup, JSON/CSV import/export and GeoJSON export remain.
Remove receiver-specific external-sender tooling with the retired receiver; custom local
metric file imports remain available.

New builds must never start legacy listeners, cloud polling or paired desktop access,
including after restoring an older database or Android preferences. Historical imported
records and their deletion markers remain valid.

## 3. Remove News and RSS

Remove the News page, feed subscription editor, RSS/Atom collection/parsing specific to
news, filters, read/unread handling, refresh jobs, retention controls, news digests, dashboard
widgets, overview projections, exports of active subscriptions and subscription sync.

Remove News destinations from saved navigation and mobile legacy projections. Existing
task reminders, message attention, source health and general notification settings remain.

Canvas Student and standalone iCalendar feeds remain supported. They currently import
fetching, errors, sanitization and origin validation from `personal_hub.feeds`. Move the
needed shared pieces into a neutral network/content module before removing news modules.
Retain bounded responses, redirect/origin policy, SSRF defenses, sanitization and pause
checks. Keep private calendar feed URLs in the credential vault.

## 4. Remove Watchlists

Remove page-text/selector watches, product-price thresholds, percentage decreases, restock
conditions and changedetection.io integration. Remove creation/edit/test controls, watch
refresh jobs, extraction, observation comparisons, cooldown/deduplication specific to
watches, watch alerts/digests, dashboard widgets, watch settings and watch-definition sync.

General Inbox records, task reminders, source failures and Windows notification delivery
remain. After the confirmed archive policy is applied, the active Inbox should not
contain broken links to removed News/Watchlists screens. Never convert an old alert into
a new reminder or deliver queued watch/news notifications during or after migration.

### Retirement archive for News and Watchlists

Archive subscription/watch definitions, retained news entries, read states, watch observations
and related Inbox alerts/digests with their timestamps, source context and original identities.
Capture the data actually present on each PC; do not fetch missing history to build an archive.
Archives are local, inactive and excluded from normal sync and retention cleanup. Keep them
until explicit deletion. Previously shared copies, older backups and folder-provider version
history remain independent; removal from active data does not erase those copies.

Settings → Storage provides a compact retired-data archive entry with creation time, counts,
location, export and confirmed deletion. The archive is a documented, versioned data export
that can be inspected independently; no RSS reader, watch editor, collector or alert scheduler
is needed to access it. Restoring the archive does not re-enable retired features.

Keep archives under the private Hub data root, with a verified manifest and intact record
relationships. Treat saved URLs and content as private. Exclude vault credentials, tokens and
secret feed URLs; preserve only non-secret configuration and safe metadata for those fields.
Verify an archive durably before removing active records. If archiving fails, preserve the
original data and report the failure; do not silently purge it. Routine database-only backups
do not automatically include separate archive files, so offer an explicit archive export and
document that recovery boundary. No new archive encryption/passphrase setup is introduced.

## 5. One Overview with four periods

### Navigation and controls

Replace the two Logging destinations with **Overview**. It is the default Logging landing
page unless a different surviving Logging destination was remembered. Tracking Home remains
the commitments dashboard.

The Overview toolbar contains Day / Week / Month / Year, the selected period, previous/next,
Today / This week / This month / This year, and source/device scope. Existing privacy and
network controls remain global. Date navigation is local and never starts collection or
provider refresh. Remember period, selected date and scope on this PC.

Changing the period keeps an anchor date: December 27 → Week of December 21 → December →
2026. Previous/next advances by the selected calendar unit, not a fixed 30/365-day duration.
Month/year navigation clamps invalid dates, such as January 31 → February 28/29.
The current-period action follows rollover; deliberately selected history stays fixed.

### Period contents

| Mode | Bounds in the selected reporting timezone | Main breakdown | Drill-down |
| --- | --- | --- | --- |
| Day | Local midnight to next local midnight | Exact Activity, separate time totals, metrics, listening, reflections and existing Day Replay | Source history, linked task, or Activity detail |
| Week | Monday through next Monday | Seven daily rows/charts and complete period totals | Select a day to enter Day mode |
| Month | First of month to first of next month | Daily chart and compact daily summaries | Select a day to enter Day mode |
| Year | January 1 to January 1 of next year | Twelve monthly rows/charts and complete year totals | Select a month to enter Month mode, then a day |

Display inclusive dates, query half-open timestamp bounds. Calendar-year review is proposed;
rolling last-7/30/365-day and custom fiscal periods are outside this change. Weeks may cross
month/year boundaries and must remain visibly labeled with their actual dates.

### Shared content and counting rules

All four modes use the same summary definitions and reusable sections:

- Tasks completed, logged progress and factual accomplishment lists with source identity.
- Entered work duration and saved timer duration, shown separately.
- App screen time and website time, including item/category breakdowns and existing
  pie/bar choices where useful. Preserve received phone usage and exact-interval coverage.
- Observed listening duration and available media details, separate from app/site time.
- Selected primary-source metrics and explicitly saved combined metrics.
- Reflections in the selected range, with optional writing.

App/site/device durations can overlap; do not display their sum as hours worked. Avoid
counting phone daily totals again when their exact intervals explain the same total.
Primary-source steps remain one source, with no automatic addition of phone counting and
Health Connect. Explicit combined metrics retain their definitions.

Use **All devices** or selected original sources for usage/listening/travel review, retaining
the saved scope where possible. Tasks and Activity are shared records, deduplicated by
identity rather than counted once per received copy. Numeric metrics retain primary-source
or explicit combined-source rules rather than inheriting an unsafe automatic sum.

Preserve sum/latest/min/max/mean/duration semantics over underlying metric records. Monthly
and yearly means must not be averages of daily/monthly means; latest is the latest eligible
record. Source reporting dates/timezones remain attached to daily-only values. Interval
records clip to the chosen timezone's true boundaries, including DST and leap years.

Missing data remains unavailable, a recorded zero remains zero, and incomplete periods are
labeled. Counts/totals cover the complete period even when detail lists are paged or capped.
No inferred sleep, work hours, continuous route, future values or annualized projections.

### Replay and travel

Keep Day Replay and its existing source selection, counters, optional schedule layer,
timezone choice, GPS and GIF export in Day mode. Week/Month/Year offer summaries and entry
into a selected day rather than an uninterrupted week/year animation.

Travel history remains its existing detailed review page. Broader Overview periods may
link to it without loading a year's exact GPS samples or online maps. No new monthly/yearly
route renderer or GIF format is required by this draft.

### Reflection writing

Reuse the existing Reflection store. Day writing is dated that day. New Week/Month/Year
writing is dated the period start with a suggested title such as “December 2026 review”
or “2026 review”; creation happens only when the user writes. The chooser shows existing
reflections with their dates and titles; none is selected for editing automatically.

Keep existing daily and weekly writing without redating or rewriting it. Preserve autosave,
explicit selection, original dates, draft recovery and failure handling before navigating
between dates/periods/pages. No duplicate journal store, new sync permission or automated
reflection generation is introduced. Dedicated Activity and Reflection pages remain.

### Performance and accessibility

Create a common period projection/controller and one Overview page. Keep Day Replay as a
day-specific component. Reuse source-aware repositories instead of keeping separate daily,
weekly, monthly and yearly business rules.

Aggregate ranges in bounded queries; do not run the current seven per-day summary loop
365/366 times or hydrate all underlying sessions/GPS samples. Render only visible detail,
page accomplishment lists and cancel/discard stale results after selection changes. Retain
privacy/lock clearing and no hidden-page polling. Verify keyboard operation, narrow widths,
high contrast, reduced motion and supported text scaling.

## 6. Migration and compatibility

1. Take a verified pre-migration database backup. Write and verify the retirement archive
   atomically, then transactionally retire active records and store the archive reference and
   completion marker. Make interrupted retries idempotent; a database transaction alone does
   not make external files durable. No vault secrets enter an ordinary archive. Disable
   retired credentials without deleting shared/calendar secrets or retained provider grants.
2. Remove obsolete pages, widgets and preference fields while preserving surviving dashboard
   geometry, page labels, task-list/calendar shortcuts and appearance. Strip stale actions
   from retired alerts and cancel pending delivery claims for removed categories.
3. Map saved `Summary` / Daily overview routes to Overview → Day, and Weekly review routes
   to Overview → Week. Preserve available date, metric and writing selections. Removed
   Tracking routes fall back to Home, without blank panels or startup errors.
4. Handle older backups and peer shards through an explicit bounded compatibility reader:
   validate the old envelope and collections, migrate surviving records, and archive known
   retired data without reactivating removed features. Do not loosen normal schema validation
   or silently skip unknown data. Deduplicate archived identities/revisions on retries and
   peer imports; unknown collections fail safely.
5. Define/test the new snapshot contract before removing feed/watch collection types. Keep
   existing profile, device and record identities and deletion clocks. Coordinate PC and
   Android writers/readers; show an actionable version mismatch for unsupported peers.
   Preserve originals and the previous usable shard on validation failure.
6. Keep the shared folder and third-party folder version history intact. Preserve calendar
   and message provider publication/receipt through the supported transition. Older writers
   must not reactivate News/Watchlists on an upgraded PC; update both PCs as one rollout.
   Phone shards must remain importable across the supported transition without a device reset.

Retaining a migration reader for old data does not retain its network transport or product
surface. Remove the migration adapter only after a separately chosen support cutoff.

## 7. Proposed implementation sequence

1. Apply the confirmed dual provider-access and archive decisions; capture the current working
   device topology and category settings without copying credentials into documentation.
2. Extract shared calendar/Canvas networking and introduce migration/compatibility helpers.
3. Simplify provider connection/sharing controls, preserve calendar/message snapshot delivery,
   and remove legacy phone networking while proving existing folder delivery.
4. Remove News/Watchlists and their connected UI, jobs, data paths and packaging dependencies.
5. Introduce shared period summaries, replace daily/weekly navigation with Overview, then
   add Month/Year and drill-down. Retain day replay and reflection behavior.
6. Update active product/setup/privacy/release documentation and meaningful regressions;
   identify old documents as historical so they no longer instruct users to enable removed
   features. Remove obsolete tests only after surviving behavior has appropriate coverage.
7. Build/validate Windows and Android artifacts. For every distributable Android update,
   increase versionCode, run `scripts/build_android_steps.ps1`, replace the configured private
   Drive APK in place, verify delivery, and mark its upload manifest per `AGENTS.md`.

## 8. Completion checks

- Two isolated PCs and a phone fixture exchange retained histories through the same profile;
  duplicate delivery, delayed folder propagation, offline peers, edits and deletions behave
  correctly. No history or source IDs reset and no sharing/collection opt-in expands.
- Existing user device setup passes a real shared-folder acceptance check. Offline fixtures
  prove behavior but are not represented as physical-phone or cloud-client acceptance.
- Both provider options work: independently connected PCs and one publishing PC with a
  receiving PC. Upgrade preserves the current option without sign-in or new grants. Test
  offline/stale/expired snapshots, explicit publisher changes, concurrent publication
  conflicts, no duplicate provider rows and no accidental provider access on receiving PCs.
- No technical role-management panel, legacy phone listener, phone cloud polling, paired
  phone review/capture, News/RSS refresh or watch collection remains reachable in production.
- Direct providers, Canvas tasks, iCalendar, local Google event sync, reminders, messages,
  recording, source health, backups/restores and history deletion remain operational.
- Older data and shard fixtures preserve surviving records; unsupported peers fail safely;
  restored backups do not re-enable removed jobs or permissions. Archived data follows the
  confirmed archive policy without being republished or generating new alerts. Archive
  failure/interruption preserves originals; retries and legacy imports do not duplicate
  records. Archive export/readback and explicit deletion work independently of retired UI.
- Day/Week totals agree with existing factual semantics; Month/Year cover leap days, DST,
  cross-year weeks, partial periods, missing/zero values, metric means/latest, source-aware
  phone totals and overlapping usage without double counting.
- Overview drill-down, old-route migration, period navigation, reflection save failure,
  privacy/lock, keyboard use and compact/large-text layouts pass offline UI regressions.
- Year review remains responsive on representative retained history with full aggregate
  totals and bounded details; replay/GPS is not queried unnecessarily.
- Run appropriate focused tests during development, then the full Hub lane, Ruff format/check,
  architecture/security/compatibility checks, documentation checks, build verification and
  `git diff --check`. Complete the required Android build and verified Drive publication.

## Relevant implementation areas

- Device sync: `src/personal_hub/sync/`, desktop `device_sync.py` / `device_manager.py`,
  `controller.py`, `bootstrap.py`, and Android `FolderSync.kt` / `FolderSyncControls.kt`.
- Retired phone services: `cloud_relay/`, `metrics/receiver.py`, `mobile.py`, old Android
  pairing/cloud/mobile-workspace/automatic-LAN paths, scripts and packaging.
- News/watch removal: `feeds/`, `watches/`, dashboard/navigation, notifications/digests,
  storage/archive/export, source composition, sync contracts and calendar/Canvas imports.
- Overview: `logging/weekly_review.py`, `logging/replay.py`, desktop `daily_overview.py`,
  `weekly_review.py`, `logging_workspace.py`, `logging_coordinator.py`, usage/metric queries,
  replay components, navigation and saved preferences.

The worktree already contains extensive ongoing changes. Implementation must build on
those changes and preserve unrelated edits; this draft adds only this document.
