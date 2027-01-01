package org.personalhub.metrics

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive

@Composable
fun ScreenTimeControls(
    context: Context,
    available: Boolean,
    action: (suspend () -> Unit) -> Unit,
    message: (String) -> Unit,
) {
    val dao = remember { ScreenTimeDatabase.get(context).usage() }
    val history = remember { ScreenTimeHistory(context) }
    val access = remember { AndroidScreenTimeAccess(context) }
    val state by remember { dao.observeState() }.collectAsState(initial = null)
    var granted by remember { mutableStateOf(access.granted()) }
    val zone = rememberAppTimezone(context)
    var today by remember { mutableStateOf(LocalDate.now(zone)) }
    var selected by remember { mutableStateOf<LocalDate?>(null) }
    val day = selected ?: today
    val rows by remember(day) { dao.day(day.toString()) }.collectAsState(initial = emptyList())
    var expanded by remember { mutableStateOf(false) }
    var confirmDelete by remember { mutableStateOf(false) }
    DisposableEffect(context) {
        val lifecycle = (context as ComponentActivity).lifecycle
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) granted = access.granted()
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    LaunchedEffect(zone) {
        while (isActive) {
            today = LocalDate.now(zone)
            delay(30_000)
        }
    }
    HorizontalDivider()
    Text("Screen time", style = MaterialTheme.typography.titleLarge)
    Text(
        "Track time spent in foreground apps, phone unlocks and app switches on this phone. Usage access, recording and sending to your PC are separate permissions."
    )
    Text(
        when {
            !granted -> "Usage access needed • recording is off"
            state?.enabled == true -> "Screen time enabled"
            else -> "Screen time is paused"
        },
        color = MaterialTheme.colorScheme.primary,
    )
    if (!granted) {
        Button(
            enabled = available,
            onClick = {
                try {
                    context.startActivity(
                        Intent(
                            Settings.ACTION_USAGE_ACCESS_SETTINGS,
                            Uri.parse("package:${context.packageName}"),
                        )
                    )
                } catch (_: Exception) {
                    message(
                        "Open Android Settings → Special app access → Usage access → Personal Hub Companion."
                    )
                }
            },
        ) {
            Text("Allow Usage access")
        }
        Text(
            "In Android Settings, allow Personal Hub Companion to access usage, then return here and enable tracking. Granting access alone does not start recording."
        )
    }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Button(
            enabled = available && granted && state?.enabled != true,
            modifier = Modifier.weight(1f),
            onClick = {
                action {
                    history.enable()
                    message(
                        "Screen time enabled. Counting starts now; earlier usage is not imported."
                    )
                }
            },
        ) {
            Text("Enable screen time")
        }
        OutlinedButton(
            enabled = available && state?.enabled == true,
            modifier = Modifier.weight(1f),
            onClick = {
                action {
                    history.pause()
                    message("Screen time paused. Saved history is preserved.")
                }
            },
        ) {
            Text("Pause screen time")
        }
    }
    TextButton(onClick = { expanded = !expanded }) {
        Text(if (expanded) "Hide screen time history" else "Review screen time and privacy")
    }
    Text("To share app usage, unlocks and app switches, enable Share phone app usage under Settings → Direct shared-folder upload. Each PC receives it through its shared-folder usage category.")
    Disclosure(expanded) {
        Text("App timezone: ${zone.id} (change in Settings)")
        Text("Saved totals keep their original reporting timezone. New collection uses the selected timezone.")
        Text(
            day.format(DateTimeFormatter.ofPattern("EEE, MMM d, yyyy")),
            style = MaterialTheme.typography.titleMedium,
        )
        Text(
            "${usageDuration(rows.sumOf { it.durationMillis })} total",
            style = MaterialTheme.typography.headlineMedium,
        )
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(
                enabled = day > RecentDays.oldest(today),
                onClick = { selected = day.minusDays(1) },
            ) {
                Text("Previous day")
            }
            OutlinedButton(
                enabled = day < today,
                onClick = { selected = day.plusDays(1).takeIf { it != today } },
            ) {
                Text("Next day")
            }
        }
        TextButton(onClick = { selected = null }) { Text("Today") }
        if (rows.isEmpty())
            Text("No app usage saved for this day. Missing history is not reconstructed.")
        rows.forEach { row ->
            val label =
                remember(row.app) {
                    try {
                        @Suppress("DEPRECATION")
                        val info = context.packageManager.getApplicationInfo(row.app, 0)
                        context.packageManager.getApplicationLabel(info).toString().take(100)
                    } catch (_: Exception) {
                        row.app
                    }
                }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                PhoneAppIcon(context, row.app, label)
                Column(Modifier.weight(1f)) {
                    Text(label)
                    if (label != row.app) Text(row.app, style = MaterialTheme.typography.bodySmall)
                    Text("${row.day} • ${row.timezone}", style = MaterialTheme.typography.bodySmall)
                }
                Text(usageDuration(row.durationMillis))
            }
        }
        UsageEventReview(context, day, zone)
        ScreenTimeTimeline(context, day, zone, rows)
        state
            ?.takeIf { it.savedAt > 0 }
            ?.let {
                Text(
                    "Last saved: ${Instant.ofEpochMilli(it.savedAt).atZone(zone).format(DateTimeFormatter.ofPattern("MMM d, h:mm a"))} • ${zone.id}"
                )
            }
        if (state?.gap == true)
            Text("Some usage was unavailable after a long recording gap. Totals may be incomplete.")
        Button(
            enabled = available && granted && state?.enabled == true,
            onClick = {
                action {
                    history.collect()
                    message("Phone screen time refreshed.")
                }
            },
        ) {
            Text("Refresh screen time")
        }
        Text(
            "Only the most recently resumed app counts. Screen-off and lock periods stop counting. Split-screen, picture-in-picture and missing Android events can differ from Digital Wellbeing. An app switch is landing in a different app; Home, system screens and reopening the same app do not count. Updates run about every 15 minutes in the background and every 30 seconds while open; Android may delay them."
        )
        Text(
            "Shows the last ${RecentDays.COUNT} days. Keeps 30 days of app sessions, unlock times, app-switch times and daily app totals with their saved reporting timezones. New usage is grouped in ${zone.id}. No screen contents, typed text, website URLs or notification text are read. Sending is separately opt-in; delivered PC copies follow Windows deletion controls. Pause skips usage until you enable again. To revoke permission, use Android Settings → Usage access."
        )
        OutlinedButton(enabled = available, onClick = { confirmDelete = true }) {
            Text("Delete phone screen time history")
        }
    }
    if (confirmDelete)
        AlertDialog(
            onDismissRequest = { confirmDelete = false },
            title = { Text("Delete phone screen time?") },
            text = {
                Text(
                    "This pauses screen time and deletes recorder sessions, totals, unlocks and app switches. Private replication copies and delivered PC copies remain. Android's own usage history is unchanged. Enabling again starts fresh."
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        confirmDelete = false
                        action {
                            history.clear()
                            message("Recorder screen time cleared and paused. Replication copies can remain.")
                        }
                    }
                ) {
                    Text("Delete screen time")
                }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Cancel") } },
        )
}

internal fun usageDuration(millis: Long): String {
    val minutes = millis / 60_000
    return when {
        millis == 0L -> "0 min"
        minutes == 0L -> "<1 min"
        minutes < 60 -> "$minutes min"
        else -> "${minutes / 60} hr ${minutes % 60} min"
    }
}
