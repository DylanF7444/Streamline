# Desktop responsiveness — December 12, 2026

## Continuous sync and tab-switch freezes — December 31, 2026

Reported: periodic freezing and noticeable delay when switching tabs. Measured with a
read-only SQLite backup of the live database (760 MB; 8,151 app and 5,502 website
intervals; 58,262 ownership rows) in an isolated data directory, with network paused and
sync redirected to an empty scratch folder. A watchdog sampled the UI thread whenever the
Qt event loop stalled for more than 60 ms.

**Self-sustaining sync loop.** Sampling the live database's setting timestamps (read-only)
for 40 seconds showed a full incremental sync slice about every **7 seconds**, although
the configured interval was 1 minute. Each automatic completion ran `render_all()` on the
UI thread (**1.7 s** on the snapshot). `render_all()` restored the saved calendar mode;
`set_calendar_mode` emitted `calendar_mode_changed` even when unchanged, and the
coordinator re-saved `calendar_view_mode`. That key is a shared setting whose capture
trigger compares `updated_at`, so the redundant save counted as a native change. The
change revision then scheduled the next slice after the 3-second debounce, bypassing
the interval. Independently, screen-time recording checkpoints every 5 seconds and
would keep the same path busy.

Changes:

- Change-triggered automatic slices keep the 3-second debounce but start at most once
  every **30 seconds** (`CHANGE_SYNC_MIN_SPACING_SECONDS`); the periodic interval and
  catch-up continuation are unchanged.
- An automatic incremental slice re-renders the desktop only when it applied peer
  operations (`SyncResult.record_count > 0`). Snapshot (v1) sync and every explicit
  request (Sync now, setup, upgrade, recovery, retirement, rejoin) still re-render.
- `calendar_mode_changed` is emitted only for a real mode change, and the coordinator
  skips writing an unchanged `calendar_view_mode`. Navigation skips rewriting an
  unchanged `workspace_modes` (previously ~7.5 ms of write per tab switch).
- `render_settings` applies network pause and privacy masking only when the value
  changes. Re-applying unchanged masking rebuilt every page and cleared the Screen time
  filter text and tables after each sync.
- Local storage is measured only while Settings is the active page.

**Recurring and navigation work.**

- Screen time: background ticks reuse completed-day usage summaries for 60 seconds and
  ranges that include today for 1 second (one refresh pass). Navigation, filter, date,
  rule and deletion refreshes, and any sync that applied peer data, clear the cache;
  reusing completed days on navigation was rejected because companion phone totals can
  arrive for them at any time. Phone app labels are cached for 60 seconds
  instead of being re-read from disk hundreds of times per refresh. Background ticks
  re-list devices once a minute instead of every 5 seconds.
- Day Replay (Summary) is built only while Summary is the active page; navigation builds
  it, and the cheap daily facts still refresh in the background. Each usage provider's
  interval count is computed once per projection instead of twice, and a new day renders
  the cursor panels once instead of twice.
- Device-sync status, progress and the snapshot table refresh only while their Settings
  panel is visible (and once after unmasking), instead of every second.
- Calendar navigation rebuilds the four views only when the saved calendar-view filter
  or the local date changed; every calendar data change already renders immediately.

Measured on the same snapshot (second navigation round, offscreen Qt, one run each):

| Work on the UI thread | Before | After |
| --- | ---: | ---: |
| After an automatic slice that applied nothing | 1,687 ms `render_all` | none |
| `render_all` when peer data arrives | 1,687 ms | 336 ms |
| Screen time ticks, 15 s idle on the page | 854 ms | 147 ms |
| Device-sync status tick while Settings is hidden | ~16 ms every second | skipped |
| Switch to Calendar | 175 ms | 58 ms |
| Switch to Summary | 354 ms | 307 ms |
| Switch to Screen time | 321 ms | 274 ms |

These numbers come from the snapshot harness, not the running installed app; the live
loop cadence was observed before the change only.

