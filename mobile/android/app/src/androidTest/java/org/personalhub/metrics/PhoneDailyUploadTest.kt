package org.personalhub.metrics

import android.content.Context
import android.os.Build
import android.provider.DocumentsContract
import androidx.documentfile.provider.DocumentFile
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.time.LocalDate
import java.util.UUID
import java.util.zip.GZIPInputStream
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test

/** Emulator only, with a disposable document provider and restored preferences. */
class PhoneDailyUploadTest {
    private lateinit var context: Context
    private val authority = "org.personalhub.metrics.test.sync.documents"
    private lateinit var root: DocumentFile
    private val prefs get() = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
    private var saved = emptyMap<String, Any?>()
    private var databases = emptySet<String>()
    private var started = false
    private val device = "5".repeat(32); private val pc = "6".repeat(32); private val profile = "synthetic-upload"
    private val first = LocalDate.of(2027, 1, 1)

    @Before fun setUp() {
        assumeTrue(Build.HARDWARE in setOf("ranchu", "goldfish"))
        context = InstrumentationRegistry.getInstrumentation().targetContext
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        automation.adoptShellPermissionIdentity("android.permission.MANAGE_DOCUMENTS")
        try { context.contentResolver.call(authority, "sync-test-reset", null, null) } finally { automation.dropShellPermissionIdentity() }
        root = requireNotNull(DocumentFile.fromTreeUri(context, DocumentsContract.buildTreeDocumentUri(authority, "root")))
        saved = prefs.all.toMap(); databases = context.databaseList().toSet(); started = true
        prefs.edit().clear().putBoolean("folder_sync_configured", true).putBoolean("folder_sync_v2", true)
            .putBoolean("folder_upload_daily", true).putBoolean("folder_share_steps", true)
            .putString("folder_sync_generation", UUID.randomUUID().toString()).putString("folder_sync_v2_profile", profile).commit()
    }
    @After fun restore() {
        if(!started) return
        source().let { it.db.execSQL("DELETE FROM readings WHERE recordId LIKE 'steps:UTC:2001-%'"); SyncV2NativeCapture.configure(it.db, "steps", false) }
        val edit = prefs.edit().clear()
        for((key, value) in saved) when(value) {
            is String -> edit.putString(key, value); is Boolean -> edit.putBoolean(key, value); is Int -> edit.putInt(key, value)
            is Long -> edit.putLong(key, value); is Float -> edit.putFloat(key, value)
            is Set<*> -> edit.putStringSet(key, value.filterIsInstance<String>().toSet())
        }
        edit.commit()
        context.databaseList().filter { it !in databases && it.startsWith("personal-hub-sync-v2-") && it.endsWith(".db") }.forEach { context.deleteDatabase(it) }
    }
    private fun source() = SyncV2Sources.open(context).single { it.name == "health-steps" }
    private fun steps(day: Int, value: Int) {
        val date = "2001-01-%02d".format(day)
        val record = JSONObject().put("record_id", "steps:UTC:$date").put("metric_id", "steps").put("revision", 1)
            .put("value", value).put("unit", "count").put("start", "${date}T00:00:00Z").put("end", "2001-01-%02dT00:00:00Z".format(day + 1))
            .put("timezone", "UTC").put("reporting_date", date)
        source().db.execSQL("INSERT INTO readings VALUES(?,?,1,1)", arrayOf("steps:UTC:$date", record.toString()))
    }
    private fun run(day: LocalDate = first) = PhoneDailyUpload.run(context, root.uri, null, device, false, day)
    private fun files() = SyncV2Documents(context, requireNotNull(root.findFile("phone-uploads")), SyncV2Budget { true })
    private fun bytes(name: String) = context.contentResolver.openInputStream(files().entries().getValue(name).uri)!!.use { it.readBytes() }
    private fun lines(bytes: ByteArray) = GZIPInputStream(bytes.inputStream()).use { String(it.readBytes()) }.lines().filter { it.isNotEmpty() }
    private fun indexes(bytes: ByteArray) = lines(bytes).filter { it.startsWith("next ") }.map { it.split(" ")[1] }

