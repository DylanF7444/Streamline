package org.personalhub.metrics

import android.content.Context
import androidx.room.*
import java.time.Instant
import java.time.ZoneId
import java.util.UUID
import kotlin.math.*
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject

data class LocationFix(
    val latitude: Double,
    val longitude: Double,
    val accuracy: Double,
    val atMillis: Long,
    val elapsedNanos: Long,
    val provider: String = "gps",
    val mocked: Boolean = false,
)

object LocationFilter {
    fun intervalSeconds(detailed: Boolean): Long = if (detailed) 5 else 10

    fun valid(fix: LocationFix): Boolean =
        fix.latitude.isFinite() &&
            fix.longitude.isFinite() &&
            fix.accuracy.isFinite() &&
            fix.latitude in -90.0..90.0 &&
            fix.longitude in -180.0..180.0 &&
            fix.accuracy in 0.0..10000.0 &&
            fix.elapsedNanos >= 0 &&
            fix.atMillis in 946684800000L..4133980799999L &&
            fix.provider in setOf("gps", "network", "fused")

    fun keep(previous: LocationFix?, fix: LocationFix, intervalSeconds: Long): Boolean {
        if (!valid(fix)) return false
        if (previous == null) return true
        val seconds = (fix.elapsedNanos - previous.elapsedNanos) / 1_000_000_000.0
        if (seconds <= 0 || fix.atMillis <= previous.atMillis) return false
        // A coarse network fix must not pull a recent precise track across a block.
        if (seconds < 120 && previous.accuracy <= 50 && fix.accuracy > maxOf(50.0, previous.accuracy * 2))
            return false
        // Recover promptly from a coarse first fix, even before the normal interval.
        if (previous.accuracy > 50 && fix.accuracy <= 50) return true
        if (seconds < intervalSeconds) return false
        val lat1 = Math.toRadians(previous.latitude)
        val lat2 = Math.toRadians(fix.latitude)
        val value =
            sin((lat2 - lat1) / 2).pow(2) +
                cos(lat1) *
                    cos(lat2) *
                    sin(Math.toRadians(fix.longitude - previous.longitude) / 2).pow(2)
        val distance = 6371000 * 2 * asin(sqrt(value.coerceIn(0.0, 1.0)))
        return seconds >= 600 || distance >= maxOf(5.0, previous.accuracy, fix.accuracy)
    }

    fun payload(
        fix: LocationFix,
        session: String,
        zone: String,
        id: String = UUID.randomUUID().toString(),
    ): JSONObject {
        require(valid(fix))
        UUID.fromString(id)
        UUID.fromString(session)
        ZoneId.of(zone)
        return JSONObject()
            .put("record_id", id)
            .put("session_id", session)
            .put("recorded_at", Instant.ofEpochMilli(fix.atMillis).toString())
            .put("latitude", fix.latitude)
            .put("longitude", fix.longitude)
            .put("accuracy_m", fix.accuracy)
            .put("timezone", zone)
            .put("provider", fix.provider)
            .put("mocked", fix.mocked)
    }

    fun batch(source: String, rows: List<LocationPoint>): JSONObject =
        JSONObject()
            .put("format", "personal-hub-locations-v1")
            .put("source_id", source)
            .put("records", JSONArray(rows.map { JSONObject(it.payload) }))
}

@Entity(tableName = "locations")
data class LocationPoint(
    @PrimaryKey val id: String,
    val capturedAt: Long,
    val payload: String,
    val pending: Boolean = true,
)

@Dao
interface LocationDao {
    @Insert(onConflict = OnConflictStrategy.ABORT) suspend fun put(point: LocationPoint)

    @Query("SELECT * FROM locations WHERE pending = 1 ORDER BY capturedAt, id LIMIT 1000")
    suspend fun pending(): List<LocationPoint>

    @Query("SELECT * FROM locations ORDER BY capturedAt, id LIMIT 1000 OFFSET :offset")
    suspend fun page(offset: Int): List<LocationPoint>

