package org.personalhub.metrics

import android.content.Context
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Emulator only: Gradle refuses physical devices before installing this test APK. */
@RunWith(AndroidJUnit4::class)
class WorkspaceUiTest {
    @get:Rule val compose = createEmptyComposeRule()

    @Test
    fun navigationRetainsSourceIdentityAndDoesNotGrantRecordingOrSharing() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        prefs.edit().clear().putString("step_source", "phone")
            .putString("phone_source", "ui-refactor-phone")
            .putString("source", "ui-refactor-health").putString("timezone", "UTC").commit()
        ActivityScenario.launch(MainActivity::class.java).use {
            compose.onNodeWithText("TODAY").assertExists()
            listOf("Screen time", "Listening", "Travel", "Settings", "Today").forEach { name ->
                compose.onNode(hasText(name) and hasClickAction()).performClick()
                compose.onNodeWithText("Personal Hub Companion").assertIsDisplayed()
            }
            assertEquals("ui-refactor-phone", prefs.getString("phone_source", ""))
            assertEquals("ui-refactor-health", prefs.getString("source", ""))
            assertFalse(prefs.getBoolean("location_requested", false))
            assertFalse(prefs.getBoolean("location_transfer", false))
            assertFalse(prefs.getBoolean("folder_share_travel", false))
            assertFalse(PlaybackHistory.enabled(context))
            compose.onNode(hasText("Settings") and hasClickAction()).performClick()
            compose.onNodeWithText("Shared-folder sync").performScrollTo().assertIsDisplayed()
            compose.onNode(hasText("Today") and hasClickAction()).performClick()
            compose.onNodeWithText("Start counting").performScrollTo().assertIsDisplayed()
        }
    }
}
