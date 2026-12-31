package org.personalhub.metrics

import android.content.Context
import android.content.Intent
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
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
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Index
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.room.withTransaction
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.UUID
import kotlinx.coroutines.flow.Flow
import org.json.JSONArray
import org.json.JSONObject

data class AppSwitch(val at: Long, val app: String)

data class UsageEventCursor(val usage: UsageCursor, val last: String? = null)

data class UsageEventResult(
    val cursor: UsageEventCursor,
    val unlocks: List<Long>,
    val switches: List<AppSwitch>,
)

/**
 * An unlock is a locked phone becoming unlocked. A switch is landing in a different app than the
 * previous one: Home and system screens are passed over, and locking does not forget the last app.
 */
object UsageEventMath {
    fun scan(
        initial: UsageEventCursor,
        events: List<UsageSignal>,
        end: Long,
        ignored: Set<String> = emptySet(),
    ): UsageEventResult {
        require(end >= initial.usage.at)
        var cursor = initial.usage
        var last = initial.last
        val unlocks = mutableListOf<Long>()
        val switches = mutableListOf<AppSwitch>()
        for (event in events.sortedBy { it.at }) {
            if (event.at < cursor.at || event.at >= end) continue
            if (event.kind == UsageKind.UNLOCK && !cursor.unlocked) unlocks.add(event.at)
            cursor = ScreenTimeMath.step(cursor, event).copy(at = event.at)
            val app = cursor.app
            if (app == null || !cursor.interactive || !cursor.unlocked || app in ignored) continue
            // The first app after a gap is only a starting point, not a switch.
            if (last != null && app != last) switches.add(AppSwitch(event.at, app))
            last = app
        }
        return UsageEventResult(UsageEventCursor(cursor.copy(at = end), last), unlocks, switches)
    }
}

/** One compact shared record per UTC hour; each event keeps its own millisecond. */
object UsageEventWire {
    const val HOUR = 3_600_000L
    const val MAX_HOURLY_EVENTS = 600

    fun recordId(source: String, generation: String, hour: Long): String =
        UUID.nameUUIDFromBytes("usage-events:$source:$generation:$hour".toByteArray()).toString()

    /** Append to an hour. Its count only grows, so it also orders versions of the record. */
    fun merge(
        previous: JSONObject?,
        source: String,
        generation: String,
        hour: Long,
        unlocks: List<Long>,
        switches: List<AppSwitch>,
    ): JSONObject {
        val oldUnlocks = previous?.getJSONArray("unlocks").let { saved ->
            (0 until (saved?.length() ?: 0)).map { requireNotNull(saved).getLong(it) }
        }
        val oldSwitches = previous?.let(::switches).orEmpty()
        val allUnlocks =
            (oldUnlocks + unlocks.take(MAX_HOURLY_EVENTS - oldUnlocks.size)).sorted()
        val allSwitches =
            (oldSwitches + switches.take(MAX_HOURLY_EVENTS - oldSwitches.size)).sortedBy { it.at }
        require(allUnlocks.all { it in 0 until HOUR } && allSwitches.all { it.at in 0 until HOUR })
        return JSONObject()
            .put("record_id", recordId(source, generation, hour))
            .put("device_id", source)
            .put("platform", "android")
            .put("hour", Instant.ofEpochMilli(hour).toString())
            .put("unlocks", JSONArray(allUnlocks))
            .put(
                "switches",
                JSONArray(allSwitches.map { JSONObject().put("at", it.at).put("app", it.app) }),
            )
            .put("revision", allUnlocks.size + allSwitches.size)
    }

    fun switches(data: JSONObject): List<AppSwitch> {
        val saved = data.getJSONArray("switches")
        return (0 until saved.length()).map {
            val item = saved.getJSONObject(it)
            AppSwitch(item.getLong("at"), item.getString("app"))
        }
    }

    fun unlocks(data: JSONObject): List<Long> {
        val saved = data.getJSONArray("unlocks")
        return (0 until saved.length()).map { saved.getLong(it) }
    }

