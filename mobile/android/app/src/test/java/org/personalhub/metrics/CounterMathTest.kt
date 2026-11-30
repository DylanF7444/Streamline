package org.personalhub.metrics

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CounterMathTest {
    private fun sample(count: Long, time: Long = 100, boot: Int = 1) =
        CounterCheckpoint(counter = count, boot = boot, elapsedNanos = time)

    @Test
    fun firstSampleDoesNotImportStepsFromBeforeTracking() {
        assertEquals(0L, CounterMath.delta(null, sample(5000)))
    }

    @Test
    fun countsOnlyTheDifferenceAndRetainsBatchedSteps() {
        assertEquals(15L, CounterMath.delta(sample(5000), sample(5015, 200)))
        assertEquals(0L, CounterMath.delta(sample(5000), sample(5000, 200)))
    }

    @Test
    fun rebootWithALargerCounterStillEstablishesABaseline() {
        assertEquals(0L, CounterMath.delta(sample(10), sample(50, 200, boot = 2)))
    }

    @Test
    fun counterResetNeverSubtractsSavedSteps() {
        assertEquals(0L, CounterMath.delta(sample(5000), sample(3, 200)))
    }

    @Test
    fun duplicateAndOutOfOrderSamplesAreIgnored() {
        assertNull(CounterMath.delta(sample(5000), sample(5010)))
        assertNull(CounterMath.delta(sample(5000), sample(4999, 90)))
    }

    @Test(expected = IllegalArgumentException::class)
    fun malformedSamplesAreRejected() {
        CounterMath.delta(null, sample(-1))
    }
}
