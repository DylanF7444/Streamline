package org.personalhub.metrics

import java.io.IOException
import java.net.ConnectException
import java.net.SocketTimeoutException
import javax.net.ssl.SSLHandshakeException
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class PairingTest {
    private fun enrollment() =
        JSONObject()
            .put("url", "https://192.168.1.20:8765")
            .put("fingerprint", "a".repeat(64))
            .put("token", "b".repeat(43))
            .put("source_id", "test-phone")

    @Test
    fun acceptsCompletePairingForAnApprovedPhoneSource() {
        val parsed = Pairing.parse("  ${enrollment()}\n", setOf("test-phone", "test-health"))
        assertEquals("test-phone", parsed.getString("source_id"))
        assertEquals("https://192.168.1.20:8765", parsed.getString("url"))
    }

    @Test
    fun rejectsMalformedIncompleteAndOversizedInputWithoutExposingContents() {
        for (text in listOf("secret pasted text", "{}", "a".repeat(8193))) {
            val error =
                assertThrows(PairingProblem::class.java) {
                    Pairing.parse(text, setOf("test-phone"))
                }
            assertTrue(error.explanation.contains("string is invalid"))
            assertFalse(error.explanation.contains("secret pasted text"))
        }
    }

    @Test
    fun rejectsAlteredOriginsAndSecretsBeforeAnyNetworkRequest() {
        for ((key, value) in
            listOf(
                "url" to "http://192.168.1.20:8765",
                "url" to "https\\://192.168.1.20:8765",
                "url" to "https://user:password@192.168.1.20:8765",
                "url" to "https://192.168.1.20:8765/path",
                "url" to "https://192.168.1.20:8765?secret=value",
                "url" to "https://192.168.1.20:99999",
                "fingerprint" to "not-a-fingerprint",
                "token" to "short",
                "credential" to "unexpected-existing-credential",
            )) {
            assertThrows(PairingProblem::class.java) {
                Pairing.parse(enrollment().put(key, value).toString(), setOf("test-phone"))
            }
        }
    }

    @Test
    fun explainsWrongSourceAndLoopbackAddress() {
        val source =
            assertThrows(PairingProblem::class.java) {
                Pairing.parse(enrollment().toString(), setOf("another-phone"))
            }
        assertTrue(source.explanation.contains("different source"))
        for (url in
            listOf("https://127.0.0.1:8765", "https://[::1]:8765", "https://localhost:8765")) {
            val error =
                assertThrows(PairingProblem::class.java) {
                    Pairing.parse(enrollment().put("url", url).toString(), setOf("test-phone"))
                }
            assertTrue(error.explanation.contains("loopback"))
        }
    }

    @Test
    fun distinguishesExpiredPairingTimeoutCertificateAndReachabilityFailures() {
        assertTrue(Pairing.failure(RootResponseException(403)).contains("expired"))
        assertTrue(Pairing.failure(RootResponseException(429)).contains("Wait a minute"))
        assertTrue(Pairing.failure(RootResponseException(503)).contains("paused"))
        assertTrue(Pairing.failure(RootResponseException(500)).contains("rejected pairing"))
        assertTrue(Pairing.failure(SocketTimeoutException()).contains("in time"))
        assertTrue(Pairing.failure(ConnectException()).contains("Cannot reach"))
        assertTrue(
            Pairing.failure(SSLHandshakeException("private certificate details"))
                .contains("certificate")
        )
    }

    @Test
    fun neverIncludesRawExceptionsOrCredentialsInFeedback() {
        for (error in
            listOf(IOException("private-token"), IllegalStateException("private-token"))) {
            assertFalse(Pairing.failure(error).contains("private-token"))
        }
    }
}
