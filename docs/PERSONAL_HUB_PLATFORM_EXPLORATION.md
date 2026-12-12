# Personal Hub performance and platform exploration

Date: December 12, 2026. Status: exploratory assessment; no platform decision or
product changes. Scope: Windows desktop, with Android considered for migration impact.

## Recommendation

Improve and measure the current Python/PySide6 implementation before committing to
a full rewrite. The investigation found substantial window construction and styling
cost even with an empty database. It did not establish that Python computation or
Qt's rendering engine is the limiting factor during normal use.

If a different framework is still desirable, the strongest candidates are:

- **Qt Quick/QML with the existing Python services** for a gradual UI replacement.
- **C#/.NET with WPF** for a Windows-focused rebuild. Evaluate WinUI separately if
  contemporary Windows styling is a principal product requirement.
- **Tauri with a TypeScript frontend and Rust core** if web UI development and
  future desktop platform expansion justify a larger architectural change.

These are engineering judgments about fit and migration cost, not measured speed
rankings. No alternative implementation was built or benchmarked in this exploration.

## Observed implementation

The current stack is Python 3.12, PySide6 Widgets, SQLAlchemy/SQLite, Pydantic,
aiohttp and cryptography. Maps use an isolated, lazily created Qt WebEngine renderer.
Android already uses Kotlin, Jetpack Compose, Room and WorkManager.

Useful boundaries already exist: repositories, provider adapters, typed contracts,
and a controller sit behind the desktop presentation layer. However, replacing the
UI is more than substituting controls: the desktop coordinators also wire collection,
transfers, timers, privacy and lifecycle behavior.

Concrete candidates for performance work:

| Observation | Repository evidence | Implication |
| --- | --- | --- |
| Major page objects are constructed before the window is shown. | `src/personal_hub/ui/desktop/main_window.py`, `PersonalHubMainWindow.__init__`; `application.py`, `run_hub_desktop` | Defer unopened pages and their presentation data. Keep background collection independent of page creation. |
| Application configuration applies a base stylesheet; accessibility/theme setup applies application and window styles. | `main_window.py`, `_configure_application`, `create_application`, `apply_accessibility_preferences` | Measure and consolidate style application, retaining scale, contrast and theme behavior. |
| Coordinator initialization calls `render_all`, including projections for multiple destinations. | `src/personal_hub/ui/desktop/application.py`, `HubDesktopCoordinator.__init__`, `render_all` | Show the selected destination first and load other views when needed. |
| A task-surface render calls Logging refresh; that refresh queries its pages, with an explicit visibility gate for Weekly review. | `application.py`, `render_task_surfaces`; `logging_coordinator.py`, `refresh`, `query` | Use change-specific invalidation and visibility checks to avoid rebuilding unrelated views. |
| Local storage measurement walks the data directory synchronously during rendering. | `application.py`, `_refresh_local_storage_usage`; `src/personal_hub/storage/usage.py` | Cache or move the scan to a worker; avoid tying initial display to backup-directory size. |
| Day Replay runs a 250 ms playback timer and computes cursor stats through providers; usage providers execute SQLite aggregates. | `src/personal_hub/ui/desktop/day_replay.py`, `render_cursor`; `src/personal_hub/logging/replay.py`, `UsageStatProvider.through` | Measure realistic histories. Consider bounded day-level interval projections or asynchronous aggregate queries with stale-result cancellation. |
| Provider refreshes already use worker threads. | `application.py`, refresh `QThread` classes | Moving network calls off the UI thread is already part of the implementation. Local query and render costs still need attention. |

The query and replay observations identify work to profile; they are not evidence
that large histories currently exceed a particular latency budget. Any cached replay
projection must preserve full totals beyond displayed detail limits, interval overlap,
device attribution, timezone boundaries, deletion and masking behavior.

## Small local timing sample

Three fresh Python processes used Python 3.12.6 and PySide6 6.12.0. Each used a new
temporary Hub data directory, no provider accounts, network refresh paused, app/site
recording startup disabled, and a fake foreground observer returning no observation.
Qt ran with `QT_QPA_PLATFORM=offscreen`; no online map was opened and startup provider
refresh was not invoked.

