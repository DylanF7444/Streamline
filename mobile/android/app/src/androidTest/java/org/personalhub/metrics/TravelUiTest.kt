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
            prefs.edit().putLong("location_folder_last_success", now - 120_000)
                .putString("folder_sync_last_status", "Previous travel publication succeeded.")
                .commit()
            ActivityScenario.launch(MainActivity::class.java).use {
                compose.onNode(hasText("Travel") and hasClickAction()).performClick()
                compose
                    .onNodeWithText("Start travel recording")
                    .performScrollTo()
                    .assertIsDisplayed()
                compose.onNodeWithText("Recording health").performScrollTo().assertIsDisplayed()
                compose.onNodeWithText("Saved fix: gps · accuracy ±10 m").assertExists()
                compose.waitUntil(5000) {
                    compose.onAllNodesWithText("Phone storage: 1 / 2,000,000 samples · 1,999,999 remaining")
                        .fetchSemanticsNodes().isNotEmpty()
                }
                compose.onNodeWithText("Last successful travel upload: 2 min ago").assertExists()
                compose
                    .onNodeWithText("Travel recording, export and privacy")
                    .performScrollTo()
                    .performClick()
                compose.onNodeWithText("Adaptive sampling (less often while stationary)")
                    .performScrollTo().performClick()
                assertFalse(prefs.getBoolean("location_adaptive", true))
                compose.onNodeWithText("Detailed sampling: 5 seconds (off: 10 seconds)")
                    .performScrollTo().performClick()
                assertTrue(prefs.getBoolean("location_detailed", false))
                assertFalse(prefs.getBoolean("location_transfer", false))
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