    fun lastEvent(data: JSONObject): Instant {
        val last = maxOf(unlocks(data).lastOrNull() ?: 0, switches(data).lastOrNull()?.at ?: 0)
        return Instant.parse(data.getString("hour")).plusMillis(last)
    }

    fun record(data: JSONObject, updatedAt: Instant = lastEvent(data)): JSONObject =
        PhoneFolderSnapshot.historyRecord(
            "usage_events",
            PhoneFolderSnapshot.identity("usage_events", data.getString("record_id")),
            updatedAt.toString(),
            data.getString("device_id"),
            null,
            data,
        )
}

@Entity(tableName = "usage_event_hours", indices = [Index("hour")])
data class UsageEventHour(@PrimaryKey val id: String, val hour: Long, val payload: String)

@Entity(tableName = "usage_event_state")
data class UsageEventState(
    @PrimaryKey val id: Int = 1,
    val cursorAt: Long,
    val app: String? = null,
    val activity: String? = null,
    val interactive: Boolean = true,
    val unlocked: Boolean = true,
    val last: String? = null,
)

@Dao
abstract class UsageEventDao {
    @Query("SELECT * FROM usage_event_hours WHERE hour > :start - 3600000 AND hour < :end ORDER BY hour")
    abstract fun window(start: Long, end: Long): Flow<List<UsageEventHour>>

    @Query("SELECT * FROM usage_event_hours ORDER BY hour, id LIMIT 500 OFFSET :offset")
    abstract suspend fun page(offset: Int): List<UsageEventHour>

    @Query("SELECT * FROM usage_event_hours WHERE id = :id")
    abstract suspend fun hour(id: String): UsageEventHour?

    @Insert(onConflict = OnConflictStrategy.IGNORE)
    abstract suspend fun insert(value: UsageEventHour): Long

    @Query("UPDATE usage_event_hours SET payload = :payload WHERE id = :id")
    abstract suspend fun update(id: String, payload: String)

    @Query("DELETE FROM usage_event_hours WHERE hour < :oldest") abstract suspend fun prune(oldest: Long)

    @Query("DELETE FROM usage_event_hours") abstract suspend fun clear()

    @Query("SELECT * FROM usage_event_state WHERE id = 1") abstract suspend fun state(): UsageEventState?

    @Insert(onConflict = OnConflictStrategy.REPLACE) abstract suspend fun state(value: UsageEventState)

    @Query("DELETE FROM usage_event_state") abstract suspend fun clearState()
}

@Database(
    entities = [UsageEventHour::class, UsageEventState::class],
    version = 1,
    exportSchema = false,
)
abstract class UsageEventDatabase : RoomDatabase() {
    abstract fun events(): UsageEventDao

    companion object {
        @Volatile private var instance: UsageEventDatabase? = null

        fun get(context: Context): UsageEventDatabase =
            instance
                ?: synchronized(this) {
                    instance
                        ?: Room.databaseBuilder(
                                context.applicationContext,
                                UsageEventDatabase::class.java,
                                "personal-hub-usage-events.db",
                            )
                            .addCallback(SyncV2NativeCapture.callback("events"))
                            .build()
                            .also { instance = it }
                }
    }
}

