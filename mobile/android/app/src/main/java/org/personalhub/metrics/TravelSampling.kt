package org.personalhub.metrics

import kotlin.math.asin
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.sin
import kotlin.math.sqrt

/** Collection policy only: never changes coordinates or invents observations. */
class TravelSampling {
    private var anchor: LocationFix? = null
    private var lastObservedNanos = -1L
    private var lastMovementNanos = -1L
    @Volatile var stationary = false
        private set

    fun motion(atNanos: Long) {
        if (atNanos < lastObservedNanos) return
        stationary = false
        anchor = null
        lastObservedNanos = atNanos
        lastMovementNanos = atNanos
    }

    fun observe(fix: LocationFix) {
        // Network-provider switches cannot establish movement or a stationary stop.
        if (!LocationFilter.valid(fix) || fix.elapsedNanos <= lastObservedNanos) return
        if (fix.provider != "gps") return
        lastObservedNanos = fix.elapsedNanos
        if (fix.accuracy > 50) {
            motion(fix.elapsedNanos)
            return
        }
        val origin = anchor
        if (origin == null || distanceMetres(origin, fix) > max(25.0, origin.accuracy + fix.accuracy)) {
            anchor = fix
            lastMovementNanos = fix.elapsedNanos
            stationary = false
        } else if (fix.elapsedNanos - lastMovementNanos >= 120_000_000_000L) {
            stationary = true
        }
    }

    fun intervalSeconds(adaptive: Boolean, detailed: Boolean, motionSensor: Boolean): Long =
        if (adaptive && stationary) { if (motionSensor) 60L else 30L }
        else LocationFilter.intervalSeconds(detailed)

    private fun distanceMetres(a: LocationFix, b: LocationFix): Double {
        val lat1 = Math.toRadians(a.latitude)
        val lat2 = Math.toRadians(b.latitude)
        val dLat = lat2 - lat1
        val dLon = Math.toRadians(b.longitude - a.longitude)
        val haversine = sin(dLat / 2) * sin(dLat / 2) +
            cos(lat1) * cos(lat2) * sin(dLon / 2) * sin(dLon / 2)
        return 12_742_000 * asin(sqrt(haversine.coerceIn(0.0, 1.0)))
    }
}

class TravelStorageUnavailable(message: String) : IllegalStateException(message)

/** Called under LocationHistory.guard; count/prune work is amortized, not per fix. */
class LocationWriter(
    private val dao: LocationDao,
    private val maxPoints: Int = TravelStorage.MAX_POINTS,
) {
    private var count = -1
    private var maintainedAtNanos = -1L

    suspend fun save(point: LocationPoint, nowMillis: Long, elapsedNanos: Long, freeBytes: () -> Long) {
        if (count < 0 || maintainedAtNanos < 0 || elapsedNanos - maintainedAtNanos >= 60_000_000_000L || count >= maxPoints) {
            dao.prune(nowMillis - TravelStorage.RETENTION_MILLIS)
            count = dao.count()
            if (freeBytes() < TravelStorage.MIN_FREE_BYTES)
                throw TravelStorageUnavailable("Phone storage is low. Travel recording stopped; free space and start again. Saved history is preserved.")
            maintainedAtNanos = elapsedNanos
        }
        if (count >= maxPoints)
            throw TravelStorageUnavailable("Travel storage is full. Recording stopped; export or delete phone history before starting again. Saved history is preserved.")
        dao.put(point)
        count += 1
    }
}

object TravelStorage {
    // 90 days at five-second cadence is 1,555,200 points. Allow callback jitter
    // and immediate precise-GPS recovery without hitting the former six-day cap.
    const val MAX_POINTS = 2_000_000
    const val RETENTION_MILLIS = 90L * 86_400_000
    const val MIN_FREE_BYTES = 32L * 1024 * 1024

    fun signalTimeoutSeconds(intervalSeconds: Long): Long = max(30L, intervalSeconds * 2 + 10)
}
