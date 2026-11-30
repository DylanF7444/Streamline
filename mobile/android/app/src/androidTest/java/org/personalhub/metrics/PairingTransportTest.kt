package org.personalhub.metrics

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import javax.net.ssl.SSLException
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PairingTransportTest {
    @Test
    fun pinnedPairingSavesConnectionAndUsedTokenHasSpecificFeedback() {
        val name = InstrumentationRegistry.getArguments().getString("pairingFixture")
        assumeTrue("Optional isolated desktop fixture", name == "pairing-transport.json")
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val fixture = File(context.cacheDir, "pairing-transport.json")
        val text = fixture.readText()
        val enrollment = JSONObject(text)
        val source = enrollment.getString("source_id")
        context
            .getSharedPreferences("metrics", android.content.Context.MODE_PRIVATE)
            .edit()
            .clear()
            .putString("step_source", "phone")
            .putString("phone_source", source)
            .putString("source", "synthetic-health")
            .putString("timezone", "UTC")
            .putString("mode", "snapshot")
            .commit()
        val store = CredentialStore(context, phone = true)
        store.clear()
        try {
            val changed = JSONObject(text).put("fingerprint", "0".repeat(64)).toString()
            assertThrows(SSLException::class.java) { pairWithHub(context, changed) }
            assertNull(store.load())
            pairWithHub(context, text)
            val saved = checkNotNull(store.load())
            assertEquals(source, saved.getString("source_id"))
            assertFalse(saved.has("token"))
            val response =
                RootClient(saved)
                    .post(
                        "/v1/measurements/batches",
                        JSONObject()
                            .put("format", "personal-hub-metrics-v1")
                            .put("source_id", source)
                            .put("records", JSONArray()),
                    )
            assertEquals(0, response.getInt("accepted"))
            val rejected =
                assertThrows(RootResponseException::class.java) { pairWithHub(context, text) }
            assertEquals(403, rejected.statusCode)
            assertTrue(Pairing.failure(rejected).contains("expired"))
            assertTrue(saved.getString("credential") == store.load()!!.getString("credential"))
        } finally {
            store.clear()
            fixture.delete()
        }
    }
}