/** Saves events from the same Android signals as screen time, under screen time's lock. */
internal class UsageEventHistory(
    private val context: Context,
    private val database: UsageEventDatabase,
) {
    private val dao = database.events()

    suspend fun enable(now: Long) =
        dao.state(
            UsageEventState(
                cursorAt = now,
                app = context.packageName,
                activity = MainActivity::class.java.name,
                last = context.packageName,
            )
        )

    suspend fun prune(oldest: Long) = dao.prune(oldest)

    suspend fun clear() = database.withTransaction {
        dao.clear()
        dao.clearState()
    }

    /**
     * The cursor commits with the events, so a retry after screen time fails to save never counts
     * an event twice. [usage] is where recording stood when it began before this feature existed.
     */
    suspend fun collect(
        signals: List<UsageSignal>,
        usage: UsageCursor,
        start: Long,
        end: Long,
        oldest: Long,
        ignored: Set<String>,
    ) {
        val saved = dao.state()
        val initial =
            when {
                saved == null -> UsageEventCursor(usage, usage.app?.takeIf { it !in ignored })
                saved.cursorAt < start -> UsageEventCursor(UsageCursor(start))
                else ->
                    UsageEventCursor(
                        UsageCursor(
                            saved.cursorAt,
                            saved.app,
                            saved.activity,
                            saved.interactive,
                            saved.unlocked,
                        ),
                        saved.last,
                    )
            }
        if (end <= initial.usage.at) return
        val result = UsageEventMath.scan(initial, signals, end, ignored)
        val source = StepProfile.phoneSource(context)
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        val generation =
            prefs.getString("screen_time_generation", null)
                ?: UUID.randomUUID().toString().also {
                    check(prefs.edit().putString("screen_time_generation", it).commit())
                }
        fun hour(at: Long) = Math.floorDiv(at, UsageEventWire.HOUR) * UsageEventWire.HOUR
        val unlocks = result.unlocks.filter { it >= oldest }.groupBy(::hour)
        val switches = result.switches.filter { it.at >= oldest }.groupBy { hour(it.at) }
        database.withTransaction {
            for (hour in (unlocks.keys + switches.keys).sorted()) {
                val id = UsageEventWire.recordId(source, generation, hour)
                val previous = dao.hour(id)?.payload
                val payload =
                    UsageEventWire.merge(
                            previous?.let(::JSONObject),
                            source,
                            generation,
                            hour,
                            unlocks[hour].orEmpty().map { it - hour },
                            switches[hour].orEmpty().map { it.copy(at = it.at - hour) },
                        )
                        .toString()
                if (previous == null) dao.insert(UsageEventHour(id, hour, payload))
                else if (previous != payload) dao.update(id, payload)
            }
            val cursor = result.cursor.usage
            dao.state(
                UsageEventState(
                    cursorAt = cursor.at,
                    app = cursor.app,
                    activity = cursor.activity,
                    interactive = cursor.interactive,
                    unlocked = cursor.unlocked,
                    last = result.cursor.last,
                )
            )
        }
    }
}

/** Home and system screens the user passes through rather than chooses. */
internal object PassedOverScreens {
    private val system =
        setOf(
            "android",
            "com.android.systemui",
            "com.android.intentresolver",
            "com.android.permissioncontroller",
            "com.google.android.permissioncontroller",
        )

    @Suppress("DEPRECATION")
    fun find(context: Context): Set<String> {
        val home = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME)
        // Settings declares an emergency Home activity but is otherwise an ordinary app.
        return system +
            context.packageManager
                .queryIntentActivities(home, 0)
                .mapNotNull { it.activityInfo?.packageName }
                .filter { it != "com.android.settings" }
    }
}

