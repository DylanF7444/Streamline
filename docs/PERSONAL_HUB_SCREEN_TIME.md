# Screen time

January 1, 2027: **Unlocks & switches** adds exact PC app-switch times and received phone
unlock and app-switch times. Windows announces each foreground change; the app is sampled
through the existing executable-name path and the switch is saved with its original time
after the app has stayed in front for **one second**. The five-second sample is a fallback.
Lock, idle, excluded apps and Windows surfaces (lock screen, Start, Search, shell) and
Snipping Tool are passed over, so returning to the same app is not a switch. The first app after recording
starts or resumes is only a starting point. Switches are held in memory and saved about once
a minute, or at once on pause, on close and while the view is open; an abrupt stop can lose
up to about a minute. Recording follows app recording and has no separate toggle. Apps that
Windows hosts in a shared process appear under that process, as in app time.

Timeline and exact History leave out phone Home and system screens, which otherwise appear
between almost every pair of apps. Phone daily totals still include that time.

Schema 27 stores `hub_usage_events`: one JSON record per device and UTC hour with at most
600 unlocks and 600 switches; later events in a full hour are dropped. JSON export, backup,
masking, lock and date/device deletion include them. Deletion removes whole hourly records.
Reviews longer than 31 days refresh on navigation instead of every five seconds.

December 30, 2026: larger shared histories now sync within 64 MiB JSON/96 MiB file bounds.
Phone app metadata survives deletion of the daily row that first carried it when other
shared usage for that same app/source remains. Replayed deletion markers do not repeatedly
erase retained app icons. Labels and icons are emitted once per retained app/source;
deleted usage is never recreated. See `PERSONAL_HUB_DEVICE_SYNC.md` for update requirements.

December 28, 2026: Android display names received from Companion **0.11.3 (29)** replace
package IDs in Apps, exact History and Timeline. Name search and original-device filtering
use the same source-specific cache; local user aliases remain authoritative. The package ID
continues to identify usage and rules. Update the companion and Windows PCs, then exchange
the shared folder to receive names and actual phone icons. Unavailable metadata keeps the
existing fallback. No usage durations, record revisions or collection permissions change.

December 22, 2026: Apps, exact History and Timeline rows show Android app icons
received from Companion **0.10.2 (23)** through approved shared-folder usage sharing.
The source-specific, fixed-size pixel cache refreshes the view as icons arrive or
change. Device filters choose that phone's icon; All devices uses an available
contributing phone. Website rows also show browser-cached icons, including those
received with approved website history. Missing or unavailable icons retain initials.
No icon service is contacted. Masking/lock clears in-memory icons and source mappings;
history/source deletion clears the corresponding derived pixels. Database restore
clears both disk icon caches. See the browser and Android screen-time documents for
update instructions and cache bounds.

December 21, 2026: updated Android companions supply exact phone app intervals through
approved usage sharing. Timeline and exact History align them with PCs using source
filtering, bounded paging, reporting-timezone clipping and privacy clearing. Legacy
daily-only time stays unpositioned; totals never add session detail again. See
`PERSONAL_HUB_ANDROID_SCREEN_TIME.md` for upgrade, collection and retention limits.

December 17, 2026: **Devices** above the views now selects **All devices**, **This PC**
or an original source across Apps, Websites, exact History and Timeline. Apps/Websites
totals, categories, search and seven-day trends share that scope. **Usage by device**
expands source contributions with shortened IDs and reporting timezones. Choices remain
available on empty dates. All-device totals add each device's time, including concurrent
use; website time remains separate from app time. Only history already available on
this PC is reviewed; selecting a device does not initiate collection or synchronization.

Apps includes received phone daily app totals using the source's recorded dates and
timezones, without converting them into partial reporting days. Source timezone rows
identify daily-only totals. Websites has no phone history unless timed website records
actually exist. Exact History lists original PC devices and uses fair per-device paging
across the selected dates with the same 10,000-per-kind cap as Timeline. Phone totals
have no exact intervals. Privacy masking/lock clears source choices, contribution rows,
scope labels and hidden history. No Android, storage schema or transfer change is added.

December 17, 2026: Timeline now defaults to **All devices**, using the timestamped
PC history already available in this Hub. Choose **Separate devices** for independent
Apps/Websites lanes per PC, or **Overlap devices** for shared lanes with stable device
colors and distinct vertical edges. Both views use the same clock; concurrent use is
retained on each device. A device selector narrows the view without changing recording
or sharing permissions. The legend, exact interval table, selection and hover identify
the original source, including simultaneous use of the same app on different PCs.

