package org.personalhub.metrics

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

@Composable
fun LocationControls(
    context: Context,
    available: Boolean,
    start: () -> Unit,
    action: (suspend () -> Unit) -> Unit,
    export: (String) -> Unit,
    message: (String) -> Unit,
) {
    val dao = remember { LocationDatabase.get(context).locations() }
    val pending by remember(dao) { dao.pendingCount() }.collectAsState(initial = 0)
    val latest by remember(dao) { dao.latest() }.collectAsState(initial = null)
    val status by LocationService.status.collectAsState()
    val prefs = remember { context.getSharedPreferences("metrics", Context.MODE_PRIVATE) }
    var passphrase by remember { mutableStateOf("") }
    var detailed by remember { mutableStateOf(prefs.getBoolean("location_detailed", false)) }
    var confirmDelete by remember { mutableStateOf(false) }
    var settings by remember { mutableStateOf(false) }
    var transfer by remember { mutableStateOf(prefs.getBoolean("location_transfer", false)) }
    val running = status.startsWith("Recording") || status.startsWith("Location provider")
    HorizontalDivider()
    Text("Travel history", style = MaterialTheme.typography.titleLarge)
    Text(
        "Save where you travel, then review daily or weekly maps in Personal Hub. Recording continues with the screen off and shows a notification. Locations stay private on this phone until you enable paired transfer or export them."
    )
    Text(status, color = MaterialTheme.colorScheme.primary)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Button(enabled = available && !running, onClick = start, modifier = Modifier.weight(1f)) {
            Text("Start travel recording")
        }
        OutlinedButton(
            enabled = running,
            modifier = Modifier.weight(1f),
            onClick = {
                prefs.edit().putBoolean("location_requested", false).commit()
                context.stopService(Intent(context, LocationService::class.java))
                message("Travel recording paused. Saved locations remain on this phone.")
            },
        ) {
            Text("Pause travel")
        }
    }
    Text("$pending location samples waiting to transfer")
    latest?.let { point ->
        val text =
            Instant.ofEpochMilli(point.capturedAt)
                .atZone(ZoneId.of(prefs.getString("timezone", "UTC")))
                .format(DateTimeFormatter.ofPattern("MMM d, h:mm a"))
        Text("Last saved location: $text")
    }
    Button(enabled = available, onClick = { action { message(LocationHistory.sync(context)) } }) {
        Text("Sync travel with Personal Hub")
    }
    TextButton(onClick = { settings = !settings }) {
        Text(if (settings) "Hide travel settings" else "Travel connection, export and privacy")
    }
    if (settings) {
        ToggleRow(transfer, available, "Send travel to my paired PC using the selected transfer mode") {
            transfer = it
            prefs.edit().putBoolean("location_transfer", it).commit()
        }
        TextButton(
            enabled = available,
            onClick = {
                transfer = false
                prefs.edit().putBoolean("location_transfer", false).commit()
                CredentialStore(context, phone = true).clear()
                action { CloudRelay.forget(context, phone = true) }
                message(
                    "Travel PC connection forgotten. Phone locations are preserved. Revoke the source on the PC to reject already issued credentials."
                )
            },
        ) {
            Text("Forget travel PC connection")
        }
        Text("Travel Source ID: ${StepProfile.phoneSource(context)}")
        TextButton(
            onClick = {
                (context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager)
                    .setPrimaryClip(
                        ClipData.newPlainText("Travel source ID", StepProfile.phoneSource(context))
                    )
            }
        ) {
            Text("Copy travel source ID")
        }
        Text(
            "Register this Source ID on the PC in Logging → Metrics → Devices and transfer. Select the phone step source to pair its Source ID using the matching LAN or encrypted cloud pairing field in Settings below. In Travel history, separately allow this device to send location history. No background-location permission or automatic boot recording is requested."
        )
        ToggleRow(
            detailed,
            available && !running,
            "More frequent fixes (about 1 minute; uses more battery)",
        ) {
            detailed = it
            prefs.edit().putBoolean("location_detailed", it).apply()
        }
        Text(
            "Default requests are about 2 minutes; stationary points are saved about every 10 minutes. Android, signal and battery policies may create gaps. Approximate permission produces a less precise route. Keep up to 90 days on the phone; the PC has its own retention control. Stop and restart recording after changing frequency or restarting the phone."
        )
        OutlinedTextField(
            passphrase,
            { passphrase = it.take(1024) },
            label = { Text("Location export passphrase (12+ characters)") },
            visualTransformation = PasswordVisualTransformation(),
            modifier = Modifier.fillMaxWidth(),
        )
        Button(
            enabled = available && passphrase.codePointCount(0, passphrase.length) >= 12,
            onClick = {
                val selected = passphrase
                passphrase = ""
                export(selected)
            },
        ) {
            Text("Export encrypted travel history")
        }
        OutlinedButton(enabled = available, onClick = { confirmDelete = true }) {
            Text("Delete travel history from this phone")
        }
        Text(
            "Precise coordinates are sensitive. Deleting phone history does not delete PC history or exported files. GeoJSON exports from the PC are plaintext. No location appears in the recording notification."
        )
    }
    if (confirmDelete)
        AlertDialog(
            onDismissRequest = { confirmDelete = false },
            title = { Text("Delete phone travel history?") },
            text = {
                Text(
                    "This stops travel recording and permanently deletes all saved and queued locations on this phone. PC copies and exported files remain."
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        confirmDelete = false
                        transfer = false
                        prefs.edit().putBoolean("location_transfer", false).commit()
                        prefs.edit().putBoolean("location_requested", false).commit()
                        context.stopService(Intent(context, LocationService::class.java))
                        action {
                            LocationHistory.clear(context)
                            message("Phone travel history deleted.")
                        }
                    }
                ) {
                    Text("Delete locations")
                }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Cancel") } },
        )
}

@Composable
internal fun ToggleRow(value: Boolean, enabled: Boolean, label: String, change: (Boolean) -> Unit) {
    Row(
        modifier =
            Modifier.fillMaxWidth()
                .toggleable(
                    value = value,
                    enabled = enabled,
                    role = Role.Checkbox,
                    onValueChange = change,
                ),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Checkbox(checked = value, onCheckedChange = null, enabled = enabled)
        Text(label, Modifier.weight(1f))
    }
}
