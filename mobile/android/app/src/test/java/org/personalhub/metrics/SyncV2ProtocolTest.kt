package org.personalhub.metrics

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class SyncV2ProtocolTest {
    @Test fun sharedPythonFixtureAndFormatIsolation() {
        val fixture = JSONObject(requireNotNull(javaClass.classLoader?.getResourceAsStream("sync-v2.fixture.json")).bufferedReader().readText())
        val batch = fixture.getJSONObject("batch")
        val operations = batch.getJSONArray("operations")
        for (i in 0 until operations.length()) SyncV2Wire.operation(operations.getJSONObject(i))
        assertEquals(fixture.getString("canonical_batch"), SyncV2Wire.canonical(batch))
        assertEquals(fixture.getString("plain_envelope"), String(SyncV2Wire.encode(SyncV2Wire.bytes(batch), null), Charsets.UTF_8))
        assertArrayEquals(SyncV2Wire.bytes(batch), SyncV2Wire.decode(fixture.getString("protected_envelope").toByteArray(), fixture.getString("synthetic_passphrase")))
        for (passphrase in listOf(null, "synthetic fixture password")) {
            val encoded = SyncV2Wire.encode(SyncV2Wire.bytes(batch), passphrase)
            assertArrayEquals(SyncV2Wire.bytes(batch), SyncV2Wire.decode(encoded, passphrase))
            assertTrue(runCatching { SharedFolderBundle.decrypt(encoded, passphrase) }.isFailure)
        }
    }
    @Test fun strictJsonAndProtectionRejectAmbiguity() {
        for (text in listOf("{\"a\":1,\"a\":2}", "{a:1}", "{\"a\":NaN}", "{\"a\":01}", "{\"a\":1,}", "{} trailing"))
            assertTrue(runCatching { SyncV2Wire.parse(text.toByteArray()) }.isFailure)
        val encoded = SyncV2Wire.encode("{\"synthetic\":true}".toByteArray(), "synthetic fixture password")
        assertTrue(runCatching { SyncV2Wire.decode(encoded, null) }.isFailure)
        assertTrue(runCatching { SyncV2Wire.decode(encoded, "different fixture password") }.isFailure)
    }
}
