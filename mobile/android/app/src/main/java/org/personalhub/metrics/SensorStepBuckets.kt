package org.personalhub.metrics

import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import org.json.JSONObject

/** Observed counter differences, never interpolated individual step times. */
object SensorStepBuckets {
    const val LIMIT = 1500

    fun read(payload: JSONObject?): List<StepTimeBucket> {
        val rows = payload?.optJSONArray("step_buckets") ?: return emptyList()
        return (0 until rows.length()).map { index ->
            val row = rows.getJSONObject(index)
            StepTimeBucket(Instant.parse(row.getString("start")),
                Instant.parse(row.getString("end")), row.getLong("count"))
        }
    }

    fun append(
        buckets: List<StepTimeBucket>,
        previous: CounterCheckpoint?,
        sample: CounterCheckpoint,
        at: Instant?,
        day: LocalDate,
        zone: ZoneId,
        count: Long,
    ): List<StepTimeBucket> {
        if (count <= 0 || previous?.observedAt == null || at == null ||
            previous.timezone != zone.id) return buckets
        val start = Instant.parse(previous.observedAt)
        // Reboots, resets and explicit resumes establish baselines before this call.
        // A legacy checkpoint or a midnight/timezone/clock crossing has no safe timing.
        if (start >= at || start.atZone(zone).toLocalDate() != day ||
            at.atZone(zone).toLocalDate() != day) return buckets
        val elapsed = sample.elapsedNanos - previous.elapsedNanos
        if (elapsed <= 0 ||
            Duration.between(start, at).minusNanos(elapsed).abs() > Duration.ofSeconds(2) ||
            Duration.between(start, at) > Duration.ofDays(1)) return buckets
        val last = buckets.lastOrNull()
        if (last != null && start < last.end) return buckets
        // Coalesce adjacent observations ending in the same UTC minute. Keep actual
        // endpoints, including long batches; never distribute counts over empty minutes.
        if (last != null && last.end == start &&
            last.end.epochSecond / 60 == at.epochSecond / 60) {
            return buckets.dropLast(1) + last.copy(end = at, count = last.count + count)
        }
        // Preserve all existing timing and the day total if unusually fragmented
        // sessions exhaust the wire budget (a 25-hour day has 1,500 minute slots).
        if (buckets.size >= LIMIT) return buckets
        return buckets + StepTimeBucket(start, at, count)
    }
}
