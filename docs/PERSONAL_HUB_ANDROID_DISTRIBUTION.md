# Android APK delivery through Google Drive

Latest December 12 delivery: **0.8.4, versionCode 16** adds direct upload to a user-selected
shared folder for phone steps, app usage and travel. Each phone sharing choice is off by
default and separate from collection. Android's document picker grants folder access; passphrase
protection matches the Windows sync folder, while unencrypted mode requires an explicit choice.
If Android recreates the activity before folder setup completes, the passphrase is not guessed
or dropped: setup stops and asks the user to choose the folder and protection again. Folder
switches reload the saved sharing defaults after setup changes. The build's 48 JVM tests,
lint and APK assembly passed. The stable Drive file was replaced in place and read
back with the same name, folder, ID and owner-only permission. Size **38,922,890 bytes**; SHA-256
`24ce1bcd0e1749abce9d332c7145bbe65e38425b8747f980089eb5d0d393ccea`. The upload manifest is
marked uploaded, verified December 12, 2026 at 11:03 UTC. The existing download link is
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk).
Real document-provider and cloud-folder exchange still need acceptance on an Android phone and
the two PCs.

Previous November 30 delivery: **0.7.1, versionCode 11** additionally clears encrypted usage
acknowledgements under the transfer lock when phone history is deleted. Synchronous preference
writes prevent an in-flight transfer or restart from restoring that delivery cache. The stable
APK was replaced and read back at **39,522,556 bytes**, with the same name, folder and owner-only
sharing. SHA-256: `55738b892c6e1f35800eb201c45bd70beaf3058c6cd5c9eb75bffe1d677a977e`.
All 42 JVM tests, lint, assembly and debug signature verification passed. The new on-device
cache-deletion test compiled; physical execution remains a separate acceptance check.
`dist/android/drive-upload.json` is marked `uploaded`, verified November 30 at 16:52 UTC.

November 30, 2026 shared-device delivery: **0.7.0, versionCode 10** adds separately approved
phone app screen-time delivery over LAN/encrypted cloud, with revision acknowledgements and
PC-to-PC forwarding through the new desktop history sync. This build also includes the mobile
workspace below. All **42 JVM tests**, Android lint, APK assembly, instrumentation APK compilation
and debug signature verification passed. The stable school-account APK was replaced in place
and read back at **39,520,824 bytes**; its name, parent folder and owner-only sharing were verified.
SHA-256: `4d87c061c0932eac581c7ace3fb8d71dc9b5b44e35b309086a4a1fdf9e41ac64`.
The local `dist/android/drive-upload.json` is marked `uploaded`, verified November 30 at
16:33 UTC. See [two-PC and phone setup](PERSONAL_HUB_DEVICE_SYNC.md). Physical-phone and
two-real-PC acceptance are separate from these deterministic build and delivery checks.

November 30, 2026 delivery: **0.6.0, versionCode 9** adds desktop Tracking/Logging
review and offline task/progress/reflection capture. See
[setup and boundaries](PERSONAL_HUB_MOBILE_WORKSPACE.md). The existing stable APK
was replaced in the school account and read back: **38,775,249 bytes**, SHA-256
`81675f45484b6653b2e6d6bb6c12a32c68244f8bff3e15a4bb8ea3cf9a70d494`.
Its name, folder and private owner-only sharing remain unchanged. All 39 JVM tests,
lint and APK assembly passed; device-test APK compilation and APK signature verification
passed. No phone/emulator was attached, so device execution remains pending.
This delivery was built in an isolated checkout of baseline `e23a7dc` plus this mobile
review/capture change. Concurrent schema-22/shared-history/phone-screen-time work is
excluded. Its verified upload manifest is in the isolated checkout's
`dist/android/drive-upload.json`, marked `uploaded` with verification time.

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
