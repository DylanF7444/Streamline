# Personal Hub user guide

## Icons, names and Details — January 1, 2027

Daily overview, Weekly review, Day Replay, Screen time and Listening history show each app's or
website's icon and a readable name, such as **Brave** or **youtube.com**. Hover a row to see the
original name. An app or site without a known icon shows its initials.

Explanations are now one line. Choose **Details** beside a line to open the rest, by mouse or
keyboard. Screen readers get the complete text either way.

## Workspace refactor — December 27, 2026

Daily overview's replay fits one screen, with the day's statistics in a fixed panel beside it
and **Now**, **Apps**, **Day totals**, **Sources** and **Records** tabs. Select a row for exact
values and original source, device and reporting timezone. **Records** lists chronological
records and their existing source actions. Whole-day totals remain separate from cursor totals; missing
timing is shown as unavailable, never inferred as zero.

The native interface now uses a shared workspace layout and the existing charcoal/mint,
light and sage palettes. Tracking/Logging buttons switch remembered workspaces. The compact
clock retains weekday, full date, seconds and local UTC offset. **Pause network** and
**Hide content** are available above every page; network pause remains independent of
local app/site recording. Session lock disables the content reveal action.

**News** is a separate Tracking page. Select an entry to read its already saved, plain-text
summary; this does not fetch the article. **Manage feeds** reveals existing subscription
creation, selection, editing and removal. **Watchlists** keeps its existing route and all
page/price/restock conditions, extraction tests and alert controls. The Home news widget now
opens News. Saved dashboard geometry, custom workspace names and collection shortcuts remain.

Settings has **Appearance**, **Privacy & startup**, **Notifications**, **Refresh & retention**,
**Storage**, **Sync**, **Devices** and **Diagnostics** sections. At narrow widths a labeled
section selector replaces the section buttons. Save settings applies the existing preference
fields; Apply appearance retains its separate action. The fixed **Devices** and **Sync**
navigation shortcuts open those same settings sections. **Travel history** in Logging opens
the existing Metrics travel review, preserving exact samples, GPS gaps, road-estimate consent,
timezone selection and private exports. Activity and Reflection use list/detail layouts that
stack in compact windows. No data or permission is created by navigation.

CSV/text imports now offer **Review import** before **Import valid rows**. The bounded
preview shows up to 200 row outcomes and full valid/issue counts. Editing input, defaults
or the selected file requires review again. Existing stable-ID updates and invalid-row
handling remain unchanged. Import and settings controls scroll at larger text scales.

Companion **0.11.1 (27)** separates **Today**, **Screen time**, **Listening**, **Travel** and
**Settings** with bottom navigation and follows the Android light/dark appearance. Each
destination retains its existing permissions, independent recording toggles, history,
exclusions and deletion controls. Settings retains reporting timezone, both step sources and
direct shared-folder upload. The current shared-folder-only workflow remains in force;
retired paired desktop review/capture and LAN/cloud setup are not re-enabled.

Companion **0.15.0 (39)** shows this phone's last 7 days and can upload one file per day without
receiving anything from a PC. See [phone upload only](PERSONAL_HUB_DEVICE_SYNC.md).

Extension **0.1.11** gives focused-site time and daily distribution priority, with browser
selection under **Browser and recording details**. Existing explicit browser consent,
cache-only favicons, privacy clearing, stale status and separate recording pause remain.
Re-export the extension from the updated Hub and reload it in Chrome, Edge or Brave.

