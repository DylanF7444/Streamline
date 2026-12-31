package org.personalhub.metrics

import android.content.Context
import androidx.room.*
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase
import java.time.Instant
import java.time.ZoneId
import java.util.UUID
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
        require(intervalSeconds in setOf(5L, 10L, 30L, 60L))
        // Accuracy describes an observation; it is not a collection permission.
        // Keep weak GPS and labeled network fallback instead of erasing the day.
        if (!valid(fix) || fix.provider !in setOf("gps", "network")) return false
        if (previous == null) return true
        val seconds = (fix.elapsedNanos - previous.elapsedNanos) / 1_000_000_000.0
        if (seconds <= 0 || fix.atMillis <= previous.atMillis) return false
        if (fix.provider == "gps" && fix.accuracy <= 50 &&
            (previous.provider != "gps" || previous.accuracy > 50)) return true
        // Android callback timing jitters slightly. A 4.999 s callback must not turn
        // five-second recording into ten-second recording. Keep stationary fixes too.
        return seconds >= intervalSeconds - 0.5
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

/** Monotonic cadence across saved GPS observations, including stationary fixes. */
class LocationSamplingState {
    private var previous: LocationFix? = null
    private var recentGps: LocationFix? = null
    private var recentPreciseGps: LocationFix? = null

    fun keep(fix: LocationFix, intervalSeconds: Long, allowNetwork: Boolean = true): Boolean {
        if (!LocationFilter.valid(fix)) return false
        if (fix.provider == "gps" && (recentGps == null ||
            (fix.elapsedNanos > recentGps!!.elapsedNanos && fix.atMillis > recentGps!!.atMillis))) {
            recentGps = fix
        }
        if (fix.provider == "gps" && fix.accuracy <= 50 && (recentPreciseGps == null ||
            (fix.elapsedNanos > recentPreciseGps!!.elapsedNanos &&
                fix.atMillis > recentPreciseGps!!.atMillis))) recentPreciseGps = fix
        if (fix.provider == "network") {
            if (!allowNetwork) return false
            val precise = recentPreciseGps
            if (precise != null && fix.elapsedNanos - precise.elapsedNanos < 30_000_000_000L)
                return false
            val gps = recentGps
            if (gps != null) {
                val age = fix.elapsedNanos - gps.elapsedNanos
                // Never let delayed callbacks displace GPS. A fresh precise GPS fix
                // wins even if a network centroid claims better accuracy.
                if (age < 0 || (age < 30_000_000_000L &&
                    (gps.accuracy <= 50 || fix.accuracy >= gps.accuracy))) return false
            }
        }
        return LocationFilter.keep(previous, fix, intervalSeconds)
    }

    fun saved(fix: LocationFix) {
        previous = fix
    }
}

@Entity(tableName = "locations", indices = [
    Index(value = ["capturedAt", "id"]),
    Index(value = ["pending", "capturedAt", "id"]),
])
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

    @Query("SELECT * FROM locations ORDER BY capturedAt DESC, id DESC LIMIT 1")
    fun latest(): Flow<LocationPoint?>

    @Query("SELECT * FROM locations ORDER BY capturedAt DESC, id DESC LIMIT 1")
    suspend fun lastPoint(): LocationPoint?

    @Query("DELETE FROM locations WHERE capturedAt < :cutoff") suspend fun prune(cutoff: Long)

    @Query("DELETE FROM locations") suspend fun clear()
}

@Database(entities = [LocationPoint::class], version = 2, exportSchema = false)
abstract class LocationDatabase : RoomDatabase() {
    abstract fun locations(): LocationDao

    companion object {
        val MIGRATION_1_2 = object : Migration(1, 2) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("CREATE INDEX IF NOT EXISTS index_locations_capturedAt_id ON locations (capturedAt, id)")
                db.execSQL("CREATE INDEX IF NOT EXISTS index_locations_pending_capturedAt_id ON locations (pending, capturedAt, id)")
            }
        }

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
                            .addMigrations(MIGRATION_1_2)
                            .addCallback(SyncV2NativeCapture.callback("travel"))
                            .build()
                            .also { instance = it }
                }
    }
}

object LocationHistory {
    val guard = Mutex()
    fun generation(context: Context): String =
        context.getSharedPreferences("metrics", Context.MODE_PRIVATE).getString("location_generation", "") ?: ""

    suspend fun clear(context: Context) = guard.withLock {
        LocationDatabase.get(context).locations().clear()
        context.getSharedPreferences("metrics", Context.MODE_PRIVATE).edit()
            .remove("location_folder_last_success").remove("location_folder_last_count")
            .putString("location_generation", UUID.randomUUID().toString()).commit()
        Unit
    }

    suspend fun sync(context: Context, automatic: Boolean = false): String =
        guard.withLock {
            val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
            val dao = LocationDatabase.get(context).locations()
            dao.prune(System.currentTimeMillis() - TravelStorage.RETENTION_MILLIS)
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