    @Test fun eachRunGrowsOneFilePerDayAndReadsNothingFromThePc() {
        steps(1, 10)
        assertTrue(run().startsWith("Saved to this phone's upload file for 2027-01-01"))
        val name = files().entries().keys.single(); val one = bytes(name)
        assertTrue(name.matches(Regex("phone-2027-01-01-[a-f0-9]{32}\\.phub")))
        assertEquals(1, lines(one).count { it.startsWith("registry ") }); assertEquals(3, indexes(one).size)
        steps(2, 20); run()
        val two = bytes(name)
        assertArrayEquals(one, two.copyOf(one.size)); assertEquals(4, indexes(two).size)
        run(); assertArrayEquals(two, bytes(name))
        steps(3, 30); run(first.plusDays(1))
        assertArrayEquals(two, bytes(name))
        val next = name.replace("2027-01-01", "2027-01-02")
        assertEquals(setOf(name, next), files().entries().keys)
        assertEquals(1, indexes(bytes(next)).size); assertEquals(1, lines(bytes(next)).count { it.startsWith("registry ") })
        assertNull("upload-only sync never creates the shared folder", root.findFile(".personal-hub-sync-v2"))
        // For the desktop's own reader; see docs for the cross-check.
        val export = File(context.filesDir, "daily-upload-check").apply { mkdirs() }
        for(file in listOf(name, next)) File(export, file).writeBytes(bytes(file))
    }
    @Test fun cutShortMissingAndForeignLengthFilesAreRepaired() {
        steps(1, 10); run(); steps(2, 20); run()
        val name = files().entries().keys.single(); val whole = bytes(name)
        for(length in listOf(0, 7, whole.size - 5)) {
            context.contentResolver.openFileDescriptor(files().entries().getValue(name).uri, "rw")!!.use {
                java.io.FileOutputStream(it.fileDescriptor).channel.truncate(length.toLong())
            }
            run(); assertArrayEquals(whole, bytes(name))
        }
        DocumentsContract.deleteDocument(context.contentResolver, files().entries().getValue(name).uri)
        run(first.plusDays(1)); assertArrayEquals(whole, bytes(name))
        // Saved sections expire after 30 days; the file itself stays.
        run(first.plusDays(31)); run(first.plusDays(31))
        assertArrayEquals(whole, bytes(name))
        SyncV2Store(context, requireNotNull(prefs.getString("folder_sync_v2_context", null))).use { assertTrue(it.uploadDays().isEmpty()) }
    }
    @Test fun switchingResendsEverythingThePcHasNotConfirmed() {
        val folders = SyncV2Documents(context, root, SyncV2Budget { true })
        val v2 = requireNotNull(folders.directory(root, ".personal-hub-sync-v2", true))
        val peer = JSONObject().put("format", "personal-hub-sync-writer-v2").put("profile_id", profile).put("device_id", pc)
            .put("incarnation_id", "7".repeat(32)).put("receives", org.json.JSONArray(SyncV2Wire.registered.sorted()))
        SyncV2Documents(context, requireNotNull(folders.directory(v2, "registry", true)), SyncV2Budget { true })
            .create(SyncV2Wire.registrationId(peer), SyncV2Wire.encode(SyncV2Wire.bytes(peer), null))
        prefs.edit().putBoolean("folder_upload_daily", false).commit()
        steps(1, 10); PhoneIncrementalSync.run(context, root.uri, null, device, false)
        steps(2, 20); PhoneIncrementalSync.run(context, root.uri, null, device, false)
        // The emulator may hold earlier synthetic readings, so count from what was published.
        val published = SyncV2Store(context, requireNotNull(prefs.getString("folder_sync_v2_context", null))).use { store ->
            val (sid, last) = store.readableDatabase.rawQuery("SELECT sid,published_sequence FROM streams WHERE json_extract(identity_json,'$.collection')='measurements'", null)
                .use { assertTrue(it.moveToFirst()); it.getString(0) to it.getLong(1) }
            store.state("peer." + SyncV2Wire.hash(("$pc/" + "7".repeat(32) + "/$sid").toByteArray()), (last - 1).toString()); last
        }
        prefs.edit().putBoolean("folder_upload_daily", true).commit()
        steps(3, 30); run()
        val sent = lines(bytes(files().entries().keys.single())).filter { "personal-hub-sync-next-v2" in it }
            .map { JSONObject(it.split(" ", limit = 3)[2]).getJSONObject("payload") }.filter { it.getString("collection") == "measurements" }
        // The confirmed first publication is not repeated; the unconfirmed second one is.
        assertEquals(listOf(published - 1 to published, published to published + 1), sent.map { it.getLong("previous_sequence") to it.getLong("last_sequence") })
    }
    @Test fun anExistingJournalGainsTheUploadTableAndKeepsItsHistory() {
        val id = UUID.randomUUID().toString().replace("-", "").take(24)
        SyncV2Store(context, id).use {
            it.state("kept", "yes"); it.writableDatabase.execSQL("DROP TABLE upload_sections"); it.writableDatabase.version = 1
        }
        SyncV2Store(context, id).use { assertEquals("yes", it.state("kept")); assertTrue(it.uploadDays().isEmpty()) }
    }
}
