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
    val running = status.startsWith("Recording") || status.startsWith("Location provider")
    HorizontalDivider()
    Text("Travel history", style = MaterialTheme.typography.titleLarge)
    Text(
        "Save where you travel, then review daily or weekly maps in Personal Hub. Recording continues with the screen off and shows a notification. Locations stay private on this phone until you enable shared-folder travel sharing or export them."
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
    Text("Shared-folder uploads preserve your phone originals.")
    latest?.let { point ->
        val text =
            Instant.ofEpochMilli(point.capturedAt)
                .atZone(ZoneId.of(prefs.getString("timezone", "UTC")))
                .format(DateTimeFormatter.ofPattern("MMM d, h:mm a"))
        Text("Last saved location: $text")
    }
    Button(enabled = available, onClick = { action { message(PhoneFolderSync.upload(context)) } }) {
        Text("Upload selected history to shared folder")
    }
    TextButton(onClick = { settings = !settings }) {
        Text(if (settings) "Hide travel settings" else "Travel recording, export and privacy")
    }
    if (settings) {
        Text("Enable Share phone travel history in Settings → Direct shared-folder upload. On each PC, enable precise travel sharing in Device sync. No device registration is needed.")
        ToggleRow(
            detailed,
            available && !running,
            "More frequent fixes (about 5 seconds; uses more battery)",
        ) {
            detailed = it
            prefs.edit().putBoolean("location_detailed", it).apply()
        }
        Text(
            "Default requests are about 10 seconds while recording; movement is saved beyond accuracy jitter, with stationary points about every 10 minutes. Allow precise location in Android settings for street-level detail. Android, signal and battery policies may create gaps. More frequent GPS uses more battery and storage. Keep up to 90 days or 100,000 samples on the phone; recording stops when full. Stop and restart recording after changing frequency or restarting the phone."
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
