# Location recording and daily/weekly travel history

## Large travel upload stability — December 31, 2026

Companion **0.13.1 (35)** streams legacy folder discovery, snapshot preparation and
publication instead of holding whole archives as JSON objects and byte arrays in the
phone heap. A synthetic 49,000-point encrypted peer archive reproduced an out-of-memory
failure in the previous reader; the streaming reader completes on the emulator. This
does not establish the cause of every physical-phone crash without its crash report.

Uploads verify the temporary file and the published bytes before reporting success.
An incomplete temporary write leaves the previous published snapshot intact. Protection,
profile, access and size errors have separate safe messages; phone originals remain.
The legacy limit is still 50,000 records across categories, 64 MiB plaintext and 96 MiB
per envelope, with a 256 MiB actual-read discovery budget. Over-capacity travel fails
before peer-file reads. Larger archives need coordinated incremental-sync activation on
all participating devices; installing the fix does not activate or migrate sync.

Bounded staging uses the app's private cache. Plaintext staging is never written to
the shared folder in protected mode, and protected metadata is accepted only after the
whole authentication tag verifies. Normal completion/failure removes staging files;
process termination can leave private cache files, cleaned after 24 hours on a later
legacy upload or when Android clears the cache. Original recorder retention is unchanged.

## Adaptive recording and recording health — December 30, 2026

Companion **0.12.0 (33)** adds **Adaptive sampling (less often while stationary)**,
enabled by default while travel recording is explicitly active. Detailed sampling remains
five seconds when selected, otherwise ten seconds. Fixed-interval recording remains
available by turning adaptive sampling off. Changes apply to the running service.

After two minutes of precise GPS observations within an uncertainty-aware stationary
area, requests slow to 60 seconds if Android successfully arms a significant-motion
sensor, otherwise 30 seconds. Significant motion or displacement beyond the larger of
25 metres and the two observations' combined accuracy restores detailed requests.
Weak GPS restores detailed requests; network-provider switches do not establish movement
or a stationary stop. Without a sensor trigger, departure detection waits for a subsequent
fix. Invalid/out-of-order fixes cannot change the policy. Missing reception returns to
detailed requests; stale-signal warnings allow for the selected interval rather than
reporting normal stationary sampling as a failure. Android controls actual delivery and
power use; battery savings and overnight behavior require a real-phone trial.

The phone's **Recording health** shows the last saved time and age, original provider and
accuracy, sample usage/remaining capacity, database size, phone free space, dropped queue
samples in the active session, latest folder result and last successful travel publication.
Publication timestamps advance only after a successful folder write containing travel;
step-only/empty/failed uploads do not imply travel delivery or PC import. Deleting phone
history or disconnecting the folder clears the travel-publication metadata.

Local capacity is now **2,000,000 points**, sufficient for 90 days of continuous five-second
sampling with timing tolerance. The existing 90-day age retention still expires old points,
including untransferred history. Schema 2 adds ordered/pending indexes in place, preserving
all existing payloads, IDs and acknowledgments. The recorder checks/prunes/counts at most
once a minute under normal load, rather than scanning the full history for every fix.
It stops with an explicit message at the sample cap, below 32 MiB phone free space or on a
storage error; it never evicts in-retention queued points to make room. Disk checks are
periodic and cannot guarantee writes against sudden external storage exhaustion.

Shared-folder capacity remains **50,000 total records across all categories**, with the
existing byte limits. Larger phone history is refused with a capacity-specific message
before publication, without truncation or automatic deletion. Near-limit travel health
warns about this separate limit. Existing encrypted travel export remains paged at 1,000
observations per file. Export before explicitly deleting phone copies, or turn off travel
sharing to publish other categories. Travel paging holds the location guard against
concurrent pruning, and a deletion/share recheck precedes publication. Phone originals
remain independent of the folder and PC copies.

