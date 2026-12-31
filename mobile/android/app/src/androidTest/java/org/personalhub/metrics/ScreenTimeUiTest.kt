package org.personalhub.metrics

import android.content.Context
import android.graphics.Bitmap
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextReplacement
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.time.LocalDate
import java.time.ZoneId
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ScreenTimeUiTest {
    @get:Rule val compose = createEmptyComposeRule()

    @Test
    fun showsSavedAppsWhilePausedAndConfirmsDeletion() =
        runBlocking<Unit>(Dispatchers.IO) {
            val context = InstrumentationRegistry.getInstrumentation().targetContext
            context
                .getSharedPreferences("metrics", Context.MODE_PRIVATE)
                .edit()
                .clear()
                .putString("step_source", "phone")
                .commit()
            val db = ScreenTimeDatabase.get(context)
            val zone = ZoneId.systemDefault()
            val day = LocalDate.now(zone).toString()
            ScreenTimeHistory(context).clear()
            db.usage().insert(AppUsage(day, "test.synthetic.reader", 3_900_000))
            ActivityScenario.launch(MainActivity::class.java).use {
                compose.onNode(hasText("Screen time") and hasClickAction()).performClick()
                compose
                    .onNodeWithText("Review screen time and privacy")
                    .performScrollTo()
                    .performClick()
                compose.onNodeWithText("1 hr 5 min total").performScrollTo().assertIsDisplayed()
                compose.onAllNodesWithText("Previous day")[0].performScrollTo().performClick()
                compose.onNodeWithText("0 min total").performScrollTo().assertIsDisplayed()
                compose.onAllNodesWithText("Next day")[0].performScrollTo().performClick()
                compose.onNodeWithText("1 hr 5 min total").performScrollTo().assertIsDisplayed()
                compose
                    .onNodeWithText("test.synthetic.reader")
                    .performScrollTo()
                    .assertIsDisplayed()
                File(context.cacheDir, "screen-time-test.png").outputStream().use { output ->
                    compose
                        .onRoot()
                        .captureToImage()
                        .asAndroidBitmap()
                        .compress(Bitmap.CompressFormat.PNG, 100, output)
                }
                compose
                    .onNodeWithText("Delete phone screen time history")
                    .performScrollTo()
                    .performClick()
                compose.onNodeWithText("Cancel").performClick()
                assertEquals(1, db.usage().day(day).first().size)
                compose.onNodeWithText("Delete phone screen time history").performClick()
                compose.onNodeWithText("Delete screen time").performClick()
                compose.waitUntil(5000) {
                    runBlocking {
                        db.usage().state()?.enabled == false &&
                            db.usage().day(day).first().isEmpty()
                    }
                }
            }
        }

    @Test
    fun reportingTimezoneCanChangeWithoutDeletingSavedTotals() =
        runBlocking<Unit>(Dispatchers.IO) {
            val context = InstrumentationRegistry.getInstrumentation().targetContext
            val db = ScreenTimeDatabase.get(context)
            val history = ScreenTimeHistory(context)
            history.clear()
            val day = LocalDate.now(ZoneId.of("America/Chicago")).toString()
            db.usage().insert(
                AppUsage(day, "test.synthetic.reader", 3_900_000, "Asia/Ho_Chi_Minh")
            )
            ActivityScenario.launch(MainActivity::class.java).use {
                compose.onNode(hasText("Screen time") and hasClickAction()).performClick()
                compose
                    .onNodeWithText("Connect to Personal Hub / Settings")
                    .performScrollTo()
                    .performClick()
                compose
                    .onNodeWithText("Change reporting timezone")
                    .performScrollTo()
                    .performClick()
                compose
                    .onNodeWithText("IANA timezone ID")
                    .performTextReplacement("America/Chicago")
                compose.onNodeWithText("Apply timezone").performClick()
                compose.waitUntil(5000) {
                    runBlocking { db.usage().state()?.zone == "America/Chicago" }
                }
                assertEquals("America/Chicago", AppTimezone.zone(context).id)
                val saved = db.usage().day(day).first().single()
                assertEquals(3_900_000L, saved.durationMillis)
                assertEquals("Asia/Ho_Chi_Minh", saved.timezone)
            }
        }
}
