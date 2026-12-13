# Desktop responsiveness — December 12, 2026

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
