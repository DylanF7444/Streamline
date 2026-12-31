package org.personalhub.metrics

import android.os.Build
import android.provider.DocumentsContract
import androidx.documentfile.provider.DocumentFile
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.CipherOutputStream
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import org.bouncycastle.crypto.generators.SCrypt
import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking

/** Large legacy shards must fit an ordinary Android heap; never run against user folders. */
class FolderUploadStorageTest {
    private fun root(): DocumentFile {
        assumeTrue(Build.HARDWARE in setOf("ranchu", "goldfish"))
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        val authority = "org.personalhub.metrics.test.sync.documents"
        instrumentation.uiAutomation.adoptShellPermissionIdentity("android.permission.MANAGE_DOCUMENTS")
        try { context.contentResolver.call(authority, "sync-test-reset", null, null) }
        finally { instrumentation.uiAutomation.dropShellPermissionIdentity() }
        return requireNotNull(DocumentFile.fromTreeUri(context, DocumentsContract.buildTreeDocumentUri(authority, "root")))
    }

    @Test fun densePhoneTravelPublishesInBothModesWithoutDiscardingOriginals() = runBlocking<Unit>(Dispatchers.IO) {
        val root = root()
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        val credentials = CredentialStore(context, storageName = "private-shared-folder-sync")
        val device = "d".repeat(32)
        LocationHistory.clear(context)
        prefs.edit().clear().putString("timezone", "UTC").putString("phone_source", "fixture-phone")
            .putBoolean("folder_sync_configured", true).putBoolean("folder_share_travel", true).commit()
        try {
            val now = System.currentTimeMillis()
            val templateId = "00000000-0000-4000-8000-000000000000"
            val template = LocationFilter.payload(LocationFix(41.88, -87.63, 10.0, now, 1_000_000_000),
                "11111111-1111-4111-8111-111111111111", "UTC", templateId).toString()
            val db = LocationDatabase.get(context).openHelper.writableDatabase
            db.execSQL("WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n WHERE x<49000) INSERT INTO locations SELECT printf('00000000-0000-4000-8000-%012d',x), ?, replace(?, ?, printf('00000000-0000-4000-8000-%012d',x)), 1 FROM n",
                arrayOf<Any>(now, template, templateId))
            for (password in listOf(null, "dense travel fixture password")) {
                root.findFile(".personal-hub-sync")?.delete()
                val config = JSONObject().put("tree_uri", root.uri.toString()).put("device_id", device)
                    .put("protected", password != null)
                if (password != null) config.put("passphrase", password)
                credentials.save(config)
                val result = PhoneFolderSync.upload(context)
                assertTrue(result, result.startsWith("Uploaded 0 step, 0 app-usage, 49000 travel"))
                assertEquals(49000, LocationDatabase.get(context).locations().count())
                val directory = requireNotNull(root.findFile(".personal-hub-sync"))
                assertTrue(requireNotNull(directory.findFile("device-$device.sync")).length() > 20_000_000)
                assertNull(PhoneFolderSync.discoverProfile(directory, password, context))
                assertTrue(prefs.getLong("location_folder_last_success", 0) > 0)
                assertEquals(0, java.io.File(context.cacheDir, "legacy-folder-staging").listFiles()!!.size)
            }
            // Capacity failure happens before provider reads/writes and preserves the last publication.
            val directory = requireNotNull(root.findFile(".personal-hub-sync"))
            val previous = requireNotNull(directory.findFile("device-$device.sync")).length()
            db.execSQL("WITH RECURSIVE n(x) AS (SELECT 49001 UNION ALL SELECT x+1 FROM n WHERE x<50001) INSERT INTO locations SELECT printf('00000000-0000-4000-8000-%012d',x), ?, replace(?, ?, printf('00000000-0000-4000-8000-%012d',x)), 1 FROM n", arrayOf<Any>(now, template, templateId))
            val result = PhoneFolderSync.upload(context)
            assertTrue(result, result.contains("50,000-record limit"))
            assertEquals(50001, LocationDatabase.get(context).locations().count())
            assertEquals(previous, requireNotNull(directory.findFile("device-$device.sync")).length())
        } finally {
            LocationHistory.clear(context)
            credentials.clear()
            prefs.edit().clear().commit()
        }
    }

    @Test fun providerLosingWriteBytesDoesNotReportSuccessOrReplacePriorSnapshot() = runBlocking<Unit>(Dispatchers.IO) {
        val root = root()
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        val credentials = CredentialStore(context, storageName = "private-shared-folder-sync")
        val device = "e".repeat(32)
        prefs.edit().clear().putBoolean("folder_sync_configured", true).commit()
        credentials.save(JSONObject().put("tree_uri", root.uri.toString()).put("device_id", device).put("protected", false))
        try {
            assertTrue(PhoneFolderSync.upload(context).startsWith("Uploaded"))
            val directory = requireNotNull(root.findFile(".personal-hub-sync"))
            val shard = requireNotNull(directory.findFile("device-$device.sync"))
            val previous = context.contentResolver.openInputStream(shard.uri)!!.use { it.readBytes() }
            val lastSuccess = prefs.getLong("folder_sync_last_success", 0)
            context.contentResolver.call("org.personalhub.metrics.test.sync.documents", "sync-test-drop-writes", "yes", null)
            assertTrue(PhoneFolderSync.upload(context).contains("failed"))
            assertEquals(lastSuccess, prefs.getLong("folder_sync_last_success", 0))
            assertArrayEquals(previous, context.contentResolver.openInputStream(shard.uri)!!.use { it.readBytes() })
            assertEquals(0, java.io.File(context.cacheDir, "legacy-folder-staging").listFiles()!!.size)
        } finally { credentials.clear(); prefs.edit().clear().commit() }
    }

