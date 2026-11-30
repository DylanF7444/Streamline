package org.personalhub.metrics

import android.content.Context
import androidx.compose.ui.test.assertIsOff
import androidx.compose.ui.test.assertIsOn
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.work.WorkManager
import androidx.work.await
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AutoSyncUiTest {
    @get:Rule val compose = createEmptyComposeRule()
    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)

    @Before
    fun reset() {
        runBlocking {
            withTimeout(10_000) { WorkManager.getInstance(context).cancelAllWork().await() }
        }
        prefs
            .edit()
            .clear()
            .putString("step_source", "phone")
            .putString("mode", "snapshot")
            .putString("timezone", "UTC")
            .commit()
    }

    @Test
    fun intervalAndPauseSurviveActivityRecreation() {
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            compose.onNodeWithText("Phone & connection").performClick()
            compose
                .onNodeWithText("Connect to Personal Hub / Settings")
                .performScrollTo()
                .performClick()
            compose.onNodeWithText("30 min").performScrollTo().performClick().assertIsSelected()
            assertEquals(30, prefs.getInt("sync_interval_minutes", 0))
            compose
                .onNodeWithContentDescription("Auto sync on local network")
                .performScrollTo()
                .assertIsOn()
                .performClick()
                .assertIsOff()
            scenario.recreate()
            compose.onNodeWithText("Phone & connection").performClick()
            compose
                .onNodeWithText("Connect to Personal Hub / Settings")
                .performScrollTo()
                .performClick()
            compose.onNodeWithText("30 min").performScrollTo().assertIsSelected()
            compose
                .onNodeWithContentDescription("Auto sync on local network")
                .performScrollTo()
                .assertIsOff()
        }
    }
}