The probe timed imports, container setup, `create_application`,
`create_main_window`, `HubDesktopCoordinator`, and `window.show()` followed by one
`processEvents()`. It then timed five direct `render_task_surfaces()` calls. Timings
used `perf_counter`; child widget counts used `findChildren(QWidget)` after display.
The inline probe ran through `.venv/Scripts/python.exe -`; it changed no source files.

| Stage, milliseconds | Run 1 | Run 2 | Run 3 |
| --- | ---: | ---: | ---: |
| Backend imports | 1,299.2 | 851.7 | 844.9 |
| Desktop imports | 616.8 | 301.6 | 295.5 |
| New container and probe settings | 994.9 | 589.2 | 587.7 |
| QApplication setup | 43.3 | 7.6 | 7.2 |
| Window construction | 2,429.1 | 2,158.3 | 2,192.8 |
| Coordinator initialization | 432.9 | 422.9 | 408.9 |
| Show and event processing | 138.6 | 133.9 | 135.0 |
| Total measured interval | 5,954.7 | 4,465.1 | 4,472.0 |

All three runs had **3,078 descendant QWidgets**. The fifteen subsequent empty
task-surface refreshes ranged from **23.6 to 26.4 ms**.

A separate `cProfile` run around window construction recorded **2.117 seconds**
total. `QApplication.setStyleSheet` accounted for **1.236 seconds** across two calls;
`apply_accessibility_preferences` had **1.473 seconds** cumulative time.
`_build_shell` had **0.491 seconds** cumulative time. These are overlapping profiler
measurements and must not be added together.

The sample makes styling and eager construction credible optimization candidates.
It does not establish a production startup baseline: it includes first-time database
setup, excludes interpreter launch and packaged bootloader time, and uses offscreen
rendering. Three runs cannot establish p95 latency. Memory, idle CPU, GPU frame times,
large histories, and alternative platforms were not measured. Existing reliability
tooling's `tracemalloc` figures are not total Qt/WebEngine process memory.

## Framework comparison

Migration cost below is relative and assumes preserving today's behavior.

| Direction | Potential benefit for this app | Main cost or uncertainty | Relative migration cost |
| --- | --- | --- | --- |
| Improve current PySide6 Widgets | Directly addresses observed styling/construction cost; retains providers, storage and UI tests. | Must introduce lazy views and narrower refreshes carefully. Existing Qt/Python baseline remains. | Low to medium |
| Qt Quick/QML + Python | Retained scene graph and graphics batching are useful for animated dashboards and timelines. Existing domain services can remain. | New QML presentation, bindings and UI tests; Python/SQL work still requires proper scheduling. Packaging currently excludes Qt Quick/QML modules. | Medium |
| C#/.NET + WPF | Windows-only desktop fit, data binding and virtualized lists; plausible replacement for Python services over time. | Port or bridge application logic, Windows collection, vault, integrations, sync and release tooling. Web maps still need an embedded renderer or a different map solution. | High |
| C#/.NET + WinUI | Alternative when Windows-native styling is a key goal. | Separate controls, deployment and performance evaluation; visual modernization alone supplies no performance evidence. | High |
| C#/.NET + Avalonia | Relevant if Windows, macOS and Linux become product targets. | Broad service port; supported platform tiers and native integration behavior need validation. | High |
| Tauri + TypeScript UI + Rust | Web-oriented dashboard/chart/map composition; native core can own data and background work. Uses the system webview. | Full UI replacement and either a Python worker or service rewrite. Webview processes and IPC must count in memory/latency results. | High |
| Flutter/Dart | Worth considering if substantial desktop/mobile UI sharing becomes a product objective. | Rebuild desktop and companion presentation; platform-specific collection and permissions still need native integration. | High |
| C++ + Qt/Qt Quick | Candidate for measured CPU-bound paths or a deliberately native core. | Broad port and additional memory/concurrency engineering; no evidence yet that Python CPU execution is the principal problem. | High |

