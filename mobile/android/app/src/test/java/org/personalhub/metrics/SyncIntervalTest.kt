package org.personalhub.metrics

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SyncIntervalTest {
    @Test
    fun invalidIntervalsUseTheBackgroundMinimum() {
        for (value in listOf(-1, 0, 1, 14, 16, 120, Int.MAX_VALUE)) assertEquals(
            15,
            SyncInterval.minutes(value),
        )
        for (value in listOf(15, 30, 60)) assertEquals(value, SyncInterval.minutes(value))
    }

    @Test
    fun savedAttemptPreventsRestartOrForegroundPollFromSyncingEarly() {
        val previous = 1_800_000L
        assertTrue(SyncInterval.due(previous, 0, 15))
        assertFalse(SyncInterval.due(previous + 899_999, previous, 15))
        assertTrue(SyncInterval.due(previous + 900_000, previous, 15))
        assertFalse(SyncInterval.due(previous + 900_000, previous, 30))
        assertTrue(SyncInterval.due(previous + 1_800_000, previous, 30))
        assertTrue(SyncInterval.due(previous - 1, previous, 60)) // Clock correction recovers.
    }
}
