package org.personalhub.metrics

import android.content.Context
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Emulator only. The clock is stopped mid-animation to check what a person can already use. */
@RunWith(AndroidJUnit4::class)
class CompanionMotionUiTest {
    @get:Rule val compose = createEmptyComposeRule()

    @Before
    fun reset() {
        InstrumentationRegistry.getInstrumentation()
            .targetContext
            .getSharedPreferences("metrics", Context.MODE_PRIVATE)
            .edit()
            .clear()
            .putString("step_source", "phone")
            .putString("timezone", "UTC")
            .commit()
    }

    private fun show(content: @androidx.compose.runtime.Composable () -> Unit, check: () -> Unit) {
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            scenario.onActivity { (it as ComponentActivity).setContent { content() } }
            compose.waitForIdle()
            check()
        }
    }

    /** A node counts as displayed even when it is transparent, so look at its pixels. */
    private fun assertPainted(text: String) {
        compose.waitForIdle()
        val image = compose.onNodeWithText(text).captureToImage().asAndroidBitmap()
        val colors = HashSet<Int>()
        for (x in 0 until image.width) for (y in 0 until image.height) colors.add(image.getPixel(x, y))
        assertTrue("$text is not painted", colors.size > 2)
    }

    @Test
    fun tabsRespondWhileThePreviousPageIsStillArriving() {
        var page by mutableStateOf("Today")
        show({ CompanionWorkspace(page, { page = it }) { Text("Page $page") } }) {
            compose.mainClock.autoAdvance = false
            for (name in listOf("Travel", "Listening", "Settings")) {
                compose.onNode(hasText(name) and hasClickAction()).performClick()
                compose.mainClock.advanceTimeBy(32)
                compose.onNodeWithText("Page $name").assertExists()
            }
            compose.mainClock.autoAdvance = true
            compose.onNodeWithText("Page Settings").assertIsDisplayed()
            assertPainted("Page Settings")
        }
    }

    @Test
    fun closedRowsAreGoneAndOpenRowsAreComplete() {
        var open by mutableStateOf(false)
        show({ Disclosure(open) { Text("Details") } }) {
            compose.onNodeWithText("Details").assertDoesNotExist()
            compose.runOnIdle { open = true }
            compose.onNodeWithText("Details").assertIsDisplayed()
            assertPainted("Details")
            compose.runOnIdle { open = false }
            compose.waitForIdle()
            compose.onNodeWithText("Details").assertDoesNotExist()
        }
    }

    @Test
    fun aRollingTotalAlwaysReportsItsExactValue() {
        var total by mutableStateOf<Long?>(1000)
        show({ RollingTotal(total) }) {
            compose.mainClock.autoAdvance = false
            compose.runOnUiThread { total = 9876 }
            compose.mainClock.advanceTimeBy(64)
            assertEquals(1, compose.onAllNodesWithText("9,876").fetchSemanticsNodes().size)
            compose.mainClock.autoAdvance = true
            compose.runOnIdle { total = null }
            compose.onNodeWithText("—").assertIsDisplayed()
        }
    }
}
