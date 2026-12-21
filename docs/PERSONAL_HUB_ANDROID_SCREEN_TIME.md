# Android app screen time

December 21, 2026: Companion 0.10.0 (21) records bounded exact foreground app
sessions alongside daily totals. Review screen time and privacy > App timeline shows
a local-day strip and chronological app names, start/end times with UTC offsets and
elapsed seconds. Load more expands the first 50 sessions up to 1,500. Blank areas
have no recorded interval; older daily totals are never reconstructed.

Separately approved Share phone app usage includes sessions in the existing private
shared-folder usage records. Update Windows Hub as well as the companion before syncing
this new payload. Windows Screen time > Timeline and exact History align phone and PC
intervals in the desktop reporting timezone, preserving source IDs, simultaneous use
and DST clipping. Daily totals remain authoritative; session detail is never added again.
Any daily usage without timestamps remains labeled separately. Phone deletion clears
sessions with totals; Windows source/date deletion suppresses the entire daily record.

The non-destructive Room migration preserves totals/checkpoints. Sessions obey existing
recording consent, pause, lock and 30-day retention. Each source-day/app retains at most
1,500 intervals; totals keep counting after that limit. Transfer pages snapshot totals
and intervals transactionally. The optional bounded intervals field is validated for
ordering, source-day membership and duration no greater than the daily total. Existing
daily-only records remain valid. No additional Android permission or content is collected.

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
3. Open **Review screen time and privacy** for today's total, ranked app durations,
   the exact **App timeline**, and previous/next-day controls. **Today** returns to the
   current date.
4. Use **Change reporting timezone** to select an IANA timezone or **Use this phone's
   timezone**. The current interval is checkpointed, then new collection uses the
   selected zone. Saved totals and sessions keep their original date and timezone.
   Their per-app rows show the timezone when records for multiple zones share a date.
5. **Pause screen time** stops collection while preserving saved totals. Enabling again
   starts from that moment; paused periods and pre-consent history are never imported.
6. **Delete phone screen time history** requires confirmation, pauses collection, and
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
duplicate duration. Midnight splits use the selected reporting timezone, including 23/25-hour
daylight-saving days. Change it from the review screen without clearing history. The active app
interval is checkpointed first, future collection uses the new zone, and existing totals and
sessions keep their original source dates/timezones. Android retains at most 30 days per timezone;
Windows delivery carries each row's timezone and stable identity through approved sharing.

## Privacy and retention

Usage access is sensitive: it allows reading app activity metadata. Personal Hub retains only
daily package/duration totals, bounded exact app intervals and a single current activity checkpoint in its private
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
