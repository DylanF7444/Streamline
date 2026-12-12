package org.personalhub.metrics

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.Operation
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

object SyncInterval {
    val choices = listOf(15, 30, 60)

    fun minutes(saved: Int): Int = saved.takeIf { it in choices } ?: 15

    fun due(now: Long, lastAttempt: Long, interval: Int): Boolean =
        lastAttempt == 0L || now < lastAttempt || now - lastAttempt >= minutes(interval) * 60_000L
}

object AutoSync {
    const val WORK_NAME = "metrics-auto-sync"
    private val guard = Mutex()

    fun transferNetwork(context: Context): Boolean =
        if (context.getSharedPreferences("metrics", Context.MODE_PRIVATE).getString("mode", "snapshot") == "cloud")
            CloudRelay.network(context)
        else localNetwork(context)

    fun isDue(context: Context, now: Long = System.currentTimeMillis()): Boolean {
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        val pairedTransfer = prefs.getBoolean("auto_sync", true) &&
            prefs.getString("mode", "snapshot") in setOf("lan", "cloud")
        val folderTransfer = prefs.getBoolean("folder_sync_automatic", false) &&
            prefs.getBoolean("folder_sync_configured", false)
        return (pairedTransfer || folderTransfer) &&
            SyncInterval.due(
                now,
                prefs.getLong("last_auto_attempt", 0),
                prefs.getInt("sync_interval_minutes", 15),
            )
    }

    fun localNetwork(context: Context): Boolean {
        val manager = context.getSystemService(ConnectivityManager::class.java)
        val capabilities = manager.getNetworkCapabilities(manager.activeNetwork) ?: return false
        return !capabilities.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) &&
            !capabilities.hasTransport(NetworkCapabilities.TRANSPORT_VPN) &&
            (capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) ||
                capabilities.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET))
    }

    fun schedule(context: Context): Operation {
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        val manager = WorkManager.getInstance(context)
        val pairedTransfer = prefs.getBoolean("auto_sync", true) &&
            prefs.getString("mode", "snapshot") in setOf("lan", "cloud")
        val folderTransfer = prefs.getBoolean("folder_sync_automatic", false) &&
            prefs.getBoolean("folder_sync_configured", false)
        if (!pairedTransfer && !folderTransfer) {
            return manager.cancelUniqueWork(WORK_NAME)
        }
        val interval = SyncInterval.minutes(prefs.getInt("sync_interval_minutes", 15))
        val request =
            PeriodicWorkRequestBuilder<AutoSyncWorker>(interval.toLong(), TimeUnit.MINUTES)
                // Check Wi-Fi/Ethernet in the worker itself: a LAN need not have internet.
                .build()
        return manager.enqueueUniquePeriodicWork(
            WORK_NAME,
            ExistingPeriodicWorkPolicy.UPDATE,
            request,
        )
    }

    suspend fun run(
        context: Context,
        now: Long = System.currentTimeMillis(),
        networkAvailable: () -> Boolean = { transferNetwork(context) },
        steps: suspend () -> Unit = { Collector(context).transferPending(automatic = true) },
        travel: suspend () -> Unit = { LocationHistory.sync(context, automatic = true) },
        usage: suspend () -> Unit = { ScreenTimeTransfer.sync(context, automatic = true) },
        folder: suspend () -> String = { PhoneFolderSync.upload(context, automatic = true) },
    ): String? =
        guard.withLock {
            val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
            if (!isDue(context, now)) return null
            val pairedTransfer = prefs.getBoolean("auto_sync", true) &&
                prefs.getString("mode", "snapshot") in setOf("lan", "cloud")
            val folderTransfer = prefs.getBoolean("folder_sync_automatic", false) &&
                prefs.getBoolean("folder_sync_configured", false)
            val pairedNetworkAvailable = pairedTransfer && networkAvailable()
            if (!folderTransfer && pairedTransfer && !pairedNetworkAvailable) return null
            prefs.edit().putLong("last_auto_attempt", now).commit()
            var failed = false
            if (folderTransfer) {
                try {
                    if (folder().startsWith("Shared-folder upload failed.")) failed = true
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    failed = true
                }
            }
            if (pairedNetworkAvailable) {
                for (transfer in listOf(steps, travel, usage)) {
                    // A user can pause transfers while an earlier batch is in flight.
                    if (
                        !prefs.getBoolean("auto_sync", true) ||
                            prefs.getString("mode", "snapshot") !in setOf("lan", "cloud")
                    )
                        break
                    try {
                        transfer()
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (_: Exception) {
                        failed = true
                    }
                }
            }
            val message =
                if (failed)
                    "Automatic sync could not reach a selected destination. Phone history is preserved; retrying at the next interval. Check folder access or the PC connection."
                else "Automatic sync checked the enabled folder and paired-PC destinations."
            prefs.edit().putString("last_auto_status", message).apply()
            message
        }
}

class AutoSyncWorker(context: Context, params: WorkerParameters) :
    CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        AutoSync.run(applicationContext)
        // Retry at the selected interval, without a separate aggressive retry loop.
        return Result.success()
    }
}
