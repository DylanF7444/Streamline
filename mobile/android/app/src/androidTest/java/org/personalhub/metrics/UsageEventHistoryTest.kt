package org.personalhub.metrics

import android.content.Context
import android.os.Build
import androidx.room.Room
import androidx.test.platform.app.InstrumentationRegistry
import java.time.Instant
import java.util.UUID
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test

/** In-memory recorder databases on an emulator; never a person's own history. */
class UsageEventHistoryTest {
    private lateinit var context: Context
    private val start = Instant.parse("2026-12-30T14:59:00Z").toEpochMilli()

    @Before
    fun emulatorOnly() {
        assumeTrue(Build.HARDWARE in setOf("ranchu", "goldfish"))
        context = InstrumentationRegistry.getInstrumentation().targetContext
    }

    private class FakeAccess(var signals: List<UsageSignal> = emptyList()) : ScreenTimeAccess {
        override fun granted() = true

        override fun events(start: Long, end: Long) = signals.filter { it.at in start until end }

        override fun ignored() = setOf("test.home")
    }

    private fun run(block: suspend (ScreenTimeDatabase, UsageEventDatabase, FakeAccess) -> Unit) =
        runBlocking<Unit>(Dispatchers.IO) {
            val usage = Room.inMemoryDatabaseBuilder(context, ScreenTimeDatabase::class.java).build()
            val events =
                Room.inMemoryDatabaseBuilder(context, UsageEventDatabase::class.java)
                    .addCallback(SyncV2NativeCapture.callback("events"))
                    .build()
            try {
                block(usage, events, FakeAccess())
            } finally {
                usage.close()
                events.close()
            }
        }

    private fun at(seconds: Long, kind: UsageKind, app: String? = null) =
        UsageSignal(start + seconds * 1000, kind, app, app?.let { "Main" })

    private suspend fun saved(database: UsageEventDatabase) =
        database.events().page(0).map { JSONObject(it.payload) }

    @Test
    fun recordsAcrossHoursPausesAndClears() = run { usage, events, access ->
        val history = ScreenTimeHistory(context, access, usage, events)
        access.signals =
            listOf(
                at(10, UsageKind.RESUME, "test.reader"),
                at(20, UsageKind.SCREEN_OFF),
                at(21, UsageKind.LOCK),
                at(70, UsageKind.SCREEN_ON),
                at(71, UsageKind.UNLOCK),
                at(72, UsageKind.RESUME, "test.home"),
                at(80, UsageKind.RESUME, "test.maps"),
                at(200, UsageKind.RESUME, "test.reader"),
            )
        history.enable(start)
        history.collect(start + 60_000)
        history.collect(start + 105_000)
        val (first, second) = saved(events)
        assertEquals("2026-12-30T14:00:00Z", first.getString("hour"))
        assertEquals(listOf("test.reader"), UsageEventWire.switches(first).map { it.app })
        assertEquals(listOf(11_000L), UsageEventWire.unlocks(second))
        assertEquals(listOf(AppSwitch(20_000, "test.maps")), UsageEventWire.switches(second))
        history.pause(start + 150_000)
        history.enable(start + 300_000) // The switch while paused is never recorded.
        history.collect(start + 400_000)
        assertEquals(2, saved(events).last().getInt("revision"))
        history.clear(start + 400_000)
        assertTrue(saved(events).isEmpty())
        assertNull(events.events().state())
    }

    @Test
    fun retryAfterScreenTimeFailsToSaveDoesNotCountTwice() = run { usage, events, access ->
        val history = ScreenTimeHistory(context, access, usage, events)
        access.signals = listOf(at(10, UsageKind.RESUME, "test.reader"))
        history.enable(start)
        val before = requireNotNull(usage.usage().state())
        history.collect(start + 40_000)
        // As if the app stopped between the two commits.
        usage.usage().state(before)
        access.signals += at(45, UsageKind.RESUME, "test.maps")
        history.collect(start + 60_000)
        assertEquals(
            listOf("test.reader", "test.maps"),
            UsageEventWire.switches(saved(events).single()).map { it.app },
        )
    }

