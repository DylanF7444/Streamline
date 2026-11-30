package org.personalhub.metrics

import android.content.Context
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.time.Instant
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class MobileDataTest {
    private val context = InstrumentationRegistry.getInstrumentation().targetContext

    private fun connection() =
        JSONObject()
            .put("source_id", "mobile-test")
            .put("url", "https://192.168.1.2:8765")
            .put("fingerprint", "a".repeat(64))
            .put("credential", "b".repeat(43))

    private val storage
        get() = CredentialStore(context, storageName = "private-mobile-workspace")

    @Before
    fun reset() {
        context
            .getSharedPreferences("metrics", Context.MODE_PRIVATE)
            .edit()
            .putBoolean("mobile_paused", false)
            .putString("step_source", "phone")
            .commit()
        CredentialStore(context).save(connection())
        storage.clear()
    }

    @Test
    fun retriesKeepIdentityUntilExactAcknowledgementAndPausePreventsTransport() {
        var calls = 0
        val data =
            MobileData(context, { true }) { _, _, payload ->
                calls++
                if (calls == 1) throw java.io.IOException("offline")
                JSONObject()
                    .put("capture_id", payload.getString("capture_id"))
                    .put("state", "saved")
            }
        val payload =
            MobileProtocol.capture("progress", "Synthetic progress", "", "2026-11-30", "15")
        data.enqueue(payload)
        assertThrows(java.io.IOException::class.java) { data.sendPending() }
        assertEquals(
            payload.toString(),
            data.pending().single().getJSONObject("payload").toString(),
        )
        context
            .getSharedPreferences("metrics", Context.MODE_PRIVATE)
            .edit()
            .putBoolean("mobile_paused", true)
            .commit()
        assertThrows(IllegalStateException::class.java) { data.sendPending() }
        assertEquals(1, calls)
        context
            .getSharedPreferences("metrics", Context.MODE_PRIVATE)
            .edit()
            .putBoolean("mobile_paused", false)
            .commit()
        assertEquals(1, data.sendPending())
        assertTrue(data.pending().isEmpty())
    }

    @Test
    fun offlineCacheExpiresAndCannotCrossPcIdentity() {
        val query = MobileProtocol.query("tasks", "2026-11-30", "2026-11-30", "", 0)
        val data =
            MobileData(context, { true }) { _, _, _ ->
                JSONObject()
                    .put("format", "personal-hub-mobile-v1")
                    .put("section", "tasks")
                    .put("start", "2026-11-30")
                    .put("end", "2026-11-30")
                    .put("timezone", "UTC")
                    .put("fetched_at", Instant.now().toString())
                    .put("rows", JSONArray())
                    .put("has_more", false)
                    .put("next_offset", 0)
                    .put("limited", false)
            }
        data.fetch(query)
        assertNotNull(data.cached(query))
        CredentialStore(context).save(connection().put("fingerprint", "c".repeat(64)))
        assertNull(data.cached(query))
        CredentialStore(context).save(connection())
        val state = storage.load()!!
        val pages = state.getJSONObject("pages")
        pages
            .getJSONObject(pages.keys().next())
            .put("saved", Instant.now().epochSecond - 8 * 86400L)
        storage.save(state)
        assertNull(data.cached(query))
    }

    @Test
    fun changedDestinationAndWrongAcknowledgementsPreserveQueuedEntry() {
        val data =
            MobileData(context, { true }) { _, _, _ ->
                JSONObject().put("capture_id", "wrong").put("state", "saved")
            }
        data.enqueue(MobileProtocol.capture("task", "Synthetic task", "", "2026-11-30", ""))
        assertThrows(IllegalStateException::class.java) { data.sendPending() }
        assertEquals(1, data.pending().size)
        CredentialStore(context).save(connection().put("source_id", "different-source"))
        assertThrows(IllegalStateException::class.java) { data.sendPending() }
        assertEquals(1, data.pending().size)
    }
}