    @Test fun discoversProfileInDenseTravelShardWithoutMaterializingAllRecords() {
        assumeTrue(Build.HARDWARE in setOf("ranchu", "goldfish"))
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        val authority = "org.personalhub.metrics.test.sync.documents"
        instrumentation.uiAutomation.adoptShellPermissionIdentity("android.permission.MANAGE_DOCUMENTS")
        try { context.contentResolver.call(authority, "sync-test-reset", null, null) }
        finally { instrumentation.uiAutomation.dropShellPermissionIdentity() }
        val root = requireNotNull(DocumentFile.fromTreeUri(context,
            DocumentsContract.buildTreeDocumentUri(authority, "root")))
        val directory = requireNotNull(root.createDirectory(".personal-hub-sync"))
        val device = "a".repeat(32)
        val shard = requireNotNull(directory.createFile("application/octet-stream", "device-$device.sync"))
        val point = LocationFilter.payload(LocationFix(41.88, -87.63, 10.0,
            1795543200000L, 1_000_000_000L), "11111111-1111-1111-1111-111111111111", "America/Chicago")
        val record = PhoneFolderSnapshot.historyRecord("locations", "b".repeat(64),
            "2026-11-24T10:00:00Z", "fixture-phone", "fixture-phone", point).toString()
        val originalPointId = point.getString("record_id")
        requireNotNull(context.contentResolver.openOutputStream(shard.uri, "wt")).bufferedWriter().use { out ->
            out.write("{\"format\":\"personal-hub-sync-unencrypted-v1\",\"payload\":{\"format\":\"personal-hub-sync-snapshot-v1\",\"profile_id\":\"dense-travel-fixture\",\"device_id\":\"$device\",\"generated_at\":\"2026-11-24T10:00:00Z\",\"records\":[")
            repeat(49_000) { index ->
                if (index > 0) out.write(",")
                val pointId = "00000000-0000-4000-8000-" + index.toString().padStart(12, '0')
                val historyId = PhoneFolderSnapshot.identity("locations", "fixture-phone", pointId)
                out.write(record.replace("b".repeat(64), historyId).replace(originalPointId, pointId))
            }
            out.write("],\"tombstones\":[]}}")
        }
        assertEquals("dense-travel-fixture", PhoneFolderSync.discoverProfile(directory, null, context))
        val plain = java.io.File.createTempFile("travel-fixture", ".json", context.cacheDir)
        try {
            // Generate the protected fixture with bounded memory, independently of the uploader.
            requireNotNull(context.contentResolver.openInputStream(shard.uri)).bufferedReader().use { input ->
                val prefix = "{\"format\":\"personal-hub-sync-unencrypted-v1\",\"payload\":"
                repeat(prefix.length) { input.read() }
                plain.bufferedWriter().use { out ->
                    val buffer = CharArray(8192)
                    var previous = -1
                    while (true) {
                        val next = input.read(buffer)
                        if (next < 0) break
                        if (previous >= 0) out.write(previous)
                        out.write(buffer, 0, next - 1)
                        previous = buffer[next - 1].code
                    }
                }
            }
            val password = "dense travel fixture password"
            val salt = ByteArray(16) { 3 }; val nonce = ByteArray(12) { 4 }
            val key = SCrypt.generate(password.toByteArray(), salt, 16384, 8, 1, 32)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
            cipher.updateAAD("personal-hub-sync-bundle-v1".toByteArray())
            requireNotNull(context.contentResolver.openOutputStream(shard.uri, "wt")).use { out ->
                val header = JSONObject().put("format", "personal-hub-sync-bundle-v1").put("kdf", "scrypt")
                    .put("cipher", "aes-256-gcm").put("salt", Base64.getUrlEncoder().encodeToString(salt))
                    .put("nonce", Base64.getUrlEncoder().encodeToString(nonce)).toString().dropLast(1)
                out.write((header + ",\"ciphertext\":\"").toByteArray())
                val nonClosing = object : java.io.FilterOutputStream(out) {
                    override fun write(bytes: ByteArray, offset: Int, length: Int) = out.write(bytes, offset, length)
                    override fun close() { flush() }
                }
                CipherOutputStream(Base64.getUrlEncoder().wrap(nonClosing), cipher).use { encrypted ->
                    plain.inputStream().use { it.copyTo(encrypted) }
                }
                out.write("\"}".toByteArray())
            }
            assertEquals("dense-travel-fixture", PhoneFolderSync.discoverProfile(directory, password, context))
        } finally { plain.delete() }
    }
}
