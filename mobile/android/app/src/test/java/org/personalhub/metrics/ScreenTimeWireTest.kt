package org.personalhub.metrics

import org.junit.Assert.*
import org.junit.Test

class ScreenTimeWireTest {
    @Test fun exactSessionsRetainUtcBoundsAndDailyIdentity() {
        val usage = AppUsage("2026-11-30", "org.reader", 60_000, "UTC")
        val start = java.time.Instant.parse("2026-11-30T12:00:00Z").toEpochMilli()
        val legacy = ScreenTimeWire.record("phone", "epoch", usage)
        val exact = ScreenTimeWire.record("phone", "epoch", usage, listOf(
            AppUsageInterval(usage.day, usage.app, start, start + 60_000, "UTC"),
        ))
        assertEquals(legacy.getString("record_id"), exact.getString("record_id"))
        val span = exact.getJSONArray("intervals").getJSONObject(0)
        assertEquals("2026-11-30T12:00:00Z", span.getString("start"))
        assertEquals("2026-11-30T12:01:00Z", span.getString("end"))
        assertFalse(legacy.has("intervals"))
    }

    @Test fun dailyRevisionsPreserveIdentityAndExactDuration() {
        val first =
            ScreenTimeWire.record(
                "phone",
                "epoch",
                AppUsage("2026-11-30", "org.example.reader", 120_000, "America/Chicago"),
            )
        val revised =
            ScreenTimeWire.record(
                "phone",
                "epoch",
                AppUsage("2026-11-30", "org.example.reader", 125_000, "America/Chicago"),
            )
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
            ScreenTimeWire.record(
                source,
                epoch,
                AppUsage("2026-11-30", app, 1000, "UTC"),
            ).getString("record_id")
        assertNotEquals(id("phone", "before-delete"), id("phone", "after-delete"))
        assertNotEquals(id("phone", "epoch"), id("other-phone", "epoch"))
        assertNotEquals(id("phone", "epoch"), id("phone", "epoch", "org.example.other"))
    }

    @Test fun changedTimezoneKeepsOldRecordIdentityAndSeparatesNewTimezoneRows() {
        val oldZone =
            ScreenTimeWire.record(
                "phone",
                "epoch",
                AppUsage("2026-11-30", "org.example.reader", 120_000, "Asia/Ho_Chi_Minh"),
            )
        val revisedOldZone =
            ScreenTimeWire.record(
                "phone",
                "epoch",
                AppUsage("2026-11-30", "org.example.reader", 125_000, "Asia/Ho_Chi_Minh"),
            )
        val newZone =
            ScreenTimeWire.record(
                "phone",
                "epoch",
                AppUsage("2026-11-30", "org.example.reader", 60_000, "America/Chicago"),
            )
        assertEquals(oldZone.getString("record_id"), revisedOldZone.getString("record_id"))
        assertNotEquals(oldZone.getString("record_id"), newZone.getString("record_id"))
        assertEquals("Asia/Ho_Chi_Minh", oldZone.getString("timezone"))
        assertEquals("America/Chicago", newZone.getString("timezone"))
    }

    @Test fun durationBoundsRejectInvalidTotals() {
        for (amount in listOf(-1L, 90_000_001L)) {
            try {
                ScreenTimeWire.record(
                    "phone",
                    "epoch",
                    AppUsage("2026-11-30", "org.example.reader", amount, "UTC"),
                )
                fail("invalid duration accepted")
            } catch (_: IllegalArgumentException) { }
        }
    }
}
