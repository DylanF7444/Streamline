package org.personalhub.metrics

import org.junit.Assert.*
import org.junit.Test
import java.time.LocalDate
import java.time.ZoneId
import java.time.Instant
import java.time.Duration

class WireTest {
    @Test fun bucketBearingOfflineQueuesSplitByBytesWithoutLosingDays() {
        val first = LocalDate.of(2026, 1, 1)
        val zone = ZoneId.of("UTC")
        val readings = (0 until 90).map { index ->
            val day = first.plusDays(index.toLong())
            val start = day.atStartOfDay(zone).toInstant()
            val payload = Wire.steps(day, zone, 96, (0 until 96).map { bucket ->
                StepTimeBucket(start.plusSeconds(bucket * 900L), start.plusSeconds((bucket + 1) * 900L), 1)
            })
            Reading(payload.getString("record_id"), payload.toString(), 1)
        }
        var remaining = readings
        val transferred = mutableListOf<Reading>()
        while (remaining.isNotEmpty()) {
            val page = Wire.transferPage(remaining)
            assertTrue(page.isNotEmpty())
            assertTrue(Wire.batch("phone", page).toString().toByteArray(Charsets.UTF_8).size < 600_000)
            transferred.addAll(page)
            remaining = remaining.drop(page.size)
        }
        assertTrue(Wire.transferPage(readings).size < readings.size)
        assertEquals(readings, transferred)
    }

    @Test fun timestampedBucketsUseV2AndKeepDailyTotalsSeparate() {
        val day = LocalDate.of(2026, 11, 1)
        val start = Instant.parse("2026-11-01T00:00:00Z")
        val payload = Wire.steps(day, ZoneId.of("UTC"), 100,
            listOf(StepTimeBucket(start, start.plusSeconds(900), 40)))
        val reading = Reading(payload.getString("record_id"), payload.toString(), 1)
        assertEquals(100L, payload.getLong("value"))
        assertEquals(40L, payload.getJSONArray("step_buckets").getJSONObject(0).getLong("count"))
        assertEquals("personal-hub-metrics-v2", Wire.batch("phone", listOf(reading)).getString("format"))
        assertEquals("personal-hub-metrics-snapshot-v2", Wire.snapshot("phone", listOf(reading)).getString("format"))
        assertEquals("personal-hub-metrics-v1", Wire.batch("phone", emptyList()).getString("format"))
        // A concurrent provider correction must not publish buckets exceeding the day total.
        assertFalse(Wire.steps(day, ZoneId.of("UTC"), 10,
            listOf(StepTimeBucket(start, start.plusSeconds(900), 40))).has("step_buckets"))
    }

    @Test fun stepDaysFollowDstAndIdentityIsStable() {
        val zone = ZoneId.of("America/Chicago")
        val record = Wire.steps(LocalDate.of(2026,11,1), zone, 100)
        assertEquals("steps:America/Chicago:2026-11-01", record.getString("record_id"))
        assertEquals(25L, Duration.between(Instant.parse(record.getString("start")), Instant.parse(record.getString("end"))).toHours())
    }
    @Test fun zeroIsExplicit() {
        assertEquals(0L, Wire.steps(LocalDate.of(2026,11,1), ZoneId.of("UTC"), 0).getLong("value"))
    }
    @Test fun cipherMatchesPythonFixture() {
        val fixture = org.json.JSONObject(javaClass.classLoader!!.getResource("metrics-v1.fixture.json")!!.readText())
        val encrypted = org.json.JSONObject(String(Wire.encrypt(fixture.getString("plaintext").toByteArray(),
            fixture.getString("passphrase"), ByteArray(16) { it.toByte() }, ByteArray(12) { it.toByte() })))
        assertEquals(fixture.getJSONObject("envelope").getString("ciphertext"), encrypted.getString("ciphertext"))
    }
}
