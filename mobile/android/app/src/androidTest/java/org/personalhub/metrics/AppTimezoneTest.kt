package org.personalhub.metrics

import android.content.Context
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AppTimezoneTest {
    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
    private val oldZone = ZoneId.of("Asia/Ho_Chi_Minh")
    private val newZone = ZoneId.of("America/Chicago")
    private val at = Instant.parse("2026-12-21T03:00:00Z")

    @Before
    fun reset() = runBlocking<Unit>(Dispatchers.IO) {
        prefs.edit().clear().putString("timezone", oldZone.id)
            .putString("step_source", "phone").putString("phone_source", "stable-phone")
            .putString("source", "stable-health").commit()
        QueueDatabase.phone(context).clearAllTables()
        QueueDatabase.get(context).clearAllTables()
        ScreenTimeDatabase.get(context).clearAllTables()
    }

    @Test
    fun appChangePreservesBothStepSourcesAndSensorCheckpoint() = runBlocking<Unit>(Dispatchers.IO) {
        val phone = QueueDatabase.phone(context).readings()
        val health = QueueDatabase.get(context).readings()
        val oldDay = at.atZone(oldZone).toLocalDate()
        phone.recordCounter(CounterCheckpoint(counter = 100, boot = 1, elapsedNanos = 1), oldDay, oldZone)
        phone.recordCounter(CounterCheckpoint(counter = 112, boot = 1, elapsedNanos = 2), oldDay, oldZone)
        health.record(Wire.steps(oldDay, oldZone, 80))
        val original = phone.page(100, 0).single()
        val healthOriginal = health.page(100, 0).single()
        val usage = ScreenTimeDatabase.get(context).usage()
        usage.insert(AppUsage(oldDay.toString(), "test.reader", 1000, oldZone.id))
        assertTrue(AppTimezone.change(context, newZone.id, at.toEpochMilli()))
        assertEquals(newZone, AppTimezone.zone(context))
        assertEquals(newZone.id, usage.state()!!.zone)
        assertEquals(original, phone.get(original.recordId))
        assertEquals(healthOriginal, health.get(healthOriginal.recordId))
        assertEquals("stable-phone", StepProfile.source(context))
        assertEquals(oldZone.id, usage.page(0).single().timezone)
        StepProfile.record(context, CounterCheckpoint(counter = 117, boot = 1, elapsedNanos = 3), at.plusSeconds(1))
        val current = phone.get("steps:${newZone.id}:${at.atZone(newZone).toLocalDate()}")!!
        assertEquals(5L, JSONObject(current.payload).getLong("value"))
        assertEquals(original, phone.get(original.recordId))
        assertFalse(AppTimezone.change(context, newZone.id, at.plusSeconds(2).toEpochMilli()))
        assertEquals(at.toEpochMilli(), prefs.getLong("timezone_changed_at", 0))
    }

    @Test
    fun healthRecollectionAfterReturningToZoneKeepsEarlierPartialDay() = runBlocking<Unit>(Dispatchers.IO) {
        prefs.edit().putString("step_source", "health").commit()
        val dao = QueueDatabase.get(context).readings()
        val day = at.atZone(oldZone).toLocalDate()
        dao.record(Wire.steps(day, oldZone, 80))
        val original = dao.page(100, 0).single()
        AppTimezone.change(context, newZone.id, at.toEpochMilli())
        AppTimezone.change(context, oldZone.id, at.plusSeconds(60).toEpochMilli())
        val queried = mutableListOf<LocalDate>()
        val access = object : StepAccess {
            override suspend fun requireAccess(background: Boolean) {}
            override suspend fun total(day: LocalDate, zone: ZoneId): Long? {
                assertEquals(oldZone, zone)
                queried.add(day)
                return 7
            }
        }
        Collector(context, access, day).run(sync = false)
        assertEquals(listOf(day), queried)
        assertEquals(87L, JSONObject(dao.get(original.recordId)!!.payload).getLong("value"))
        assertEquals(1, dao.page(100, 0).size)
        Collector(context, access, day).run(sync = false)
        assertEquals(1, dao.page(100, 0).size)
        assertEquals(87L, JSONObject(dao.get(original.recordId)!!.payload).getLong("value"))
    }

    @Test
    fun invalidTimezoneLeavesSettingAndHistoryIntact() = runBlocking<Unit>(Dispatchers.IO) {
        try {
            AppTimezone.change(context, "Asia/Vietnam")
            fail("Invalid timezone should be rejected")
        } catch (_: java.time.DateTimeException) {}
        assertEquals(oldZone, AppTimezone.zone(context))
        assertNull(ScreenTimeDatabase.get(context).usage().state())
    }

    @Test
    fun switchingAwayAndBackBeforeASampleKeepsDeltaButClearsTiming() = runBlocking<Unit>(Dispatchers.IO) {
        val dao = QueueDatabase.phone(context).readings()
        val day = at.atZone(oldZone).toLocalDate()
        dao.recordCounter(CounterCheckpoint(counter = 100, boot = 1, elapsedNanos = 0), day, oldZone, at = at)
        AppTimezone.change(context, newZone.id, at.plusSeconds(1).toEpochMilli())
        AppTimezone.change(context, oldZone.id, at.plusSeconds(2).toEpochMilli())
        assertEquals(100L, dao.checkpoint()!!.counter)
        assertNull(dao.checkpoint()!!.observedAt)
        StepProfile.record(context, CounterCheckpoint(counter = 110, boot = 1, elapsedNanos = 10_000_000_000), at.plusSeconds(10))
        val payload = JSONObject(dao.get("steps:${oldZone.id}:$day")!!.payload)
        assertEquals(10L, payload.getLong("value"))
        assertFalse(payload.has("step_buckets"))
    }
}