Recording still starts visibly, uses the existing notification and requires manual restart
after reboot/termination. This update adds no background-location permission, boot receiver,
Google SDK, provider account, geocoding or new transfer authority. Motion events are used
only in memory while recording; stored/shared observations retain their exact timestamps,
coordinates, provider and uncertainty. No missing route is reconstructed.

## Reliable weak-signal recording — December 28, 2026

Companion **0.11.4 (30)** removes the 50-metre collection cutoff. Fresh valid GPS
observations retain their actual accuracy even when satellite reception is poor. Selected
five/ten-second cadence, stationary recording, monotonic ordering, freshness checks,
90-day/100,000-sample bounds and explicit foreground recording remain in place.

**Use approximate network locations when GPS is unavailable** is enabled by default and
can be turned off without stopping recording. Network-only startup saves available fixes
immediately. Precise GPS observed within the last 30 seconds takes priority regardless
of a network provider's claimed accuracy. After GPS loss, network observations cover the
gap; a better network estimate can also cover weak GPS. Precise GPS recovery is saved
immediately. Frequency/fallback changes apply to the running listener and queued fallback
fixes respect the current opt-out. Android approximate-only permission can record using the
network provider; Android may throttle its cadence. No location permission is broadened.

The service shows whether a saved fix is GPS or approximate and its uncertainty. It reports
30 seconds with no *fresh location*, rather than waiting indefinitely for a precise fix.
Missing/stale fixes are not duplicated or manufactured. If all permitted providers are
unavailable, a real gap remains. Raw provider, coordinates, timestamp and accuracy survive
sync and exports unchanged. This cannot restore observations an earlier version discarded.

Windows Travel history, Day Replay and GIF export show imprecise GPS/network observations
as isolated gray points with accuracy labels. Only precise GPS forms route lines or adds
connected distance; uncertain fixes are not road-snapped or joined into GPS/network spokes.
Replay prefers fresh precise GPS, then the best recent approximate observation. Its current
online-map marker includes an uncertainty circle. Approximate-only days can be replayed and
exported; privacy masking/cancellation and data/network boundaries remain unchanged.
No database or wire-schema migration is added. The December 26 GPS-only release notes below
are historical and superseded by this behavior.


## GPS cadence and daily replay — December 26, 2026

Companion **0.10.4 (versionCode 25)** records satellite GPS only, requiring Android
precise-location permission and GPS enabled. The five-second setting now saves precise
fixes at that cadence even while stationary; turning it off selects ten seconds.
Changes apply to the running service immediately. A half-second tolerance prevents
slightly early callbacks from doubling the interval. There is no movement threshold or
ten-minute stationary suppression. GPS fixes worse than 50 metres are skipped. Android,
signal loss and battery restrictions can still delay fixes; after 30 seconds without a
saved precise fix, the recording status shows the elapsed signal gap. No network centroid
is substituted, and missing observations are never manufactured. Existing mock-provider
observations remain marked; default desktop GPS-only projections omit mocked samples.

Windows **Smoothed GPS**, road candidates and **Day Replay** select precise GPS only,
including for old mixed-provider recordings. Raw samples and Recorded GPS stay unchanged.
Replay's position marker uses that same selection and labels stale observations as gaps.
Its offline viewport stays fixed across playback. **First GPS fix** skips the empty start
of a day. The replay timezone selector changes the replay's local-day boundary without
changing Hub settings or the original records' reporting timezone. Select **Asia/Taipei**
for a Taipei day even when the phone records America/Chicago as its reporting zone.

