package org.personalhub.metrics

import android.content.Context
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.time.LocalDate
import java.time.ZoneId
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ScreenTimeTimelineUiTest {
    @get:Rule val compose = createEmptyComposeRule()

    @Test fun savedSessionsShowTimesWhilePausedAndDeleteTogether() = runBlocking<Unit>(Dispatchers.IO) {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        context.getSharedPreferences("metrics", Context.MODE_PRIVATE).edit().clear().putString("step_source", "phone").commit()
        ScreenTimeHistory(context).clear()
        val zone = ZoneId.systemDefault()
        val day = LocalDate.now(zone)
        val start = day.atTime(12, 0).atZone(zone).toInstant().toEpochMilli()
        val dao = ScreenTimeDatabase.get(context).usage()
        dao.insert(AppUsage(day.toString(), "test.timeline.reader", 60_000, zone.id))
        dao.interval(AppUsageInterval(day.toString(), "test.timeline.reader", start, start + 60_000, zone.id))
        // Home and system screens are recorded but not listed between apps.
        dao.interval(AppUsageInterval(day.toString(), "com.android.systemui", start + 60_000, start + 90_000, zone.id))
        ActivityScenario.launch(MainActivity::class.java).use {
                compose.onNode(hasText("Screen time") and hasClickAction()).performClick()
            compose.onNodeWithText("Review screen time and privacy").performScrollTo().performClick()
            compose.onNodeWithText("App timeline").performScrollTo().assertIsDisplayed()
            compose.onNodeWithText("60 sec", substring = true).performScrollTo().assertIsDisplayed()
            compose.onNodeWithText("12:01:30", substring = true).assertDoesNotExist()
            compose.onNodeWithText("Delete phone screen time history").performScrollTo().performClick()
            compose.onNodeWithText("Delete screen time").performClick()
            compose.waitUntil(5000) { runBlocking { dao.intervals(day.toString(), "test.timeline.reader").isEmpty() } }
            assertTrue(dao.intervals(day.toString(), "test.timeline.reader").isEmpty())
        }
    }
}
