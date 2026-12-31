package org.personalhub.metrics

import android.content.Context
import android.content.SharedPreferences
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.unit.dp
import java.time.ZoneId
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** One persistent reporting timezone for all companion sources. */
object AppTimezone {
    internal val mutex = Mutex()

    fun zone(context: Context): ZoneId = ZoneId.of(
        context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
            .getString("timezone", ZoneId.systemDefault().id)
    )

    suspend fun change(context: Context, timezone: String, now: Long = System.currentTimeMillis()): Boolean {
        val next = ZoneId.of(timezone).id
        return mutex.withLock {
            val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
            val changed = zone(context).id != next
            val usageChanged = ScreenTimeHistory(context).changeTimezone(next, now)
            if (changed) {
                val day = java.time.Instant.ofEpochMilli(now).atZone(ZoneId.of(next)).toLocalDate()
                val identity = Wire.steps(day, ZoneId.of(next), 0).getString("record_id")
                val baseline = QueueDatabase.get(context).readings().get(identity)?.payload
                check(prefs.edit().putString("timezone", next)
                    .putLong("timezone_changed_at", now).putString("timezone_health_baseline", baseline)
                    .remove("reconciled").commit())
                // Keep counter continuity, but never span a timezone switch in replay,
                // including switching away and back before the next sensor callback.
                val phone = QueueDatabase.phone(context).readings()
                phone.checkpoint()?.let {
                    phone.checkpoint(it.copy(observedAt = null, timezone = null))
                }
            }
            changed || usageChanged
        }
    }
}

@Composable
fun rememberAppTimezone(context: Context): ZoneId {
    var zone by remember { mutableStateOf(AppTimezone.zone(context)) }
    DisposableEffect(context) {
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        val listener = SharedPreferences.OnSharedPreferenceChangeListener { _, key ->
            if (key == "timezone") zone = AppTimezone.zone(context)
        }
        prefs.registerOnSharedPreferenceChangeListener(listener)
        onDispose { prefs.unregisterOnSharedPreferenceChangeListener(listener) }
    }
    return zone
}

@Composable
fun AppTimezoneControls(context: Context, available: Boolean,
    action: (suspend () -> Unit) -> Unit, message: (String) -> Unit) {
    val zone = rememberAppTimezone(context)
    var showTimezoneDialog by remember { mutableStateOf(false) }
    var timezoneInput by remember { mutableStateOf(zone.id) }
    var timezoneError by remember { mutableStateOf<String?>(null) }
    Text("App timezone", style = MaterialTheme.typography.titleLarge)
    Text("Reporting timezone: ${zone.id}")
    Text("Used throughout the companion app. Saved history keeps its recorded dates and timezones.")
    OutlinedButton(enabled = available, onClick = {
        timezoneInput = ZoneId.systemDefault().id
        timezoneError = null
        showTimezoneDialog = true
    }) { Text("Change reporting timezone") }
    if (showTimezoneDialog)
        AlertDialog(
            onDismissRequest = { showTimezoneDialog = false },
            title = { Text("Change reporting timezone") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        "Applies to steps, screen time, location and listening history review throughout this app. Saved records keep their original dates and timezones."
                    )
                    OutlinedTextField(
                        value = timezoneInput,
                        onValueChange = {
                            timezoneInput = it
                            timezoneError = null
                        },
                        label = { Text("IANA timezone ID") },
                        singleLine = true,
                        isError = timezoneError != null,
                        supportingText = timezoneError?.let { error -> { Text(error) } },
                    )
                    OutlinedButton(
                        onClick = {
                            timezoneInput = ZoneId.systemDefault().id
                            timezoneError = null
                        },
                    ) {
                        Text("Use this phone's timezone")
                    }
                }
            },
            confirmButton = {
                TextButton(
                    enabled = available,
                    onClick = {
                        val nextZone =
                            runCatching { ZoneId.of(timezoneInput.trim()).id }.getOrNull()
                        if (nextZone == null) {
                            timezoneError = "Enter a valid timezone ID, such as America/Chicago."
                        } else {
                            showTimezoneDialog = false
                            action {
                                val changed = AppTimezone.change(context, nextZone)
                                message(
                                    if (changed)
                                        "App timezone changed to $nextZone. Saved history was preserved."
                                    else "Reporting timezone is already $nextZone."
                                )
                            }
                        }
                    },
                ) {
                    Text("Apply timezone")
                }
            },
            dismissButton = {
                TextButton(onClick = { showTimezoneDialog = false }) { Text("Cancel") }
            },
        )
}
