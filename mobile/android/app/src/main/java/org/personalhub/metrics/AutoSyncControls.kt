package org.personalhub.metrics

import android.content.Context
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

@Composable
fun AutoSyncControls(context: Context, available: Boolean, cloud: Boolean = false) {
    val prefs = remember { context.getSharedPreferences("metrics", Context.MODE_PRIVATE) }
    var enabled by remember { mutableStateOf(prefs.getBoolean("auto_sync", true)) }
    var interval by remember {
        mutableIntStateOf(SyncInterval.minutes(prefs.getInt("sync_interval_minutes", 15)))
    }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(if (cloud) "Auto sync through encrypted relay" else "Auto sync on local network", Modifier.weight(1f))
            Switch(
                checked = enabled,
                enabled = available,
                modifier = Modifier.semantics { contentDescription = if (cloud) "Auto sync through encrypted relay" else "Auto sync on local network" },
                onCheckedChange = {
                    enabled = it
                    prefs.edit().putBoolean("auto_sync", it).remove("last_auto_attempt").apply()
                    AutoSync.schedule(context)
                },
            )
        }
        Text("Sync interval")
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            SyncInterval.choices.forEach { minutes ->
                FilterChip(
                    selected = interval == minutes,
                    enabled = available && enabled,
                    label = { Text("$minutes min") },
                    onClick = {
                        interval = minutes
                        prefs
                            .edit()
                            .putInt("sync_interval_minutes", minutes)
                            .remove("last_auto_attempt")
                            .apply()
                        AutoSync.schedule(context)
                    },
                )
            }
        }
        Text(
            if (cloud) "Uploads encrypted batches to your relay over internet Wi-Fi, or cellular/VPN when separately allowed. The PC downloads them when Hub is running. Readings remain queued until the PC confirms import. Android may delay background sync to save battery."
            else "Uses the saved pairing in Paired local network mode over Wi-Fi or Ethernet. Keep the PC receiver running on the same network. Readings wait safely when it is unreachable. Android may delay background sync to save battery; force stopping the app pauses it until reopened."
        )
        Text(
            "Pairing survives app and phone restarts. Travel uploads still need their separate permission. Manual Sync remains available when auto sync is off."
        )
    }
}
