package org.personalhub.metrics

import android.content.Context
import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlinx.coroutines.delay

@Composable
fun PlaybackControls(context: Context, available: Boolean, action: (suspend () -> Unit) -> Unit, message: (String) -> Unit) {
    var enabled by remember { mutableStateOf(PlaybackHistory.enabled(context)) }
    var granted by remember { mutableStateOf(PlaybackHistory.granted(context)) }
    var status by remember { mutableStateOf(PlaybackListener.state) }
    val zone = rememberAppTimezone(context)
    var day by remember(zone) { mutableStateOf(LocalDate.now(zone)) }
    var offset by remember(day) { mutableIntStateOf(0) }
    var deleting by remember { mutableStateOf(false) }
    var exclusions by remember { mutableStateOf(PlaybackHistory.prefs(context).getString("playback_excluded", "") ?: "") }
    val lower = day.atStartOfDay(zone).toInstant().toEpochMilli()
    val upper = day.plusDays(1).atStartOfDay(zone).toInstant().toEpochMilli()
    val dao = remember { PlaybackDatabase.get(context).playback() }
    val rows by remember(lower,upper,offset) { dao.day(lower,upper,offset) }.collectAsState(initial=emptyList())
    val total by remember(lower,upper) { dao.total(lower,upper) }.collectAsState(initial=null)
    LaunchedEffect(Unit) {
        while (true) {
            granted = PlaybackHistory.granted(context)
            enabled = PlaybackHistory.enabled(context)
            status = PlaybackListener.state
            delay(2_000)
        }
    }
    HorizontalDivider()
    Text("Listening history", style=MaterialTheme.typography.titleLarge)
    Text("Plays enter history after one minute of continuous observed playback, including that first minute. Quick skips are discarded.")
    Text("Observe titles, artists and playing intervals from supported apps, including background playback. No audio or notification contents are recorded. Videos and podcasts may also appear; playback does not prove audible listening.")
    Text(if (!granted) "Notification access required; collection is off" else status)
    if (!granted) {
        OutlinedButton(enabled=available, onClick={
            try { context.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) }
            catch (_: Exception) { message("Open Android Settings → Notification access → Personal Hub Companion.") }
        }) { Text("Allow media-session access") }
        Text("Android calls this notification access and grants broad access. Personal Hub uses it only to query media sessions. Allow access yourself, return here, then enable recording separately.")
    }
    Column(verticalArrangement=Arrangement.spacedBy(8.dp)) {
        Button(enabled=available && granted && !enabled, onClick={ action { PlaybackHistory.setEnabled(context,true); enabled=true; message("Playback recording enabled from now. No past history is imported.") } }) { Text("Enable playback recording") }
        OutlinedButton(enabled=available && enabled, onClick={ action { PlaybackHistory.setEnabled(context,false); enabled=false } }) { Text("Pause") }
    }
    OutlinedTextField(value=exclusions, onValueChange={exclusions=it.take(4096)}, label={Text("Excluded app package IDs, separated by commas")}, modifier=Modifier.fillMaxWidth())
    TextButton(enabled=available,onClick={ action {
        val values = exclusions.split(',').map { it.trim() }.filter { it.isNotEmpty() }
        check(values.size<=100 && values.all { it.matches(Regex("[A-Za-z0-9_.]{1,255}")) }) { "Use package IDs" }
        check(PlaybackHistory.prefs(context).edit().putString("playback_excluded",values.joinToString(",")).putString("playback_generation",java.util.UUID.randomUUID().toString()).commit())
        message("Playback exclusions saved.")
    } }) { Text("Save playback exclusions") }
    Text("${day.format(DateTimeFormatter.ISO_DATE)} • ${usageDuration(total ?: 0)} observed playing • $zone")
    Row(horizontalArrangement=Arrangement.spacedBy(8.dp)) {
        TextButton(enabled=day>RecentDays.oldest(LocalDate.now(zone)),onClick={day=day.minusDays(1)}) {Text("Previous day")}
        TextButton(onClick={day=LocalDate.now(zone)}) {Text("Today")}
        TextButton(enabled=day<LocalDate.now(zone),onClick={day=day.plusDays(1)}) {Text("Next day")}
    }
    if (rows.isEmpty()) Text("No observed playback in this period.")
    rows.forEach { row ->
        Text("${row.title}\n${row.artist.ifEmpty { "Artist not supplied" }} • ${row.app}${if (row.album.isNotEmpty()) "\n${row.album}" else ""}\n${Instant.ofEpochMilli(row.start).atZone(zone).toLocalTime()} • ${usageDuration(minOf(row.end,upper)-maxOf(row.start,lower))}")
    }
    Row {
        TextButton(enabled=offset>0,onClick={offset=maxOf(0,offset-100)}) {Text("Previous 100")}
        TextButton(enabled=rows.size==100,onClick={offset+=100}) {Text("Next 100")}
    }
    Text("Shows the last ${RecentDays.COUNT} days. Phone history keeps 30 days, up to 20,000 intervals. Sharing is separate: Settings → Direct shared-folder upload → Share listening history. Other devices keep their own copies.")
    OutlinedButton(enabled=available,onClick={deleting=true}) {Text("Delete phone listening history…")}
    if (deleting) AlertDialog(onDismissRequest={deleting=false}, title={Text("Delete listening history?")}, text={Text("Pause collection, turn off sharing and clear recorder playback history? Private replication copies, old-folder quarantine and previously delivered PC copies remain.")}, confirmButton={TextButton(onClick={deleting=false;action{PlaybackHistory.clear(context);enabled=false;message("Playback recorder cleared; recording and sharing are off. Replication copies can remain.")}}){Text("Delete")}}, dismissButton={TextButton(onClick={deleting=false}){Text("Cancel")}})
}
