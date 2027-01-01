# Desktop, laptop and phone

## Unlocks and app switches — January 1, 2027

Usage sharing now also carries phone unlock times and phone/PC app-switch times in a new
`usage_events` collection: one record per device and UTC hour, holding exact times and the
app switched to. **Share PC and phone usage** (Windows) and **Share phone app usage,
unlocks and app switches** (Companion **0.14.0 (37)**) control it; there is no extra switch.

Update every PC and the phone. With incremental sync, a device that is not updated keeps
exchanging everything else and ignores the new history. Two cases wait for the update:

- A PC still on the older snapshot sync rejects a whole snapshot that contains the new
  collection. Update all PCs before syncing if any of them has not been migrated.
- A device that is not updated cannot read a recovery checkpoint made after the update.
  On an updated PC, make a new checkpoint before relying on recovery: rejoin requires one
  that covers every category the PC currently shares.

The phone sends its own events and does not receive other devices' events. Deleting a
phone's history or the phone on a PC removes its events there and on sharing PCs; whole
hourly records are removed, and the phone's originals remain.

## Phone upload only, one file per day — January 1, 2027

Companion **0.15.0 (39)** can send phone history without reading anything from a PC. It adds new
records to one file per day in `phone-uploads`, inside the shared folder on the phone. FolderSync
then has one folder and about one file a day to check.

1. Update and restart Hub on the PC first. An older Hub ignores `phone-uploads`.
2. On the phone, open **Settings → Shared-folder sync** and turn on **Upload only, one file per
   day**. Keep **Automatic folder upload** on: it only updates the file on the phone.
3. In FolderSync, create a second pair that sends the phone's `phone-uploads` folder one way to
   `phone-uploads` in the PC's sync folder. Leave its schedule and **Sync deletions** off.
4. Turn off the schedule of the old two-way pair. Keep that pair only as a way back.
5. Tap **Sync** on the new pair once a day. To include the latest minutes, use **Update today's upload file** first.

- The first file starts after the last record the PC confirmed, so nothing is skipped when switching.
- **Settings → Sync** on the PC shows the newest daily file and warns when an earlier day is missing
  or a file is unfinished. Later days wait until the missing one arrives.
- The phone keeps file sections privately for 30 days and repairs a missing or cut-short file.
- The phone no longer shows history received from a PC, receipts, or checkpoint recovery. Turn the
  option off and use the old two-way pair again for those.
- Retiring this phone on a PC does not reach the phone in this mode. The PC still ignores its
  later uploads.
- The phone shows its own last 7 days. It still stores 30 days (90 for travel).
- Files use the folder's existing protection. File names contain the day and a random writer ID.

## FolderSync run time

This applies to two-way sync. FolderSync checks every folder and file in the pair on each run, so a run can sit on
**Analyzing files** for several minutes and its folder total rises as it finds more. The
companion never reads `relay-objects`, `relay-index` or `relay-generations` inside
`.personal-hub-sync-v2`; they carry calendar, message, feed and watch data between PCs.
Excluding those three folders from the phone's pair shortens each run and does not affect
PC-to-PC delivery. In FolderSync that is one
**Exclude** filter, **Folder name starts with** `relay-`. Do not exclude the other folders,
and keep **Sync deletions** off.

## Incremental sync — December 31, 2026

The new desktop build and Companion **0.13.2 (36)** use a separate
`.personal-hub-sync-v2` directory inside the existing private transport folder.
Installing the build preserves v1 until explicit activation. The available PC and
phone were explicitly migrated on December 31. Their initial baseline and warm
exchange passed; current evidence and remaining release gates are in
the [sync worklog](PERSONAL_HUB_SYNC_V2_WORKLOG.md). The legacy setup below continues
to apply while v1 is selected, including its 50,000-record snapshot limit.

