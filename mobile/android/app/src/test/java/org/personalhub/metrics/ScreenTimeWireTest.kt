package org.personalhub.metrics

import org.junit.Assert.*
import org.junit.Test

class ScreenTimeWireTest {
    @Test fun dailyRevisionsPreserveIdentityAndExactDuration() {
        val first = ScreenTimeWire.record("phone", "epoch", "America/Chicago", AppUsage("2026-11-30", "org.example.reader", 120_000))
        val revised = ScreenTimeWire.record("phone", "epoch", "America/Chicago", AppUsage("2026-11-30", "org.example.reader", 125_000))
        assertEquals(first.getString("record_id"), revised.getString("record_id"))
        assertEquals(125_000L, revised.getLong("duration_millis"))
        assertEquals(125_001L, revised.getLong("revision"))
        assertEquals("2026-11-30", revised.getString("day"))
        assertEquals("America/Chicago", revised.getString("timezone"))
        val batch = ScreenTimeWire.batch("phone", listOf(revised))
        assertEquals("personal-hub-phone-usage-v1", batch.getString("format"))
        assertEquals("phone", batch.getString("source_id"))
        assertEquals(1, batch.getJSONArray("records").length())
    }

    @Test fun deletionAndDifferentSourcesCannotReuseOldIdentity() {
        fun id(source: String, epoch: String, app: String = "org.example.reader") =
            ScreenTimeWire.record(source, epoch, "UTC", AppUsage("2026-11-30", app, 1000)).getString("record_id")
        assertNotEquals(id("phone", "before-delete"), id("phone", "after-delete"))
        assertNotEquals(id("phone", "epoch"), id("other-phone", "epoch"))
        assertNotEquals(id("phone", "epoch"), id("phone", "epoch", "org.example.other"))
    }

    @Test fun durationBoundsRejectInvalidTotals() {
        for (amount in listOf(-1L, 90_000_001L)) {
            try {
                ScreenTimeWire.record("phone", "epoch", "UTC", AppUsage("2026-11-30", "org.example.reader", amount))
                fail("invalid duration accepted")
            } catch (_: IllegalArgumentException) { }
        }
    }
}
