package org.personalhub.metrics

import android.content.Context
import androidx.compose.ui.test.assertIsOff
import androidx.compose.ui.test.assertIsOn
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.work.WorkManager
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.await
import androidx.work.impl.WorkManagerImpl
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertFalse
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
    fun folderSharingChoiceSurvivesActivityRecreation() {
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            compose.onNode(hasText("Settings") and hasClickAction()).performClick()
            compose.onNodeWithText("Share phone step history").performScrollTo().assertIsOff().performClick().assertIsOn()
            assertEquals(true, prefs.getBoolean("folder_share_steps", false))
            scenario.recreate()
            compose.onNode(hasText("Settings") and hasClickAction()).performClick()
            compose.onNodeWithText("Share phone step history").performScrollTo().assertIsOn()
            compose.onNodeWithText("Pair with Personal Hub").assertDoesNotExist()
        }
    }

    @Suppress("RestrictedApi")
    @Test
    fun failedPeriodicSyncIsReplacedWithoutChangingSharingChoices() = runBlocking {
        prefs.edit().putBoolean("folder_sync_configured", true)
            .putBoolean("folder_sync_automatic", true)
            .putBoolean("folder_share_travel", true).commit()
        val manager = WorkManager.getInstance(context) as WorkManagerImpl
        val old = PeriodicWorkRequestBuilder<AutoSyncWorker>(15, TimeUnit.MINUTES)
            .setInitialDelay(1, TimeUnit.DAYS).build()
        withTimeout(10_000) {
            manager.enqueueUniquePeriodicWork(AutoSync.WORK_NAME, ExistingPeriodicWorkPolicy.KEEP, old).await()
        }
        val dao = manager.workDatabase.workSpecDao()
        // Reproduce the persisted terminal state left by an earlier worker failure.
        dao.setState(WorkInfo.State.FAILED, old.id.toString())
        withTimeout(10_000) {
            manager.enqueueUniquePeriodicWork(AutoSync.WORK_NAME, ExistingPeriodicWorkPolicy.UPDATE,
                PeriodicWorkRequestBuilder<AutoSyncWorker>(15, TimeUnit.MINUTES).build()).await()
        }
        assertEquals(WorkInfo.State.FAILED, dao.getWorkSpec(old.id.toString())!!.state)
        withTimeout(10_000) { AutoSync.schedule(context).await() }
        val repaired = dao.getWorkSpecIdAndStatesForName(AutoSync.WORK_NAME)
            .single { !it.state.isFinished }
        assertNotEquals(old.id.toString(), repaired.id)
        assertFalse(repaired.state.isFinished)
        assertEquals(true, prefs.getBoolean("folder_share_travel", false))
        assertEquals(true, prefs.getBoolean("folder_sync_automatic", false))
    }

    @Suppress("RestrictedApi")
    @Test
    fun healthyPeriodicSyncKeepsItsIdentityAndEnqueueTimeWhenIntervalChanges() = runBlocking {
        prefs.edit().putBoolean("folder_sync_configured", true)
            .putBoolean("folder_sync_automatic", true).putInt("sync_interval_minutes", 30).commit()
        val manager = WorkManager.getInstance(context) as WorkManagerImpl
        val old = PeriodicWorkRequestBuilder<AutoSyncWorker>(15, TimeUnit.MINUTES)
            .setInitialDelay(1, TimeUnit.DAYS).build()
        withTimeout(10_000) {
            manager.enqueueUniquePeriodicWork(AutoSync.WORK_NAME, ExistingPeriodicWorkPolicy.KEEP, old).await()
        }
        val dao = manager.workDatabase.workSpecDao()
        val saved = dao.getWorkSpec(old.id.toString())!!
        saved.periodCount = 2
        saved.lastEnqueueTime = System.currentTimeMillis()
        dao.updateWorkSpec(saved)
        repeat(2) { withTimeout(10_000) { AutoSync.schedule(context).await() } }
        val healthy = dao.getWorkSpec(old.id.toString())!!
        assertEquals(saved.lastEnqueueTime, healthy.lastEnqueueTime)
        assertEquals(2, healthy.periodCount)
        assertEquals(TimeUnit.MINUTES.toMillis(30), healthy.intervalDuration)
        assertEquals(listOf(old.id.toString()), dao.getWorkSpecIdAndStatesForName(AutoSync.WORK_NAME)
            .filter { !it.state.isFinished }.map { it.id })
    }
}
