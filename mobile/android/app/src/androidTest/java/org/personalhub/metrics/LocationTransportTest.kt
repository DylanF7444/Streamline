package org.personalhub.metrics

import android.content.Context
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.util.UUID
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

/** Optional integration with the ephemeral desktop receiver harness, never a user profile. */
@RunWith(AndroidJUnit4::class)
class LocationTransportTest {
    @Test
    fun pairedPhoneUploadAndEncryptedFileShareOneIdentity() =
        runBlocking<Unit>(Dispatchers.IO) {
            val path = InstrumentationRegistry.getArguments().getString("locationConnectionFile")
            assumeTrue("Run with the private desktop receiver harness", path != null)
            val context = InstrumentationRegistry.getInstrumentation().targetContext
            val connection = JSONObject(File(context.cacheDir, path!!).readText())
            val source = connection.getString("source_id")
            val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
            prefs
                .edit()
                .putString("phone_source", source)
                .putString("timezone", "UTC")
                .putString("mode", "lan")
                .putBoolean("location_transfer", true)
                .commit()
            LocationHistory.clear(context)
            try {
                val claim =
                    JSONObject()
                        .put("source_id", source)
                        .put("token", connection.getString("token"))
                val result = RootClient(connection).post("/v1/pair", claim)
                connection.remove("token")
                connection.put("credential", result.getString("credential"))
                CredentialStore(context, phone = true).save(connection)
                val fix =
                    LocationFix(
                        41.88,
                        -87.63,
                        10.0,
                        System.currentTimeMillis(),
                        1000000000,
                        mocked = true,
                    )
                val payload = LocationFilter.payload(fix, UUID.randomUUID().toString(), "UTC")
                val row =
                    LocationPoint(payload.getString("record_id"), fix.atMillis, payload.toString())
                LocationDatabase.get(context).locations().put(row)
                assertTrue(LocationHistory.sync(context).contains("1 samples delivered"))
                assertTrue(LocationDatabase.get(context).locations().pending().isEmpty())
                assertEquals(1, LocationDatabase.get(context).locations().count())
                val encrypted =
                    Wire.encrypt(
                        LocationFilter.batch(source, listOf(row)).toString().toByteArray(),
                        "synthetic integration passphrase",
                        format = "personal-hub-locations-encrypted-v1",
                    )
                File(context.cacheDir, "transport-test.phlocations").writeBytes(encrypted)
            } finally {
                CredentialStore(context, phone = true).clear()
                prefs
                    .edit()
                    .putString("mode", "snapshot")
                    .putBoolean("location_transfer", false)
                    .commit()
                LocationHistory.clear(context)
                File(context.cacheDir, path).delete()
            }
        }
}