PC timestamps are clipped to the selected local day in Hub's reporting timezone.
Device clocks are used as recorded. The initial page loads up to 200 intervals per
device/kind, with fair ordering across sources and a global cap of 10,000 per kind.
**Load more** raises the per-device bound; partial captions and hover qualification
remain visible. Existing suppressed/deleted history is excluded before paging.
Legacy PC intervals without ownership metadata retain the existing local fallback.

Phone records currently supplied to Hub contain daily app totals, with no exact
start/end times. Timeline shows these as **Daily totals only — time of day unavailable**,
retaining the source date/timezone. They are selectable without drawing invented
intervals. Recording, phone collection, database schema and Android delivery are
unchanged. All source choices, labels, legend, selected keys and hover data clear
under privacy masking/lock.

December 16, 2026: review now opens in **Apps**, with peer **Websites**, **Timeline**
and **Devices** views. Apps/Websites originally showed this PC's ownership-filtered foreground
time, a labeled seven-day trend and one item/category breakdown, initially five rows.
**Show all** expands it. **History** opens bounded exact intervals separately.
The shared date selector offers Today, Yesterday, Last 7 days and Custom range.
Settings, rule editors and history no longer occupy the initial review scroll.

**Timeline** displays the last selected local day in parallel Apps and Websites lanes.
It uses the selected devices' recorded intervals, clips at local midnight and preserves real gaps
and 23/25-hour days. Select an interval on the canvas or in the keyboard-accessible
table for its exact name, timestamps and seconds. Short segments can be inspected in
the table even when their names cannot fit on the canvas. **Zoom to recorded hours**
expands the recorded portion without filling gaps; **Show whole day** restores the
full local-day axis.
Hover anywhere over the plotted time axis to see the exact local date/time down to
the second and UTC offset, plus both the app and website recorded at that instant.
Gaps report no recorded interval; partial views explicitly limit the hover result
to loaded history. Zoom and daylight-saving repeated hours use the same UTC scale
as the drawing. Hover does not change the selected interval or query storage.
Tooltips clear when leaving/hiding the timeline or enabling privacy masking/lock.

The bounded query starts at 200 records per device/kind, with a partial caption and
Load more up to 10,000 per device/kind, subject to the global 10,000-per-kind cap.
Phone daily totals have no invented intervals. Apps/sites overlap and must not be
added together. Devices and the existing intentional Combined metrics workflow also
retain other PCs and phone sources.

The compact recording disclosure exposes independent app/site Start/Pause controls,
with persistent storage errors outside the disclosure. **Settings** contains independent
startup preferences, recording/privacy fields, browser setup, manual rule entry and
data management. Startup preferences still save immediately; other settings retain
explicit saves. Activate a usage row or choose **Edit selected app/website** to open
its focused rule editor; identity is read-only in this flow. Settings supports manual
identity entry. Back/cancel returns to review without saving editor changes.
App/site deletion still previews and confirms complete overlapping intervals across
all stored PCs, independently of review/search scope. The Settings explanation makes
that scope explicit. Phone deletion retains its separate source/date confirmation.
Privacy masking clears hidden views, chart descriptions and cached row values.
Background ticks continue collection without querying hidden interval views.

November 30, 2026: explicit usage sharing can replicate PC intervals with their original
device identities. Existing PC usage summaries then include those intervals; **Usage by device**
separates PCs, websites and received phone app totals. Recording rules/permissions stay local.
This extends the original local-only boundary below. See `PERSONAL_HUB_DEVICE_SYNC.md`.

Implemented November 9, 2026 as a Windows-only local Logging extension. Screen time is
observed foreground application use, independent from task Activity, manual durations,
Reflections and Metrics. November 26 adds separate phone-local Android app tracking in
the companion; see `PERSONAL_HUB_ANDROID_SCREEN_TIME.md`. iOS remains deferred.
November 10 adds optional
Chrome/Edge/Brave hostname collection described in `PERSONAL_HUB_BROWSER_TIME.md`; the Windows
app observer below still collects no browser URLs.

## Recording

