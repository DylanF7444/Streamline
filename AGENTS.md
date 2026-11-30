# Repository Guidelines

## Structure

Personal Hub is a Python 3.12 project using a `src/` layout. Production code lives in
`src/personal_hub/`; regression and UI tests live in `tests/`; release tooling is in
`scripts/` and `packaging/`; product and release documentation is in `docs/`.

## Commands

- `python -m pip install -e ".[desktop,test,dev,ui-test,build]"`
- `python -m personal_hub.app`
- `powershell -ExecutionPolicy Bypass -File scripts/test_personal_hub.ps1 -Lane all`
- `python -m ruff format --check .`
- `python -m ruff check .`
- `powershell -ExecutionPolicy Bypass -File scripts/build_personal_hub.ps1`

## Architecture and security

Read `docs/PERSONAL_HUB_IMPLEMENTATION_PLAN.md` and
`docs/PERSONAL_HUB_AGENT_HANDOFF.md` before product changes. Personal Hub must remain useful
without AI and must not import, package, or require Local Assistant. Preserve its separate
application/process identity, data directory, database, credential namespace, settings,
logs, installer, startup entry, and update channel. External content is untrusted; retain
schema validation, minimum read scopes, bounded responses, SSRF defenses, sanitization,
privacy masking, retention controls, and network-pause-before-network behavior.

Use pytest for tests, 4-space Python indentation, explicit imports, `snake_case` names for
modules/functions/variables, and `PascalCase` for classes and Pydantic models. Keep tests
offline and deterministic with fake providers and temporary data roots. Do not commit
secrets, databases, generated artifacts, signing material, or machine-specific settings.

## Android APK delivery

The user has authorized uploading every updated companion APK to their Google Drive account
`dafuh@illinois.edu`. After Android changes, run `scripts/build_android_steps.ps1`, then use
the connected Google Drive plugin to publish `dist/android/PersonalHubCompanion-debug.apk`
before calling the update complete. This is standing authorization; do not ask again for
the same APK upload. It does not authorize sharing location/step exports, credentials,
signing keys, databases, or other private data.
Increase Android `versionCode` for each new distributable app update.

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
connected plugin during the Codex update, not through a background watcher or stored token.
