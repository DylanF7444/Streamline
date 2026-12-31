package org.personalhub.metrics

import android.content.Context
import androidx.room.Entity
import androidx.room.PrimaryKey
import java.time.Instant
import java.time.ZoneId
import java.util.UUID
import kotlinx.coroutines.sync.withLock

/** A cumulative hardware counter is a baseline, never a daily total. */
@Entity(tableName = "counter_checkpoint")
data class CounterCheckpoint(
    @PrimaryKey val id: Int = 1,
    val counter: Long,
    val boot: Int,
    val elapsedNanos: Long,
    val observedAt: String? = null,
    val timezone: String? = null,
)

object CounterMath {
    fun delta(previous: CounterCheckpoint?, sample: CounterCheckpoint): Long? {
        require(sample.counter >= 0 && sample.elapsedNanos >= 0)
        if (previous == null || previous.boot != sample.boot) return 0
        if (sample.elapsedNanos <= previous.elapsedNanos) return null
        // A device reset or counter rollover establishes another baseline.
        return if (sample.counter < previous.counter) 0 else sample.counter - previous.counter
    }
}

/** Separate identities and databases prevent phone/Health Connect double counting. */
object StepProfile {
    @Synchronized
    fun phoneSource(context: Context): String {
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        return prefs.getString("phone_source", null)
            ?: UUID.randomUUID().toString().also {
                check(prefs.edit().putString("phone_source", it).commit())
            }
    }

    fun phone(context: Context): Boolean =
        context
            .getSharedPreferences("metrics", Context.MODE_PRIVATE)
            .getString("step_source", "health") == "phone"

    fun source(context: Context): String {
        if (phone(context)) return phoneSource(context)
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        val key = if (phone(context)) "phone_source" else "source"
        return prefs.getString(key, null)
            ?: UUID.randomUUID().toString().also { check(prefs.edit().putString(key, it).commit()) }
    }

    fun database(context: Context): QueueDatabase =
        if (phone(context)) QueueDatabase.phone(context) else QueueDatabase.get(context)

    suspend fun record(
        context: Context,
        sample: CounterCheckpoint,
        at: Instant,
        freshStart: Boolean = false,
    ) = AppTimezone.mutex.withLock {
        val zone = AppTimezone.zone(context)
        QueueDatabase.phone(context)
            .readings()
            .recordCounter(sample, at.atZone(zone).toLocalDate(), zone, freshStart, at)
    }
}
