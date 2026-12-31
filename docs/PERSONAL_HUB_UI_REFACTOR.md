# Personal Hub UI refactor

Scope: implement the reviewed native desktop, companion and browser/tray drafts
while preserving existing data, actions, saved preferences and privacy boundaries.
The current shared-folder-only phone workflow takes precedence over legacy
LAN/cloud setup shown in the design reference. No new collection or provider scope
is part of this work.

## Work and acceptance

- [x] Shared native workspace primitives, palette, spacing and keyboard focus.
- [x] Shell, compact clock, Tracking/Logging switch, global pause/privacy actions.
- [x] Separate News and Watches; preserve legacy Watchlists routes and all feed/watch actions.
- [x] Categorized Settings, Devices/Sync shortcuts and Travel shortcut.
- [x] Home, Tasks, Calendar, Inbox and Sources layout consistency.
- [x] Logging list/detail layouts; preserve complete replay, usage and metric review.
- [x] Places/Travel review and maintenance controls remain available offline.
- [x] Android feature navigation, theme and independent permission/recording controls.
- [x] Browser popup hierarchy and tray status, without new permissions or network.
- [x] Offline functional/privacy regressions, compact/large-text native renders.
- [x] Android tests/lint/build, version increment and stable private Drive publication.
- [x] Desktop build/package isolation, user-guide updates and validation record.

Existing uncommitted feature work is the baseline. No database migration, history
rewrite, default collection change or permission expansion is intended. Keep
source freshness, snapshot age, original device ownership, overlapping measures,
GPS gaps, explicit Google sync and memory-only message bodies truthful.

## Validation

Focused native checks cover split News and safe summary selection, all Settings control
instances and signals, shortcut ownership, independent global pause/masking, lock, failed
reflection saves, import review invalidation and clearing on privacy transitions, and
unpacked-extension stylesheet delivery. The full page/section inventory fits 720 × 460
at 175% text with high contrast. Native synthetic screenshots are kept under ignored
`.benchmark-data/ui-refactor/`; they contain no installed profile or provider content.

Extension Node tests: 22 passed. Companion 0.11.1 (27): 62 JVM tests, lint and APK build
passed, plus nine current emulator UI tests covering navigation, steps, timezone,
usage history/timeline, icons and confirmed travel/usage deletion. Initial emulator
snapshot startup and a memory-limited instrumentation run failed; a read-only cold boot
and isolated instrumentation runs passed without relaxing collection/deletion assertions.

The final 39,119,722-byte companion replaced the configured stable private Drive file
in the verified school account. Readback verified name, parent, size, owner-only sharing
and SHA-256 `c7ea4ba5e8dbcb677d4b74eef8e95dbb4ac1b39b8843fb4e4a3b1ede54ab3eed`.
`dist/android/drive-upload.json` records uploaded status and verification time. No
phone history, credentials or location exports were uploaded.

The first full run passed 956 tests and exposed one Screen time vertical-scroll regression.
Its recording disclosure now shares the responsive title/action row. All 18 focused
workspace, Screen time, import and extension-export checks passed after that correction;
the fresh complete Hub lane then passed **960 tests in 808.76 seconds**. The existing
Qt date-time deprecation warning remains. The accelerated seven-day bounded-growth
reliability scenario also passed. Ruff format/lint, documentation consistency, import
boundary and whitespace checks passed.

Both Windows binaries rebuilt under `dist/ui-refactor/`, preserving the running helpers
in the original output directory. The initial build script stopped at the regression
failure; after the correction its regression, reliability and packaging gates were
completed separately with the alternate output path. Archive and Analysis verification
passed without forbidden dependencies. Additional verification found both new UI modules,
the updated Screen time workspace and byte-identical popup HTML/CSS/manifest in the archive.
The helper excludes Qt, Local Assistant and development tools; the extra Hypothesis/mypy
exclusions remove optional build-time packages without changing its runtime code.
Packaged `--help` exited with code 0. Checksums and reports are under the ignored
`.benchmark-data/ui-refactor/` directory. Source and user documentation are updated.

The Windows candidate is unsigned. Inno Setup is unavailable, so no updated installer was
compiled. No installed app or running browser helper was restarted. Launch the executable
in `dist/ui-refactor/` to review the packaged UI, or restart the source-based app. Re-export
extension 0.1.11 from that updated Hub into the existing extension folder and reload it.

Physical-device, provider-account, screen-reader and signed release acceptance remain
separate from deterministic local checks.