A rewrite of the ownership CTE that skipped this PC's own undeleted rows was measured and
rejected: without planner statistics SQLite dropped the automatic index and the device
list query took **1.25 s** instead of ~45 ms.

## Shared-folder sync stalls — December 15, 2026

The laptop report describes frequent, recoverable pauses across actions. The laptop is
not available in this development session. Existing offline navigation workloads remain
responsive here, but a separate concurrent-work investigation reproduced a global stall:
sync holds the same operation lock that UI database calls acquire. Reapplying 2,500
unchanged app intervals issued **10,070 SQL statements**; a profiled run held that lock
for **5,337 ms**. The one-second focus/status timers could wait behind it even with no
focus session, and the five-second usage timer could do the same. The earlier navigation
benchmark stopped timers and did not exercise sync, so it missed this workload.

History validation now loads native rows and ownership metadata in batches of at most
400 identities, retaining all schema, source, immutable-identity, revision, permission
and capacity checks. After validation, the locked rebase compares incoming records with
its freshly captured local snapshot and skips unchanged history/task writes. Settings
skip a write only when the durable value and edit clock already match, so first-time
settings still receive stable clocks. No record is truncated to obtain the improvement.

Recurring focus, usage, metrics, sync-status and weekly-review work attempts the metrics
and database locks without waiting, in the same order as sync. It keeps those locks for
the whole tick to avoid a check/use race. Busy ticks retain pending work and retry at their
normal cadence. Privacy clearing still runs immediately. Collection keeps its existing
consent and gap rules: delayed samples do not invent usage through a long interruption;
focus retains its existing long-delay pause behavior. Weekly refresh queries its selected
review rather than rebuilding every Logging page and its task choices.

Explicit **Sync now** runs in the existing sync worker lane, clears the passphrase editor
immediately, and reports completion through the UI timer. A second request cannot launch
a concurrent worker. Pause, lock, masking, disabling sync, and folder/protection/profile
changes are rechecked before transfer/application. A first exchange may assign its own
profile. Context comparisons read saved metadata, including when called under the rebase
lock; they do not probe a remote folder. Actual exchange retains path validation,
encryption, rebasing, durable deletion and private sharing.

Three alternating fresh-process baseline/current runs used the same Windows development
machine, Python 3.12.6, PySide6 6.11.1 and 2,500 synthetic app intervals. Baseline sources
came from Git revision `3c55c66`; both versions ran the updated benchmark. No test suite or
build ran concurrently with these six measurements. Unprofiled medians were:

| Workload | Before | After |
| --- | ---: | ---: |
| Snapshot construction | 367 ms | 371 ms |
| Unchanged sync rebase (database lock held) | 2,945 ms | 562 ms |
| SQL statements in that rebase | 10,070 | 59 |

The rebase improved **81%**, with **99.4% fewer SQL statements**. Snapshot construction
is unchanged within noise. The synthetic workload contains no saved tasks or actual
remote shard, and the later task-rendering workload remains in-memory. Task-write skipping
is covered by correctness tests, not a separate speed claim. Per-run reports are retained
locally as `.benchmark-data/freeze-sync-before-{1,2,3}.json` and matching `after` files.

A supplementary offscreen check at device-pixel ratio 2, text scale 1.75 and with
animations enabled exercised 300 synthetic tasks (100 rendered rows), six navigation
changes and 120 scrollbar updates. The worst navigation/event call was 108 ms; scrollbar
updates took at most 5 ms each, 416 ms in total. This ran during the test suite and is
only a rendering-path check, not an isolated benchmark or physical laptop/GPU result.
It did not reproduce the several-second stall without database contention.

The local packaged executable at investigation start was dated December 10, before
the December 12–13 responsiveness fixes. The desktop shortcut selects the source
checkout's virtual-environment Python. This does not establish what the laptop runs,
but packaged/source version differences must be checked during its retest. A rebuilt
Windows candidate includes all current desktop changes.

