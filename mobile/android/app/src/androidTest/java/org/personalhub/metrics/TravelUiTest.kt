package org.personalhub.metrics

import android.content.Context
import android.graphics.Bitmap
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.util.UUID
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class TravelUiTest {
    @get:Rule val compose = createEmptyComposeRule()

    @Test
    fun travelUploadsRequireExplicitOptInAndPhoneDeletionIsConfirmed() =
        runBlocking<Unit>(Dispatchers.IO) {
            val context = InstrumentationRegistry.getInstrumentation().targetContext
            val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
            prefs
                .edit()
                .clear()
                .putString("source", "test-health")
                .putString("phone_source", "test-phone")
                .putString("step_source", "phone")
                .putString("timezone", "UTC")
                .commit()
            LocationService.status.value = "Travel recording is off"
            LocationHistory.clear(context)
            val id = UUID.randomUUID().toString()
            val now = System.currentTimeMillis()
            val payload =
                LocationFilter.payload(
                    LocationFix(41.88, -87.63, 10.0, now, 1000000000),
                    UUID.randomUUID().toString(),
                    "UTC",
                    id,
                )
            LocationDatabase.get(context)
                .locations()
                .put(LocationPoint(id, now, payload.toString()))
            ActivityScenario.launch(MainActivity::class.java).use {
            compose.onNodeWithText("Phone & connection").performClick()
                compose
                    .onNodeWithText("Start travel recording")
                    .performScrollTo()
                    .assertIsDisplayed()
                compose
                    .onNodeWithText("Travel connection, export and privacy")
                    .performScrollTo()
                    .performClick()
                val consent =
                    compose.onNodeWithText("Send travel to my paired PC using the selected transfer mode")
                consent.performScrollTo().assertIsOff().performClick().assertIsOn()
                assertTrue(prefs.getBoolean("location_transfer", false))
                consent.performClick().assertIsOff()
                compose.onNodeWithText("Travel history").performScrollTo()
                File(context.cacheDir, "travel-controls-test.png").outputStream().use { output ->
                    compose
                        .onRoot()
                        .captureToImage()
                        .asAndroidBitmap()
                        .compress(Bitmap.CompressFormat.PNG, 100, output)
                }
                compose
                    .onNodeWithText("Delete travel history from this phone")
                    .performScrollTo()
                    .performClick()
                compose.onNodeWithText("Cancel").performClick()
                assertEquals(1, LocationDatabase.get(context).locations().count())
                compose.onNodeWithText("Delete travel history from this phone").performClick()
                compose.onNodeWithText("Delete locations").performClick()
                compose.waitUntil(5000) {
                    runBlocking { LocationDatabase.get(context).locations().count() == 0 }
                }
            }
        }
}