In **Logging → Daily overview → Day Replay**, choose the day and replay timezone, then
**Export day replay as GIF…**. With selected statistics it exports the complete local day,
including device/source lanes, usage, steps and media alongside precise GPS observations,
up to 20,000 GPS observations and 160 palette-compressed 1280×980 frames. It can also export
days without GPS. The standalone travel-only CLI below retains its 800×520 first-to-last
GPS animation. See [Day Replay](PERSONAL_HUB_DAY_REPLAY_PLAN.md) for record/display bounds.
A background worker keeps the UI responsive; masking, hiding, changed route selection or
shutdown cancels unfinished output. Exported coordinates are private plaintext: confirmation
and a destination are required. No tiles, geocoding or upload occurs. Session breaks and
gaps over one minute stay open; the marker holds the last observation during gaps, labeled
with its age. An incomplete/truncated day cannot be exported as complete. The resulting
GIF is an observation replay, not proof of continuous tracking during historical gaps.

For a read-only command-line export, run `python scripts/export_travel_day_gif.py` with
`--database`, `--date YYYY-MM-DD`, `--timezone Asia/Taipei` and `--output day.gif`.
An optional `--source` limits the phone identity. This opens SQLite in read-only/query-only
mode and never starts Hub or migrates its database. Private exports remain outside Git.

The dated sections below describe earlier releases; this section supersedes their
network-fallback and stationary-suppression behavior. Install the new APK over the existing
companion and start travel recording. Restart Windows Hub for its source changes; an older
packaged executable requires the newly built executable. No database migration is added.
Physical-phone cadence, screen-off battery behavior and reception still need device acceptance.

## GPS and network-provider alternation — December 24, 2026

Companion 0.10.3 (versionCode 24) prevents a network-provider estimate from displacing
a precise satellite GPS observation received in the last two minutes, even when the
network provider claims accuracy within 50 metres. The recorder tracks fresh GPS
observations independently from saved movement, so stationary GPS still refreshes
this preference. Network recording remains available when there is no recent GPS
accurate to 50 metres or better, including approximate-only permission. Precise GPS
promptly replaces a saved network fix without waiting for the normal interval.

The desktop **Smoothed GPS** view, Day Replay and road-matching candidates omit network
estimates within two minutes of precise GPS in the same connected recording segment.
This also improves already saved mixed-provider history. Selection runs before display
smoothing, preventing alternating network/GPS points from making real GPS look like
an isolated spike. Existing pauses, local dates, coarse-fix barriers and gaps remain;
removing network points cannot join GPS observations more than one minute apart in
the default view. Network-only sections remain visible. Day Replay uses only revealed
observations. The summary's approximate **GPS-preferred connected distance** uses
the selected observations before coordinate smoothing, excluding those network detours.

**Recorded GPS**, the exact sample table, stored records, full-history exports and
sync retain every original observation and provider. Displayed-route GeoJSON exports
follow the selected view. No history is deleted or rewritten, no Samsung-specific
permission is needed, and no new provider or network request is added. Fully quit and
reopen the source-based Windows Hub to load the desktop fix. Install the updated APK
over the existing companion and resume travel recording for future collection.
GPS multipath, signal loss and inaccurate provider uncertainty can still affect records;
this correction addresses mixed-provider alternation rather than guaranteeing positions.

## Road matching and GPS smoothing — December 14, 2026

Travel history opens in **Smoothed GPS**. An accuracy-weighted local display filter reduces
small straight-section wiggles and uncertainty-sized stationary wobble, and replaces an
isolated fast spike followed by an immediate return with an interpolated estimate. Sharp
corners, endpoints, session/day boundaries and long gaps are preserved. **Recorded GPS**
shows the original saved coordinates. The exact sample table and shared/exported source
records continue to use the recorded observations. The December 24 GPS-preference update
above changes the summary distance and the default view's provider selection.

Choose **Snap to roads and paths…** to download OpenStreetMap highway/path geometry for
the selected period. The confirmation explains the provider and data boundary. The fixed
HTTPS origin is `overpass-api.de`; it receives your IP and a padded bounding area rounded
outward to 0.01 degrees, without individual GPS fixes, timestamps or device IDs. This does
not contact an online route-matching service. A local sequence matcher projects fixes onto
nearby road candidates and compares connected-road distance with observed movement. Actual
shared OSM nodes define junctions, so a bridge crossing another road is not automatically
an intersection. Road and path edges are undirected; this is historical visualization,
not turn-by-turn navigation or a determination of travel mode or traffic legality.