To migrate, back up each available device, update its app, and let the folder client
deliver the latest v1 files. On the designated Windows PC, open **Settings → Sync**,
enter the existing protection and choose **Upgrade this PC to incremental
sync**. This performs a final legacy reconciliation and verified local backup, then
queues a fixed private baseline followed by newer native changes. The old directory
and shards remain. Confirm counts and representative history before enabling automatic
work. An unavailable PC retains its old files and must upgrade/reconcile before v2
participation; do not treat its absence as retirement or proof that its edits arrived.

On the updated companion, open **Settings → Shared-folder sync** with the existing
folder/protection saved. Enable **Incremental sync (all participating devices must
upgrade)** after the PC publishes v2. Keep each existing sharing choice deliberate.
Separately enable receiving for supported categories if wanted. **Sync next catch-up
slice** runs bounded exchange work; continue slices while catch-up is pending. Initial
large archives may require many cycles. Received measurements, phone usage, travel and
listening appear in a separate read-only view. Receiving cannot start recorders, grant
source access or delete phone originals. Tasks, calendar editing and reflections are
unsupported on this companion and receive no applied acknowledgement.

Phone background work and FolderSync delivery are separate. WorkManager runs at a
minimum selected interval of 15 minutes and Android can delay it. FolderSync's
**Personal Hub Data** pair is also scheduled every 15 minutes; only that pair was given
automatic delivery, while Obsidian remains unscheduled. Two independent schedules and
cloud propagation can add delay. Folder publication, cloud delivery and a peer's durable
application are distinct statuses; none proves that a peer is currently online.
Companion **0.13.2 (36)** also repairs a saved failed periodic worker when scheduling
is reconciled on app opening or a saved interval change. It preserves a healthy job's
enqueue time. Previously enabled automatic sharing stays enabled; a force-stop still
requires reopening the app before Android can resume background work.

Desktop status shows raw native changes, queued operations, prepared publications/bytes,
initial collections, actual slice transfer and peer-applied progress. Editable conflicts
have **Review sync conflicts**; deletion restoration has **Review and restore retained
shared history**. Review the retained original before restoring: this creates a new
shared operation and can republish the content. Approved phone app labels/icons and
cached site icons survive migration without new network requests.

**Save or resume a recovery checkpoint** seals exact original publication envelopes and
coverage. Automatic checkpoints are at least a day apart. New roots reuse verified archive
files and add their new originals to the same archive, so each adds about four folders;
damaged copies receive new immutable files. A folder-sync app can skip folders whose name
starts with `recovery`. Normal sync does not need them, but checkpoint rejoin on that device and
checking a writer retirement do, so remove the filter first. Old bytes and deletion/restore identities are retained. No destructive archive GC
is enabled. The local storage limit includes the database, staging, recovery candidates
and known owned recovery copies; quota/low-space stops require attention and never trim
native history to fit. Logical deletion hides/suppresses content, while original versions
can remain in private journals and encrypted recovery archives. Folder/provider version
history has its own retention policy.

**Manage sync writer incarnations** offers explicit retirement, collector handover
resolution and checkpoint rejoin. Save a checkpoint first. Retirement does not revoke
folder access or erase already delivered copies. Rejoin stages a private candidate under
a new incarnation and retains the complete old database/queues privately. Activation
chooses the checkpoint; old drafts are not automatically carried forward. Review local
differences before activation, reconcile retained drafts explicitly, and restart desktop
collection deliberately afterward. Automatic delivery stays off after activation.
Incompatible legacy recurrence aliases require explicit reconciliation. Concurrent
offline provider-collector promotions retain the last validated snapshot until a
collector is explicitly selected; consumers never gain provider networking authority.

## Legacy snapshot setup and behavior

