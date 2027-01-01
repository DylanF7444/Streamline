# Personal Hub implementation status

## Phone upload only, one file per day — January 1, 2027

At the user's request, the phone now only sends. It no longer reads or scans anything from the PC.

- **Phone:** Companion **0.15.0 (39)** adds **Upload only, one file per day**. New records are
  appended to `phone-uploads/phone-<day>-<writer>.phub`, about every 15 minutes while automatic
  folder upload is on. Sections are kept privately for 30 days to repair a missing or cut file.
  The phone shows only its own last 7 days; what it stores is unchanged.
- **PC:** reads `phone-uploads` beside `.personal-hub-sync-v2` and continues from the same stream
  position, so switching leaves no gap. Finished files are not read again. **Settings → Sync** shows
  the newest file, a missing earlier day and an unfinished file.
- Streams, operations and envelopes are unchanged. The file format has one shared fixture,
  `contracts/phone-upload-v1.fixture.json`. No PC schema change; the phone's sync database is now
  version 2.

**On the user's phone:** 0.15.0 was installed over 0.14.1 with data kept, and the option was turned
on. FolderSync has a new one-way pair without a schedule; the old two-way pair's 15-minute schedule
is off. The first sync put the file on the PC in 11 seconds and a later sync of the grown file took
12 seconds, against 77 seconds for the last successful two-way run. Both copies were identical.
Installing stopped the step and travel recorders for about 40 seconds; both were restarted.

**On the PC:** the running desktop app was not restarted, so it does not read the file yet. On a
temporary copy of the real database, the new code applied all 114 changes in one 2.8-second pass
with nothing waiting.

Checks: the full Python suite gave **1,219 passed and 0 failed**. 106 Android unit tests pass, and lint and the debug build succeed.
On an emulator, the 4 daily-upload tests and 16 screen and scheduling tests pass, and the PC reader
accepted the files written there. `ruff`, documentation and import checks pass. No installer was
built and the APK was not published to Drive, as the user asked earlier.

## Screen time is published in batches — January 1, 2027

At the user's request, the PC writes fewer sync files. Each publication is at least three files
(data, commit, index), nothing removes them, and FolderSync checks every one on every run.

- **Cause:** app time, site time and switch/unlock events were published about once a minute:
  1,471 of the PC's 1,485 publications in the last 24 hours.
- **Change:** automatic sync sends those, and media time, together about every 15 minutes, which
  matches the phone's FolderSync schedule. Tasks, calendar and other edits are not held.
  **Sync now** sends everything waiting. Held records stay in the PC database; if Hub closes
  first, they are sent after it next starts.
- Held records do not count as catch-up work, so the scheduler does not keep running for them. A
  partly written batch, a damaged saved time or a clock that moved back never holds the queue.
- No wire format, schema or companion change.

Replaying the last 24 hours of publications through the rule gives 64 instead of 1,471, or about
190 files instead of 4,400. Existing files are not removed. The phone's own publications and the
PC's receipts for them are unchanged: about 390 files in the last 12 hours.

Checks: the full run, one process per file and ten at a time, gave **1,204 passed and 2 failed**.
One was a test stand-in that did not accept the new argument; it is fixed and its file passes.
The other is the Day Replay GIF export test, which has a 20-second limit. It timed out in the
full run and in four parallel reruns, and passes alone. The whole test takes about 15 seconds
alone on unchanged commit `c70190d` and 20 seconds here; sync code is not involved. `ruff`,
documentation and import checks pass. The running desktop app was not restarted, so the batching
has not run there yet.

## Recovery checkpoints no longer multiply folders — January 1, 2027

The user reported that FolderSync on the phone now checks 1,189 folders.

- **Cause:** 914 of them were four recovery checkpoints. The PC made one automatically every six
  hours, and each spread its new files over up to 256 new bucket folders. Nothing removes them.
- **Fix:** a new checkpoint adds its files to the archive that already holds the most, and keeps
  its catalog in one bucket. It adds about four folders. The catalog format already allowed an
  entry to name another checkpoint's archive, so the companion needs no update.
- Automatic checkpoints are now at least a day apart instead of six hours. Originals stay in the
  `objects` folder and the PC database in between. **Save or resume a recovery checkpoint** still
  works at any time.
- A file missing from the shared archive is restored there. Damaged files are still kept and
  copied elsewhere. The storage limit counts each archived file once.

Nothing was deleted, so the existing folders remain. Still growing: `objects` held 6,153 files
after about a day and a half. Its folder count stays at 257, but FolderSync checks every file.

Checks: on a private copy of the user's database, with the archives rebuilt in a temporary
folder, the next checkpoint archived 786 new files and added three folders of its own plus one
index folder. 400 sampled originals read back correctly. The copy was deleted.
Every test file, one process each and ten at a time, passes: **1,200 tests**. `ruff`,
documentation and import checks pass.
The running desktop app was not restarted, so it does not use this fix yet.

With the user's approval, the phone's **Personal Hub Data** pair now also excludes folders whose
name starts with `archive-`. That leaves 348 of the phone's 1,702 folders to check. The next run
checked 6,562 files instead of 11,416, copied 143, deleted none and took 1 min 43 s instead of
4 min 54 s. Both sides still hold all 4,997 archive files. Remove the filter before rejoining the
phone from a checkpoint.

Later that day, also with approval, that filter was widened from `archive-` to `recovery`. It
leaves 263 folders: 257 under `objects` and six others. The next run checked 6,699 files, copied
2, deleted none and took 1 min 10 s; the scheduled run just before it copied 147 files and took
1 min 57 s. Both sides still hold all 5,072 recovery files. New checkpoints no longer add folders
to the phone's scan. The 256 `objects` folders are part of the layout both apps read.

## App and website icons, readable names and shorter text — January 1, 2027

At the user's request, Daily overview and the other pages show app and website icons, and long
explanations became short lines with the rest under **Details**.

- **Icons and names:** Daily overview, Weekly review, Day Replay, Screen time and Listening
  history use the same names and icons: **Brave** for `brave.exe`, **youtube.com** for
  `www.youtube.com`, and phone labels such as **Balatro** for package names. The recorded name
  stays in tooltips or details. Stored records, rules, sync and exports are unchanged.
- **App icons survive a restart.** `app_icons.py` saves up to 512 icons in `app-icons` on this PC
  and can find installed programs through Windows' App Paths list and the Windows folder.
  Deleting app history or restoring a backup clears it. Icons are not synced or backed up.
- **Shorter text:** `notes.py` shows one line; **Details** opens labeled points. It replaces the
  paragraphs in Screen time, Listening history, Metrics, Travel, Sync, Devices, recovery dialogs,
  Weekly review and Daily overview. Screen readers get the full text while it is closed.
- **Line icons:** every sidebar page has its own icon, and so do Settings sections, Home cards,
  summary cards, sources, alerts, messages, activity, reflections, places and calendar items.
  News and watches show the site's icon when it is stored on this PC, otherwise initials.
- **Layout:** Usage by device shows icons and times such as `2h 40m` instead of `160.00`. The
  large gaps in Metrics are gone.