Successful sections appear in **Roads and paths (estimated)** with OpenStreetMap attribution.
GPS uncertainty controls candidate radii, bounded to 15–40 metres. Substantially distant
points, ambiguous parallel-road endings, disconnected geometry and unlikely detours are
left unsnapped. At least three connected fixes are needed for a matched section. Matching
does not bridge pauses, dates, gaps over three minutes or fixes worse than 50 metres.
This allows plausible matches for older 1–2-minute recordings. Unsuccessful matches keep
the GPS view's one-minute gaps; only accepted road estimates can span longer intervals.
Missing turns may be inferred only within the accepted connected section; they are estimates, not
new observations. Wrong/missing map data, overlapping roads, sparse fixes or systematic GPS
offsets can still produce a wrong match. Compare **Recorded GPS** when uncertain.

Matching currently supports local selected periods with at most 5,000 samples and a bounding
area up to 100 km², no more than 20 km across either dimension. Choose Day instead of Week
for a smaller range. Response data is limited to 8 MB, 6,000 ways, 120,000 geometry points,
30,000 graph nodes and 40,000 graph edges. CPU work/time and the 100,000-coordinate matched
display are bounded. An oversized/incomplete response or work limit leaves GPS available.

Downloads and matching run off the UI thread, one worker at a time, with no polling,
automatic retries, prefetch or disk cache. Network pause/lock/masking is checked before
DNS, transport, response reads and accepting results. Changing the selected source/range
or its records, hiding the page, privacy masking and shutdown cancel work and discard its
estimated display. Stale worker results cannot repopulate a masked or different period.
Explicit GeoJSON export includes the chosen display with `presentation` properties:
`recorded`, `gps_smoothed` or `road_matched`; road geometry is an estimate. Choose Recorded
GPS before exporting original positions. Other retained-history exports remain unchanged.

Day Replay applies smoothing only to fixes already revealed by its cursor and never uses
later fixes to shape an earlier view. Road downloading/matching is currently a Travel history
action. These desktop changes require restarting Hub through the existing source shortcut;
the previously delivered Android companion 0.8.6 works without another APK update.

