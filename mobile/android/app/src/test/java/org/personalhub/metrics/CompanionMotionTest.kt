package org.personalhub.metrics

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class CompanionMotionTest {
    @Test
    fun laterRowsNeverWaitLongerThanAnEighthOfASecond() {
        assertEquals(0, CompanionMotion.delayMillis(-1))
        assertEquals(0, CompanionMotion.delayMillis(0))
        assertEquals(50, CompanionMotion.delayMillis(2))
        assertEquals(125, CompanionMotion.delayMillis(400))
    }

    @Test
    fun pagesArriveFromTheirOwnSide() {
        assertEquals(1, CompanionMotion.direction(0, 4))
        assertEquals(-1, CompanionMotion.direction(4, 1))
        assertEquals(0, CompanionMotion.direction(2, 2))
    }

    @Test
    fun everyAnimationStaysUnderFourTenthsOfASecond() {
        assertTrue(CompanionMotion.ENTER_MILLIS + CompanionMotion.delayMillis(99) < 400)
        assertTrue(CompanionMotion.MOVE_MILLIS < 400)
        assertTrue(CompanionMotion.DRAW_MILLIS < 400)
    }
}