Reproduce without real accounts, folders or private history:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python scripts/benchmark_desktop_performance.py --usage-intervals 2500 --shared-sync --output .benchmark-data/sync-responsiveness.json
python -m pytest tests/test_sync_performance.py tests/test_device_sync.py tests/test_sync.py tests/ui/test_performance_ui.py tests/ui/test_sync_ui.py tests/ui/test_weekly_review_ui.py tests/ui/test_task_focus_ui.py -q
```

The benchmark reports local snapshot and unchanged rebase duration/query counts separately
from encryption, folder propagation and online providers. Regression tests assert SQL work
bounds, complete totals, ownership validation beyond the first batch, remote task edits,
nonblocking timer behavior under both locks, deferred completion and privacy clearing.
Manual-sync UI coverage holds a worker behind an event while navigating, rejects duplicate
launches and checks cancellation after pause or a folder change. No live database was
read or modified for reproduction. Actual laptop responsiveness still needs a restart and
retest; these results establish the reproduced blocking path, not a hardware diagnosis or
a claim that every possible stall has been eliminated.

## Startup theme application — December 13, 2026

The current startup, navigation and history paths were inspected before changing production
code. An offline `cProfile` run of the existing desktop benchmark identified application-wide
stylesheet application as the largest shell-construction cost: **1,331 ms**, plus **245 ms**
applying the same theme to the window. Both ran after the complete shell had been built.
The unprofiled baseline confirmed **2.16–2.22 seconds** constructing the window. Populated
Daily overview, Weekly review and Screen time actions were much smaller, so their repeated
summary queries were left alone instead of adding caches or changing aggregation behavior.

The window now applies its existing generated stylesheet before constructing child widgets.
Children inherit the theme during construction, avoiding a restyle of the populated shell.
The stylesheet, application/window precedence, settings application, contrast, scaling,
reduced motion, icons and geometry updates retain their existing behavior. Live appearance
changes still restyle the window when needed; applying identical settings avoids that work.
This adds no dependency, cache, background timer, schema or persisted data.

### Execution-path map

- **Startup:** `app.main` calls `bootstrap.build_hub_container`, which acquires the instance
  lock before creating directories, validates settings, migrates the isolated SQLite
  database, creates the vault and restores adapters/repositories. The entry point registers
  Windows application identity, then loads Qt through `run_hub_desktop`. `create_main_window`
  constructs native pages; `HubDesktopCoordinator.render_all` binds local projections.
  Places creates its Chromium renderer only after that page is opened.
- **Common UI work:** controller commands persist validated local mutations, then
  `render_task_surfaces` updates Tasks, Today and Logging; Calendar has its own projection.
  Tasks retain 100-row paging and unchanged-row reuse. Logging navigation queries its
  requested destination, and usage/metrics timers rebuild only visible history sections.
- **Data:** repositories use transactional SQLAlchemy sessions over Hub-owned SQLite.
  App/site summaries aggregate clipped UTC intervals in SQL, details remain bounded and
  validated, and Replay/combined totals share the indexed temporary ownership projection.
  Retention and deletion/suppression remain at their existing boundaries.
- **Background work:** provider refresh, maintenance and shared-folder exchange use their
  existing worker threads. Provider workers own asyncio loops; pause checks precede network
  access. Qt timers drive local focus/sync checks, five-second usage sampling and scheduled
  refresh/storage checks. Map resources use their existing cancellable worker pool.

### Measurements and reproduction

Three alternating baseline/current fresh-process runs used Windows 11, Python 3.12.6,
PySide6 6.11.1 and SQLAlchemy 2.0.36 on the same development machine, without concurrent
test runs. Baseline sources were copied from the pre-change Git revision into an ignored
directory; both versions ran the same extended benchmark. Each run created a temporary
database with 2,500 usage intervals/ownership rows, 598 route fixes and a combined usage
card. The benchmark's 300 task view records are exercised later, not stored at startup.
The observer is fake, map requests fail offline, timers stop before presentation and Qt
uses the offscreen platform. Values below are medians of unprofiled `perf_counter` timings.

| Workload | Before | After |
| --- | ---: | ---: |
| Window construction | 2,196 ms | 1,040 ms |
| Coordinator construction/local projections | 571 ms | 561 ms |
| First show and Qt event processing | 144 ms | 137 ms |
| Window + coordinator + first show (per-run sum) | 2,917 ms | 1,746 ms |
| Daily overview navigation | 76 ms | 73 ms |
| Weekly review navigation | 30 ms | 31 ms |
| Screen time navigation, including Qt events | 56 ms | 58 ms |
| Screen time refresh, including Qt events | 30 ms | 29 ms |

Window construction improved **53%**; the combined presentation stages improved **40%**.
First-show timing confirms the saved work was not simply moved into that stage. Small
navigation differences are noise, not claimed improvements. Hidden-timer work remains
six SQL statements across three cycles, and existing task/travel detail bounds are intact.

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python -m cProfile -o .benchmark-data/startup.prof scripts/benchmark_desktop_performance.py --usage-intervals 2500 --travel-fixes 598 --output .benchmark-data/profiled-startup.json
python scripts/benchmark_desktop_performance.py --usage-intervals 2500 --travel-fixes 598 --output .benchmark-data/startup.json
python -m pytest tests/ui/test_performance_ui.py tests/ui/test_phase7_accessibility.py tests/ui/test_appearance_controls.py tests/ui/test_readability_ui.py -q
```

