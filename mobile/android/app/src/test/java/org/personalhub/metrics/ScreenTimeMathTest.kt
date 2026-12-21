package org.personalhub.metrics

import java.time.Instant
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ScreenTimeMathTest {
    private val utc = ZoneId.of("UTC")

    private fun resume(at: Long, app: String = "app.a", activity: String = "Main") =
        UsageSignal(at, UsageKind.RESUME, app, activity)

    private fun pause(at: Long, app: String = "app.a", activity: String = "Main") =
        UsageSignal(at, UsageKind.PAUSE, app, activity)

    private fun total(result: UsageResult, app: String = "app.a") =
        result.totals.filterKeys { it.app == app }.values.sum()

    @Test
    fun switchesAndUnrelatedPausesDoNotDoubleCount() {
        val result =
            ScreenTimeMath.accumulate(
                UsageCursor(0),
                listOf(resume(10), resume(20, "app.b"), pause(25), pause(40, "app.b")),
                100,
                utc,
            )
        assertEquals(10L, total(result))
        assertEquals(20L, total(result, "app.b"))
    }

    @Test
    fun activityTransitionsWithinPackageAndDuplicateResumes() {
        val result =
            ScreenTimeMath.accumulate(
                UsageCursor(0),
                listOf(
                    resume(10),
                    resume(20, activity = "Second"),
                    pause(21),
                    resume(25, activity = "Second"),
                    pause(40, activity = "Second"),
                ),
                100,
                utc,
            )
        assertEquals(30L, total(result))
    }

    @Test
    fun screenOffAndLockStopTimeUntilNewForegroundActivity() {
        val result =
            ScreenTimeMath.accumulate(
                UsageCursor(0),
                listOf(
                    resume(10),
                    UsageSignal(20, UsageKind.SCREEN_OFF),
                    UsageSignal(30, UsageKind.SCREEN_ON),
                    UsageSignal(40, UsageKind.UNLOCK),
                    resume(50),
                    UsageSignal(60, UsageKind.LOCK),
                ),
                100,
                utc,
            )
        assertEquals(20L, total(result))
        assertNull(result.cursor.app)
    }

    @Test
    fun resumedActivityWhileLockedDoesNotCountUntilUnlock() {
        val result =
            ScreenTimeMath.accumulate(
                UsageCursor(0, unlocked = false),
                listOf(resume(10), UsageSignal(20, UsageKind.UNLOCK), pause(30)),
                100,
                utc,
            )
        assertEquals(10L, total(result))
    }

    @Test
    fun persistedCursorDoesNotRepeatTimeAcrossRefreshes() {
        val first = ScreenTimeMath.accumulate(UsageCursor(0), listOf(resume(10)), 50, utc)
        val second =
            ScreenTimeMath.accumulate(first.cursor, listOf(resume(10), pause(80)), 100, utc)
        assertEquals(70L, total(first) + total(second))
    }

    @Test
    fun midnightSplitsUsingReportingTimezone() {
        val start = Instant.parse("2026-11-25T23:59:00Z").toEpochMilli()
        val result =
            ScreenTimeMath.accumulate(
                UsageCursor(start, "app.a"),
                emptyList(),
                start + 120_000,
                utc,
            )
        assertEquals(60_000L, result.totals[UsageTotal("2026-11-25", "app.a")])
        assertEquals(60_000L, result.totals[UsageTotal("2026-11-26", "app.a")])
    }

    @Test
    fun daylightSavingDaysUseRealElapsedDuration() {
        val zone = ZoneId.of("America/Chicago")
        for ((day, hours) in listOf("2026-03-08" to 23L, "2026-11-01" to 25L)) {
            val date = java.time.LocalDate.parse(day)
            val start = date.atStartOfDay(zone).toInstant().toEpochMilli()
            val end = date.plusDays(1).atStartOfDay(zone).toInstant().toEpochMilli()
            val result =
                ScreenTimeMath.accumulate(UsageCursor(start, "app.a"), emptyList(), end, zone)
            assertEquals(hours * 3_600_000, result.totals[UsageTotal(day, "app.a")])
            assertEquals(1, result.totals.size)
        }
    }

    @Test
    fun shutdownClearsForegroundState() {
        val result =
            ScreenTimeMath.accumulate(
                UsageCursor(0, "app.a"),
                listOf(
                    UsageSignal(20, UsageKind.SHUTDOWN),
                    UsageSignal(50, UsageKind.SCREEN_ON),
                    UsageSignal(60, UsageKind.UNLOCK),
                    resume(70),
                ),
                100,
                utc,
            )
        assertEquals(50L, total(result))
    }

    @Test
    fun endIsExclusiveAndUnorderedEventsAreSorted() {
        val result =
            ScreenTimeMath.accumulate(
                UsageCursor(0),
                listOf(pause(50), resume(10), resume(100)),
                100,
                utc,
            )
        assertEquals(40L, total(result))
        assertNull(result.cursor.app)
    }

    @Test
    fun exactIntervalsPreserveGapsAndMatchDailyTotals() {
        val result = ScreenTimeMath.accumulate(UsageCursor(0), listOf(
            resume(10), resume(15), UsageSignal(20, UsageKind.LOCK),
            UsageSignal(30, UsageKind.UNLOCK), resume(40), pause(60),
        ), 100, utc)
        assertEquals(listOf(UsageSpan("1970-01-01", "app.a", 10, 20),
            UsageSpan("1970-01-01", "app.a", 40, 60)), result.intervals)
        assertEquals(result.totals.values.sum(), result.intervals.sumOf { it.end - it.start })
    }

    @Test(expected = IllegalArgumentException::class)
    fun backwardsRangesAreRejected() {
        ScreenTimeMath.accumulate(UsageCursor(100), emptyList(), 90, utc)
    }
}
