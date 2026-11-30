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