App recording starts automatically when Hub opens on Windows, unless you have saved a
startup opt-out. In Logging > Screen time, uncheck **Start recording when Hub opens** to
disable it for future launches. This visible preference saves immediately. Use **Pause
recording** or the tray control to stop the current session, and **Start recording screen
time** to resume. Collection runs only while Hub runs, including its tray lifetime;
it does not install a service or Windows startup entry.

Every five seconds the Windows observer reads the foreground executable basename and OS
input idle duration. It never reads window titles, screenshots, clipboard contents, typed
text, page titles, browser URLs or document contents. Process paths are used transiently to
resolve the executable basename and are never retained. Applications that Windows denies
access to remain unavailable. The recorder uses no input hook or keyboard state capture.

By default recording pauses after three minutes without input; the setting accepts 30–1800
seconds. This includes the idle grace period and may undercount passive reading or video.
Excluded executable names match exactly, ignoring case, and suppress future observations;
adding an exclusion does not erase earlier history. Use explicit deletion for that.

Each consecutive sample of the same eligible app extends one durable session. App changes,
exclusions, lock, unavailable samples, gaps longer than fifteen seconds, and wall-clock jumps
close continuity. Durations use UTC timestamps validated against a monotonic clock.
Checkpoints are saved every sample. Pause, exit and crash recovery do not infer time since
the last checkpoint. The conservative sampling approach can omit a short visit entirely and
lose approximately one sample at each boundary. It cannot measure attention or work quality.
Sessions restart before exceeding 24 hours. No sampling resumes automatically after database
restore; a new explicit Start action is required. An opted-in future app launch can start it.

## Review and controls

Choose the date-range selector; From/Through fields appear for Custom range. App/site
review uses the original ownership metadata to restrict **This PC** or another device accurately;
**All devices** adds the available sources, with per-device contributions.
Top apps, category totals and the seven-day trend cover
all matching history. A literal app/display-name/category filter narrows review. The timeline
and exact interval table start with 200 intervals, with Load more up to 10,000 and a visible
partial-list explanation. Gaps remain blank. App rules provide local display aliases and
categories, applied to historical summaries without rewriting observations. Common apps
receive built-in local categories; unknown apps remain Uncategorized. No productivity
score, focus score, streak or notification is generated.

Select a row in the Apps breakdown and choose **Edit selected app**,
or activate the row with Enter/double-click. Choose a category or type a custom name, then
choose **Save app rule**. You can also change the display name. **Use automatic app category**
restores the built-in category while keeping the display name. An explicitly saved
**Uncategorized** choice overrides the built-in category. Rules match executable basenames
exactly, ignoring case, and apply to all past and future usage. Existing saved rules take
priority over defaults. The editor also accepts an executable name directly for apps outside
the selected dates. Category edits do not pause recording or rewrite recorded intervals.

Categories include Browsers, Communication, Development, Education, Entertainment, Games,
News & reading, Productivity, Shopping, Social, Utilities and Uncategorized. Defaults are
suggestions based only on a bundled executable/hostname list, without network lookups or AI.
Custom category names accept up to 64 characters. Category totals and literal category filters
use the effective saved/default category immediately. App time and site time remain separate.

Daily overview and Weekly review now visualize complete app and website summaries with
separate pie/bar charts, duration/share legends, and item/category grouping. Their date controls
select the local day or Monday–Sunday week, including DST clipping. Small groups remain in an
Other segment. The Daily overview card preference also hides its charts; weekly usage review
is always available. See `PERSONAL_HUB_WEEKLY_REVIEW.md` for chart semantics and privacy.