    @Test
    fun phonesAlreadyRecordingScreenTimeStartFromTheirCurrentApp() = run { usage, events, access ->
        usage.usage().state(
            UsageState(enabled = true, cursorAt = start, app = "test.reader", activity = "Main", zone = "UTC")
        )
        access.signals =
            listOf(at(5, UsageKind.RESUME, "test.reader"), at(9, UsageKind.RESUME, "test.maps"))
        ScreenTimeHistory(context, access, usage, events).collect(start + 30_000)
        assertEquals(
            listOf("test.maps"),
            UsageEventWire.switches(saved(events).single()).map { it.app },
        )
    }

    @Test
    fun longGapsStartFreshAndOldHoursAreRemoved() = run { usage, events, access ->
        val history = ScreenTimeHistory(context, access, usage, events)
        access.signals = listOf(at(10, UsageKind.RESUME, "test.reader"))
        history.enable(start)
        history.collect(start + 30_000)
        val later = start + 40L * 86_400_000
        access.signals = listOf(UsageSignal(later - 10_000, UsageKind.RESUME, "test.maps", "Main"))
        history.collect(later)
        assertTrue(saved(events).isEmpty())
        assertEquals("test.maps", events.events().state()?.last)
    }

    @Test
    fun sharingPublishesGrowthOnceAndStopsForARemovedPhone() = run { usage, events, access ->
        val history = ScreenTimeHistory(context, access, usage, events)
        val db = events.openHelper.writableDatabase
        val phone = StepProfile.phoneSource(context)
        val source = SyncV2Sources.Source("usage-events", "events", "usage_events", phone, db, "usage")
        val schema =
            SyncV2Schema(
                SyncV2Wire.parse(context.assets.open("sync-v2-native.schema.json").use { it.readBytes() })
            )
        val store = SyncV2Store(context, UUID.randomUUID().toString().replace("-", ""))
        val path = store.databaseName
        fun identity(collection: String) =
            JSONObject()
                .put("profile_id", "synthetic-mobile")
                .put("device_id", "b".repeat(32))
                .put("incarnation_id", "c".repeat(32))
                .put("collection", collection)
        fun operations() =
            store.readableDatabase
                .rawQuery("SELECT operation_json FROM operations ORDER BY sequence", null)
                .use { rows -> buildList { while (rows.moveToNext()) add(JSONObject(rows.getString(0))) } }
        fun bridge() =
            assertEquals(
                0,
                SyncV2Sources.bridgePage(
                    context, source, SyncV2NativeCapture.page(db), identity("usage_events"), store, schema::history,
                ) {},
            )
        try {
            access.signals = listOf(at(10, UsageKind.RESUME, "test.reader"))
            history.enable(start)
            history.collect(start + 30_000)
            assertTrue(SyncV2NativeCapture.page(db).isEmpty()) // Nothing leaves before sharing is on.
            SyncV2NativeCapture.configure(db, "events", true)
            bridge()
            access.signals += at(32, UsageKind.RESUME, "test.maps")
            history.collect(start + 45_000)
            bridge()
            history.collect(start + 50_000)
            assertTrue(SyncV2NativeCapture.page(db).isEmpty())
            assertEquals(listOf(1, 2), operations().map { it.getInt("source_revision") })
            assertEquals(1, operations().map { it.getString("record_id") }.toSet().size)
            val removed = PhoneFolderSnapshot.sourceRecord(phone, "Android phone", "UTC")
            store.appendLocal(identity("metric_sources"), removed)
            store.writableDatabase.execSQL(
                "UPDATE operations SET operation_json=replace(operation_json,'\"kind\":\"upsert\"','\"kind\":\"delete\"') WHERE operation_json LIKE '%\"collection\":\"metric_sources\"%'"
            )
            val before = operations().size
            access.signals += at(48, UsageKind.RESUME, "test.reader")
            history.collect(start + 60_000)
            bridge()
            assertEquals(before, operations().size)
        } finally {
            store.close()
            context.deleteDatabase(path)
        }
    }

    @Test
    fun homeAppsArePassedOverButSettingsIsNot() {
        val ignored = PassedOverScreens.find(context)
        assertTrue("com.android.systemui" in ignored && ignored.size > 5)
        assertFalse("com.android.settings" in ignored)
        assertFalse(context.packageName in ignored)
    }
}
