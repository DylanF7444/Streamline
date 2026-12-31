# Personal metrics center

December 28, 2026: Companion **0.11.5 (31)** adds phone-sensor replay intervals in metrics
v2 using the existing shared-folder transfer. Adjacent observed differences ending in one
UTC minute are grouped, with actual endpoints and no interpolation. Daily totals and
revisions remain authoritative; old or ambiguous timing stays daily-only. Windows replay
already consumes these buckets, including partial coverage and batch-duration details.
See [sensor daily replay](PERSONAL_HUB_ANDROID_STEPS.md).

December 12, 2026 shared-folder-only update: current phone setup uses the shared folder in
[Desktop, laptop and phone](PERSONAL_HUB_DEVICE_SYNC.md). Metrics → Shared folder replaces
Devices and transfer. Registration, pairing, per-source upload permission controls and paired
desktop review are retired from the current UI; LAN/cloud automatic delivery no longer starts.
Existing source identities, history, credentials and backend compatibility remain local. Folder
imports require the phone share choices and matching PC history categories. Companion 0.8.5
(versionCode 17) fixes slash-containing step hashes, and Windows reads verified 0.8.4 hashes.
Older transport setup instructions below describe the previous releases.


## Combined metrics — December 12, 2026

Open **Logging → Metrics → Combined metrics**, or use **Create or review a total across
devices** in Screen time. Choose **Screen time (PC and phone apps)**, name the total,
and leave **Include all devices** checked to follow current and future devices. Uncheck
it to choose a fixed subset of source identities. Choose a date range, then **Save
combined metric**. Select a saved metric to edit its name, sources or Daily overview card.
Deleting a combined metric removes its definition and card, preserving collected history.

The total includes each PC's foreground app intervals and received phone daily app totals.
The table shows every device/source identity, contribution, percentage, record count and
reporting timezone. Matching display names remain distinguishable by their full identities.
PC intervals clip to the Hub's timezone boundaries, including daylight-saving days. Phone
daily totals retain their original reporting date/timezone; Hub does not infer hourly phone
usage. Website intervals are excluded because they overlap PC browser app time. Simultaneous
use on multiple devices counts for each device, so totals describe device usage rather than
elapsed time. A recorded zero differs from **No data**; totals show how many sources have data.

Other metrics whose aggregation is **sum** or **duration** can also be saved as combined
totals. Primary-source summaries remain independent. For steps, select sources with separate
histories: summing phone counting and Health Connect for the same activity can count steps
twice. Latest/min/max/mean metrics are not offered as additive totals.

These definitions stay on this PC in its settings (up to 64 saved totals); review ranges
are limited to 366 days. **Show this combined metric in Daily overview** adds that day's
total and source contributions to its cards. Totals query complete stored history rather
than a limited detail page, honor revisions/deletions, and refresh without contacting devices.
Use the existing approved phone transfer and PC history sync to bring history onto this PC.
No collection, permission, transport, Android update or database migration is added.
Masking and lock clear names, selections, breakdowns and daily cards.

December 10, 2026: Day Replay accepts metrics v2 timestamped step buckets alongside
existing daily-only v1 reports. Companion 0.8.1 supplies completed 15-minute Health Connect
aggregations using the existing step-read grant; phone sensor counts remain daily-only.
Install this desktop update before transferring bucket-bearing reports.

### Metrics v2 step resolution

Use `personal-hub-metrics-v2` batches and `personal-hub-metrics-snapshot-v2` snapshots
when a day report includes `step_buckets`. Each bucket has timezone-aware UTC-normalized
`start`, `end`, and a nonnegative integer `count`. A report accepts at most 1,500 buckets,
ordered without overlap and contained within the report's exact local day. Their sum may
be less than the daily `value`, never greater. No interpolation is performed. The public
schema at `metrics-v1.schema.json` retains its existing URL and now describes both versions.