References, read as search summaries rather than full pages:
[progressive disclosure](https://nngroup.com/articles/progressive-disclosure/),
[Windows app settings](https://learn.microsoft.com/en-us/windows/apps/design/app-settings/guidelines-for-app-settings),
[SettingsCard](https://learn.microsoft.com/en-us/dotnet/communitytoolkit/windows/settingscontrols/settingscard),
[Apple Screen Time](https://support.apple.com/guide/mac-help/track-app-and-device-usage-in-screen-time-mchlf2c0c770/12.0/mac),
[Digital Wellbeing](https://support.google.com/android/answer/9346420?hl=en) and
[a screen-time card](https://21st.dev/@itsankitverma/components/screen-time-card).

No schema, sync, network or wire format changed.

Checks: every test file, one process each and ten at a time, gave **1,193 passed and 5 failed**.
Four are the date-dependent failures in `test_application.py`, `test_calendar_hourly_ui.py`,
`test_phase3_calendar_ui.py` and `test_performance_ui.py`; they also fail on unchanged commit
`c70190d`. The fifth, a Day Replay width check, read the page before its layout settled. That
happened in 4 of 15 runs on `c70190d` and 3 of 15 here, and the overflow was gone after one more
event pass. The test now waits for the layout and its file passes. `ruff check`,
`ruff format --check`, documentation and import checks pass.

Pages were checked in off-screen renders with synthetic data: dark, light and high contrast, at
1.5× text and 760 px wide. Real icons for Brave, Edge, Visual Studio Code and Excel loaded in a
separate check on this PC. The running app was not checked with real records. The Android
companion did not change, and no installer or APK was built.

## Animations across the app, with a smoother Day Replay — January 1, 2027

At the user's request, every feature was compared with online animation examples and given short,
shared motion. [The motion plan](PERSONAL_HUB_MOTION_PLAN.md) lists the references, rules, choices
per feature and measured results.

- **Foundation:** `motion.py` and `motion_widgets.py` hold one set of timings (120–380 ms) and one
  switch. Motion is off when **Enable animations** or the Windows animation setting is off. Input
  reaches the finished page during an animation. Masking and lock end every animation, drop its
  pictures and are never animated.
- **App:** sliding navigation and tab markers, directional Calendar and section changes, list rows
  that glide, a strike line on completed tasks, rolling totals, a focus ring, growing charts,
  routes that draw in, and a cross-fade between themes.
- **Day Replay:** the playhead and route marker move on every display frame; numbers, tables and
  records still refresh about four times a second. Hours ahead are dimmed, current records are
  outlined, the playhead shows its time, and hovering shows a time before a click. The marker
  never moves through a recording gap. The street map frames the day once instead of re-centering
  on every update. A playback frame costs 0.6 ms instead of 19.8 ms on a synthetic busy day.
- **Android companion:** pages arrive from their own side, the step total counts up, timelines and
  hourly bars draw in once per day, and Show / Hide sections open and close. It follows the
  phone's own animation setting.

No stored data, sync, network, schema or wire format changed.

Checks: every test file, run in parallel processes, gave **1,167 passed and 4 failed**. The four
are the date-dependent failures in the files listed in the next entry; they also fail on unchanged
commit `67e31a5`. `node --test tests/travel_map.test.cjs` passes (5). `ruff check`,
`ruff format --check`, documentation and import checks pass. Android JVM tests, lint and debug
assembly pass. All **82** device tests pass on a Pixel 10 emulator, run one class at a time, and
10 UI tests pass again with system animations off. An earlier emulator run was killed when the
emulator ran out of memory. The desktop was checked in off-screen renders with synthetic data in
the dark, light and high-contrast themes, not in the running app with real records.

Not done: nothing ran on the user's phone, and no installer or APK was published. The companion
stays **0.14.1 (38)**; raise it for the next distributed update. The street map's motion was only
checked with a simulated map.

## Day Replay on one screen with fixed day statistics — January 1, 2027

At the user's request, Day Replay fits one screen and the day's statistics stay in place. The
replay was 1,644 px tall in a 660 px page at the default 1280×820 window.

- The replay takes the height of the page. Lanes share the available space, the source
  checkboxes open from **Sources**, the route sits beside the detail tabs, and records are a tab.
- **Day stats** is pinned to the right of the scrolling page. Each row shows the value at the
  cursor and for the whole day. Phone unlocks and app switches are included. The counter cards
  and the tasks/progress cards moved here.
- The panel is pinned only when both fit side by side; otherwise it follows the replay. Windows
  shorter than the replay's minimum height (about 471 px, more with large text) still scroll.
- Masking and lock clear and hide the panel. No stored data, sync, network or GIF export
  behavior changed.

Checks: every test file, run across eight processes, gave **1,148 passed and 4 failed**. The
failures are in `test_application.py`, `test_calendar_hourly_ui.py`, `test_phase3_calendar_ui.py`
(all three also fail on commit `e07aaea`) and `test_performance_ui.py` (it failed before this
change). They depend on today's date and are not fixed here. After a final fix for resizing while
content is hidden, the replay, logging, listening, readability, orientation, weekly review and
usage chart files passed again: **45 tests**. `ruff`, documentation and import checks pass. The
layout was checked in offscreen renders with synthetic data from 720×460 to 1920×1032 and at
125% and 175% text, not in the running app with real records.

## Snipping Tool is not an app switch — January 1, 2027

At the user's request, PC switches pass over Snipping Tool, so a screenshot and the return to
the same app add nothing. Switches already saved for it are hidden when read; stored and
shared records are unchanged. Snipping Tool still counts in app time.

Checks: `tests/test_usage_events.py` and `tests/ui/test_usage_events_ui.py` pass, as do
`ruff check` and `ruff format --check`. The full lane was not rerun.

## Home-screen clutter and slow FolderSync runs — January 1, 2027

- One UI Home was never saved as a switch, but it was **4,922 of 9,831** phone sessions on the
  user's PC and filled the session lists. The companion's App timeline and the PC Timeline and
  exact History now leave out phone Home and system screens. Recorded sessions and daily totals
  are unchanged. The phone asks Android which apps are Home; the PC uses a list of common ones.
- A FolderSync run that looked stuck at 12/789 folders was still working: it spent about 4.5
  minutes checking 1,324 folders and 15,350 files, then copied 57 files and finished.
- About half of those files (7,900) were provider relay snapshots. The v2 collector published
  one on every sync slice, up to 550 an hour, with no items in them. It now publishes when the
  content changes, and repeats unchanged content once a day to extend its 30-day validity.
  Existing files are not removed. The companion never reads the `relay-*` folders.
- Still growing: normal sync adds several small `objects` files per slice, and each recovery
  checkpoint adds roughly 270 folders. Nothing prunes either.

Checks: affected PC files (relay, all v2 sync, device sync, timeline, screen-time UI) pass:
**205 tests**, plus **29** in the relay files run first. `ruff` passes. The full lane was not
rerun. Android JVM tests, lint and assembly pass. The emulator run of 18 screen-time tests had
two timing failures in `ScreenTimeUiTest` straight after a cold boot; that class then passed
three times in a row on the same build. Companion **0.14.1 (38)** was installed in place on the
user's phone. The phone's two real unlocks and its app switches arrived on the PC through
FolderSync and Google Drive. The desktop app was then restarted with both PC fixes.

With the user's approval, the phone's **Personal Hub Data** pair now excludes folders whose
name starts with `relay-`. The next run checked 7,698 files, copied 42, deleted none and took
2 min 56 s; relay file counts stayed the same on both sides. After the user restarted the
desktop app at 01:54, it wrote one relay publication in six minutes while 45 other sync
objects were written.

The user deferred installers on both platforms, including the APK upload to Drive. The files in
`dist/android` are still 0.14.0.

## Phone unlocks and app switches — January 1, 2027

**Logging → Screen time → Unlocks & switches** records exact PC app switches and shows
phone unlocks and app switches received through usage sharing. Companion **0.14.0 (37)**
records both from the existing Android usage events and shows them in its screen-time review.
The user chose: exact times plus the app switched to; Home, system screens and reopening the
same app do not count; a PC switch counts after one second in front; sharing follows the
existing usage choice.

- Schema 27 adds `hub_usage_events`: one record per device and UTC hour, revision = event
  count, at most 600 unlocks and 600 switches. `contracts/usage-events.fixture.json` is
  shared by the Python and Kotlin tests.
- A Windows foreground-change hook times switches; the five-second sample is the fallback.
- v1 and v2 sync carry the `usage_events` collection. Registered v2 capability lists stay
  at their released values because peers compare them exactly. The phone only publishes.
- Update every PC and the phone. An un-updated v1 PC rejects a snapshot that contains the
  collection; an un-updated v2 device ignores it. Make a new recovery checkpoint afterwards.

Checks:
- All of `tests/`, split over eight parallel pytest processes: **1140 passed, 4 failed**. The four
  (`test_performance_ui` completed-days reuse, `test_phase3_calendar_ui` completion
  controls, `test_calendar_hourly_ui`, `test_application` calendar refresh) assume the PC's
  local date equals the UTC date; the run was at 00:50 local, UTC+8. The three calendar files
  passed with the process set to `TZ=UTC0`, and the performance file passed with the default
  reporting timezone set to the PC's. They were not changed and will fail again in those hours.
- `ruff check`, `ruff format --check`, `check_documentation_consistency.py` and
  `check_personal_hub_imports.py` pass.
- `scripts/build_android_steps.ps1`: **100 JVM tests**, lint (0 errors, 97 warnings) and
  assembly pass.
- `Pixel_10` emulator: **OK (78 tests)** with two optional desktop-fixture skips. The review
  screen test added afterwards passes separately.
- User's phone (SM-S942U1): installed in place over 0.13.2; the 416 saved usage rows and
  enabled recording remained. Opening Settings, Home and the companion recorded exactly two
  switches. **Not checked on it:** an unlock (its Android log does report matched lock and
  unlock events) and arrival of these records on a PC.
- The running desktop app still uses the previous code and schema 26. `dist/PersonalHub.exe`
  and the installer were not rebuilt.
- Google Drive delivery is **pending**: no Drive connector was available.

## Hide old device entries — December 31, 2026

**Settings → Manage devices** gained **Hide from this list** and **Show hidden devices**.
The list unions this PC, snapshot publisher IDs and history source IDs, so one phone
appears at least twice, and each fresh companion sync setup adds a publisher ID.
**Remove device** stops imports but keeps the entry listed. Hiding is a local display
choice (`devices.hidden.*`): history, imports, summaries and shared files are unchanged.
No schema or wire-format change.

On the user's live database, five extra entries were hidden and three entries named,
leaving this PC, the other PC and two phone histories. Nothing was deleted. The running
app was not restarted, so the new controls were not observed in it.

Checks: `python -m pytest tests/ui/test_device_management_ui.py -q` (**3 passed**), plus
`ruff check` and `ruff format --check` on the changed Python files. The full lane was not run.

## Desktop freeze and tab-switch latency fix — December 31, 2026

Read-only sampling of the user's live database showed an automatic sync slice roughly every
**7 seconds**. Each completed slice ran `render_all` on the Qt thread (**1,687 ms** on a
snapshot). `render_all` re-saved the shared `calendar_view_mode` setting, whose capture
trigger counted as a native change, so the next sync started 3 seconds later. Screen-time
checkpoints every 5 seconds also queued slices.

Changes:
- Change-triggered automatic syncs keep the 3-second debounce, but a new slice starts at
  most once every **30 seconds** (the user's choice). The saved periodic interval is
  unchanged.
- The desktop re-renders after an automatic sync only when the slice applied peer
  records, or when v1, a manual sync or a request flow ran.
- Unchanged calendar mode, workspace mode, network-pause and privacy values are no longer
  re-saved or re-applied on every render.
- The device-sync status tick runs only while Settings is visible. Local storage is
  measured only on Settings.
- Calendar navigation skips its rebuild when the filter and date are unchanged.
- Day Replay is built only while Summary is active, and renders its cursor once.
- Screen-time background ticks reuse usage totals: 60 s for completed days, 1 s for
  ranges that include today. Phone labels are cached for 60 s and sources re-listed
  once a minute. Navigation, edits, deletions, privacy changes and peer-data renders
  clear these caches.
- A rewrite of the ownership CTE was measured (device list **1.25 s** instead of ~45 ms)
  and rejected; no SQL or schema changed.

Snapshot harness, second navigation round, offscreen Qt (before → after):
- Calendar: 175 → 58 ms
- Summary: 354 → 307 ms
- Screen time: 321 → 274 ms
- Idle screen-time ticks: 854 → 147 ms per 15 s
- `render_all` with peer data: 1,687 → 336 ms, and it no longer runs after idle slices
- Sync revision bumps from `render_all`: 0

These figures come from a database snapshot copied to a scratch folder with networking
paused. The installed packaged app was **not** rebuilt or re-measured, and the 30-second
spacing has not been observed against a live peer.

Checks:
- New `tests/test_sync_automation_pacing.py` and three new `tests/ui/test_performance_ui.py`
  cases pass.
- Full `pytest --strict-markers tests` (excluding `test_phase7_release.py`, which could not
  import PyInstaller in the scratch environment): **1107 passed, 2 failed**. Both failures
  (`test_browser_favicons_ui`, `test_usage_categories_ui[website]`) came from the browser
  panel's direct refresh reusing cached totals. They were fixed by clearing the cache on
  foreground browser refreshes.
- Those two plus the screen-time, browser-time, multi-device and performance UI files
  re-ran: **44 passed**.
- `ruff check`, `ruff format --check`, `check_documentation_consistency.py` and
  `check_personal_hub_imports.py` pass.
- `scripts/build_personal_hub.ps1` then passed all of its gates, including the full `all`
  lane (**1119 passed**), the accelerated reliability gate and the package dependency
  verification. It built `dist/PersonalHub.exe`, `dist/PersonalHubBrowserHost.exe` and
  the unsigned candidate installer `dist/personal-hub/PersonalHub-0.1.0-Setup.exe`.
- To pass the format gate, ruff reformatted Python samples in
  `PERSONAL_HUB_IMPLEMENTATION_PLAN.md` (blank lines only). The installed copy was not
  upgraded in this session.

## Physical scheduler-repair acceptance — December 31, 2026

After the user unlocked the phone, Companion **0.13.2 (36)** was installed over version
35 with `adb install -r`, matching certificate and a consistent private backup. The
ignored `upgrade_phone_scheduler36.py` helper verifies every native/v2 journal table
row before/after replacement; all saved preference files also match byte-for-byte.
Package metadata confirms installed version 36. Step counting and previously active
travel recording were restarted through visible controls; both foreground services
remain active, and fresh approximate travel recording is observed. V2, automatic
sharing and all four existing sharing/approved receiving choices are preserved.

The failed periodic job was replaced without resetting a healthy job's timing. Its
first run completed and it was enqueued at the existing **15-minute** interval. The
read-only `monitor_phone36_background.py` helper then observed the next actual scheduled
run without a manual sync, forced job dispatch or changed interval: **RUNNING** followed
by **ENQUEUED**, period count **1 → 2**, and successful exchange at **19:06:10 UTC+08:00**.
At that exchange the phone was asleep and the companion activity was not resumed.
The user briefly unlocked during observation; this is a scheduled screen-off exchange
check, not a claim of uninterrupted long-duration doze acceptance.

The successful job published **2 incremental batches**, applied zero incoming records,
and left **zero publications queued/zero imports staged**. The phone verified **37,995**
peer-applied sequences and retains 43,733 active received records. Native travel added
**66 points** relative to the saved pre-observation status, and every original **40,687**
location payload remains exact. Native capture quarantine counts remain zero. The
observer's temporary device JAR was removed; no instrumentation/reset ran on the phone.

All six preserved legacy shards still match their original bytes, with zero retired
writers; the unavailable second PC is untouched. Windows automatic sync remains on its
saved one-minute interval without waiting channels or local queued publications. The
APK already delivered on the stable private school Drive link is the exact installed
build; the verified upload manifest remains `uploaded`.

Checks: the physical upgrade, preference/native digest comparison and unforced background
observer assertions pass. The unchanged build's **91 JVM**, **OK (72 emulator tests)**
(two optional desktop-fixture skips) and **55 focused Python tests** remain its regression
evidence. This continuation changes documentation/evidence only. Actual second-PC
upgrade, production Windows signing/isolated uninstall lifecycle, 24-hour interruption/
collection and seven-day growth trials remain pending; one scheduled exchange does
not establish those longer gates.

## Failed Android automatic-sync worker repair — December 31, 2026

The live screen-off check exposed a persisted WorkManager **FAILED** periodic job
despite the existing automatic-sharing preference remaining enabled. Foreground sync
still worked. The job's older enqueue boundary predates the physical v2 upgrade;
the failed state is consistent with an earlier worker failure, not proof of its cause.
Updating a periodic specification alone preserves this terminal state.
During **963.1 seconds** with the phone asleep, native travel increased
**40,931 → 40,987** points (56 new points), every original payload stayed exact,
and the failed job produced no new automatic success. This proves short screen-off
collection, while correctly failing background-transfer acceptance for version 35.

Companion **0.13.2 (36)** schedules KEEP followed by UPDATE on WorkManager's serialized
queue. KEEP replaces terminal work while leaving healthy/running work intact; UPDATE
then applies interval changes without resetting a healthy enqueue time. Existing
sharing/receiving, collection, protection and interval choices are unchanged. Two new
emulator regressions reproduce the persisted failure and verify replacement, and check
healthy identity/enqueue-time preservation across repeated scheduling and interval changes.
Both new regressions pass. The existing Compose test in the initial focused run was
killed by the emulator's low-memory manager; after a cold boot with 4 GiB emulator RAM,
the complete run reports **OK (72 tests)** in 113.872 seconds, including both new
regressions. Two optional legacy desktop-fixture tests were skipped. No destructive
tests ran on the phone; the disposable emulator was stopped after verification.

The official Android build passes 91 JVM tests, lint and assembly, and signature
verification matches the existing development certificate. The official build was rerun
after correcting an instrumentation test compile dependency; it passes. Targeted Python
mobile/boundary/provider-probe checks pass **55 tests in 25.17 seconds**; Ruff formatting,
lint, documentation consistency and Git whitespace checks pass.

The stable private school Drive file was replaced in place through the connected plugin.
Readback confirms the original file/name/folder, owner-only sharing, **40,145,777 bytes**
and SHA-256 `8f281a19389b8edb9c5564c48255cd0359dfdb2de5b3bc5a6cceaeae6562514b`.
The upload manifest is verified `uploaded`. After the user unlocked the phone, the
physical **35 → 36** update passed in place with a matching signer and a new consistent
private backup. Every native/v2 journal table row and every saved preference matches
before/after package replacement. No uninstall, data clear or regression instrumentation
was used. Previously active step and travel recorders were restarted through the visible
controls; counting is active and a fresh approximate travel fix was saved.

The former FAILED job was replaced by an **ENQUEUED** 15-minute job with zero attempts
and **period_count=1**, confirming its first worker run completed. All four sharing
and four receiving choices, v2 activation and the automatic-sharing preference remain
enabled; all 40,687 original location payloads remain exact. The phone was then backgrounded
and asleep for an unforced scheduled exchange check, which passes in the physical
acceptance entry above. Queue presence alone was not treated as background-transfer acceptance.


## Live PC/phone v2 upgrade — December 31, 2026

The physical phone is connected again. The dedicated no-restart provider probe passes
real matching-prefix seek/resume, divergent-prefix preservation, 64 KiB/1 MiB readback,
duplicate/rename preservation and verified scratch cleanup, with the companion process
preserved. A post-upgrade inventory confirms the existing read/write SAF grant remains.

Companion was upgraded **0.12.0 (33) → 0.13.1 (35)** in place after verifying the
existing signer and current published APK checksum. A consistent stopped-app private
backup was saved locally before replacement. Every original native row and all saved
preferences match after package replacement; only SQLite WAL/shared-memory files changed.
The original location database contained **40,687** points. Previously active step and
travel recorders were restarted through the visible app controls; fresh travel recording
was observed. No companion uninstall/data clear or destructive regression instrumentation
was used. Private backups remain under the local Hub backup directory and are not uploaded.

The user explicitly approved receiving read-only shared measurements, phone app usage,
travel and listening history on the phone. All four receive switches are enabled;
existing collection/sharing and automatic policies are preserved. FolderSync remains
15 minutes for Personal Hub only. The latest final v1 phone snapshot reached this PC
through FolderSync before reconciliation.

The PC's pre-migration SQLite backup passes integrity checking. Six exact-name legacy
shards were preserved and reconciled without forcing the old 50,000-record snapshot
ceiling. Its retained location rows increased **29,912 → 43,304**, including previously
undelivered phone history and persistent suppression. The separate v2 baseline finished
publishing in bounded slices. One channel wait cleared on retry without data repair.
A private-copy profile identified a slow SQLite plan for per-record journal lookup;
refreshing operation-index planner statistics corrected the plan on this PC without
changing native records. Publication and peer acknowledgements then advanced normally.
The phone received **43,733** active shared records, including the complete published
PC location/measurement/phone-usage prefixes. The PC independently verified **45,317**
applied sequences from the phone's acknowledgements; the phone verified **37,939**
sequences acknowledged by the PC. Fresh collection continues through the normal
independent schedules. Both devices reached zero queued publications/import staging
and no waiting channels. All **40,687**
original phone location IDs are accounted for in PC native storage, including **458**
known suppressions, with zero missing. An isolated restore/migration of the original
Windows backup preserves every original row and preference and passes integrity checks.
After v2 receiving, a bounded read-only native scan also confirms every original
phone location payload matches the pre-upgrade backup exactly. FolderSync history
confirms scheduled Personal Hub runs at 17:30, 17:45 and 18:00. The 17:45 run checked
1,107 files/transferred 529; the 18:00 run checked 1,522/transferred 118. Both deleted zero.

The completed PC checkpoint boundary contains **43,480** retained native locations,
35 tasks, 37 Activity records, 38 measurement rows and 913 phone-usage rows. A warm
exchange published/applied zero records and transferred **2,452 bytes**, with no local
queue, staging, conflicts or validation waits. A false permission callback stopped
before provider I/O and left shared file metadata unchanged. All **123** prepared
acknowledgements at that boundary were durably published. Existing PC listening sharing
remains off; enabling phone receiving does not override that PC-side consent.

The actual live recovery checkpoint was published through ten resumable bounded slices.
Read-only pinned recovery into a fresh private database replayed **97,019 operations**
in 14 slices/401.59 seconds, with shared object creation explicitly denied and zero
outgoing publications/acknowledgements. Every recovered causal head matches the live
snapshot. Active native payloads match exactly: **43,020 locations, 32 measurements and
855 phone-usage records**. All **528 persistent suppression markers** match exactly.
Deleted-only identities can recover as suppression markers without empty native rows;
this explains the smaller physical row counts and is not loss of active history.

The existing Windows candidate was installed in the user's application directory;
both installed executable hashes match the verified build. The running browser helper
was preserved. The installed UI opens correctly, shows the completed v2 status and
disabled upgrade action, and completes automatic exchanges at the preserved one-minute
interval. Both existing browser-host processes remain running. Windows signing,
isolated uninstall-lifecycle testing, the unavailable
second PC and actual timed soak gates are not established by these checks.

Local operation scripts/evidence are under ignored `.benchmark-data/live-sync-v2/`.
This migration phase used the already built/tested/delivered version 35. The subsequent
background-worker repair above produced version 36; its physical installation is separate.

Validation commands: the physical `scripts/probe_android_sync_provider.py` probe passes;
the ignored live migration/resume, original-backup restore, baseline accounting,
read-only phone status/native-digest, checkpoint publication/replay and active-data
comparison helpers pass their assertions. `python -m ruff format --check .` reports
385 files formatted; `python -m ruff check .`, documentation consistency, import
isolation and `git diff --check` pass. No Windows production source changed in this continuation;
the earlier full 1,110-test desktop and version-35 Android results remain the build
regression evidence, not a newly claimed physical destructive test run.


## Travel folder upload memory repair — December 31, 2026

Companion **0.13.1 (35)** replaces whole-archive legacy profile discovery and snapshot
construction with bounded streaming, private cache staging and the existing compatible
protection format. A 49,000-point encrypted synthetic peer archive reproduced an
`OutOfMemoryError` in the previous discovery path on the 192 MiB emulator app heap.
The repaired reader completes; full upload regression also retains all 49,000 native
observations in both protection modes. Non-ASCII plaintext envelopes escape Unicode for
the existing Windows ASCII reader instead of losing names/labels.

Publication verifies temporary and final bytes before reporting success. A provider
that discards temporary writes leaves the previous snapshot and success timestamp
unchanged. Oversized travel is refused before peer discovery, and protection/profile/
access/byte-capacity failures have separate bounded status messages. Existing 50,000
legacy record, 64/96 MiB file and 256 MiB discovery limits remain. No history is trimmed
to fit an upload and no incremental migration or Windows deployment is performed.
Private staging is removed on normal exit; interrupted files older than 24 hours are
cleaned on later legacy uploads.

Validation: `scripts/build_android_steps.ps1` passed **91 JVM tests**, lint and assembly.
The full `adb -s emulator-5554 shell am instrument -w -r` run reports **OK (70 tests)**,
including three new emulator SAF/travel-storage regressions; two optional legacy live
desktop transport fixtures were skipped for unavailable private harnesses. Fixture,
wrong-protection, tag-damage, field-order, duplicate/trailing data, Unicode, chunked
decryption and actual read/write budget checks pass. Ruff format/lint, documentation
consistency, import isolation and Git whitespace checks pass. The complete desktop
`powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane all`
regression passes **1,110 tests in 927.69 seconds**, with the existing Qt calendar
date-time deprecation warning.

APK v2 signature verification passed with the existing development certificate. The
stable private school Drive file was replaced in place through the connected plugin;
readback verified original ID/name/parent, owner-only sharing, **41,553,124 bytes** and
SHA-256 `d79239abc4a60360ad2ed20e4b335338f4e7f75a73a25500e880076ce99108bc`.
The manifest is marked uploaded with verification time. Local evidence is under ignored
`dist/evidence/travel-upload-fix/`. No physical phone is connected, so real-phone
crash-log confirmation and upgrade acceptance are pending. Install over the existing
companion, reopen, start travel recording if needed and retry the folder upload.

## Sync revamp candidate — December 31, 2026

The candidate now integrates transactional native capture, durable exact-byte outboxes,
independent applied receipts, dependency/family-aware native apply, conflict and retained
history review, resumable fixed-boundary bootstrap, sealed recovery and explicit migration.
Desktop automatic work coalesces native commits with bounded catch-up and failure backoff.
Retirement fences and checkpoint rejoin preserve private originals and old queues; choosing
a checkpoint does not automatically carry old drafts or remap legacy recurrence aliases.
Provider relay has separate immutable collector generations with explicit conflict resolution.
Known recovery copies and private journal/candidate files count toward storage limits.

Candidate Companion **0.13.0 (34)** adds matching Kotlin contracts/fixtures, durable
native journals and central outbox, SAF prefix resume/readback, supported-history receive
storage, applied acknowledgements and checkpoint rejoin. Received history is read-only
and cannot grant collection authority. Unsupported task/calendar/reflection streams remain
unacknowledged; those mobile repositories belong to the later mobile parity plan.

FolderSync delivered generated 1 MiB markers byte-for-byte in both directions. The
Personal Hub pair is scheduled every 15 minutes; Obsidian remains unscheduled. Phone
WorkManager and FolderSync are separate best-effort schedules. A manual sync runs one
bounded slice; an initial dense archive can require many cycles.

Current focused checks cover real native transactions, source revisions, opaque deletion
before baseline mapping, recovery archive reuse/repair, pinned rejoin, relay handover and
phone labels/icons through migration. Eleven final sync native/provider emulator tests
pass; the full 67-test instrumentation run subsequently completed without failures
(two optional live desktop transport fixtures were skipped). The first full repository
run found four legacy schema-rebuild failures caused by
unconditional v2 triggers. Capture trigger installation now requires explicit v2 activation;
the affected 88 tests pass. The fresh complete regression run passes **1,110 tests
in 1,209.68 seconds**, with one existing Qt calendar deprecation warning. The official
build then encountered the running browser helper's executable lock. Both binaries
and an unsigned installer were built in `dist/sync-v2-candidate/`; archive/dependency
and isolated packaged-startup checks pass, and release evidence is generated.

The user's desktop and installed phone remain on v1/Companion 0.12.0 (33). Candidate APK
build/lint/signature passes; 0.13.0 (34) was delivered to the same private school Drive
file and its name/parent/size/SHA-256/private sharing verified. Physical upgrade is pending
USB reconnection and tracked separately in the
[worklog](PERSONAL_HUB_SYNC_V2_WORKLOG.md). The two-million-point native benchmark passes:
both native counts are exact and the warm exchange transfers only **5,605 metadata bytes**.
It resumed from 693,248 received records; its 3,251.53-second/3,755,545,959-byte report
describes that resumed invocation, not a fresh whole-run measurement. A separate protected
1,200-point native run passes in 7.88 seconds with 4,653,462 actual transfer bytes and
10,022 warm metadata bytes. These are generated local-folder workloads, not cloud timing.
Native deletion exchange also passes beyond the old cap: **50,001** suppressions and
markers survive on both peers after reopen. Sealed replay recovers all of them across
100,005 operations; the next fresh checkpoint reuses archive originals with zero new
copy bytes. Full local evidence is in the worklog. Production Windows signing and
isolated installer lifecycle, actual second-PC acceptance, 24-hour interruption/collection and seven-day growth
trials remain outstanding. These are release limits rather than completed milestones.

## Original S0 offline publication experiment — December 30, 2026 (historical)

Added isolated candidate v2 contracts, protected/plaintext envelopes, bounded streaming
publication and whole-publication receive verification under `sync/v2/`. The local
immutable-object adapter and deterministic fake provider cover interrupted/partial
writes, missing/out-of-order files, immutable conflicts, actual-byte budgets, paused
access, profile/version isolation and retry without changing prior complete data.
Candidate schemas and a synthetic Unicode/delete/restore fixture are in `contracts/`.

Fifty new tests pass on Python 3.12 and 3.13, including a 50,001-operation stream;
146 focused v1/v2 sync and architecture/isolation regressions pass on Python 3.13.
The complete `-Lane all` run passed **1,033 tests** in 1,244.38 seconds, with one Qt
calendar API deprecation warning. Repository Ruff formatting/lint and documentation
consistency checks pass; the isolated Python 3.12 environment also passes `pip check`.
Synthetic local I/O experiments
at 2,000 plaintext records and 256 protected records show no history payload transfer
for a known unchanged publication and small bounded transfer for one new record.
Initial exchange includes extra validation/read-back traffic; no general speed or
cloud durability claim is made. See `PERSONAL_HUB_SYNC_V2_ADR.md` for exact measurements,
commands, limitations and remaining gates. The subsequent physical Android local-provider
probe passed with 64 KiB/1 MiB generated files, duplicate-name/rename preservation,
verified scratch cleanup and the same running companion process. The user confirmed
FolderSync handles onward delivery; cross-device propagation remains unverified. The
diagnostic helper was removed. See `PERSONAL_HUB_ANDROID_SYNC_PROVIDER_PROBE.md`.
No live user records, app sync path, companion code/APK, migration or retention behavior
changed. Durable outbox/native transactions,
Kotlin, discovery/checkpoints and cutover remain future phases; the revamp is incomplete.

## Adaptive travel, storage and recording health — December 30, 2026

Companion **0.12.0 (33)** adds default-on adaptive sampling during explicit travel recording.
Moving/checking requests retain the selected five/ten seconds; two minutes of stationary
precise GPS slows requests to 60 seconds with an armed significant-motion sensor, otherwise
30 seconds. Motion/displacement or weak GPS restores detailed requests. Network switches
cannot invent movement/stationary state. Fixed-interval recording remains selectable.
Interval-aware health avoids treating deliberate slow sampling as missing reception.

Local storage rises from 100,000 to 2,000,000 observations, with the existing 90-day expiry
and no eviction of in-retention pending history. Schema 2 adds ordered/pending indexes in
place. Recorder count/prune/free-disk checks are amortized at one minute under normal load;
full/low-space/storage failures stop explicitly and preserve retained data. The health view
shows last saved time/age, provider/accuracy, sample capacity, database/free-disk size, dropped
queue samples and last successful travel folder publication. Publication is separate from
PC receipt. The unchanged 50,000-record shared-folder limit has explicit refusal and a
near-limit warning; snapshots are never silently truncated. Travel paging is guarded against
pruning and publication rechecks sharing/deletion. Manual start/restart remains unchanged.

Validation: `scripts/build_android_steps.ps1` passed **84 JVM tests**, lint and APK assembly.
**Seven final emulator tests** passed across TravelStorage, Travel UI, LocationService,
LocationQueue and PhoneFolderIdentity. These exercise schema 1→2 payload/acknowledgment
preservation, recording above the former cap, expiry/full/low-disk behavior, amortized
maintenance, live settings, actual mock-provider recording/pause, health UI, deletion and
source identity. The initial run's optional legacy LAN transport case was skipped because
its receiver harness was not supplied; it is outside this shared-folder update. The final
targeted run had no skips. The travel screenshot was visually reviewed. Desktop location,
boundary, sync-capacity and mobile/Travel UI checks passed **83 tests**. Ruff format/lint,
documentation consistency, whitespace and APK v2 signature verification passed.

The private school Drive stable file was replaced in place through the connected plugin.
Readback verified original ID/name/folder, owner-only sharing, **40,260,621 bytes** and SHA-256
`aeb423937b2a15c5e1140f6fd6fa86521c8fe33df92d7fa0545b560171265b7b`.
The local publication manifest is marked uploaded with verification time. Install
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk)
over the existing companion, open Travel and start recording. No Windows rebuild is required.
Overnight reception, significant-motion behavior, route accuracy and battery savings still
require a real-phone trial; no 24/7 uptime guarantee is claimed.

## Shared-history sync capacity — December 30, 2026

The former 16 MiB snapshot limit rejected a valid combined phone/PC history (43,505
records, 528 deletion markers, approximately 22.8 MiB), blocking phone icon receipt.
Windows and Companion **0.11.6 (32)** now validate up to 64 MiB plaintext and 96 MiB per
file. The existing record/deletion counts, per-record bounds, validation, protection,
sharing authority and deletion/rebase semantics remain. Android profile discovery counts
actual reads against a 256 MiB aggregate budget. Provider relay keeps its separate 16 MiB
plaintext/20 MiB file limits. Participating PCs and the companion must update together
before exchanging larger files; no schema, credential or folder migration is needed.

The live exchange also exposed repeated deletion markers clearing an entire phone icon
cache on every export. Already-applied deletion markers now leave other retained app
metadata intact. Merge keeps validated app labels/icons independently of the daily row
that originally carried them and decorates one surviving row per source/app. Deleted
usage never returns; metadata disappears when no shared usage for that app survives.

Final transport/icon/capacity checks passed **46 tests**; device sync, relay and real Qt
controls/icons passed another **65 tests**. These cover encrypted and explicit-plain merges
above the old limits, repeat receipt, bounded pre-parse rejection, over-capacity failure
before application/publication, safe capacity-specific errors and metadata surviving a
deleted day/repeated exports without restoring deleted usage. Isolation checks also passed.
Android unit tests (**74**), lint and APK assembly passed, including large round trips in
both protection modes and rejection above the new plaintext bound. Ruff format/lint,
documentation consistency and whitespace checks passed. A read-only local backup was
verified before the live exchange.

The stable private school-account APK was replaced in place. Readback verified its original
ID, name, parent and owner-only sharing, **39,136,106 bytes**, SHA-256
`ff55259a73b312f33411a8cfb34b88332b7a26778ac413f6dd83490b2e658a8f`.
The local upload manifest records verified delivery.

Live verification rebuilt/replaced `dist/PersonalHub.exe`, checked archive/Analysis
isolation and matched all five changed compiled modules to source. Hub was closed and
reopened through computer use; its original close-to-tray preference was restored. The
history exchange now imports approximately **43,600 records** and publishes the larger
snapshot. **71 phone icons and 71 labels** remained cached across successive exchanges;
the native Screen time view visibly showed Balatro and Samsung Browser with supplied
names/icons. Historical apps without supplied metadata retain placeholders. Local evidence
is under ignored `dist/sync-capacity/`, and a verified pre-exchange backup remains in the
Hub backups directory. No history was trimmed to reach the new bounds.

A separate, pre-existing provider-relay warning remains: the shared folder contains more
than one legacy provider collector. Shared history and icons have transferred, but choosing
which PC owns provider publishing was not changed by this capacity repair.

## Sensor step daily replay — December 28, 2026

Companion **0.11.5 (31)** saves observed phone-sensor differences as replay intervals,
coalescing adjacent endpoints in each UTC minute while preserving actual first/last event
times. Delayed or recovered same-day batches retain their full interval. Replay adds counts
only at interval ends, using the existing bounded metrics v2/shared-folder path. Source
identities, private sharing, total/revision/deduplication rules and legacy history remain.
No new Windows build, protocol, permission or collection service is required.

Android schema 3 adds nullable observation/timezone fields to the durable counter checkpoint
and migrates both version 1 and version 2 databases without replacing saved readings.
Each callback transaction retains the daily total, bounded intervals and checkpoint together.
Baseline/reset/reboot/pause behavior is preserved; old timing, midnight crossings, timezone
changes (including away/back without a callback), clock jumps, overlaps and interval-budget
overflow stay untimed in the daily total. Existing replay coverage exposes a partial day.

The shared sensor fixture produces matching Android wire output and desktop stepwise replay,
including a long batch, legacy untimed remainder and duplicate ingestion. Focused desktop
replay/metrics tests passed **52**; Android JVM tests passed **72**, including 23/25-hour
days and the 1,500-interval cap. Build-script lint/assembly and APK v2 signature verification
passed. All **17 emulator tests** across PhoneSteps, AppTimezone, Steps UI and AutoSync
passed on the disposable 4 GiB emulator, including both database migration paths and
reopening an acknowledged timed queue. The initial 2 GiB emulator exhausted memory
during UI startup; the complete rerun passed after increasing its RAM. The complete
offline desktop suite passed **976 tests in 1,058.85 seconds**, with the existing Qt
date-time deprecation warning. Ruff format/lint, documentation consistency and Git
whitespace checks passed. Local delivery evidence is recorded in the ignored
`dist/evidence/sensor-replay-validation.json` and Android upload manifest.

The stable school Drive APK was replaced in place; metadata readback verified its original
file ID/name/folder, owner-only permissions, **40,173,013 bytes** and SHA-256
`0e4e944fc72a6260d902b68c32c5626885c7502f43daada0d670cecbfb10ffcb`.
The upload manifest is marked uploaded with verification time. Install over the existing
companion, resume counting if paused, upload the approved shared folder and sync Windows.
Historical daily-only steps cannot be retimed. Actual phone walk/screen-off delivery,
pedometer accuracy and battery behavior remain manual checks.

## Weak-signal travel coverage — December 28, 2026

Companion **0.11.4 (30)** fixes the collection regression that discarded GPS observations
worse than 50 metres and waited indefinitely indoors. Valid fresh GPS observations now
retain their uncertainty at the selected five/ten-second cadence. Automatic network
fallback is enabled by default (user-selected for this update), covers network-only
startup/GPS loss, and can cover weak GPS with a better estimate. Observed precise GPS wins
for 30 seconds; delayed/unsaved GPS callbacks keep their priority correctly, and precise
recovery is saved immediately. Current opt-out, ordering/freshness/schema bounds, visible
foreground recording, local storage, consent and sharing boundaries remain enforced.
Approximate-only Android permission can use the network provider. No new SDK, permission,
server, wire format or database migration is introduced.

Desktop review/replay/GIF exports show uncertain observations as separate gray points.
Only precise GPS forms route lines or connected distance; approximate points never create
GPS/network spokes or road estimates. Replay expires precise-position priority correctly,
retains source/accuracy, displays the current approximate marker's uncertainty circle,
and exports approximate-only days instead of rejecting them. Existing privacy/cancellation
and original observations are preserved. Missing fixes discarded by old versions cannot
be reconstructed.

Android **66 JVM tests**, lint, assembly and v2 signature verification passed. Regression
cases include weak fixes at each interval, stationary recording, network-only startup,
GPS loss/recovery, stale callbacks, fallback opt-out and preserved wire interoperability.
The offline MapLibre renderer accepted the new uncertainty layer without map requests.
There was no connected physical phone; real indoor/outdoor and screen-off reception remain
manual checks.

The complete offline Python suite passed **975 tests in 1,012.89 seconds**, with the
existing Qt date-time deprecation warning. Format, lint, documentation consistency,
import isolation and Git whitespace checks passed. The Windows executable was rebuilt;
archive/Analysis package boundaries and packaged `--help` startup passed. The live Hub
session was left running. Local evidence is in
`dist/evidence/coverage-delivery-validation.json`, with a synthetic offline uncertainty
render at `dist/evidence/coverage-uncertainty-offline.png` (untracked).

The stable school-account APK was replaced through the connected Drive plugin and read
back at **39,136,106 bytes**, SHA-256
`ecae8e0114c0a31eb10b53c86e0750b5f4769d2d65247a7e7ffa95c1a9ee2c5d`.
The same file ID/name/folder and owner-only sharing were verified; the upload manifest is
marked uploaded. Install over the existing companion and start travel recording. Restart
Windows Hub for the revised review/export display. The live Hub session/data were not
restarted or migrated during this work.


## Android app labels and website icon repair — December 28, 2026

Companion **0.11.3 (29)** shares Android-resolved display labels alongside the existing
used-app icons, once per package in a bounded approved usage snapshot. Package IDs and
daily usage revisions remain unchanged. Windows uses source-specific labels in Apps,
exact History and Timeline; name search works and user aliases take precedence. Labels
are validated plain text in a bounded derived cache, cleared with source/history deletion
and restore. No installed-app enumeration, new permission or icon network service is added.
Update participating Windows PCs before syncing the new companion metadata.

The registered browser helper was still the November 22 build, preceding favicon support.
Rebuilding and replacing `dist/PersonalHubBrowserHost.exe` restored the existing icon
request/lease exchange without changing browser permissions or the extension. A real Brave
visit produced a validated 4,096-byte Google favicon in the live Hub cache. Existing
website rows acquire icons when those sites are next recorded with the updated helper.

Focused core/Qt tests passed **47**, broader sync/isolation/usage checks passed **75**,
and extension tests passed **22**. Android JVM tests (**65**), lint and APK assembly passed.
Emulator execution was unavailable because WHPX terminated with unexpected VP exit code 4;
physical-phone installation and the next folder exchange remain manual acceptance steps.
The private school-account APK was replaced in place and read back with its original name,
folder, owner-only sharing, size **39,136,106 bytes**, and SHA-256
`520ffc28cc69e71ca9a68f5dfa39462a29b5167b380b5d58776038ea734a510f`.
The local upload manifest records verified delivery.

The same-day **0.11.4 (30)** companion build retains these changes and supersedes that
APK at the stable link. Its readback also preserves the name, folder and owner-only
sharing at **39,136,106 bytes**, SHA-256
`ecae8e0114c0a31eb10b53c86e0750b5f4769d2d65247a7e7ffa95c1a9ee2c5d`.
Android instrumentation sources compile; device execution remains blocked as above.
The Windows app and native helper were rebuilt and replaced in `dist/`. Package archive
and Analysis isolation checks passed, the changed compiled modules match their source,
and packaged `--help` exited with code 0. The running source app uses the repaired helper.

## Daily overview readability — December 27, 2026

Day Replay replaces repeated metadata paragraphs with compact cursor-total cards and
Now, App breakdown, Day totals and Sources tabs. Ranked day-total rows show readable
durations; selected details retain exact values, source/device IDs, reporting timezones,
coverage and timing caveats. Chronological records are initially collapsed and retain
paging, exact detail and source activation. Unknown timing remains unavailable, separate
from observed zero. No collector, projection, migration, sharing, network or GIF format
changed. Android and the browser extension are unchanged.

The related replay, GIF, logging, accessibility and workspace checks passed **54 tests in
78.39 seconds**. The populated 30-app case checks row selection across cursor updates,
original-source details, 175% high-contrast compact layout, presentation-only navigation
and privacy clearing of table data, selected details, counts and card tooltips. A final
settled-layout/screenshot check passed separately. Synthetic previews and the regression
log are under ignored `.benchmark-data/daily-overview-layout/`. Ruff format/lint and
documentation consistency passed. The updated Windows candidate rebuilt in
`dist/ui-refactor/`; archive/Analysis boundaries passed, both changed UI modules matched
their compiled source inside the executable, and packaged `--help` exited with code 0.
The candidate remains unsigned. Quit and reopen the source app or launch that candidate
to load the updated interface; no live app or user data was restarted or modified.

## Native workspace refactor — December 27, 2026

The reviewed drafts are implemented across the native desktop shell and its sixteen
destinations, Android companion and browser popup. Desktop adds Tracking/Logging buttons,
global pause/masking, separate News with an offline plain-text summary reader, responsive
list/detail panels, eight Settings sections and shortcuts into the existing Devices, Sync
and Travel controls. Import review validates bounded rows and requires another review after
input changes. Existing controllers, source ownership, dashboard geometry, saved routes,
provider scopes, retention, deletion and network/privacy authority remain in place.

Companion 0.11.1 (27) adds Today, Screen time, Listening, Travel and Settings navigation
with matching light/dark palettes. Extension 0.1.11 changes popup layout and styling with
identical permissions and protocol. Current shared-folder-only delivery is preserved;
retired paired review and LAN/cloud setup are not restored. The companion replaced the
configured stable private school Drive file; metadata and checksum were verified and the
local upload manifest is marked uploaded.

Validation: the final complete Hub lane passed **960 tests in 808.76 seconds**, following
18 focused checks for the corrected Screen time layout and workspace/import/privacy
behavior. Extension Node tests passed 22; Android passed 62 JVM tests, lint/build and nine
emulator UI tests. Ruff, documentation, import boundary, accelerated seven-day reliability,
archive/Analysis checks and the packaged help smoke test passed. Windows binaries are in
`dist/ui-refactor/`, with the original running helpers preserved. They are unsigned;
Inno Setup is unavailable, so no updated installer was compiled. Physical-device,
provider-account and manual screen-reader acceptance remain separate checks.

Scope, native screenshot evidence, validation and packaging details are recorded in
[UI refactor](PERSONAL_HUB_UI_REFACTOR.md). Existing uncommitted feature work was preserved.

## Day timeline, device activity and statistics GIF — December 27, 2026

Daily overview now has a visual full-day axis with separate device/source lanes and a
shared cursor for click/drag, keyboard, slider and playback. Hover exposes exact times
and offsets. Current app/site/media observations, separate cumulative app/site/phone time,
step-bucket counters and ranked per-item usage follow the cursor. Local device aliases
remain distinct; media playback is labeled as observation rather than proven interaction.
Current phone exact intervals now participate across source/display day boundaries while
daily values and untimed remainders retain their source reporting date/timezone.

The independently bounded lane projection covers 10,000 provider records plus 1,000
Activity/calendar facts without depending on the 200-row detail page. Fair source budgets,
explicit partial labels and export refusal preserve dense-day coverage. Native counters
still query full source histories. Tombstoned usage is excluded before ownership fallback,
preserving deleted shared records even while their native row remains temporarily present.

The selected-source GIF includes the complete local-day axis, source counters, devices,
media metadata, usage breakdown, day-level totals and optional GPS in 1280×980 frames.
It also works without GPS; the standalone travel-only CLI retains 800×520 output.
Short sessions and bucket completions receive frames within the finite animation budget.
Display overflow is labeled. Built-in interval totals use a frozen export snapshot;
private-data confirmation, cancellation and atomic publication remain enforced. Android,
schema, collector authority, sharing and network behavior are unchanged.

Synthetic decoded GIF and native UI previews are local ignored evidence under
`dist/evidence/day-replay-preview/`; they contain no real user history.

Validation: `powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane all`
passed **948 tests in 704.94 seconds**, with the existing Qt date-time deprecation warning.
The final focused replay/GIF/native replay UI run passed **29 tests in 26.36 seconds**.
`python -m ruff format --check .`, `python -m ruff check .`,
`python scripts/check_documentation_consistency.py`, the standalone import-boundary probe,
entry-point help and `git diff --check` passed. Regression coverage includes independent
detail paging, exact phone clipping, separate peer attribution/duplicate aliases, tombstone
exclusion, complete source counters under truncation, decoded stats-only GIF contents,
short-session frames, bucket-end counters, chart scrubbing, source filters and privacy.

`python -m PyInstaller --noconfirm packaging/personal-hub.spec` rebuilt
`dist/PersonalHub.exe`. Archive/Analysis verification passed with no forbidden dependencies;
the new phone replay, native timeline, GIF encoder and final alias handling were checked
inside the archive. Hidden packaged `--help` exited with code 0. Evidence is in
`dist/evidence/day-replay-package.json` and `dist/evidence/day-replay-imports.json`.
No installer/signing release or live application restart is claimed. Restart Hub to load
the updated source or use the rebuilt executable. Physical recording completeness and
manual screen-reader/high-contrast review remain device/user acceptance checks.

## GPS cadence and day travel replay — December 26, 2026

Companion **0.10.4 (25)** uses precise satellite GPS only, retaining stationary fixes
at the selected five/ten-second interval. Half-second callback tolerance prevents
near-five-second observations from falling into a ten-second cadence. Frequency changes
reconfigure the running GPS listener; a 30-second lack of saved precise fixes appears as
a signal gap. Precise permission is required. Network fallback and ten-minute stationary
suppression are removed. Android reception/scheduling can still cause genuine gaps.

Windows Smoothed GPS, road candidates and Day Replay select precise, non-mocked GPS
observations without rewriting stored/shared history. Replay's marker uses the same
selection, labels stale observations, keeps a fixed offline viewport, and offers First
GPS fix navigation and a replay-only timezone selector. Bounded offline daily GIF export
runs in a cancellable worker, requires a private-data confirmation, preserves session/time
gaps and refuses truncated days. Pillow is now a declared desktop dependency, packaged
with its GIF encoder instead of being excluded as an unused dependency. A read-only CLI
exporter supports the same projection without initializing or migrating the live database.

Validation: the complete offline Python lane passed **942 tests in 624.26 seconds**, with
the existing Qt date-time deprecation warning. The additional replay/GIF/privacy UI run
passed **6 tests**; the release regression run passed **10 tests** after updating its old
Pillow exclusion. Ruff format/lint, documentation consistency, import isolation and Git
whitespace checks passed. Android **62 JVM tests**, lint, APK assembly and APK Signature
Scheme v2 verification passed. No phone/emulator was attached for physical acceptance.

The Windows executable was rebuilt with the declared desktop dependencies. Its archive
and Analysis TOC passed the package boundary check; GIF encoder, replay exporter and
Windows media modules are present. Packaged `--help` exited successfully. This produces
`dist/PersonalHub.exe`; no installer/signing release or live Hub restart is claimed.

The stable school-account APK was replaced through the connected Drive plugin and verified
at **40,078,169 bytes**, SHA-256
`00b83a2b47595b4bccbddedcb0f3357f238a0b87d7d7317383851bdd8a0508fe`.
The existing file ID, name, folder and owner-only sharing remain; the local upload manifest
is marked uploaded. The authorized private Taipei example was exported through production
code as a **160-frame, 21.26-second GIF** using **758 precise GPS observations** from
December 26 in Asia/Taipei. Its source database was opened read-only; private samples and
the GIF stay in ignored local artifacts, not repository fixtures or public Drive sharing.
Evidence: `dist/evidence/location-tracker-validation.json` and
`dist/evidence/taipei-travel-2026-12-26.gif` (local, untracked).

Install the updated APK over the existing companion, then start travel recording.
Restart the source-based Windows Hub to load replay changes. The existing provider-peer
handover acceptance notes below still apply. Physical-phone screen-off cadence, satellite
reception and battery use remain manual acceptance; an old missing path cannot be recovered.

## Provider collector handover — December 26, 2026

Provider publications now use one atomically replaced `provider.relay` file. Selecting
collector queues an explicit takeover for the next permitted sync; a former collector
follows the new owner as a consumer when it next syncs. Demotion retires only a file
owned by this PC. Local role selection does not probe the folder, survives offline
restart, clears stale transfer/calendar cache metadata and waits for an active sync
before allowing another role change. Legacy per-device publications are validated
before migration and retained as one `.retired` copy per device. Interrupted publication
keeps the previous snapshot; interrupted cleanup leaves the new stable slot readable.

Regression coverage includes both protection modes, repeated/reversed handovers,
offline restart, legacy migration, preserved tasks/history, foreign-profile/invalid/
wrong-protection/oversized files, symlink refusal, pause and folder changes, racing
publications, interrupted write/cleanup retries and native role-control refresh.
Final focused switching/UI run: **32 passed**. The complete offline Python suite
passed **936 tests** in **597.16 seconds**, with the existing Qt date-time
deprecation warning. Ruff format/lint, documentation consistency, import isolation,
entry-point help and Git whitespace checks passed. The full-suite JUnit report is
generated locally at `dist/provider-relay-full-suite.xml` and remains untracked.

Update and restart all Windows peers before using the new handover: older versions
cannot read the stable filename or follow its owner. The running source-based desktop
was left in place to avoid migrating its live folder ahead of those peers. No desktop
installer was rebuilt; Android is unchanged. Actual two-PC Drive propagation and
simultaneous cloud edits remain manual acceptance checks. See
[Changing the provider collector](PERSONAL_HUB_DEVICE_SYNC.md).

## Mixed GPS/network travel correction — December 24, 2026

Read-only examination of retained travel found repeated GPS/network/GPS alternation
with network estimates claiming precise accuracy. The previous greater-than-50-metre
coarse-fix check admitted these offsets, and coordinate-only smoothing could confuse
the alternating satellite fixes with spikes. No private samples were copied into tests,
logs or repository fixtures, and the live database was opened read-only for diagnosis.

Companion **0.10.3 (24)** suppresses competing network estimates for two minutes after
each precise GPS observation, including stationary observations that do not create saved
movement. It retains approximate/network-only fallback and promptly recovers satellite
positioning. Windows Smoothed GPS, Day Replay and road-matching candidates prefer precise
GPS within connected sections, preserve all original barriers and recheck gaps after
selection. The summary's approximate GPS-preferred connected distance excludes network
detours. Recorded GPS, exact sample details, stored history and full-history exports/sync
retain original observations. See [Location history](PERSONAL_HUB_LOCATION_HISTORY.md).

Focused validation: **47 Python location/quality/road tests**, **9 native Travel/road/replay
UI tests**, **3 Node map tests**, and **63 Android JVM tests** passed. Android lint,
assembly and APK v2 signature verification passed. Ruff format/lint, documentation
consistency, entry-point help and Git whitespace checks passed. The complete
`powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane all`
run passed **908 tests** in **1,236.06 seconds**, with the existing Qt date-time
deprecation warning and no failures.

The stable APK was replaced through the verified school Drive account and read back
with its original file ID, name, folder, size and private owner-only permissions.
Size **39,086,954 bytes**; SHA-256
`a5e7be08abd6c05017310cef91e5e14aa51e902b29bab0a72dd6a00ea2f3458e`.
The remote checksum matches the built artifact, and `dist/android/drive-upload.json`
is marked uploaded with verification time. Existing download:
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk).

Install over the existing phone app and resume travel recording. Fully quit and restart
the source-based Windows Hub for the historical display correction. The running desktop
was not forcibly restarted; no Windows installer was rebuilt. Physical Galaxy GPS,
screen-off collection and battery behavior remain manual acceptance checks.

## Storage optimization — December 24, 2026

Schema 25 rebuilds history-sync metadata as `WITHOUT ROWID` in an explicit SQLite
transaction, retaining every ownership, timestamp, restoration and deletion field.
New default backups use verified gzip with durable writes; raw SQLite and older
backups remain restorable. Bounded decompression checks archive integrity before the
existing atomic restore/migration path. Settings adds an explicit worker-based
**Optimize local storage** action that archives unchanged verified backups and
compacts SQLite without deleting history. A headless operation uses the normal
instance lock. Paused-refresh audits are skipped/sampled; automatic sync successes
are sampled hourly while manual actions, failures, peer changes and conflicts retain
their audit behavior. See [Storage maintenance](PERSONAL_HUB_STORAGE.md).

Validation: the full `python -m pytest tests -q` run completed with **897 passed,
one failed** in **963.08 seconds**, plus the existing Qt date-time deprecation
warning. Its sole failure was a test still asserting schema 24 after migration;
that assertion is updated to schema 25. The final storage, controller, migration
and native UI rerun passed **45 tests**, including that correction and all final
changes. All **901 distinct current Python cases** are covered across the full run
and focused reruns; a second uninterrupted full run is not claimed. Browser-extension
Node tests passed **22 cases**. Ruff format/lint, documentation consistency,
entry-point help and Git whitespace checks passed. The deterministic seven-day
retention/growth scenario passed through six restarts.

A consistent local database copy preserved all 48,938 rows across 38 data tables
through migration, optimization and compressed restore. App/browser interval models
compared equal, SQLite integrity and foreign-key checks passed, and both copied
historical backups recovered byte-for-byte. Database plus historical backup sizes
fell from 53.5 MiB to 27.3 MiB on that copy. Temporary copies were removed.

The running desktop process, live database and existing backups were left in place.
Fully quit Hub from its tray and reopen to load the update, then use **Settings →
Optimize local storage** to archive existing backups and return unused pages to the
filesystem. Android is unchanged by this work; no new executable/installer or live
provider/physical-device acceptance is claimed.

## Website and phone app icons — December 22, 2026

Extension 0.1.10 looks up the actual active page in Chromium's local favicon cache
without sending full URLs to Hub. Approved usage snapshots now carry cached website
pixels and Companion 0.10.2 (23) app pixels once per item. Android daily review and
exact timeline entries show local app icons. Windows Apps, exact History and Timeline
show source-specific phone icons and website favicons, refreshing after cache changes
and retaining initials when unavailable. Fixed pixels, bounded disk/memory caches,
history/source deletion, replay suppression, restore and privacy clearing are covered
by offline regressions. Native usage payloads and revisions remain unchanged.

The complete `python -m pytest -q` run passed **869 tests** in **1,196.55 seconds**,
with one existing Qt date-time deprecation warning. Final receipt/deletion
serialization and rendered-pixel refinements are covered by the focused reruns below.

Focused validation: 66 core/history/sync cases, five native Qt icon cases and all
22 browser-extension Node cases passed. The Qt cases check rendered pixels in
website/phone rows, source switching, exact History, Timeline, cache refresh,
mask/lock and restore. A concurrent receipt/deletion regression proves that a late
icon write cannot leave pixels after its usage history is erased. Ruff format/lint,
documentation consistency, import isolation and whitespace checks passed.

`scripts/build_android_steps.ps1` passed 60 JVM tests, Android lint and debug APK
assembly. Two Android icon instrumentation cases and four screen-time UI/transfer
cases passed on the emulator. Initial attach/deletion attempts encountered a
memory-starved emulator; the screen-time cases passed after a clean boot with
available memory, without relaxing their assertions. Physical-phone icon availability
and browser permission/update behavior remain manual acceptance checks.

Companion 0.10.2 (23) replaced the configured stable private APK through the verified
school Drive connector. Readback confirmed its file ID, name, parent, private sharing,
39,086,954-byte size and SHA-256
`c5667d37601e1aebf039239b7a2a876d7be72232940910d698c4677cb29b3be8`.
The local upload manifest is marked uploaded with its verification time. No new
desktop executable or physical-device acceptance is claimed.

## Companion app reporting timezone - December 21, 2026

Companion 0.10.1 (22) moves timezone changes into Settings and applies the choice to both step sources, screen time, new location records, listening review and local dates/timestamps. Screen-time collection checkpoints before switching. Existing source identities, sensor checkpoints and historical records are preserved. Health Connect queries start at the change and retain a baseline when returning to an existing reporting day, using the existing stable daily record identity. Downloaded desktop snapshots retain their supplied timezone. Gradle connected instrumentation tasks refuse physical devices because the regression tests reset app data. Validation passed for 18 targeted emulator cases, the Android unit tests, lint and APK build. The physical-device guard was exercised and rejected the test task before deployment. The stable private Drive APK was replaced in place and its size and SHA-256 verified.


## Phone screen-time timeline - December 21, 2026

Companion 0.10.0 (21) records bounded foreground app intervals transactionally with
existing daily totals and checkpoints. Android review shows a chronological timeline
and exact times; approved shared-folder usage sync carries those timestamps into
Windows Timeline and exact History with original phone ownership. Daily totals are
never counted again, and legacy time without timestamps remains unpositioned. The
combined database migration also preserves the concurrent phone-timezone change.

Validation: 42 focused core/sync tests, 17 relevant desktop UI tests and 9 architecture
tests passed. Repository Ruff lint/format, documentation consistency and whitespace
checks passed. `scripts/build_android_steps.ps1` passed JVM tests, Android lint and APK
assembly (59 JVM cases). Emulator verification covered 12 distinct Android cases across
isolated runs: migration/persistence, recording consent/gaps, timeline display/deletion,
delivery-state clearing, timezone changes and legacy day navigation/deletion. The older
UI test's duplicate day-button selectors and invalid dialog scroll were corrected.
The stable private Drive APK was replaced in place and verified by metadata,
size and SHA-256; the local upload manifest is marked uploaded. Physical-phone event
accuracy and manufacturer background restrictions remain manual acceptance checks.


## Device management — December 19, 2026

**Settings → Manage devices** lists this PC, saved peer snapshots and received metric
sources. Local bounded names persist without changing original IDs or propagating to
other PCs, and appear in snapshot, metric/travel and screen-time device selectors.
Peer snapshot imports can be disabled/removed and re-enabled without deleting their
files or existing history. Relayed copies and provider-relay settings remain separate.
Metric sources can be selected for summaries or removed through the existing preview,
revocation and replay-protected measurement/location/phone-usage deletion path. This PC
cannot be removed. Masking/lock clears names, selections and details and closes removal
confirmation. Device changes defer while automatic/manual folder sync runs.

Focused validation: the device-management, device-sync, metrics and multi-device
screen-time UI/core batch passed **13 tests**; the final two management UI cases passed
after layout and overlapping peer/source-ID coverage. Existing device-sync core/UI
coverage passed **28 tests**. Native management rendering was inspected with Segoe UI
loaded in the offscreen environment; an inherited QWidget method name collision found
during rendering was corrected and covered with a render check. Ruff format/lint,
documentation consistency, desktop imports and whitespace checks passed. Android is
unchanged; no installer or physical-device acceptance is claimed.

Full regression: `python -m pytest -q` passed **849 tests** in **811.35 seconds**
with one existing Qt date-time deprecation warning. The focused rerun covers final
management rendering, privacy interruption, and overlapping peer/source identities.


## Multi-device app and website review — December 17, 2026

Screen time now defaults to All devices across Apps, Websites, exact History and
Timeline, with one shared original-device selector. Item/category totals, literal
search and seven-day trends follow the selected scope. An expandable Usage by device
table compares complete source contributions and reporting timezones. Choices remain
stable on empty dates; history tables identify original devices and page fairly with
the existing per-kind cap. Concurrent device use remains additive, while app and
website time remain separate.

Received phone app totals retain their source dates/timezones, with daily-only labels
and no fabricated exact intervals. Deleted/suppressed history is excluded, and legacy
PC records retain local ownership. Masking/lock clears source labels, contributions,
hidden history and selection keys. Settings and the existing Devices view retain their
own controls. There is no new collection, network, sharing, schema or Android change.

Validation: `powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane all`
passed **845 tests** in 1,137.45 seconds, with one existing Qt date-time deprecation
warning. Eight new core cases passed. The final 16-case native Qt device/workspace/
timeline group is covered by the passing batch and focused layout rerun. These cover
scope switching, totals/trends, exact-history ownership, phone precision, privacy/lock,
empty dates and 175% narrow layouts. Synthetic native renders were inspected with
Segoe UI loaded explicitly in the offscreen environment. Repository Ruff format/lint,
documentation consistency, pre-desktop import isolation and whitespace checks passed.
The full regression run preceded the last layout refinements; the final focused
batch and layout rerun cover those refinements. No installer or physical-device
acceptance is claimed.

## Multi-device Screen time timeline — December 17, 2026

Timeline now reviews available PC interval history across original devices. Separate
devices gives each PC Apps/Websites lanes; Overlap devices overlays colored source
bands on shared lanes with distinct visible edges. Both preserve simultaneous use,
with device selection, source legend, exact interval table and source-attributed
hover. Layout switches operate on the same projection without querying storage.

The read-only query reuses indexed ownership metadata, excludes suppressed/deleted
intervals before ranking, preserves the legacy local fallback and clips every source
to one configured local day. Fair rank-first paging starts at 200 per device/kind;
each kind has a global 10,000-record cap and explicit partial feedback. Selected
interval identities survive refresh. Device colors/labels adapt to theme and text
scaling; masking/lock clears source choices, labels, hover and cached selection keys.

Phone daily totals retain source-day/timezone metadata in a labeled, unpositioned
summary. No fabricated phone intervals, new collection, permissions, schema, network
requests, sync settings or Android update are introduced. An Android APK upload is
therefore not part of this desktop-only change.

Validation: new multi-device core/UI batch **12 passed**. Broader timeline, hover,
ownership, Screen time, device-sync, performance and window batch **55 passed**.
Native Qt synthetic-data inspection verified four separate lanes versus two overlap
lanes, device names, concurrent bands and zero horizontal/vertical scrolling at a
1250 × 999 content size. The final core, timeline, hover and window batch passed
**32 tests**. The final cap/paging core rerun passed **8 tests**; these counts overlap.
Repository Ruff formatting/lint, documentation consistency, pre-desktop import
isolation and whitespace checks passed. No installer or full-suite rerun is claimed
for this change.

## Minimum listening duration — December 16, 2026

Windows and Companion 0.9.1 (20) keep new plays in memory until 60 seconds of
continuous observed playback, then save the first minute and subsequent observations.
Skips, pauses, rewinds, gaps, clock discontinuities and collector resets discard pending
qualification. Qualified long plays retain qualification across ten-minute storage chunks.
Existing records, sync validation and separate collection/sharing permissions remain intact.
Both listening-history screens explain the threshold.

Validation: playback/core and Qt tests **23 passed**; Android JVM tests **56 passed**,
including six playback tests. Android lint and debug APK assembly passed using
`scripts/build_android_steps.ps1`. Repository Ruff format/lint, import isolation,
documentation consistency and whitespace checks passed. Real-player timing and physical
phone acceptance remain manual; no new desktop executable is claimed.

Companion APK replaced the configured stable private Drive file through the School
connector. Readback verified its name, parent, 38,988,614-byte size, private sharing and
SHA-256 `38879612a138a5e7937b2976f3f3f148d7ae966a1cba3d61189a612f8ab32a64`.
The local upload manifest is marked uploaded with its verification time.

## Browser-cached website favicons — December 16, 2026

Extension 0.1.9 reads Chromium's local favicon endpoint only after a matching Hub
request for an eligible active hostname. Server fallback is disabled. Icons load
independently of the timing heartbeat; bounded responses become exactly 32 × 32
RGBA pixels before native transfer. The helper accepts at most 8,192-byte frames
and validates base64/pixel size, hostname and lease identity without image decoders.
Hub persists at most 512 hashed-hostname icons (2 MiB) outside its database, backups,
exports and sync. Seven-day refresh happens on later visits; existing cache remains
usable offline. Website totals and exact history update from the cache with initials
as fallback. Capture honors exclusions, private tabs, focus, idle, consent, masking,
lock, expiry and generation rotation. Masking/lock clear visible/memory icons;
confirmed site-history deletion and active database restore clear disk icons.

Validation:

- Favicon/core browser Python tests: **25 passed**. Extension Node tests: **21 passed**,
  including browser-generic icon filtering after checking Chromium's actual fallback.
- Favicon/browser/screen-time/workspace Qt batch: **20 passed**.
- Complete regression run: **810 passed, 2 failed** in 862.73 seconds. Both failures
  were existing timeline-hover test coordinate assumptions: inherited application
  styling changed the font metrics after the standalone canvas was measured. The
  fixture now polishes/measures the shown canvas to ensure the intended 1,000-pixel
  plot. The affected hover, adjacent road-matching, favicon and workspace batch then
  passed **21 tests**. These batches overlap; no second complete-suite run is claimed.
- Repository Ruff format/lint, documentation consistency, pre-desktop import
  isolation, whitespace and accelerated seven-day bounded-growth checks passed.
- `build_personal_hub.ps1` stopped at the two regression failures. Subsequent direct
  helper build at the usual path encountered Windows' lock on the running helper.
  Both executables were then built successfully into `dist/favicon-update`, keeping
  the active recording session intact. No installer or signed release is claimed.
  Desktop archive/analysis isolation and packaged `--help` passed. Embedded manifest
  and worker bytes match extension 0.1.9. The helper archive contains favicon
  validation, excludes Assistant/Qt and rejects an unauthorized origin in a smoke test.

To activate this local candidate, close the existing Hub, launch the new
`dist/favicon-update/PersonalHub.exe`, and use **Set up browser extension** to
re-export into the existing extension folder and register the new adjacent helper.
Reload the extension in the browser, accepting its favicon permission if prompted.
Icons populate on later visits. Live Chrome/Edge/Brave permission upgrades and cache
behavior remain manual acceptance. No Android change or APK delivery is involved.

## Screen time timeline hover — December 16, 2026

Pointer inspection now shows the exact local date/time (seconds and UTC offset) and
the recorded app and website active at that instant. Painting and hover share the
same UTC scale, including recorded-hours zoom and repeated daylight-saving hours.
Matching uses actual half-open interval bounds, not the minimum visible bar width.
Gaps show no recorded interval; partial views explicitly qualify loaded history.
Hover reads only the existing bounded interval projection and preserves selection.
Aliases/hosts are escaped before native rich-text tooltip display. Moving away,
hiding, resizing or clearing the canvas dismisses the popup. Privacy/lock clearing
also removes native tooltip text immediately, bypassing Qt's usual hide delay.

Focused hover and workspace verification covers time mapping, parallel lanes, gaps,
boundaries, zoom, DST offsets, escaping, partial results, refresh and immediate native
tooltip clearing. Existing Screen time and window-construction regressions were
also exercised. No collection, storage schema, permissions, network or APK change.

Validation: hover/workspace batch **14 passed**; the broader Screen time/window batch
**28 passed** before the final native-popup clearing adjustment; final hover rerun
**7 passed** including immediate popup/text clearing. These counts overlap. Repository
Ruff format/lint, documentation consistency and whitespace checks passed. No installer
rebuild or new full-suite run is claimed for this hover-only follow-up.

## Screen time review and day timeline — December 16, 2026

Screen time now opens with Apps, Websites, Timeline and Devices peer views. One
ranked item/category breakdown shows five rows initially; seven-day trends use native
charts with text alternatives. Settings, manual rules, focused item editing, deletion
and bounded exact history are reached through named actions instead of a long stack.
Controls use quiet styling, keyboard focus and responsive layout; scoped heading/total
styles participate in the existing text-scale pipeline.

This PC summaries, history and day timelines filter indexed original ownership before
aggregation/limiting. Existing unscoped consumers retain their aggregate semantics.
Other sources remain in Devices, using the common selected dates. Deletion retains
its existing broader storage scope, preview, explicit confirmation and boundary rules.
Recording defaults/authority, separate app/site controls, privacy/lock suppression,
aliases, exclusions and sharing remain intact.

Timeline shows this PC's last selected local day in separate Apps/Websites lanes,
with real gaps, local-midnight clipping, selectable exact detail, keyboard-accessible
rows, recorded-hours zoom and bounded loading (200 initially, up to 10,000 per lane).
UTC proportions preserve 23/25-hour days. Phone daily totals have no invented intervals.
Hidden interval queries stop during review ticks; unchanged rows and selected timeline
detail survive refresh. Privacy clears hidden charts, descriptions and cached rows.

Validation scope: isolated fake-provider native Qt workflows, local-device ownership
regressions, existing recording/category/browser/device/performance checks, text scaling
and high contrast. Offscreen native inspection used only synthetic data; review and
timeline fit a 1090 × 799 content area, with no horizontal scroll at a 720 × 520 window.
Real screen-reader and packaged Windows interaction remain manual acceptance checks;
no installer or Android APK rebuild is claimed for this desktop-only change.

Validation results:

- Complete `scripts/test_personal_hub.ps1 -Lane all`: **797 passed, 1 failed**.
  The failure caught an early, unparented settings-group show during construction.
  Removing that call fixed it; the complete window-construction module and new
  Screen time workspace module then passed **13 tests**, including the failed case.
- The final focused recording/browser/category/device/performance/appearance/
  accessibility and ownership batch passed **44 tests**. These batches overlap the
  complete run; the counts must not be added as distinct cases. After final layout
  adjustments, the Screen time workspace's **7 tests** passed again.
- Repository Ruff formatting/lint, documentation consistency, pre-desktop import
  isolation and `git diff --check` passed. No assistant runtime or new dependency
  was introduced.

## Direct device listening history — December 15, 2026

Windows and Android now have independent, default-off native media-session collection.
Desktop Listening history supports date/device/search review, complete totals, paging,
retention, exclusions and confirmed deletion. Daily/weekly review and Day Replay include
source-separated observed playback. Schema 24 adds playback intervals; JSON exports and
backups include them, while restores leave recording off. Shared-folder playback is a
separate opt-in category on each PC and the phone, preserving original device identity and
retry-safe deletion. Folder protection follows the existing passphrase/no-passphrase choice.
Android 0.9.0 (19) uses explicitly granted notification-listener access
only for local media controllers. No audio or notification contents are read.

Implementation details, evidence scope and real-device acceptance are documented in
[Listening history](PERSONAL_HUB_LISTENING_HISTORY.md). The older sleep/music deferrals
below describe earlier milestones; direct playback is now implemented, while sleep
collection remains deferred. Android real-device and player acceptance remain pending.

Android's build script passed unit tests (54 tests), lint and debug assembly. The Room
instrumentation APK compiled; no attached device/emulator was available to execute it.
Companion 0.9.0 (19) replaced the existing private school Drive APK in place. File name,
parent, size (39,876,029 bytes), owner-only sharing and SHA-256 were verified; the local
upload manifest is marked uploaded. APK SHA-256:
`c5bb6983586005853cbab9d2b2d478fcc1b7daf146bdc4a0cc0e83293e5381f9`.

The Windows executable was rebuilt and passed archive/analysis isolation checks and
packaged `--help`. Its archive includes all five required WinRT projection tables. A
separate frozen, nonpersisting worker-thread probe successfully queried native media
sessions and returned zero supported playing sessions. The local source app was restarted,
schema 24 and Listening history were verified through computer use, and the original tray
preference was restored. Recording and playback sharing remain off.

The unsigned Windows candidate, including the unchanged browser helper, is
`dist/PersonalHub-Windows-2026-12-15-listening.zip` (227,873,311 bytes); ZIP integrity passed.
ZIP SHA-256: `b5f50aa191da833d9d6bc34d4b8f5a4bf2301c15f5f7d4cf0b4d0f89e77080ed`.
Main executable SHA-256:
`019977a20e5ee545602f8935154d4e7f9849dfe694f91b8f5039e81a1ab89f42`.
This candidate supersedes the earlier same-day Windows ZIP below for listening support.
It is not a signed installer or published Windows update.

The full Hub test lane ran 789 tests: 787 passed and two older navigation tests failed
because their explicit expected-page lists omitted Listening history (811.50 seconds).
Those lists were updated; both affected navigation/accessibility files then passed all
9 tests in 22.16 seconds, without further product-code changes. All 15 new playback
backend/Qt cases passed, including encrypted exchange, deletion suppression, restore-off
consent and busy-storage deferral. Ruff format/lint, documentation consistency, whitespace
and standalone import checks passed. The full run retained the existing Qt QDateTime
deprecation warning.

## Shared-sync desktop stalls — December 15, 2026

The reported laptop pauses affect scrolling, navigation and idle periods. The laptop
itself was unavailable, but an offline reproduction identified background sync holding
the database lock needed by recurring UI timers. An unchanged 2,500-interval rebase
performed 10,070 SQL statements. Batching history validation and skipping already-current
history/tasks/settings reduced three alternating unprofiled run medians from **2,945 ms
to 562 ms**, with **59 SQL statements**. Complete records, edit clocks, ownership,
revision/identity validation, permissions, rebasing and deletion controls are preserved.

Recurring focus, screen-time, metrics, sync-status and weekly-review work now acquires
both locks without waiting and retries on the next tick. Pending work survives deferral;
privacy clearing remains immediate and existing collection-gap/focus-delay rules remain
in force. Weekly refresh updates its selected projection. Explicit Sync now uses the
existing worker lane, clears the passphrase editor and rechecks pause/privacy/context
before access. Identity checks inside the database lock use metadata without folder I/O.
Manual sync tests exercise first-profile setup, duplicate requests, continued navigation,
pause and folder-change cancellation. The SQL work-budget test fails against the baseline
revision as expected (4,874 queries for 1,201 intervals against a budget below 100).

Validation: `powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane all`
passed **774 tests in 716.77 seconds**, with the existing Qt QDateTime deprecation warning.
Ruff format (282 files), lint, documentation consistency, whitespace and standalone import
boundaries passed. The current main executable passed archive/analysis dependency checks
and a packaged `--help` smoke test. No Assistant modules or model/audio runtime were added.
See `PERSONAL_HUB_PERFORMANCE.md` for benchmark commands, baseline provenance, bounded-work
regressions, and the supplementary animation-enabled 200%-DPI/175%-text rendering check.

Both Windows executables were rebuilt with PyInstaller. The browser helper's original
output was locked by its native-messaging runtime, so its new candidate is under
`dist/windows-freeze-fix/PersonalHubBrowserHost.exe`. The complete unsigned test build is
`dist/PersonalHub-Windows-2026-12-15.zip` (227,552,099 bytes), containing PersonalHub.exe,
the helper, instructions and SHA-256 checksums. ZIP integrity passed. Main executable
SHA-256: `cf9370336a86aa70d729ff5d39ad12c91a4d9fbbc74739e1f9cbdba2c2d58a8a`.
Commands were `python -m PyInstaller --clean --noconfirm packaging/personal-hub.spec` and
`python -m PyInstaller --noconfirm --distpath dist/windows-freeze-fix packaging/personal-hub-browser-host.spec`.
This is a local candidate; a signed installer/update was not produced or published.

The existing local Windows executable was dated December 10 and lacked the later source
responsiveness fixes; this desktop's shortcut runs source. The laptop's actual launch
target remains unverified. Quit Hub from its tray, extract the new ZIP on the laptop and
run its PersonalHub.exe; retarget the shortcut if it selected an older copy. The current
source checkout also loads the fixes after restarting Hub. Real laptop acceptance remains
pending. No live user database, private history, provider or remote folder was used for
reproduction, and Android was unchanged.

## Local road matching and GPS smoothing — December 14, 2026

Travel history now defaults to **Smoothed GPS**, with **Recorded GPS** for comparison.
The bounded display filter reduces small straight-line/stationary wobble and isolated fast
out-and-back spikes while preserving sharp corners, endpoints and session/day/gap boundaries.
Day Replay uses the filter only on revealed samples and labels the smoothed overview; it
cannot use later points to reshape earlier playback. Native records, observed-distance
calculations, transfers and retention are unchanged.

**Snap to roads and paths…** explicitly downloads bounded OSM geometry from a fixed HTTPS
Overpass origin for an outward-rounded 0.01° area. It sends no individual fixes, times or
device IDs. A worker matches locally using per-sample uncertainty, connected OSM nodes,
sequence continuity and detour penalties. Near-road candidate radii are 15–40 m. Ambiguous
parallel-road endings, disconnected crossings and distant points stay unsnapped. At least
three fixes are required. Road candidates can consider older fixes up to three minutes
apart; only an accepted road estimate spans those longer intervals. Unsuccessful sections
retain the one-minute observed GPS gaps, and no session/day or >3-minute gap is joined.

The selected local period is bounded to 5,000 samples, 100 km² and 20 km per dimension.
Network responses, graph size, CPU work/time and rendered coordinates are bounded; there
is no disk cache, polling or automatic retry. Visibility, privacy, lock, selection/revision
and pause checks cancel work and reject stale results. Exact table values remain raw;
explicit GeoJSON exports label the chosen recorded/smoothed/road-matched display. The
estimated display clears on hiding/masking/selection changes. Android 0.8.6 is unchanged
in this follow-up; no new APK is needed. Restart the source-based desktop Hub to load it.

Validation: the complete `scripts/test_personal_hub.ps1 -Lane all` run passed **765 tests**
in **781.62 seconds**, with the existing Qt `QDateTime` deprecation warning. While that run
was active, the sparse-history candidate limit, coarse-outlier download bounds and replay
label were finalized. A fresh final focused run passed **65 tests** in **36.62 seconds**,
including the two added legacy-gap/coarse-outlier cases. All 767 distinct final cases are
covered across those runs; a second uninterrupted full run after the small follow-up edits
is not claimed. The final focused command was
`python -m pytest tests/test_road_matching.py tests/test_location_history.py tests/test_day_replay.py tests/ui/test_travel_ui.py tests/ui/test_road_matching_ui.py tests/ui/test_day_replay_ui.py -q`.
The three map JavaScript tests, Ruff format/lint, documentation consistency, Git whitespace
and standalone import-boundary checks also passed. No Assistant modules were imported.

Synthetic native UI inspection shows the connected
corner and readable display controls in `.benchmark-data/road-matching-ui.png`. A simple
4,000-fix straight-road workload took **45.94 ms** to smooth and **129.35 ms** to match
locally (104 graph nodes, 4,069 output coordinates). This small synthetic graph is not a
city-scale performance or real-phone accuracy claim; results are in
`.benchmark-data/road-matching-performance.json`.

No live road download used private history. Real-provider availability, physical-phone
GPS/road accuracy and battery behavior remain manual checks. Road estimates may be wrong
with sparse fixes, overlapping roads, missing map data or systematic GPS offsets; Recorded
GPS remains available. See `PERSONAL_HUB_LOCATION_HISTORY.md` for setup and limits.

## Travel sampling accuracy — December 14, 2026

Companion 0.8.6 (versionCode 18) requests fixes every ten seconds by default or five
seconds with the existing detailed preference. The movement floor is five metres beyond
accuracy jitter. Recent precise fixes reject substantially coarser replacements, and a
precise fix immediately recovers from a coarse starting point. Provider fixes older than
thirty seconds are ignored. Phone opt-ins, foreground notification, session IDs, queue
bounds, retention and private shared-folder delivery remain unchanged.

Travel history and Day Replay join only fixes within one minute with accuracy at most
50 metres. Coarse points and missing samples break both sides of the line; saved records
remain intact. This reduces misleading building-crossing chords without guessing road
directions or recovering unrecorded turns. User guidance explains precise permission,
battery/storage costs and restarting recording after changing frequency.

Validation: focused Python travel/replay/UI suite **44 passed**; map JavaScript tests
**3 passed**; Ruff format/lint, documentation consistency, whitespace and standalone
entry-point/import-boundary checks passed. The Android build script passed **50 JVM tests**,
lint (**0 errors**, 65 warnings) and APK assembly. The existing private School-account APK
was replaced in place and metadata readback verified its name, folder, 38,873,738-byte size
and matching SHA-256; the local manifest is marked `uploaded`.

The complete `scripts/test_personal_hub.ps1 -Lane all` run passed **748 tests** in
822.12 seconds, with the existing Qt `QDateTime` deprecation warning. This includes
architecture, validation/security, migration/backup/restore, isolation, transfer,
retention, native UI/privacy and release-contract coverage. Focused commands were
`python -m pytest tests/test_location_history.py tests/test_day_replay.py tests/ui/test_travel_ui.py -q`
and `node --test tests/travel_map.test.cjs`; Android verification used
`scripts/build_android_steps.ps1` with the existing local JDK 17 and Android SDK.

Real-phone screen-off road/corner accuracy and battery use remain manual checks; synthetic
tests do not establish real GPS coverage. The existing desktop shortcut runs the repository
source and loads the Windows changes after a Hub restart; the packaged Windows executable
was not rebuilt for this change.

## Per-device snapshot freshness — December 13, 2026

Settings → Device sync now lists this PC and every peer shard seen in the last successful
folder exchange, with short IDs, source snapshot creation times in the configured timezone,
and elapsed ages. Future timestamps flag the device clock. Compact rows keep IDs and dates
readable in narrow panes, with native scrolling at larger text sizes. A successful exchange
replaces the cached list; failed exchanges and restarts retain it, and changing folders
clears it. Removing a shard removes its row after the next successful exchange.

The bounded cache contains only IDs and timestamps in local settings, without a schema or
wire-format change. It supports the existing 1,000-peer bound within settings JSON limits,
including microsecond timestamps. Display does not probe the shared folder. Masking and
lock clear the table immediately and keep it clear across status ticks. Android and its
distribution are unchanged. Snapshot creation time does not establish live connectivity
or the freshness of every record in the snapshot.

Focused validation: **51 sync/device-sync/UI tests passed**, plus the maximum-peer storage
and removed-shard case. After the compact layout adjustment, **9 UI cases passed**, covering
sync, privacy/lock and minimum-size navigation. Synthetic wide and compact previews were
rendered and inspected under `.benchmark-data/device-snapshot-list/`. Ruff format/lint,
documentation consistency and Git whitespace checks pass. Physical two-device cloud-folder
propagation and manual screen-reader acceptance remain external checks.

The complete Hub lane ran **744 cases**: **743 passed**, with one mismatch because pytest
loaded the snapshot UI test's earlier single-line assertion before the compact layout edit,
then exercised the updated two-line table. The final test passed in isolation (**1 passed
in 7.98 seconds**), as it also did in the final nine-case UI run. Thus all 744 distinct cases
passed across the complete run and final rerun; a single uninterrupted green full run is
not claimed. Logs are `.benchmark-data/device-snapshot-all-tests.log` and
`.benchmark-data/device-snapshot-final-rerun.log`. The full run also reports the existing
Qt `QDateTime` constructor deprecation warning.

## Startup theme application — December 13, 2026

Profiling found that startup applied its final theme after constructing the complete shell,
restyling 2,504 child controls. The same stylesheet now applies before child construction;
live appearance, accessibility and geometry updates retain their existing paths. No data,
identity, permission, network, collection, retention, schema or Android changes were made.

Three alternating unprofiled baseline/current runs on Windows with offscreen Qt and synthetic
usage/travel data reduced median window construction from **2,196 ms to 1,040 ms**. Window,
coordinator and first-show stages together fell from **2,917 ms to 1,746 ms**. First-show
work did not grow; navigation differences were small and are not claimed improvements.
The startup/UI/data/background path map, profiler findings, conditions, reproduction and
remaining costs are in [Desktop responsiveness](PERSONAL_HUB_PERFORMANCE.md). These are
stage measurements, not full-process, packaged-launch or physical-window acceptance.

Focused performance/accessibility/appearance/readability validation passed 17 cases, then
all eight performance cases passed with the new startup check. The final strengthened guard
also passed independently and failed against baseline sources as expected. Format, lint,
documentation consistency, Git whitespace, entry-point help and import isolation checks
passed. The import report contains neither Assistant modules nor Qt before desktop startup.
The complete `powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane all`
run passed **736 tests in 694.97 seconds**, with one existing `QDateTime` deprecation warning.
The full run covers UI, core, security, storage/migration/backup, isolation and release-contract
cases. No new desktop package, live-provider check or physical-window acceptance is claimed.

## Metrics and Travel history freeze — December 13, 2026

A comparable 598-fix route reproduced 7–9-second stalls. Qt table cell insertion consumed
45.9 of 46.6 profiled seconds across six refreshes because automatic column sizing was
active during each insertion. Metrics and Travel tables now batch sizing and reuse unchanged
cells. Section navigation, timer ticks and Travel actions avoid hidden Overview/card work.
Combined usage totals now share Day Replay's indexed ownership lookup, reducing a
2,500-interval aggregate from 4,759 ms to 18 ms with its complete total preserved.

Profiled Travel switches now take 49–117 ms and refreshes about 42 ms. A benchmark including
Qt event processing measured Metrics/Travel/refresh at 52/48/28 ms. Existing route geometry,
full display bounds, the first-200 detail limit, retention, deleted-source suppression,
privacy clearing and online-map gates remain intact. See
[Desktop responsiveness](PERSONAL_HUB_PERFORMANCE.md) for reproduction and limits.

Focused verification passed 41 existing replay/combined/metrics/travel/readability/performance
cases, then 18 table/replay cases, 12 final navigation/privacy cases and the final manual-refresh
button case. The complete Hub lane passed **735 tests** in 825.02 seconds, with one existing Qt
deprecation warning. Format/lint, documentation consistency, whitespace and import isolation
checks passed. The final executable passed archive/analysis inspection with no forbidden
dependencies and its packaged `--help` exited zero. The installer compiled successfully at
`dist/metrics-travel-update/PersonalHub-0.1.0-MetricsTravel-Setup.exe`. Live history was not used
or modified for profiling. Physical-window acceptance with the user's workload remains a
manual check; the updated source/build requires a full quit/reopen.


## Daily review and Places navigation — December 13, 2026

Profiling reproduced a quadratic JSON ownership join in Day Replay (4,555 ms with 2,500
synthetic intervals). A materialized, text-typed ownership projection enables SQLite's
automatic index; the same profiled navigation now takes 93 ms. Complete cursor totals,
source identity, legacy history and DST clipping remain intact without schema changes.
Places now loads its TLS trust store in the resource worker, initializes its renderer
after native-page paint, cancels pending starts on permission/visibility loss and reuses
unchanged records. Profiled navigation improved from 726 ms cold / about 300 ms repeated
to 12 ms cold / 7 ms repeated. First Chromium initialization still occurs after navigation;
map readiness and physical-window frame rates are separate from these measurements.

Focused validation: 41 replay/Places core cases passed, then both ownership cases passed
after adding local/shared/legacy coverage. The final focused UI run passed 32 cases across
Places, map boundaries, replay, Logging and earlier performance regressions. The complete
Hub lane passed **733 tests** in 928.69 seconds, with one existing Qt deprecation warning.
Format/lint, documentation consistency, whitespace and import-isolation checks passed.
The final executable's archive and analysis checks passed with no forbidden dependencies;
packaged `--help` exited zero. The Inno Setup installer compiled successfully at
`dist/navigation-update/PersonalHub-0.1.0-Navigation-Setup.exe`. The live data root was not
modified. A full quit/reopen is required to load the update; physical-window acceptance
with the user's own workload remains a manual check. See
[Desktop responsiveness](PERSONAL_HUB_PERFORMANCE.md) for reproduction and limits.


## Windows desktop responsiveness — December 12, 2026

The freeze investigation reproduced repeated widget construction and hidden history refreshes
with synthetic, isolated data. Tasks now render 100 matching rows per page and reuse unchanged
rows. App/browser/metric collection retains its cadence while hidden review tables stop
rebuilding; Logging navigation queries only its destination. Wrapping list documents and size
hints have bounded memory caches that clear on model/privacy changes. Shared-folder automatic
preflight runs in its worker; desktop status reads last-run metadata without folder probing.

The 300-task navigation workload improved from 2,742 ms to 54 ms, unchanged task refresh from
1,129 ms to 2 ms, and hidden-timer SQL counts from 330 to 6. A separate 1,000-row probe reduced
120 scrolling moves from 746 ms to 351 ms; first display was slower while populating caches.
See [Desktop responsiveness](PERSONAL_HUB_PERFORMANCE.md) for scenarios, 10,000-task results,
reproduction commands and limits. These are offscreen development samples, not a real-device
frame-rate or p95 claim. The live data root was not changed by the diagnosis.

Focused validation passed: 45 existing desktop regression cases; 42 sync/device-sync cases;
13 final task/performance UI cases; and two final automatic-sync preflight cases. Python
format/lint, documentation consistency, Git whitespace, editable-install/entry-point smoke
and import isolation checks passed. The Windows executable and local Inno Setup installer
are produced in `dist/performance-update/`. The complete Hub lane passed **726 tests** in
972.32 seconds, with one existing Qt `QDateTime` deprecation warning. Final package archive
and analysis inspection passed with no forbidden dependencies; packaged `--help` exited zero.
The final installer compiled successfully. Existing open processes require a normal full
quit/reopen. Physical-window acceptance with the user's workload remains a manual check.


## Shared-folder phone compatibility and setup — December 12, 2026

Companion 0.8.5 (versionCode 17) hashes history identities with explicit Python-compatible
JSON encoding, including unescaped timezone slashes and ASCII Unicode escapes. Windows
normalizes only the exact legacy slash-escaped measurement hash before merge and revalidates
snapshot bounds and uniqueness. Schema, category, source, revision and deletion checks remain
in force. New regression cases exchange both current and legacy phone shards across two PCs,
repeat imports, propagate deletion and reject arbitrary hashes. Android JVM golden hashes cover
Chicago timezone slashes, Unicode, quotes, backslashes and controls; an Android instrumentation
case also covers the platform runtime.

Metrics → Shared folder replaces the registered-device table and LAN/cloud/pairing controls.
Shared settings no longer request per-source phone-usage approval; Travel retains history,
retention, review and deletion without paired-receipt controls. The companion opens directly
to phone collection and folder setup. Old transport preferences no longer start paired automatic
transfers on either platform. Existing histories, source identities and credentials are retained.
Large-text combined-metric controls now fit the minimum-width Metrics workspace.

Live diagnosis and repair: all 13 step hashes in the existing phone shard matched the known
Android escaping defect and were normalized in place after validation, with the original saved
only in the local Hub backups directory. This PC subsequently completed its normal automatic
folder exchange and contains 17 step records (4 existing plus 13 new), 291 phone-app records and
599 travel samples, with the prior sync error cleared. Isolated desktop/laptop databases each
imported the actual phone file with all 13/291/599 records. A clone of this PC's existing database
also completed exchange against local copies of all three actual device shards (6,553 records).
No live databases or vaults were placed in the shared folder. This does not verify a second
physical PC's current database or physical-phone background scheduling.

Android build: `scripts/build_android_steps.ps1` passed JVM tests, lint and APK assembly.
The 0.8.5 APK replaced the existing private Drive file using the configured school account;
metadata readback verified the same ID/name/parent, owner-only sharing, 38,873,738 bytes and
SHA-256 `85f699d51b601e516074ee2a3864ea01ec329f13ae9dc476eadf193d449c9352`.
The local upload manifest is marked uploaded with its verification timestamp.

Final verification: 40 focused sync/device-sync tests passed. The complete Hub lane ran
717 tests: 715 passed and two unrelated calendar UI tests failed because their event dates
and display weeks used different timezone/day assumptions late on Saturday. Their fixtures
now anchor the UTC review date and use a fixed midday event; both targeted reruns passed.
The minimum-size/175%-text Metrics navigation case also passed after the combined controls
were made responsive. Python lint/format, documentation consistency, Git whitespace, import
isolation and accelerated seven-day bounded-growth checks passed. Android's 48 JVM tests,
lint, APK build and instrumentation APK compilation passed; device execution remains pending.

Both Windows executables and the Inno Setup installer were built. Package archive and analysis
checks found no forbidden Assistant dependencies; the packaged entry-point help smoke test
returned zero. Outputs are in `dist/shared-folder-update/` and the installer is
`dist/personal-hub/PersonalHub-0.1.0-Setup.exe`. Separate executable output avoided overwriting
the browser helper used by the running browser. The open Python desktop process still needs
a normal quit/reopen to load the new UI; this does not block its already successful data import.


## Combined metrics and per-device contributions — December 12, 2026

Metrics → Combined metrics now saves named sums across all current/future devices or
an explicit source subset. Screen time combines PC foreground app intervals and received
phone daily app totals, excluding overlapping website time. Additive numeric/session metrics
are also supported; primary-source summaries are retained. Breakdowns show names, full source
identities, values, percentage shares, record counts and reporting timezones. Optional Daily
overview cards include source contributions. Definitions stay in local settings and deleting
one preserves native history. No Android, transfer, collection or schema changes are required.

The complete SQL screen-time sums and paged numeric sums honor native revision/deletion
behavior and preserve missing-versus-zero data. PC intervals clip at Hub timezone boundaries;
phone daily values keep their reporting dates/timezones. Privacy masking/lock clear the editor,
breakdowns and daily cards. Screen time links directly to the new section.

Validation:

- `python -m pytest tests --ignore=tests/ui -q`: **546 passed** (before the final two
  additional aggregate regression cases were added).
- `python -m pytest tests/test_combined_metrics.py tests/ui/test_combined_metrics_ui.py -q`:
  **11 passed** on the final feature code, including the two additional cases.
- Focused Metrics, Screen time, device sync, Logging, Weekly review and aggregate UI suite:
  **43 passed**. Full and compact layouts were rendered locally with synthetic data.
- Final aggregate core/UI and Metrics UI rerun after preserving unsaved edits across repeated
  privacy-state updates: **24 passed**.
- `python -m ruff check .`, documentation consistency and Git whitespace checks passed.
  Repository-wide format checking identifies only the pre-existing user-edited
  `tests/test_device_sync.py`; the feature's files pass formatting. That unrelated edit was
  preserved. Physical multi-device collection/transfer remains covered by its existing
  separate device-acceptance procedures; these totals add no new transfer path.

## Android direct shared-folder upload — December 12, 2026

Companion 0.8.4 (versionCode 16) adds a user-selected Android document-provider folder target
that writes the phone's own `device-<id>.sync` shard to the existing `.personal-hub-sync`
directory. It uses the Windows Scrypt/AES-GCM snapshot format and checks existing folder
protection and profile identity before writing. Android Keystore protects the saved passphrase;
separate opt-ins publish retained phone steps, daily app usage and travel samples. PCs still
control receipt through their existing opt-in history categories. The phone retains local data,
and direct folder uploads do not acknowledge or clear the LAN/cloud delivery queues.

The direct path supports passphrase-protected and explicitly unencrypted desktop folders,
retains the shared snapshot byte/record limits, and can run manually or on Android's best-effort
15/30/60-minute WorkManager schedule. Removing the phone shard removes only its folder copy;
already imported PC copies and cloud-folder version history remain. Folder-picker recovery fails
closed if Android recreates the activity before the selected passphrase is applied.

Folder switches now reload the saved defaults when a folder is changed or disconnected. Validation:
the Android build script passed its **48 JVM tests**, Android lint and APK assembly.
`python -m pytest tests/test_device_sync.py::test_android_shared_folder_shard_reaches_both_pc_peers -q`
passed. The stable private Drive APK was replaced and read back with the same ID, name and folder;
its **38,922,890-byte** size and owner-only permission were verified. SHA-256:
`24ce1bcd0e1749abce9d332c7145bbe65e38425b8747f980089eb5d0d393ccea`.
`dist/android/drive-upload.json` is marked uploaded with verification time. Real Android document-provider
upload and two-PC cloud-folder behavior remain manual device acceptance checks.
The stable download link remains
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk).

## Day Replay — December 10, 2026

Implemented the six delivery phases in `PERSONAL_HUB_DAY_REPLAY_PLAN.md`: audited native
precision/permissions and origins; added read-only local-day projections and a registered
stat-provider interface; extended revisioned metrics with v2 step buckets; integrated native
playback, filters, timeline and route reveal in Daily overview; retained privacy, source
deletion, independent device-sharing and online-map gates; added deterministic acceptance
coverage. Existing date controls, charts, Activity details and reflection drafts are retained.

Intervals clip at configured-timezone day boundaries in UTC, including 23/25-hour days.
Usage counters query complete intervals independently of detail pagination. Bucket counters
step only at source interval ends; daily-only phone values retain their reporting date and
timezone. Routes reveal only reached samples and preserve session/gap/accuracy boundaries.
Source detail and stat metadata remain separate; sleep/music collection is deferred.

Metrics v2 stores up to 1,500 ordered, disjoint buckets in the owning step day report and
inherits its identity, revision, approval, deletion and retention behavior. Daily summaries
continue counting `value` once. Old daily-only v1 senders and exports remain compatible.
Exports split by bytes and rows. Companion 0.8.1 (versionCode 13) supplies completed
15-minute Health Connect aggregations under existing consent; sensor totals stay daily-only.

Validation in this working tree (existing user edits preserved):

- `python -m pytest tests --ignore=tests/ui -q`: **538 passed** in 284.11 seconds.
- Focused replay/metrics/travel/LAN/cloud/peer tests: **136 passed**; a later final
  replay/metrics run including scheduled intervals, provider registration and v1 serialization
  passed **44 tests**. These runs overlap the complete core suite.
- Complete UI coverage: **177 passed** across fresh pytest processes and focused reruns.
  The first run passed 175; the two failures were a pre-existing origin-label expectation
  and a Metrics initial-date bug at the UTC/local date boundary. Both final cases pass
  together in `.benchmark-data/day-replay-ui-reruns.log`. All **20** Logging, Weekly review
  and Replay UI cases also pass together after the final desktop changes.
  The monolithic all-lane invocation was interrupted after accumulated Qt windows caused
  substantial slowdown, as documented for previous work. No passing monolithic run is claimed.
- `scripts/build_android_steps.ps1`: **44 JVM tests passed**, Android lint **0 errors,
  56 warnings**, debug APK assembled. `:app:assembleDebugAndroidTest` also passed.
  `adb devices` reports no attached device; instrumentation execution is not claimed.
- Ruff lint/format, documentation consistency, whitespace, import isolation, entry-point
  help and editable installation pass. The Node route-renderer tests pass **3 cases**.
- Accelerated seven-day reliability passes with six restarts and bounded retained state;
  this does not constitute a real 24-hour soak.
- Final main/helper executables and Inno installer compile in `dist/day-replay-build/`.
  Packaged archive/analysis inspection passes with no forbidden Assistant entries or
  missing required packages, and the packaged `--help` smoke exits 0. Checksums, SBOM,
  release manifest and provenance are generated. The candidates are unsigned; no installer
  was run against the user's live installation. The running helper kept its original file;
  delivery builds use the separate output directory.

The companion was delivered through the verified `dafuh@illinois.edu` connector by replacing
the existing private APK in place. Readback confirmed its name, folder, size **38,808,017**,
SHA-256 `ab88370d1cb5620fe1c0c224550e41de926e0918d80e2de103371275f2728c14`,
and owner-only sharing. `dist/android/drive-upload.json` is marked uploaded with verification
time. The stable download link remains
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk).

Physical Health Connect recording/permission revocation, phone/PC acceptance, and manual
screen-reader review remain external checks. Production signing, clean-VM lifecycle and
real-time soak gates elsewhere in this document remain unchanged.

## Source and device attribution — November 30, 2026

Schema 23 records the originating PC for newly created and imported tasks, calendars, places and
visits; Activity and Reflection payloads retain the PC where an entry was logged. Shared records
preserve their origin, while older records without an origin are labeled as unrecorded. Task rows,
calendar views, Today items, Activity history, metric summaries and travel history expose the
source/device context that is available. Local Windows app and browser screen time is identified
as this PC, and shared usage retains per-device/source identities. Existing provider, feed,
message, news and watch views already identify their source.

## Desktop, laptop and phone history — November 30, 2026

Implemented schema-22 native history exchange through the existing protected shared folder,
with independent opt-ins for PC/phone usage, metrics, travel and Places/visits. Each full PC
retains its own collection settings, database, credentials and permissions. Shared sources are
history-only until explicitly approved on that PC. Original usage/source identities survive
forwarding and backup restoration onto another PC. Metric revisions outrank wall-clock skew;
durable shared deletion and explicit restoration clocks prevent accidental replay. Local
edits/deletions during folder reads are re-read before applying the result.

Settings adds optional 1/5/15/30/60-minute automatic exchange, a vault-only secret bound to
folder/protection/profile, and separate phone screen-time receipt approval. Background work
checks lock, masking and network pause before access and before applying/publishing. Screen
time adds date/device review with distinct app/site/phone durations and explicit received-phone
history deletion. Existing provider collection roles, Activity/reflection permissions and
running timer isolation are preserved.

Companion 0.7.1 (11) adds separately enabled daily phone app totals through existing pinned LAN
or encrypted-cloud/PC-receipt delivery. Exact acknowledged revisions are kept in Keystore
storage; subsequent daily changes, lost acknowledgements and interrupted delivery are safe.
Phone-local deletion disables this transfer, clears encrypted acknowledgement state under the
delivery lock, drops only the pending phone-usage cloud batch and rotates future record identities. Source
deletion transactionally invalidates LAN, cloud, phone usage and mobile workspace authority;
re-registering an identity cannot reactivate its previous LAN credential or pairing token.

Verified: **521 core tests**, **175 complete UI tests**, **48 focused history/recording tests**
(included in the core total), **3 targeted sync/accessibility UI tests**, **42 Android JVM tests**, Android lint/APK
assembly/instrumentation APK compilation, debug signature verification, Ruff, documentation
consistency, source/package import isolation and deterministic seven-day bounded growth.
The final complete core/UI lanes pass; the UI lane reports one existing Qt date-constructor
deprecation warning and no failures or teardown errors.

Desktop executables and the unsigned `PersonalHub-0.1.0-Setup.exe` were rebuilt in
`dist/device-sync` because the standard output browser helper is in use; no running application
was interrupted. The final packaged executable passes archive/dependency isolation and its
`--help` smoke check. `dist/device-sync/build-manifest.json` records the three final artifact
sizes and SHA-256 hashes. The stable private school Drive APK was replaced/read back as
0.7.1 (11), with owner-only sharing and matching size/hash recorded in the uploaded manifest.

Peer deletion of an actively recorded app/site interval now starts a fresh future interval,
preserving deletion without stalling collection. Shared-history controls fit the minimum-size
Settings page at 1.75× text. A window-owned calendar geometry timer cancels pending work when
its window is destroyed. Offscreen tests retain fake foreground samples and independent real
instance locks while releasing test-owned widgets between cases.

Setup, retention/deletion semantics, snapshot bounds and remaining physical-device/network
acceptance are documented in `PERSONAL_HUB_DEVICE_SYNC.md`. No public signing, real hosted
relay deployment, real phone scheduling or two-machine cloud-folder propagation is claimed.

## Encrypted companion cloud relay — November 28, 2026

Implemented the self-hosted HTTPS relay requested for Android-to-PC delivery across different
networks. `PERSONAL_HUB_CLOUD_RELAY.md` is the setup, protocol, privacy and operational guide.
The deployable server stores bounded ciphertext mailboxes, independent hashed upload/read
credentials and encrypted PC receipts. PC-generated mailbox authority is saved before provisioning
so cancellation or a lost response cannot strand an inaccessible mailbox. A per-source content
key stays in Windows DPAPI/Android Keystore-protected storage and never reaches the relay.

The desktop provides source-specific setup/disconnect, expiring private pairing strings, manual
checking and optional background polling. Android companion 0.5.0 (versionCode 8) adds encrypted
cloud mode, optional cellular/VPN permission, durable immutable in-flight batches, retries, and
revision-specific queue acknowledgements only after an authenticated PC import receipt. Steps
and travel keep their separate permissions; phone screen time stays local. Revocation/deletion
transactionally invalidates cloud pairing, so re-registering the same source cannot reactivate
old credentials before pending remote cleanup. Network pause/lock stop cloud work before further
credentials/DNS/network access. Existing shared-folder/provider sync and LAN modes are preserved.

Added schema/fixture, offline server/transport/crypto/delivery/security tests, desktop setup/privacy
tests, Docker/Caddy deployment files, and `scripts/build_cloud_relay.py` for a source-only ZIP.
The desktop package includes the cloud client and excludes the hosted server module. The full
UI gate uncovered a pre-existing queued status-layout callback after widget destruction; a
widget-owned timer now cancels that callback. New cloud labels also fit the minimum-size,
1.75-scale accessibility layout without horizontal scrolling.

Verified evidence:

- All 469 non-UI tests pass, including relay contracts, real loopback backend requests, fake
  public transport, credential separation, tampering, receipt ordering, lost provisioning/import
  responses, revision/deletion replay, source re-registration, persistence, expiry, quotas and
  poison-page progress. Tests remain offline with temporary roots and synthetic content.
- All 36 Android JVM tests pass, including shared Python/Android AES-GCM/HMAC fixture and
  interrupted delivery/forged receipt tests. Android lint has zero errors (51 warnings); debug
  app and instrumentation APKs compile. No Android device/emulator is attached, so physical
  cross-network/battery acceptance is not claimed.
- All 173 distinct UI cases pass across isolated processes, for 642 total Python/core/UI cases.
  The first module sweep found one minimum-size/large-text layout failure; after shortening
  visible cloud labels, all six navigation cases and three relay UI cases passed together.
  Application/relay checks also passed 18 cases. Reruns are counted once. Isolation avoids
  the documented Qt accumulated-window styling slowdown. Final summaries and per-module JUnit
  evidence are under `.benchmark-data/cloud-relay-validation.json` and `cloud-relay-ui/`.
- Desktop executable and a separate browser-host candidate build; package inspection and the
  pre-desktop import/Assistant boundary pass. The existing browser-host output was in use, so
  its rebuild uses `dist/personal-hub-candidate` without stopping the user's running helper.
- Accelerated 168-hour bounded-growth test with six restarts passes; this is not a real-hour soak.
  Ruff, formatting, documentation paths and Git whitespace checks pass.
- APK build 8 was replaced in the configured stable private Drive file using the verified
  `dafuh@illinois.edu` connector. Name, parent, size and owner-only permissions were read back;
  `dist/android/drive-upload.json` records uploaded status, SHA-256 and verification time.

Local outputs: `dist/PersonalHub.exe`, `dist/personal-hub-candidate/`,
`dist/cloud-relay/PersonalHubRelay-source.zip` with its file/checksum manifest, and the companion
APK. Docker Compose configuration validates. The local Docker Linux engine is not running,
and Inno Setup is unavailable; container execution and installer compilation are not claimed.
The self-hosted server still needs a public hostname/server and live acceptance. No hosted
resources, fees, health-data uploads, public sharing or release signatures were created.

## History recovery and compact management UX — November 27, 2026

Reviewed the current working tree, plan, handoff, implementation status, usability and
orientation reviews, accessibility review, user guide and current desktop routes before
editing. Existing user changes were preserved. Previously completed orientation, Home capture,
task recovery, Calendar, watch and message improvements were verified rather than repeated.

Activity and Reflection now offer **Clear filters · all dates** with useful filtered-empty
guidance. This changes the view only; invalid reflection drafts still block filter recovery
until corrected. Metrics sections scroll independently with persistent navigation and action
results above them. Narrow windows use an accessible section selector; wider windows retain
tabs. Long outcome details can scroll without pushing section navigation away. Travel opens
with local review, refreshes immediately on entry, and groups permission/retention and file/
deletion actions under separate disclosures. Missing-source, revoked, permission-off and empty
period guidance explains the next step. Metric imports and local travel/file/deletion actions
report readable results, including nothing-to-delete outcomes.

Sources provides **Resume network refresh** through the existing session pause signal and
retains lock gating. Source actions and Settings sync actions stack in compact/large-text
layouts. Settings forms, relay categories and Logging deletion controls fit narrow windows.
No schema, provider permission, collection, external-write, privacy, retention or network
boundary changed. Android source and distribution were not changed in this UX work.

Validation:

- `python -m pytest tests --ignore=tests/ui -q`: **438 passed**.
- **57 distinct relevant UI cases passed**, each in a fresh process: the six new recovery
  cases and existing Metrics, Travel, Logging/Daily overview, usability, orientation, sync,
  accessibility and window coverage. The final run's collection, per-case logs and result
  manifest are under ignored `.benchmark-data/ux-followup/`. Earlier failing iterations were
  corrected: device-status wrapping, Settings overflow and immediate Travel refresh; synthetic
  test fixtures were also corrected to start the isolated lifecycle and use valid records.
  The compact keyboard case passed again after adding the shared visible-focus treatment
  for scrollable action details, including Page Down access to long outcomes.
- `python -m ruff format --check .`: **244 files already formatted**;
  `python -m ruff check .`, documentation consistency and `git diff --check`: passed.
- Import probe passed with **no Assistant modules and no Qt before desktop launch**.
- Synthetic offscreen previews were inspected at **1100×760** and **720×460 / 175% text /
  high contrast**, including long feedback, source resume, Travel and Settings. Keyboard
  regressions verify section selection, scroll reveal, expanded controls, privacy and lock.

Files changed in this follow-up: `ui/desktop/main_window.py`, `logging_workspace.py`,
`logging_coordinator.py`, `metrics_page.py`, `travel_panel.py` and `appearance.py` under
`src/personal_hub/`; new `tests/ui/test_navigation_recovery_ui.py`; and the user guide,
orientation review and this implementation status. Checks used Python **3.13.13** in the
available environment; Python 3.12 was not separately tested.

This is focused UI coverage, not the full UI/release lane. Native Windows DPI/high-contrast
acceptance, Narrator/another screen reader, first-time-user sessions, live providers, installed
build/installer and clean-VM validation were not performed for this update. The older release
gates remain separate. See `PERSONAL_HUB_ORIENTATION_REVIEW.md` for the journey findings and
`PERSONAL_HUB_USER_GUIDE.md` for the updated controls.

## Persistent pairing and interval LAN sync — November 27, 2026

Companion **0.4.2 (versionCode 6)** saves a 15/30/60 minute automatic transfer interval
(15 by default) and a separate auto-sync pause. Pairing now selects LAN mode; existing
encrypted, source-specific credentials and certificate pins survive restarts/upgrades.
Snapshot mode and auto-sync off gate automatic transfer before credentials/network access.
Wi-Fi/Ethernet is checked before DNS and each automatic batch; cellular/VPN is skipped.
No internet validation is required for a local-only LAN. Independent WorkManager transfer
and local collection preserve upload of existing queues without Health Connect read access.
Steps and separately consented travel are attempted independently with bounded batches,
serialized queue delivery and saved attempt times to avoid duplicate foreground/worker runs.
Failures retain pending readings and retry at the selected interval; Android timing is best effort.

Windows adds an initially off **Start LAN receiver automatically when Hub opens** preference.
It restores the saved address/port, respects network pause/lock, and is disabled by Stop.
The existing receiver timer restores it while Hub runs, including its tray lifetime.
Startup readiness now waits for the serving loop, or completed failed-start cleanup, fixing
a closing-loop race exposed by occupied-port recovery testing. Address/port changes still
require updating the phone pairing; no network discovery or hosted sync is added.

Validation:

- Metrics, receiver and desktop UI: **59 passed**, including encrypted identity/credential
  survival across container restart, startup restoration, lock/pause/resume and Stop.
- `scripts/build_android_steps.ps1`: **31 JVM tests passed**, lint (**0 errors / 46 advisory
  warnings**) and APK assembly passed. APK signature verification passed.
- Focused emulator suite: **15 passed** (six auto-sync policy/scheduling/storage cases,
  one real settings/recreation case, five collection/queue cases, three pairing UI cases).
  The first 2 GB run crashed; a 4 GB run exposed a synthetic IME/tap race. The progress
  test now invokes the accessible button action while the real-settings test retains touch
  and scroll coverage; the final complete focused run passed.
- The broad desktop lane was started but stopped during unrelated UI checks after its
  browser harness failed on missing existing runtime APIs. Added only those mock APIs;
  **18 Node cases** and the Python wrapper rerun pass. This is not a complete Hub-suite pass.
- Ruff format/lint, documentation consistency, whitespace and startup import-boundary checks
  pass. Rebuilt `dist/lan-auto-sync/PersonalHub.exe`; package archive/analysis isolation and
  packaged `--help` smoke pass. No signed installer or physical-phone battery/reboot test is claimed.
  An additional ephemeral-port restart regression passed after keeping the receiver's displayed
  port aligned with its bound port, so lock/resume restores the same endpoint.

APK delivery was verified in **dafuh@illinois.edu**, replacing the existing private file
without changing its ID/name/folder or owner-only sharing. Size: **38,562,261 bytes**;
SHA-256: `d4d4b3b7cb4a9128f667c67fd2f4d70026be6bccbe19f8f4e221b7c96a8d93f8`.
The local upload manifest is marked uploaded with verification time. See
`PERSONAL_HUB_ANDROID_DISTRIBUTION.md` for the unchanged download link.

## Android pairing feedback — November 27, 2026

Companion 0.4.1 (versionCode 5) adds a dedicated pairing card with nearby instructions,
immediate progress, a specific result and accessible live announcements. Pairing hides the
keyboard and brings feedback into view. Errors remain beside the button for retry instead
of relying on the general status above the long history/settings page. Other operations
and source changes are disabled while pairing. Pasting alone does not start a connection.

The full bounded enrollment, HTTPS origin, fingerprint/token formats and source identity
are validated before pairing. Feedback distinguishes malformed input, another source,
PC loopback addresses, expired/used tokens, rate limits, pause, TLS verification, timeout
and reachability without displaying raw exceptions or secrets. Pinned TLS, private-network
validation, response limits and encrypted source-specific credential storage remain in place.
Successful pairing does not enable transfers automatically or modify queued readings.

Build validation: `scripts/build_android_steps.ps1` passed **29 JVM tests**, lint with
**0 errors / 41 advisory warnings**, APK assembly and signature verification. The first
full emulator run stalled in the existing travel service test after five passing cases;
it was stopped rather than treated as successful. A subsequent 2 GB emulator run passed
the real settings/error case before Android's low-memory killer stopped its process. With
a 4 GB read-only test emulator, **all 3 focused pairing UI tests passed**, covering explicit
submission, visible progress/success, visible connection failure, retry and actual malformed
input handling. The synthetic Compose preview was rendered and inspected. The broader
travel/device suite remains incomplete for this update; physical phone delivery remains a
separate manual check.

An additional **real pinned-TLS emulator/desktop pairing test passed** against a temporary
Hub root: a changed certificate pin was rejected before enrollment, valid pairing saved an
encrypted source-scoped credential, an authenticated batch succeeded, and reuse of the
single-use token returned the specific expired/used feedback without replacing the saved
connection. No real phone readings, sources or credentials were used.

APK publication was verified in `dafuh@illinois.edu`: the existing file ID/name/folder and
owner-only sharing were preserved, with a read-back size of **38,529,489 bytes** and local
SHA-256 `e8760c61dc45243919b8bd34763777faebe16fc3bfb13ac529d1edaa6b4b9024`.
`dist/android/drive-upload.json` is marked uploaded with its verification time. See
`PERSONAL_HUB_ANDROID_DISTRIBUTION.md` for the stable download link. Repository Ruff,
documentation consistency and `git diff --check` passed.

## Snapshot consumer LAN receiver correction — November 26, 2026

Follow-up diagnosis reproduced the misleading pause/unlock error with an unlocked Hub,
active network refresh and the Snapshot consumer role. Receiver gating incorrectly reused
the provider-request pause, which includes the consumer role's outbound provider restriction.
The LAN receiver now uses the explicit network-refresh pause plus lock/closed state. Consumer
provider access remains blocked; separately approved incoming phone metrics can be received
without changing the sync role. Network pause and lock retain their receiver restrictions.

The regression first failed on receiver startup with the reported message, then passed
with real TLS pairing and a committed step record in consumer mode. It also checks pause,
lock and restart while retaining the consumer role and provider restriction. No Windows
network profile, firewall rule, sync setting or Android code was changed.
Receiver, sync and Metrics UI regressions passed **42 tests**. Repository Ruff formatting
and lint, documentation consistency and `git diff --check` passed.

## LAN receiver setup guidance — November 26, 2026

Metrics now lists active private IPv4 interfaces by name, supports explicit address selection
and local address refresh, and explains that loopback pairing cannot reach a phone. The
receiver still starts only on explicit request, with manual IP entry available. Restarting
clears the displayed pairing string; failed starts do not retry every five seconds.
Startup errors safely distinguish occupied ports, unavailable addresses, denied port access,
missing network components and secure identity/vault failures. Existing permissions, pinned
TLS, token expiry, private binding rules and pause/lock behavior are preserved.

Validation: receiver and Metrics UI regressions passed **26 tests**; metric repository and
architecture/isolation checks passed **39 tests**. Repository Ruff formatting/lint,
documentation consistency and `git diff --check` passed. An isolated Windows production
DPAPI/TLS startup also reached Receiving. The screenshot's generic failure did not reveal
its original cause; actual phone-to-PC delivery still requires both devices on the same LAN
and a fresh pairing string using the PC's LAN address. No Android changes were made.

## Android app screen time — November 26, 2026

Personal Hub Companion 0.4.0 (versionCode 4) adds separate opt-in app usage recording
through Android Usage access. The phone shows daily totals, per-app durations and the
last 30 days, with independent pause/resume and confirmed deletion. A private Room
database commits daily totals and the collector checkpoint together; permission loss,
screen-off/lock, app/activity changes, shutdown, clock reversal and stale event history
have explicit handling. The existing periodic worker collects without adding a service.
Phone screen time remains local, excluded from steps/travel transfer, Windows screen
time, Drive, shared sync and Android backup. See `PERSONAL_HUB_ANDROID_SCREEN_TIME.md`.

Validation: `scripts/build_android_steps.ps1` passed **23 Kotlin JVM tests**, lint
(0 errors, 41 advisory warnings) and APK assembly. The final `:app:connectedDebugAndroidTest`
run passed **21 emulator cases**, with the existing optional paired LAN transport case
skipped. New cases cover consent, revocation, pause/resume, database reopening, atomic
retry, failed-query pause, deletion, retention and rendered day navigation. **9 desktop
isolation/boundary tests**, Ruff format/lint, documentation consistency, import isolation
and whitespace checks passed. APK signature verification passed. No full desktop suite,
physical-phone battery/accuracy, real Usage access consent workflow or Windows rebuild
is claimed for this Android change.

Published the 38,904,288-byte APK by replacing the existing private school Drive file.
Readback verified the stable name, ID, parent folder and byte size, with owner-only
permissions preserved. `dist/android/drive-upload.json` is marked `uploaded` with a
verification timestamp. Local APK SHA-256:
`1d566ca88bd5811466f060b01d5519f92d4a8b04c8a4cb0ca250297e3eb844c0`.
The [existing download link](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk)
is unchanged.

## APK download folder — November 24, 2026

Created the private **Personal Hub APK Updates** Drive folder under the verified
`dafuh@illinois.edu` account and uploaded `PersonalHubCompanion-latest.apk` (0.3.0,
versionCode 3). Folder/file readback confirms the school account owns the folder, the APK
is inside it, it is downloadable and not shared, and its size matches 38,652,032 local bytes.
The local SHA-256 is recorded in `PERSONAL_HUB_ANDROID_DISTRIBUTION.md`.

The stable destination is in `packaging/android-drive-publication.json`. The Android build
now generates an upload manifest with actual version, size and SHA-256. `AGENTS.md` requires
future Codex Android updates to replace this same Drive file through the verified account
and check metadata before completion, preserving the download link and private sharing.
No Drive credential, scheduled watcher or app runtime dependency was added. The build script
prepares publication; the connected Drive tool performs the upload during the Codex task.

Validation: the updated build script completed with JVM tests, lint and APK assembly passing;
its generated manifest matches the uploaded file. Documentation and whitespace checks passed.

## Android location recording and daily/weekly maps — November 24, 2026

Personal Hub Companion 0.3.0 adds separately enabled location recording alongside steps.
A visible-start location foreground service saves bounded, timestamped fixes to a private
Room queue, with pause, approximate/precise permission handling, accuracy/jitter filtering,
phone-history deletion, and a separate upload consent switch. Recording never starts at boot.
Sharing is checked before each batch; deleting phone travel or forgetting the connection
also disables travel uploads. Existing step/Health Connect histories and identities remain.

Windows **Logging → Metrics → Travel history** offers day and Monday–Sunday review,
an offline coordinate preview, explicitly loaded MapLibre/OpenFreeMap street maps, exact
sample details and explicit GeoJSON export. Gaps, session changes, midnight, poor accuracy,
implausible jumps and dateline crossings break route lines. Display timezone/DST boundaries
do not rewrite stored UTC samples. Schema 20 adds separate permission/history tables with
90-day default retention, explicit period deletion and opaque replay suppression. Location
history is in private backups/local JSON export and excluded from shared sync and relay.
Mask/lock clears coordinates and maps; network pause and shutdown stop map requests.

The existing pinned HTTPS receiver adds `/v1/locations/batches` with separate device
approval. Android `.phlocations` encryption uses domain-separated Scrypt/AES-GCM and a
shared Python/Kotlin fixture. An emulator paired with a temporary PC receiver, uploaded a
synthetic location through the production Android TLS client, then exported it encrypted;
PC decryption/re-import reported unchanged rather than duplicating that sample.

Validation: **414 fast core tests passed**, excluding the already documented browser
extension JavaScript wrapper and ten normal slow tests (11 deselected). Its unrelated
missing connection mocks still fail when included; no full-suite pass is claimed. The
browser migration test now checks actual database integrity after schema migration instead
of hard-coding schema 19. **8 distinct relevant desktop UI cases**, **3 route-renderer Node
tests**, **13 Kotlin JVM tests**, and **14 regular Android emulator cases** passed, plus
the separately configured Android-to-PC transport case. The optional transport test is
skipped in ordinary device runs without its private receiver fixture. An initial emulator
runner process exited before completing; the isolated recorder check and complete rerun
passed. New privacy/shutdown paths and rendered screens were checked again after changes.

Android lint passed with no errors (advisory style/dependency/deprecation warnings remain).
Ruff, documentation consistency, import isolation and whitespace checks passed. Synthetic
phone controls, native offline review and online two-day street-map overlays were rendered
and visually inspected. A new Windows executable was built, passed packaged import-boundary
inspection and its `--help` entry-point smoke; archive inspection confirms the current map
script and location modules. Android debug APK signature verification passed.

Artifacts: `dist/android/PersonalHubCompanion-debug.apk` (also the Steps alias) and
`dist/travel-history/PersonalHub.exe`. Setup, wire bounds and detailed acceptance are in
`PERSONAL_HUB_LOCATION_HISTORY.md`. These are development builds. Physical GPS accuracy,
screen-off/all-day battery behavior, actual permission revocation and a signed installer
release remain manual gates. No real phone route, installed-profile migration, Authenticode
release, full Windows UI suite or new installer lifecycle acceptance is claimed.

## Android phone step counter — November 23, 2026

Personal Hub Steps 0.2.0 extends the existing Android companion with opt-in direct phone
step counting, an ongoing health foreground service, today's count, recent recorded days
and pending transfer status. The cumulative sensor baseline and daily revisions commit
together in Room; retries, resets, reboots and pause/resume cannot import a pre-session
counter as new steps. Phone and Health Connect retain separate histories, identities and
paired credentials. The version 1 database migration preserves existing Health Connect
records. Android totals use the existing Windows Metrics receiver and encrypted snapshot
imports, including primary-source summaries and duplicate-safe daily replacements.

Added a checksum-pinned Gradle wrapper, `scripts/build_android_steps.ps1`, and
`PERSONAL_HUB_ANDROID_STEPS.md` with installation, transfer and accuracy instructions.
Build outputs and SDK/signing configuration remain outside version control.

Validation: **9 JVM tests passed**, **11 Android instrumentation tests passed** on the
Pixel 10 Android 17 emulator, and **42 desktop tests passed** (metrics, receiver, isolation,
boundaries and Metrics UI). Android cases cover durable revisions/checkpoints, midnight,
pause/reboot, migration, source separation, permission denial, offline queues, late
acknowledgments and rendered dashboard/settings. Corrected a legacy instrumentation setup
method's non-Unit return and updated Android test dependencies for emulator compatibility.
Android lint passed with **0 errors and 25 advisory warnings**; Ruff format/lint,
documentation consistency, import isolation and whitespace checks passed. APK debug
signature verification passed. The dashboard was rendered with synthetic step values
and visually inspected; both screen tests also passed in a separate preview capture run.

These are synthetic sensor/emulator and deterministic receiver checks. Physical walking,
screen-off/manufacturer battery behavior, real Health Connect consent and phone-to-PC LAN
acceptance remain manual checks. A public release still needs private release signing.
No full desktop suite, Windows installer rebuild or physical-device accuracy claim is made.

## Daily and weekly usage charts — November 22, 2026

Daily overview and Weekly review now include separate native app screen-time and website-time
charts with **Pie** / **Bar** display choices and individual-item / category grouping. Full
summaries are grouped before choosing up to eight displayed segments; when needed, seven
largest groups and an Other remainder account for every recorded second. Legends include
full names, exact durations and percentage shares. Aliases and category overrides apply.
Bar lengths use the largest segment as their scale; displayed shares use the separate total.

Daily charts follow the selected local day and its existing usage-card visibility preference.
Weekly charts follow Monday–Sunday review dates and the existing local review refresh policy.
App/site durations remain separate. Date changes clear the previous chart before loading;
masking, lock and load failures clear the charts, raw presentation data and accessible legends.
Empty periods show No recorded usage. Cards stack on narrow/large-text layouts; pie/bar and
grouping choices survive date navigation. Native painting needs no new dependency, schema,
network request, persisted chart data or recording permission.

Validation: **390 fast core tests passed**, including five new chart-projection cases. The
existing browser extension JavaScript wrapper was excluded along with the ten normal slow
cases (**11 deselected**); its previously documented missing connection mocks remain outside
this change. **11 distinct relevant UI cases passed**: three new chart/rendering/integration
cases, four existing Weekly review cases and four existing Daily overview cases. The chart
widget case was rerun after adding font-change handling and layout geometry checks. Coverage
includes remainder totals, category grouping before truncation, aliases, selected daily/weekly
dates, DST clipping, empty periods, visibility settings, storage failure, mask/lock clearing,
both paint styles and 175% text/narrow layouts. Synthetic daily pie and weekly bar views were
rendered and visually inspected. Ruff format/lint, documentation consistency, import isolation
and whitespace checks passed. No full-suite, installer rebuild or native Narrator/DPI acceptance
is claimed; those remain release checks.

## App and website categories — November 22, 2026

Screen time now assigns bundled local categories to common executable basenames and
hostnames, leaving unknown items Uncategorized. Exact saved user rules take priority.
Selecting an app/site row and choosing **Change selected app category** / **Change selected
website category**, or activating the row, opens its alias/category editor. Users can choose
a built-in category, enter a custom category, explicitly choose Uncategorized, or restore
the automatic category while preserving the alias. Changes apply immediately to historical
totals and category filters without rewriting observations or interrupting recording.
Selection follows the app/hostname when periodic refreshes reorder rows. Website overrides
apply to exact hostnames across browsers; bundled defaults may cover subdomains.

No AI, network lookup, new collection scope or schema migration is required. Category rules
remain in the existing device-local recording settings, participate in backup/restore and
explicit export, and stay outside shared sync and provider relay. Masking/lock clears and
disables the editors. Existing saved rules remain compatible.

Validation: **27 category core tests** and **6 category UI tests** passed, with **2 additional
UI checks** confirming recording continuity during edit/reset. The broader fast core run
passed **385 tests** with the existing JavaScript wrapper case excluded (11 deselected in
total); a separate metrics/architecture run passed **15 tests**. The first core run exposed
a missing declared `aiohttp` dependency; installing it resolved all six metrics receiver
setup errors. The unchanged browser extension JavaScript test harness still fails because
it does not mock `runtime.onConnect` / popup `runtime.connect` required by extension 0.1.8.
Three existing browser/settings UI regression cases passed in a fresh batch; the superseded
combined run was stopped after its remaining cases passed separately. The category rerun
also corrected an order-dependent assertion by comparing immutable observations by UUID.
No full-suite pass is claimed. Ruff format/lint, documentation consistency and whitespace
checks passed. App and website category editors were rendered with synthetic records and
visually inspected. Packaged Windows/Narrator acceptance and installer rebuild are not
claimed by these tests.

## Browser daily distribution and focused-site time — November 15, 2026

Extension 0.1.6 adds a daily proportional bar with hostname/share/duration legend,
top-eight sites plus a complete Other subtotal, total saved time and a focused-site
daily-duration card. The toolbar replaces REC with compact saved daily time when a
recent matching checkpoint and current-site total are available; existing WAIT/OFF/!
states and older-helper fallback remain. Hub supplies saved totals in its configured
timezone, including DST and midnight clipping, through the existing local lease/helper.
No new permissions, network calls or database migration are introduced.

Usage responses are bounded and validated, live only in extension memory, and clear
on site changes, ineligible samples, idle, focus loss, disconnect and stale responses.
Privacy masking scrubs the lease immediately, hides browser usage on the next heartbeat
and continues collection. Session lock still revokes recording. Existing unrelated
startup/indicator work in this checkout was preserved.

Validation: `node --test tests/browser_time_extension.test.cjs` passed **18 tests**;
`python -m pytest tests/test_browser_time.py tests/ui/test_browser_time_ui.py -q`
passed **22 tests**. Ruff lint/format, documentation consistency and whitespace checks
passed. Populated and empty popup layouts were rendered in Qt WebEngine with synthetic
data and visually inspected; populated rendering and an eight-site, long-hostname layout
at 600 pixels tall reported no horizontal overflow. An additional full `-Lane all` run
showed no failures before it was stopped during the much slower unrelated desktop cases;
no full-suite pass is claimed for this change.
Actual Chrome/Edge/Brave toolbar, Narrator and updated packaged-runtime acceptance remain
manual checks in the release runbook. Rebuild/update Hub and the helper, re-export/reload
the extension and restart Hub to activate this feature in an existing installation.

## Automatic recording at launch — November 15, 2026

App and browser recording now start with Hub on Windows by default. Separate visible
**Start recording when Hub opens** and **Start browser recording when Hub opens** controls
save immediately and independently. Explicit saved false values remain false; invalid
settings do not start collection. Startup controls affect future launches, while Pause
controls the current session. Browser extension enablement/permissions are still required;
lock and restore do not restart browser collection. Settings remain local and outside sync.

Enabled and saved the app startup choice in the running Hub through its UI. A read-only
check confirmed app startup is true and browser startup has no explicit opt-out, so the
updated app will start both next launch. The running process still has its older UI;
restart loads the new browser startup control and the immediate-save app control.

Validation: **25 core browser/screen-time cases passed**, **4 new UI startup/save-error
cases passed**, and **3 existing UI consent, masking, restore and browser cases passed**.
UI tests now substitute a fake foreground observer before startup, including the general
UI fixtures, to keep automatic collection offline and deterministic. This is not a full
UI or installer acceptance run.

## Native API permission refresh — November 15, 2026

Diagnosed Brave's live worker reporting `typeof chrome.runtime.connectNative` as undefined
while its nativeMessaging permission was granted. Per-user registration and direct framed
helper startup were valid. Extension 0.1.5 detects this state and reloads its worker once;
a persistent pending flag prevents loops and permits fixed recovery guidance if the API
remains missing. Permission and both collection consent gates are preserved.

All **14 offline JavaScript tests passed**, including first-grant context refresh, reload
loop prevention, recovery with the API available, and no reload/access on denied permission.
Updated the user's existing exported extension in place and reloaded it in Brave; Enable
connected successfully. An older helper was separately identified by its legacy response.
Rebuilt the helper with `python -m PyInstaller --clean --noconfirm --distpath
.benchmark-data/browser-native-repair/dist --workpath .benchmark-data/browser-native-repair/build
packaging/personal-hub-browser-host.spec`, retained the old binary in the ignored repair
folder, and replaced the registered dist helper while the extension was paused. Build
analysis contains zero Assistant and PySide6 module entries. Re-enabled in Brave and
observed the green REC toolbar badge and “Recording — Hub confirmed saved site time”
on the Chrome Developers native-messaging documentation page. This verifies a real Brave
connection and checkpoint acknowledgement; Chrome/Edge acceptance remains separate.

## Browser toolbar icon — November 15, 2026

Extension 0.1.4 adds a native toolbar icon drawn at 16 and 32 pixels. Its browser-window
outline contains a green recording dot, amber waiting clock, gray pause bars or red
error mark, alongside the existing REC/WAIT/OFF/! badge and hover status. It uses the
same confirmed-save state and no additional permissions, files or helper protocol.
All 12 offline extension tests pass, including icon rendering dispatch at both sizes
and the green confirmation state. Installed-browser rendering remains a manual check.
Re-export and reload the extension to replace the generic icon.

## Background recording indicators — November 15, 2026

Added independent app/site tray marks, readable status and last-save times, browser
start/pause and review controls, and toolbar REC/WAIT/OFF/error badges with popup and
hover guidance. Recording confirmation follows successful interval persistence. Native
responses distinguish idle, focus, ineligible and waiting states; a short-lived local
lease holds a digest of the confirmed identity and its checkpoint timestamp. No identity
is returned to the extension or shown in tray/status text. Consent, lock, privacy and
local-only boundaries remain in place. See the Browser time and Screen time guides.

Validation: `python -m pytest tests/test_browser_time.py tests/test_screen_time.py -q`
passed **25 cases**; `node --test tests/browser_time_extension.test.cjs` passed **12 cases**.
Ruff lint/format, documentation consistency and scoped whitespace checks passed. Desktop
coverage includes independent tray controls, save confirmation, lock/masking and storage
failure. Initial lock-label failures exposed an ordering issue; the corrected case passed.
The final `python -m pytest tests/ui/test_screen_time_ui.py tests/ui/test_browser_time_ui.py -q`
batch passed **7 cases**. Native Windows tray rendering and installed Chrome/Edge/Brave
helper checks remain manual release acceptance. No executable or installer rebuild is
claimed for this source change.


## Weekly review — November 13, 2026

Implemented **Logging > Weekly review**, described in `PERSONAL_HUB_WEEKLY_REVIEW.md`.
Monday–Sunday navigation uses the selected IANA timezone; This week follows local rollover,
historical browsing remains selected, and each of seven days opens Daily overview.
Accomplishments retain snapshots and full counts independently of paginated details, with
undone completions excluded. Entered duration, saved timer duration, app time and site time
remain visibly separate. Selected metrics use primary sources and configured aggregation,
preserving missing/zero semantics and recorded reporting dates.

Weekly writing uses ordinary Monday-dated Reflection records and existing autosave, limits,
backup/export/restore, deletion and separately opted-in reflection sync. Existing daily
writing is selected only by explicit choice. Failed saves guard navigation; mask/lock clear
review details and visible writing and preserve an unsaved draft for recovery. The page
refreshes local data once a minute while visible; inactive weekly history is not queried
during ordinary dashboard/task refresh. No new schema, collector, provider scope, AI or
runtime dependency was added. Existing pending changes were retained.

Validation on this Windows workspace:

- `python -m pytest tests/test_weekly_review.py -q`: **9 passed**.
- `python -m pytest tests --ignore=tests/ui -q`: **365 passed**.
- `python -m pytest tests/ui/test_weekly_review_ui.py -xq`: **4 passed**; all four also pass
  in the final isolated full-UI sweep, including the hidden-history query guard.
- **136 distinct current UI cases passed** across an isolated-process sweep and one corrected
  rerun. The sweep passed 135 and found an obsolete Home-hidden-description assertion from
  pending orientation work; aligned it with the implemented visible wrapping guidance, and
  its focused rerun passed. The final collected inventory matches the swept 136 cases.
  An earlier combined Logging/window run was stopped because accumulated Qt styling caused
  excessive runtime; the isolated sweep covers its full collection.
- Repository Ruff lint/format, documentation consistency, import/Assistant isolation and
  Git whitespace checks pass. The import probe finds no Qt before explicit desktop launch.
- Accelerated bounded-growth reliability passes **168 virtual hours and six restarts**;
  this is not a real 24-hour soak.
- Synthetic wide and 720×460/175%-text/high-contrast previews were rendered and visually
  inspected. A section-order issue was corrected before final package verification.
- Clean PyInstaller desktop/helper builds and Inno Setup preview installer compilation
  pass. Desktop archive/analysis inspection passes with no forbidden dependencies or missing
  required prefixes. Embedded-code checks verify the weekly projection, page, final section
  order, local refresh and inactive-history guard; packaged CLI startup succeeds. The helper
  excludes Qt and Assistant modules.

Ignored evidence, per-case logs, previews and unsigned candidates are under
`.benchmark-data/weekly-review/`. No installed-app replacement, installer lifecycle,
release signing, clean-VM, real-hour soak or manual screen-reader acceptance is claimed.

## Orientation and recovery follow-up — November 13, 2026

Reviewed the current desktop and UI tests across the main Tracking/Logging journeys.
Restored visible page guidance, added a visible mode explanation, separated message health
from category results with direct Sources recovery, made Inbox panes/actions responsive,
counted actionable source problems, and added a top Settings save action and clearer
preference/backup headings. Compact/large-text task forms now give fields full width;
shorter timer labels remove minimum-window overflow. Existing workflows, preferences,
privacy/lock, local data, permissions and external actions retain their boundaries.

Validation: **365 core tests and 76 distinct relevant UI cases passed**, including corrected
reruns and five new orientation cases. Ruff formatting/lint, documentation consistency,
startup import isolation and diff whitespace passed. See
`PERSONAL_HUB_ORIENTATION_REVIEW.md` for findings, exact coverage and initial failures/fixes.
Synthetic offscreen previews include 720×460 at 175% text/high contrast and visible focus.
Native Windows DPI/visual checks, Narrator/another screen reader, first-time-user sessions
and live-provider review remain pending. No build or release acceptance is claimed.

## Brave native connection repair — November 12, 2026

Corrected Brave-only registration: Windows Chromium's native-host launcher looks under the
Google/Chrome registry key, so setup now writes that compatibility key alongside the Brave
key without expanding extension/browser grants. Repaired an existing registration and
observed a running native host and fresh eligible Brave samples (without logging hostnames).
Extension 0.1.2 classifies native connection failures with fixed safe messages. Hub recording
status explains missing extension, inactive browser, idle and ineligible-site conditions.
Focused browser/app core tests: **24 passed**. Node extension suite: **9 passed**.
A packaged-terminal diagnostic initially read an old Windows-virtualized LocalCache
copy mixed with journals from the actual app-data directory, producing a false corruption
report. A normal-desktop diagnostic then verified the actual database: integrity OK,
schema 19, and saved Brave intervals. Its SQLite backup also passed Hub validation.
No recovery was applied and the live database was not replaced. Future local diagnostics
must compare the resolved database location with the actual running app's file handles
before performing recovery. Browser/screen-time UI regressions: **5 passed**.
The desktop executable and unsigned installer were rebuilt; package dependency checks and
embedded compatibility-registration/extension-0.1.2 asset checks passed. The existing working
Brave native helper was retained because the live extension held its executable open; its
protocol did not change. Hub was reopened normally, with browser recording left paused for
the user to start explicitly.


## Brave browser screen time — November 12, 2026

Added Brave to browser usage contracts, foreground process matching (brave.exe), latest-sample
cleanup, per-user native host registration and installer uninstall cleanup. Extension 0.1.1
uses Brave's worker detection API with a device-local explicit Browser choice as a fallback.
Changing that choice reconnects safely, including when a prior connection disconnects late.
Hub setup and the user/privacy/release guides now include Brave. Existing schema 19 stores
Brave records without migration; consent, exclusions, masking, retention and local-only data
boundaries continue to apply.

Validation: browser/app core and UI batch **26 passed**; final browser UI **2 passed**;
Node extension suite **8 passed**; final browser core rerun **14 passed**. Clean PyInstaller
helper and desktop builds and the unsigned Inno installer compilation passed. Package
boundary checks passed; Brave contract/registration code and all four extension assets
were checked inside the executable. The helper rejects an invalid caller without output
and excludes Qt/Assistant modules. Changed Python files pass Ruff, repository format check,
documentation consistency, import isolation and whitespace checks pass. Repository-wide
Ruff currently reports an unrelated unused QDoubleSpinBox import in places_page.py from
other pending work. Live Brave extension/native-host installation and signed release
acceptance remain manual; no recording or user browser registration was enabled here.


## Browser site screen time — November 10, 2026

Implemented optional Windows Chrome/Edge hostname tracking in
`PERSONAL_HUB_BROWSER_TIME.md`: separately enabled extension permissions and Hub recording,
allowlisted native-messaging helper, foreground/idle checks, expiring Hub lease, bounded
latest-sample mailboxes, strict hostname-only contracts and schema 19 history. Screen time
includes setup/disconnect, site/category totals, aliases, exclusions, bounded interval review,
seven-day trend, shared date selection, separate deletion and optional Daily overview subtotal.
App and site time are explicitly overlapping. Masking hides details; Hub lock, restore and
shutdown revoke recording. Settings changes rotate leases immediately; deletion freezes
collection during its preview. Disconnect also revokes already-open native connections.
Backup/restore/export include history; shared-folder sync, relay, Metrics and logs exclude it.
Existing uncommitted app screen-time and task-timer work was preserved.

Validation:

- `python -m pytest tests --ignore=tests/ui -q`: **341 passed** before the final native
  disconnect test was added; the final browser-focused rerun passed **11 tests**.
- `python -m pytest tests/test_browser_time.py tests/test_screen_time.py -q`:
  **18 passed** before that last extra regression.
- `node --test tests/browser_time_extension.test.cjs`: **4 passed** (also invoked by pytest).
- Screen-time/browser/Logging/window UI batch: **24 passed**.
- Final `tests/ui/test_browser_time_ui.py`: **1 passed**, including consent, lease rotation,
  lock/masking, alias/category, deletion, and 720×460 layout without horizontal scrolling.
- Native helper built successfully; packaged code includes registration revocation, rejects
  an invalid caller silently, and contains no Qt or Assistant modules.
- Clean desktop PyInstaller build and package archive/analysis boundary verification passed.
  All four packaged extension files exactly match source; final packaged native registration
  revocation and settings lease-rotation code were inspected after clearing an earlier cache.
- Inno Setup compiled the unsigned installer with both PersonalHub.exe and
  PersonalHubBrowserHost.exe. No installer execution, signing or live-browser acceptance claimed.
- App import isolation, repository Ruff lint/format, documentation and whitespace checks pass.

Live browser permission/native-host installation, actual OS lock/sleep transitions, signed
installer lifecycle, store publication and manual accessibility acceptance remain separate
release checks. No browser was installed/configured or private browsing recorded by this work.


## Screen time — November 9, 2026

Implemented the Windows desktop screen-time extension in `PERSONAL_HUB_SCREEN_TIME.md`:
explicit start/pause and startup opt-in, tray controls, five-second foreground executable
sampling, configurable idle threshold, exact app exclusions, clock/sleep/lock gaps and durable
checkpoints. Logging > Screen time provides full date-range totals, categories and aliases,
filtering, bounded interval review and timeline, seven-day values, and an optional Daily
overview summary. Schema 18 preserves concurrent schema 17 focus-session changes. History
participates in backup/restore/export and explicit preview/confirmed deletion, remains
separate from Activity durations and is excluded from sync, relay and operational logs.

Focused validation: `python -m pytest tests/test_screen_time.py tests/ui/test_screen_time_ui.py -q`
passed **11 tests**. `python -m pytest tests/test_screen_time.py tests/test_metrics.py -q`
passed **34 tests**. The first broad core run passed 326 tests and found the old hard-coded
schema-16 migration expectation; updating it to CURRENT_SCHEMA_VERSION passes the focused
rerun. Final validation:

- `python -m pytest tests --ignore=tests/ui -q`: **331 passed**.
- `python -m pytest tests/ui/test_application.py tests/ui/test_metrics_ui.py -q`:
  **16 passed**, one existing QDateTime deprecation warning.
- `python -m pytest tests/ui/test_screen_time_ui.py -q`: **3 passed**; the combined
  screen-time core/UI rerun passed **11 tests**.
- The initial combined Logging/window/screen-time run passed 20 cases and found two
  navigation regressions in its loaded code (Screen time preceding Daily overview, and
  the former 12-page expectation). The final Logging route appends Screen time and the
  window test expects the new route. All six window tests pass in the final rerun;
  the corrected Logging keyboard case and navigation construction pass their two-test
  rerun. Together with the other 13 passing Logging cases this covers **39 distinct UI
  cases** across the four affected areas, including the new Screen time tests.
- After the final index/contract adjustments, `python -m pytest tests/test_screen_time.py -q`:
  **8 passed**.

Ruff check/format,
documentation consistency, import/Assistant isolation and whitespace checks pass. A native
Windows observer sample succeeded without persisting or printing application identity.
Wide and narrow offscreen layouts were rendered with synthetic usage records; generated
evidence remains ignored in `.benchmark-data`.

Android and iOS collection remain deferred. Browser-domain deferral is superseded by
the November 10 Chrome/Edge extension in `PERSONAL_HUB_BROWSER_TIME.md`. Actual Windows
lock/sleep observation, long passive use, packaged tray/startup behavior, screen-reader
acceptance, installer building/signing and clean-VM release checks remain manual release
work. Automated fake-collector workflows do not claim those outcomes.

Updated November 4, 2026. The current implementation baseline is complete for now, and
feature updates can continue without treating release evidence as a blocker. External release
checks remain pending and should be revisited when release readiness is the focus. The
authoritative product and technical specification is
`PERSONAL_HUB_IMPLEMENTATION_PLAN.md`. This record separates implemented, deterministic
acceptance evidence from release evidence that needs real provider accounts, private signing
material, assistive-technology users, a clean Windows VM, or elapsed wall-clock time.

## Readable history and detail views — November 6, 2026

Mini calendar follow-up: selected-day events and tasks now share the wrapping title/context
row presentation, with explicit all-day or local-time labels. Up to four entries appear in a
bounded list; an overflow action opens the full day. Refresh preserves unchanged rows and
keyboard selection. Thirteen focused Home calendar, dashboard integration, and accessibility
cases passed in isolated processes, including populated narrow/large-text layouts, timezone
conversion, privacy, overflow, and empty states. Dark, light, and high-contrast previews were
rendered and inspected. Ruff, documentation consistency, and diff whitespace checks passed.

Reviewed desktop text-heavy surfaces. Activity and Reflection history, Home widget lists,
Calendar agenda, watchlists, sources, diagnostics, saved places, and visit history now use
wrapping rows with clearer titles and context. Daily overview and selected daily metrics
use responsive summary cards. Activity and place notes use labeled, selectable detail
views; message bodies retain inert plain text with more line spacing. Metrics separates
daily values and bounded measurement records into labeled, copyable tables, and groups
transfer controls by purpose. Existing Tasks, Inbox, and News card layouts are preserved.

Presentation changes retain record identities, keyboard actions, filters, pagination,
privacy masking, lock, and external-content escaping. No schema, provider permissions,
data retention, or network behavior changes are included in this presentation update.

Validation: all 309 non-UI tests passed with `python -m pytest tests --ignore=tests/ui -q`.
All 117 collected UI cases passed in fresh pytest processes with three concurrent workers;
combined runs were replaced because accumulated Qt global styling caused excessive runtime.
The four added UI cases cover wrapping and long identifiers, literal external markup,
Logging privacy clearing, and exact metric records/copying. Repository-wide Ruff formatting
and lint, documentation consistency, and `git diff --check` passed. Rendered previews were
inspected in dark, light, narrow, and high-contrast layouts, including daily cards and metrics
tables. Preview images and per-case results remain in ignored `.benchmark-data/`.

## Charcoal and mint desktop presentation — November 4, 2026

Implemented the reviewed dashboard style in the native desktop application: charcoal
surfaces, mint accents, consistent cards and controls, and scalable line icons. Removed
generic page subtitles and decorative writing prompts. Home now shows exact local counts
for open tasks, unread alerts, and today's Logging entries; these are masked during privacy
mode and lock. Default widget positions prioritize due tasks and Agenda. Existing saved
layouts remain intact, and **Customize dashboard** retains widget, layout, and appearance
actions. Watchlists uses an explicit **Add watch** disclosure with keyboard editing.
The legacy `navy` preset key now selects **Charcoal / Mint**, preserving stored preferences
and custom overrides. Light, sage, custom colors, high contrast, reduced motion, and large
text remain supported. No schema, provider permission, or application boundary changed.

Validation covered all 112 collected UI tests in fresh-process file batches and corrected
targeted reruns: **110 passed**, with two existing Places failures. The non-UI suite reported
**275 passed and two existing failures**. All four remaining failures reproduce against the
saved pre-change UI: source-pause ordering, the packaging entry-path assertion, Places pause
copy, and Places renderer resume. Those unrelated behaviors were left unchanged. Fixed
restyle regressions include parentless status-label flashes, compact high-contrast styling,
dashboard default-order assertions, and keyboard focus when opening the watch editor. A
backdated Logging fixture now supplies a matching creation date rather than depending on
the current date.

Ruff format/lint (183 files), documentation consistency, startup import isolation, and Git
whitespace checks passed. Synthetic offline screenshots were reviewed across ten primary
views, light/sage/custom themes, and 720×460 at 175% text/high contrast, including focused
task saving. Evidence is local under ignored `.benchmark-data/style-implementation/`.
No build, live-provider, native DPI, or assistive-technology acceptance is claimed for this
presentation update.

## Desktop motion and action overview — November 2, 2026

The action inventory in `PERSONAL_HUB_USABILITY_REVIEW.md` now covers Home, Calendar, Tasks,
Watchlists/news, Inbox/messages, Sources, Settings, Tracking/Logging, and tray actions. Added
short eased transitions for Calendar view changes, the Inbox Alerts/Messages switch, the
Calendar **Calendars** disclosure, and the Tasks **Filters** disclosure. Existing page fades
and Home dashboard geometry transitions remain in place. The Settings reduced-motion control
cancels these transitions immediately and keeps later view/disclosure changes immediate.
Mutations, privacy controls, connection work, refresh, and data-management outcomes remain
immediate. No storage, provider permission, network, or Local Assistant boundary changed.

Automated UI tests and native assistive-technology review were not run for this motion update;
the existing manual accessibility release gate remains pending.

## Online Places map — October 29, 2026

Implemented **Logging → Places** with a worldwide MapLibre/OpenFreeMap map, clustered pins,
click-to-add and coordinate navigation, saved home/last view, and local place/visit history.
Places support notes, categories, favorites, editing, local search and visited/wanted filters.
Repeat visits can be backdated and deleted individually; explicitly deleting a place also
deletes its visits. Schema 15 integrates both record types with backup/restore and JSON export
while excluding them from shared-folder sync and the provider relay.

The renderer loads only when Places is visible and online. The bounded Python tile client
uses fixed HTTPS provider paths, public-address checks, redirect rejection, four workers,
response/read limits and a 32 MB memory cache. The off-the-record browser cannot make direct
network requests or read arbitrary local files. Snapshot consumer mode, network pause, masking,
lock, leaving Places, hiding to tray and shutdown stop requests; native local controls remain
available without connectivity. Restoring Places while starting hidden in the tray does not
start the renderer. No API key, geocoder, automatic location tracking or offline-area download
is used.

Validation: **277 core tests passed**, and **35 relevant UI tests passed across batches and
corrected targeted reruns** (Places, renderer boundary, window navigation, accessibility,
Logging/Daily overview and usability). Early runs exposed inconsistent initial Daily overview
navigation labels and an existing new Daily overview test calling a nonexistent controller
method; the label initialization and test's repository deletion call were corrected, and the
affected cases passed fresh-process reruns. The final Places UI rerun passed all four cases,
including the hidden-window lifecycle. This is focused UI coverage, not a complete UI-suite
run. Ruff format/lint (180 Python files), documentation consistency, import isolation and Git
whitespace checks passed.

Live hidden-window checks on the Windows Qt platform confirmed world-scale clusters,
city/campus-scale individual pins, selection and click-to-add signals, loaded tiles and no
resource failures. The map also rendered with unused Qt QML Python modules blocked, matching
the package exclusions. Native screenshots were inspected at 1200×900 and 720×460 with 175%
text/high contrast and scrolling to the visit controls. Wheel and unsigned one-file executable
builds include the map assets/license and WebEngine helper/resources. Package inspection
passes the existing forbidden-dependency boundary. Installed/signed release, graphics-driver
matrix and manual screen-reader acceptance remain external release checks. Details and bounds
are in `PERSONAL_HUB_PLACES_IMPLEMENTATION.md`.

## Daily overview — October 29, 2026

Replaced the Summary presentation with **Logging → Daily overview**, retaining its saved
route and per-mode page memory. It is the initial Logging landing page and combines a
selected local day's completed tasks, manual progress, full totals, explicitly entered
duration, and an inline Reflection editor. Previous/next/date/Today controls support past-day
review; Today advances on refresh while historical dates remain selected. Completion
snapshots survive task edits/deletion, and corrected completions are excluded.

The editor reuses existing Reflection records, including multiple entries per date and their
links. Opening a report creates no empty entry. Autosave and pre-navigation/pre-backup flush
preserve drafts; failed saves block day changes, navigation, and quitting. Privacy masking
and lock clear the visible report and preserve unsaved writing for recovery. Existing
retention, backup, export, and reflection-sync choices apply. No screen-time tracking,
evening notification, schema migration, runtime dependency, or provider access was added.

Validation: **68 focused tests passed**: 37 core Logging/task/sync/isolation tests and all 31
tests across Logging, window navigation, accessibility, and usability UI files. The final
Logging/window-label rerun passed 15 tests; five other window cases and 11 accessibility/
usability cases passed in earlier batches. Six daily-overview regressions cover DST/local
boundaries, untruncated totals, multiple reflections and cross-page edits, failed-save/lock
recovery, text bounds, midnight rollover, pinned dates, and large-text keyboard access.
Ruff format/lint (180 files), documentation consistency, startup import isolation, and Git
whitespace checks passed. No build or complete-suite release gate is claimed for this slice.

Visual inspection used synthetic offline reports with loaded Segoe UI fonts at 1100×900 and
720×460 with 175% text/high contrast. Short lists size to their contents, the reflection editor
is reachable, and the narrow report has no horizontal overflow. This is offscreen layout
review; native assistive-technology and signed-release checks remain separate.

## Desktop usability improvements — October 28, 2026

Reviewed Home, Calendar, Tasks, Watchlists, Inbox, Sources, Settings, and both workspace
modes against the current product guidance, implementation, UI tests, and synthetic Qt
screenshots. Implemented clearer page hierarchy, Home capture shortcuts, task-filter recovery,
source next-step guidance and failure navigation, labeled conditional watch fields, required
form feedback, accurate Settings load/save states, and less Settings/Logging clutter. Compact
Calendar, Tasks, and Logging layouts scroll and reveal focused controls; task editing now
works by keyboard at 720×460 with 175% text. Outcome labels emit visible-change accessibility
announcements. Existing local-first workflows, preference formats, permissions, and data
boundaries remain unchanged. Details are in `PERSONAL_HUB_USABILITY_REVIEW.md`.

Validation: **252 core tests and all 95 collected UI tests passed**, using fresh-process UI
file batches and a final **9-test** usability/Settings persistence rerun after the last fix.
Eight focused usability tests were added. Ruff formatting (169 Python files), Ruff lint,
documentation consistency, import isolation, and Git whitespace checks passed. The UI batch
reported one existing Qt date/time constructor deprecation warning. Offscreen screenshot
inspection included normal and high-contrast layouts, minimum size, 175% text, and visible
focused task-save and Logging controls. Native Windows DPI/visual checks, Narrator and another
screen reader, and first-time-user sessions were not performed; existing manual release
checks remain pending. No build, signing, or live-provider acceptance is claimed for this slice.

## Tracking and Logging — October 28, 2026

Implemented the first-release scope in `PERSONAL_HUB_PROGRESS_AND_ACTIVITY_PLAN.md`.
Tracking and Logging have persistent mode navigation and separate remembered pages. Logging
provides Activity capture/history, local Reflection draft autosave and search, and factual
Summary breakdowns. Schema 14 preserves completion snapshots independently of task cleanup,
handles undo/recompletion and recurring identities, and migrates available completed tasks.
Manual progress never changes its linked task. Backup, export, restore, privacy masking,
session lock, explicit history deletion preview, and an optional count-only Home widget are
integrated. Activity follows enabled encrypted shared-folder sync; Reflection requires its
own device-local opt-in. Both stay outside provider APIs and the collector relay.

Implementation details, bounds, and acceptance coverage are recorded in
`PERSONAL_HUB_LOGGING_IMPLEMENTATION.md`. Visual review covered Activity, Reflection, Summary,
and a narrow writing view. Focused core, desktop, persistence/sync, and corrected dashboard
tests pass. Five pre-existing dashboard assertions were updated from obsolete size presets
to the current version-3 geometry, including real resize and restart-persistence checks.
Import isolation and accelerated seven-day reliability pass. The one-file executable and
Inno installer compile; package inspection finds no forbidden dependency. These are unsigned
development artifacts, with existing public-release gates still deferred.

Final validation for this extension:

| Check | Result |
| --- | --- |
| Complete collected test inventory | **339 passed**: 252 core tests and 87 UI tests, executed in 20 fresh-process batches. The Logging batch was rerun successfully after the final keyboard-focus correction. |
| Focused Logging/task/sync/desktop regression command | **36 passed**; subsequent final Logging UI rerun: **8 passed**. |
| Dashboard UI batches | **10 passed**, including geometry migration, direct resize, content refresh, and restart persistence. |
| Ruff format and lint | Passed for all 167 Python files. |
| Documentation consistency and Git whitespace | Passed. |
| Startup/import boundary | Passed: no Assistant imports and no Qt before explicit desktop startup. |
| Accelerated reliability | Passed: 168 virtual hours, six restarts, bounded state. This does not satisfy a 24-hour wall-clock soak. |
| Final executable and installer | PyInstaller build and Inno Setup 6.7.3 compilation passed; unsigned development artifacts only. |
| Packaged dependencies | Passed: 2,328 archive entries and 2,477 analysis entries; no forbidden dependencies. Logging contracts, persistence, UI, and coordinator modules are present. |

The monolithic Windows Qt runs were superseded by complete fresh-process batches because
the long-lived Qt process slows substantially. Core used `python -m pytest --strict-markers
tests --ignore=tests/ui -q`; every `tests/ui/test_*.py` file ran with the same strict-marker
options in a fresh process. The collected total was checked against 339, with no tests
omitted. Per-batch results and the corrected rerun are preserved locally in the ignored
`.benchmark-data/logging-test-batches/summary.json`. No live provider account or installed
user data was used. Signing, clean-VM lifecycle/coexistence, manual assistive-technology
review, and the actual wall-clock soak remain the existing release gates.

## Direct dashboard positioning and resizing — October 16, 2026

Home widgets now use persisted grid rectangles instead of move arrows and size presets.
In **Edit layout**, users can drag a heading to place a widget and resize from any edge or
corner while the multi-column grid is available. Keyboard users can focus a heading or resize
handle and use the arrow keys. Narrow windows stack widgets at full width, with vertical
resizing retained; the wide-window layout returns when the window grows. Saved version 1
dashboard layouts are migrated to the new geometry model on load. Layout preferences still
contain widget IDs and geometry only, not provider content.

Ruff formatting, Ruff lint for the changed Python modules, and `git diff --check` passed.
Automated tests and manual screen-reader review were not run for this change.

## Workspace navigation customization — October 16, 2026

Sources and Settings now sit in a fixed Management section. Workspace pages can be renamed,
reordered, and hidden; local task lists appear as shortcuts to filtered Tasks pages. The main
Calendar includes all available calendars by default. Users can add, edit, and remove named
calendar views that include selected calendars, and those views do not change the main calendar
selection. Tasks includes an explicit empty list creation action. Workspace navigation and
calendar view choices persist in Hub settings. Privacy masking replaces collection names in the
navigation and disables customization while content is masked or the Hub is locked. The focused
calendar and application test files completed with 23 passed; a window construction check passed
after a navigation initialization fix. A direct smoke check confirmed that a named view filters
to its chosen calendar and the main Calendar still shows all selected calendars. Ruff and syntax
checks passed; manual UI review was not run. The earlier full test lane reported 312 passed and
6 failed (five dashboard layout expectation failures and the now-fixed navigation initialization
failure); that full lane was not rerun after the fix.

| Phase | Status | Evidence |
| --- | --- | --- |
| 0. Boundary proof and application skeleton | Complete | Independent package, entry point, data root, database, process/mutex/startup identities, Qt shell, coexistence tests, and measured import boundary. |
| 1. Hub storage, shell, Inbox, and lifecycle | Complete | Schema migration, repositories, Hub-only encrypted vault, tray/lifecycle/network-pause/privacy behavior, Inbox/source/settings controls, diagnostics, backup/restore, and credential-free export. |
| 2. Native tasks and Today | Complete | Visual CRUD, recurrence, reminders, deterministic digest, timezone-aware Today projection, restart deduplication, and 10,000-task responsiveness coverage. |
| 3. Calendar | Complete at deterministic source gate | Read-only Google and Outlook adapters, PKCE/vault isolation, bounded multi-account refresh, cached states, Month/Day/Week/Agenda views with an hourly Week grid, and Today projection. Live-account acceptance remains a release check. |
| 4. News feeds | Complete | Secure RSS/Atom fetch, parsing, conditional requests, filters, retention, read state, deep links, digest grouping, source isolation, and UI authoring. |
| 5. Deal, restock, and webpage watches | Complete | Typed watches, secure collection, structured/text/selector extraction, baseline/change/cooldown logic, changedetection.io read mapping, Inbox/Today projection, and UI authoring/test-now. |
| 6. Attention messages | Complete at deterministic source gate | Read-only Gmail, Outlook, and Slack adapters; selected-query/folder/channel bounds; retained summaries; explicit memory-only body fetch; sanitization; masking; Inbox/Today UI. Live-account acceptance remains a release check. |
| 7. Packaging and release hardening | Implemented; release approval pending external evidence | One-file build, isolated package verifier, separate installer, install/upgrade/uninstall verifier, signed-update boundary, SBOM/provenance tooling, accessibility checks, and reliability harness are implemented. See the release-gate table below. |
| 8. Optional intelligence | Deferred | Deliberately excluded from non-AI 1.0 until stable daily-use evidence exists. |

## Calendar authoring and optional Google sync — October 9, 2026

Calendar now provides **Add item**, local editing/removal, timed and all-day scheduling,
timezone validation, location, and notes. Local items are stored with durable calendar data
in **My calendar**, remain usable offline, and participate in Home, calendar selection,
backup/restore, export, and encrypted shared-folder synchronization.

Google event syncing requires a separate account opt-in, reauthorization for
`calendar.events`, per-item selection, and an explicit **Sync Google** action. Stable event
IDs make uncertain insert retries safe. Linked Google changes update local records;
version preconditions and explicit conflict resolution prevent silent overwrites. Remote
removal retains a local copy without recreating it; local removal and stopping sync retain
the provider copy. Bindings and credentials stay device-local. Outlook and unlinked provider
events remain read-only.

The 28 core calendar-item tests and five desktop authoring tests pass with synthetic data.
They cover restart, backup/restore, export, shared-folder authorization isolation, source
selection/deduplication, validation, network-pause/disabled gating, new OAuth grants, bounded
write transport/redirect rejection, round trips, uncertain inserts, version races, ownership,
conflicts/resolution, and local/remote removal. The desktop tests exercise actual add/edit/remove
controls and reject ambiguous or nonexistent daylight-saving times. Import-boundary,
documentation, Ruff, and whitespace checks pass. Real Google account acceptance remains
the manual extension check in the release runbook.

The complete regression run passed 311 tests in 31 minutes 30 seconds, with one existing Qt
deprecation warning. The final focused checks passed all 28 calendar-item tests and 17
related desktop checks on the final implementation. Tests use this checkout's `src`
directory explicitly so an older editable installation cannot shadow the code under test.

## Home dashboard and mini calendar — September 30, 2026

The default Today page is now labeled **Home** in navigation, its heading, status, and tray
action. Existing Today navigation links and saved dashboard preference keys remain compatible.
Home includes a separate **Mini calendar** month grid alongside the **Agenda** event list.
It supports month browsing, returning to today, activity dots for selected-calendar events
and due tasks, and opening a selected date in Calendar's day view by mouse or keyboard.
Markers use Calendar's timezone and multi-day placement rules without displaying event titles.
Freshness and offline states are visible; widget visibility, order, and size use existing
dashboard persistence.

The five focused Home/mini-calendar tests pass with synthetic offline data. They cover legacy
links and tray navigation, timezone and multi-day markers, source selection, masking, offline
status, year boundaries, refresh stability, keyboard activation, and minimum-window layout
at 100% and 175% text scale. Visual inspection covers normal and high-contrast rendering.
Fourteen related navigation, dashboard persistence/refresh, and accessibility checks also
pass on the final source. Ruff formatting/lint, documentation consistency, and Git whitespace
checks pass. Tests explicitly used this repository's `src` directory on `PYTHONPATH`.
An additional complete-suite run was interrupted during unusually slow Windows Qt tests;
no failures were reported before interruption. This is not a completed full-suite gate.

## Encrypted cross-device synchronization — September 20, 2026

Personal Hub now supports optional manual synchronization through a user-selected shared
folder. Each device writes an independently encrypted shard under `.personal-hub-sync`, using
a passphrase-derived Scrypt key and AES-256-GCM. The passphrase is required for each explicit
sync and is never stored. A shared folder can be a local directory, removable drive, SMB share,
or user-managed cloud folder; Personal Hub does not provide a hosted sync account or inbound
network service.

The synchronized boundary is deliberately narrow: local task lists and tasks, explicitly
imported calendar items, feed subscriptions, watch definitions, and allowlisted shared
preferences/view state. Credentials and vault data, provider connections and caches, message
content, feed entries/read state, watch observations/alerts, Inbox history, and private
iCalendar URLs remain device-local. Deterministic UTC last-write-wins merging includes
tombstones for deletion propagation, conflict counting, profile pairing, bounded payloads, and
safe failure for wrong passphrases, tampering, malformed shards, and foreign profiles.

The Settings page exposes shared-folder selection, passphrase entry, manual **Sync now**, status,
and disable controls. Focused deterministic coverage verifies two-device round trips, settings
pairing, conflict tie-breaking, deletion propagation, encrypted shard contents, and rejection
of wrong passphrases or mismatched profiles. No provider or cloud account was contacted by these
tests.

## Optional provider collector relay — October 22, 2026

Settings now supports three device roles: local-only (default), provider collector, and snapshot
consumer. The collector publishes one separate encrypted relay shard alongside local-state sync.
The allowlist covers bounded calendar snapshots, selected message summaries, retained feed
entries, and bounded watch observations and alerts. A consumer receives those records into the
existing Hub display repositories and caches the calendar snapshot locally for up to 30 days.
Message bodies, provider credentials and connection metadata, private iCalendar URLs, and Google
write bindings are excluded. Snapshot consumer mode forces provider networking off, including
explicit Google event sync, and keeps the last received content available when the collector is
offline.

The collector is not an always-on server: it must be online only when it refreshes providers and
publishes the encrypted shard. Shared-folder reachability and a cloud folder's own sync client are
required to deliver updates. Source implementation and documentation are complete. Automated
regression and two-device release acceptance remain unrun for this extension.

## Local CSV and text-list imports — September 14, 2026

Personal Hub now accepts bounded UTF-8 CSV files or pasted text lists for both local tasks
and local calendar items. The Tasks page provides **Import** beside Quick add; Calendar exposes
**Import CSV or list** under the collapsed **Calendars** panel. The dialog includes calendar
defaults for unprefixed text rows and can save the task or calendar CSV header template.

Task rows use deterministic identities so an explicit `id` updates the same local task while
preserving its completion/archive state. Calendar rows are stored as named, selectable local
calendar batches with safe HTTP(S) links, replace-on-repeat behavior, and an explicit Remove
action. They remain read-only and never write to connected provider calendars. Invalid rows
are reported without discarding valid rows; limits are 2 MB and 5,000 rows.

The database schema is now version 12 with dedicated local calendar import and event tables plus
durable provider-task deletion markers.
Focused import parser, persistence, controller, and UI coverage is included in the test suite;
the import templates and field guidance live in `docs/PERSONAL_HUB_IMPORT_TEMPLATE.md`.

## Canvas Student iCalendar source — September 9, 2026

Canvas Student is now a configurable external platform source. Its private HTTPS iCalendar
URL is stored only in the Hub vault; ordinary settings retain the non-secret origin. A bounded
refresh parses every concrete `VEVENT` once and idempotently creates or updates a local task
whose due date is the event start. Imported tasks retain completion/archive state across
refresh and appear in Calendar through the existing due-task projection. Canvas disconnect
removes the private URL and leaves the local task records intact.
Canvas iCalendar events publish a calendar URL, so assignment events are converted to their
same-origin native `/courses/{course}/assignments/{id}` URL using the assignment fragment and
course context that Canvas includes. The safe link is retained on the local task and exposed as
**Open in Canvas** in Tasks and Calendar; items without an assignment identity have no
native-open action.
The opt-in setting is now **Remove completed tasks after due date**. Local maintenance removes
completed, past-due tasks from Personal Hub at startup and during its minute schedule, including
while offline. All-day tasks are eligible after their due date passes in the task's timezone;
open, future-due, undated, and archived tasks remain. The first completed task in an active
recurring series remains as its schedule anchor. Canvas imports retain a durable local
deletion marker so later feed refreshes do not recreate removed tasks. Canvas itself is never
modified. The existing `canvas_remove_completed_assignments` preference migrates to the broader
setting.

Deterministic evidence for this slice:

- focused Canvas/platform/iCalendar and related task/calendar tests: 36 passed;
- complete UI lane: 58 passed;
- fast non-UI lane: 177 passed, 10 deselected;
- Ruff lint, changed-surface format checks, documentation consistency, and import isolation:
  passed.

The historical test counts above cover the original Canvas-specific behavior; the broadened
cleanup has not been covered by new automated tests in this update. No live Canvas feed was
contacted. A rotated non-production feed remains a release acceptance check.

## Standalone repository extraction — September 8, 2026

Personal Hub source, tests, project metadata, CI, documentation, packaging, installer, and
release tooling were moved under one repository-ready root. Local Assistant no longer
declares the Hub entry point, test markers, CI job, source package, tests, documentation, or
release files. The two production packages have no imports in either direction.

Post-extraction evidence:

- standalone editable install and bootstrap passed in a fresh virtual environment where
  `importlib.util.find_spec("assistant")` returned `None`;
- the import probe passed with no Assistant modules and no Qt modules before desktop launch;
- architecture lane: 9 passed, 232 deselected;
- release lane: 13 passed, 228 deselected;
- complete standalone Hub lane: 241 passed in 933.94 seconds;
- Ruff format and lint passed for all 131 standalone files;
- documentation/repository-path consistency passed;
- `PersonalHub.exe` rebuilt from the standalone tree, and both archive (2,300 entries) and
  analysis (2,448 entries) contained every required prefix and no forbidden entry;
- Local Assistant regression suite after removal of Hub wiring: 1,297 passed in 321.23
  seconds.

These results prove source-level repository migration. They do not replace the outstanding
standalone Inno Setup compilation (the compiler was unavailable), signed-artifact,
live-provider, clean-VM, 24-hour soak, or manual accessibility gates below.

## Desktop customization — September 7, 2026

The Hub shell now uses a shared calm theme across its native pages. Settings provides
navy, light, and sage presets, validated custom accent/background/surface colors, and an
animation toggle. High contrast overrides the custom palette. Page fades and dashboard
geometry transitions stop immediately when reduced motion is enabled.

Today is a responsive widget board with Calendar, tasks, durable Inbox, Watchlist status,
attention messages, news, and watch alerts. Add/remove, keyboard access, a visible drag
handle, direct placement, edge/corner resizing, and a theme-aware panel boundary are
implemented. Layout version 3 uses 48 horizontal units and 6-pixel vertical increments;
version 1 and 2 layouts migrate while preserving their prior geometry. Layout configuration
contains only allowlisted widget IDs, order, hidden state, and geometry. Existing section
order/visibility preferences are read when no dashboard layout has been saved.

The October 16, 2026 drag, grid-granularity, and panel-boundary follow-ups have not been run
through the Qt UI or test suite.

Verification includes settings reopen, real Qt mouse-event drag tests, refresh and
restart persistence, privacy masking after layout changes, reduced-motion cancellation,
minimum-size/large-text checks, and synthetic offscreen screenshot review. Windows offscreen
tests load an installed system font when Qt has no font families, so layout checks measure
actual text. This UI change does not satisfy or replace the outstanding signed-release,
live-provider, installer, or long-duration reliability evidence below.

Validation for this UI slice:

- `python -m pytest --ignore=tests/hub/ui --ignore=tests/ui -q`: 1,404 passed.
- `python -m pytest learning_tests -q`: 29 passed.
- `python -m pytest tests/hub/ui -q`: 51 passed in the broad UI run.
- Final focused run of `test_dashboard_widgets.py`, `test_dashboard_integration.py`,
  `test_phase7_accessibility.py`, `test_phase2_tasks_ui.py`, `test_window.py`, and
  `test_appearance_controls.py`: 24 passed. The six dashboard tests passed again after
  refining keyboard moves to skip hidden widgets.
- `python -m ruff check .`, changed-file formatting checks, documentation consistency,
  Hub import isolation, and `git diff --check`: passed.
- Repository-wide `ruff format --check .` still reports 20 pre-existing files outside
  this UI slice; those unrelated files were not reformatted.

Screenshot review used synthetic local content in navy/light themes, edit mode, and
720×460 at 1.75× text scale. No live account, new installer, or release artifact was used.

## UX density cleanup — September 9, 2026

The Calendar, Tasks, and Inbox surfaces now use progressive disclosure and persistent
master-detail layouts to reduce simultaneous controls without changing Hub data contracts:

- Calendar source selection and iCalendar management are collapsed behind **Calendars**;
  selected event details render in a right-side inspector beside the active view.
- Tasks expose a compact quick-view/search toolbar, disclose advanced state/due/sort filters,
  keep the editor beside the task list, and move secondary row actions into an accessible
  overflow menu.
- Inbox separates durable Hub alerts from attention messages with **Alerts** and **Messages**
  tabs. Message summaries and their explicit memory-only body use a master-detail splitter,
  while category counts and structured two-line rows improve scanning.
- Page headers and task/message/inbox rows use a lighter hierarchy with fewer heavy card borders;
  existing high-contrast, privacy, keyboard, and accessible-name paths remain covered.

Deterministic UI evidence for this slice:

- Calendar, Tasks, message, and category UI tests: 17 passed.
- Accessibility, window, appearance, Today/dashboard UI tests: 22 passed.
- Ruff checks and changed-file formatting: passed.

## Isolation contract

Personal Hub uses `personal_hub.app:main`, `%LOCALAPPDATA%\PersonalHub`,
`personal_hub.db`, `PersonalHub.exe`, `PersonalHub.Desktop`, the `PersonalHub` startup and
credential namespaces, and the `personal-hub-stable` update channel. It does not import or
package the Local Assistant router, planner, language models, voice stack, transcript state,
command surface, or Assistant UI. Local Assistant production modules and entry point were not
repurposed.

## Acceptance evidence by phase

### Phases 0–1

- Startup import measurement rejects all Assistant and pre-desktop Qt modules.
- Hub configuration rejects any data/database overlap with Local Assistant.
- The database migrates idempotently through Hub schema version 12. The migration retires and
  clears legacy calendar-event completion rows; task completion remains in the task table.
- Network refresh pause is checked before adapter, DNS, or token work in deterministic tests.
- Source failures become fixed safe states and durable Inbox records without blocking Qt.
- DPAPI is used for production secrets under the current Windows user and the distinct
  `PersonalHub` namespace; tests inject an offline cipher.
- SQLite online backup and integrity-checked atomic restore have regression coverage.
- The UI exposes Inbox transitions; validated settings; refresh/reconnect/enable/disable/
  disconnect for registered sources; database backup/restore; and bounded JSON export.
- Settings and Watchlists use minimum-size-aware scroll surfaces so supported text scaling does
  not compress their inputs. Global/startup/scheduled refreshes use one background event loop and
  coalesce repeat requests instead of launching five short-lived workers.
- Canvas Student, Google, Microsoft, and Slack are registered as configurable Sources. Canvas
  stores its bearer-like iCalendar URL only in the Hub vault and imports each bounded concrete
  event as a stable due-dated local task. Repeated refreshes preserve completion and avoid
  duplicates; those tasks appear through the existing Calendar projection. The Hub-owned setup
  stores provider credentials in the Hub vault and composes read-only calendar and message
  adapters with bounded provider transports. Standalone iCalendar feed imports are separate from
  platform connections and expose only read-only event data.
- Daily offline-capable maintenance applies every retention class and records metadata-only
  cleanup evidence while preserving one watch comparison baseline.

### Phase 2

- Tasks support add, edit, complete, undo, archive, filters, lists, tags, priorities,
  recurrence, and reminders without a command surface.
- Series and occurrence identities create exactly one next recurrence across repeat calls,
  concurrency, restart, and database reopen.
- Reminder claims and digest identities are durable and deterministic.
- Due task reminders and immediate watch alerts reach the tray through restart-safe delivery
  claims; privacy masking and quiet-hour suppression are enforced before native display.
- Timed and all-day Today behavior is covered across IANA timezones and DST folds.
- A projection with 10,000 completed tasks remains bounded by the open-task query.

### Phase 3

- Provider-neutral contracts distinguish ready, empty, stale, disconnected, offline,
  permission-required, and error states.
- Google Calendar requests only
  `https://www.googleapis.com/auth/calendar.readonly`; Outlook requests only
  `Calendars.Read`.
- Both adapters use injected GET-only transports, bounded windows/pages/items, selected
  calendars, cancellation, and safe error normalization.
- OAuth authorization uses PKCE and short-lived in-memory state/verifier values; stored
  tokens use the Hub vault and disconnect clears its Hub-scoped secret.
- Month, day, week, and agenda views, account-scoped selection, privacy masking, deep links, and
  Today projection have UI coverage.
- Provider events expose no completion control. Successful Google refreshes replace the
  in-memory snapshot and omit cancelled/deleted resources, while stale, offline, and
  permission/error results retain the last successful snapshot. Due-dated local to-do items
  appear in every Calendar view and can complete or reopen their underlying task.
- Day and Week provide a bounded hour-by-hour grid. Timed items are clipped across visible
  days, overlapping items receive deterministic columns, and selecting an hour opens a local
  scheduled-task editor with the due date, time, and default timezone prefilled.

### Phase 4

- RSS/Atom URLs, DNS results, redirects, response sizes, timeouts, XML, and link schemes are
  bounded or rejected.
- Stable identities prevent duplicates after restart and feed reordering.
- ETag/Last-Modified, per-origin backoff, independent failures, read state, retention, and
  per-subscription limits are durable.
- Feed authoring, filters, selection, read/unread, deep links, Watchlists, Today, and digest
  grouping have UI or controller coverage.

### Phase 5

- First observations establish baselines and do not alert.
- Identical observations do not duplicate alerts; typed state changes produce one
  explainable alert subject to cooldown and durable deduplication.
- Price threshold, percentage decrease, restock, text, selector, and structured-product
  extraction paths are covered.
- Fetchers reject private/local targets and unsafe redirects, bound bytes/time, and never
  execute scripts or submit forms.
- Watch authoring, edit/delete/enable, test-now, refresh, safe links, Today, and Inbox paths
  have regression coverage.

### Phase 6

- Gmail requests only `https://www.googleapis.com/auth/gmail.readonly`; Outlook requests
  only `Mail.Read`; Slack permits only selected combinations of `channels:history`,
  `groups:history`, and `search:read`.
- Only configured folders, channels, and saved queries are read, through GET-only injected
  transports. No send, reply, reaction, label, archive, delete, upload, or attachment API is
  exposed.
- Summary listing does not fetch message bodies. Body fetch happens only after explicit open;
  HTML becomes bounded plain text plus inert HTTP(S) links, with scripts/forms/remote content
  removed.
- Bodies are memory-only and cleared on lock, source clear, shutdown, and process exit.
- Summary retention is bounded from session-only (0 days) through 30 days and by per-source
  item count.
- Gmail-style categories use provider labels when available and conservative local heuristics
  otherwise. Primary is the default view; Promotions, Social, Updates, and Spam are local
  filters, and Spam is excluded from Today and the count-only startup attention notice.
- Unread selected messages surface through a session-only count notice at the top of the Hub
  window; message attention notices do not create durable Inbox rows.

## Phase 7 package and reliability evidence

The September 1 local Windows evidence is recorded in
`PERSONAL_HUB_RELEASE_EVIDENCE.md` and was produced from this dirty planning worktree. It is
development evidence, not a publishable signed release.

| Gate | Result |
| --- | --- |
| One-file `PersonalHub.exe` build | Passed; 80,294,662-byte executable built with PyInstaller 6.14.1. |
| Packaged dependency inspection | Passed; 2,291 archive entries and 2,440 analysis entries, with no forbidden Assistant/model/audio/browser/wake-word/test/development stack. |
| Separate Inno installer compile | Passed with Inno Setup 6.7.3. |
| Local clean install and same-version upgrade | Passed in a unique temporary per-user directory. |
| Preserve-data and delete-data uninstall choices | Passed. |
| Hub startup-entry cleanup | Passed. |
| Local Assistant executable/database/startup invariance | Passed for the locally present artifacts supplied to the verifier. |
| Signed update verification, tamper rejection, downgrade rejection, apply, and rollback | Passed with ephemeral test keys and isolated files. A real release key is still required. |
| CycloneDX SBOM, checksums, release manifest, and SLSA/in-toto provenance | Generated for the local unsigned candidate. |
| Accelerated seven-day bounded-state test | Passed for 168 virtual hours with six restarts and bounded feed/watch/message state. |
| Actual 24-hour tray soak | Not yet satisfied; accelerated time explicitly does not qualify. |
| Authenticode and detached release/update signatures | Not yet satisfied; no release certificate or private manifest key was supplied. |
| Clean Windows VM lifecycle and independent update coexistence | Local lifecycle passed; clean-VM and hosted independent-update evidence remain required. |
| Live Canvas/Google/Microsoft/Slack provider acceptance | Not yet satisfied; requires a rotated non-production Canvas feed, project-owned OAuth registrations, and test accounts. |
| Manual screen-reader/user accessibility review | Automated keyboard, minimum-size, scale, contrast, reduced-motion, and accessible-name checks pass; manual AT review remains required. |

## Validation commands

```powershell
python scripts/check_personal_hub_imports.py --output .benchmark-data/personal-hub-imports.json
powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane all
python scripts/run_personal_hub_reliability.py --mode accelerated --output .benchmark-data/personal-hub-seven-day.json
python -m PyInstaller --clean --noconfirm packaging/personal-hub.spec
python scripts/verify_personal_hub_package.py dist/PersonalHub.exe --analysis build/personal-hub/Analysis-00.toc --output .benchmark-data/personal-hub-package.json
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" packaging\personal-hub-installer.iss
powershell -ExecutionPolicy Bypass -File scripts/verify_personal_hub_installer.ps1 -Installer dist/personal-hub/PersonalHub-0.1.0-Setup.exe
python scripts/generate_personal_hub_release.py --artifact dist/PersonalHub.exe --artifact dist/personal-hub/PersonalHub-0.1.0-Setup.exe --output-dir dist/personal-hub/release
python scripts/check_documentation_consistency.py
python -m ruff format --check .
python -m ruff check .
git diff --check
```

Historical pre-extraction planning-branch outcomes:

```text
python -m pytest -q
1483 passed in 443.26s (0:07:23)

powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane all
189 passed in 229.93s

powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane fast
144 passed, 10 deselected in 20.56s

powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane architecture
8 passed, 181 deselected in 6.18s

powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane release
13 passed, 176 deselected in 19.48s

python -m pytest tests --ignore=tests/hub --ignore=tests/ui -q
1221 passed in 174.43s

python -m pytest tests/ui -q
73 passed in 33.46s

python -m pytest learning_tests -v
29 passed in 4.36s

python -m ruff format --check .
523 files already formatted

python -m ruff check .
All checks passed
```

Phase 8 remains intentionally deferred and must not be used to delay a non-AI 1.0 candidate
once every external release gate above is satisfied.

## Iteration test lanes

Personal Hub collection metadata is assigned by `tests/conftest.py`, so the usual
development loop does not need to execute the full UI and release suite:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1                 # fast core lane
powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane phase2    # one implementation phase
powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane ui        # Qt/offscreen lane
powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane release   # packaging/release evidence tests
powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane all       # complete Hub gate
```

The fast lane ignores the Qt UI directory and excludes only the slower core checks marked
`hub_slow`; it still includes the Hub architecture, storage, provider, controller, and
security regressions. The complete `all` lane remains the required pre-release check.


## Personal metrics center — November 6, 2026

Implemented the Windows metrics workspace, schema 16 repositories, source permissions,
primary-source summaries, CSV/JSON imports, encrypted snapshot import/export, replay suppression,
and opt-in paired LAN receiver. Added the Android Health Connect step companion, durable Room
queue, optional background reads, local-network transfer and encrypted file export. Ring/sleep
collection remains deferred by user selection. See `PERSONAL_HUB_METRICS.md` for setup and the
public protocol, and `metrics-v1.schema.json` for the versioned machine-readable interface.

Integration also synchronizes the window/Places pause state after controller network gates
change, so direct pause calls stop the renderer and unpause can resume it. Existing user edits
were retained. Regression expectations were updated for schema 16, Metrics navigation, the
existing exact calendar grid alignment, safe in-flight pause behavior and current packaging path.

Validation on this Windows workspace:

- All 309 core tests passed: `python -m pytest tests --ignore=tests/ui -q`.
- All 113 UI cases passed in separate pytest processes, including focused reruns after fixes.
  The monolithic all-lane run was attempted, then replaced by isolated UI runs because repeated
  Qt global styling of accumulated windows caused excessive runtime. The complete core and UI
  collection is covered; initial failures and reruns are retained in ignored evidence logs.
- Metrics tests cover file/LAN duplicate delivery, corrections, permission narrowing,
  revocation, invalid values, DST reporting days, custom values/sessions, old-backup restore,
  source impersonation, bad TLS pins, enrollment expiry/reuse, oversized uploads and deletion
  suppression. Synthetic encryption fixtures are shared with Android JVM tests.
- Android: `:app:testDebugUnitTest :app:assembleDebug :app:assembleDebugAndroidTest :app:lintDebug`
  passed. Three JVM tests passed. Four additional instrumentation tests compile into the test
  APK but were not executed: no emulator or Android device was connected (`adb devices` empty).
  Lint reports zero errors and eighteen warnings, including dependency update suggestions and
  the deliberately pinned self-signed TLS trust manager.
- Ruff lint and repository-wide formatting, documentation consistency, `git diff --check`,
  and the pre-desktop import/Assistant isolation probe passed.
- PyInstaller executable and Inno Setup installer builds passed. Archive/analysis inspection
  found no forbidden dependencies or missing required prefixes. Candidates are unsigned.
- Accelerated seven-day bounded-growth reliability passed (168 virtual hours, six restarts).
  This is explicitly not a real 24-hour soak or physical health-device acceptance.

Local artifacts: `dist/PersonalHub.exe`,
`dist/personal-hub/PersonalHub-0.1.0-Setup.exe`, and
`mobile/android/app/build/outputs/apk/debug/app-debug.apk`.
SDKs, build caches, private device state and generated artifacts are excluded from source control.

Remaining acceptance: install the companion on a supported phone; exercise real Health Connect
permission grant/denial/revocation, actual step recording, battery restrictions, disconnected
queues and the same-day snapshot/LAN workflow. Run the compiled instrumentation tests on a
phone or emulator. Public release signing and the existing clean-VM/manual release gates remain
separate requirements. Automated loopback/fake evidence does not claim physical-device success.


## Task time goals — November 9, 2026

Implemented optional task time goals and effort estimates, described in
`PERSONAL_HUB_TASK_TIMERS.md`. Time goals complete automatically; estimates pause for an
explicit completion decision. The desktop provides target editing, a filling progress bar,
start/pause/resume, switching between saved sessions, early completion, stop, discard and
completion dismissal. Normal completion/Undo, recurrence and task surfaces remain connected.

Schema 17 adds task timer settings and device-local focus sessions; later schema additions
in this workspace retain this migration. Active seconds are counted with a monotonic clock
and saved every whole second. Shutdown, lock, recovery and gaps over ten seconds pause the
timer. Config changes/archive/deletion clear sessions. Backup/restore and explicit export
include progress; restore pauses it. Task settings follow task sync; running sessions do not.
Optional measured whole-minute Activity entries retain their own history, duration source,
list/tag snapshots, and existing privacy, retention and encrypted Activity sync policy.

Verification:

- `python -m pytest tests/test_task_focus.py -q`: **14 passed** (goals, estimates,
  pause/switch/recovery, optional history, duration correction, recurrence, migration,
  backup/restore, deletion, concurrency, invalid targets, wall-clock changes).
- `python -m pytest tests/test_task_focus.py tests/test_phase2_tasks.py tests/test_logging.py tests/test_sync.py tests/test_boundaries.py -q`:
  **46 passed** before adding the final wall-clock-change case, which passes in the 14-test run.
- `python -m pytest tests/ui/test_task_focus_ui.py tests/ui/test_phase2_tasks_ui.py -xq`:
  **9 passed** (timer controls, completion and Undo, privacy, lock, sleep, existing task UI).
- `python -m pytest tests/ui/test_logging_ui.py -k 'manual_dialog_task_capture or daily_overview_local_day' -q`:
  **2 passed**, 12 deselected.
- Ruff check, repository format check, documentation consistency and `git diff --check` pass.

Final rerun after the completion-refresh change:
`python -m pytest tests/ui/test_task_focus_ui.py tests/ui/test_logging_ui.py::test_narrow_logging_pages_are_scrollable_and_keyboard_accessible -xq`: **4 passed**.
The earlier keyboard-order failure during concurrent Screen time navigation work is resolved
in the final workspace. No installer, signing, real-hour duration or full release-lane
verification is claimed.


## Companion desktop review and mobile capture — November 30, 2026

Companion 0.6.0 (versionCode 9) adds a Desktop landing page with fifteen Tracking and
Logging review sections, bounded encrypted offline downloads and separately approved
append-only task/progress/reflection capture. Existing phone collectors and connection
controls remain under Phone & connection. Long writing continues across numbered cards
without losing text. See `PERSONAL_HUB_MOBILE_WORKSPACE.md` for setup, scope and limits.

The desktop extends the existing pinned LAN receiver with strict typed query/capture
contracts, independent source-scoped grants, privacy/lock/pause gates and transactional
capture receipts. Existing metric credentials do not grant desktop access. Re-pairing,
revocation and device deletion clear the grants; retries cannot overwrite or resurrect
removed desktop records. Provider refresh, credentials, full message bodies and external
mutations are excluded. Phone screen time remains local in this delivery.

Validation used an isolated checkout of baseline `e23a7dc` plus this feature only, with
schema 21. Concurrent schema-22/shared-history/phone-screen-time work in another chat was
preserved in the shared workspace and excluded from these distributables.

- Complete core run: `python -m pytest tests --ignore=tests/ui -q`: **500 passed**.
- Final mobile API run, including an additional complete-writing regression:
  `python -m pytest tests/test_mobile.py -q`: **32 passed**. This overlaps the core run;
  together the runs cover all 501 final core cases.
- Complete desktop UI collection: **174 passed**, no failures/errors/skips. Five files
  completed as file suites; the remaining 160 cases ran in individual processes to avoid
  the documented Qt global-style slowdown. Evidence is under
  `.benchmark-data/mobile-isolated-ui` and `mobile-isolated-ui-cases.log`.
- Android: **39 JVM tests passed**, lint **0 errors, 52 warnings**, APK and device-test
  APK assembly passed. `scripts/build_android_steps.ps1` prepared the published build.
  APK Signature Scheme v2 verification passed with the existing debug identity.
- Ruff format/lint, documentation consistency, `git diff --check`, and the pre-desktop
  import/Assistant isolation probe passed on the isolated source tree.
- PyInstaller desktop and browser-helper builds, Inno Setup installer compilation and
  archive/analysis dependency inspection passed. No forbidden Assistant entries or missing
  required package prefixes were found. Windows artifacts are unsigned development builds.

Delivery: the existing private school-account Drive APK was replaced in place and its
name, parent, size and owner-only sharing were verified. Size **38,775,249 bytes**, SHA-256
`81675f45484b6653b2e6d6bb6c12a32c68244f8bff3e15a4bb8ea3cf9a70d494`.
The isolated upload manifest is marked uploaded with verification time. Convenient local
copies are in `dist/mobile-desktop-review/`, including
`PersonalHub-0.1.0-MobileReview-Setup.exe`, `PersonalHubCompanion-0.6.0.apk` and
`delivery.json`. The desktop installer SHA-256 is
`61bcde43bd57475bc3c03bdf008fec3dfd4c625745c30d9018089b18f7eb053a`.

No Android phone or emulator was attached. Instrumentation execution and real phone/PC
pairing, offline review, permission revocation and capture/retry acceptance remain manual
checks; compilation and fake transport coverage do not claim those outcomes. Desktop
review/capture uses LAN, with previously downloaded views available offline. Cloud relay
step/travel behavior and existing public-release signing/VM gates remain separate.
