package org.personalhub.metrics

import android.content.Context
import android.text.format.Formatter
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONObject

internal fun travelAge(atMillis: Long, nowMillis: Long): String {
    val seconds = ((nowMillis - atMillis) / 1000).coerceAtLeast(0)
    return when {
        atMillis > nowMillis + 60_000 -> "phone clock changed; check the saved time"
        seconds < 60 -> "${seconds}s ago"
        seconds < 3600 -> "${seconds / 60} min ago"
        else -> "${seconds / 3600} hr ago"
    }
}

@Composable
internal fun TravelHealth(context: Context, dao: LocationDao, latest: LocationPoint?, dropped: Int) {
    val prefs = remember { context.getSharedPreferences("metrics", Context.MODE_PRIVATE) }
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    var count by remember { mutableStateOf<Int?>(null) }
    var disk by remember { mutableStateOf<Pair<Long, Long>?>(null) }
    var unreadable by remember { mutableStateOf(false) }
    var published by remember { mutableLongStateOf(0L) }
    var uploadStatus by remember { mutableStateOf<String?>(null) }
    var sharing by remember { mutableStateOf(false) }
    LaunchedEffect(dao) {
        while (true) {
            try {
                val snapshot = withContext(Dispatchers.IO) {
                    val db = context.getDatabasePath("personal-hub-locations.db")
                    val bytes = db.length() + java.io.File(db.path + "-wal").length() +
                        java.io.File(db.path + "-shm").length()
                    dao.count() to (bytes to context.filesDir.usableSpace)
                }
                count = snapshot.first
                disk = snapshot.second
                unreadable = false
            } catch (cancelled: kotlinx.coroutines.CancellationException) {
                throw cancelled
            } catch (_: Exception) { unreadable = true }
            delay(30_000)
        }
    }
    LaunchedEffect(prefs) {
        while (true) {
            now = System.currentTimeMillis()
            published = prefs.getLong("location_folder_last_success", 0L)
            uploadStatus = prefs.getString("folder_sync_last_status", null)
            sharing = prefs.getBoolean("folder_share_travel", false)
            delay(5000)
        }
    }
    Text("Recording health", style = MaterialTheme.typography.titleMedium)
    if (latest == null) Text("Last saved location: none yet")
    else {
        val time = Instant.ofEpochMilli(latest.capturedAt)
            .atZone(ZoneId.of(prefs.getString("timezone", "UTC")))
            .format(DateTimeFormatter.ofPattern("MMM d, h:mm:ss a"))
        Text("Last saved location: $time · ${travelAge(latest.capturedAt, now)}")
        val fix = remember(latest) { runCatching { JSONObject(latest.payload) }.getOrNull() }
        if (fix != null) {
            val provider = fix.optString("provider", "unknown").take(16)
            val accuracy = fix.optDouble("accuracy_m", Double.NaN)
            if (accuracy.isFinite() && accuracy >= 0)
                Text("Saved fix: $provider · accuracy ±${accuracy.toInt()} m")
        }
    }
    count?.let { used ->
        fun number(value: Int) = String.format(Locale.US, "%,d", value)
        Text("Phone storage: ${number(used)} / ${number(TravelStorage.MAX_POINTS)} samples · ${number((TravelStorage.MAX_POINTS - used).coerceAtLeast(0))} remaining")
        if (used >= TravelStorage.MAX_POINTS * 9 / 10)
            Text("Travel storage is nearly full. Export history before deleting phone copies.", color = MaterialTheme.colorScheme.error)
        if (sharing && used >= SYNC_RECORD_LIMIT - 1000)
            Text("Shared-folder uploads allow 50,000 records across all categories. Travel history is approaching or exceeds that separate limit; a failed upload leaves phone originals intact.", color = MaterialTheme.colorScheme.error)
    }
    disk?.let { (used, free) ->
        Text("Travel database: ${Formatter.formatShortFileSize(context, used)} · phone free space: ${Formatter.formatShortFileSize(context, free)}")
        if (free < TravelStorage.MIN_FREE_BYTES * 2)
            Text("Phone storage is low. Recording stops below 32 MiB free to preserve saved history.", color = MaterialTheme.colorScheme.error)
    }
    if (unreadable) Text("Storage health is unavailable; check phone storage.", color = MaterialTheme.colorScheme.error)
    if (dropped > 0) Text("Storage queue dropped $dropped samples this session.", color = MaterialTheme.colorScheme.error)
    Text("Retention: 90 days. Older phone observations expire even if not uploaded.")
    Text(if (published > 0) "Last successful travel upload: ${travelAge(published, now)}"
        else "Last successful travel upload: none recorded")
    Text("A folder upload confirms publication to the selected folder; PC import is separate.")
    uploadStatus?.let { Text(it.take(600)) }
}