Buckets inherit the source ID, stable daily record ID and revision. A newer revision
replaces the entire day's bucket set transactionally; same-revision conflicts are rejected,
older revisions ignored, and suppressed days remain suppressed. Existing Metrics and
Weekly review use the daily `value` once, so bucket counts never duplicate those totals.
The replay counter includes a bucket only when its interval has ended and shows its
resolution/source; unbucketed daily counts stay in a separate day-level summary with their
original reporting date/timezone. Source and range deletion remove buckets with their
owning day. Existing encrypted exports now split by serialized bytes as well as row count.
JSON import, pinned LAN, encrypted snapshots, encrypted cloud and opted-in peer histories
all use the same measurement validation, source approvals and deletion suppression.
Companion LAN/cloud queues select byte-bounded prefixes and preserve pending revisions;
manual snapshot parts advance by the actual number exported, preserving every queued day
when bucket-bearing reports require smaller parts.

Health Connect buckets use its
[duration-grouped aggregation API](https://developer.android.com/reference/kotlin/androidx/health/connect/client/HealthConnectClient#aggregateGroupByDuration(androidx.health.connect.client.request.AggregateGroupByDurationRequest)).
They describe source aggregation intervals, not individual step timestamps. Replay does not
change Android read grants, collect sleep/music, or infer routes from step counts.

November 30, 2026: separately enabled shared history forwards received metrics/travel to
other full PC hubs. Copied sources are history-only and cannot pair/upload directly until
explicitly approved locally. Phone app totals have their own receipt permission and storage;
they are not numeric step metrics. See `PERSONAL_HUB_DEVICE_SYNC.md` for setup and deletion.

November 28, 2026: companion 0.5.0 adds separately selected **Encrypted cloud relay**
for steps and independently approved travel across internet networks. A private self-hosted
HTTPS mailbox holds ciphertext until PC-confirmed import; cellular/VPN need separate phone
permission. Existing LAN-only descriptions below apply to LAN mode. Setup, deployment,
retention and delivery boundaries: [Encrypted companion cloud relay](PERSONAL_HUB_CLOUD_RELAY.md).

The Windows root aggregates Android phone sensor or Health Connect steps and user-defined numeric
measurements or timed sessions. Logging > Metrics contains Overview, Devices and transfer,
Custom metrics and files, and Travel history. No account or AI is required. Ring connectors and automatic
sleep collection are deferred.

## First use

**Devices and transfer** shows a searchable **Registered devices and sources** table,
with each source's name, unique ID, approval/revocation status, permitted metrics, separate
travel permission, and last metric receipt in the Hub timezone. Select a row to see its full
ID, reporting timezone and location retention, copy its ID, edit metric permissions, open
its travel permissions, pair it, export its metrics, revoke it or delete it. Selection stays on the same
source when the list refreshes. A source's approval and last receipt do not indicate whether
it is online. Phone counting and Health Connect can appear as separate sources on one phone;
source IDs distinguish matching display names. The list shows registered/imported sources
and does not scan for nearby devices. Privacy masking clears the list and its search/details.

1. Install **Personal Hub Companion** built from `mobile/android`. Tap **Start counting** and
   allow physical activity access to count directly on the phone. Alternatively choose
   Health Connect in its Settings and grant **Allow step reading**; background health access
   is optional. Health Connect consolidates available phone/watch steps. See
   [Android Steps setup](PERSONAL_HUB_ANDROID_STEPS.md) for installation, pairing and accuracy.
2. Collect on the phone. Readings remain in its private durable queue until LAN acknowledgment;
   encrypted file export preserves that queue. The displayed reporting timezone is fixed on
   first launch so travel cannot silently change daily record identities.
3. Choose either transfer method below. Both can be used for the same source without duplication.

### Manual encrypted snapshots

Choose Manual encrypted snapshots on Android. Enter an export passphrase of at least twelve
characters and choose Export encrypted snapshot parts. The system document picker writes
numbered `.phmetrics` files; exports larger than 1,000 readings require additional selections.
Move these files using a shared folder, USB, or another user-chosen file transport.

On Windows, open Metrics > Devices and transfer > Import encrypted snapshot file, or explicitly
import a folder. Enter the passphrase. Review and approve an unknown source and its definitions.
Files from an approved source still undergo the same metric permission and revision checks.
Folder operations handle at most 100 files at a time. Re-importing files is safe.

Snapshots use Scrypt (N=16384, r=8, p=1, 32-byte key), a random 16-byte salt, and AES-256-GCM
with a random 12-byte nonce and 128-bit tag. Standard padded Base64 encodes binary fields.
The UTF-8 authenticated metadata is `personal-hub-metrics-encrypted-v1`.
The passphrase is entered for each operation and is not stored by Hub. Plaintext bundles are
bounded to 16 MiB. Missing records or missing parts never imply deletion.

Windows can also export any selected source into independent numbered encrypted files.
Exports refuse to overwrite an existing numbered part.

### Paired local-network transfer

Copy the Android Source ID. On Windows, register that exact ID and a display name, then
check **Steps** in **Permitted metrics**. This checklist shows each available metric's name,
unit and ID, including custom metrics you have defined or imported. It supports multiple
selections; editing source permissions preselects the current choices. Only select metrics
the source can provide. Android Companion sends Steps; travel history uses separate
permissions in its own tab, and phone screen time stays on the phone.
Choose the PC's specific LAN interface address and port, then start
the receiver. **PC network interface** lists active private IPv4 addresses with their interface
names; choose Wi-Fi or Ethernet on the phone's network. **Refresh network addresses** updates
that local list without starting the receiver. Manual address entry remains available.
The default loopback address, `127.0.0.1`, is useful only for senders on the same PC; Android
cannot reach the PC through it. Starting or pairing on loopback displays a reminder.
After changing the receiving address or port, start the receiver again and create a new
pairing string; the earlier string points to the old listener and its token is invalidated.
Startup failures explain an occupied port, unavailable local address, denied port access,
missing receiver component or secure identity/vault issue without exposing raw errors.
If Windows Firewall blocks access, allow the chosen port for the private network through
Windows settings. Hub does not add firewall rules or configure router forwarding.

Select the approved source and create a five-minute pairing string. Paste it into Android
and tap **Pair with Personal Hub**; pasting alone does not connect. Companion 0.4.1 shows
progress and a specific success/failure message in the pairing card, automatically scrolling
it into view. It validates the complete string and source identity before connecting, with
separate messages for expired tokens, wrong sources, PC loopback addresses, unreachable PCs,
timeouts and TLS verification failures. Error text excludes raw exception details and secrets.
The string contains a single-use token, root URL and TLS certificate fingerprint;
keep it private. Successful pairing selects Paired local network automatically.

Pairing is a one-time setup for each source: the saved certificate pin and encrypted
credential survive app restarts, phone/PC reboots and APK upgrades. Pair again after
forgetting/revoking the connection, clearing app data, reinstalling, or changing the
receiving address/port or PC identity. The five-minute expiry applies only to the unused
pairing string, not an established connection. A stable PC LAN address avoids address
changes after DHCP renewal.

The root runs only inside the Hub process, including its tray lifetime. It must be reachable
on the LAN. Readings queue while it is closed. Enable **Start LAN receiver automatically
when Hub opens** to restore its saved address and port at launch; this is off by default.
**Stop LAN receiver** also disables this startup choice. Network pause and lock close it
and invalidate pending enrollment tokens; an enabled
receiver resumes when those restrictions clear. Masking clears private presentation and
pending pairing strings. Credentials are source-specific and revocable; Windows stores them
with DPAPI and Android protects its connection using Android Keystore.
The **Snapshot consumer** role restricts outbound provider requests, but still permits this
separately approved LAN receiver. It does not require switching to a collector role.

Direct phone counting uses an explicitly started foreground service; pause stops it. It
requires a step counter sensor and motion permission, with no location access. A saved
cumulative baseline prevents pre-session counts, retries, reboot resets and pause gaps
from inflating totals. Start again after a phone restart. Phone and Health Connect have
separate histories, identities and pairings; select one primary source in Hub. Existing
Health Connect installations retain their identity and data on upgrade.

Companion 0.4.2 adds **Auto sync on local network**, enabled by default in paired LAN mode,
and **Sync interval** choices of 15 (default), 30 or 60 minutes in connection settings.
It attempts queued steps and separately enabled travel uploads over Wi-Fi/Ethernet; no
cellular/VPN auto transfer, cloud relay, LAN scan or discovery is added. Both devices must
be on a reachable network and the pinned PC receiver must be running. Internet access is
not required. The interval and auto-sync pause survive restarts. Snapshot mode and auto-sync
off stop automatic uploads before credential/network access; manual sync remains available.
Failures retain the queue and retry at the next interval. Already started requests finish
within their existing bounds; disabling transfer prevents subsequent batches.

Local collection remains independent: background Health Connect collection runs about every
15 minutes and the open companion refreshes readings about once a minute. A separate periodic
worker and the open app check the saved transfer interval, so missing background Health Connect
read permission cannot strand previously queued steps or separately enabled travel.
Android may defer background work for battery/Doze restrictions; force-stop suspends it until
the app is reopened. This is best effort, not an exact timer. See the
[Android periodic-work limits](https://developer.android.com/reference/androidx/work/PeriodicWorkRequest).
Health Connect permissions control the availability of readings. Today is re-read routinely and the
previous thirty calendar days are reconciled daily within granted access.

## Measurement semantics

Definitions are immutable after creation: ID, name, canonical unit, kind and aggregation.
Create another metric ID to change meaning or units. Numeric values must be finite and between -10^15 and 10^15 to keep calculations and charts
bounded. Numeric points support sum, latest,
minimum, maximum and arithmetic mean; interval totals require explicit bounds; timed sessions
use duration in seconds. These are record-based summaries. Session duration belongs to its
recorded start day; the first release does not split sessions across days or infer a
time-weighted average. Overlapping custom records are the source author's responsibility.

Steps are consolidated totals for a complete reporting day, with a fixed identity
`steps:<IANA timezone>:<YYYY-MM-DD>`. An update replaces that day's earlier revision.
The start and end represent local midnights, including 23- and 25-hour DST days. The current
day may be incomplete and is still revised under the same identity. Reporting dates retain
their recorded timezone; charts do not silently redistribute totals into another timezone.
If the phone changes its reporting timezone, earlier day reports keep their original zone
and the source metadata can show the new zone without resetting its identity.

Every source owns its record IDs and monotonic positive revisions. Identical retries and
older revisions are harmless. Conflicting content at the same revision fails the entire
batch. Sources can report only approved metric IDs with matching units. The first source
becomes primary for that metric; choose another explicitly to change combined summaries.
Multiple device totals are never automatically summed. Missing readings remain unavailable;
explicit zero values remain zero. Mean is the arithmetic mean of recorded samples.

Overview offers selected dates, source comparison, trend and exact daily values. The complete
range summary covers all matching records; the detailed record list shows the first 200 and
the daily chart/list covers at most 366 days. Use a narrower range for longer history.
Optional Daily overview cards show chosen primary-source metrics.

History is retained until explicitly deleted. Preview deletion by selected source, metric
and date range. Deletion clears measurement payloads and retains opaque identity suppression
markers so old files and newer revisions cannot restore them. **Allow a deleted record to be
imported again** clears the selected suppression marker. Revoke a source to stop both its LAN
uploads and future file imports; existing accepted history is retained until deleted.
To remove a device entirely, select its row in **Devices and transfer** and choose
**Delete selected device and local history…**. Confirmation shows its exact ID and the
number of metric records and location samples being removed. Deletion removes the device
from all source lists, invalidates pending pairing strings, removes its PC credential,
clears its primary-source assignments, and erases all its metric/travel payloads and location
permissions in one database transaction. It works for both approved and revoked devices.
Other devices and metric definitions are preserved. Use **Revoke** to keep its history.

Schema 21 adds a hidden deletion marker to existing source rows. Only a generic revoked
identity and record suppression markers remain, so old files/uploads cannot silently restore
the device or readings. Explicitly register the same source ID and pair again to reuse it;
previously deleted record identities remain suppressed. Existing backups retain their older
state and restoring one restores that state. Health Connect originals and exported files require
their own explicit deletion outside Hub.

Database backup/restore and explicit local JSON export include metrics. Restoring a backup
restores its historical state, including its then-current suppression markers. Device TLS
keys and credentials remain in the local vault and are excluded from data export and sync.
Metrics stay outside shared-state sync unless their separate history-sharing category is
enabled. They remain excluded from the provider collector relay.
Operational logs and diagnostics never contain measurement values or payloads.

## Custom sources and API

Define a metric, register a source, and approve its metric IDs. JSON imports accept the batch
format below. CSV imports prompt for a JSON field-to-column mapping, timezone and selected
metric/unit. The default mapping is `{"start":"timestamp","value":"value"}`. Timestamp
columns must contain an explicit UTC offset; ambiguous local times are rejected. Optional
columns can map record_id, revision, end, timezone and reporting_date. Without record IDs,
CSV identity uses the exact file hash and row number; repeated identical files deduplicate.
For corrected or overlapping exports, provide stable record_id and revision columns.
CSV mappings are saved locally after successful import. Both formats are limited to 1 MiB
and 1,000 records per import; a preview precedes persistence.

```json
{
  "format": "personal-hub-metrics-v1",
  "source_id": "workshop-sensor",
  "records": [{
    "record_id": "temperature-00001",
    "metric_id": "temperature",
    "revision": 1,
    "value": 23.5,
    "unit": "celsius",
    "start": "2026-11-06T14:30:00Z",
    "timezone": "America/Chicago"
  }]
}
```

Public schema: `metrics-v1.schema.json`, generated by
`python -m personal_hub.metrics.schema`. Unknown fields, NaN/infinity, incompatible units,
naive timestamps, mixed source identities and unsupported formats are rejected.

| API | Input and authorization | Response |
| --- | --- | --- |
| POST /v1/pair | JSON token and source_id from enrollment string | source_id and credential |
| POST /v1/measurements/batches | Batch JSON; Bearer credential and X-Hub-Source | accepted, unchanged, suppressed counts after commit |
| GET /v1/status | Bearer credential and X-Hub-Source | format and ready state |

The client must verify the certificate SHA-256 fingerprint before sending secrets. No redirects
are followed. All endpoints are HTTPS. Enroll only against the explicitly chosen root device.
Uploads are bounded to 1 MiB/1,000 records, and requests have a ten-second application timeout
and a per-address sixty-per-minute limit. Authorization failures return 401/403, invalid
content 400, oversized content 413, rate limits 429, and pause 503. Retain and retry the same
record identities after interruption; acknowledgments are sent only after a committed batch.

Example external Python sender (Windows DPAPI credential storage):

```powershell
python scripts/send_metrics.py --state <private-sender-directory> --pair
python scripts/send_metrics.py --state <private-sender-directory> --file readings.json
```

The sender asks privately for the pairing string, pins the root certificate, retries bounded
failures and retains the input file. Source authors run their collectors externally; the Hub
process does not load their code. Local API access is a deliberate opt-in extension to the
previous outbound-only network boundary.

## Building and acceptance

The companion requires JDK 17, Android SDK platform 36, build tools 35.0.0 and Gradle 8.11.1.
Set JAVA_HOME and ANDROID_HOME to local installations, then run from `mobile/android`:

```text
./gradlew.bat --no-daemon :app:testDebugUnitTest :app:lintDebug :app:assembleDebug
./gradlew.bat --no-daemon :app:connectedDebugAndroidTest
```

From the repository root, `scripts/build_android_steps.ps1` also runs JVM tests and lint,
then copies an installable APK to `dist/android/PersonalHubSteps-debug.apk`.
Debug APK output: `app/build/outputs/apk/debug/app-debug.apk`. Release signing uses a private
keystore supplied outside version control. No production signing key is included.

Before device release, install on a supported phone, grant/deny/revoke permissions, walk to
generate actual steps, verify corrections and queues across phone/root restarts, then deliver
the same day through both transports. Confirm one root total, masking/lock, pairing revocation,
root offline recovery and explicit deletion. Automated fakes and loopback tests are recorded
separately from this physical-device acceptance.
