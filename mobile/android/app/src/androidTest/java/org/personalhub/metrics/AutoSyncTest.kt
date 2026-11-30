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
    fun pauseAndSnapshotModeStopBeforeNetworkAndTransfers() = runBlocking {
        for (mode in listOf("snapshot", "lan")) {
            prefs.edit().putString("mode", mode).putBoolean("auto_sync", false).commit()
            assertNull(
                AutoSync.run(
                    context,
                    1_000,
                    { error("no network access") },
                    { error("no step transfer") },
                    { error("no travel transfer") },
                )
            )
        }
        prefs.edit().putString("mode", "snapshot").putBoolean("auto_sync", true).commit()
        assertNull(
            AutoSync.run(
                context,
                1_000,
                { error("no network access") },
                { error("no step transfer") },
                { error("no travel transfer") },
            )
        )
    }

    @Test
    fun offlineQueueWaitsAndSavedIntervalAppliesAcrossCalls() = runBlocking {
        var steps = 0
        var travel = 0
        assertNull(AutoSync.run(context, 1_000, { false }, { steps++ }, { travel++ }))
        assertEquals(0, prefs.getLong("last_auto_attempt", 0))
        assertNotNull(AutoSync.run(context, 1_000, { true }, { steps++ }, { travel++ }))
        assertEquals(1, steps)
        assertEquals(1, travel)
        assertNull(AutoSync.run(context, 900_999, { error("not due") }, { steps++ }, { travel++ }))
        assertNotNull(AutoSync.run(context, 901_000, { true }, { steps++ }, { travel++ }))
        prefs.edit().putInt("sync_interval_minutes", 30).commit()
        assertNull(
            AutoSync.run(context, 1_801_000, { error("not due") }, { steps++ }, { travel++ })
        )
        assertNotNull(AutoSync.run(context, 2_701_000, { true }, { steps++ }, { travel++ }))
        assertEquals(3, steps)
        assertEquals(3, travel)
    }

    @Test
    fun oneFailedSourceDoesNotBlockOtherTransferOrRetryEarly() = runBlocking {
        var travel = 0
        val message =
            AutoSync.run(
                context,
                1_000,
                { true },
                { throw IOException("secret must not appear") },
                { travel++ },
            )!!
        assertEquals(1, travel)
        assertTrue(message.contains("queued"))
        assertFalse(message.contains("secret"))
        assertNull(AutoSync.run(context, 2_000, { error("not due") }, {}, {}))
    }

    @Test
    fun pauseDuringStepsStopsTravelAndCancellationPropagates() = runBlocking {
        AutoSync.run(
            context,
            1_000,
            { true },
            {
                prefs.edit().putBoolean("auto_sync", false).commit()
                Unit
            },
            { error("paused") },
        )
        prefs.edit().putBoolean("auto_sync", true).remove("last_auto_attempt").commit()
        try {
            AutoSync.run(
                context,
                1_000,
                { true },
                { throw CancellationException() },
                { error("cancelled") },
            )
            fail("Cancellation must propagate")
        } catch (_: CancellationException) {
            // WorkManager/lifecycle cancellation must stop transfer.
        }
    }

    @Test
    fun encryptedPairingCanBeLoadedByANewStoreForEachSource() {
        for (phone in listOf(false, true)) {
            val store = CredentialStore(context, phone)
            try {
                store.save(
                    JSONObject()
                        .put("credential", "synthetic-credential")
                        .put("source_id", if (phone) "phone" else "health")
                )
                val reopened = CredentialStore(context, phone).load()!!
                assertEquals("synthetic-credential", reopened.getString("credential"))
                assertEquals(if (phone) "phone" else "health", reopened.getString("source_id"))
            } finally {
                store.clear()
            }
        }
    }

    @Test
    fun uniqueScheduleUpdatesIntervalAndPauseCancelsIt() = runBlocking {
        val manager = WorkManager.getInstance(context)
        suspend fun active() =
            withTimeout(10_000) {
                manager.getWorkInfosForUniqueWorkFlow(AutoSync.WORK_NAME).first().filter {
                    !it.state.isFinished
                }
            }
        AutoSync.schedule(context).await()
        val original = active().single()
        assertEquals(900_000L, original.periodicityInfo!!.repeatIntervalMillis)
        prefs.edit().putInt("sync_interval_minutes", 60).commit()
        AutoSync.schedule(context).await()
        val updated = active().single()
        assertEquals(original.id, updated.id)
        assertEquals(3_600_000L, updated.periodicityInfo!!.repeatIntervalMillis)
        prefs.edit().putBoolean("auto_sync", false).commit()
        AutoSync.schedule(context).await()
        assertTrue(active().isEmpty())
        assertEquals(
            WorkInfo.State.CANCELLED,
            manager.getWorkInfoByIdFlow(original.id).first()!!.state,
        )
    }
}
