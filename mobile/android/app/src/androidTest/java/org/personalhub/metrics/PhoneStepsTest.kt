package org.personalhub.metrics

import android.content.Context
import androidx.room.Room
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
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
                    .addMigrations(QueueDatabase.migration)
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
