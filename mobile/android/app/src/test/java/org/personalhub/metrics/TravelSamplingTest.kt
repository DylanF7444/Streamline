package org.personalhub.metrics

import org.junit.Assert.*
import org.junit.Test

class TravelSamplingTest {
    private val start = LocationFix(41.88, -87.63, 10.0, 1795543200000, 1_000_000_000)
    private fun fix(seconds: Long, latitude: Double = start.latitude, accuracy: Double = 10.0,
        provider: String = "gps") = start.copy(latitude = latitude, accuracy = accuracy,
        provider = provider, atMillis = start.atMillis + seconds * 1000,
        elapsedNanos = start.elapsedNanos + seconds * 1_000_000_000)

    @Test fun stationaryRequiresTwoMinutesAndSensorAvailabilitySelectsSlowCadence() {
        val policy = TravelSampling()
        policy.observe(start)
        policy.observe(fix(119))
        assertFalse(policy.stationary)
        policy.observe(fix(120))
        assertTrue(policy.stationary)
        assertEquals(60L, policy.intervalSeconds(true, true, true))
        assertEquals(30L, policy.intervalSeconds(true, true, false))
        assertEquals(5L, policy.intervalSeconds(false, true, true))
        assertEquals(10L, policy.intervalSeconds(false, false, true))
    }

    @Test fun driftWithinUncertaintyDoesNotInventMovementAndDepartureRestoresDetail() {
        val policy = TravelSampling()
        policy.observe(start)
        policy.observe(fix(120, latitude = start.latitude + 0.0001))
        assertTrue(policy.stationary)
        policy.observe(fix(150, latitude = start.latitude + 0.001))
        assertFalse(policy.stationary)
        assertEquals(5L, policy.intervalSeconds(true, true, true))
    }

    @Test fun slowWalkingAccumulatesDisplacementAgainstAnchor() {
        val policy = TravelSampling()
        for (second in 0L..240L step 5) {
            policy.observe(fix(second, latitude = start.latitude + second * 0.00001))
            assertFalse(policy.stationary)
        }
    }

    @Test fun networkSwitchesCannotInventMotionAndWeakGpsRestoresDetailedSearch() {
        val policy = TravelSampling()
        policy.observe(start)
        policy.observe(fix(60, latitude = 42.0, provider = "network"))
        policy.observe(fix(120))
        assertTrue(policy.stationary)
        policy.observe(fix(130, latitude = 42.0, provider = "network"))
        assertTrue(policy.stationary)
        policy.observe(fix(140, accuracy = 1000.0))
        assertFalse(policy.stationary)
        policy.observe(fix(150))
        assertFalse(policy.stationary)
    }

    @Test fun weakAndNetworkOnlySignalsNeverEstablishStationaryState() {
        for (provider in listOf("gps", "network")) {
            val policy = TravelSampling()
            for (second in 0L..600L step 10) policy.observe(fix(second, accuracy = 500.0, provider = provider))
            assertFalse(policy.stationary)
        }
    }

    @Test fun motionEventImmediatelyRestoresDetailAndRestartsStationaryWindow() {
        val policy = TravelSampling()
        policy.observe(start)
        policy.observe(fix(120))
        policy.motion(start.elapsedNanos + 121_000_000_000L)
        assertFalse(policy.stationary)
        policy.observe(fix(122))
        policy.observe(fix(241))
        assertFalse(policy.stationary)
        policy.observe(fix(242))
        assertTrue(policy.stationary)
    }

    @Test fun invalidAndOutOfOrderFixesCannotChangeSamplingMode() {
        val policy = TravelSampling()
        policy.observe(start)
        policy.observe(fix(120))
        policy.observe(fix(110, latitude = 42.0))
        policy.observe(fix(130, latitude = Double.NaN))
        policy.motion(start.elapsedNanos)
        assertTrue(policy.stationary)
    }

    @Test fun slowerSavedCadenceRetainsGpsRecoveryAndActualObservationTimes() {
        val state = LocationSamplingState()
        state.saved(start)
        assertFalse(state.keep(fix(30), 60))
        assertTrue(state.keep(fix(60), 60))
        state.saved(fix(60, provider = "network"))
        assertTrue(state.keep(fix(61), 60))
        assertEquals(30L, TravelStorage.signalTimeoutSeconds(5))
        assertEquals(70L, TravelStorage.signalTimeoutSeconds(30))
        assertEquals(130L, TravelStorage.signalTimeoutSeconds(60))
        assertTrue(TravelStorage.MAX_POINTS > 90L * 86400 / 4.5)
    }

    @Test fun healthAgeHandlesMissingIntervalsAndClockChanges() {
        assertEquals("5s ago", travelAge(100_000, 105_000))
        assertEquals("2 min ago", travelAge(100_000, 220_000))
        assertEquals("2 hr ago", travelAge(100_000, 7_300_000))
        assertEquals("phone clock changed; check the saved time", travelAge(500_000, 100_000))
    }

    @Test fun localCapacityDoesNotSilentlyRaiseOrTruncateTheSharingLimit() {
        checkPhoneHistoryCapacity(50_000)
        try {
            checkPhoneHistoryCapacity(50_001)
            fail("oversized history must be reported, never silently truncated")
        } catch (_: PhoneHistoryCapacity) { }
    }
}
