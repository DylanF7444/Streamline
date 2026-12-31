# Android APK delivery through Google Drive

## January 1, 2027 unlock and app-switch delivery (deferred)

Companion **0.14.0 (37)** is built at `dist/android/PersonalHubCompanion-debug.apk` and was
installed in place on the user's phone over USB. No Google Drive connector was available, so
the stable Drive APK is still 0.13.2 (36) and `dist/android/drive-upload.json` remains
`upload_required`. Companion **0.14.1 (38)** followed over USB the same day. The user then
deferred installer and Drive delivery until they ask for it.

## December 31, 2026 failed automatic-job repair delivery

Companion **0.13.2 (36)** replaces a persisted failed automatic-sync job when scheduling
is reconciled, while preserving healthy/running job identity and enqueue time. Sharing,
receiving and recorder permissions remain unchanged. The official build passes 91 JVM
tests, lint and assembly; the cold-boot emulator run reports **OK (72 tests)**, with two
optional legacy desktop-fixture skips. The existing signing certificate matches.

The stable private school-account APK was replaced in place. Metadata readback verifies
the existing ID/name/folder, owner-only sharing, **40,145,777 bytes** and SHA-256
`8f281a19389b8edb9c5564c48255cd0359dfdb2de5b3bc5a6cceaeae6562514b`.
The upload manifest is marked verified uploaded. Use the existing
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk)
link. The available PC/phone have migrated to v2. The physical 35→36 update preserves
all native/v2 rows and preferences, and the previously active recorders were restarted.
The failed periodic job is replaced. Its next unforced scheduled exchange passes with
the phone asleep and companion backgrounded: two batches published and no queued
publications/import staging. Longer interruption/growth acceptance remains separate.

## December 31, 2026 travel upload repair delivery

Companion **0.13.1 (35)** streams legacy shared-folder travel archives to avoid a
reproduced out-of-memory failure, verifies written bytes and distinguishes protection,
profile, access and size failures. Phone originals, source IDs and sharing choices remain.
The existing legacy record/file limits remain; installing this APK does not activate
incremental sync or upgrade Windows. See [travel upload details](PERSONAL_HUB_LOCATION_HISTORY.md).

`scripts/build_android_steps.ps1` passed all **91 JVM tests**, lint and APK assembly.
The full emulator run reports **OK (70 tests)**, including all three new storage/upload
regressions; two optional legacy live-desktop transport fixtures were skipped because
their private harnesses were unavailable. APK v2 signature verification passed with the
existing development certificate. No physical phone was connected for crash-log or
installation verification.

The connected school-account Google Drive plugin replaced the stable APK in place.
Readback verified the original ID/name/parent, owner-only sharing, **41,553,124 bytes**
and SHA-256 `d79239abc4a60360ad2ed20e4b335338f4e7f75a73a25500e880076ce99108bc`.
The upload manifest is marked uploaded with verification time. Install
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk)
over the existing app, reopen it, restart travel recording if needed and retry the upload.

## December 31, 2026 incremental sync candidate delivery

Companion **0.13.0 (34)** adds durable incremental history publication, supported-history
receiving, applied acknowledgements, SAF prefix resume and private checkpoint rejoin.
Installing it preserves existing v1 selection and sharing choices; v2 activation is
explicit after the Windows upgrade. Unsupported mobile task/calendar/reflection streams
remain unacknowledged. See [Device sync](PERSONAL_HUB_DEVICE_SYNC.md) for setup, storage,
retained-original and best-effort scheduling limits.

The official Android build script passed JVM tests, lint and assembly. The final
emulator run reports **OK (67 tests)**, with the two optional live desktop transport
fixtures skipped because their receiver/pairing harnesses were not configured. APK v2
signature verification passed with the existing development certificate. The physical
phone remains on 0.12.0 (33); its USB reconnection, final provider probe and in-place
upgrade checks remain pending. No regression instrumentation was run on that phone.

The connected school-account Drive plugin replaced the stable file in place. Readback
verified its unchanged ID/name/folder and owner-only sharing, **40,736,729 bytes**, SHA-256
`0832a858c815b314982eb489a0269079793c152efa6cebf90a372d585a5b2767`.
The local upload manifest is marked uploaded with verification time. Download
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk).
This delivery does not establish live v2 cutover, unavailable second-PC acceptance,
physical battery reliability or the actual 24-hour/seven-day soak gates.

## December 30, 2026 adaptive travel delivery

Companion **0.12.0 (33)** adds adaptive moving/stationary location requests, recording
health, indexed history and 2,000,000-point local capacity while retaining 90-day expiry.
Fixed sampling remains selectable. The separate 50,000-record shared-folder limit is
unchanged and over-capacity uploads fail explicitly without truncating phone history.
All **84 JVM tests**, lint, assembly, **seven emulator tests** and **83 desktop compatibility/
UI tests** passed; APK v2 signature verification passed. Physical battery/overnight reception
acceptance remains outstanding. Manual restart after reboot/termination is unchanged.

The school-account stable file was replaced in place through the connected Drive plugin.
Readback verified the original file ID/name/folder and owner-only sharing, **40,260,621 bytes**
and SHA-256 `aeb423937b2a15c5e1140f6fd6fa86521c8fe33df92d7fa0545b560171265b7b`.
The local upload manifest records uploaded status and verification time. Download
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk),
install over the existing app, open Travel and start recording. Adaptive sampling is on
by default; choose detailed five-second sampling or disable adaptive mode in Travel settings.
Windows needs no rebuild for this Android update. See
[travel behavior and limits](PERSONAL_HUB_LOCATION_HISTORY.md).

