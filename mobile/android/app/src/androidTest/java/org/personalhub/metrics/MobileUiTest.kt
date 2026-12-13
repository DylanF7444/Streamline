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
    fun phoneStartsWithFolderSetupAndNoPairedDesktopNavigation() {
        ActivityScenario.launch(MainActivity::class.java).use {
            compose.onNodeWithText("PC data and mobile capture").assertDoesNotExist()
            compose.onNodeWithText("Connect to Personal Hub / Settings").performScrollTo().performClick()
            compose.onNodeWithText("Direct shared-folder upload").performScrollTo().assertIsDisplayed()
        }
    }
}
