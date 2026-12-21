package org.personalhub.metrics

import androidx.room.Room
import android.content.ContentValues
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.time.Instant
import java.util.UUID
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ScreenTimeHistoryTest {
    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val start = Instant.parse("2026-11-25T12:00:00Z").toEpochMilli()

    private suspend fun withDatabase(block: suspend (ScreenTimeDatabase) -> Unit) {
        val database = Room.inMemoryDatabaseBuilder(context, ScreenTimeDatabase::class.java).build()
        try {
            block(database)
        } finally {
            database.close()
        }
    }

    private class FakeAccess : ScreenTimeAccess {
        var allowed = true
        var calls = 0
        var fail = false
        var signals = emptyList<UsageSignal>()

        override fun granted() = allowed

        override fun events(start: Long, end: Long): List<UsageSignal> {
            calls++
            check(!fail)
            return signals.filter { it.at >= start && it.at < end }
        }
    }

    @Test
    fun reopeningDiskDatabasePreservesCheckpointAndTotals() =
        runBlocking<Unit>(Dispatchers.IO) {
            val name = "screen-time-test-${UUID.randomUUID()}.db"
            val access = FakeAccess()
            var db = Room.databaseBuilder(context, ScreenTimeDatabase::class.java, name).build()
            try {
                ScreenTimeHistory(context, access, db).enable(start)
                ScreenTimeHistory(context, access, db).collect(start + 65_000)
                db.close()
                db = Room.databaseBuilder(context, ScreenTimeDatabase::class.java, name).build()
                ScreenTimeHistory(context, access, db).collect(start + 125_000)
                assertEquals(
                    120_000L,
                    db.usage().day("2026-11-25").first().sumOf { it.durationMillis },
                )
            } finally {
                db.close()
                context.deleteDatabase(name)
            }
        }

    @Test
    fun pauseStillDisablesRecordingIfAndroidQueryFails() =
        runBlocking<Unit>(Dispatchers.IO) {
            withDatabase { db ->
                val access = FakeAccess()
                val history = ScreenTimeHistory(context, access, db)
                history.enable(start)
                access.fail = true
                try {
                    history.pause(start + 65_000)
                    fail("Fake failure")
                } catch (_: IllegalStateException) {}
                assertFalse(db.usage().state()!!.enabled)
                assertNull(db.usage().state()!!.app)
            }
        }

    @Test
    fun consentPauseResumeAndDeletionNeverImportEarlierUsage() =
        runBlocking<Unit>(Dispatchers.IO) {
            withDatabase { db ->
                val access = FakeAccess()
                val history = ScreenTimeHistory(context, access, db)
                val dao = db.usage()
                history.collect(start)
                assertEquals(0, access.calls)
                access.allowed = false
                try {
                    history.enable(start)
                    fail("Permission required")
                } catch (_: IllegalStateException) {}
                assertNull(dao.state())
                access.allowed = true
                history.enable(start)
                history.collect(start + 65_000)
                assertEquals(60_000L, dao.day("2026-11-25").first().sumOf { it.durationMillis })
                assertEquals(60_000L, dao.timeline("2026-11-25").first().sumOf { it.end - it.start })
                history.pause(start + 90_000)
                history.collect(start + 185_000)
                assertEquals(90_000L, dao.day("2026-11-25").first().sumOf { it.durationMillis })
                history.enable(start + 200_000)
                history.collect(start + 265_000)
                assertEquals(150_000L, dao.day("2026-11-25").first().sumOf { it.durationMillis })
                assertEquals(2, dao.timeline("2026-11-25").first().size)
                history.clear(start + 300_000)
                assertFalse(dao.state()!!.enabled)
                assertTrue(dao.day("2026-11-25").first().isEmpty())
                assertTrue(dao.timeline("2026-11-25").first().isEmpty())
                history.enable(start + 400_000)
                history.collect(start + 465_000)
                assertEquals(60_000L, dao.day("2026-11-25").first().sumOf { it.durationMillis })
            }
        }

    @Test
    fun revocationStopsCollectionAndRequiresAnotherEnable() =
        runBlocking<Unit>(Dispatchers.IO) {
            withDatabase { db ->
                val access = FakeAccess()
                val history = ScreenTimeHistory(context, access, db)
                history.enable(start)
                access.allowed = false
                history.collect(start + 65_000)
                assertFalse(db.usage().state()!!.enabled)
                assertEquals(0, access.calls)
                access.allowed = true
                history.collect(start + 125_000)
                assertEquals(0, access.calls)
            }
        }

    @Test
    fun retriesAreAtomicAndRestartDoesNotDuplicateTime() =
        runBlocking<Unit>(Dispatchers.IO) {
            withDatabase { db ->
                val access = FakeAccess()
                val history = ScreenTimeHistory(context, access, db)
                history.enable(start)
                access.fail = true
                try {
                    history.collect(start + 65_000)
                    fail("Fake failure")
                } catch (_: IllegalStateException) {}
                assertEquals(start, db.usage().state()!!.cursorAt)
                access.fail = false
                history.collect(start + 65_000)
                ScreenTimeHistory(context, access, db).collect(start + 65_000)
                assertEquals(
                    60_000L,
                    db.usage().day("2026-11-25").first().sumOf { it.durationMillis },
                )
                history.collect(start - 60_000)
                assertEquals(
                    60_000L,
                    db.usage().day("2026-11-25").first().sumOf { it.durationMillis },
                )
            }
        }

    @Test
    fun oldHistoryExpiresAndLongGapsNeverChargeStaleApp() =
        runBlocking<Unit>(Dispatchers.IO) {
            withDatabase { db ->
                val access = FakeAccess()
                val history = ScreenTimeHistory(context, access, db)
                db.usage().insert(AppUsage("2026-10-01", "test.old", 1000))
                history.enable(start)
                history.collect(start + 3 * 86_400_000L)
                assertTrue(db.usage().state()!!.gap)
                assertTrue(db.usage().day("2026-10-01").first().isEmpty())
                assertTrue(db.usage().day("2026-11-28").first().isEmpty())
            }
        }

    @Test
    fun reportingTimezoneChangesPreserveRowsAndUseNewDayBoundaries() =
        runBlocking<Unit>(Dispatchers.IO) {
            withDatabase { db ->
                val access = FakeAccess()
                val history = ScreenTimeHistory(context, access, db)
                val dao = db.usage()
                val midnight = Instant.parse("2026-11-25T23:58:00Z").toEpochMilli()
                history.changeTimezone("UTC", midnight)
                history.enable(midnight)
                access.signals =
                    listOf(
                        UsageSignal(
                            midnight + 1_000,
                            UsageKind.RESUME,
                            "org.example.reader",
                            "ReaderActivity",
                        )
                    )

                history.changeTimezone("America/Chicago", midnight + 4 * 60_000)
                assertEquals("America/Chicago", dao.state()!!.zone)
                assertTrue(dao.state()!!.enabled)
                history.pause(midnight + 5 * 60_000)

                val oldDay = dao.day("2026-11-25").first()
                val nextDay = dao.day("2026-11-26").first()
                assertEquals(
                    119_000L,
                    oldDay.single { it.app == "org.example.reader" && it.timezone == "UTC" }
                        .durationMillis,
                )
                assertEquals(
                    120_000L,
                    nextDay.single { it.app == "org.example.reader" }.durationMillis,
                )
                assertEquals(
                    60_000L,
                    oldDay.single {
                        it.app == "org.example.reader" && it.timezone == "America/Chicago"
                    }.durationMillis,
                )
            }
        }

    @Test
    fun schemaMigrationRetainsHistoryWithItsExistingTimezone() = runBlocking<Unit>(Dispatchers.IO) {
        val name = "screen-time-migration-${UUID.randomUUID()}.db"
        context.deleteDatabase(name)
        val legacy = context.openOrCreateDatabase(name, 0, null)
        legacy.execSQL(
            "CREATE TABLE app_usage (day TEXT NOT NULL, app TEXT NOT NULL, durationMillis INTEGER NOT NULL, PRIMARY KEY(day, app))"
        )
        legacy.execSQL(
            "CREATE TABLE usage_state (id INTEGER NOT NULL, enabled INTEGER NOT NULL, cursorAt INTEGER NOT NULL, app TEXT, activity TEXT, interactive INTEGER NOT NULL, unlocked INTEGER NOT NULL, zone TEXT NOT NULL, savedAt INTEGER NOT NULL, gap INTEGER NOT NULL, PRIMARY KEY(id))"
        )
        legacy.execSQL(
            "INSERT INTO app_usage (day, app, durationMillis) VALUES ('2026-11-25', 'org.example.reader', 240000)"
        )
        val state = ContentValues().apply {
            put("id", 1)
            put("enabled", 0)
            put("cursorAt", start)
            putNull("app")
            putNull("activity")
            put("interactive", 1)
            put("unlocked", 1)
            put("zone", "Asia/Ho_Chi_Minh")
            put("savedAt", start)
            put("gap", 0)
        }
        legacy.insertOrThrow("usage_state", null, state)
        legacy.version = 1
        legacy.close()

        val database =
            Room.databaseBuilder(context, ScreenTimeDatabase::class.java, name)
                .addMigrations(ScreenTimeDatabase.MIGRATION_1_2, ScreenTimeDatabase.MIGRATION_2_3)
                .build()
        try {
            val migrated = database.usage().day("2026-11-25").first().single()
            assertEquals(240_000L, migrated.durationMillis)
            assertEquals("Asia/Ho_Chi_Minh", migrated.timezone)
            assertTrue(database.usage().timeline("2026-11-25").first().isEmpty())
        } finally {
            database.close()
            context.deleteDatabase(name)
        }
    }
}