## December 30, 2026 sync capacity delivery

Companion **0.11.6 (32)** matches Windows shared-history capacity: 64 MiB validated
plaintext, 96 MiB file envelopes and a 256 MiB actual-byte profile-discovery budget.
Existing 50,000-record bounds, formats, protection and sharing choices remain. Update
every participating PC and install this companion before exchanging larger files.
All **74 JVM tests**, lint and assembly passed. The school-account stable APK was replaced
in place and read back with its original ID/name/folder and owner-only sharing:
**39,136,106 bytes**, SHA-256
`ff55259a73b312f33411a8cfb34b88332b7a26778ac413f6dd83490b2e658a8f`.
The upload manifest is marked uploaded with verification time. Download:
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk).

## December 28, 2026 sensor replay delivery

Companion **0.11.5 (31)** adds observed sensor step intervals for Daily Replay, grouped
by minute with actual event endpoints and explicit batch/gap precision. Daily totals,
identities and revisions survive the schema 3 upgrade. Existing Windows replay already
supports these metrics v2 intervals. Earlier daily-only steps cannot be retimed.

The build script passed **72 JVM tests**, lint and assembly; **17 emulator tests** and
**976 desktop tests** passed. APK v2 signature verification passed.
The connected school Drive account replaced the stable file's bytes in place.
Metadata readback verified its original ID/name/folder, owner-only sharing,
**40,173,013 bytes** and SHA-256
`0e4e944fc72a6260d902b68c32c5626885c7502f43daada0d670cecbfb10ffcb`.
The local manifest is marked uploaded with its verification time. Download
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk),
install over the existing app, start counting if paused, then upload/sync the approved
shared folder and open Daily overview with Steps enabled. Real-phone pedometer accuracy,
screen-off batching and battery use remain physical-device checks. See
[sensor replay semantics](PERSONAL_HUB_ANDROID_STEPS.md).

## December 28, 2026 weak-signal correction

Companion **0.11.4 (30)** retains imprecise GPS observations and adds clearly labeled
network fallback instead of waiting indefinitely for a precise satellite fix. All 66 JVM
tests, lint, assembly and debug v2 signature verification passed. The stable school-account
APK was replaced and read back at **39,136,106 bytes**, SHA-256
`ecae8e0114c0a31eb10b53c86e0750b5f4769d2d65247a7e7ffa95c1a9ee2c5d`.
Name, file ID, parent folder and owner-only sharing are preserved. The local upload manifest
is marked uploaded. Install over the existing app, start recording, and leave the default
approximate fallback enabled for indoor/GPS-loss coverage. Real-device reception still
requires acceptance. Download:
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk).

## December 28, 2026 app-name delivery

Companion **0.11.3 (29)** introduced Android display names with actual used-app icons through
the existing approved usage snapshot. The current **0.11.4 (30)** APK retains this fix.
JVM tests (**65**), lint and assembly passed. The private school-account stable file was
replaced in place and verified by metadata readback:
**39,136,106 bytes**, SHA-256
`ecae8e0114c0a31eb10b53c86e0750b5f4769d2d65247a7e7ffa95c1a9ee2c5d`.
The file ID, name, parent folder and owner-only sharing were preserved; `drive-upload.json`
is marked uploaded with verification time. Install over the existing companion and exchange
the shared folder after updating the Windows PCs. Download:
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk).

## December 26, 2026 delivery

Companion **0.11.1 (27)** adds separate feature navigation and light/dark themes while
preserving the recording, permission and shared-folder controls. The 0.10.4 (25) update
fixes five-second GPS cadence, retains stationary fixes,
applies frequency changes during recording, records GPS only and shows signal gaps.
JVM tests, lint and assembly passed. The school-account stable APK was replaced in place
and read back at **40,078,169 bytes**, SHA-256
`00b83a2b47595b4bccbddedcb0f3357f238a0b87d7d7317383851bdd8a0508fe`.
Its existing file ID, name, folder and owner-only sharing were verified; the local upload
manifest is marked uploaded. Download:
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk).
Real-phone five-second reception, screen-off behavior and battery use remain manual checks.

Latest December 24 delivery: **0.10.3, versionCode 24** fixes mixed GPS/network travel
recording by preferring fresh precise GPS observations, including stationary observations
that do not create a new saved movement. Network fallback and approximate-only recording
remain available. All **63 JVM tests**, Android lint and APK assembly passed. The stable
private school-account file was replaced in place and read back with its original ID,
name, folder and owner-only permission. Size **39,086,954 bytes**; SHA-256
`a5e7be08abd6c05017310cef91e5e14aa51e902b29bab0a72dd6a00ea2f3458e`.
The local upload manifest is marked uploaded with verification time. Download
[PersonalHubCompanion-latest.apk](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk)
and install over the existing companion, then resume travel recording. Physical Galaxy
accuracy and battery checks remain separate from the deterministic build gates. See
[GPS and network-provider alternation](PERSONAL_HUB_LOCATION_HISTORY.md).

Previous December 12 delivery: **0.8.4, versionCode 16** adds direct upload to a user-selected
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