Remaining costs include eager native-page construction, local projection rendering and
container/database initialization (roughly 0.7–0.9 seconds in these fresh-database runs).
Saved custom appearance is still applied through the settings render path and may require
an additional restyle. Imports, process launch, single-instance acquisition, provider/map
readiness, packaged startup and real-window frame rates are outside these stage timings;
this does not establish the under-two-second full-launch target. No live user database or
provider account was accessed, and Android was unchanged.

The deterministic regression counts existing child controls when an application stylesheet
is applied: startup must not restyle a built shell. It also verifies live theme/scaling/motion
changes and avoids timing thresholds in tests. Against the baseline source it fails as
expected, detecting a restyle of 2,504 child widgets; it passes with the optimized source.
Validation results are recorded in
`PERSONAL_HUB_IMPLEMENTATION_STATUS.md`.

## Metrics and Travel history freeze — December 13, 2026

A synthetic 598-fix route reproduced the reported Travel history freeze. Opening or
refreshing the visible table took **7.0–9.3 seconds**. Of 46.6 seconds across six
refreshes, **45.9 seconds** was in `QTableWidget.setItem`: automatic content sizing
repeatedly measured the table while its 1,200 visible cells were being replaced.
The five-second refresh timer could therefore spend longer refreshing than its interval.
Route shaping and offline painting were small parts of the measured cost.

Metrics measurement tables and travel details now batch updates with automatic sizing
held until the complete batch is present. Existing cells are updated in place; identical
text is left alone, preserving selection and scroll. Column modes are restored and
measurement-row heights are sized once. The helper retains only font/geometry state,
without an extra cache of sensitive cell text. Privacy clearing removes the native cells.
The route overview still uses all displayed fixes and details still show the first 200.

Metrics navigation and timer ticks refresh the selected section. Travel navigation,
refresh and map actions no longer rebuild the hidden Overview; Overview navigation
does not recalculate hidden Daily overview cards. Explicit card-setting actions continue
to update those cards. Retention, route boundaries, source labels, map controls, response
bounds and privacy clearing retain their existing behavior.

Combined screen-time cards had a separate quadratic JSON ownership join. With 2,500
synthetic intervals, the aggregate took **4,759 ms** before and **18 ms** after sharing
the indexed ownership projection with Day Replay. Both returned the complete 12,500-second
total. Deleted-peer suppression, legacy-local attribution and per-device contributions
remain unchanged; no persistent index or schema migration was added.

