# Android app screen time

November 30, 2026: companion 0.7.0 adds separate phone/PC approval to send retained daily app
totals through existing pinned LAN or encrypted cloud delivery. Windows can then forward
those totals through separately enabled usage sharing. Collection remains independent.
Follow [Desktop, laptop and phone](PERSONAL_HUB_DEVICE_SYNC.md).

Personal Hub Companion 0.4.0 (versionCode 4) adds separately enabled phone app usage
alongside steps and travel. Install the updated APK over the existing companion using
the [private download link](https://drive.google.com/file/d/1XRx3-1AmQVLwucPowTpmzLtAZOrwE4yI/view?usp=drivesdk).

## Setup and review

1. Open **Screen time** in the companion and tap **Allow Usage access**.
2. In Android Settings, select Personal Hub Companion and allow usage access. Return
   to the companion and tap **Enable screen time**. Permission alone does not start it.
3. Open **Review screen time and privacy** for today's total, every recorded app ranked
   by duration, and previous/next-day controls. **Today** returns to the current date.
4. **Pause screen time** stops collection while preserving saved totals. Enabling again
   starts from that moment; paused periods and pre-consent history are never imported.
5. **Delete phone screen time history** requires confirmation, pauses collection, and
   clears saved totals/checkpoints. Android's own usage history is unchanged. A future
   enable starts fresh. Revoke Usage access in Android Settings when desired.

Daily totals stay on the phone unless separately enabled for delivery. Windows keeps received
phone totals distinct from PC intervals under **Screen time → Usage by device**. No standalone
phone screen-time export is included. APK distribution Drive is never used for usage data.

## Collection and accuracy

Android's [UsageStatsManager](https://developer.android.com/reference/android/app/usage/UsageStatsManager)
provides foreground activity, screen, lock and shutdown events.
Only the most recently resumed activity counts. Matching pause, screen-off, lock and shutdown
events close that time. Overlapping apps never add two durations simultaneously; split-screen
and picture-in-picture can differ from Digital Wellbeing. No idle inference is attempted.
Missing manufacturer events can overcount or undercount, so these are approximate usage totals.
App names are resolved locally when available, with package IDs as a fallback; the app requests
no permission to enumerate all installed packages.

Collection runs every 30 seconds while the companion is resumed and through the existing
approximately 15-minute WorkManager job in the background. No new foreground service,
notification or boot receiver is added. Android battery policy, force-stop, reboot and locked
credential storage can delay checks. WorkManager resumes scheduled checks when Android permits.
Raw Android history is retained by the system for only a few days; after more than 24 hours
without collection the companion queries only the most recent 24 hours, resets stale foreground
state and shows an incomplete-history warning. It never estimates the omitted time.
Events are processed with a five-second delivery delay; **Pause** finishes through the current
time. Events delivered later than a saved checkpoint may be missed. Backward clock changes
suspend advancement until wall time catches the checkpoint, avoiding duplicate durations.

Checkpoints and daily totals commit together, so repeated refreshes and process restarts do not
duplicate duration. Midnight splits use the reporting timezone saved when screen time was first
enabled, including 23/25-hour daylight-saving days. That timezone appears with the last-save time
and stays fixed across phone timezone changes until screen-time history is deleted.

## Privacy and retention

Usage access is sensitive: it allows reading app activity metadata. Personal Hub retains only
daily package/duration totals and a single current activity checkpoint in its private
`personal-hub-screen-time.db`. The checkpoint's activity class is used solely to match pause
events; no raw event history is saved. No screen content, titles, typed text, screenshots,
notification text or browser URLs are read. There is no network collection or AI dependency.

The current day and preceding 29 days are retained; cleanup runs on checks even while paused.
If Android suspends the application, cleanup waits for its next run. The database follows the
existing no-backup/no-device-transfer Android rules and secure-window presentation. Uninstalling
or clearing app storage removes it. Usage access revocation stops collection at the next check
and requires a new enable after access is restored; saved totals remain available for review.

## Verification

JVM tests cover app/activity changes, overlapping resumes, screen-off/lock/shutdown, exclusive
event boundaries, durable cursor continuation, midnight and DST. Offline instrumentation tests
use fake access and isolated Room databases for opt-in, pause/resume, revocation, atomic retries,
clock reversal, deletion and retention. The actual companion UI is tested with synthetic saved
totals and confirmed deletion. No real phone usage is used in fixtures or previews.

Physical-device acceptance still requires: allow/deny/revoke Usage access, switch among several
apps and compare approximate durations, test overnight lock/reboot and manufacturer battery
restrictions, verify pause/resume gaps, and upgrade over an existing companion installation.
These checks cannot be established by deterministic emulator tests alone.