Website rows in **Logging → Screen time → Websites** can show favicons from the
browser's local cache. Update Hub and its browser helper, re-export the extension
through **Set up browser extension** into its existing folder, and reload extension
0.1.11 on the browser's extensions page. Accept its favicon permission if prompted,
then restart Hub. Icons appear as sites are revisited and remain available offline;
unavailable icons use initials. No website or icon service is contacted. See
[Website favicons](PERSONAL_HUB_BROWSER_TIME.md#website-favicons--december-16-2026)
for cache and privacy details.

For background music and other media playback on Windows and Android, see
[Listening history](PERSONAL_HUB_LISTENING_HISTORY.md). Open **Logging → Listening history**
on desktop. On Android, grant media-session access and separately enable recording.
Recording and shared-folder delivery each start off and have separate controls.

Large task lists show 100 matching tasks at a time. Use **Previous tasks** and **Next tasks**
below the list to move between pages. Search, filters and sorting cover the full task list,
so you can find older tasks without paging through every row. Screen-time recording continues
when you navigate elsewhere; history tables refresh when opened and while visible.

To add screen time across your devices, open **Logging → Metrics → Combined metrics**
(also linked from Screen time). Name the metric, choose all devices or a subset, and
save it. The total includes PC and phone app usage, with each device's contribution and
percentage listed below. You can also show it in Daily overview or combine other additive
metrics. History must already be collected and transferred to this PC. See
[Combined metrics](PERSONAL_HUB_METRICS.md#combined-metrics--december-12-2026) for counting
rules, timezone behavior and setup.

For two full PC hubs sharing collected history, optional automatic synchronization and separate
phone screen-time delivery, follow [Desktop, laptop and phone](PERSONAL_HUB_DEVICE_SYNC.md).
In Settings, the new **Shared history and automatic sync** controls supplement the existing
shared folder and provider-role choices; every new history category starts off on each PC.

For Android access to desktop Tracking and Logging data, encrypted offline review and
new task/progress/reflection capture, see [Companion desktop review and capture](PERSONAL_HUB_MOBILE_WORKSPACE.md).
Pair the phone first, then approve its separate read/capture permissions under
**Logging → Metrics → Devices and transfer → Desktop access for companion…**.

## Source and device labels — November 30, 2026

Task rows identify their source (Personal Hub, Canvas, CSV import, Text import or Android
companion) and show the originating PC when it was recorded. Android companion captures include
their companion source name and a shortened ID. Calendar source selectors and event details show
the calendar, provider/account and originating PC when recorded; imported calendars retain the PC
that imported them. The Home Agenda and mini-calendar include the same source and device context.
Shared items keep their original device label when viewed on another PC. Older tasks and imported
calendars created before origin tracking, and items without a known origin, show
**Origin device not recorded**.

Metric selectors, summaries, Daily overview cards and Weekly review values identify the source
name and a shortened source ID. Travel history shows the selected source/device too. App
and website screen-time totals show the selected device scope; **Usage by device** shows the originating PC or
registered phone source with a shortened ID. New Activity entries also show the PC where they were
logged; task completions retain the task's source. Reflections show their originating PC. Shared
places and visit history show which PC created the place or logged the visit. Inbox, message,
news and watch items already identify their provider or feed source. Use updated builds on all PCs
participating in shared-folder sync to retain the new origin fields.

## Timed task goals — November 9, 2026

Tasks can optionally have a **Time goal** or **Effort estimate**, with a target from 1 to
1,440 minutes. Edit a task to configure its timer, then choose **Start / resume** on its row.
The Tasks page shows a filling progress bar, remaining time, elapsed minutes, and controls.
A Time goal automatically completes the task when its target is reached. An Effort estimate
pauses at its target and offers completion, Keep working, or Stop session. Completing early
uses the normal completion and Undo behavior. Recurring occurrences inherit the timer settings
and begin with zero progress.

Pause retains progress. Starting another task pauses the previous timer; select its row's
Start / resume to return. Stop session clears progress and saves optional logged time.
Discard session clears progress without creating a duration record. Changing the timer type
or target resets its progress; ordinary title/notes edits retain it. Archiving discards its
session, deletion removes it, and reopening a completed task requires a fresh session.

Timers use active elapsed time, independent of timezone and wall-clock changes. They continue
while Hub is minimized or another page is open. Exit, lock, restart, and gaps over ten seconds
(sleep or a blocked app) pause counting; Resume is explicit. Recovery retains the last saved
whole second. The app must be running to complete a timed task; closed/suspended time is not
credited. This is an explicit focus timer and does not monitor whether you are studying.

**Save measured minutes to Activity** is optional and off by default for each task. Finishing
or stopping a session writes one linked Activity progress entry with its measured whole minutes
(partial minutes are omitted; sessions under a minute create no duration entry). Task completion
still creates its usual independent completion fact. Duration entries are labeled timed; manually
changing their duration changes the label to entered. Undo corrects the completion fact and retains
the measured focus record. Daily overview totals include both entered and timed durations.

Task timer settings follow existing task backup/export and enabled shared-folder task sync. Running
sessions and unfinished seconds remain device-local in `hub_focus_sessions` (schema 17), are
included in database backup and explicit JSON export, and never sync or enter provider APIs.
Restoring progress pauses it. Saved duration Activity entries follow existing Activity retention,
backup/export and explicitly enabled shared-folder sync; task cleanup preserves them. Use updated
builds on all sync devices because older strict contracts may reject timer settings or duration
source metadata. Privacy masking hides timer content immediately; lock also pauses counting.


## Screen time

Screen time opens with **Apps**, **Websites**, **Timeline**, **Devices** and
**Unlocks & switches** views.
Choose **Devices** above the views for **All devices**, **This PC** or one original source.
The selection applies to Apps, Websites, History and Timeline. Apps and Websites show
that scope's total, a seven-day trend and one breakdown. **Usage by device** expands a
comparison of source totals and reporting timezones. All-device totals include simultaneous
use on different devices. Apps also includes received phone daily totals using their
original dates/timezones; phone website history is unavailable. Switch
**Group by** between items and categories; **Show all** expands the initial five rows.
Use **History** for exact intervals. The date selector applies across all views.
**Timeline** shows the last selected local day across available device history. Use
the same **Devices** selector to choose All devices or one source. **View → Separate
devices** gives each PC its own app/site lanes; **Overlap devices** places device
activity on shared lanes with device colors. Concurrent usage stays visible on each
device. The legend, hover and exact table identify its source. Timeline shows the
last selected day when reviewing a range;
select a segment or table row for exact names, times and seconds. Hover over the
timeline for the exact time and both the app and website
recorded at that moment; this also works when zoomed. Partial history is labeled.
Blank areas are unrecorded, and website time overlaps browser app time. Phone sources
currently provide daily totals only; Timeline labels those with their reporting
timezone and does not assign made-up times. The separate Devices view also retains
PC and phone totals.

**Unlocks & switches** shows how often you unlocked the phone and moved between apps:
totals, unlocks and app switches by hour, counts by device, the apps you switched to, and
exact times. A PC switch counts once the new app has stayed in front for one second, so
Alt+Tab passes, brief popups and Snipping Tool are skipped. On the phone, landing in a different app
counts; Home, system screens and reopening the same app do not. Timeline marks unlocks
with triangles and switches with short ticks. PC switches record whenever app recording is
running and use its exclusions and idle limit. Phone counts need Companion **0.14.0 (37)**
with screen time enabled, and reach this PC through usage sharing. Counting starts with
the update; earlier unlocks and switches are not reconstructed. **Preview app history
deletion** also deletes PC switches in the selected dates, by whole hours.

For website breakdowns in Chrome, Edge or Brave, use **Settings > Browser connection > Set up browser extension**,
enable tracking in the extension popup. Hub starts browser recording on launch unless
**Start browser recording when Hub opens** is disabled. Use **Start browser recording**
to resume a paused session.
Website review shares the date range and offers exclusions, categories, review and separate
history deletion. Site time overlaps browser app time. See `PERSONAL_HUB_BROWSER_TIME.md`
for setup and the native helper development build command.


App recording starts automatically with Hub on Windows unless previously disabled.
Open **Logging > Screen time > Settings** and uncheck **Start recording when Hub opens** to disable
future automatic starts. App and browser startup controls save immediately and independently.
Use the page or tray menu to pause the current session or resume it; pausing keeps the next
launch preference. Recording continues in the tray while Hub runs. Save recording settings
to change the idle threshold, exclude executable names, or hide the Daily overview time cards. App display/category rules apply to historical review. Choose dates and an optional
app/category filter to review full totals and seven-day values; Load more expands interval
details. Gaps are unrecorded and short app visits can be missed. Windows titles, typed text,
screenshots and website addresses are excluded from app recording. Use **Settings > Data
management > Preview app history deletion** to review and confirm removal of complete
overlapping sessions. App/site deletion includes stored shared-PC intervals regardless
of the narrower review or search filter; the preview explains the affected dates/count.
See `PERSONAL_HUB_SCREEN_TIME.md` for precision, privacy, backup and restore behavior.

Common apps and websites receive suggested categories automatically. To change one, select
its row and choose **Edit selected app** or **Edit selected website**.
Choose a category or type your own, optionally edit the display name, then choose **Save app
rule** or **Save site rule**. Changes update all saved dates and future usage. Website overrides
apply to the exact hostname across browsers. **Use automatic app category** / **Use automatic
website category** restores the suggestion while keeping the display name. Saving
**Uncategorized** explicitly keeps an item uncategorized. Unknown items start uncategorized.

**Daily overview** and **Weekly review** include separate app screen-time and website-time
charts. Choose **Pie** or **Bar** under **Chart type**, then group by **Apps and websites**
or **Categories**. Legends show each segment's duration and percentage; **Other** includes
remaining entries so the full recorded total is represented. Daily charts follow the selected
day; weekly charts cover Monday–Sunday in your configured timezone. Category overrides apply
here too. App and website time can overlap and should not be added together. The Daily overview
time-card preference also controls its charts; Weekly review always includes usage review.

## Places and visit history

Select **Logging → Places** to browse the online world map. No account or API key is needed.
Saved-place controls appear first while the online map loads. You can use the list and
visit history without waiting for map tiles.
Pan/zoom to your campus or use the labeled latitude and longitude fields and **Go**. Choose
**Set home view** to bookmark the current view, **Home view** to return, or **World** to zoom
out. The last map position is remembered locally.

Click an empty part of the map, or choose **Add place**, then enter a name, category, optional
notes and favorite status. Select a saved place or pin and choose **Log visit** to record a
date and optional visit notes. You can backdate visits and log multiple visits to the same
place. Green pins indicate visited places, orange pins indicate places without visits, larger
pins indicate favorites, and numbered clusters expand as you zoom in.

**Search saved places** searches your local names, categories and notes. The category and
status filters also filter the pins. This release does not search online addresses or place
names. You can edit places, delete individual visits, or explicitly delete a place and all its
visits. Places are limited to 5,000 records and visits to 20,000 records per Hub database.

Map browsing needs internet access. **Pause network refresh** stops map requests; your saved
list, notes and visit history remain available. Privacy masking and lock hide Places and close
its map. **Reload map** retries a failed online map. The page loads the
graphics engine only when opened online; graphics-driver/WebGL support is required for the
map, while native place and visit controls remain usable if the renderer is unavailable.

OpenFreeMap receives requests for viewed map areas, including your IP address. Your place
names, notes and visits stay on this device. Database backups/restores and explicit JSON
exports include Places; shared-folder sync and the provider relay do not. Map tiles are kept
only in a bounded memory cache while the renderer is open. There are no offline region
downloads or automatic location tracking. **Map credits** opens the attribution/license links.

Personal Hub is a separate Windows desktop application for tasks, calendar attention, news,
web watches, messages, and durable alerts. It is not a conversational assistant: it has no
prompt, microphone, transcript, command executor, or model requirement.

## Install and start

For development:

```powershell
python -m pip install -e ".[desktop,test]"
powershell -ExecutionPolicy Bypass -File scripts/run_personal_hub.ps1
```

Release candidates install per user to `%LOCALAPPDATA%\Programs\PersonalHub` and keep user
data under `%LOCALAPPDATA%\PersonalHub`. Personal Hub can be installed and run beside Local
Assistant. The optional installer task registers only the `PersonalHub` sign-in entry.

The development launcher and test runner prefer this checkout's source when an older
editable Hub checkout is also registered in the Python environment.

The current planning-branch installer is an unsigned development candidate. Do not treat it
as a public release until the signing and release-evidence gates in the runbook pass.

## Main screens

### Navigation and collections

Use the persistent **Tracking / Logging** selector to move between commitments and your
record of what happened. Each mode remembers its last page. Sources and Settings stay in
Management in either mode. Tracking contains the workspace pages described below.

The left rail keeps **Sources** and **Settings** together in the fixed **Management** group.
The **Workspace** group contains Home, Calendar, Tasks, Watchlists, and Inbox. Choose
**Customize** to rename, reorder, or hide workspace pages; drag pages or use the Move buttons
to reorder them. Sources and Settings stay available in Management.

The main Calendar includes all available calendars by default. Choose **Views** in Calendar to
add, edit, or remove named calendar views. Each view can include one or more calendars and gets
its own workspace shortcut; these views do not change the main Calendar selection. Add more
calendars through connected calendar accounts or named CSV/text imports. Each local task list
also has a workspace shortcut. Choose **New list** on Tasks to create an empty task list;
assigning a name to a task also creates its list when needed. Navigation and calendar view
choices are saved with Hub preferences.

### Home

Home (previously Today) is the default view. It offers calendar events, overdue/due/upcoming/unscheduled tasks,
attention messages, unread news, and watch alerts. One refresh request runs the provider passes
through one background worker and shows one stable refresh state; repeat clicks are coalesced.
The main panel is a widget dashboard, including a mini calendar, Agenda, task sections, Inbox, Watchlist,
attention messages, news, and watch alerts. Each widget opens its corresponding full page.
Mini calendar, Agenda, due and overdue tasks, Inbox, and Watchlist start on the board; the other widgets
are available from **Customize dashboard → Add widget**. The count cards show all open tasks,
unread Hub alerts, and today's recorded activity. Privacy masking and lock hide these counts.
**Overview updated** refers to the local overview; each source retains its own freshness state.

The **Mini calendar** shows a compact month grid with an outline around today. Blue bars mark
dates with loaded calendar events; accent bars mark dates with due tasks from selected
calendars. A split bar marks dates with both. The selected date shows separate event and task
counts plus a short list with bold titles and separate time/type details. Long titles wrap;
activate an entry to open that day in Calendar. When more than four items are scheduled,
use **Open day in Calendar** to see the rest. Use the arrows to browse months or **Today** to return
to the current date. Press Enter on a selected date to open its full Calendar day view. The
widget shows calendar freshness and offline status; markers reflect available data. The
separate **Agenda** widget retains the event list.

Use **Customize dashboard → Edit layout** to arrange your space. Drag the visible move handle in a widget heading
to place it on the 48-step horizontal grid. Vertical positions and heights snap in 6-pixel
increments. The main widget panel has a visible border, which changes to an accent dashed
outline while editing to show the available bounds. In wider layouts, drag any edge to
change one dimension or a corner to change both. A dashed preview shows the size and
position until you release the mouse. For keyboard control, focus a widget heading and use
the arrow keys to move it; focus a resize handle and use the arrow keys to resize it. In a
narrow one-column window, widgets fill the available width and can still be resized
vertically. **Remove** hides a widget; **Add widget** brings it back without changing any
underlying data. **Reset layout** restores the initial arrangement.
Layout changes are saved locally as you make them. A wider window restores the saved grid
positions and widths. Existing saved layouts are converted automatically the first time the
dashboard opens.

In **Settings → Appearance**, choose a theme preset or customize the accent, background,
and surface colors with a color picker or `#RRGGBB` value. Choose **Apply appearance** to
save. The default **Charcoal / Mint** preset replaces the earlier navy palette; saved layouts
and custom colors remain intact. **Enable animations** controls all
motion: page and tab changes, list rows, charts, maps, theme changes and Day Replay. Animations are
short, never delay a click or a key, and always show final values in text. Turn the setting off
for reduced motion; active transitions stop immediately. Hub also shows no motion while
**Animation effects** is off in Windows Settings → Accessibility → Visual effects.
High contrast takes precedence over custom colors. Colors, motion preferences, widget order,
visibility, and sizes survive restart and remain separate from Local Assistant settings.

### Tasks

Use Quick add for a title-only task, or open the editor for notes, due date/time, all-day
status, IANA timezone, priority, list, tags, recurrence, and reminder offsets. Tasks can be
filtered and sorted, completed, archived, edited, and undone. Completing a recurring task
creates exactly one next occurrence.

Completing a task also records one Activity entry automatically. Undo/reopen marks that
entry **Undone**; enable corrected history in Activity to see it. Completing again creates
a new entry. Later task edits or deletion do not rewrite the saved title or remove history.
Choose **Log progress** from a task's actions menu to record work without completing it.

The Tasks toolbar keeps the common path compact: choose a quick view such as **Due today**,
**Upcoming**, **Overdue**, or **No date**, search by title or metadata, and open **Filters**
only when state or sort controls are needed. Select **Edit** from a task's actions menu to
open the editor beside the list; the list remains visible while editing.

Use **Import** beside Quick add to add many local tasks at once. Choose **CSV file** to browse
for a UTF-8 CSV or paste CSV text, or choose **Text list** to enter one task title per line.
The dialog can save the [task CSV template](PERSONAL_HUB_TASK_IMPORT_TEMPLATE.csv); `title`
is required, while due dates, times, lists, tags, priorities, and reminders are optional.
Rows with an `id` can be safely imported again to update the same task. Invalid rows are
reported without stopping valid rows, and imported tasks remain local to Personal Hub.
Task rows show whether they came from a CSV or text import and which PC imported them.

Canvas Student can also create tasks from a private iCalendar feed. Open **Sources**, select
**Canvas Student**, and choose **Connect / Configure**. Paste the calendar feed URL from Canvas.
Every concrete calendar item is imported as a local task using the event start as its due date;
the existing due-task projection then places it on Calendar. Refreshes update the same tasks
without duplicating them or reopening completed/archived tasks.
Canvas's iCalendar feed identifies assignment events in its calendar URL; Personal Hub converts
those same-origin links to the native assignment page. The task row provides **Open in Canvas**
for those assignments; items without a safe assignment identity do not show a native-open action.
Enable **Remove completed tasks after due date** in Settings to remove completed, past-due
tasks from Personal Hub, regardless of where they came from. Local maintenance checks at
startup and every minute, including while offline. Timed tasks are removed after their due
instant; all-day tasks are removed on the next day in the task's timezone. Tasks without due
dates, open tasks, future-due tasks, and archived tasks remain. The first completed task in an
active recurring series is kept as its schedule anchor. For Canvas items, Personal Hub keeps a
local deletion marker so later feed refreshes do not recreate removed tasks. Canvas itself is
never modified.

### Logging: Daily overview, Weekly review, Activity, and Reflection

**Weekly review** brings a Monday–Sunday week together in the timezone from Settings.
Choose any date in the week, **Previous week**, **Next week**, or **This week**. This week
follows the current local week on refresh; historical browsing stays selected. **Refresh
review** reads local records only. While the page is visible it also updates once a minute.

Review task completions, manual progress, activity by list, and seven daily summaries.
Select a day and choose **Open selected day's overview**, or activate the day with Enter.
Counts cover all matching history; **Load more** expands the bounded accomplishment lists.
Undone completions are excluded. App time, website time, entered work duration and timer
duration saved to Activity are separate overlapping measurements; do not add them together.
Unrecorded usage and missing durations are labeled rather than inferred. Usage is from this PC.
The breakdown lists up to ten task lists, apps and websites per group.

Choose a metric and enable **Include this metric in Weekly review** to save your local
selection. Values use the metric's primary source and configured aggregation, such as sum,
latest or mean, over its recorded reporting dates. Missing readings are unavailable; actual
zero readings stay zero. Current and partially recorded weeks can be incomplete. Manage
definitions and primary sources in Metrics. The summary names the selected source/device and
shows its shortened source ID.

Writing is optional and autosaves. A new weekly reflection is an ordinary Reflection dated
Monday, initially titled with that week, and is also available in Reflection and Monday's
Daily overview. Choose a saved reflection from the week to edit it, or **New reflection**
to create a separate entry. Existing daily writing is never selected for editing automatically.
Use Reflection to search or delete a saved entry. The same backup, export, explicit history
deletion, masking, lock and separate reflection-sync opt-in apply. No new recording or
provider access is enabled by opening Weekly review.

Daily totals appear as separate cards. Activity uses date headings and spacious entries:
the work title comes first, followed by time, entry type, list, tags, and any entered duration.
Select an entry to read its labeled details and notes. Long titles wrap, and cards stack
in narrow windows. Reflection history also separates each title from its date.

**Daily overview** brings the day's completed tasks, logged progress, and reflection together.
It replaces Summary and is the initial Logging landing page; your remembered Logging page
still takes precedence. Use **Previous day**, **Next day**, the date picker, or **Today** to
review any date. Today follows the current day when the Hub refreshes; browsing another date
keeps that date selected. The overview uses the timezone from Settings, including daylight
saving changes. Task names, lists, and tags come from their completion snapshots, so later
task edits or cleanup do not rewrite the report. Undo/reopen removes a completion from its
totals. Activity lists initially show up to 200 entries; **Load more** reveals additional
entries up to 10,000, while the totals always include the full day.

**Day Replay** uses one cursor through that selected local day. Choose **Play** / **Pause**,
**Restart**, a playback speed, or move the time slider. Click or drag the visual timeline to
scrub anywhere in the day. Each device/source has its own lane. Hover a band for its app,
website or media and exact start/end times. With the slider or timeline focused, arrow keys
move by one minute and Page Up/Down by one hour; Home/End select the day boundaries.
**Now** lists observed apps, sites and playing media on each device, and **Apps** lists the top
twelve app/site durations through the cursor. Date or timezone changes reset playback.
**Sources (7/8)** beside the timezone opens the source checkboxes, which control both the
timeline and GIF; the scheduled-calendar layer is off initially and always labeled Scheduled.
Activate a row in **Records** to open its owning review page or Activity detail. Task lists,
charts and reflection writing remain below the replay.

While the replay plays, the playhead and the route marker move smoothly and the numbers refresh
about four times a second; pausing always shows the exact values at the cursor. Hours still ahead
of the cursor are dimmed, records at the cursor are outlined, and the playhead carries its time.
Point anywhere on the timeline to read that time before you click. While you drag, the playhead
stays under the pointer and the numbers follow. Without animations the replay steps with its
numbers instead. High contrast does not dim anything.

The replay fits the window: lanes share the available height, and any recorded route appears
beside the tabs. **Day stats** stays in place on the right while the replay plays and while you
scroll. It shows each statistic **At cursor** and for the **Whole day**, grouped by device: app,
website and media time, steps, phone app time, phone unlocks and app switches, followed by
tasks, logged progress and the six most used apps and websites. A soft bar behind a row shows how
much of the day's total the cursor has reached. **Steps reported** and **Apps
reported** are totals a phone supplied for the date without times, so they show a dash at the
cursor. Point at a row for its source and coverage. In a narrow window, or with large text, the
statistics follow the replay instead, and small windows scroll.

App and website counters accumulate recorded interval overlap through the cursor and remain
separate because their times can overlap. Timestamped step buckets count only when their
interval ends. Companion 0.8.1 adds completed 15-minute Health Connect buckets. A phone sensor
or older source supplying just a daily total stays a day-level value. Current phone app
intervals appear in the timeline; daily totals and any untimed remainder stay separate.
Playing media reports the observed playing state, not proven interaction or audibility.
Daily values retain the source reporting date and
timezone. Counts from different step sources are not added together. Coverage text explains
missing, untracked, paused, unshared, disconnected and incomplete sources; gaps do not mean
inactivity. Sleep is Not tracked.

**Export day replay as GIF…** includes checked sources, cumulative time and step counters,
device activity, media titles, the day timeline and any GPS route. It also works without GPS.
The export confirms private contents before choosing a file. It runs offline in a background
worker and cancels unfinished output on privacy or selection changes. The animation samples
the day and labels display limits on dense days; full details remain in Hub. A truncated
timeline/route must be narrowed with source filters before export. Saved GIFs remain private
plaintext copies even after records are deleted from Hub.

Recorded travel appears on an offline coordinate overview: the whole day's route is faint, and the
part reached by the cursor is drawn over it. The marker is the latest revealed sample; between two
fixes joined by a line it moves along that line, and it never moves through a gap. Sessions, gaps
and poor fixes break the route. **Load online street map** is explicit and unavailable while
network refresh is paused. It frames the whole day once, then stays where you put it. Hiding the page, masking, lock or shutdown closes that renderer.
Exact timestamps, coordinates, accuracy and additional route history remain in
**Metrics → Travel history**. Replay is local, offline-capable and does not start collection,
enable sharing, geocode coordinates or infer a travel mode.

Write directly in the overview's **Reflection** space. It uses the same records as the
Reflection page: select an existing reflection for that date or **New reflection** to add
another. Simply opening a day does not create an empty reflection. Writing autosaves after
a short pause and before changing days or leaving the page. Failed saves preserve your
draft and keep you on the current day. Reflections retain their original date when edited.
The overview works offline and respects privacy masking, lock, backup, export, and existing
reflection sync choices. Duration is only the sum of minutes you entered manually; it shows
as not tracked when no entered or timed duration was saved. Screen time is a separate measure.

**Activity** shows work grouped by local date, newest first. Choose **Log progress** for an
unplanned accomplishment or work on an open task. Enter a description and optionally notes,
a task/list/tag link, when it happened, and a duration in minutes. Linking a task never changes
its state. Manual entries can be edited or deleted. Completion entries permit a separate
note; use normal task undo/reopen to correct an accidental completion. An unavailable task
link leaves its history intact.

Filter by Today, Last 7 days, a custom range, or All dates. Search descriptions and notes,
or filter by type, list, and tag. **Include corrected history** reveals Undone completions.
On Activity or Reflection, **Clear filters · all dates** clears the search and other filters
and shows all dates. This does not change saved entries. A reflection that cannot save stays
in the editor until you correct it; clearing filters does not discard that draft.
Use **Load more** for additional matching results. **Open linked task** switches to Tracking;
the Logging selector returns to your prior page. **Reflect on this day** starts dated writing.

**Reflection** is a separate private writing surface. Choose **Write a reflection**, select
the date it is about, and optionally add a title. Multiple reflections can share a date.
Prompts are optional placeholder suggestions; skip them freely. Drafts save on this device
after a short pause in typing, with a visible **Saved on this device** state. Navigating away
also saves. A save failure leaves the writing in the editor and shows an unsaved state.
Bodies are limited to 20,000 characters. Search titles and text, select an entry to edit,
or delete your own writing. Editing an older entry retains its about-date. Optional task
links and **Link selected Activity entry** keep the records separate. **View this day's
Activity** opens its factual timeline. Writing never creates or completes a task.

Home's optional **Logged today** widget is available through **Add widget**. It shows a compact
count and opens Activity; it does not show reflection text.

History stays until you delete it. Completed-task cleanup preserves Activity and reflections.
Settings has a separate Logging history deletion preview; choose an age, review the number of
Activity entries and reflections affected, then apply the deletion. This control does not
enable automatic expiration. Backup, restore, and explicit JSON export include both record
types, including private writing.

Activity follows explicitly enabled shared-folder sync. Reflections stay local
unless **Include private reflections in shared-folder sync** is checked separately
on each participating device in Settings. Turning it off stops future receiving/publishing
on this device; already shared copies remain on other devices and in their sync shards.
Logging never enters provider refreshes or the provider collector relay. Masking and session
lock hide Logging content. All Logging features work offline and without AI.

### Calendar

Choose **Add item** to create a calendar item directly. Enter its title, start and end,
timezone, and optional location and notes. All-day items use an exclusive end date (a
one-day item ends the following day). Items save in the local **My calendar** calendar,
work offline, survive restart, and appear in Home and every Calendar view. Select an item
to **Edit item** or **Remove locally**. Local removal retains any Google copy.

Google sync is optional. In **Sources → Google → Connect / Configure**, enable
**Allow syncing selected local events to Google**, then sign in again to grant event
access. In an item's editor, select a Google calendar under **Optional sync**; other items
stay local. Choose **Sync Google** to send local changes and receive changes to those linked
items. This is an explicit action, not a background write on ordinary refresh. An uncertain
write can be retried without creating another copy. If both versions changed, sync reports
a conflict; edit the local item, choose **Use Google changes** or **Send these local changes**,
save, and sync again. If Google removes an item, its local copy is retained and will not be
recreated remotely. Choose **Keep on this device** in the editor to stop syncing an item.
Outlook and other calendar feeds continue to support incoming read-only display.

Calendar supports Month, Day, Week, and Agenda views, selected calendars/accounts, timed and
all-day events, freshness state, privacy masking, and provider deep links. Day and Week show
an hour-by-hour schedule. Select an hourly slot to start a new local scheduled task with its
due date, time, and default timezone prefilled; save it from the task editor and it appears
in that slot. Canvas assignment
tasks with a safe URL provide **Open in Canvas** from their Calendar details card. Provider calendar
events are read-only and have no create, edit, response, completion, or delete action. A
successful Google refresh removes events that were deleted or cancelled at Google; stale,
offline, and permission/error results keep the last successful in-memory snapshot because they
cannot prove a deletion. Local to-do items with due dates also appear on Calendar and include a
checkbox that completes or reopens the underlying task. Use Import iCal feed to add a direct
HTTPS iCalendar URL for read-only display; feed definitions and validators are stored locally,
while event snapshots remain in memory.

To add local calendar items from a file or list, open **Calendars** and choose **Import CSV or
list** under **Local calendar imports**. The [calendar CSV template](PERSONAL_HUB_CALENDAR_IMPORT_TEMPLATE.csv)
includes the date, time, timezone, location, description, and safe-link columns. A text list
can use `YYYY-MM-DD HH:MM | title` or `YYYY-MM-DD | title`; unprefixed rows use the defaults
shown in the dialog. Each named import appears as a selectable calendar and can be removed
from the same panel. These items are read-only local records and never change a connected
calendar.

Use **Calendars** in the toolbar when you need to change selected calendars or manage imported
iCalendar feeds; those controls stay collapsed during normal browsing. Selecting an event opens
its details in the inspector beside the calendar grid, so the current period remains visible
while reviewing the event.

### Watchlists and news

Add an RSS/Atom URL and optional include/exclude terms, refresh interval, digest-only mode,
and HTTPS policy. Entries can be selected by subscription, filtered, marked read/unread, and
opened at their validated provider link.

Web watches support exact public URLs and typed conditions for text, selector text,
structured product price, percentage decrease, and restock. Test now establishes or previews
the extraction before saving. The first observation is a baseline; only a later qualifying
transition alerts. The collector does not run page scripts, submit forms, automate logins, or
make purchases.

Choose **Add watch** to open the editor, or activate an existing watch to edit it. **Cancel**
closes the editor. The tracked list stays visible above it; privacy masking closes the editor.

### Inbox and messages

Inbox contains safe, durable task reminders, news digests, watch alerts, and source failures.
The page separates that workflow from **Messages** with top-level **Alerts** and **Messages**
tabs. Select an Alerts row to mark it read or unread, dismiss it, or archive it. These actions
change only the Hub attention record; they never mutate the originating provider item.

When unread selected messages are available, Hub shows a count-only attention notice at the top
of the window when it opens or completes a message refresh. **Review messages** opens the
Messages tab; **Dismiss** hides the notice for the current Hub session. The notice is transient
and never creates an Inbox row.

Messages use a master-detail layout: summaries remain on the left while the explicitly opened
memory-only body and its safe links appear on the right. Listing summaries never fetches all
bodies. The displayed body is sanitized plain text with inert, separately listed HTTP(S) links.
**Clear summaries** deletes the Hub's local summaries and memory-only bodies, not provider mail
or Slack content. The message section starts in **Primary** and provides local **Promotions**,
**Social**, **Updates**, and **Spam** filters with item counts. Gmail labels and Outlook
categories are used when present; otherwise conservative local sender/subject rules classify the
summary. Selecting a filter only changes the Hub view—nothing is moved, deleted, labeled, or
marked in the provider mailbox. Spam is hidden from the default Primary view, Today, and the
count-only attention notice, but remains available in its own filter for review.

### Sources and Settings

Sources displays Canvas Student, Google, Microsoft, and Slack connections and their safe
health/freshness information. Select one of those rows and choose **Connect / Configure**.
Canvas accepts its private HTTPS iCalendar feed URL and imports due-dated local tasks. Google
and Microsoft accept a desktop/public OAuth client ID (and an optional client secret), then open
the system browser once for PKCE sign-in. Slack accepts one read-only API token plus one channel
ID or saved search. Calendar also supports standalone read-only iCalendar feed imports, which
are managed separately from platform connections.
Secret fields—including the full Canvas feed URL—go directly to the Hub vault and are not saved
in settings. You can then refresh,
reconnect, enable/disable, or disconnect the source. Disabled sources are excluded from scheduled
refresh across restart; disconnect clears provider tokens and connector-owned local message state
without changing provider data.

Settings provides privacy, tray/startup, notification, quiet-hour, digest, refresh, retention,
Canvas cleanup, and accessibility controls plus redacted diagnostics. Use **Pause network
refresh** in the tray menu to temporarily hold source and map refreshes; Settings shows its
current state. The pause lasts for the current session. Database backup, integrity-checked
restore, and credential-free JSON export are user-facing actions. Restore is refused while
refresh or maintenance work is active.

While network refresh is paused, Sources also offers **Resume network refresh** directly.
This uses the same session pause control as the tray; connecting and refreshing individual
sources remain separate actions. Source and shared-folder sync actions stack in narrow windows.

The connection composition and setup UI are present. Publishing a release still requires a
rotated non-production Canvas feed, project-owned Google and Microsoft OAuth registrations, and
live Canvas, Google, Microsoft, and Slack acceptance connections; deterministic tests are not
represented as release evidence.

## Provider permissions

| Provider | Purpose | Approved scope(s) | Not available |
| --- | --- | --- | --- |
| Canvas Student | import calendar items as local due tasks | private iCalendar feed URL; no API scope | Canvas writes, submissions, grade/course API access |
| Google Calendar | selected calendar display; opt-in sync for local items | `https://www.googleapis.com/auth/calendar.readonly`; optional `https://www.googleapis.com/auth/calendar.events` after reauthorization | Responses, invitations, remote deletion, and changes to unlinked events |
| Outlook Calendar | selected read-only calendars | `Calendars.Read` | Event writes or responses |
| Gmail | selected unread folder/query summaries and explicit body | `https://www.googleapis.com/auth/gmail.readonly` | Send, reply, draft, labels, archive, trash, attachments |
| Outlook Mail | selected unread folder summaries and explicit body | `Mail.Read` | Send, reply, draft, move, delete |
| Slack | selected channel history or saved search | `channels:history` or `search:read` | Posting, reactions, uploads |

OAuth uses desktop PKCE with a temporary exact-loopback callback. Authorization state and
verifier values stay in memory; tokens and optional client secrets are stored only in the
Personal Hub credential namespace. Project-owned OAuth client IDs and test accounts are
required for live-provider release acceptance. Never put client secrets or tokens in repository
configuration.

## Network refresh pause, privacy, and lock behavior

- Network refresh pause prevents provider adapters from reaching tokens, DNS, or transports.
- Last-good in-memory calendar/provider snapshots may be shown as paused or stale; local tasks
  and already retained items remain usable.
- Privacy masking replaces sensitive calendar, message, and Inbox text with a fixed label.
- Windows session lock clears message bodies and hides sensitive previews. Network work can
  pause while locked and resume without replaying every missed poll.
- Message HTML never renders as active HTML. Remote images, scripts, forms, embedded content,
  custom schemes, and automatic links are blocked.
- Quiet hours and notification settings affect operating-system delivery, while eligible
  attention items remain available in the Hub Inbox.
- Immediate watch alerts and task reminders use durable Windows-delivery claims. Delivery,
  failure, and quiet-hours suppression are recorded without storing notification content.

## Retention and deletion

Defaults are 90 days for archived Inbox data, 30 days for audit metadata, 30 days or 500
items per feed subscription, 90 days or 500 observations per watch, and 7 days or 500 message
summaries per source. Message summary retention can be set to 0 for session-only behavior and
is bounded at 30 days. Full message bodies and connected-calendar snapshots are memory-only;
explicitly imported local calendar items remain until the named import is removed. Calendar
event completion state is not stored; task completion remains part of each local task record.
Credentials remain until disconnect and are not included in ordinary database backup/export.

Retention cleanup runs once per local calendar day, including while network refresh is paused.
It removes eligible archived/dismissed Inbox history, audit metadata, feed entries, watch
history, message summaries, and old notification claims. One watch observation is retained as
the comparison baseline so cleanup cannot manufacture a false transition.

Uninstall always removes Personal Hub binaries and its startup registration. The uninstaller
asks whether to preserve `%LOCALAPPDATA%\PersonalHub` for reinstall or delete Hub settings,
tasks, summaries, watch history, credentials, logs, and backups. Silent uninstall preserves
data unless `/DELETEUSERDATA=yes` is supplied. Neither choice targets Local Assistant.

## Backup and recovery

Backups default to compressed `.db.gz` files. Raw SQLite backups remain available;
Restore accepts both formats and upgrades older supported schemas. In Settings,
**Optimize local storage** compresses verified existing backups and reclaims unused
database space while retaining history. It runs in a worker and reports any backups
that could not be compressed. See [Storage maintenance](PERSONAL_HUB_STORAGE.md)
for recovery limits, audit sampling and the optional command-line operation.

The Hub database backup uses SQLite's online backup API. Restore first checks database
integrity and schema compatibility, restores through a temporary file, and atomically replaces
only the active Hub database. Credentials are excluded from ordinary backup. Keep a backup
outside the installation directory before upgrade or repair. The release runbook contains the
developer verification commands and rollback procedure.

**Export local data** writes an atomic JSON document containing bounded settings, tasks,
Inbox records, source metadata, feeds, watches, and retained
message summaries. It excludes the Hub data path, credentials, message bodies, and memory-only
calendar snapshots. It includes local tasks and explicitly imported calendar items. Treat the
export as sensitive because it intentionally contains your visible local content.

## Sync across devices

In **Settings → Device sync**, the per-device snapshot table shows this PC and each device
seen in the last successful folder exchange, identified by its short ID. **Last snapshot**
uses your Hub timezone; **Snapshot age** shows how old it is or flags a device clock ahead.
Choose **Sync now** after upgrading to populate the list. Old snapshots keep their original
dates when the folder is synced again. The list is saved across restarts and failed syncs;
it describes received files rather than live device connectivity. Masking and lock hide it.

For Android steps and separately approved travel across different Wi-Fi networks or cellular,
use **Logging → Metrics → Devices and transfer → Encrypted cloud relay**. Deploy a private
HTTPS server, connect the selected source on Windows, then select encrypted cloud mode and
paste its pairing string into Android. Enable cellular/VPN separately if wanted. The phone
waits for PC confirmation before clearing queued updates. This is separate from the desktop
shared-folder sync described below. See [cloud relay setup](PERSONAL_HUB_CLOUD_RELAY.md).

Personal Hub can share local Hub data through a folder that you control. In **Settings**, open
**Sync across devices**, select **Browse…** to choose the shared folder on each device, then
select **Save folder**, select **Protection**, and choose **Sync now**. The default
**Passphrase encryption (recommended)** requires at least 12 characters and the same passphrase
on every device. **No passphrase (unencrypted)** disables the passphrase field and writes readable
files; anyone with shared-folder access can read or change them. This applies to both local
records and provider snapshots, including private reflections if separately enabled. The choice
is remembered only on this device. Use the same protection on every device. To change protection
for an existing profile, choose a new shared folder on all devices; existing files are not
automatically converted or removed. Manual sync is always available; optional automatic sync
is configured separately as described above. The folder may be local, removable, an SMB
share, or a user-managed cloud folder such as OneDrive or Dropbox. Personal Hub does not create
a hosted account or run an inbound service.

By default, **This device only** keeps provider data on the device. The `.sync` shard includes
local task lists and tasks, explicitly imported calendar items, feed subscriptions, watch
definitions, and selected shared preferences and view state. It does not include passwords,
OAuth tokens, the credential vault, provider connections or caches, message content, feed entries,
watch history, Inbox history, or private iCalendar feed URLs.

To share provider snapshots, set one device to **Provider collector** and select the categories
to publish: Calendars, Message summaries, News entries, and Watch results. Use **Sync now** on
that device to replace its collector shard using the selected protection with the latest bounded
snapshots already loaded in Personal Hub. Set other devices to **Snapshot consumer**. Consumer mode turns provider
access off on those devices; **Sync now** reads the collector shard and adds its snapshots to the
usual Calendar, Messages, News, Watchlists, Home, and Inbox views. Unchecking a category stops
future imports for that category. Previously received content follows its normal local retention.
Update and restart every Windows Hub before changing collectors. Select **Provider collector**
on the new device and sync it. Its publication takes over the single `provider.relay` file;
the former collector becomes a consumer when it next syncs and sees the new publication.
Changing away from collector releases only that device's publication on its next sync.
No manual file deletion is needed. Changes made offline survive restart and wait for a permitted
sync. Existing legacy collector files migrate automatically after validation, retaining one
retired copy per device in the same private folder. Older Windows versions need updating to
read the new filename. See [Changing the provider collector](PERSONAL_HUB_DEVICE_SYNC.md).

The collector includes its most recently loaded calendar query window, selected message summaries,
retained feed entries, and bounded watch observations/alerts. It never shares credentials, provider
connection metadata, full message bodies, private iCalendar feed URLs, or Google event-write
bindings. The passphrase is used only for the current sync and is not saved by Hub. Anyone with
access to the folder and passphrase can read encrypted relay contents; no-passphrase contents
are readable with folder access alone.

The collector must be online and able to reach both providers and the shared folder when it needs
to refresh and publish new information. It does not need to stay online afterward. Consumer
devices can keep using their last received snapshots while the collector is offline; those
snapshots become stale and expire after at most 30 days. With a cloud folder, the folder sync
client must upload the collector file, and consumer devices need their folder clients to download
it.

Changes merge by their UTC update time. A deletion is carried by a tombstone in the selected
protection mode, so it continues to propagate after another device has been offline. Equal-time conflicting edits use a
stable deterministic tie-breaker and are reported in the sync result. If the passphrase is wrong,
the protection setting differs, the folder is damaged, or it belongs to another Hub profile,
the sync stops without replacing your local data. Passphrase length and authentication errors are shown directly instead of
a generic Hub validation error. Keep a separate backup before changing or removing a shared folder.

## Troubleshooting

- **Refresh paused:** resume network refresh before retrying a remote source.
- **Offline or disconnected:** check the device's network connection, then retry the source.
- **Permission required:** reconnect with only the scope shown above.
- **Stale:** the last successful snapshot is being shown after a safe refresh failure.
- **Disconnected:** select the provider under Sources, choose **Connect / Configure**, enter the
  provider's desktop OAuth client ID or read-only Slack token, and reconnect.
- **A source fails:** other sources continue; use Settings diagnostics for a content-free
  state, last success, and safe error category.
- **A body disappeared:** message bodies intentionally clear on lock, source clear, shutdown,
  and process exit; open the summary again while online.
- **Sync failed:** confirm that the folder is reachable, every device uses the same protection setting and, when encrypted, the same passphrase,
  and the folder was not paired with a different Personal Hub profile. Sync again after restoring
  access; a failed sync does not replace the local database.

See `PERSONAL_HUB_PRIVACY.md` for the exact data boundary and
`PERSONAL_HUB_RELEASE_RUNBOOK.md` for release-only acceptance steps.

## Personal metrics in Logging

The Overview tab separates **Daily values** from **Measurement records** in labeled tables.
The records table includes timestamps, values, units, timezones, record IDs, and revisions;
it shows up to 200 records. Selected daily metrics appear as cards in Daily overview.
Devices and transfer groups source permissions, network pairing, and snapshot files separately.
Metrics keeps section navigation and action results above each section's scrolling content.
In narrow windows, use **Metrics section** to choose Overview, Devices and transfer, Custom
metrics and files, or Travel history. Wider windows show the same destinations as tabs.
Measurement deletion and re-import controls are under **Measurement history controls**.
In Travel history, review controls come first; expand **Location permission and retention**
to change receipt settings or **Location files and deletion** to import, export or delete.
Empty travel periods explain whether a source is missing, revoked, not approved for location
receipt, or has no samples for the selected dates. Changing sections does not start an online map.

Open Logging > Metrics to define measurements, review trends and daily totals, choose primary
sources, and manage devices. Both manual encrypted files and paired local-network transfer
are available. Personal Hub Steps for Android counts directly on the phone after **Start
counting** and physical activity consent, or reads permitted Health Connect phone/watch
totals. Each mode keeps its own history and Source ID; choose one primary source in Hub.
Sleep/ring connections are deferred. Sources and Settings include a link to device and privacy controls.
See PERSONAL_HUB_METRICS.md for complete setup, custom CSV/JSON imports and sender examples.
See [Android Steps setup](PERSONAL_HUB_ANDROID_STEPS.md) to install the APK, pair your phone
and PC, or import an encrypted step snapshot.

Pair each source once; saved pairing survives app/device restarts and companion upgrades.
Enable **Start LAN receiver automatically when Hub opens** on Windows to restore its saved
listener after launch. In the phone's connection settings, **Auto sync on local network**
uses a saved 15, 30 or 60 minute interval (15 by default). Keep the devices on reachable
Wi-Fi/Ethernet with Hub running, including in its tray. Android may delay background runs.
Manual Sync remains available; queued readings wait when the PC is unavailable. Snapshot
mode or auto-sync off stops automatic uploads. Address/port changes or cleared/revoked
connections need pairing again. Travel uploads retain their separate consent.

The companion also offers **Screen time → Allow Usage access → Enable screen time**.
Open **Review screen time and privacy** for daily totals, per-app durations, unlocks and
app switches over the last 30 days. Pause and confirmed deletion are independent of steps and travel. This
history stays on the phone; it is not merged into Windows Screen time.
See [Android screen-time setup](PERSONAL_HUB_ANDROID_SCREEN_TIME.md) for permissions,
background refresh, retention and accuracy limits.

The Android companion can record travel when you explicitly start it and grant location
access. Companion **0.12.0 (33)** offers **Adaptive sampling (less often while stationary)**.
Detailed sampling uses five seconds when selected, otherwise ten. After two minutes of
stationary precise GPS, requests slow to 60 seconds with an armed significant-motion
sensor or 30 seconds without one. Motion/displacement restores detailed sampling;
departure detection can wait for the next fix. Turn adaptive sampling off for fixed
intervals. Weak GPS and approximate network fallback retain their original uncertainty;
recent precise GPS takes priority. Settings apply immediately.

**Recording health** shows the last saved time/age, provider/accuracy, samples used/remaining,
database size, phone free space, dropped samples and last successful travel folder upload.
Publication confirms a folder write, not PC import. Local retention is 90 days with a
2,000,000-point cap; old untransferred history still expires. Low disk/full storage stops
recording safely. Legacy shared-folder uploads still allow 50,000 total records, and larger
history is refused with an explicit message rather than truncated. Export before deleting
phone copies. Install over the existing companion and start recording after updating;
Android can still delay updates and manual restart after reboot remains necessary.

Companion **0.13.1 (35)** fixes a reproduced memory failure when uploading with a large
encrypted travel archive in the shared folder. Install over the existing app, reopen
it, restart travel recording if needed and retry **Upload selected history to shared
folder**. It verifies the written bytes before reporting success and gives separate
messages for protection, profile, folder access and size failures. Phone originals and
sharing choices remain intact. For history beyond legacy limits, upgrade all participating
devices before explicitly activating incremental sync; the APK alone does not migrate them.
See [large travel uploads](PERSONAL_HUB_LOCATION_HISTORY.md) for private staging and limits.

Open **Logging → Metrics → Travel history** for daily/weekly review. **Smoothed GPS**
and Day Replay use precise GPS for lines and show approximate observations as separate
gray points. Their provider and uncertainty remain visible; original samples stay in
**Recorded GPS** and the exact table. Phone and PC travel sharing retain their separate opt-ins. Old missing travel
cannot be recovered. See [Location history setup](PERSONAL_HUB_LOCATION_HISTORY.md).

In **Logging → Daily overview → Day Replay**, choose the date and replay timezone
(**Asia/Taipei** for a Taipei day), then use **First location fix**, Play or the time slider.
The marker follows revealed GPS observations and labels stale positions as gaps. The
offline map keeps a fixed viewport. **Export day replay as GIF…** saves a private animation
of the day timeline, selected statistics and recorded route. It works offline and
keeps gaps open; anyone with the GIF can see the selected history. Export runs in a background
worker and unfinished output is cancelled when the view becomes private or changes.

Travel history defaults to **Smoothed GPS** to reduce wiggles and isolated spikes.
The approximate GPS-preferred connected distance excludes network detours.
The exact sample table retains every observation. Choose
**Recorded GPS** to compare original fixes. **Snap to roads and paths…** asks to download
OpenStreetMap road data for a rounded area from Overpass; matching stays on the PC and no
individual fixes/timestamps are sent. The resulting **Roads and paths (estimated)** view
follows connected roads where a plausible match exists, including older fixes up to three
minutes apart. Unsuccessful matches keep the one-minute GPS gaps; longer gaps and distant
fixes stay unmatched. It supports local periods up to 5,000 fixes and 100 km²; use Day for smaller
ranges. Changing the range or hiding/masking the page clears the estimate. GeoJSON exports
the selected display and labels estimates. Recorded history remains intact. Restart Hub
to load these desktop changes; install companion 0.10.3 for the future recording fix.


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

Extension 0.1.6 replaces REC with compact time saved today on the focused site when the
updated Hub/helper supplies totals. Click the toolbar icon for the focused-site duration,
today's colored distribution bar, and site percentages and times. The eight largest sites
are shown individually; Other contains the rest. Totals combine supported browsers using
Hub's timezone and update after saves, approximately every five seconds. Pin the extension
to keep its badge visible. Update Hub and its helper, export the extension again, reload it
and restart Hub to enable the new display. Privacy masking hides these details on the next
heartbeat while recording continues; WAIT, OFF and ! still explain recording interruptions.


### Manage device names, imports and removal

In **Settings → Manage devices**, select a PC or received source, edit its local name,
and **Save device settings**. Peer snapshot imports can be stopped or resumed; removing
a peer keeps its existing history. **Hide from this list** tidies old or duplicate
entries without changing history or imports. For metric sources, choose a summary metric or preview
**Remove source and history**, which revokes receipt access and deletes received source
history after confirmation. Phone originals and backups remain. See
[device management](PERSONAL_HUB_DEVICE_SYNC.md#manage-devices-on-this-pc) for details.
