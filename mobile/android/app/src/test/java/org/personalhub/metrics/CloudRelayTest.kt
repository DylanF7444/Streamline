package org.personalhub.metrics

import java.net.InetAddress
import java.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class CloudRelayTest {
    private val key = ByteArray(32) { it.toByte() }
    private val box = "ab".repeat(16)

    private fun connection() = JSONObject().put("key", Base64.getEncoder().encodeToString(key))
        .put("mailbox", box).put("source_id", "fixture-phone")

    private fun batch(revision: Int = 1) = JSONObject().put("source_id", "fixture-phone")
        .put("records", JSONArray().put(JSONObject().put("record_id", "today").put("revision", revision)))

    @Test fun matchesPythonFixtureAndBindsMailboxIdentityAndPurpose() {
        val fixture = JSONObject(javaClass.classLoader!!.getResource("cloud-relay-v1.fixture.json")!!.readText())
        val plain = fixture.getString("plaintext").toByteArray(Charsets.UTF_8)
        val expected = fixture.getJSONObject("envelope")
        val value = CloudProtocol.seal(key, box, CloudProtocol.id(key, plain), "batch", plain, ByteArray(12) { it.toByte() })
        assertEquals(expected.getString("id"), value.getString("id"))
        assertEquals(expected.getString("body"), value.getString("body"))
        assertArrayEquals(plain, CloudProtocol.open(key, box, expected, "batch"))
        for ((changedBox, kind) in listOf("cd".repeat(16) to "batch", box to "receipt")) {
            assertThrows(Exception::class.java) { CloudProtocol.open(key, changedBox, expected, kind) }
        }
    }

    @Test fun interruptedUploadPersistsOriginalBatchAndDoesNotAcknowledge() {
        val value = connection()
        var persisted = ""
        assertThrows(Exception::class.java) {
            CloudDelivery.exchange(value, "metrics", batch(), { persisted = it.toString() }) { _, _, _ -> error("offline") }
        }
        assertTrue(persisted.contains("pending_metrics"))
        val restored = JSONObject(persisted)
        val identifier = restored.getJSONObject("pending_metrics").getString("id")
        var uploaded = false
        assertNull(CloudDelivery.exchange(restored, "metrics", batch(2), {}) { method, _, payload ->
            if (method == "PUT") {
                uploaded = true
                assertEquals(identifier, payload!!.getString("id"))
                JSONObject().put("stored", true)
            } else JSONObject().put("receipt", JSONObject.NULL)
        })
        assertTrue(uploaded)
        val receipt = CloudProtocol.seal(key, box, identifier, "receipt", "imported".toByteArray())
        val confirmed = CloudDelivery.exchange(restored, "metrics", batch(2), {}) { method, _, _ ->
            assertEquals("GET", method)
            JSONObject().put("receipt", receipt)
        }!!
        assertEquals(1, confirmed.getJSONArray("records").getJSONObject(0).getInt("revision"))
        // The Room caller must commit revision-specific acknowledgements before removing this.
        assertTrue(restored.has("pending_metrics"))
    }

    @Test fun forgedOrWrongBatchReceiptsCannotAcknowledge() {
        val value = connection()
        CloudDelivery.exchange(value, "metrics", batch(), {}) { _, _, _ -> JSONObject().put("receipt", JSONObject.NULL) }
        val id = value.getJSONObject("pending_metrics").getString("id")
        val forged = CloudProtocol.seal(ByteArray(32), box, id, "receipt", "imported".toByteArray())
        assertThrows(Exception::class.java) {
            CloudDelivery.exchange(value, "metrics", batch(), {}) { _, _, _ -> JSONObject().put("receipt", forged) }
        }
        assertTrue(value.has("pending_metrics"))
    }

    @Test fun pairingRejectsWrongSourceExpiredExtraFieldsAndNonHttpsOrigin() {
        val value = connection().put("format", "personal-hub-cloud-pair-v1")
            .put("url", "https://relay.example.com").put("upload_token", "u".repeat(43)).put("expires_at", 1100)
        assertEquals(box, CloudProtocol.pairing(value.toString(), "fixture-phone", 1000).getString("mailbox"))
        assertThrows(Exception::class.java) { CloudProtocol.pairing(value.toString(), "other", 1000) }
        assertThrows(Exception::class.java) { CloudProtocol.pairing(value.toString(), "fixture-phone", 1200) }
        value.put("read_token", "private")
        assertThrows(Exception::class.java) { CloudProtocol.pairing(value.toString(), "fixture-phone", 1000) }
        for (origin in listOf("http://relay.example.com", "https://127.0.0.1", "https://host.local", "https://relay.example.com:1234", "https://relay.example.com/path", "https://user:secret@relay.example.com")) {
            assertThrows(Exception::class.java) { CloudProtocol.origin(origin) }
        }
    }

    @Test fun publicDnsPolicyRejectsPrivateMetadataSharedMulticastAndDocumentationAddresses() {
        for (ip in listOf("127.0.0.1", "10.0.0.1", "169.254.169.254", "100.100.100.100", "192.168.1.1", "224.0.0.1", "192.0.2.1", "198.18.0.1", "203.0.113.2", "::1", "fe80::1", "fc00::1", "2001:db8::1")) {
            assertFalse(ip, CloudClient.publicAddress(InetAddress.getByName(ip)))
        }
        assertTrue(CloudClient.publicAddress(InetAddress.getByName("8.8.8.8")))
    }
}
