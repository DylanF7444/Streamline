package org.personalhub.metrics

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
    val latest by remember(dao) { dao.latest() }.collectAsState(initial = null)
    val status by LocationService.status.collectAsState()
    val dropped by LocationService.droppedSamples.collectAsState()
    val prefs = remember { context.getSharedPreferences("metrics", Context.MODE_PRIVATE) }
    var passphrase by remember { mutableStateOf("") }
    var detailed by remember { mutableStateOf(prefs.getBoolean("location_detailed", false)) }
    var adaptive by remember { mutableStateOf(prefs.getBoolean("location_adaptive", true)) }
    var fallback by remember { mutableStateOf(prefs.getBoolean("location_network_fallback", true)) }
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
    TravelHealth(context, dao, latest, dropped)
    Button(enabled = available, onClick = { action { message(PhoneFolderSync.upload(context)) } }) {
        Text("Upload selected history to shared folder")
    }
    TextButton(onClick = { settings = !settings }) {
        Text(if (settings) "Hide travel settings" else "Travel recording, export and privacy")
    }
    Disclosure(settings) {
        Text("Enable Share phone travel history in Settings → Direct shared-folder upload. On each PC, enable precise travel sharing in Device sync. No device registration is needed.")
        ToggleRow(adaptive, available, "Adaptive sampling (less often while stationary)") {
            adaptive = it
            prefs.edit().putBoolean("location_adaptive", it).apply()
        }
        ToggleRow(
            detailed,
            available,
            "Detailed sampling: 5 seconds (off: 10 seconds)",
        ) {
            detailed = it
            prefs.edit().putBoolean("location_detailed", it).apply()
        }
        ToggleRow(fallback, available, "Use approximate network locations when GPS is unavailable") {
            fallback = it
            prefs.edit().putBoolean("location_network_fallback", it).apply()
        }
        Text(
            "Adaptive sampling uses the detailed interval while moving or checking movement. After two minutes of precise GPS within an uncertainty-aware stationary area, requests slow to 60 seconds with an armed significant-motion sensor, or 30 seconds without one. Motion or observed displacement restores detailed sampling; departure detection can be delayed until the next fix. Weak GPS restores detailed requests. Turn adaptive sampling off for fixed-interval recording. Approximate network fallback and precise-GPS priority remain active. Actual Android delivery and battery savings vary. Health distinguishes intentional slower sampling from missing observations. Keep up to 90 days or 2,000,000 samples; recording stops safely if full or phone space is low. Sharing has a separate 50,000-record limit and does not remove phone originals. Restart recording after restarting the phone."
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
                    "This stops travel recording and deletes locations from the phone recorder. Private replication journals, old-folder quarantine, PC copies and exported files can retain earlier observations."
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
                            message("Phone recorder travel history cleared. Replication copies can remain.")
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