December 30, 2026: Windows and Companion **0.11.6 (32)** accept up to **64 MiB of
validated shared-history JSON** and **96 MiB per file envelope**, so independently valid
phone and PC histories can merge beyond the former 16 MiB combined limit. The existing
50,000-record/50,000-deletion-marker caps, per-record validation, identities, revisions,
sharing choices and protection modes remain. No history is trimmed to fit. Android profile
discovery reads at most 256 MiB across device files and counts actual bytes even when a
document provider reports zero or stale sizes. Provider relay retains its independent
16 MiB payload/20 MiB file limits. Update every participating Windows PC and install the
companion update before exchanging files above the older limits; no folder or key change
is required. An over-capacity merge fails before application/publication with a size message.

December 22, 2026: Companion **0.10.2 (23)** includes bounded local app-icon pixels
with approved phone usage; Windows peers forward these and cached website icons
with the usage category. Update every Windows Hub before using these optional
decorations. Icons appear after the phone uploads and each PC exchanges the shared
folder; no extra icon provider or network request is involved. Native usage records,
revisions, ownership, deletion and collection authority remain unchanged. Icon
caches are disposable and excluded from database backup and JSON export.

Updated December 12, 2026. Companion **0.8.5 (versionCode 17)** can publish its own encrypted
phone-history shard directly into the selected Windows shared-sync folder. This includes
opt-in phone steps, app usage and travel history. Neither PC needs to be online while the phone
uploads; the cloud-folder provider must then sync the file to each PC. Both Windows installations
remain full, independently useful hubs with separate databases and vaults. No Personal Hub
account, public desktop port or always-on PC is needed.

## Set up both PCs

1. Update both PCs to this build. Back up each database before the first exchange. Older
   builds cannot read the new history collections; update every participating PC together.
2. Provide the same shared folder on both computers using your existing cloud-folder client,
   an SMB share, removable storage or another private file transport. Select that folder in
   **Settings → Sync across devices**, then **Save folder** on each PC. Never put the live
   database or vault in the shared folder. The folder service must upload/download Hub's files.
3. Keep **Passphrase encryption** and use the same passphrase of at least twelve characters
   on both PCs. The optional unencrypted mode also applies to shared history: anyone with
   folder access can read and modify it. Choose a new folder to change protection modes.
4. Under **Device sync**, independently enable the categories you want
   on **both PCs**: app/site/phone usage, metrics, precise travel, and/or Places with visits.
   Every category starts off on each installation. Existing Activity sharing and the separate
   reflection opt-in retain their behavior. Starting collection does not enable sharing.
5. Choose **Sync now** on desktop, laptop, then desktop to exchange both initial histories.
   Both PCs can then edit tasks/Places and collect usage while the other is offline.
6. For background exchange, enter the existing passphrase in the sync field, check **Automatic
   folder sync on this PC**, select 1/5/15/30/60 minutes, and choose **Save
   automatic sync** on each PC. Setup first validates the folder/profile/passphrase, then
   saves the secret only in that Windows user's Hub DPAPI vault. The field is cleared.
   Hub must remain running, including in its tray. Folder, profile or protection changes
   require enabling automatic sync again. Disabling it removes the saved secret for its context.
   With incremental sync, app, site and media time and switch/unlock events are sent together
   about every 15 minutes, even at a shorter interval, so the folder gets fewer files. Tasks,
   calendar and other edits are not held. **Sync now** sends everything waiting.

## Upload phone data directly to the shared folder

On Android, update to Companion **0.8.5**, then open **Connect to Personal
Hub / Settings → Direct shared-folder upload**.

1. Choose the same logical shared-sync folder selected by both Windows installations. Use the
   Android system folder picker to grant access through your cloud-folder provider. Do not pick
   the APK update/distribution folder.
2. Select the same protection used by Windows. For passphrase encryption, enter the Windows sync
   passphrase; the phone stores it encrypted with Android Keystore. If the Windows folder is
   unencrypted, explicitly select that option. Anyone with access to an unencrypted folder can
   read or change its phone shard.
3. Separately choose **Share phone step history**, **Share phone app usage, unlocks and app switches**, and/or **Share phone
   travel history**. These controls are off by default and do not start collection. The Android
   share choice and the corresponding Windows **Device sync** category must both be enabled.
