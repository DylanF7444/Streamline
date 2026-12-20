# Desktop, laptop and phone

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
3. Separately choose **Share phone step history**, **Share phone app usage**, and/or **Share phone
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
retains up to 30 days and travel up to 90 days. Shared snapshots retain the existing 50,000-record,
16 MiB plaintext and 20 MiB encrypted-file bounds. Provider credentials, PC collection settings,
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
- For a metric source, choose a summary metric and **Use device for this metric's
  summaries**. This does not authorize collection or new phone receipt access.
- **Remove source and history** previews counts before confirmation, defaults to No,
  revokes existing local receipt authority, and uses the existing replay-protected
  deletion of that source's measurements, locations and phone app totals. Shared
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
no backlog replay or aggressive retry. Status reports pending work, paused state, success or a safe
failure. An unavailable folder preserves local data and retries at the selected interval.

The existing shared snapshot remains bounded at 50,000 records, 50,000 deletion markers and
16 MiB of validated plaintext per device. Each native history collection and the combined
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
