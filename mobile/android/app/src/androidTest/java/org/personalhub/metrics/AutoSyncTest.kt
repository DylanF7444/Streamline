package org.personalhub.metrics

import android.content.Context
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.await
import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AutoSyncTest {
    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)

    @Before
    fun reset() {
        runBlocking {
            withTimeout(10_000) { WorkManager.getInstance(context).cancelAllWork().await() }
        }
        prefs.edit().clear().putString("mode", "lan").commit()
    }

    @Test
    fun oldPairingPreferencesDoNotScheduleUploads() = runBlocking {
        for (mode in listOf("lan", "cloud", "snapshot")) {
            prefs.edit().putString("mode", mode).putBoolean("auto_sync", true).commit()
            assertFalse(AutoSync.isDue(context))
            assertNull(AutoSync.run(context, folder = { error("not authorized") }))
        }
    }

    @Test
    fun folderRetriesAtIntervalAndRespectsPauseAndCancellation() = runBlocking {
        prefs.edit().putBoolean("folder_sync_automatic", true)
            .putBoolean("folder_sync_configured", true).putInt("sync_interval_minutes", 15).commit()
        var uploads = 0
        assertNotNull(AutoSync.run(context, 1000, folder = { uploads++; "Uploaded" }))
        assertEquals(1, uploads)
        assertNull(AutoSync.run(context, 900999, folder = { error("not due") }))
        assertNotNull(AutoSync.run(context, 901000, folder = { throw IOException("offline") }))
        assertTrue(prefs.getString("last_auto_status", "")!!.contains("could not reach"))
        prefs.edit().putBoolean("folder_sync_automatic", false).commit()
        assertNull(AutoSync.run(context, 1801000, folder = { error("paused") }))
        prefs.edit().putBoolean("folder_sync_automatic", true).commit()
        try {
            AutoSync.run(context, 1801000, folder = { throw CancellationException("cancel") })
            fail("Cancellation swallowed")
        } catch (_: CancellationException) { }
    }

    @Test
    fun uniqueFolderScheduleUpdatesIntervalAndPauseCancelsIt() = runBlocking {
        prefs.edit().putBoolean("folder_sync_automatic", true).putBoolean("folder_sync_configured", true).commit()
        val manager = WorkManager.getInstance(context)
        suspend fun active() = withTimeout(10000) {
            manager.getWorkInfosForUniqueWorkFlow(AutoSync.WORK_NAME).first().filter { !it.state.isFinished }
        }
        AutoSync.schedule(context).await()
        val original = active().single()
        prefs.edit().putInt("sync_interval_minutes", 60).commit()
        AutoSync.schedule(context).await()
        assertEquals(original.id, active().single().id)
        assertEquals(3600000L, active().single().periodicityInfo!!.repeatIntervalMillis)
        prefs.edit().putBoolean("folder_sync_automatic", false).commit()
        AutoSync.schedule(context).await()
        assertTrue(active().isEmpty())
    }
}