The profiled 598-fix case improved to **117 ms on the first Travel switch, 49–50 ms on
subsequent switches and 42 ms per refresh**. An unprofiled benchmark with 2,500 usage
intervals, a saved combined card and 598 route fixes measured **52 ms for Metrics,
48 ms for Travel and 28 ms for a Travel refresh**. These are development samples,
including Qt event processing, not physical-device frame-rate or p95 guarantees.

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python scripts/benchmark_desktop_performance.py --usage-intervals 2500 --travel-fixes 598 --output .benchmark-data/metrics-travel-performance.json
python -m pytest tests/ui/test_metric_table_performance_ui.py tests/ui/test_metrics_ui.py tests/ui/test_travel_ui.py tests/test_combined_metrics.py tests/test_day_replay.py -q
```

Tests bound native delegate measurement work instead of wall time, check unchanged-cell
reuse and privacy reload, exercise 598 route fixes and the 200-row detail bound, prevent
hidden Overview/card refreshes, and apply the SQLite work budget to combined usage totals.


## Daily review and Places follow-up — December 13, 2026

The remaining Daily overview/review delay came from Day Replay's usage ownership join.
SQLite scanned history metadata for each usage interval, repeatedly parsing native IDs
from JSON. With 2,500 synthetic intervals and ownership rows, a profiled navigation call
took **4,555 ms**; 4,175 ms was SQLite execution. Materializing the ownership projection
and giving its native ID text affinity enables SQLite's automatic covering index. The
same profiled call took **93 ms** afterward. No persistent index, migration, record limit,
aggregate truncation or stored projection was introduced. Cursor totals still cover all
intervals, including records beyond the detail page, and retain source attribution,
midnight/DST clipping and legacy local-record fallback.

Places loaded the TLS trust store synchronously whenever it recreated its renderer. That
cost about **295 ms per visit** on this Windows machine. Transport/trust initialization now
happens on the existing map resource worker, with one initialization shared by that
client's four workers. Certificate verification, fixed origins, public-address checks,
no redirects, response/cache bounds and pause/cancellation checks remain enforced.
The native Places page paints before a 50 ms cancellable map-start timer initializes
Chromium. Leaving the page, hiding, privacy masking, network pause and shutdown cancel
the pending start; its callback also rechecks permission. Unchanged place/visit records
preserve row widgets, selection and scroll instead of rebuilding the list.

Profiled Places navigation improved from **726 ms cold / 295–302 ms repeated** to
**12 ms cold / 7 ms repeated**. Unprofiled samples during concurrent validation
measured **65–115 ms** for Daily review and **7–14 ms** for Places. These measure navigation
return and native controls, not completion of the online map. Chromium's first native
initialization still takes a few hundred milliseconds after the page appears; online
tiles load afterward. There is no claim of instant map readiness or a frame-rate guarantee.

Reproduce the current populated review and real-renderer navigation workload without
contacting providers or map servers:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python scripts/benchmark_desktop_performance.py --usage-intervals 2500 --online-map --output .benchmark-data/navigation-performance.json
python -m pytest tests/test_day_replay.py tests/test_places.py tests/ui/test_places_ui.py tests/ui/test_map_boundary_ui.py tests/ui/test_day_replay_ui.py tests/ui/test_logging_ui.py tests/ui/test_performance_ui.py -q
```

The map benchmark replaces resource fetches with offline failures before DNS/transport.
Regression coverage uses a SQLite instruction budget rather than timing to catch quadratic
queries, verifies complete local/shared/legacy totals, proves TLS setup runs in the resource
worker, and checks permission loss during setup and while map startup is queued.

## Initial investigation

The Windows freeze investigation reproduced long synchronous task-list rebuilds and
unnecessary recurring history queries using isolated, synthetic data. It did not read or
modify the user's live database.

The identified costs were:

