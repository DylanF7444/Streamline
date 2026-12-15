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

    @Test
    fun samplingDropsJitterAndOutOfOrderFixesButKeepsMovementAndHeartbeat() {
        assertTrue(LocationFilter.keep(null, start, 120))
        assertFalse(LocationFilter.keep(start, start.copy(latitude = 42.0), 120))
        assertFalse(
            LocationFilter.keep(
                start,
                start.copy(
                    atMillis = start.atMillis + 120000,
                    elapsedNanos = start.elapsedNanos + 120000000000,
                ),
                120,
            )
        )
        assertTrue(
            LocationFilter.keep(
                start,
                start.copy(
                    latitude = 41.89,
                    atMillis = start.atMillis + 120000,
                    elapsedNanos = start.elapsedNanos + 120000000000,
                ),
                120,
            )
        )
        assertTrue(
            LocationFilter.keep(
                start,
                start.copy(
                    atMillis = start.atMillis + 600000,
                    elapsedNanos = start.elapsedNanos + 600000000000,
                ),
                120,
            )
        )
    }

    @Test
    fun detailedSamplingKeepsWalkingCornersWithoutStationaryJitter() {
        assertEquals(10L, LocationFilter.intervalSeconds(false))
        assertEquals(5L, LocationFilter.intervalSeconds(true))
        val first = start.copy(accuracy = 4.0)
        val corner = first.copy(
            latitude = first.latitude + 0.00008,
            atMillis = first.atMillis + 10000,
            elapsedNanos = first.elapsedNanos + 10000000000,
        )
        val turn = corner.copy(
            longitude = corner.longitude + 0.0001,
            atMillis = corner.atMillis + 10000,
            elapsedNanos = corner.elapsedNanos + 10000000000,
        )
        assertTrue(LocationFilter.keep(first, corner, 10))
        assertTrue(LocationFilter.keep(corner, turn, 10))
        assertFalse(LocationFilter.keep(first, corner.copy(latitude = first.latitude + 0.00001), 10))
        val early = corner.copy(
            atMillis = first.atMillis + 5000,
            elapsedNanos = first.elapsedNanos + 5000000000,
        )
        assertFalse(LocationFilter.keep(first, early, 10))
        assertTrue(LocationFilter.keep(first, early, 5))
    }

    @Test
    fun coarseNetworkFixDoesNotDisplaceRecentPreciseTrackButFallbackStillWorks() {
        val coarse = start.copy(
            latitude = 41.89,
            accuracy = 1000.0,
            provider = "network",
            atMillis = start.atMillis + 10000,
            elapsedNanos = start.elapsedNanos + 10000000000,
        )
        assertFalse(LocationFilter.keep(start, coarse, 10))
        assertTrue(LocationFilter.keep(null, coarse, 10))
        assertTrue(LocationFilter.keep(start, coarse.copy(
            atMillis = start.atMillis + 120000,
            elapsedNanos = start.elapsedNanos + 120000000000,
        ), 10))
        val recovery = coarse.copy(
            accuracy = 5.0,
            provider = "gps",
            atMillis = coarse.atMillis + 1000,
            elapsedNanos = coarse.elapsedNanos + 1000000000,
        )
        assertTrue(LocationFilter.keep(coarse, recovery, 10))
        assertFalse(LocationFilter.keep(coarse, recovery.copy(atMillis = coarse.atMillis), 10))
        assertFalse(LocationFilter.keep(coarse, recovery.copy(elapsedNanos = coarse.elapsedNanos), 10))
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
