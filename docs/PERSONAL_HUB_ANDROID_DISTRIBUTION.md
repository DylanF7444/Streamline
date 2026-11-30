# Android APK delivery through Google Drive

The user authorized publishing updated companion APKs to **dafuh@illinois.edu** on
November 24, 2026. The connected Drive profile was verified, the folder was created in
that account's My Drive, and the current APK was uploaded and read back successfully.

- [Personal Hub APK Updates folder](https://drive.google.com/drive/folders/1sXUFjjcMN3th-z9klKYip2NGhLEXx_fr)
- [PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk)

Open Drive on the phone using the school account, open this folder, and download the APK.
Install it over the existing companion. Android may ask to allow installation from Drive
or the file manager. The same package identity and signing key are required for upgrades.
The APK remains a personal debug build; publishing it here does not make it a signed public
release or activate any recording or sharing permission in the app.

The folder retains its private owner-only sharing. No public or domain-wide sharing was added.
Bookmark or star the folder/file in Drive: each future Codex Android update replaces the
existing APK's bytes, so the file link stays the same. Do not upload health/location exports,
keys, credentials or databases to this delivery folder.

## Future update workflow

1. Complete Android changes and appropriate tests. Increase `versionCode` for each new
   distributable update so Android can recognize its upgrade order.
2. Run `scripts/build_android_steps.ps1`. Its JVM test, lint and APK build gates must pass.
   It creates the companion APK and `dist/android/drive-upload.json` with version, size,
   SHA-256, account and destination. The stable destination lives in
   `packaging/android-drive-publication.json` and the standing delivery requirement in
   the repository's `AGENTS.md`.
3. Select the connected Google Drive account whose verified email is `dafuh@illinois.edu`.
   Use `update_file` on the configured `file_id`, with the manifest's `apk_path` as
   `file_uri` and `application/vnd.android.package-archive` as the MIME type. Preserve the
   name, folder, file ID and private permissions. This publishes a new Drive revision
   instead of creating a new bookmark for every build.
4. Read Drive metadata back and verify file ID, name, parent folder and byte size against
   the build manifest. Report the existing file link after successful delivery. If upload
   fails or the account is unavailable, retain the local build/manifest and report it as
   pending rather than claiming delivery.
   After successful readback, mark the local manifest `uploaded` and record verification time.

The shell build prepares the upload manifest; it cannot invoke the Codex Drive connector
itself. Publication runs as part of the Codex update workflow, not as a scheduled watcher.
There is no new OAuth token, account password, machine-specific Drive mount or app-runtime
Drive dependency. Reconnecting an account may change its connector link ID; select it again
by verified email rather than copying a stale connector ID into the build script.

## Initial uploaded build

Latest verified update: **0.4.2, versionCode 6**, November 27, 2026. Adds configurable
15/30/60 minute automatic LAN sync, saved pause, automatic LAN selection after pairing,
and collection independent of queued transfer. Pairing and interval settings survive
restarts; travel retains separate consent. JVM tests (**31 passed**), lint, APK assembly,
signature verification and focused emulator tests (**15 passed**) passed. Size:
**38,562,261 bytes**. SHA-256:
`d4d4b3b7cb4a9128f667c67fd2f4d70026be6bccbe19f8f4e221b7c96a8d93f8`.
The stable file's name, ID, folder, size and private owner-only permissions were verified
after replacement in the school account. The local manifest is marked uploaded.

Previous verified update: **0.4.1, versionCode 5**, November 27, 2026. Adds visible pairing
progress and specific errors beside the pairing button, automatic feedback scrolling,
keyboard dismissal and validation of the complete enrollment before connecting.
Size: **38,529,489 bytes**. SHA-256:
`e8760c61dc45243919b8bd34763777faebe16fc3bfb13ac529d1edaa6b4b9024`.
The stable file's name, ID, folder, size and private owner-only permissions were verified
after replacement. The local upload manifest records successful publication. Install over
the existing companion to preserve its source IDs, readings and permissions.

Previous verified update: **0.4.0, versionCode 4**, November 26, 2026. Adds phone-local
app screen time with separate Usage access consent, daily/per-app review, pause and
deletion. Size: **38,904,288 bytes**. SHA-256:
`1d566ca88bd5811466f060b01d5519f92d4a8b04c8a4cb0ca250297e3eb844c0`.
The stable file's name, ID, folder, size and private owner-only permissions were verified
after replacing its bytes. The local upload manifest records successful publication.
See `PERSONAL_HUB_ANDROID_SCREEN_TIME.md` for setup and acceptance limits.

The following records the first upload for historical reference.

- App version: 0.3.0, versionCode 3.
- APK: Personal Hub Companion, `org.personalhub.metrics`.
- Size: 38,652,032 bytes.
- SHA-256: `e9e6c095a232767baa358d497f5bb6a38013dca254cc9437653502f14d13043d`.

The initial build includes steps and optional travel history. Source APK signature verification
and the existing Android/desktop checks are recorded in the implementation status.
