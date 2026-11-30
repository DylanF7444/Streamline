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
import java.time.Instant
import java.util.Locale
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class StepsUiTest {
    @get:Rule val compose = createEmptyComposeRule()
    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val originalLocale = Locale.getDefault()

    @Before
    fun reset() =
        runBlocking<Unit>(Dispatchers.IO) {
            Locale.setDefault(Locale.US)
            QueueDatabase.phone(context).clearAllTables()
            context
                .getSharedPreferences("metrics", Context.MODE_PRIVATE)
                .edit()
                .clear()
                .putString("step_source", "phone")
                .putString("phone_source", "ui-phone")
                .putString("source", "ui-health")
                .putString("timezone", "UTC")
                .commit()
        }

    @After
    fun restoreLocale() {
        Locale.setDefault(originalLocale)
    }

    @Test
    fun rendersSavedTotalAndPendingTransfer() =
        runBlocking<Unit>(Dispatchers.IO) {
            StepProfile.record(
                context,
                CounterCheckpoint(counter = 100, boot = 1, elapsedNanos = 100),
                Instant.now(),
            )
            StepProfile.record(
                context,
                CounterCheckpoint(counter = 1334, boot = 1, elapsedNanos = 200),
                Instant.now(),
            )
            ActivityScenario.launch(MainActivity::class.java).use {
            compose.onNodeWithText("Phone & connection").performClick()
                compose.waitUntil(10_000) {
                    compose.onAllNodesWithText("1,234").fetchSemanticsNodes().isNotEmpty()
                }
                compose.onNodeWithText("1 daily update waiting to transfer").assertExists()
                compose.onNodeWithText("Start counting").assertIsDisplayed()
                // Capture only the app's synthetic test composition; no private device data.
                File(context.cacheDir, "steps-dashboard-test.png").outputStream().use { output ->
                    compose
                        .onRoot()
                        .captureToImage()
                        .asAndroidBitmap()
                        .compress(Bitmap.CompressFormat.PNG, 100, output)
                }
            }
        }

    @Test
    fun missingStepsStayUnavailableAndSettingsOfferBothSources() {
        ActivityScenario.launch(MainActivity::class.java).use {
            compose.onNodeWithText("Phone & connection").performClick()
            compose.onNodeWithText("No steps recorded yet").assertIsDisplayed()
            compose
                .onNodeWithText("Connect to Personal Hub / Settings")
                .performScrollTo()
                .performClick()
            compose.onNodeWithText("This phone's step sensor").assertExists()
            compose.onNodeWithText("Health Connect (phone / watch totals)").assertExists()
            compose.onNodeWithText("Source ID: ui-phone").assertExists()
        }
    }
}
