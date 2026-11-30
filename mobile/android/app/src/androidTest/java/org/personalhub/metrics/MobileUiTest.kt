package org.personalhub.metrics

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class MobileUiTest {
    @get:Rule val compose = createEmptyComposeRule()

    @Test
    fun desktopStartsWithReviewAndCanOpenCaptureAndPhoneControls() {
        val context =
            androidx.test.platform.app.InstrumentationRegistry.getInstrumentation().targetContext
        CredentialStore(context, storageName = "private-mobile-workspace").clear()
        ActivityScenario.launch(MainActivity::class.java).use {
            compose.onNodeWithText("PC data and mobile capture").assertExists()
            compose.onNodeWithText("Refresh from desktop").performScrollTo().assertIsDisplayed()
            compose.onNodeWithText("Capture (0)").performScrollTo().performClick()
            compose.onNodeWithText("Save to phone queue").performScrollTo().assertIsNotEnabled()
            compose.onNodeWithText("Phone & connection").performScrollTo().performClick()
            compose
                .onNodeWithText("Connect to Personal Hub / Settings")
                .performScrollTo()
                .assertIsDisplayed()
        }
    }
}
