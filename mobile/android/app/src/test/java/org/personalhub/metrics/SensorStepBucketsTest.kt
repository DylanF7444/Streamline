package org.personalhub.metrics

import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class SensorStepBucketsTest {
    private val zone = ZoneId.of("UTC")
    private val day = LocalDate.of(2026, 12, 28)
    private val at = Instant.parse("2026-12-28T09:00:00Z")

    private fun sample(count: Long, seconds: Long, instant: Instant = at.plusSeconds(seconds),
        timezone: String = zone.id) = CounterCheckpoint(counter = count, boot = 1,
        elapsedNanos = seconds * 1_000_000_000, observedAt = instant.toString(), timezone = timezone)

    @Test
    fun sensorOutputMatchesTheDesktopReplayFixture() {
        val fixture = JSONObject(javaClass.classLoader!!.getResource("sensor-steps.fixture.json")!!.readText())
        var previous: CounterCheckpoint? = null
        var buckets = emptyList<StepTimeBucket>()
        var total = fixture.getLong("baseline_total")
        val samples = fixture.getJSONArray("samples")
        for (index in 0 until samples.length()) {
            val row = samples.getJSONObject(index)
            val instant = Instant.parse(row.getString("at"))
            val current = sample(row.getLong("counter"), row.getLong("elapsed_seconds"), instant)
            val delta = CounterMath.delta(previous, current)!!
            buckets = SensorStepBuckets.append(buckets, previous, current, instant, day, zone, delta)
            total += delta
            previous = current
        }
        val report = Wire.steps(day, zone, total, buckets).put("revision", 5)
        val expected = fixture.getJSONObject("report")
        assertEquals(SensorStepBuckets.read(expected), SensorStepBuckets.read(report))
        expected.remove("step_buckets")
        val actual = JSONObject(report.toString()).apply { remove("step_buckets") }
        assertEquals(expected.toString(), actual.toString())
        assertEquals("personal-hub-metrics-v2", Wire.batch("phone", listOf(
            Reading(report.getString("record_id"), report.toString(), 5))).getString("format"))
    }

    @Test
    fun gapsRemainSingleObservedIntervalsAndZeroChangesDoNotInventTiming() {
        val old = sample(100, 0)
        val current = sample(150, 600)
        val buckets = SensorStepBuckets.append(emptyList(), old, current, at.plusSeconds(600), day, zone, 50)
        assertEquals(listOf(StepTimeBucket(at, at.plusSeconds(600), 50)), buckets)
        assertEquals(buckets, SensorStepBuckets.append(buckets, current, sample(150, 700),
            at.plusSeconds(700), day, zone, 0))
    }

    @Test
    fun missingTimingMidnightTimezoneAndClockJumpsLeaveStepsUntimed() {
        val old = sample(100, 0)
        val current = sample(110, 10)
        for (previous in listOf(null, old.copy(observedAt = null), old.copy(timezone = "Europe/London"),
            old.copy(observedAt = at.minusSeconds(86400).toString()),
            old.copy(observedAt = at.plusSeconds(30).toString()),
            old.copy(observedAt = at.minusSeconds(60).toString()))) {
            assertTrue(SensorStepBuckets.append(emptyList(), previous, current, at.plusSeconds(10),
                day, zone, 10).isEmpty())
        }
    }

    @Test
    fun wallClockRecoveryNeverOverlapsAnAlreadySavedBucket() {
        val buckets = listOf(StepTimeBucket(at, at.plusSeconds(40), 5))
        assertEquals(buckets, SensorStepBuckets.append(buckets, sample(100, 10), sample(110, 20),
            at.plusSeconds(20), day, zone, 10))
    }

    @Test
    fun fullDstDaysFitTheBudgetWithoutCollapsingTheRepeatedHour() {
        val chicago = ZoneId.of("America/Chicago")
        for (date in listOf(LocalDate.of(2026, 3, 8), LocalDate.of(2026, 11, 1))) {
            val start = date.atStartOfDay(chicago).toInstant()
            val minutes = Duration.between(start, date.plusDays(1).atStartOfDay(chicago).toInstant()).toMinutes().toInt()
            var buckets = emptyList<StepTimeBucket>()
            var previous = sample(0, 0, start, chicago.id)
            for (minute in 1..minutes) {
                val instant = start.plusSeconds(minute * 60L - 1)
                val current = sample(minute.toLong(), minute * 60L - 1, instant, chicago.id)
                buckets = SensorStepBuckets.append(buckets, previous, current, instant, date, chicago, 1)
                previous = current
            }
            assertEquals(minutes, buckets.size)
            assertEquals(minutes.toLong(), buckets.sumOf { it.count })
            assertEquals(buckets, SensorStepBuckets.read(Wire.steps(date, chicago, minutes.toLong(), buckets)))
        }
    }

    @Test
    fun budgetExhaustionKeepsExistingBucketsAndAllowsContiguousMinuteUpdates() {
        val start = day.atStartOfDay(zone).toInstant()
        val buckets = (0 until SensorStepBuckets.LIMIT).map {
            StepTimeBucket(start.plusNanos(it * 2L), start.plusNanos(it * 2L + 1), 1)
        }
        assertEquals(buckets, SensorStepBuckets.append(buckets, sample(100, 0), sample(110, 10),
            at.plusSeconds(10), day, zone, 10))
        val instant = buckets.last().end
        val previous = sample(1500, 10, instant)
        val updated = SensorStepBuckets.append(buckets, previous, sample(1501, 11, instant.plusSeconds(1)),
            instant.plusSeconds(1), day, zone, 1)
        assertEquals(1500, updated.size)
        assertEquals(1501L, updated.sumOf { it.count })
    }
}