Usage rows show a Windows application icon, saved on this PC when the app is recorded or found
in Windows' App Paths list; otherwise they use a locally generated app monogram. Readable names
(`brave.exe` is **Brave**) are display only: records and rules keep the executable name, which a
row's tooltip or details show. Website rows use a local
monogram derived from the hostname until the browser supplies a cached favicon. Extension
0.1.9 can read Chromium's local favicon cache and pass bounded pixels to Hub; website
rows then reuse those icons offline. No site or favicon service is contacted. See
[Website favicons](PERSONAL_HUB_BROWSER_TIME.md#website-favicons--december-16-2026)
for cache limits, deletion, privacy and extension update instructions. Executable paths are used only in memory to
resolve app icons; the saved pixels do not contain them, and
they are not included in screen-time history or settings. Privacy masking
and lock clear the icon cache along with the visible usage details.

UTC intervals are clipped at configured-timezone local midnights, including 23- and 25-hour
daylight-saving dates. Daily overview shows separate app and website foreground-time cards
for its selected date by default; recording settings can hide both cards. Presentation
masking clears the tables, filters, rule fields and cards;
masking does not disable recording. Session lock suppresses collection as well as presentation.

## Data boundary

Schema 18 adds `hub_screen_time_sessions`, independently of task and Logging cleanup.
It follows schema 17's focus-session extension. Records stay until explicit deletion.
Preview deletion shows the number of complete sessions overlapping the selected local
dates. Confirmation deletes those sessions in full, including any boundary-crossing session.
Deleting history resets the active checkpoint so it cannot recreate the removed session.

SQLite backup/restore includes history and local settings. Explicit JSON export includes
all screen-time sessions plus screen-time settings (including aliases, exclusions and the
startup preference). Backups and exports contain private application usage and should be
protected accordingly. Full Hub data deletion removes these records with the database.
Ordinary completed-task and summary cleanup never delete them. Explicit usage sharing can
copy intervals through the shared folder; recording settings stay local. History and settings
are excluded from provider requests, the provider relay, Metrics uploads,
operational logs, audit payloads and diagnostics. There is no new server or network permission,
runtime dependency, Tracker import, AI dependency or separate application identity.

## Verification

`tests/test_screen_time.py` covers consent, checkpoints, exclusion/idle/lock gaps, clock
changes and sleep, restart, DST, complete totals, deletion preview/apply, migration,
backup/restore/export and settings bounds. `tests/ui/test_screen_time_ui.py` covers the
actual navigation, start/pause and tray controls, settings/rules, privacy masking, review,
deletion confirmation and restore pause. All collectors in automated UI workflows use fakes.
`tests/test_usage_categories.py` and `tests/ui/test_usage_categories_ui.py` additionally cover
built-in defaults, exact user overrides, custom names, reset with alias preservation,
selection across reordered rows, filtering/totals, recording continuity, persistence,
backup/export/sync boundaries, save errors and privacy/lock guards.

Manual release acceptance remains: sample app switching on Windows, verify lock/unlock and
sleep/wake with the actual OS, check long passive use under the chosen idle setting, inspect
screen-reader names and narrow-window navigation, and confirm tray lifetime/startup choices
in a packaged build. These checks must not be claimed from fake observations.

Final automated validation: 331 core tests passed; 39 distinct relevant UI cases are
covered by the passing batches/reruns recorded in `PERSONAL_HUB_IMPLEMENTATION_STATUS.md`.
Screen-time-specific validation passed eight core and three UI tests. Repository Ruff
lint/format, documentation, whitespace and pre-desktop import isolation checks pass.
The native Windows observer also completed a basename-only smoke sample without persisting
or printing the observed application identity. No installer rebuild is claimed for this change.


## Background recording indicators — November 15, 2026

While Hub is in the tray, its icon shows two status marks: apps on the left and
browser sites on the right. **R** in green means an interval was saved; **W** in amber
means enabled and waiting (idle, excluded/unavailable app, browser focus or extension
connection); **P** in gray means paused; **!** in red means a storage error.
Hover for separate app/site details. The tray menu provides independent app/site
start and pause controls, last-save times and **Review screen time**. Last-save times
are hidden under privacy masking or lock. No app names or hostnames appear in the tray.
Windows may place the tray icon in its overflow area; pin it using Windows tray settings.

Pin the browser extension to its toolbar to see **REC**, **WAIT**, **OFF**, or **!**.
Hover for the reason or click for the status popup. REC requires a recent successful
Hub checkpoint for the current eligible site. Connection and consent alone show WAIT.
Changing tabs, losing browser focus, idle, exclusions, pause, lock and disconnect clear
REC on the next observation/response. Hub samples every five seconds, the extension
checks every two seconds, and a silent helper clears REC after twelve seconds without
a response (on the next timer tick). Status contains no hostname or page content and
never opens a popup automatically. Older helpers show WAIT until updated.

Update/rebuild Hub and PersonalHubBrowserHost.exe together, export the updated extension
files to the existing extension folder, then reload it on the browser extensions page.
Extension version 0.1.3 includes these indicators. Repeat setup if the extension ID or
helper location changes. No new permission or collection opt-in is required.
