package org.personalhub.metrics

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class MobileProtocolTest {
    private fun query() = MobileProtocol.query("tasks", "2026-11-30", "2026-11-30", "", 0)

    private fun page() =
        JSONObject()
            .put("format", "personal-hub-mobile-v1")
            .put("section", "tasks")
            .put("start", "2026-11-30")
            .put("end", "2026-11-30")
            .put("timezone", "America/Chicago")
            .put("fetched_at", "2026-11-30T12:00:00Z")
            .put("rows", JSONArray())
            .put("next_offset", 0)
            .put("has_more", false)
            .put("limited", false)

    @Test
    fun queryRejectsUnknownSectionsDatesAndUnboundedSearch() {
        for (section in MobileProtocol.sections.keys) assertEquals(
            section,
            MobileProtocol.query(section, "2026-11-01", "2026-11-30", "", 0).getString("section"),
        )
        for (section in listOf("secrets", "")) assertThrows(IllegalArgumentException::class.java) {
            MobileProtocol.query(section, "2026-11-01", "2026-11-30", "", 0)
        }
        assertThrows(IllegalArgumentException::class.java) {
            MobileProtocol.query("tasks", "2026-11-01", "2026-12-02", "", 0)
        }
        assertThrows(IllegalArgumentException::class.java) {
            MobileProtocol.query("tasks", "2026-11-30", "2026-11-01", "", 0)
        }
        assertThrows(IllegalArgumentException::class.java) {
            MobileProtocol.query("tasks", "2026-11-01", "2026-11-30", "x".repeat(241), 0)
        }
    }

    @Test
    fun receivedPagesMustMatchQueryAndMakeProgress() {
        MobileProtocol.validatePage(page(), query())
        assertThrows(IllegalArgumentException::class.java) {
            MobileProtocol.validatePage(page().put("section", "reflections"), query())
        }
        assertThrows(IllegalArgumentException::class.java) {
            MobileProtocol.validatePage(page().put("has_more", true), query())
        }
        assertThrows(IllegalArgumentException::class.java) {
            MobileProtocol.validatePage(page().put("next_offset", 10), query())
        }
        assertThrows(IllegalArgumentException::class.java) {
            MobileProtocol.validatePage(page().put("format", "future-format"), query())
        }
    }

    @Test
    fun capturesHaveStableIdentityAndOnlyEnteredProgressDuration() {
        val value = MobileProtocol.capture("progress", "Walk", "Notes", "2026-11-30", "20")
        assertEquals(20, value.getInt("duration_minutes"))
        assertNotEquals(
            value.getString("capture_id"),
            MobileProtocol.capture("progress", "Walk", "", "2026-11-30", "20")
                .getString("capture_id"),
        )
        assertThrows(IllegalArgumentException::class.java) {
            MobileProtocol.capture("task", "New task", "", "2026-11-30", "20")
        }
        assertThrows(IllegalArgumentException::class.java) {
            MobileProtocol.capture("progress", "Work", "", "2026-11-30", "0")
        }
        assertThrows(IllegalArgumentException::class.java) {
            MobileProtocol.capture("reflection", " ", "", "2026-11-30", "")
        }
    }
}