4. Choose **Upload selected phone data now**. The phone writes one `device-<id>.sync` shard under
   `.personal-hub-sync`. PCs read and merge it on **Sync now** or their next automatic folder
   exchange. The Android upload retains phone originals and does not mark LAN/cloud transfer
   queues as acknowledged.
5. Optionally enable **Automatic folder upload** and select 15, 30 or 60 minutes. Android
   background scheduling is best effort. The cloud-folder provider may require its own account
   sign-in, network access or later retry.

The direct path uses the shared-folder snapshot format, Scrypt passphrase derivation and
AES-256-GCM encryption already used by Windows. On first upload the phone checks existing shard
protection and profile identity before publishing. Phone steps keep their source ID; app usage
retains up to 30 days and travel up to 90 days. Shared snapshots retain the existing 50,000-record
bound, with 64 MiB plaintext and 96 MiB file-envelope bounds. Provider credentials, PC collection settings,
phone sensor credentials and unrelated phone data are never written.

**Remove phone shard and disconnect** removes the phone-owned shard and its saved folder grant and
passphrase. It leaves phone originals, copies already imported by either PC, and provider version
history intact. Turning a phone share category off stops future publication of that category; it
does not erase a copy a PC already imported. PC history deletion continues to use the desktop's
shared deletion markers and history controls.

The phone setup uses shared-folder delivery only. Device registration, LAN/cloud pairing,
per-source receipt controls and paired desktop review are removed from the current UI.
Existing histories and source identities remain intact; old transports do not start automatically.

Under **Device sync**, the connection-health summary shows the last successful shared-folder
exchange, peer and record counts, provider snapshot transfers and collector PC, and whether network
settings are pausing transfers.
The **Device / Last snapshot / Snapshot age** table lists this PC and each PC or phone shard
seen in the last successful exchange, with short device IDs, creation times in the Hub timezone
and elapsed ages. Times come from each device's clock; a future time is labeled **Device clock
ahead**. A recent folder exchange does not make an older device snapshot recent or prove the
device is online, and individual records can be older than their snapshot. Run **Sync now**
after upgrading to populate the list. It persists across restarts and failed exchanges without
probing the folder during display. Successful exchanges replace the list, so removed shards
disappear; selecting another folder clears it. Masking and lock clear the visible table.
Leave the provider role at **This device only** and connect provider accounts independently
if both PCs should refresh their own providers. That role does not disable shared history.
Alternatively keep the existing single **Provider collector** and **Snapshot consumer** setup
for bounded provider display snapshots. Credentials, provider grants, collection settings,
local aliases/exclusions, receiver permissions and running/unfinished timers never replicate.

## Changing the provider collector — December 26, 2026

Update and restart every Windows Hub before using this handover. Select **Provider
collector** on the new PC, then run **Sync now** (or wait for enabled automatic sync).
Its next successful publication takes over the single `provider.relay` file in
`.personal-hub-sync`. When the former collector next syncs, it becomes a **Snapshot
consumer** and receives the new collector's snapshot. Switching to **Snapshot consumer**
or **This device only** releases only a publication owned by that PC on its next sync;
it never removes another PC's publication. No manual file deletion is required.

Role selection itself uses only the local database. Pending takeover/release survives
restart and waits for normal sync, protection, lock, masking and network-pause checks.
Changing roles clears the old provider-transfer timestamp, device/count and calendar
cache so old received data is not labeled as a new publication. Shared history stays.
Role changes are rejected while a sync is running; retry after the worker completes.

Consumers can still read one legacy `collector-<device-id>.relay` file until an upgraded
collector publishes. A successful publication validates the profile, protection, identity
and bounds of legacy files, then retires them as `collector-<device-id>.retired`.
One retired copy per device is retained in the same private shared folder, using the
same protection as the original. Invalid or foreign-profile files are preserved and
reported rather than overwritten. An interrupted write preserves the previous readable
snapshot; interrupted legacy cleanup can retry while consumers use `provider.relay`.
Older Windows versions cannot read the new stable filename or follow the new owner.
Phone history files, Android, credentials, sharing categories and permissions are unchanged.