    @Query("UPDATE locations SET pending = 0 WHERE id = :id") suspend fun acknowledge(id: String)

    @Query("SELECT count(*) FROM locations") suspend fun count(): Int

    @Query("SELECT count(*) FROM locations WHERE pending = 1") fun pendingCount(): Flow<Int>

    @Query("SELECT * FROM locations ORDER BY capturedAt DESC LIMIT 1")
    fun latest(): Flow<LocationPoint?>

    @Query("DELETE FROM locations WHERE capturedAt < :cutoff") suspend fun prune(cutoff: Long)

    @Query("DELETE FROM locations") suspend fun clear()
}

@Database(entities = [LocationPoint::class], version = 1, exportSchema = false)
abstract class LocationDatabase : RoomDatabase() {
    abstract fun locations(): LocationDao

    companion object {
        @Volatile private var instance: LocationDatabase? = null

        fun get(context: Context): LocationDatabase =
            instance
                ?: synchronized(this) {
                    instance
                        ?: Room.databaseBuilder(
                                context.applicationContext,
                                LocationDatabase::class.java,
                                "personal-hub-locations.db",
                            )
                            .build()
                            .also { instance = it }
                }
    }
}

object LocationHistory {
    val guard = Mutex()

    suspend fun clear(context: Context) =
        guard.withLock { LocationDatabase.get(context).locations().clear() }

    suspend fun sync(context: Context, automatic: Boolean = false): String =
        guard.withLock {
            val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
            val dao = LocationDatabase.get(context).locations()
            dao.prune(System.currentTimeMillis() - 90L * 86400000)
            if (!prefs.getBoolean("location_transfer", false))
                return "Travel uploads are off. Enable them in travel settings or export an encrypted file."
            if (prefs.getString("mode", "snapshot") == "cloud") {
                val source = StepProfile.phoneSource(context)
                var count = 0
                repeat(10) {
                    if (!prefs.getBoolean("location_transfer", false) || prefs.getString("mode", "snapshot") != "cloud")
                        return "Travel uploads paused; remaining samples stay queued."
                    val pending = dao.pending().take(500)
                    val confirmed = CloudRelay.transfer(
                        context, true, "locations", LocationFilter.batch(source, pending), automatic
                    ) ?: return "$count locations confirmed. Other samples wait for cloud delivery and PC confirmation."
                    val records = confirmed.getJSONArray("records")
                    for (index in 0 until records.length()) dao.acknowledge(records.getJSONObject(index).getString("record_id"))
                    CloudRelay.finish(context, true, "locations")
                    count += records.length()
                }
                return "$count locations confirmed; remaining samples stay queued."
            }
            if (prefs.getString("mode", "snapshot") != "lan")
                return "Locations stay on this phone until exported."
            if (
                automatic &&
                    (!prefs.getBoolean("auto_sync", true) || !AutoSync.localNetwork(context))
            )
                return "Auto sync paused; locations stay queued."
            val connection =
                CredentialStore(context, phone = true).load()
                    ?: return "Locations queued. Pair this phone source first."
            val source = StepProfile.phoneSource(context)
            require(connection.getString("source_id") == source)
            val client = RootClient(connection)
            var count = 0
            repeat(10) {
                val records = dao.pending()
                if (records.isEmpty()) return "Location sync complete; $count samples delivered."
                if (
                    !prefs.getBoolean("location_transfer", false) ||
                        prefs.getString("mode", "snapshot") != "lan"
                )
                    return "Travel uploads stopped. Remaining samples stay on this phone."
                if (
                    automatic &&
                        (!prefs.getBoolean("auto_sync", true) || !AutoSync.localNetwork(context))
                )
                    return "Auto sync paused; remaining locations stay queued."
                val result =
                    client.post("/v1/locations/batches", LocationFilter.batch(source, records))
                require(
                    result.getInt("accepted") +
                        result.getInt("unchanged") +
                        result.getInt("suppressed") == records.size
                )
                records.forEach { dao.acknowledge(it.id) }
                count += records.size
            }
            return "$count locations delivered. Remaining samples stay queued."
        }
}
