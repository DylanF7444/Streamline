package org.personalhub.metrics

import java.util.UUID
import org.junit.Assert.*
import org.junit.Test

class LocationFilterTest {
    private val start = LocationFix(41.88, -87.63, 10.0, 1795543200000, 1000000000)

    @Test
    fun invalidCoordinatesAccuracyAndProvidersNeverEnterQueue() {
        assertFalse(LocationFilter.valid(start.copy(latitude = Double.NaN)))
        assertFalse(LocationFilter.valid(start.copy(longitude = 181.0)))
        assertFalse(LocationFilter.valid(start.copy(accuracy = -1.0)))
        assertFalse(LocationFilter.valid(start.copy(provider = "untrusted")))
        assertTrue(
            LocationFilter.valid(start.copy(accuracy = 3000.0))
        ) // approximate consent is honored
    }

    private fun after(seconds: Double, fix: LocationFix = start): LocationFix = fix.copy(
        atMillis = start.atMillis + (seconds * 1000).toLong(),
        elapsedNanos = start.elapsedNanos + (seconds * 1_000_000_000).toLong(),
    )

    @Test
    fun detailedCadenceSavesStationaryFixesWithoutTenMinuteSuppression() {
        assertEquals(10L, LocationFilter.intervalSeconds(false))
        assertEquals(5L, LocationFilter.intervalSeconds(true))
        val state = LocationSamplingState()
        for (index in 0..24) {
            val fix = after(index * 5.0)
            assertTrue("stationary fix $index must be saved", state.keep(fix, 5))
            state.saved(fix)
        }
    }

    @Test
    fun slightlyEarlyAndroidCallbacksDoNotHalveSelectedCadence() {
        val state = LocationSamplingState()
        for (index in 0..24) {
            val fix = after(index * 4.999)
            assertTrue(state.keep(fix, 5))
            state.saved(fix)
        }
        assertFalse(LocationFilter.keep(start, after(4.0), 5))
        assertFalse(LocationFilter.keep(start, after(5.0), 10))
        assertTrue(LocationFilter.keep(start, after(9.999), 10))
    }

    @Test
    fun changedFrequencyUsesNewCadenceOnTheNextFix() {
        val state = LocationSamplingState()
        state.saved(start)
        assertFalse(state.keep(after(5.0), 10))
        assertTrue(state.keep(after(5.0), 5))
        state.saved(after(5.0))
        assertFalse(state.keep(after(10.0), 10))
        assertTrue(state.keep(after(15.0), 10))
    }

    @Test
    fun weakGpsAndNetworkObservationsAreRetainedWithTheirActualAccuracy() {
        for (accuracy in listOf(50.1, 100.0, 1000.0, 10000.0)) {
            val state = LocationSamplingState()
            for (index in 0..24) {
                val fix = after(index * 5.0, start.copy(accuracy = accuracy))
                assertTrue(state.keep(fix, 5))
                state.saved(fix)
            }
        }
        val network = start.copy(provider = "network", accuracy = 1000.0)
        val state = LocationSamplingState()
        assertTrue(state.keep(network, 5)) // No initial GPS lock required.
        state.saved(network)
        assertTrue(state.keep(after(5.0, network), 5))
        assertFalse(state.keep(after(5.0, network.copy(accuracy = 10001.0)), 5))
    }

    @Test
    fun preciseGpsWinsUntilSignalLossThenFallbackAndImmediateRecoveryWork() {
        val state = LocationSamplingState()
        assertTrue(state.keep(start, 5)); state.saved(start)
        val network = start.copy(provider = "network", accuracy = 5.0, latitude = 42.0)
        assertFalse(state.keep(after(29.0, network), 5))
        assertTrue(state.keep(after(30.0, network), 5))
        state.saved(after(30.0, network))
        assertTrue(state.keep(after(31.0), 5)) // Recover before the next five-second slot.
        state.saved(after(31.0))
        assertFalse(state.keep(after(36.0, network), 5))
        assertFalse(state.keep(after(30.0, network), 5)) // Delayed callback cannot displace GPS.
    }

