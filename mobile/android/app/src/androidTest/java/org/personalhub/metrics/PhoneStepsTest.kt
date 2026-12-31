package org.personalhub.metrics

import android.content.Context
import androidx.room.Room
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.time.LocalDate
import java.time.Instant
import java.time.ZoneId
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PhoneStepsTest {
    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val dao = QueueDatabase.phone(context).readings()
    private val zone = ZoneId.of("America/Chicago")
    private val day = LocalDate.of(2026, 11, 1)

    private fun sample(count: Long, time: Long, boot: Int = 1) =
        CounterCheckpoint(counter = count, boot = boot, elapsedNanos = time)

    private suspend fun total(date: LocalDate): Long =
        JSONObject(dao.get("steps:${zone.id}:$date")!!.payload).getLong("value")

    @Before
    fun reset() =
        runBlocking<Unit>(Dispatchers.IO) {
            QueueDatabase.phone(context).clearAllTables()
            context
                .getSharedPreferences("metrics", Context.MODE_PRIVATE)
                .edit()
                .clear()
                .putString("source", "health-source")
                .putString("phone_source", "phone-source")
                .putString("timezone", zone.id)
                .putString("step_source", "phone")
                .commit()
        }

    @Test
    fun dailyRevisionsAndDstSurviveRetriesAndMidnight() =
        runBlocking<Unit>(Dispatchers.IO) {
            dao.recordCounter(sample(5000, 100), day, zone)
            dao.recordCounter(sample(5012, 200), day, zone)
            dao.recordCounter(sample(5012, 200), day, zone)
            assertEquals(12L, total(day))
            assertEquals(2L, dao.pending().single().revision)
            dao.recordCounter(sample(5015, 300), day.plusDays(1), zone)
            assertEquals(12L, total(day))
            assertEquals(3L, total(day.plusDays(1)))
            assertEquals(2, dao.pendingCount())
        }

    @Test
    fun pauseAndRebootDoNotInventSteps() =
        runBlocking<Unit>(Dispatchers.IO) {
            dao.recordCounter(sample(100, 100), day, zone)
            dao.recordCounter(sample(110, 200), day, zone)
            dao.recordCounter(sample(300, 300), day, zone, freshStart = true)
            dao.recordCounter(sample(305, 400), day, zone)
            dao.recordCounter(sample(1000, 100, boot = 2), day, zone)
            dao.recordCounter(sample(1003, 200, boot = 2), day, zone)
            assertEquals(18L, total(day))
        }

    @Test
    fun durableCheckpointAndQueueSurviveDatabaseReopen() =
        runBlocking<Unit>(Dispatchers.IO) {
            val name = "phone-counter-reopen-test.db"
            context.deleteDatabase(name)
            try {
                Room.databaseBuilder(context, QueueDatabase::class.java, name).build().also { db ->
                    db.readings().recordCounter(sample(5000, 100), day, zone)
                    db.close()
                }
                Room.databaseBuilder(context, QueueDatabase::class.java, name).build().also { db ->
                    db.readings().recordCounter(sample(5010, 200), day, zone)
                    assertEquals(
                        10L,
                        JSONObject(db.readings().pending().single().payload).getLong("value"),
                    )
                    db.close()
                }
            } finally {
                context.deleteDatabase(name)
            }
        }

    @Test
    fun upgradeKeepsExistingHealthConnectReadings() =
        runBlocking<Unit>(Dispatchers.IO) {
            val name = "phone-counter-migration-test.db"
            context.deleteDatabase(name)
            try {
                android.database.sqlite.SQLiteDatabase.openOrCreateDatabase(
                        context.getDatabasePath(name),
                        null,
                    )
                    .use { old ->
                        old.execSQL(
                            "CREATE TABLE readings (recordId TEXT NOT NULL, payload TEXT NOT NULL, revision INTEGER NOT NULL, pending INTEGER NOT NULL, PRIMARY KEY(recordId))"
                        )
                        val payload = Wire.steps(day, zone, 42).toString()
                        old.execSQL(
                            "INSERT INTO readings VALUES (?, ?, 1, 1)",
                            arrayOf("steps:${zone.id}:$day", payload),
                        )
                        old.version = 1
                    }
                Room.databaseBuilder(context, QueueDatabase::class.java, name)
                    .addMigrations(QueueDatabase.migration, QueueDatabase.timingMigration)
                    .build()
                    .also { db ->
                        assertEquals(
                            42L,
                            JSONObject(db.readings().pending().single().payload).getLong("value"),
                        )
                        assertNull(db.readings().checkpoint())
                        db.close()
                    }
            } finally {
                context.deleteDatabase(name)
            }
        }

    @Test
    fun sensorTimingAndAcknowledgedRevisionsSurviveReopen() = runBlocking<Unit>(Dispatchers.IO) {
        val name = "phone-timed-counter-reopen-test.db"
        val at = day.atStartOfDay(zone).toInstant().plusSeconds(3600)
        context.deleteDatabase(name)
        try {
            Room.databaseBuilder(context, QueueDatabase::class.java, name).build().also { db ->
                val rows = db.readings()
                rows.recordCounter(sample(100, 0), day, zone, at = at)
                rows.recordCounter(sample(110, 10_000_000_000), day, zone, at = at.plusSeconds(10))
                val reading = rows.pending().single()
                rows.acknowledge(reading.recordId, reading.revision)
                db.close()
            }
            Room.databaseBuilder(context, QueueDatabase::class.java, name).build().also { db ->
                val rows = db.readings()
                assertEquals(at.plusSeconds(10).toString(), rows.checkpoint()!!.observedAt)
                rows.recordCounter(sample(115, 40_000_000_000), day, zone, at = at.plusSeconds(40))
                val reading = rows.pending().single()
                val payload = JSONObject(reading.payload)
                assertEquals(3L, reading.revision)
                assertEquals(15L, payload.getLong("value"))
                assertEquals(listOf(StepTimeBucket(at, at.plusSeconds(40), 15)), SensorStepBuckets.read(payload))
                rows.recordCounter(sample(115, 40_000_000_000), day, zone, at = at.plusSeconds(40))
                assertEquals(reading, rows.pending().single())
                db.close()
            }
        } finally { context.deleteDatabase(name) }
    }

    @Test
    fun midnightResumeRebootAndTimezoneChangesNeverInventIntervals() = runBlocking<Unit>(Dispatchers.IO) {
        val at = day.plusDays(1).atStartOfDay(zone).toInstant()
        suspend fun record(count: Long, seconds: Long, boot: Int = 1, fresh: Boolean = false) {
            val instant = at.plusSeconds(seconds)
            dao.recordCounter(sample(count, (seconds + 1000) * 1_000_000_000, boot),
                instant.atZone(zone).toLocalDate(), zone, fresh, instant)
        }
        record(100, -10)
        record(110, 10) // Straddles midnight: retained only in the following day total.
        record(115, 20)
        record(200, 30, fresh = true) // Pause gap is excluded, with a fresh baseline.
        record(203, 40)
        record(300, 50, boot = 2)
        record(307, 60, boot = 2)
        val payload = JSONObject(dao.get("steps:${zone.id}:${day.plusDays(1)}")!!.payload)
        assertEquals(25L, payload.getLong("value"))
        val buckets = SensorStepBuckets.read(payload)
        assertEquals(listOf(5L, 3L, 7L), buckets.map { it.count })
        assertEquals(listOf(10L, 30L, 50L), buckets.map { it.start.epochSecond - at.epochSecond })
        val newZone = ZoneId.of("UTC")
        val instant = at.plusSeconds(70)
        dao.recordCounter(sample(310, 1070_000_000_000, 2), instant.atZone(newZone).toLocalDate(), newZone, at = instant)
        val switched = JSONObject(dao.get("steps:UTC:${instant.atZone(newZone).toLocalDate()}")!!.payload)
        assertEquals(3L, switched.getLong("value"))
        assertFalse(switched.has("step_buckets"))
    }

    @Test
    fun versionTwoUpgradeKeepsTotalsIdentityAndCheckpointWithoutInventingOldTiming() = runBlocking<Unit>(Dispatchers.IO) {
        val name = "phone-counter-v2-migration-test.db"
        context.deleteDatabase(name)
        try {
            android.database.sqlite.SQLiteDatabase.openOrCreateDatabase(context.getDatabasePath(name), null).use { old ->
                old.execSQL("CREATE TABLE readings (recordId TEXT NOT NULL, payload TEXT NOT NULL, revision INTEGER NOT NULL, pending INTEGER NOT NULL, PRIMARY KEY(recordId))")
                old.execSQL("CREATE TABLE counter_checkpoint (id INTEGER NOT NULL, counter INTEGER NOT NULL, boot INTEGER NOT NULL, elapsedNanos INTEGER NOT NULL, PRIMARY KEY(id))")
                val payload = Wire.steps(day, zone, 42).put("revision", 7)
                old.execSQL("INSERT INTO readings VALUES (?, ?, 7, 0)", arrayOf(payload.getString("record_id"), payload.toString()))
                old.execSQL("INSERT INTO counter_checkpoint VALUES (1, 100, 1, 0)")
                old.version = 2
            }
            Room.databaseBuilder(context, QueueDatabase::class.java, name)
                .addMigrations(QueueDatabase.timingMigration).build().also { db ->
                    val rows = db.readings()
                    val at = day.atStartOfDay(zone).toInstant().plusSeconds(3600)
                    assertNull(rows.checkpoint()!!.observedAt)
                    assertEquals(0, rows.pendingCount())
                    rows.recordCounter(sample(110, 10_000_000_000), day, zone, at = at)
                    rows.recordCounter(sample(115, 20_000_000_000), day, zone, at = at.plusSeconds(10))
                    val reading = rows.pending().single()
                    val payload = JSONObject(reading.payload)
                    assertEquals(9L, reading.revision)
                    assertEquals(57L, payload.getLong("value"))
                    assertEquals(listOf(StepTimeBucket(at, at.plusSeconds(10), 5)), SensorStepBuckets.read(payload))
                    db.close()
                }
        } finally { context.deleteDatabase(name) }
    }

    @Test
    fun phoneTransferNeedsNoHealthPermissionAndNeverMergesHealthHistory() =
        runBlocking<Unit>(Dispatchers.IO) {
            dao.recordCounter(sample(100, 100), day, zone)
            dao.recordCounter(sample(110, 200), day, zone)
            context
                .getSharedPreferences("metrics", Context.MODE_PRIVATE)
                .edit()
                .putString("mode", "lan")
                .commit()
            val deniedHealth =
                object : StepAccess {
                    override suspend fun requireAccess(background: Boolean) {
                        error("Must not read Health Connect")
                    }

                    override suspend fun total(day: LocalDate, zone: ZoneId): Long? =
                        error("Must not read Health Connect")
                }
            Collector(context, deniedHealth, day) { source, records ->
                    assertEquals("phone-source", source)
                    assertEquals(10L, JSONObject(records.single().payload).getLong("value"))
                }
                .run(background = true)
            assertEquals(0, dao.pendingCount())
            assertEquals(10L, total(day))
            context
                .getSharedPreferences("metrics", Context.MODE_PRIVATE)
                .edit()
                .putString("step_source", "health")
                .commit()
            assertEquals("health-source", StepProfile.source(context))
            assertNotSame(StepProfile.database(context), QueueDatabase.phone(context))
        }
}
