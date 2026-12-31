# Repository Guidelines

Personal Hub (user-facing name "Streamline") is a local-first Windows desktop app for daily
attention management: tasks, calendars, feeds, watches, message summaries, screen/browser
time, metrics, travel/location history, playback history and Day Replay. A companion Android
app delivers phone data. Everything is private, local and useful without AI or a cloud account.

## Structure

- `src/personal_hub/` — production package (Python 3.12, `src/` layout).
  - `app.py` → `bootstrap.py` (`build_hub_container`, the only composition root) →
    `controller.py` (`HubController`, the façade the UI calls) → `ui/desktop/` (PySide6).
  - Domain packages (`tasks/`, `calendar/`, `feeds/`, `watches/`, `messages/`, `metrics/`,
    `screen_time/`, `browser_time/`, `location_history/`, `places/`, `playback/`,
    `logging/`, `sync/`, `cloud_relay/`, …) generally follow `contracts.py` (Pydantic
    models) + `repository.py` (SQLAlchemy) + `service.py`.
  - `storage/database.py` owns the SQLite schema and stepwise migrations
    (`HubDatabase.CURRENT_SCHEMA_VERSION`).
  - `sync/v2/` is an **experimental, unwired** sync engine. Read
    `docs/PERSONAL_HUB_SYNC_V2_ADR.md` before touching it; do not wire it into
    `bootstrap.py`/the controller until its documented S1 gates are met. v1 sync is live.
- `personal_hub/` (repo root) is only a shim so `python -m personal_hub.app` works from a
  checkout; never add code there.
- `tests/` — pytest; `tests/ui/` needs Qt. `tests/*.test.cjs` are Node tests (browser
  extension, travel map) that pytest invokes.
- `contracts/` — JSON schemas and fixtures shared by Python and Kotlin. Regenerate the v2
  schemas with `python scripts/generate_sync_v2_contracts.py`; never hand-edit them.
- `mobile/android/` — Kotlin companion (`org.personalhub.metrics`, minSdk 28, targetSdk 35).
- `scripts/`, `packaging/` — test lanes, build, PyInstaller/Inno Setup, release checks.
- `docs/` — plan, status log, ADRs, privacy, user guide, release runbook.

## Commands

- Install: `python -m pip install -e ".[desktop,test,dev,ui-test,build]"`
- Run: `python -m personal_hub.app` (add `--data-dir <temp dir>` to avoid touching real data)
- Fast tests (default lane, non-UI): `powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1`
- Other lanes via `-Lane`: `core`, `ui`, `integration`, `architecture`, `release`,
  `phase1`–`phase7`, `all`. `all` takes roughly 20 minutes; run focused files with
  `python -m pytest tests/test_x.py -q` while iterating and the full lane before finishing.
- Lint/format: `python -m ruff format --check .` and `python -m ruff check .`
- CI also runs `python scripts/check_documentation_consistency.py` and
  `python scripts/check_personal_hub_imports.py`.
- Build/package: `powershell -ExecutionPolicy Bypass -File scripts/build_personal_hub.ps1`
- Android: `scripts/build_android_steps.ps1` (needs `JAVA_HOME` = JDK 17 and `ANDROID_HOME`;
  runs unit tests, lint and assembles the debug APK). `androidTest/` needs a device.

Test lanes are assigned by filename in `tests/conftest.py` (with `--strict-markers`). A new
integration, release or architecture test file must be added to the matching set there.

## Architecture and security

Read `docs/PERSONAL_HUB_IMPLEMENTATION_PLAN.md` and the latest entries of
`docs/PERSONAL_HUB_IMPLEMENTATION_STATUS.md` before product changes. Personal Hub must remain
useful without AI and must not import, package, or require Local Assistant (enforced by
`tests/test_boundaries.py` and `tests/test_isolation.py`). Preserve its separate
application/process identity, data directory, database, credential namespace, settings,
logs, installer, startup entry, and update channel (`config.py`). External content is
untrusted; retain schema validation, minimum read scopes, bounded responses, SSRF defenses,
sanitization, privacy masking, retention controls, and network-pause-before-network behavior.
Provider integrations are read-only unless the plan explicitly says otherwise.

- Qt is imported lazily, only after the instance lock and database are ready; non-UI modules
  must not import PySide6.
- Keep the UI thread responsive: timer-driven UI work takes database locks non-blockingly via
  `ui/desktop/database_access.py` (lock order: metrics repository, then database operation
  lock). Do not add blocking I/O or network calls on the Qt thread.
- Schema changes: bump `CURRENT_SCHEMA_VERSION`, add a forward migration step and a
  migration test. Never edit an existing migration step.
- Wire-format changes must update the Python contract, the Kotlin counterpart and the
  shared fixture in `contracts/` together.

## Conventions

Use pytest for tests, 4-space Python indentation, explicit imports, `snake_case` names for
modules/functions/variables, and `PascalCase` for classes and Pydantic models. Line length is
100 (ruff). Keep tests offline and deterministic with fake providers and temporary data roots.
Do not commit secrets, databases, generated artifacts, signing material, or machine-specific
settings.

Record notable changes as a new dated section at the top of
`docs/PERSONAL_HUB_IMPLEMENTATION_STATUS.md`, with the commands run and their real results.
Do not claim live-provider or on-device verification when only fakes or unit tests ran.
Update the user guide/privacy docs when behavior they describe changes.

## Android APK delivery

The user has authorized uploading every updated companion APK to their Google Drive account
`dafuh@illinois.edu`. After Android changes, run `scripts/build_android_steps.ps1`, then use
the connected Google Drive plugin to publish `dist/android/PersonalHubCompanion-debug.apk`
before calling the update complete. This is standing authorization; do not ask again for
the same APK upload. It does not authorize sharing location/step exports, credentials,
signing keys, databases, or other private data.
Increase Android `versionCode` (and `versionName`) in `mobile/android/app/build.gradle.kts`
for each new distributable app update.

The verified account, folder, and stable APK file are recorded in
`packaging/android-drive-publication.json`. The build creates `dist/android/drive-upload.json`
with the actual APK path, version and SHA-256 for the upload. Select the connector account
whose verified email matches that configuration; do not substitute a personal Google account.
Use Drive `update_file` with `file_uri` to replace the configured file's bytes in place,
preserving its file ID, name and folder. Read the file metadata back to verify its name,
parent and size, and include its existing download link in the handoff. Preserve private
sharing. Do not create a new APK file/link for each update or make the folder public.
After verified delivery, mark the local upload manifest `uploaded` with its verification time.

If Drive is unavailable, retain the APK and upload manifest and explicitly report delivery
as pending. The build script prepares publication; Drive transfer happens through the
connected plugin during the agent's session, not through a background watcher or stored token.