- Navigating to Tasks recreated a widget tree for every task, including unchanged rows.
  Refreshing from the controller repeated the same work.
- Every five-second screen-time tick queried and rebuilt app and browser history even
  while another page was open. Browser history refreshed twice per tick. Metrics also
  refreshed twice through its action wrapper.
- Logging navigation refreshed Activity, Reflection and Daily overview together and
  repopulated task/list choices, regardless of the selected destination.
- Wrapping list rows parsed HTML and laid out a new `QTextDocument` on repeated paint
  and size requests. Summary cards also removed/reinserted their widgets on every resize.
- The one-second device-sync timer validated the shared folder before handing work to
  its worker. Disconnected SMB/cloud folders could therefore block the desktop event loop.

Tasks now show 100 matching records per page, with Previous/Next controls. Search, state,
date and sorting still apply to the full local task view, and unchanged row widgets are
reused. Only changed rows are replaced when identities/order stay the same. Page counts
and selection/scroll restoration remain explicit.

Collection and browser lease maintenance retain their existing cadence and consent,
pause, lock and error behavior. Background history refreshes now serve visible pages;
Daily overview can refresh its cards without rebuilding hidden history tables. Opening
Screen time or Metrics refreshes the view. Explicit queries and saved-setting actions
still refresh immediately. Logging navigation queries only its requested projection.

Readable lists use bounded in-memory document and size caches. Text, wrapping width,
font, checkboxes and selection colors participate in cache keys. Model changes/reset/removal
clear both caches, including privacy clearing. Summary cards reflow only when their column
count changes. No rendered cache is persisted or sent over the network.

Automatic sync performs folder validation and context/secret checks in its existing worker,
after pause/lock/masking gates. UI status reads saved configuration and last-run metadata
without probing a remote folder. Actual configuration and exchange retain path validation,
encryption, schema/category limits and permission checks. Folder failures are reported by
the actual exchange; a metadata-only status read is not a live connectivity test.

## Measurements

Single-run synchronous measurements on this development machine, with an offscreen Qt
window and 300 synthetic tasks:

| Workload | Before | After |
| --- | ---: | ---: |
| Tasks → Home → Tasks navigation calls | 2,742 ms | 54 ms |
| Unchanged task refresh | 1,129 ms | 2 ms |
| Three hidden app/browser/metric timer cycles | 166 ms | 11 ms |
| SQL statements for those hidden timer cycles | 330 | 6 |
| Three Logging destination queries | 117 statements | 39 statements |

A separate before/after rendering probe used 1,000 wrapping rows and 120 scrollbar moves,
processing Qt events after each move: scrolling took 746 ms before and 351 ms after.
Initial presentation in that probe took 552 ms before and 697 ms after; cache population
adds work on first display. The gain is in repeated layout/scrolling, not every first render.

A 10,000-task synthetic view rendered 100 row widgets; unchanged refresh took 14 ms,
initial rendering 298 ms, and the three navigation calls 182 ms in a concurrent validation
run. These are development samples, not frame-rate guarantees, p95 measurements, or a
claim that every release performance budget is met. CPU load, fonts, DPI and real history
affect timings. Physical-window interaction with the user's workload remains a manual check.

Reproduce the current workloads from the repository root:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python scripts/benchmark_desktop_performance.py --tasks 300 --output .benchmark-data/desktop-performance-300.json
python scripts/benchmark_desktop_performance.py --tasks 10000 --output .benchmark-data/desktop-performance-10000.json
python -m pytest tests/ui/test_performance_ui.py -q
```

The benchmark creates a temporary data root, replaces foreground sampling with an empty
observation and never starts provider refreshes. Reports contain timings/counts only.
Regression tests assert work bounds and behavior rather than machine-dependent timing:
hidden history is not read, collection continues, visible history refreshes once, daily
cards update, privacy clears caches, all 10,000 tasks remain searchable, unchanged rows are
reused, and folder preflight runs outside the calling thread.
