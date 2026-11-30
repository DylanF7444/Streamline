package org.personalhub.metrics

import androidx.room.Room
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
                history.pause(start + 90_000)
                history.collect(start + 185_000)
                assertEquals(90_000L, dao.day("2026-11-25").first().sumOf { it.durationMillis })
                history.enable(start + 200_000)
                history.collect(start + 265_000)
                assertEquals(150_000L, dao.day("2026-11-25").first().sumOf { it.durationMillis })
                history.clear(start + 300_000)
                assertFalse(dao.state()!!.enabled)
                assertTrue(dao.day("2026-11-25").first().isEmpty())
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
}
