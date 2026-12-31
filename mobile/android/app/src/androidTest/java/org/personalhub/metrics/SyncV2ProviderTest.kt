package org.personalhub.metrics

import android.content.Context
import android.os.Build
import android.provider.DocumentsContract
import androidx.documentfile.provider.DocumentFile
import androidx.test.platform.app.InstrumentationRegistry
import java.util.Base64
import java.util.UUID
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test

/** No collector DB names or user grants; all provider documents are disposable. */
class SyncV2ProviderTest {
    private lateinit var context: Context
    private val authority = "org.personalhub.metrics.test.sync.documents"
    private lateinit var root: DocumentFile
    @Before fun emulatorOnly() {
        assumeTrue(Build.HARDWARE in setOf("ranchu", "goldfish"))
        context = InstrumentationRegistry.getInstrumentation().targetContext
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        automation.adoptShellPermissionIdentity("android.permission.MANAGE_DOCUMENTS")
        try { context.contentResolver.call(authority, "sync-test-reset", null, null) }
        finally { automation.dropShellPermissionIdentity() }
        root = requireNotNull(DocumentFile.fromTreeUri(context, DocumentsContract.buildTreeDocumentUri(authority, "root")))
    }
    private fun schema(name: String) = SyncV2Schema(SyncV2Wire.parse(context.assets.open(name).use { it.readBytes() }))
    private fun store() = SyncV2Store(context, UUID.randomUUID().toString().replace("-", ""))
    @Test fun resumablePrefixUsesRealSeekDescriptorAndDivergenceNeverTruncates() {
        val budget = SyncV2Budget { true }; val files = SyncV2Documents(context, root, budget)
        val id = "f".repeat(32); val bucket = requireNotNull(files.directory(root, id.take(2), true))
        val document = requireNotNull(DocumentsContract.createDocument(context.contentResolver, bucket.uri, "application/octet-stream", "$id.object"))
        val expected = ByteArray(1024 * 1024) { (it * 17 + 3).toByte() }
        requireNotNull(context.contentResolver.openOutputStream(document, "w")).use { it.write(expected, 0, 1024) }
        files.create(id, expected)
        assertArrayEquals(expected, files.read(id))
        val different = expected.copyOf().apply { this[0] = 0 }
        assertTrue(runCatching { files.create(id, different) }.isFailure)
        assertArrayEquals(expected, files.read(id))
        val before = requireNotNull(context.contentResolver.call(authority, "sync-test-stats", null, null)).getLong("queries")
        val paused = SyncV2Documents(context, root, SyncV2Budget { false })
        assertTrue(runCatching { paused.read(id) }.isFailure)
        assertEquals(before, requireNotNull(context.contentResolver.call(authority, "sync-test-stats", null, null)).getLong("queries"))
    }
    @Test fun phoneCheckpointActivationKeepsRecorderOriginalsAndNeverReseedsOldUnsentHistory() {
        val fixture = SyncV2Wire.parse(context.assets.open("sync-v2-history.fixture.json").use { it.readBytes() })
        val budget = SyncV2Budget { true }; val folders = SyncV2Documents(context, root, budget)
        val directory = requireNotNull(folders.directory(root, ".personal-hub-sync-v2", true))
        val files = fixture.getJSONArray("files")
        for(i in 0 until files.length()) {
            val item = files.getJSONObject(i); var target = directory; val path = item.getJSONArray("path")
            for(n in 0 until path.length()) target = requireNotNull(folders.directory(target, path.getString(n), true))
            SyncV2Documents(context, target, budget).create(item.getString("object_id"), Base64.getDecoder().decode(item.getString("content")))
        }
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE); val saved = prefs.all.toMap()
        val databases = context.databaseList().toSet(); var source: SyncV2Sources.Source? = null
        try {
            prefs.edit().clear().putBoolean("folder_sync_configured", true).putBoolean("folder_sync_v2", true)
                .putString("folder_sync_generation", UUID.randomUUID().toString()).putString("folder_sync_v2_profile", fixture.getString("profile_id"))
                .putBoolean("folder_share_steps", true).putBoolean("folder_receive_steps", true).commit()
            val config = FolderSettings(root.uri, null, "5".repeat(32))
            val base = SyncV2Wire.hash((root.uri.toString() + "/" + fixture.getString("profile_id") + "/" + config.deviceId).toByteArray()).take(24)
            prefs.edit().putString("folder_sync_v2_context", base).commit()
            SyncV2Store(context, base).use { it.state("incarnation", "a".repeat(32)) }
            source = SyncV2Sources.open(context).single { it.name == "health-steps" }
            SyncV2NativeCapture.configure(source.db, "steps", true, contextId=base, origin=source.origin)
            val record = JSONObject().put("record_id", "steps:UTC:2001-01-01").put("metric_id", "steps").put("revision", 1)
                .put("value", 20).put("unit", "count").put("start", "2001-01-01T00:00:00Z").put("end", "2001-01-02T00:00:00Z").put("timezone", "UTC").put("reporting_date", "2001-01-01")
            source.db.execSQL("INSERT INTO readings VALUES(?,?,1,1)", arrayOf("steps:UTC:2001-01-01", record.toString()))
            val nativeCount = source.db.query("SELECT count(*) FROM readings").use { it.moveToFirst(); it.getInt(0) }
            assertTrue(PhoneSyncRejoin.run(context, config, "prepare").contains("verified privately"))
            assertTrue(PhoneSyncRejoin.run(context, config, "activate").contains("new writer incarnation"))
            val active = requireNotNull(prefs.getString("folder_sync_v2_context", null))
            assertNotEquals(base, active)
            assertEquals(nativeCount, source.db.query("SELECT count(*) FROM readings").use { it.moveToFirst(); it.getInt(0) })
            assertTrue(SyncV2NativeCapture.page(source.db).isEmpty())
            assertTrue(source.db.query("SELECT count(*) FROM hub_v2_capture_quarantine").use { it.moveToFirst(); it.getInt(0) } > 0)
            assertFalse(prefs.getBoolean("folder_sync_automatic", true))
            assertTrue(context.getDatabasePath("personal-hub-sync-v2-$base.db").isFile)
            PhoneIncrementalSync.run(context, root.uri, null, config.deviceId, false)
            SyncV2Store(context, active).use { store ->
                assertEquals(0, store.readableDatabase.rawQuery("SELECT COALESCE(sum(local_sequence),0) FROM streams WHERE json_extract(identity_json,'$.collection')='measurements'", null).use { it.moveToFirst(); it.getInt(0) })
            }
        } finally {
            source?.let { it.db.execSQL("DELETE FROM readings WHERE recordId='steps:UTC:2001-01-01'"); SyncV2NativeCapture.configure(it.db, "steps", false) }
            val edit = prefs.edit().clear()
            for((key,value) in saved) when(value) {
                is String -> edit.putString(key,value); is Boolean -> edit.putBoolean(key,value); is Int -> edit.putInt(key,value)
                is Long -> edit.putLong(key,value); is Float -> edit.putFloat(key,value)
                is Set<*> -> edit.putStringSet(key,value.filterIsInstance<String>().toSet())
            }
            edit.commit()
            context.databaseList().filter { it !in databases && it.startsWith("personal-hub-sync-v2-") && it.endsWith(".db") }.forEach { context.deleteDatabase(it) }
        }
    }
    @Test fun sealedPythonReplicaReplaysSupportedHistoryWithoutOriginalPublicationFiles() {
        val fixture = SyncV2Wire.parse(context.assets.open("sync-v2-history.fixture.json").use { it.readBytes() })
        val budget = SyncV2Budget { true }; val folders = SyncV2Documents(context, root, budget)
        val files = fixture.getJSONArray("files")
        for(i in 0 until files.length()) {
            val item = files.getJSONObject(i); val path = item.getJSONArray("path")
            var directory = root
            for(n in 0 until path.length()) directory = requireNotNull(folders.directory(directory, path.getString(n), true))
            SyncV2Documents(context, directory, budget).create(item.getString("object_id"), Base64.getDecoder().decode(item.getString("content")))
        }
        val originals = SyncV2Documents(context, requireNotNull(folders.directory(root, "objects", true)), budget)
        val journal = store(); val name = journal.databaseName
        try {
            val protocol = schema("sync-v2.schema.json")
            val recovery = SyncV2Recovery(context, root, budget, protocol, fixture.getString("profile_id"), null, journal)
            val receiver = SyncV2Receiver(journal, protocol, schema("sync-v2-native.schema.json"), "5".repeat(32), "6".repeat(32), null, budget)
            val streams = fixture.getJSONArray("streams")
            val approved = setOf("metric_definitions", "metric_sources", "measurements")
            for(i in 0 until streams.length()) {
                val stream = streams.getJSONObject(i)
                if(stream.getString("collection") !in approved) {
                    assertTrue(runCatching { receiver.stage(stream, originals, recovery) }.isFailure)
                    assertEquals(0, journal.cursor(stream).getLong("last_sequence")); continue
                }
                assertTrue(receiver.stage(stream, originals, recovery))
                assertEquals(1, receiver.applyOne(approved))
                assertFalse(receiver.stage(stream, originals, recovery))
            }
            assertEquals(3, journal.readableDatabase.rawQuery("SELECT count(*) FROM received", null).use { it.moveToFirst(); it.getInt(0) })
            assertEquals(3, journal.readableDatabase.rawQuery("SELECT count(*) FROM ack_outbox", null).use { it.moveToFirst(); it.getInt(0) })
            assertEquals(20.0, journal.readableDatabase.rawQuery("SELECT operation_json FROM history WHERE collection='measurements'", null).use {
                it.moveToFirst(); JSONObject(it.getString(0)).getJSONObject("payload").getJSONObject("data").getDouble("value")
            }, 0.0)
            val candidate = store(); val candidateName = candidate.databaseName
            try {
                val pinned = SyncV2Recovery(context, root, budget, protocol, fixture.getString("profile_id"), null, candidate)
                val boundaries = pinned.pin(pinned.manifests().first()).filter { it.getString("collection") in approved }.associateBy { SyncV2Wire.stream(it) }
                val readonly = object : SyncV2ObjectReader {
                    override fun read(id: String, limit: Int) = pinned.read("objects", id, limit)
                }
                val replay = SyncV2Receiver(candidate, protocol, schema("sync-v2-native.schema.json"), "7".repeat(32), "8".repeat(32), null, budget, checkpoint=boundaries, acknowledge=false)
                for(cursor in boundaries.values) while(replay.stage(SyncV2Wire.identity(cursor), readonly)) { }
                while(replay.applyOne(approved) > 0) { }
                assertTrue(boundaries.values.all { SyncV2Wire.canonical(candidate.cursor(it)) == SyncV2Wire.canonical(it) })
                assertEquals(3, candidate.readableDatabase.rawQuery("SELECT count(*) FROM history", null).use { it.moveToFirst(); it.getInt(0) })
                for(table in listOf("ack_outbox", "outbox")) assertEquals(0, candidate.readableDatabase.rawQuery("SELECT count(*) FROM $table", null).use { it.moveToFirst(); it.getInt(0) })
            } finally { candidate.close(); context.deleteDatabase(candidateName) }
        } finally { journal.close(); context.deleteDatabase(name) }
    }
}
