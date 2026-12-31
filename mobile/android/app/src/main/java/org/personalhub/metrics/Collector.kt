package org.personalhub.metrics

import android.content.Context
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.request.AggregateRequest
import androidx.health.connect.client.request.AggregateGroupByDurationRequest
import androidx.health.connect.client.time.TimeRangeFilter
import androidx.work.*
import java.time.LocalDate
import java.time.Instant
import java.time.Duration
import java.time.ZoneId
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

interface StepAccess {
    suspend fun requireAccess(background: Boolean)

    suspend fun total(day: LocalDate, zone: ZoneId): Long?

    suspend fun buckets(day: LocalDate, zone: ZoneId): List<StepTimeBucket> = emptyList()
}

data class StepTimeBucket(val start: Instant, val end: Instant, val count: Long)

class HealthStepAccess(private val context: Context) : StepAccess {
    override suspend fun buckets(day: LocalDate, zone: ZoneId): List<StepTimeBucket> {
        val start = maxOf(day.atStartOfDay(zone).toInstant(), reportingStart())
        val dayEnd = day.plusDays(1).atStartOfDay(zone).toInstant()
        val now = Instant.now()
        if (now <= start) return emptyList()
        // Only complete 15-minute source aggregation buckets enter replay.
        val seconds = Duration.between(start, minOf(dayEnd, now)).seconds
        val end = start.plusSeconds(seconds / 900 * 900)
        if (end <= start) return emptyList()
        return HealthConnectClient.getOrCreate(context).aggregateGroupByDuration(
            AggregateGroupByDurationRequest(
                metrics = setOf(StepsRecord.COUNT_TOTAL),
                timeRangeFilter = TimeRangeFilter.between(start, end),
                timeRangeSlicer = Duration.ofMinutes(15),
            )
        ).mapNotNull { row ->
            row.result[StepsRecord.COUNT_TOTAL]?.let { StepTimeBucket(row.startTime, row.endTime, it) }
        }
    }

    private fun reportingStart(): Instant = Instant.ofEpochMilli(
        context.getSharedPreferences("metrics", Context.MODE_PRIVATE).getLong("timezone_changed_at", 0)
    )

    override suspend fun requireAccess(background: Boolean) {
        check(HealthConnectClient.getSdkStatus(context) == HealthConnectClient.SDK_AVAILABLE) {
            "Install or update Health Connect and configure a step-recording source."
        }
        val grants =
            HealthConnectClient.getOrCreate(context).permissionController.getGrantedPermissions()
        if (HealthPermission.getReadPermission(StepsRecord::class) !in grants)
            throw SecurityException("Step read permission is required")
        if (background && "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND" !in grants)
            throw SecurityException("Background read permission is required")
    }

    override suspend fun total(day: LocalDate, zone: ZoneId): Long? {
        val start = maxOf(day.atStartOfDay(zone).toInstant(), reportingStart())
        val end = day.plusDays(1).atStartOfDay(zone).toInstant()
        if (start >= end) return null
        val response =
            HealthConnectClient.getOrCreate(context)
                .aggregate(
                    AggregateRequest(
                        metrics = setOf(StepsRecord.COUNT_TOTAL),
                        timeRangeFilter =
                            TimeRangeFilter.between(
                                start,
                                day.plusDays(1).atStartOfDay(zone).toInstant(),
                            ),
                    )
                )
        return response[StepsRecord.COUNT_TOTAL]
    }
}