@Composable
fun UsageEventReview(context: Context, day: LocalDate, zone: ZoneId) {
    val dao = remember { UsageEventDatabase.get(context).events() }
    val start = day.atStartOfDay(zone).toInstant().toEpochMilli()
    val end = day.plusDays(1).atStartOfDay(zone).toInstant().toEpochMilli()
    val rows by remember(start, end) { dao.window(start, end) }.collectAsState(initial = emptyList())
    var details by remember(day) { mutableStateOf(false) }
    var limit by remember(day) { mutableStateOf(50) }
    val unlocks = remember(rows, start, end) {
        rows.flatMap { row -> UsageEventWire.unlocks(JSONObject(row.payload)).map { row.hour + it } }
            .filter { it in start until end }
    }
    val switches = remember(rows, start, end) {
        rows.flatMap { row ->
            UsageEventWire.switches(JSONObject(row.payload)).map { it.copy(at = row.hour + it.at) }
        }.filter { it.at in start until end }
    }
    Text("Unlocks and app switches", style = MaterialTheme.typography.titleMedium)
    if (unlocks.isEmpty() && switches.isEmpty()) {
        Text("No unlocks or app switches saved for this day.")
        return
    }
    Text(
        "${count(unlocks.size, "unlock")} • ${count(switches.size, "app switch", "app switches")}",
        style = MaterialTheme.typography.titleLarge,
    )
    HourBars("Unlocks", unlocks, zone, day)
    HourBars("App switches", switches.map { it.at }, zone, day)
    TextButton(onClick = { details = !details }) {
        Text(if (details) "Hide unlock and switch details" else "Show unlock and switch details")
    }
    Disclosure(details) {
        if (switches.isNotEmpty()) Text("Apps you switched to", style = MaterialTheme.typography.titleSmall)
        switches.groupingBy { it.app }.eachCount().entries.sortedWith(
            compareByDescending<Map.Entry<String, Int>> { it.value }.thenBy { it.key }
        ).forEach { (app, count) ->
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(appLabel(context, app), Modifier.weight(1f))
                Text(count.toString())
            }
        }
        Text("Exact times, newest first", style = MaterialTheme.typography.titleSmall)
        val formatter = remember { DateTimeFormatter.ofPattern("HH:mm:ss") }
        val events = (unlocks.map { it to null } + switches.map { it.at to it.app })
            .sortedByDescending { it.first }
        events.take(limit).forEach { (at, app) ->
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(Instant.ofEpochMilli(at).atZone(zone).format(formatter))
                Text(if (app == null) "Unlocked" else "Switched to ${appLabel(context, app)}")
            }
        }
        if (events.size > limit)
            TextButton(onClick = { limit += 100 }) { Text("Show more unlocks and switches") }
    }
}

private fun count(value: Int, one: String, many: String = one + "s") =
    "$value ${if (value == 1) one else many}"

/** One measure over 24 local hours; the exact list below carries every value as text. */
@Composable
private fun HourBars(title: String, times: List<Long>, zone: ZoneId, day: LocalDate) {
    if (times.isEmpty()) return
    val hours = remember(times, zone) {
        IntArray(24).also { for (at in times) it[Instant.ofEpochMilli(at).atZone(zone).hour]++ }
    }
    val peak = hours.max()
    val busiest = hours.indexOfFirst { it == peak }
    val grown = rememberReveal(day)
    val color = MaterialTheme.colorScheme.primary
    val rule = MaterialTheme.colorScheme.outlineVariant
    Text(
        "$title by hour • most at %02d:00 ($peak)".format(busiest),
        style = MaterialTheme.typography.bodyMedium,
    )
    val summary = hours.withIndex().filter { it.value > 0 }
        .joinToString { "%02d:00 ${it.value}".format(it.index) }
    Canvas(Modifier.fillMaxWidth().height(56.dp).semantics { contentDescription = "$title by hour: $summary" }) {
        val column = size.width / 24
        val gap = 2.dp.toPx()
        val radius = 4.dp.toPx().coerceAtMost((column - gap) / 2)
        hours.forEachIndexed { hour, value ->
            if (value == 0) return@forEachIndexed
            val height = (size.height * value / peak).coerceAtLeast(3.dp.toPx()) * grown.value
            val left = hour * column + gap / 2
            val top = size.height - height
            // Rounded data end, square baseline.
            drawRoundRect(color, Offset(left, top), Size(column - gap, height), CornerRadius(radius))
            val square = height.coerceAtMost(radius)
            drawRect(color, Offset(left, size.height - square), Size(column - gap, square))
        }
        drawLine(rule, Offset(0f, size.height), Offset(size.width, size.height), 1.dp.toPx())
    }
    Row(Modifier.fillMaxWidth()) {
        for (hour in listOf("00", "06", "12", "18"))
            Text("$hour:00", Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
    }
}

@Composable
private fun appLabel(context: Context, app: String) =
    remember(app) {
        try {
            @Suppress("DEPRECATION")
            val info = context.packageManager.getApplicationInfo(app, 0)
            context.packageManager.getApplicationLabel(info).toString().take(100)
        } catch (_: Exception) {
            app
        }
    }
