package org.personalhub.metrics

import android.content.Context
import android.os.Build
import androidx.sqlite.db.SupportSQLiteDatabase
import androidx.sqlite.db.SupportSQLiteOpenHelper
import androidx.sqlite.db.framework.FrameworkSQLiteOpenHelperFactory
import androidx.test.platform.app.InstrumentationRegistry
import java.util.UUID
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test

/** Dedicated emulator-only fixtures; never opens the collector's production database names. */
class SyncV2NativeTest {
    private lateinit var context: Context
    @Before fun emulatorOnly() {
        assumeTrue(Build.HARDWARE in setOf("ranchu", "goldfish"))
        context = InstrumentationRegistry.getInstrumentation().targetContext
    }
    private fun identity(collection: String) = JSONObject().put("profile_id", "synthetic-mobile")
        .put("device_id", "b".repeat(32)).put("incarnation_id", "c".repeat(32)).put("collection", collection)
    private fun store() = SyncV2Store(context, UUID.randomUUID().toString().replace("-", ""))
    private fun schema(name: String) = SyncV2Schema(SyncV2Wire.parse(context.assets.open(name).use { it.readBytes() }))
    private fun operation(record: JSONObject, sequence: Long = 1): JSONObject {
        val data = record.getJSONObject("payload").getJSONObject("data")
        return identity(record.getString("collection")).put("sequence", sequence).put("kind", "upsert")
            .put("record_id", record.getString("record_id")).put("updated_at", record.getString("updated_at"))
            .put("payload", record.get("payload")).put("parents", JSONArray()).put("family_id", JSONObject.NULL)
            .put("source_revision", if(data.has("revision")) data.get("revision") else JSONObject.NULL)
    }
    private fun stage(store: SyncV2Store, operations: List<JSONObject>) {
        val first = operations.first(); val last = operations.last(); val id = SyncV2Wire.randomId()
        val cursor = SyncV2Wire.identity(first).put("last_sequence", last.getLong("sequence")).put("commit_id", id)
        val text = SyncV2Wire.canonical(JSONArray(operations))
        store.writableDatabase.execSQL("INSERT INTO inbox(commit_id,sid,previous_sequence,last_sequence,cursor_json,operations_json,byte_count) VALUES(?,?,?,?,?,?,?)",
            arrayOf<Any>(id, SyncV2Wire.stream(first), first.getLong("sequence") - 1, last.getLong("sequence"), SyncV2Wire.canonical(cursor), text, text.toByteArray().size))
    }
    private fun receiver(store: SyncV2Store) = SyncV2Receiver(store, schema("sync-v2.schema.json"), schema("sync-v2-native.schema.json"), "a".repeat(32), "d".repeat(32), null, SyncV2Budget { true })
    private fun readings(): SupportSQLiteOpenHelper = FrameworkSQLiteOpenHelperFactory().create(
        SupportSQLiteOpenHelper.Configuration.builder(context).name(null).callback(object : SupportSQLiteOpenHelper.Callback(1) {
            override fun onCreate(db: SupportSQLiteDatabase) {
                db.execSQL("CREATE TABLE readings(recordId TEXT PRIMARY KEY,payload TEXT NOT NULL,revision INTEGER NOT NULL,pending INTEGER NOT NULL)")
                SyncV2NativeCapture.install(db, "steps")
            }
            override fun onUpgrade(db: SupportSQLiteDatabase, oldVersion: Int, newVersion: Int) = error("Unexpected fixture migration")
        }).build())
    private fun count(store: SyncV2Store, table: String) = store.readableDatabase.rawQuery("SELECT count(*) FROM $table", null).use { it.moveToFirst(); it.getInt(0) }

