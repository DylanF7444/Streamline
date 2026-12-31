package org.personalhub.metrics

import android.database.sqlite.SQLiteDatabase
import androidx.room.Room
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.util.UUID
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class TravelStorageTest {
    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val now = 1795543200000L
    private suspend fun LocationDatabase.useDatabase(block: suspend (LocationDatabase) -> Unit) {
        try { block(this) } finally { close() }
    }
    private fun point(at: Long = now) = UUID.randomUUID().toString().let { id ->
        val fix = LocationFix(41.88, -87.63, 10.0, at, 1_000_000_000)
        LocationPoint(id, at, LocationFilter.payload(fix, UUID.randomUUID().toString(), "UTC", id).toString())
    }

    @Test fun upgradePreservesPayloadsAcknowledgmentsAndOldCapacityNoLongerStopsWrites() =
        runBlocking<Unit>(Dispatchers.IO) {
            val name = "travel-upgrade-test.db"
            context.deleteDatabase(name)
            val original = point()
            try {
                SQLiteDatabase.openOrCreateDatabase(context.getDatabasePath(name), null).use { old ->
                    old.execSQL("CREATE TABLE locations (id TEXT NOT NULL PRIMARY KEY, capturedAt INTEGER NOT NULL, payload TEXT NOT NULL, pending INTEGER NOT NULL)")
                    old.execSQL("INSERT INTO locations VALUES (?, ?, ?, 0)", arrayOf<Any>(original.id, now, original.payload))
                    old.version = 1
                }
                Room.databaseBuilder(context, LocationDatabase::class.java, name)
                    .addMigrations(LocationDatabase.MIGRATION_1_2).build().useDatabase { db ->
                        val dao = db.locations()
                        assertEquals(original.copy(pending = false), dao.lastPoint())
                        assertTrue(dao.pending().isEmpty())
                        // Populate beyond the old 100k cap using only deterministic local data.
                        db.openHelper.writableDatabase.execSQL("WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n WHERE x<100000) INSERT INTO locations SELECT 'test-'||x, ?, ?, 1 FROM n", arrayOf<Any>(now - 1000, original.payload))
                        assertEquals(100001, dao.count())
                        LocationWriter(dao).save(point(), now, 1_000_000_000) { Long.MAX_VALUE }
                        assertEquals(100002, dao.count())
                        assertEquals(original.payload, dao.page(100).first().payload)
                    }
            } finally { context.deleteDatabase(name) }
        }

    @Test fun capacityPreservesUntransferredRecordsAndExpiryMakesRoom() =
        runBlocking<Unit>(Dispatchers.IO) {
            Room.inMemoryDatabaseBuilder(context, LocationDatabase::class.java).build().useDatabase { db ->
                val dao = db.locations()
                val first = point(now - TravelStorage.RETENTION_MILLIS + 1000)
                dao.put(first)
                val writer = LocationWriter(dao, maxPoints = 2)
                writer.save(point(), now, 1_000_000_000) { Long.MAX_VALUE }
                try {
                    writer.save(point(), now, 2_000_000_000) { Long.MAX_VALUE }
                    fail("full storage must stop without discarding queued samples")
                } catch (_: TravelStorageUnavailable) { }
                assertEquals(2, dao.count())
                assertTrue(dao.pending().any { it.id == first.id })
                writer.save(point(now + 2000), now + 2000, 3_000_000_000) { Long.MAX_VALUE }
                assertEquals(2, dao.count())
                assertFalse(dao.pending().any { it.id == first.id })
            }
        }

    @Test fun lowDiskStopsSafelyAndMaintenanceDoesNotScanForEverySample() =
        runBlocking<Unit>(Dispatchers.IO) {
            Room.inMemoryDatabaseBuilder(context, LocationDatabase::class.java).build().useDatabase { db ->
                val dao = db.locations()
                dao.put(point())
                try {
                    LocationWriter(dao).save(point(), now, 1_000_000_000) { 0 }
                    fail("low disk must stop without inserting")
                } catch (_: TravelStorageUnavailable) { }
                assertEquals(1, dao.count())
                var checks = 0
                val writer = LocationWriter(dao)
                for (second in 0L..65L step 5) writer.save(point(now + second * 1000), now,
                    (second + 1) * 1_000_000_000) { checks++; Long.MAX_VALUE }
                assertEquals(2, checks)
                assertEquals(15, dao.count())
            }
        }
}
