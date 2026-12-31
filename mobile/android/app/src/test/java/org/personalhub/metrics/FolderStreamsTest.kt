package org.personalhub.metrics

import java.io.ByteArrayInputStream
import java.io.File
import java.nio.file.Files
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class FolderStreamsTest {
    private val device = "b".repeat(32)
    private val password = "private shared history passphrase"
    private fun inStaging(block: (File) -> Unit) {
        val directory = Files.createTempDirectory("folder-stream-test").toFile()
        try { block(directory) } finally { directory.deleteRecursively() }
    }
    private fun plain(profile: String = "fixture-profile") = JSONObject()
        .put("format", "personal-hub-sync-snapshot-v1").put("device_id", device)
        .put("profile_id", profile).put("records", org.json.JSONArray()).put("tombstones", org.json.JSONArray())
        .toString().toByteArray()
    private fun profile(bundle: ByteArray, password: String?, directory: File) =
        FolderStreams.profile(ByteArrayInputStream(bundle), password, device, directory)

    @Test fun streamingCodecMatchesDesktopFixtureAndExistingDecoderInBothModes() = inStaging { directory ->
        val fixture = JSONObject(javaClass.classLoader!!.getResource("phone-folder-sync.fixture.json")!!.readText())
        assertNull(profile(fixture.getJSONObject("bundle").toString().toByteArray(), password, directory))
        assertEquals(0, directory.listFiles()!!.size)
        for (protection in listOf(null, password)) {
            val original = JSONObject(plain("fixture-name").toString(Charsets.UTF_8))
                .put("records", org.json.JSONArray().put(JSONObject().put("padding", "\u65c5\u884c / \u00e9 \ud83c\udf0f" + "x".repeat(25_000))))
                .toString().toByteArray()
            assertEquals("fixture-name", profile(SharedFolderBundle.encrypt(original, protection), protection, directory))
            val input = File(directory, "input").also { it.writeBytes(original) }
            val output = File(directory, "output")
            FolderStreams.seal(input, output, protection)
            assertTrue(output.readBytes().all { it >= 0 })
            assertEquals(JSONObject(original.toString(Charsets.UTF_8)).toString(),
                JSONObject(SharedFolderBundle.decrypt(output.readBytes(), protection).toString(Charsets.UTF_8)).toString())
            assertEquals("fixture-name", profile(output.readBytes(), protection, directory))
        }
    }

    @Test fun wrongProtectionTagDamageAndWrongDeviceNeverAcceptProfileAndCleanStaging() = inStaging { directory ->
        val protected = SharedFolderBundle.encrypt(plain(), password)
        assertThrows(FolderProtectionMismatch::class.java) { profile(protected, "wrong fixture password", directory) }
        assertThrows(FolderProtectionMismatch::class.java) { profile(protected, null, directory) }
        assertThrows(FolderProtectionMismatch::class.java) { profile(SharedFolderBundle.encrypt(plain(), null), password, directory) }
        val damaged = JSONObject(protected.toString(Charsets.UTF_8))
        val text = damaged.getString("ciphertext")
        damaged.put("ciphertext", (if (text[0] == 'A') "B" else "A") + text.drop(1))
        assertThrows(FolderProtectionMismatch::class.java) { profile(damaged.toString().toByteArray(), password, directory) }
        assertThrows(IllegalArgumentException::class.java) {
            FolderStreams.profile(ByteArrayInputStream(protected), password, "c".repeat(32), directory)
        }
        assertEquals(0, directory.listFiles()!!.size)
    }

    @Test fun fieldOrderDuplicateFieldsAndTrailingBytesAreChecked() = inStaging { directory ->
        val encoded = JSONObject(SharedFolderBundle.encrypt(plain(), password).toString(Charsets.UTF_8))
        val reversed = encoded.keys().asSequence().toList().reversed().joinToString(",", "{", "}") {
            JSONObject.quote(it) + ":" + JSONObject.quote(encoded.getString(it))
        }.toByteArray()
        assertEquals("fixture-profile", profile(reversed, password, directory))
        for (value in listOf("{\"format\":\"x\",\"format\":\"y\"}",
            SharedFolderBundle.encrypt(plain(), null).toString(Charsets.UTF_8) + "{}")) {
            assertThrows(Exception::class.java) { profile(value.toByteArray(), null, directory) }
        }
        assertEquals(0, directory.listFiles()!!.size)
    }

    @Test fun streamingSnapshotRetainsUnicodeRecordsAndRejectsDuplicateIdentities() = inStaging { directory ->
        val file = File(directory, "snapshot")
        val record = PhoneFolderSnapshot.record("metric_sources", "id", "2026-12-31T00:00:00Z",
            JSONObject().put("name", "\u65c5\u884c / \u00e9"))
        FolderStreams.Snapshot(file, device, "fixture-profile").use { snapshot ->
            snapshot.add(record)
            assertThrows(IllegalArgumentException::class.java) { snapshot.add(record) }
            snapshot.finish()
        }
        val snapshot = JSONObject(file.readText())
        assertEquals(record.toString(), snapshot.getJSONArray("records").getJSONObject(0).toString())
        assertEquals(0, snapshot.getJSONArray("tombstones").length())
    }

    @Test fun actualReadAndWriteLimitsRejectBeforeGrowingBeyondBudget() {
        val sink = java.io.ByteArrayOutputStream()
        val output = FolderStreams.LimitedOutput(sink, 10)
        output.write(ByteArray(10))
        assertThrows(FolderByteCapacity::class.java) { output.write(1) }
        assertEquals(10, sink.size())
        val input = FolderStreams.LimitedInput(ByteArrayInputStream(ByteArray(11)), 10)
        assertThrows(FolderByteCapacity::class.java) { input.readBytes() }
    }
}
