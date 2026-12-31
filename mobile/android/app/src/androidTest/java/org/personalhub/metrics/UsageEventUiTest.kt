package org.personalhub.metrics

import android.content.Context
import android.os.Build
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.core.app.ActivityScenario
import androidx.test.platform.app.InstrumentationRegistry
import java.time.LocalDate
import java.time.ZoneId
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test

/** Clears and fills recorder history, so it runs only on an emulator. */
class UsageEventUiTest {
    @get:Rule val compose = createEmptyComposeRule()

    @Test
    fun reviewShowsCountsHoursAndExactTimesThenDeletes() = runBlocking<Unit>(Dispatchers.IO) {
        assumeTrue(Build.HARDWARE in setOf("ranchu", "goldfish"))
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
            .edit().clear().putString("step_source", "phone").commit()
        ScreenTimeHistory(context).clear()
        val dao = UsageEventDatabase.get(context).events()
        val noon = LocalDate.now(ZoneId.systemDefault()).atTime(12, 0)
            .atZone(ZoneId.systemDefault()).toInstant().toEpochMilli()
        for ((offset, unlocks) in listOf(0 to 2, 3 to 5, 7 to 1)) {
            val hour = noon + offset * UsageEventWire.HOUR
            val data = UsageEventWire.merge(
                null, "test-phone", "test", hour,
                (1L..unlocks).map { it * 60_000 },
                (1L..unlocks * 2).map {
                    AppSwitch(it * 90_000, if (it % 3 == 0L) "test.maps" else "test.reader")
                },
            )
            dao.insert(UsageEventHour(data.getString("record_id"), hour, data.toString()))
        }
        ActivityScenario.launch(MainActivity::class.java).use {
            compose.onNode(hasText("Screen time") and hasClickAction()).performClick()
            compose.onNodeWithText("Review screen time and privacy").performScrollTo().performClick()
            compose.onNodeWithText("8 unlocks • 16 app switches").performScrollTo().assertIsDisplayed()
            compose.onNodeWithContentDescription("Unlocks by hour: 12:00 2, 15:00 5, 19:00 1").assertExists()
            compose.onNodeWithText("Show unlock and switch details").performScrollTo().performClick()
            compose.onNodeWithText("Apps you switched to").performScrollTo().assertIsDisplayed()
            compose.onNodeWithText("19:03:00").performScrollTo().assertIsDisplayed()
            compose.onNodeWithText("Delete phone screen time history").performScrollTo().performClick()
            compose.onNodeWithText("Delete screen time").performClick()
            compose.waitUntil(5_000) { runBlocking { dao.page(0).isEmpty() } }
        }
    }
}