    @Test fun nativeObservationAndCaptureRollbackTogetherAndSeedExceedsLegacyLimit() {
        readings().use { helper ->
            val db = helper.writableDatabase
            db.execSQL("WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<50001) INSERT INTO readings(recordId,payload,revision,pending) SELECT 'synthetic-'||i,'{}',1,1 FROM n")
            SyncV2NativeCapture.configure(db, "steps", true)
            assertEquals(50001, db.query("SELECT count(*) FROM hub_v2_capture").use { it.moveToFirst(); it.getInt(0) })
            db.beginTransaction()
            try { db.execSQL("INSERT INTO readings VALUES('rollback','{}',1,1)") } finally { db.endTransaction() }
            assertEquals(0, db.query("SELECT count(*) FROM readings WHERE recordId='rollback'").use { it.moveToFirst(); it.getInt(0) })
            assertEquals(50001, db.query("SELECT count(*) FROM hub_v2_capture").use { it.moveToFirst(); it.getInt(0) })
            assertEquals(128, SyncV2NativeCapture.page(db).size)
        }
    }
    @Test fun rawQueueQuotaStopsCaptureWithReseedStateAndKeepsNativeCollectionWorking() {
        readings().use { helper ->
            val db = helper.writableDatabase
            SyncV2NativeCapture.configure(db, "steps", true)
            db.execSQL("UPDATE hub_v2_capture_control SET max_rows=1 WHERE id=1")
            db.execSQL("INSERT INTO readings VALUES('first','{}',1,1)")
            db.execSQL("INSERT INTO readings VALUES('second','{}',1,1)")
            assertEquals(2, db.query("SELECT count(*) FROM readings").use { it.moveToFirst(); it.getInt(0) })
            assertEquals(1, SyncV2NativeCapture.page(db).size)
            assertTrue(SyncV2NativeCapture.waitingForReseed(db))
            val raw = SyncV2NativeCapture.page(db).single()
            SyncV2NativeCapture.consumed(db, raw.id)
            db.execSQL("UPDATE hub_v2_capture_control SET max_rows=2 WHERE id=1")
            SyncV2NativeCapture.configure(db, "steps", true)
            assertFalse(SyncV2NativeCapture.waitingForReseed(db))
            assertEquals(2, SyncV2NativeCapture.page(db).size)
            assertEquals(2, db.query("SELECT raw_count FROM hub_v2_capture_control WHERE id=1").use { it.moveToFirst(); it.getInt(0) })
        }
    }
    @Test fun centralBridgeDeduplicatesAnInterruptedNativeAcknowledgementAndKeepsExactOutboxBytes() {
        val journal = store(); val path = journal.databaseName
        try {
            val record = PhoneFolderSnapshot.definitionRecord()
            assertTrue(journal.appendLocal(identity("metric_definitions"), record, "synthetic", 1))
            assertFalse(journal.appendLocal(identity("metric_definitions"), record, "synthetic", 1))
            assertEquals(1, count(journal, "operations"))
            assertTrue(journal.prepare(identity("metric_definitions"), null, schema("sync-v2-native.schema.json")::history))
            val before = requireNotNull(journal.pending(identity("metric_definitions")))
            journal.close()
            SyncV2Store(context, path.removePrefix("personal-hub-sync-v2-").removeSuffix(".db")).use { reopened ->
                val after = requireNotNull(reopened.pending(identity("metric_definitions")))
                assertEquals(before.id, after.id); assertArrayEquals(before.commit, after.commit); assertArrayEquals(before.index, after.index)
            }
        } finally { journal.close(); context.deleteDatabase(path) }
    }
    @Test fun nativeIdReuseWithDifferentContentAfterRestoreDoesNotDropTheNewMutation() {
        val journal = store(); val name = journal.databaseName
        try {
            val stream = identity("metric_sources")
            assertTrue(journal.appendLocal(stream, PhoneFolderSnapshot.sourceRecord("synthetic-phone", "Before native restore", "UTC"), "source", 1))
            assertTrue(journal.appendLocal(stream, PhoneFolderSnapshot.sourceRecord("synthetic-phone", "After native restore", "UTC"), "source", 1))
            assertEquals(2, count(journal, "operations"))
            assertEquals(2, count(journal, "native_receipts"))
        } finally { journal.close(); context.deleteDatabase(name) }
    }
    @Test fun invalidNativeImageIsQuarantinedWithoutRollingBackOrLosingAValidBridgeRow() {
        val journal = store(); val name = journal.databaseName
        try {
            readings().use { helper ->
                val db = helper.writableDatabase
                SyncV2NativeCapture.configure(db, "steps", true, contextId="a".repeat(24), origin="synthetic-phone")
                val data = JSONObject().put("record_id", "steps:UTC:2026-12-30").put("metric_id", "steps").put("revision", 1)
                    .put("value", 20).put("unit", "count").put("start", "2026-12-30T00:00:00Z").put("end", "2026-12-31T00:00:00Z").put("timezone", "UTC").put("reporting_date", "2026-12-30")
                db.execSQL("INSERT INTO readings VALUES('invalid','{}',1,1)")
                db.execSQL("INSERT INTO readings VALUES('valid',?,1,1)", arrayOf(data.toString()))
                val source = SyncV2Sources.Source("synthetic", "steps", "measurements", "synthetic-phone", db)
                val errors = SyncV2Sources.bridgePage(context, source, SyncV2NativeCapture.page(db), identity("measurements"), journal, schema("sync-v2-native.schema.json")::history) { }
                assertEquals(1, errors)
                assertEquals(1, count(journal, "operations")); assertEquals(1, count(journal, "native_receipts"))
                assertEquals(0, SyncV2NativeCapture.page(db).size)
                assertEquals(1, db.query("SELECT count(*) FROM hub_v2_capture_quarantine").use { it.moveToFirst(); it.getInt(0) })
                assertEquals(2, db.query("SELECT count(*) FROM readings").use { it.moveToFirst(); it.getInt(0) })
            }
        } finally { journal.close(); context.deleteDatabase(name) }
    }
    @Test fun usageGenerationIsCapturedAtMutationAndOldFolderQueuesStayQuarantined() {
        val helper = FrameworkSQLiteOpenHelperFactory().create(SupportSQLiteOpenHelper.Configuration.builder(context).name(null)
            .callback(object : SupportSQLiteOpenHelper.Callback(1) {
                override fun onCreate(db: SupportSQLiteDatabase) {
                    db.execSQL("CREATE TABLE app_usage(day TEXT,app TEXT,durationMillis INTEGER,timezone TEXT,PRIMARY KEY(day,app,timezone))")
                    db.execSQL("CREATE TABLE usage_intervals(day TEXT,app TEXT,start INTEGER,end INTEGER,zone TEXT)")
                    SyncV2NativeCapture.install(db, "usage")
                }
                override fun onUpgrade(db: SupportSQLiteDatabase, oldVersion: Int, newVersion: Int) = error("Unexpected fixture migration")
            }).build())
        helper.use {
            val db = it.writableDatabase
            val first = "00000000-0000-4000-8000-000000000001"; val second = "00000000-0000-4000-8000-000000000002"
            SyncV2NativeCapture.configure(db, "usage", true, contextId="a".repeat(24), origin="synthetic", generation=first)
            db.execSQL("INSERT INTO app_usage VALUES('2026-12-30','org.example.reader',1000,'UTC')")
            db.beginTransaction()
            try {
                SyncV2NativeCapture.rotateUsageGeneration(db, second)
                db.execSQL("DELETE FROM app_usage")
                db.execSQL("INSERT INTO app_usage VALUES('2026-12-30','org.example.reader',2000,'UTC')")
                db.setTransactionSuccessful()
            } finally { db.endTransaction() }
            assertEquals(setOf(first, second), SyncV2NativeCapture.page(db).map { JSONObject(it.payload).getString("generation") }.toSet())
            SyncV2NativeCapture.configure(db, "usage", false)
            assertEquals(2, SyncV2NativeCapture.page(db).size)
            SyncV2NativeCapture.configure(db, "usage", true, contextId="b".repeat(24), origin="synthetic", generation=second)
            assertEquals(1, SyncV2NativeCapture.page(db).size)
            assertEquals(2, db.query("SELECT count(*) FROM hub_v2_capture_quarantine WHERE context_id=?", arrayOf("a".repeat(24))).use { it.moveToFirst(); it.getInt(0) })
        }
    }
    @Test fun rejoinQuarantinesOldQueuesWithoutReseedingOrDeletingNativeOriginals() {
        readings().use { helper ->
            val db = helper.writableDatabase
            SyncV2NativeCapture.configure(db, "steps", true, contextId="a".repeat(24), origin="synthetic")
            db.execSQL("INSERT INTO readings VALUES('before','{}',1,1)")
            assertEquals(1, SyncV2NativeCapture.page(db).size)
            SyncV2NativeCapture.bindRejoined(db, "b".repeat(24), "synthetic", true)
            assertTrue(SyncV2NativeCapture.page(db).isEmpty())
            assertEquals(1, db.query("SELECT count(*) FROM readings").use { it.moveToFirst(); it.getInt(0) })
            assertEquals(1, db.query("SELECT count(*) FROM hub_v2_capture_quarantine").use { it.moveToFirst(); it.getInt(0) })
            db.execSQL("INSERT INTO readings VALUES('after','{}',1,1)")
            assertEquals(listOf("after"), SyncV2NativeCapture.page(db).map { it.key })
            SyncV2NativeCapture.bindRejoined(db, "b".repeat(24), "synthetic", true)
            assertEquals(listOf("after"), SyncV2NativeCapture.page(db).map { it.key })
        }
    }
    @Test fun receivedHistoryIsSeparateAndReceiptRollsBackWithInvalidNativeData() {
        val journal = store(); val name = journal.databaseName
        try {
            val receiver = receiver(journal)
            val approved = setOf("metric_definitions", "metric_sources", "measurements")
            stage(journal, listOf(operation(PhoneFolderSnapshot.definitionRecord())))
            assertEquals(1, receiver.applyOne(approved))
            stage(journal, listOf(operation(PhoneFolderSnapshot.sourceRecord("synthetic-phone", "Synthetic phone", "UTC"))))
            assertEquals(1, receiver.applyOne(approved))
            val data = JSONObject().put("record_id", "steps:UTC:2026-12-30").put("metric_id", "steps").put("revision", 2)
                .put("value", 20).put("unit", "count").put("start", "2026-12-30T00:00:00Z").put("end", "2026-12-31T00:00:00Z").put("timezone", "UTC").put("reporting_date", "2026-12-30")
            val record = PhoneFolderSnapshot.historyRecord("measurements", PhoneFolderSnapshot.identity("measurements", "synthetic-phone", data.getString("record_id")), "2026-12-30T12:00:00Z", "synthetic-phone", "synthetic-phone", data)
            stage(journal, listOf(operation(record)))
            assertEquals(1, receiver.applyOne(approved))
            assertEquals(3, count(journal, "received"))
            assertEquals(3, count(journal, "history"))
            val invalid = JSONObject(record.toString())
            invalid.getJSONObject("payload").getJSONObject("data").put("unit", "invalid-unit").put("revision", 3)
            stage(journal, listOf(operation(invalid, 2)))
            assertEquals(0, receiver.applyOne(approved))
            assertEquals(1, count(journal, "inbox"))
            assertEquals(3, count(journal, "received"))
            assertEquals(1, journal.cursor(identity("measurements")).getLong("last_sequence"))
            // The fixture never opened or inserted any native readings database.
        } finally { journal.close(); context.deleteDatabase(name) }
    }
}
