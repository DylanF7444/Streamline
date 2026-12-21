package org.personalhub.metrics

import java.time.Instant
import java.time.ZoneId

enum class UsageKind {
    RESUME,
    PAUSE,
    SCREEN_OFF,
    SCREEN_ON,
    LOCK,
    UNLOCK,
    SHUTDOWN,
}

data class UsageSignal(
    val at: Long,
    val kind: UsageKind,
    val app: String? = null,
    val activity: String? = null,
)

data class UsageCursor(
    val at: Long,
    val app: String? = null,
    val activity: String? = null,
    val interactive: Boolean = true,
    val unlocked: Boolean = true,
)

data class UsageTotal(val day: String, val app: String)

data class UsageSpan(val day: String, val app: String, val start: Long, val end: Long)

data class UsageResult(
    val cursor: UsageCursor,
    val totals: Map<UsageTotal, Long>,
    val intervals: List<UsageSpan> = emptyList(),
)

/** Only the most recently resumed activity counts; overlapping apps never double count. */
object ScreenTimeMath {
    fun accumulate(
        initial: UsageCursor,
        events: List<UsageSignal>,
        end: Long,
        zone: ZoneId,
    ): UsageResult {
        require(end >= initial.at)
        var cursor = initial
        val totals = mutableMapOf<UsageTotal, Long>()
        val intervals = mutableListOf<UsageSpan>()
        fun advance(until: Long) {
            val app = cursor.app
            if (app != null && cursor.interactive && cursor.unlocked) {
                var start = cursor.at
                while (start < until) {
                    val day = Instant.ofEpochMilli(start).atZone(zone).toLocalDate()
                    val stop =
                        minOf(until, day.plusDays(1).atStartOfDay(zone).toInstant().toEpochMilli())
                    val key = UsageTotal(day.toString(), app)
                    totals[key] = (totals[key] ?: 0) + stop - start
                    val previous = intervals.lastOrNull()
                    if (previous?.app == app && previous.day == key.day && previous.end == start)
                        intervals[intervals.lastIndex] = previous.copy(end = stop)
                    else intervals.add(UsageSpan(key.day, app, start, stop))
                    start = stop
                }
            }
            cursor = cursor.copy(at = until)
        }
        for (event in events.sortedBy { it.at }) {
            if (event.at < cursor.at || event.at >= end) continue
            advance(event.at)
            cursor =
                when (event.kind) {
                    UsageKind.RESUME -> cursor.copy(app = event.app, activity = event.activity)
                    UsageKind.PAUSE ->
                        if (
                            cursor.app == event.app &&
                                (cursor.activity == event.activity || event.activity == null)
                        )
                            cursor.copy(app = null, activity = null)
                        else cursor
                    UsageKind.SCREEN_OFF ->
                        cursor.copy(app = null, activity = null, interactive = false)
                    UsageKind.SCREEN_ON -> cursor.copy(interactive = true)
                    UsageKind.LOCK -> cursor.copy(app = null, activity = null, unlocked = false)
                    UsageKind.UNLOCK -> cursor.copy(unlocked = true)
                    UsageKind.SHUTDOWN ->
                        UsageCursor(event.at, interactive = false, unlocked = false)
                }
        }
        advance(end)
        return UsageResult(cursor, totals, intervals)
    }
}