Cloud clients propagate the selected file asynchronously. Wait for the new publication
to reach the other PC before expecting its role to change; selecting two collectors
simultaneously is not a distributed lock or an immediate cross-PC election.

## Manage devices on this PC

Open **Settings → Manage devices** to select this PC, a device seen in the last
folder exchange, or a received phone/metric source. **Refresh devices** reloads
local metadata without probing the shared folder. Full IDs distinguish similarly
named devices; a phone's publishing shard and measurement source can have different IDs.

- Edit **Name** and choose **Save device settings**. Names are local aliases, persist
  across restarts, and appear in the snapshot table, metric/travel selectors and
  screen-time device review. They do not change record identities or names on other PCs.
- For a shared-folder peer, choose whether to import its snapshot, then save.
  **Remove device** confirms stopping direct imports on this PC. Existing history,
  the peer's file, other PCs and backups remain. Copies forwarded by another peer can
  still arrive. The device stays selectable so imports can be re-enabled later.
- **Hide from this list** leaves an entry out of this device list only, for example an
  old publishing ID from a phone that was set up again. History, snapshot imports,
  summaries and other lists are unchanged. **Show hidden devices** brings hidden entries
  back so **Show in this list** can restore them.
- For a metric source, choose a summary metric and **Use device for this metric's
  summaries**. This does not authorize collection or new phone receipt access.
- **Remove source and history** previews counts before confirmation, defaults to No,
  revokes existing local receipt authority, and uses the existing replay-protected
  deletion of that source's measurements, locations, phone app totals, unlocks and switches. Shared
  deletion follows enabled history categories. Phone originals and backups remain.

This PC cannot be removed here. Names, selections and details clear on privacy masking
or lock, and an open removal confirmation closes. Device changes wait while a folder
sync is active. Sharing categories and automatic sync remain in **Settings → Device sync**;
collection controls remain on their respective device and logging pages.

## Shared-folder status and compatibility

**Metrics → Shared folder** shows the last exchange, errors and enabled phone-history categories,
and opens the folder settings. Imported sources appear automatically in Overview, Travel history
and Usage by device. No source registration or LAN receipt approval is required for folder imports.
Source identities remain attached to records to avoid duplicates and preserve deletion behavior.
Use **Use selected source for summaries** in Overview to choose the new phone step source when an
older source is still selected. Previously imported history is retained.

Android 0.8.4 escaped slashes in step identity hashes on physical Android, which its JVM JSON
library did not reproduce. Companion 0.8.5 explicitly uses the Windows canonical JSON encoding.
Windows also recognizes the exact older slash-escaped hash of a validated measurement and
normalizes it before merging. Arbitrary identifiers still fail validation; repeated imports and
shared deletion use the same canonical identity. The existing uploaded shard can be read without
re-uploading from the phone. Shared-folder category, schema and encryption checks remain required.

## Review and deletion

**Logging → Screen time → Usage by device** shows a date range and device selector with separate
PC apps, PC websites and phone apps. Source IDs distinguish identical names. The existing
app/site review and Daily/Weekly summaries include replicated PC intervals; phone daily totals
remain separate in Usage by device. Phone days retain their original reporting timezone.
App/site durations overlap, and simultaneous use of two devices is two device durations,
not elapsed time worked. Do not add app, site and phone figures into a work-hours claim.
Metrics, travel and Places use their existing native review surfaces on either PC.

Delete PC usage through its existing date-range preview; delete received phone totals through
**Preview phone usage deletion**. Metrics, travel, Places and visits retain
their existing deletion controls. Shared-history deletion uses durable opaque tombstones;
stale shards and newer phone revisions cannot silently recreate deleted record identities.
If a peer deletes an interval that a PC is still recording, collection starts a fresh
interval at its next sample instead of restoring the deleted interval or stalling recording.
Explicit **Allow a deleted record to be imported again** for metrics creates a new restoration
clock, allowing deliberate restoration to propagate; deleting it again blocks earlier grants.
Explicit re-registration similarly restores a deleted source's registration without restoring
its separately deleted readings or copying collection credentials/permissions to peers.

