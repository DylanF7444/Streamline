# Direct device listening history

Windows and Android can record playback reported by supported native media sessions.
This is local observation from now onward. There is no provider account, Last.fm API,
file import, microphone, audio recording or past-history backfill.

## Setup

On Windows, open **Logging → Listening history** and enable **Record playback on this PC**.
Hub must be running; recording continues in its tray. Collection pauses while Hub is locked
or privacy masked. It resumes with new observations, without joining the hidden period.
Use the app identifiers displayed in history to exclude particular players. Save exclusions
and retention with **Save playback settings**. The default is off, with 30-day retention;
retention can be set from 1 to 365 days.

On Android, install Companion **0.9.1 (20)**. Under **Listening history**, select
**Allow media-session access**, explicitly allow Personal Hub Companion in Android's
Notification access settings, return to Hub and select **Enable playback recording**.
Android names this permission notification access and grants broad access. The implementation
uses it only to query active media controllers; it has no notification-content callbacks.
This permission is separate from usage access, activity recognition and location.
**Pause** stops collection; revoking notification access also stops it. Granting access
does not by itself opt in to recording. OEM battery restrictions, service disconnection and
apps that omit media metadata can leave gaps. Remote/cast controllers are excluded on Android.
The service is system bound and does not start an audio recording or playback service.

Review phone history by local day, with previous/next day and 100-row pages. Save excluded
package IDs independently of screen-time exclusions. Phone retention is 30 days with a
20,000-interval limit. Reaching the limit stops new saves until old history expires or is
deleted; it does not silently evict recent records.

## What a record means

Hub retains only app identifier, title, artist and album when supplied, original device,
platform, UTC start/end and a stable interval ID. Windows retains the media kind when
reported; Android labels it unknown. No artwork, media URLs, file paths or notifications
are retained. Titles can include videos and podcasts. PLAYING is an app-reported state;
it does not establish volume, audible output, attention or a completed song.

Both collectors sample about every five seconds. New plays stay only in memory until
60 seconds of observed playback have accumulated, then history includes the first minute
and subsequent observations. Quick skips are discarded. This applies to new collection on
both platforms; existing history is retained.
Qualification carries across ten-minute storage chunks of the same uninterrupted play.
Time counts only between adjacent matching PLAYING samples at most 15 seconds apart.
Pauses, missing controllers, restarts, permission changes, rewinds, sleep and clock jumps
reset sampling. Sessions sharing an ambiguous app
identifier are omitted. Intervals are split at ten minutes to bound each record. Short plays,
track transitions between samples and the final unsampled tail are not reconstructed.
Concurrent players and devices can overlap; totals are observed playing seconds, not unique
human listening time or song-play counts.

Windows uses Global System Media Transport Controls. Only applications that publish sessions
there can appear. The native API works in the collector's worker thread; no supported player
was playing during this development environment's live probe.

## Review and sharing

Desktop Listening history offers date, original-device and literal title/artist/album/app
search, 100-row pages and totals over all matching records. Totals clip to the chosen dates
in Hub's reporting timezone, including daylight-saving changes. Intervals retain their
original timestamps. Daily overview, Weekly review and Day Replay show playback separately
from app/site screen time and keep devices separate. Day Replay reveals only elapsed
observations through its cursor. Existing combined screen-time totals do not include playback.

Collection and transfer are separate permissions. On each PC, configure the shared
folder and opt in to **Settings → Shared history and automatic sync → Share listening history**. On Android,
configure Direct shared-folder upload and independently enable **Share listening history**.
The phone publishes its own intervals only; PCs preserve that origin instead of relabeling
them as local observations. Transfer uses the folder's existing protection choice. With a
passphrase, snapshots are encrypted and authenticated; **No passphrase** mode leaves them
readable and changeable by anyone with folder access. Existing size/record limits,
network pause and explicit/background delivery controls still apply. Older software does
not understand the new collection; update receiving PCs before sharing it. No listening
records are sent to a provider or included in ordinary phone metrics receiver transfers.

## Privacy, deletion and backups

Desktop Settings' local JSON export and database backup include retained listening history.
Treat those files as private. Restoring a database leaves playback recording off, including
when the backup had it on. Device-specific collection preferences are not shared.

On desktop, **Delete selected period's listening history…** previews a count and asks for
confirmation. It deletes entire intervals overlapping the dates for the selected devices;
search text does not narrow deletion. Deletion suppresses those IDs so retries from peers
cannot restore them. Future observations use a new interval. Retention removes expired rows;
sharing then advertises deletion markers. Desktop storage is bounded at 100,000 intervals.

On the phone, **Delete phone listening history…** pauses collection, switches off playback
sharing and clears its playback database. Previously delivered desktop records are independent
copies: delete them on each PC as needed. Exports, backups and already copied files are also
separate copies. Android and Windows use the existing app-private data roots; uninstall and
device backup behavior still depend on the operating system.

## Validation and manual acceptance

Offline tests cover interval accounting, pause/gap/rewind/clock behavior, validation, immutable
identity, opt-in, exclusions, in-flight privacy changes, busy-storage skipping, daylight-saving
clipping, cursor totals, export, restore-off behavior, retention, encrypted peer exchange and
deletion suppression. Qt tests exercise navigation, explicit enable, history, privacy/lock,
confirmed deletion, separate sharing, daily/replay integration and compact layout.

Android JVM tests cover the tracker and wire format. Room instrumentation tests cover clipped
day queries, paging, idempotent replacement, transaction rollback, retention and deletion; the
test APK compiles, but no emulator or physical device was available to execute it. Before
phone acceptance, grant/revoke/regrant access, enable/pause/delete, change tracks, play in
background with the screen off, test sleep and battery restrictions, exclude an app, and
transfer to an updated PC. Check real players on Windows too; API availability with zero
sessions does not establish player compatibility.

