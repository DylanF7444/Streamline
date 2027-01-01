package org.personalhub.metrics

import android.content.Context
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.Switch
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@Composable
fun FolderSyncControls(
    context: Context,
    available: Boolean,
    refreshKey: Int,
    chooseFolder: (String?) -> Unit,
    action: (suspend () -> Unit) -> Unit,
    message: (String) -> Unit,
) {
    val prefs = remember { context.getSharedPreferences("metrics", Context.MODE_PRIVATE) }
    var configured by remember(refreshKey) { mutableStateOf(PhoneFolderSync.configured(context)) }
    var protected by remember(refreshKey) { mutableStateOf(true) }
    var passphrase by remember(refreshKey) { mutableStateOf("") }
    var shareSteps by remember(refreshKey) { mutableStateOf(prefs.getBoolean("folder_share_steps", false)) }
    var shareUsage by remember(refreshKey) { mutableStateOf(prefs.getBoolean("folder_share_usage", false)) }
    var shareTravel by remember(refreshKey) { mutableStateOf(prefs.getBoolean("folder_share_travel", false)) }
    var sharePlayback by remember(refreshKey) { mutableStateOf(prefs.getBoolean("folder_share_playback", false)) }
    var automatic by remember(refreshKey) { mutableStateOf(prefs.getBoolean("folder_sync_automatic", false)) }
    var interval by remember(refreshKey) {
        mutableStateOf(SyncInterval.minutes(prefs.getInt("sync_interval_minutes", 15)))
    }
    var confirmDisconnect by remember { mutableStateOf(false) }
    var confirmRejoin by remember { mutableStateOf(false) }
    var incremental by remember(refreshKey) { mutableStateOf(prefs.getBoolean("folder_sync_v2", false)) }
    var daily by remember(refreshKey) { mutableStateOf(prefs.getBoolean("folder_upload_daily", false)) }
    var receiveRevision by remember { mutableStateOf(0) }
    var lastSuccess by remember(refreshKey) {
        mutableLongStateOf(prefs.getLong("folder_sync_last_success", 0L))
    }
    var lastStatus by remember(refreshKey) {
        mutableStateOf(prefs.getString("folder_sync_last_status", null))
    }

    HorizontalDivider()
    Text("Shared-folder sync", style = MaterialTheme.typography.titleLarge)
    Text(
        "The phone can publish its own encrypted shard to the same shared folder used by both PCs. The phone does not need to connect to a PC first. Choose the exact shared sync folder configured in Windows; each PC must also enable the matching Device sync category.",
    )
    Text("Phone data to publish", style = MaterialTheme.typography.titleMedium)
    ToggleRow(shareSteps, available, "Share phone step history") {
        shareSteps = it
        prefs.edit().putBoolean("folder_share_steps", it).apply()
        if (!it) action { withContext(Dispatchers.IO) { SyncV2Sources.disable(context, "steps") } }
    }
    ToggleRow(shareUsage, available, "Share phone app usage, unlocks and app switches") {
        shareUsage = it
        prefs.edit().putBoolean("folder_share_usage", it).apply()
        if (!it) action { withContext(Dispatchers.IO) { SyncV2Sources.disable(context, "usage") } }
    }
    ToggleRow(shareTravel, available, "Share phone travel history") {
        shareTravel = it
        prefs.edit().putBoolean("folder_share_travel", it).apply()
        if (!it) action { withContext(Dispatchers.IO) { SyncV2Sources.disable(context, "travel") } }
    }
    ToggleRow(sharePlayback, available, "Share listening history") {
        sharePlayback = it
        prefs.edit().putBoolean("folder_share_playback", it).apply()
        if (!it) action { withContext(Dispatchers.IO) { SyncV2Sources.disable(context, "playback") } }
    }
    Text(
        "Collection and folder sharing are separate. Steps keep their source identity; phone app usage, unlocks and app switches retain the latest 30 days; travel retains the latest 90 days. The phone keeps its local history after upload.",
    )
    if (!configured) {
        OutlinedTextField(
            value = passphrase,
            onValueChange = { passphrase = it.take(1024) },
            label = { Text("Shared-folder passphrase (12+ characters)") },
            visualTransformation = PasswordVisualTransformation(),
            enabled = available && protected,
            modifier = Modifier.fillMaxWidth(),
        )
        ToggleRow(!protected, available, "This Windows sync folder uses no passphrase") {
            protected = !it
            if (!protected) passphrase = ""
        }
        if (!protected) {
            Text(
                "Without encryption, anyone with access to the shared folder can read or change phone history.",
                color = MaterialTheme.colorScheme.error,
            )
        }
        OutlinedButton(
            enabled = available && (!protected || passphrase.codePointCount(0, passphrase.length) >= 12),
            onClick = { chooseFolder(if (protected) passphrase else null); passphrase = "" },
            modifier = Modifier.fillMaxWidth(),
        ) {
            Text("Choose shared folder")
        }
    } else {
        Text("Shared folder and protection saved in this phone's private Android Keystore storage.")
        ToggleRow(incremental, available && !incremental, "Incremental sync (all participating devices must upgrade)") {
            incremental = it
            prefs.edit().putBoolean("folder_sync_v2", it).putString("folder_sync_generation", java.util.UUID.randomUUID().toString()).apply()
        }
        if (incremental) {
            ToggleRow(daily, available, "Upload only, one file per day") {
                daily = it
                check(prefs.edit().putBoolean("folder_upload_daily", it)
                    .putString("folder_sync_generation", java.util.UUID.randomUUID().toString()).commit())
            }
            if (daily) Text("New phone records are added to one file a day in this folder's phone-uploads folder. In FolderSync, send only phone-uploads to your PC's folder, one way, once a day. Nothing is read from the PC. Your PC shows what arrived.")
        }
        if (incremental && !daily) {
            Text("Uses a separate version 2 folder. Upgrade the PC and run its incremental sync first. Older PCs retain their old files and must reconcile when upgraded. FolderSync delivers this local folder separately on its own schedule.")
            Text("Receive shared history on this phone", style = MaterialTheme.typography.titleMedium)
            for ((key, title) in listOf("steps" to "Receive shared measurements", "usage" to "Receive shared phone app usage", "travel" to "Receive shared travel", "playback" to "Receive shared listening history")) {
                var receive by remember(refreshKey, key) { mutableStateOf(prefs.getBoolean("folder_receive_$key", false)) }
                ToggleRow(receive, available, title) { receive = it; prefs.edit().putBoolean("folder_receive_$key", it).apply(); receiveRevision++ }
            }
            Text("Received history is a separate read-only view. Receiving never starts phone collection, grants source permissions or deletes phone originals. Tasks, calendar editing and other unsupported collections are not acknowledged by this companion.")
            SharedHistoryControls(context, refreshKey + receiveRevision, action)
        }
        if (incremental) {
            Text("Private replication journal limit", style = MaterialTheme.typography.titleMedium)
            var storageLimit by remember(refreshKey) { mutableStateOf(prefs.getInt("folder_sync_storage_mib", 8192)) }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for (mib in listOf(1024, 4096, 8192, 16384)) FilterChip(selected = storageLimit == mib, enabled = available,
                    label = { Text("${mib / 1024} GiB") }, onClick = { storageLimit = mib; prefs.edit().putInt("folder_sync_storage_mib", mib).apply() })
            }
            Text("Native pre-outbox buffers stop at 2 million records or 2 GiB per store and retain queued data. Later observations remain in the recorder under its normal retention until reseeding can resume. Old-folder queues stay in private quarantine. Earlier versions can remain in private journals and encrypted recovery files after logical deletion; clearing recorder history leaves those replication copies and delivered PC copies intact.")
        }
        if (incremental && !daily) {
            Text("Checkpoint recovery", style = MaterialTheme.typography.titleMedium)
            Text("For a retired or restored writer, prepare a private checkpoint candidate, then review its status before activation. Recovery requires receive approval for currently shared categories. It leaves recorder originals in place and retains old unsent operations and queues privately; they are never carried into the new writer automatically. Automatic upload is off after activation.")
            for ((operation, title) in listOf("prepare" to "Prepare fresh checkpoint recovery", "resume" to "Resume private checkpoint copying")) {
                OutlinedButton(enabled = available, onClick = {
                    action {
                        val result = withContext(Dispatchers.IO) { PhoneFolderSync.recover(context, operation) }
                        withContext(Dispatchers.Main) { lastStatus = result; message(result) }
                    }
                }, modifier = Modifier.fillMaxWidth()) { Text(title) }
            }
            OutlinedButton(enabled = available, onClick = { confirmRejoin = true }, modifier = Modifier.fillMaxWidth()) {
                Text("Use verified checkpoint; keep old versions private…")
            }
        }
        OutlinedButton(
            enabled = available,
            onClick = {
                action {
                    val result = PhoneFolderSync.upload(context)
                    withContext(Dispatchers.Main) {
                        lastSuccess = prefs.getLong("folder_sync_last_success", 0L)
                        lastStatus = prefs.getString("folder_sync_last_status", null)
                        message(result)
                    }
                }
            },
            modifier = Modifier.fillMaxWidth(),
        ) {
            Text(if(daily) "Update today's upload file" else if(incremental) "Sync next catch-up slice" else "Upload selected phone data now")
        }
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text("Automatic folder upload", Modifier.weight(1f))
            Switch(
                checked = automatic,
                enabled = available,
                onCheckedChange = {
                    automatic = it
                    prefs.edit().putBoolean("folder_sync_automatic", it).remove("last_auto_attempt").apply()
                    AutoSync.schedule(context)
                },
            )
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            SyncInterval.choices.forEach { minutes ->
                FilterChip(
                    selected = interval == minutes,
                    enabled = available && automatic,
                    label = { Text("$minutes min") },
                    onClick = {
                        interval = minutes
                        prefs.edit().putInt("sync_interval_minutes", minutes).remove("last_auto_attempt").apply()
                        AutoSync.schedule(context)
                    },
                )
            }
        }
        Text(
            if(daily) "Keep this on. It only updates the file on this phone, so it uses no internet. Android may delay a run."
            else "Automatic upload uses Android's best-effort background schedule. The selected cloud-folder provider must be available to the phone and must sync this folder to both PCs.",
        )
        if (lastSuccess > 0) {
            Text(
                (if(daily) "Upload file last updated: " else "Last successful folder upload: ") +
                    Instant.ofEpochMilli(lastSuccess).atZone(AppTimezone.zone(context))
                        .format(DateTimeFormatter.ofPattern("MMM d, h:mm a")),
            )
        }
        lastStatus?.let { Text(it, color = MaterialTheme.colorScheme.primary) }
        TextButton(enabled = available, onClick = { confirmDisconnect = true }) {
            Text(if(incremental) "Disconnect incremental sync" else "Remove phone shard and disconnect")
        }
    }
    Text(
        "Phone folder upload uses the Windows shared-folder passphrase, not the APK update folder. Windows providers, credentials, collection permissions and unrelated phone data are never included. Turning a category off does not delete copies already imported by a PC.",
    )
    if (confirmRejoin) {
        AlertDialog(onDismissRequest = { confirmRejoin = false }, title = { Text("Activate the verified checkpoint?") },
            text = { Text("Use the privately verified checkpoint under a new writer incarnation? Recorder originals and old journals/queues remain private. Old unsent versions will require explicit reconciliation and will not be republished automatically. Automatic folder upload will be off.") },
            confirmButton = { TextButton(onClick = {
                confirmRejoin = false
                action {
                    val result = withContext(Dispatchers.IO) { PhoneFolderSync.recover(context, "activate") }
                    withContext(Dispatchers.Main) { automatic = prefs.getBoolean("folder_sync_automatic", false); lastStatus = result; message(result) }
                }
            }) { Text("Use checkpoint") } },
            dismissButton = { TextButton(onClick = { confirmRejoin = false }) { Text("Cancel") } })
    }
    if (confirmDisconnect) {
        AlertDialog(
            onDismissRequest = { confirmDisconnect = false },
            title = { Text("Remove phone folder upload?") },
            text = {
                Text(
                    if(incremental) "This clears this phone's saved folder access and passphrase. Published immutable history remains available for peer recovery. Phone originals and copies received by PCs remain intact."
                    else "This removes only the phone's encrypted shard from the selected folder and clears its saved folder access and passphrase. It does not delete phone originals, copies already imported by either PC, or the cloud provider's version history.",
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        confirmDisconnect = false
                        action {
                            PhoneFolderSync.forget(context)
                            withContext(Dispatchers.Main) {
                                configured = false
                                protected = true
                                passphrase = ""
                                shareSteps = false
                                shareUsage = false
                                shareTravel = false
                                automatic = false
                                lastSuccess = 0L
                                lastStatus = prefs.getString("folder_sync_last_status", null)
                                message("Phone shard removed. Phone history and PC copies are preserved.")
                            }
                        }
                    },
                ) { Text("Remove shard") }
            },
            dismissButton = {
                TextButton(onClick = { confirmDisconnect = false }) { Text("Cancel") }
            },
        )
    }
}