Device deletion previews also count received phone app totals. It removes metric, travel and
phone-usage payloads, clears local phone receipt permission and invalidates existing cloud/mobile
authority. Shared source deletion propagates when its metadata category is enabled. Revocation
is local permission management and preserves accepted history. A replicated source is marked
history-only and cannot authenticate, pair or upload directly until explicitly approved locally.

Turning a category off stops receiving/publishing it on that PC and does not imply deletion.
Already received local records, other devices, existing shard copies, backups and cloud-folder
version history retain their copies. Deleting phone-local history pauses collection, disables
future screen-time transfer, drops its pending cloud usage batch and gives future collection
new record identities. Version 0.7.1 also clears encrypted acknowledgement revisions under
the transfer lock, so an in-flight request cannot recreate the deleted delivery cache.
It does not remotely erase delivered PC copies. Delete those on Windows.
Ordinary Hub database backups/restores include the new history metadata and received phone data;
JSON export includes received phone totals. Vault keys/passphrases never enter either sync or export.
Restoring the active database disables automatic shared-folder sync until explicitly enabled again.

## Pause, errors and bounds

Automatic PC sync checks lock, privacy masking and network pause before vault or folder access,
and rechecks before applying/publishing. Manual sync keeps its existing explicit file-operation
behavior. Neither path calls provider APIs. Folder I/O and encryption run on the background worker
for automatic sync; only one run can execute on each PC. Local edits/deletions during folder reads
are re-read and merged before application. Missed intervals coalesce into one attempt; there is
no backlog replay or aggressive retry. With incremental sync, a local edit starts an automatic
slice about 3 seconds later, but change-triggered slices start at most once every 30 seconds,
so continuous screen-time or browser recording cannot keep sync running nonstop; the selected
interval remains the periodic fallback. A slice that only published local changes leaves the
open pages as they are; the desktop re-renders when peer changes were applied. Status reports
pending work, paused state, success or a safe failure. An unavailable folder preserves local
data and retries at the selected interval.

The existing shared snapshot remains bounded at 50,000 records, 50,000 deletion markers and
64 MiB of validated plaintext per device. Each native history collection and the combined
history export are additionally capped at 50,000 identities, including deletion markers.
History export fails rather than publishing a partial
snapshot, because missing records can represent deletions. Large travel/usage archives can reach
these limits; keep backups and use explicit history deletion to reduce the selected shared data,
or leave that category local. There is no silent truncation or automatic data removal.

## Acceptance

`tests/test_device_sync.py` covers two isolated full hubs, all native history kinds, category
opt-in/opt-out, history-only source authority, highest-revision merging despite clock skew,
deletion/replay and explicit restoration, background vault/pause boundaries, mid-sync local edits,
TLS phone receipt, authenticated cloud import-before-receipt, JSON export and backup/restore.
`tests/ui/test_device_sync_ui.py` covers category controls, source permission, populated device
review and privacy clearing. Android `ScreenTimeWireTest` covers stable daily identities,
revisions, deletion generations and duration bounds. Run the complete Hub lane, Android JVM/lint
and APK build, then follow the stable private Drive delivery workflow.
`ScreenTimeTransferDataTest` verifies local deletion of encrypted delivery state without
deleting pending metric delivery; its instrumentation APK is compiled, with execution pending
a physical phone or emulator.

Physical phone Usage access, walking/travel accuracy, manufacturer scheduling, two real Windows
PCs/cloud-folder propagation, Wi-Fi/cellular relay deployment and display accessibility remain
manual acceptance checks. Deterministic tests do not establish physical-device or hosting acceptance.