Qt Quick's scene graph can batch graphics operations, but its documentation still
requires avoiding blocking UI work. This supports a rendering hypothesis, not a
guarantee of faster startup. See the [Qt scene graph documentation](https://doc.qt.io/qt-6/qtquick-visualcanvas-scenegraph.html)
and [Qt performance guidance](https://doc.qt.io/qt-6/qtquick-performance.html).

[WPF runs on Windows](https://learn.microsoft.com/en-us/dotnet/desktop/wpf/overview/)
and supports [UI virtualization](https://learn.microsoft.com/en-us/dotnet/desktop/wpf/advanced/optimizing-performance-controls).
UI virtualization does not itself page the underlying data. [WinUI](https://learn.microsoft.com/en-us/windows/apps/get-started/start-here)
is a separate candidate; [Avalonia's supported platforms](https://docs.avaloniaui.net/docs/supported-platforms)
make it relevant if the target operating systems change.

[Tauri uses a Rust core and system webview processes](https://v2.tauri.app/concept/process-model/),
including WebView2 on Windows. A smaller download from reusing the system webview
does not establish lower runtime memory than this Qt app. Its [capabilities](https://v2.tauri.app/security/capabilities/)
are useful boundaries but do not replace Hub validation and permission checks.

Flutter still requires [platform integration](https://docs.flutter.dev/platform-integration/platform-channels)
for native functionality, and [its performance guidance](https://docs.flutter.dev/perf/best-practices)
also calls for lazy lists and controlled rebuild work. The existing Android app is
already native; replacing it solely for presumed speed has no evidence from this study.

Electron would not be my initial performance-focused experiment: its
[Chromium-derived process model](https://www.electronjs.org/docs/latest/tutorial/process-model)
adds a different runtime architecture without addressing the observed refresh work
by itself. This assessment does not claim a measured Electron-versus-Qt result.

## Experiment and decision gates

1. **Establish a representative baseline.** Measure packaged cold and warm startup
   separately on reference hardware with an existing database. Measure time until
   the selected page is usable, navigation and mutations, UI event-loop stalls,
   idle CPU, and total process-tree private bytes and working set. Include maps
   closed and open. Use generated histories and fake providers, not private exports.
2. **Improve the current implementation.** Consolidate stylesheet initialization,
   defer unopened pages, narrow Logging refreshes, and measure local queries and
   storage scans. Measure each change against the same dataset and machine.
   Also compare installed one-folder packaging with the current one-file target:
   [PyInstaller documents extraction overhead at startup](https://pyinstaller.org/en/stable/operating-mode.html).
3. **Build one comparable alternative slice if warranted.** Prefer Qt Quick for
   incremental replacement, WPF for a deliberate Windows rebuild, or Tauri if web
   UI/platform expansion is a priority. Include Today/tasks and a data-heavy Daily
   overview/replay view; exercise navigation, one task mutation, background work,
   lock/masking and an embedded map. A static shell is not a fair comparison.
4. **Compare release builds with equivalent features.** Retain the plan's warm
   launch under 2 seconds, local Today navigation under 100 ms, local task mutation
   under 100 ms p95, and idle memory under 200 MB as targets. Define memory accounting
   consistently across frameworks, including workers and webviews. Use repeated
   interaction runs sufficient for tail latency and separate startup distributions.
5. **Adopt only with demonstrated benefit.** An alternative should meet the budgets
   and deliver a meaningful, repeatable improvement over the optimized current
   build on the problematic workflow, with a credible feature-parity and maintenance
   plan. Agree the required improvement before the spike; do not infer it from
   language or framework reputation.

## Migration boundaries

A Qt Quick experiment can call existing services in-process. WPF or Tauri could
initially communicate with a dedicated Hub Python worker through a versioned,
bounded protocol over a per-user access-controlled local channel. This avoids an
immediate provider/security rewrite, but retaining Python plus another runtime may
increase total footprint. Treat that as a transition option to measure.

Keep one owner of database writes. Do not let both old and new application backends
mutate the same production database independently. Prototypes use synthetic data
or isolated database copies. A production migration needs backup, schema/version
compatibility, controlled cutover and rollback before either application writes.

Preserve source/device identities, reporting timezones, encrypted sync formats,
revision and deletion semantics, Android/browser contracts, and explicit permissions.
Port validation, SSRF defenses, sanitization, bounded responses, retention, privacy
masking and pause-before-network behavior with regression coverage. Never expose
credentials or arbitrary SQL/execution commands to a web frontend.

The released replacement must retain Personal Hub's independent application,
process, data, credential, installer, startup and update identity relative to Local
Assistant. Core workflows remain local-first and usable without AI. A platform
change must not silently replace these product boundaries.

## Exploration validation

This work consisted of repository inspection, three isolated timing probes, one
constructor profile, and official framework documentation review. No application
source, Android code, installed application, private data or release artifact changed.
No alternative-platform benchmark or full regression-suite result is claimed.
