package org.personalhub.metrics

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ScreenTimeTransferDataTest {
    @Test fun deletionClearsAcknowledgementsWithoutRemovingStepDeliveryState() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        val receipts = CredentialStore(context, storageName = "private-screen-time-delivery")
        val cloud = CredentialStore(context, phone = true, cloud = true)
        try {
            prefs.edit().putBoolean("screen_time_transfer", true)
                .putString("screen_time_generation", "before-delete").commit()
            receipts.save(JSONObject().put("acks", JSONObject().put("opaque-record", 120001)))
            cloud.save(JSONObject().put("pending_phone_usage", JSONObject().put("id", "usage"))
                .put("pending_metrics", JSONObject().put("id", "steps")))
            ScreenTimeHistory(context).clear()
            assertNull(receipts.load())
            assertFalse(prefs.getBoolean("screen_time_transfer", true))
            assertNotEquals("before-delete", prefs.getString("screen_time_generation", null))
            assertFalse(cloud.load()!!.has("pending_phone_usage"))
            assertTrue(cloud.load()!!.has("pending_metrics"))
            assertTrue(ScreenTimeDatabase.get(context).usage().page(0).isEmpty())
        } finally {
            receipts.clear()
            cloud.clear()
            prefs.edit().clear().commit()
        }
    }
}