    @Test
    fun unsavedGpsObservationsRefreshPriorityAndPoorGpsCannotEraseRecentPreciseGps() {
        val state = LocationSamplingState()
        assertTrue(state.keep(start, 10)); state.saved(start)
        assertFalse(state.keep(after(5.0), 10))
        val network = start.copy(provider = "network", accuracy = 5.0)
        assertFalse(state.keep(after(34.0, network), 10))
        assertTrue(state.keep(after(35.0, network), 10))
        assertTrue(state.keep(after(20.0, start.copy(accuracy = 500.0)), 10))
        assertFalse(state.keep(after(25.0, network), 10))
        assertTrue(state.keep(after(35.0, network), 10))
    }

    @Test
    fun betterNetworkCoversWeakGpsAndGpsOnlyOptOutIsEnforced() {
        val state = LocationSamplingState()
        val weak = start.copy(accuracy = 500.0)
        assertTrue(state.keep(weak, 5)); state.saved(weak)
        val network = start.copy(provider = "network", accuracy = 80.0)
        assertTrue(state.keep(after(5.0, network), 5))
        assertFalse(state.keep(after(5.0, network.copy(accuracy = 1000.0)), 5))
        assertFalse(state.keep(after(60.0, network), 5, allowNetwork = false))
        assertTrue(state.keep(after(60.0, weak), 5, allowNetwork = false))
        assertFalse(LocationFilter.keep(null, start.copy(provider = "fused"), 5))
    }

    @Test
    fun delayedPreciseRecoveryStillRefreshesGpsPriority() {
        val state = LocationSamplingState()
        assertTrue(state.keep(start, 5)); state.saved(start)
        val network = start.copy(provider = "network", accuracy = 5.0)
        assertTrue(state.keep(after(30.0, network), 5))
        state.saved(after(30.0, network))
        assertFalse(state.keep(after(33.0, start.copy(accuracy = 1000.0)), 5))
        assertTrue(state.keep(after(32.0), 5))
        state.saved(after(32.0))
        assertFalse(state.keep(after(37.0, network), 5))
    }

    @Test
    fun timestampsMustAdvanceAndNoMissingFixesAreSynthesized() {
        assertFalse(LocationFilter.keep(start, start, 5))
        assertFalse(LocationFilter.keep(start, after(-5.0), 5))
        assertFalse(LocationFilter.keep(start, after(5.0).copy(atMillis = start.atMillis), 5))
        assertFalse(LocationFilter.keep(start, after(5.0).copy(elapsedNanos = start.elapsedNanos), 5))
        val state = LocationSamplingState()
        state.saved(start)
        assertTrue(state.keep(after(30.0, start.copy(provider = "network")), 5))
        assertTrue(state.keep(after(80.0), 5))
    }

    @Test
    fun locationWirePreservesSessionAccuracyAndReportingZone() {
        val session = UUID.randomUUID().toString()
        val id = UUID.randomUUID().toString()
        val record = LocationFilter.payload(start, session, "America/Chicago", id)
        assertEquals(session, record.getString("session_id"))
        assertEquals(id, record.getString("record_id"))
        assertEquals(10.0, record.getDouble("accuracy_m"), 0.001)
        assertEquals("America/Chicago", record.getString("timezone"))
    }

    @Test
    fun encryptedLocationFileMatchesPythonFixture() {
        val fixture =
            org.json.JSONObject(
                javaClass.classLoader!!.getResource("locations-v1.fixture.json")!!.readText()
            )
        val encrypted =
            org.json.JSONObject(
                String(
                    Wire.encrypt(
                        fixture.getString("plaintext").toByteArray(),
                        fixture.getString("passphrase"),
                        ByteArray(16) { it.toByte() },
                        ByteArray(12) { it.toByte() },
                        format = "personal-hub-locations-encrypted-v1",
                    )
                )
            )
        assertEquals(
            fixture.getJSONObject("envelope").getString("ciphertext"),
            encrypted.getString("ciphertext"),
        )
    }
}
