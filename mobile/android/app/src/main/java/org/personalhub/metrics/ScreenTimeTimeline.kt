package org.personalhub.metrics

import android.content.Context
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter

@Composable
fun ScreenTimeTimeline(context: Context, day: LocalDate, zone: ZoneId, usage: List<AppUsage>) {
    // Home sits between almost every pair of apps, so listing it buries the real ones.
    val hidden = remember { PassedOverScreens.find(context) }
    val totalMillis = usage.filter { it.app !in hidden }.sumOf { it.durationMillis }
    val dao = remember { ScreenTimeDatabase.get(context).usage() }
    var limit by remember(day) { mutableStateOf(50) }
    val start = day.atStartOfDay(zone).toInstant().toEpochMilli()
    val end = day.plusDays(1).atStartOfDay(zone).toInstant().toEpochMilli()
    val rows by remember(start, end, limit) { dao.timelineWindow(start, end, limit + 1, hidden) }
        .collectAsState(initial = emptyList())
    val shown = rows.take(limit).map { it.copy(start = maxOf(it.start, start), end = minOf(it.end, end)) }
    val colors = listOf(MaterialTheme.colorScheme.primary, MaterialTheme.colorScheme.secondary,
        MaterialTheme.colorScheme.tertiary)
    fun appColor(app: String) = colors[Math.floorMod(app.hashCode(), colors.size)]
    val track = MaterialTheme.colorScheme.surfaceVariant
    // The day draws in once; sessions that arrive later appear without repeating it.
    val drawn = rememberReveal(day to shown.isNotEmpty())
    val formatter = remember { DateTimeFormatter.ofPattern("HH:mm:ss XXX") }
    Text("App timeline", style = MaterialTheme.typography.titleMedium)
    Text("00:00 – 24:00 • ${zone.id}. Blank areas have no recorded interval. Home and system screens are not listed; their time stays in the daily total.")
    Canvas(Modifier.fillMaxWidth().height(40.dp).semantics {
        contentDescription = "App timeline for $day. Exact recorded sessions are listed below."
    }) {
        drawRect(track)
        clipRect(right = size.width * drawn.value) { shown.forEach { row ->
            val left = ((row.start - start).toDouble() / (end - start)).coerceIn(0.0, 1.0)
            val right = ((row.end - start).toDouble() / (end - start)).coerceIn(0.0, 1.0)
            if (right > left) drawRect(appColor(row.app), Offset((left * size.width).toFloat(), 0f),
                Size(((right - left) * size.width).toFloat().coerceAtLeast(1f), size.height))
        } }
    }
    if (shown.isEmpty()) Text("No exact sessions saved for this day. Older daily totals have no timestamps.")
    shown.forEach { row ->
        val label = remember(row.app) {
            try {
                @Suppress("DEPRECATION")
                val info = context.packageManager.getApplicationInfo(row.app, 0)
                context.packageManager.getApplicationLabel(info).toString().take(100)
            } catch (_: Exception) { row.app }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            PhoneAppIcon(context, row.app, label)
            Text(label, color = appColor(row.app), style = MaterialTheme.typography.titleSmall)
        }
        Text("${Instant.ofEpochMilli(row.start).atZone(zone).format(formatter)} – ${Instant.ofEpochMilli(row.end).atZone(zone).format(formatter)} • ${(row.end - row.start) / 1000} sec")
        if (label != row.app) Text(row.app, style = MaterialTheme.typography.bodySmall)
    }
    if (rows.size > limit) {
        Text("Partial timeline: first $limit sessions shown.")
        if (limit < 1500) TextButton(onClick = { limit = (limit + 100).coerceAtMost(1500) }) {
            Text("Load more sessions")
        }
    } else if (totalMillis > shown.sumOf { it.end - it.start }) {
        Text("Some daily usage has no exact timestamps. Daily totals remain complete; missing sessions are not reconstructed.")
    }
}
