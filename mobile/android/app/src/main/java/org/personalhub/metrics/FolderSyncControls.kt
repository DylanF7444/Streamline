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
    var lastSuccess by remember(refreshKey) {
        mutableLongStateOf(prefs.getLong("folder_sync_last_success", 0L))
    }
    var lastStatus by remember(refreshKey) {
        mutableStateOf(prefs.getString("folder_sync_last_status", null))
    }

    HorizontalDivider()
    Text("Direct shared-folder upload", style = MaterialTheme.typography.titleLarge)
    Text(
        "The phone can publish its own encrypted shard to the same shared folder used by both PCs. The phone does not need to connect to a PC first. Choose the exact shared sync folder configured in Windows; each PC must also enable the matching Device sync category.",
    )
    Text("Phone data to publish", style = MaterialTheme.typography.titleMedium)
    ToggleRow(shareSteps, available, "Share phone step history") {
        shareSteps = it
        prefs.edit().putBoolean("folder_share_steps", it).apply()
    }
    ToggleRow(shareUsage, available, "Share phone app usage") {
        shareUsage = it
        prefs.edit().putBoolean("folder_share_usage", it).apply()
    }
    ToggleRow(shareTravel, available, "Share phone travel history") {
        shareTravel = it
        prefs.edit().putBoolean("folder_share_travel", it).apply()
    }
    ToggleRow(sharePlayback, available, "Share listening history") {
        sharePlayback = it
        prefs.edit().putBoolean("folder_share_playback", it).apply()
    }
    Text(
        "Collection and folder sharing are separate. Steps keep their source identity; phone app usage retains the latest 30 days; travel retains the latest 90 days. The phone keeps its local history after upload.",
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
            Text("Upload selected phone data now")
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
            "Automatic upload uses Android's best-effort background schedule. The selected cloud-folder provider must be available to the phone and must sync this folder to both PCs.",
        )
        if (lastSuccess > 0) {
            Text(
                "Last successful folder upload: " +
                    Instant.ofEpochMilli(lastSuccess).atZone(ZoneId.systemDefault())
                        .format(DateTimeFormatter.ofPattern("MMM d, h:mm a")),
            )
        }
        lastStatus?.let { Text(it, color = MaterialTheme.colorScheme.primary) }
        TextButton(enabled = available, onClick = { confirmDisconnect = true }) {
            Text("Remove phone shard and disconnect")
        }
    }
    Text(
        "Phone folder upload uses the Windows shared-folder passphrase, not the APK update folder. Windows providers, credentials, collection permissions and unrelated phone data are never included. Turning a category off does not delete copies already imported by a PC.",
    )
    if (confirmDisconnect) {
        AlertDialog(
            onDismissRequest = { confirmDisconnect = false },
            title = { Text("Remove phone folder upload?") },
            text = {
                Text(
                    "This removes only the phone's encrypted shard from the selected folder and clears its saved folder access and passphrase. It does not delete phone originals, copies already imported by either PC, or the cloud provider's version history.",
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