class Collector(
    private val context: Context,
    private val access: StepAccess = HealthStepAccess(context),
    private val fixedToday: LocalDate? = null,
    private val transfer: (suspend (String, List<Reading>) -> Unit)? = null,
) {
    private val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
    private val dao = StepProfile.database(context).readings()
    private val phone = StepProfile.phone(context)
    private val source = StepProfile.source(context)

    suspend fun run(background: Boolean = false, sync: Boolean = true): String {
        if (!phone) collectHealth(background)
        return if (sync) transferPending()
        else "Collection complete; ${dao.pendingCount()} pending records."
    }

    private suspend fun collectHealth(background: Boolean) = AppTimezone.mutex.withLock {
        access.requireAccess(background)
        val zone = AppTimezone.zone(context)
        val today = fixedToday ?: LocalDate.now(zone)
        val reconcile = prefs.getString("reconciled", "") != today.toString()
        for (daysAgo in (if (reconcile) 29 else 0) downTo 0) {
            val day = today.minusDays(daysAgo.toLong())
            val effective = Instant.ofEpochMilli(prefs.getLong("timezone_changed_at", 0))
            if (day.plusDays(1).atStartOfDay(zone).toInstant() <= effective) continue
            val buckets = access.buckets(day, zone)
            val total = access.total(day, zone)
            if (total != null) {
                val baseline = prefs.getString("timezone_health_baseline", null)
                    ?.let { org.json.JSONObject(it) }
                    ?.takeIf { it.getString("record_id") == Wire.steps(day, zone, 0).getString("record_id") }
                val savedBuckets = baseline?.optJSONArray("step_buckets")
                val previous = (0 until (savedBuckets?.length() ?: 0)).map { index ->
                    val bucket = savedBuckets!!.getJSONObject(index)
                    StepTimeBucket(Instant.parse(bucket.getString("start")),
                        Instant.parse(bucket.getString("end")), bucket.getLong("count"))
                }
                val payload = Wire.steps(day, zone, total + (baseline?.getLong("value") ?: 0), previous + buckets)
                dao.record(payload)
            }
        }
        prefs.edit().putString("reconciled", today.toString()).apply()
    }

    suspend fun transferPending(automatic: Boolean = false): String =
        transferGuard.withLock {
            if (
                automatic &&
                    (!prefs.getBoolean("auto_sync", true) || !AutoSync.transferNetwork(context))
            )
                return "Auto sync paused; readings stay queued."
            if (prefs.getString("mode", "snapshot") == "cloud") {
                repeat(10) {
                    if (prefs.getString("mode", "snapshot") != "cloud")
                        return "Cloud sync paused; readings remain queued."
                    val pending = Wire.transferPage(dao.pending().take(500))
                    val confirmed = CloudRelay.transfer(
                        context, phone, "metrics", Wire.batch(source, pending), automatic
                    ) ?: return "Cloud sync checked. ${dao.pendingCount()} updates await PC confirmation."
                    val records = confirmed.getJSONArray("records")
                    for (index in 0 until records.length()) {
                        val record = records.getJSONObject(index)
                        dao.acknowledge(record.getString("record_id"), record.getLong("revision"))
                    }
                    CloudRelay.finish(context, phone, "metrics")
                    prefs.edit().putString(
                        if (phone) "last_transfer_phone" else "last_transfer",
                        java.time.Instant.now().toString(),
                    ).apply()
                }
                return "Cloud sync checked; remaining updates stay queued."
            }
            if (prefs.getString("mode", "snapshot") == "lan") {
                val connection = if (transfer == null) CredentialStore(context).load() else null
                if (transfer == null && connection == null)
                    return "Steps queued. Pair the root device to transfer."
                if (connection != null && connection.getString("source_id") != source)
                    return "Steps queued. Pair this step source with Personal Hub."
                val client = connection?.let { RootClient(it) }
                var transferred = false
                // Bound each run even when active walking keeps revising today's record.
                for (batchIndex in 0 until 10) {
                    if (prefs.getString("mode", "snapshot") != "lan") break
                    if (
                        automatic &&
                            (!prefs.getBoolean("auto_sync", true) ||
                                !AutoSync.localNetwork(context))
                    )
                        break
                    val pending = Wire.transferPage(dao.pending())
                    if (pending.isEmpty()) break
                    if (transfer != null) transfer.invoke(source, pending)
                    else client!!.post("/v1/measurements/batches", Wire.batch(source, pending))
                    pending.forEach { dao.acknowledge(it.recordId, it.revision) }
                    transferred = true
                }
                if (transferred)
                    prefs
                        .edit()
                        .putString(
                            if (phone) "last_transfer_phone" else "last_transfer",
                            java.time.Instant.now().toString(),
                        )
                        .apply()
            }
            return "Collection complete; ${dao.pendingCount()} pending records."
        }

    companion object {
        private val transferGuard = Mutex()

        fun schedule(context: Context) {
            val request =
                PeriodicWorkRequestBuilder<CollectWorker>(15, TimeUnit.MINUTES)
                    .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                    .build()
            WorkManager.getInstance(context)
                .enqueueUniquePeriodicWork(
                    "metrics-collection",
                    ExistingPeriodicWorkPolicy.KEEP,
                    request,
                )
        }
    }
}

class CollectWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        var retry = false
        try {
            ScreenTimeHistory(applicationContext).collect()
        } catch (cancelled: kotlinx.coroutines.CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            retry = true
        }
        try {
            Collector(applicationContext).run(background = true, sync = false)
        } catch (_: SecurityException) {
            // Health permission does not prevent separately consented location transfer.
        } catch (_: IllegalStateException) {
            // A user decision requires foreground permission UI.
        } catch (cancelled: kotlinx.coroutines.CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            retry = true
        }
        return if (retry) Result.retry() else Result.success()
    }
}