Provider format/geometry and bounded queries follow the
[Overpass data formats](https://dev.overpass-api.de/overpass-doc/en/targets/formats.html)
and [request limits](https://dev.overpass-api.de/command_line.html).

## Recording improvements — December 14, 2026

December 14, 2026: Companion 0.8.6 (versionCode 18) requests fixes about every ten
seconds, or five seconds with **More frequent fixes**. Precise moving fixes retain
smaller movements and turns, coarse fixes cannot displace a recent precise track,
and a precise fix promptly replaces a coarse starting point. Windows Travel history
and Day Replay now break lines at gaps over one minute and accuracy worse than
50 metres. This improves future sampling; old missing turns cannot be reconstructed.
No road matching, location upload to a routing provider or additional permission is added.

November 30, 2026: precise travel can additionally be forwarded between PC hubs through
separately enabled history sharing on both PCs. Original phone source/sample identities
and deletion suppression remain intact; direct phone receipt permissions stay local.
See `PERSONAL_HUB_DEVICE_SYNC.md`; this extends the shared-folder exclusion below.

November 28, 2026: separately approved travel can also use the opt-in **Encrypted cloud relay** mode. Existing phone and PC travel permissions remain required. See [cloud relay setup and privacy](PERSONAL_HUB_CLOUD_RELAY.md). LAN-only statements below apply to LAN mode.

Personal Hub Companion introduced optional phone location recording in version 0.3.0.
The phone saves timestamped fixes locally. Windows Personal Hub shows daily or Monday–Sunday
routes under **Logging → Metrics → Travel history**. This is a separate opt-in extension
to the former no-location boundary; installing the update does not start recording or
enable location uploads. Saved Places and manually logged visits remain separate.

## Record on Android

Install `dist/android/PersonalHubCompanion-debug.apk` and open the companion. The package
identity is unchanged, so it can update Personal Hub Steps when signed by the same key.
Existing step histories, sources and pairings remain intact.
For the current Windows source changes, quit Hub and reopen it using the repository's
existing desktop shortcut, or run `python -m personal_hub.app` from the repository root.
An older packaged executable does not acquire source changes automatically. Existing
history is preserved; schema 2 adds indexes through an in-place migration.

Choose **Start travel recording** and grant location access. Precise access enables GPS;
approximate-only access can use the network provider when fallback is enabled. Recording starts only from the visible app, continues with its foreground service
while the screen is off, and displays **Personal Hub is recording location** with a Pause
action. The app's **Pause travel** also stops collection immediately. Notification permission
can be enabled through the companion's notification button or Android settings; without it,
Android may show the ongoing service only in its active-app controls.

Detailed requests use ten seconds, or five with **Detailed sampling**. Adaptive sampling
slows stationary requests as described above; disable it for fixed-interval recording.
Settings apply immediately. Valid fresh GPS fixes retain their actual accuracy, including
values worse than 50 metres. Approximate network fallback is enabled by default; recent precise GPS takes
priority, and turning fallback off restricts future collection to GPS. Signal loss,
Android scheduling and battery policy can still create gaps. The status reports saved
quality and missing observations using an interval-aware signal timeout. No continuous reception is promised.
Higher-frequency recording uses more battery and storage.

After a reboot, force-stop, or service termination, open the app and start recording again.
No background-location permission, boot-start recorder, covert collection, reverse geocoding,
account, or AI is used. A new recording session receives its own ID so pausing cannot connect
two trips with an invented line. Mock-provider fixes are marked in saved records and PC details.

Phone data lives in a separate private Room database. It retains up to 90 days, pruned during
collection and scheduled transfer checks, including untransferred readings. At 2,000,000 local
samples or below 32 MiB free phone space, collection stops with a storage message rather
than silently discarding queued data. The separate shared-folder record limit still applies.
Use **Delete travel history from this phone** to stop recording and delete the entire local
queue/history after confirmation. Phone deletion does not delete already delivered PC data
or exported files. Clearing Android app storage/uninstalling also removes its local history.
Deleting phone history or forgetting its paired travel connection also disables travel
uploads. Sharing permission is checked before each batch; an already in-flight request may finish.

## Transfer to Personal Hub

Current companion setup uses the [shared-folder workflow](PERSONAL_HUB_DEVICE_SYNC.md).
Enable **Share phone travel history** on the phone and precise travel sharing in each
PC's **Settings → Device sync**. The LAN/cloud pairing instructions below describe older
releases; current shared-folder setup does not require device registration or pairing.

Travel uses the **phone sensor Source ID**, independently of the selected Health Connect
source. Find **Travel connection, export and privacy → Travel Source ID**. Register that
exact ID in PC **Metrics → Devices and transfer**, with `steps` permitted, even if you only
intend to record travel. If this phone source was already registered for steps, reuse it.
Do not create another ID for the same queue.

### Paired local network

1. Start the PC's existing LAN receiver on its specific private interface address.
2. Create a five-minute pairing string for the phone source. Paste it into the companion's
   general **Connect to Personal Hub / Settings** pairing field and pair. A pairing for this
   phone source can be saved even while Health Connect is the selected step source.
3. Choose **Paired local network** as transfer mode and explicitly enable **Send travel to
   my paired PC on the local network** in travel settings. This switch defaults to off and
   is separate from consent to send steps.
4. On PC **Travel history**, select the registered phone, check **Allow this device to send
   location history**, choose retention, then save and confirm. Step permission alone never
   authorizes location ingestion.
5. Tap **Sync travel with Personal Hub** on Android, or use **Auto sync on local network**
   with a 15, 30 or 60 minute interval in connection settings (15 by default). Background
   timing is best effort when Android permits it; auto-sync off and snapshot mode suppress
   automatic uploads. Health Connect denial does
   not prevent separately consented location transfer. The PC receiver must be reachable.

The existing pinned HTTPS certificate, source-scoped credential, local-address checks,
redirect rejection, response/request bounds and DPAPI/Keystore credential storage apply.
Uploads have at most 1,000 records and 1 MiB. The receiver's pause/lock checks run before
handling and again before transaction commit. Disabling location receipt rejects future
location batches while retaining step permissions. Revoking the source rejects both.
Unchecking the phone's travel-upload switch prevents later scheduled uploads; already in-flight
requests may finish. Revoke or disable receipt on the PC to reject future accepted batches.

Records keep their UUIDs across retries. The phone acknowledges them only after a committed
server acknowledgment accounts for every submitted sample. Interrupted uploads retain the
queue. A retry or a file containing previously received samples does not duplicate them.
The companion's step and travel sync buttons operate separately.

### Encrypted files

Enter a passphrase of at least twelve characters in travel settings and choose **Export
encrypted travel history**. Android's file picker writes numbered `.phlocations` files,
at most 1,000 samples per part. Export preserves both pending and delivered phone history.
Move the parts using USB or your chosen file transport. In PC **Travel history**, select
the matching registered phone, separately enable location receipt, then import each file
with its passphrase. Review the count before accepting. Missing parts never imply deletion.

Encryption uses Scrypt (N=16384, r=8, p=1, 32 bytes), a random 16-byte salt, AES-256-GCM,
a random 12-byte nonce and a 128-bit tag. The authenticated format metadata is
`personal-hub-locations-encrypted-v1`, distinct from metrics files. Standard padded Base64
encodes binary fields. Plaintext is bounded to 1 MiB; encrypted input to 2 MiB. A shared
Python/Kotlin fixture verifies interoperability. Passphrases are not persisted by the apps.

## View maps and manage history

Select the source, **Day** or **Week (Monday–Sunday)**, and a date. Previous/next and Today
controls navigate the corresponding period. Day boundaries use the displayed Hub timezone,
including 23- and 25-hour DST days. Original UTC timestamps and phone reporting timezone
remain in records; changing the display timezone does not alter the stored observations.

The offline coordinate overview requires no network. **Load online street map** explicitly
opens the existing isolated MapLibre/OpenFreeMap basemap; selected coordinates remain a local
overlay. Tile requests reveal the viewed geographic area and your IP to the map provider.
No routing or reverse-geocoding service receives the track. Credits remain visible.
Closing the online map, changing pages/tabs, hiding the window, masking/lock, network pause,
and shutdown stop the renderer. Network gating is checked before map resource requests.

Each weekday has a distinct color. Lines join saved fixes only within the same session/day,
with gaps no greater than one minute and accuracy at most 50 metres. Large impossible
jumps and dateline crossings break the line. Poor-accuracy fixes remain isolated points.
The summary distance is an approximate sum of GPS-preferred connected observed movements beyond accuracy jitter;
it is not a road distance, complete distance travelled or a reconstruction of missing paths.
Recorded GPS lines join observations directly. Smoothed GPS and explicitly requested road
matches are display estimates as described above. Older sparse recordings can appear as
isolated points. Existing saved coordinates are preserved.
An empty period means no recorded data, not that the user stayed at home.

Up to 20,000 samples are drawn per selected period; the exact table shows the first 200.
The complete matching count is displayed and truncation is labeled. Select a narrower period
when necessary. **Export displayed route as GeoJSON** explicitly warns that this file is
plaintext and contains precise coordinates. It exports only the displayed projection;
the general local JSON export contains full retained sample records and timestamps.

PC retention defaults to 90 days per device, adjustable from 1–365. Lowering it deletes older
payloads. Increasing retention cannot restore previously discarded history through replay.
**Delete selected period's location history** previews the count before removing the data.
Deleted rows retain only opaque source/record identities, with coordinates and timestamps
cleared, to suppress retries of deleted records. Retention also advances a discard-before
cutoff. At 500,000 total identities, ingestion refuses additional new records. Local suppression
markers have no coordinates and are included in backups so retries remain suppressed.

Location data/permissions are included in database backups and restore; explicit local JSON
export includes retained coordinates. Restoring a backup restores its then-current historical
state and deletion markers. Separate travel sharing may copy history between PC hubs.
Location history never enters the provider relay,
operational logs, diagnostic payloads or notifications. Masking/lock clears the native table,
route preview and browser overlay. Exported files, older backups and phone copies have their
own lifecycle and must be deleted separately.

## Contracts, build and acceptance

Schema 20 adds `hub_location_permissions` and `hub_location_samples`. Schema 19 backups are
accepted and migrated additively. Saved Places, metrics and step queues are not converted.
Public wire schema: `docs/locations-v1.schema.json`.

`POST /v1/locations/batches` uses the existing Bearer credential and `X-Hub-Source` header.
The body is `personal-hub-locations-v1`, `source_id`, and up to 1,000 records containing
UUID `record_id`/`session_id`, offset-aware `recorded_at`, finite `latitude`, `longitude`,
`accuracy_m`, IANA `timezone`, `provider` (`gps`, `network` or `fused`) and optional `mocked`.
Records are immutable: equal retries are unchanged; conflicting content at the same identity
rejects the whole batch. Future timestamps more than five minutes ahead are rejected. UUIDs
from deleted history and samples before the retention cutoff are acknowledged as suppressed.
Source mismatch or missing location approval returns 403; bad credentials/revocation 401;
invalid content 400; oversized input 413; rate limits 429; paused handling 503.

Build the Android companion with `scripts/build_android_steps.ps1`; it creates both
`PersonalHubSteps-debug.apk` and `PersonalHubCompanion-debug.apk` aliases of the same APK.
JVM tests and lint run before copying. Run `./gradlew.bat :app:connectedDebugAndroidTest`
from `mobile/android` for device tests. Debug signing is for personal testing; a public
release needs private release signing and the existing Windows release gates.
Use a disposable emulator or an empty test-phone profile: instrumentation resets app queues
and may uninstall the test APK. Do not run those clearing tests on a profile containing real history.
The optional `LocationTransportTest` needs the private receiver-harness argument and is
skipped during ordinary device runs; a configured run exercises Android certificate pinning,
pairing, committed upload acknowledgment and encrypted-file interoperability against an
ephemeral desktop receiver with synthetic coordinates.

Automated acceptance covers validation, permissions, encrypted file interoperability,
transaction rollback, duplicate suppression, retention/deletion, migration, backup/restore,
sync exclusion, day/week/DST segmentation, native privacy and renderer lifecycle. Emulator
tests inject explicitly marked synthetic GPS data to exercise visible foreground start,
durable collection and pause. They do not prove real GPS accuracy or all-day battery behavior.

Before real-device release, walk/drive with the screen off, compare approximate/precise grants,
revoke permission while active, disable Location, pause/resume, force-stop/reboot, cross a
day/week/timezone boundary, leave the PC offline and reconnect, deliver identical records by
LAN and file, then verify deletion/retention and privacy masking. Record actual gaps and
battery use without claiming unobserved travel.

Android references: [foreground location](https://developer.android.com/develop/sensors-and-location/location/permissions/foreground),
[location foreground services](https://developer.android.com/develop/background-work/services/fgs/service-types#location),
and [LocationManager](https://developer.android.com/reference/android/location/LocationManager).
