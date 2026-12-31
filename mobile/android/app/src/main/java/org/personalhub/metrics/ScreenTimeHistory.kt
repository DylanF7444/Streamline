package org.personalhub.metrics

import android.app.AppOpsManager
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.os.Build
import android.os.Process
import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Transaction
import androidx.room.Query
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.room.migration.Migration
import androidx.room.withTransaction
import androidx.sqlite.db.SupportSQLiteDatabase
import java.time.Instant
import java.time.ZoneId
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

@Entity(tableName = "app_usage", primaryKeys = ["day", "app", "timezone"])
data class AppUsage(
    val day: String,
    val app: String,
    val durationMillis: Long,
    val timezone: String = ZoneId.systemDefault().id,
)

@Entity(tableName = "usage_intervals", primaryKeys = ["day", "app", "start"])
data class AppUsageInterval(
    val day: String, val app: String, val start: Long, val end: Long, val zone: String,
)

@Entity(tableName = "usage_state")
data class UsageState(
    @PrimaryKey val id: Int = 1,
    val enabled: Boolean = false,
    val cursorAt: Long = 0,
    val app: String? = null,
    val activity: String? = null,
    val interactive: Boolean = true,
    val unlocked: Boolean = true,
    val zone: String = ZoneId.systemDefault().id,
    val savedAt: Long = 0,
    val gap: Boolean = false,
)

@Dao
abstract class ScreenTimeDao {
    @Transaction
    open suspend fun timedPage(offset: Int): List<Pair<AppUsage, List<AppUsageInterval>>> =
        page(offset).map { it to intervals(it.day, it.app).filter { span -> span.zone == it.timezone } }

    @Query("SELECT * FROM usage_intervals WHERE end > :start AND start < :end AND app NOT IN (:hidden) ORDER BY start, app LIMIT :limit")
    abstract fun timelineWindow(start: Long, end: Long, limit: Int, hidden: Set<String>): Flow<List<AppUsageInterval>>

    @Query("SELECT * FROM usage_intervals WHERE day = :day ORDER BY start, app LIMIT :limit")
    abstract fun timeline(day: String, limit: Int = 201): Flow<List<AppUsageInterval>>

    @Query("SELECT * FROM usage_intervals WHERE day = :day AND app = :app ORDER BY start LIMIT 1500")
    abstract suspend fun intervals(day: String, app: String): List<AppUsageInterval>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    abstract suspend fun interval(value: AppUsageInterval)

    @Query("DELETE FROM usage_intervals WHERE zone = :zone AND day < :oldest")
    abstract suspend fun pruneIntervals(zone: String, oldest: String)

    @Query("DELETE FROM usage_intervals")
    abstract suspend fun clearIntervals()

    @Query("SELECT * FROM app_usage ORDER BY day, app, timezone LIMIT 500 OFFSET :offset")
    abstract suspend fun page(offset: Int): List<AppUsage>
    @Query("SELECT * FROM app_usage WHERE day = :day ORDER BY durationMillis DESC, app, timezone")
    abstract fun day(day: String): Flow<List<AppUsage>>

    @Query("SELECT DISTINCT timezone FROM app_usage") abstract suspend fun timezones(): List<String>

    @Query("SELECT * FROM usage_state WHERE id = 1") abstract fun observeState(): Flow<UsageState?>

    @Query("SELECT * FROM usage_state WHERE id = 1") abstract suspend fun state(): UsageState?

    @Insert(onConflict = OnConflictStrategy.REPLACE) abstract suspend fun state(value: UsageState)

    @Query(
        "UPDATE app_usage SET durationMillis = durationMillis + :amount WHERE day = :day AND app = :app AND timezone = :timezone"
    )
    abstract suspend fun increment(day: String, app: String, timezone: String, amount: Long): Int

    @Insert abstract suspend fun insert(value: AppUsage)

    @Query("DELETE FROM app_usage WHERE timezone = :timezone AND day < :oldest")
    abstract suspend fun prune(timezone: String, oldest: String)

    @Query("DELETE FROM app_usage") abstract suspend fun clear()
}

@Database(entities = [AppUsage::class, UsageState::class, AppUsageInterval::class], version = 3, exportSchema = false)
abstract class ScreenTimeDatabase : RoomDatabase() {
    abstract fun usage(): ScreenTimeDao

    companion object {
        val MIGRATION_1_2 = object : Migration(1, 2) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("CREATE TABLE IF NOT EXISTS usage_intervals (day TEXT NOT NULL, app TEXT NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL, zone TEXT NOT NULL, PRIMARY KEY(day, app, start))")
            }
        }
        val MIGRATION_2_3 =
            object : Migration(2, 3) {
                override fun migrate(database: SupportSQLiteDatabase) {
                    database.execSQL(
                        "CREATE TABLE IF NOT EXISTS `app_usage_new` (`day` TEXT NOT NULL, `app` TEXT NOT NULL, `durationMillis` INTEGER NOT NULL, `timezone` TEXT NOT NULL, PRIMARY KEY(`day`, `app`, `timezone`))"
                    )
                    database.execSQL(
                        "INSERT INTO `app_usage_new` (`day`, `app`, `durationMillis`, `timezone`) SELECT `day`, `app`, `durationMillis`, COALESCE((SELECT `zone` FROM `usage_state` WHERE `id` = 1), 'UTC') FROM `app_usage`"
                    )
                    database.execSQL("DROP TABLE `app_usage`")
                    database.execSQL("ALTER TABLE `app_usage_new` RENAME TO `app_usage`")
                }
            }
        @Volatile private var instance: ScreenTimeDatabase? = null

        fun get(context: Context): ScreenTimeDatabase =
            instance
                ?: synchronized(this) {
                    instance
                        ?: Room.databaseBuilder(
                                context.applicationContext,
                                ScreenTimeDatabase::class.java,
                                "personal-hub-screen-time.db",
                            )
                            .addMigrations(MIGRATION_1_2, MIGRATION_2_3)
                            .addCallback(SyncV2NativeCapture.callback("usage"))
                            .build()
                            .also { instance = it }
                }
    }
}

interface ScreenTimeAccess {
    fun granted(): Boolean

    fun events(start: Long, end: Long): List<UsageSignal>

    /** Home and system screens that are never the destination of an app switch. */
    fun ignored(): Set<String> = emptySet()
}

class AndroidScreenTimeAccess(private val context: Context) : ScreenTimeAccess {
    override fun ignored() = PassedOverScreens.find(context)

    @Suppress("DEPRECATION")
    override fun granted(): Boolean {
        val ops = context.getSystemService(AppOpsManager::class.java)
        val mode =
            if (Build.VERSION.SDK_INT >= 29)
                ops.unsafeCheckOpNoThrow(
                    AppOpsManager.OPSTR_GET_USAGE_STATS,
                    Process.myUid(),
                    context.packageName,
                )
            else {
                @Suppress("DEPRECATION")
                ops.checkOpNoThrow(
                    AppOpsManager.OPSTR_GET_USAGE_STATS,
                    Process.myUid(),
                    context.packageName,
                )
            }
        return mode == AppOpsManager.MODE_ALLOWED
    }

    override fun events(start: Long, end: Long): List<UsageSignal> {
        check(granted()) { "Usage access is required" }
        val source =
            checkNotNull(
                context.getSystemService(UsageStatsManager::class.java).queryEvents(start, end)
            ) {
                "Android usage history is unavailable while the device is locked"
            }
        val result = mutableListOf<UsageSignal>()
        val event = UsageEvents.Event()
        var count = 0
        while (source.hasNextEvent()) {
            check(++count <= 200_000) { "Android usage event limit exceeded" }
            source.getNextEvent(event)
            val kind =
                when (event.eventType) {
                    // Values 1/2 also cover MOVE_TO_FOREGROUND/BACKGROUND on Android 9.
                    1 -> UsageKind.RESUME
                    2 -> UsageKind.PAUSE
                    UsageEvents.Event.SCREEN_NON_INTERACTIVE -> UsageKind.SCREEN_OFF
                    UsageEvents.Event.SCREEN_INTERACTIVE -> UsageKind.SCREEN_ON
                    UsageEvents.Event.KEYGUARD_SHOWN -> UsageKind.LOCK
                    UsageEvents.Event.KEYGUARD_HIDDEN -> UsageKind.UNLOCK
                    26 -> UsageKind.SHUTDOWN
                    else -> continue
                }
            val app =
                event.packageName?.takeIf {
                    it.length in 1..255 && it.matches(Regex("[A-Za-z0-9_.]+"))
                }
            result.add(UsageSignal(event.timeStamp, kind, app, event.className?.take(512)))
        }
        return result
    }
}

/** Collection is independent from separately approved screen-time delivery. */
class ScreenTimeHistory(
    private val context: Context,
    private val access: ScreenTimeAccess = AndroidScreenTimeAccess(context),
    private val database: ScreenTimeDatabase = ScreenTimeDatabase.get(context),
    eventDatabase: UsageEventDatabase = UsageEventDatabase.get(context),
) {
    private val dao = database.usage()
    private val usageEvents = UsageEventHistory(context, eventDatabase)

    suspend fun enable(now: Long = System.currentTimeMillis()) =
        mutex.withLock {
            check(access.granted()) { "Allow Usage access in Android Settings first" }
            val old = dao.state() ?: UsageState(zone = AppTimezone.zone(context).id)
            if (!old.enabled) {
                usageEvents.enable(now)
                dao.state(
                    old.copy(
                        enabled = true,
                        cursorAt = now,
                        app = context.packageName,
                        activity = MainActivity::class.java.name,
                        interactive = true,
                        unlocked = true,
                    )
                )
            }
        }

    /** Changes the timezone used for future day boundaries while retaining all saved totals. */
    suspend fun changeTimezone(timezone: String, now: Long = System.currentTimeMillis()): Boolean {
        val nextZone = ZoneId.of(timezone).id
        return mutex.withLock {
            val old = dao.state() ?: UsageState(zone = AppTimezone.zone(context).id)
            if (old.enabled) collectLocked(now)
            val current = dao.state() ?: old
            if (current.zone == nextZone) return@withLock false
            dao.state(current.copy(zone = nextZone))
            true
        }
    }

    suspend fun collect(now: Long = System.currentTimeMillis()) =
        mutex.withLock {
            // Small delivery delay avoids committing past just-delivered Android events.
            collectLocked(now - 5_000)
        }

    suspend fun pause(now: Long = System.currentTimeMillis()) =
        mutex.withLock {
            try {
                collectLocked(now)
            } finally {
                withContext(NonCancellable) {
                    dao.state(
                        (dao.state() ?: UsageState(zone = AppTimezone.zone(context).id)).copy(
                            enabled = false,
                            cursorAt = now,
                            app = null,
                            activity = null,
                        )
                    )
                }
            }
        }

    suspend fun clear(now: Long = System.currentTimeMillis()) =
        mutex.withLock {
            val generation = java.util.UUID.randomUUID().toString()
            check(context.getSharedPreferences("metrics", Context.MODE_PRIVATE).edit()
                .putBoolean("screen_time_transfer", false)
                .putString("screen_time_generation", generation).commit())
            ScreenTimeTransfer.clearDelivery(context)
            usageEvents.clear()
            database.withTransaction {
                SyncV2NativeCapture.rotateUsageGeneration(database.openHelper.writableDatabase, generation)
                dao.clear()
                dao.clearIntervals()
                dao.state(UsageState(cursorAt = now, zone = AppTimezone.zone(context).id))
            }
        }

    private suspend fun collectLocked(end: Long) {
        val old = dao.state() ?: return
        val zone = ZoneId.of(old.zone)
        val oldestDay = Instant.ofEpochMilli(end).atZone(zone).toLocalDate().minusDays(29)
        val oldest = oldestDay.toString()
        val oldestEvent = oldestDay.atStartOfDay(zone).toInstant().toEpochMilli()
        usageEvents.prune(oldestEvent)
        for (savedZone in (dao.timezones() + old.zone).distinct()) {
            val zoneOldest =
                Instant.ofEpochMilli(end)
                    .atZone(ZoneId.of(savedZone))
                    .toLocalDate()
                    .minusDays(29)
                    .toString()
            dao.prune(savedZone, zoneOldest)
            dao.pruneIntervals(savedZone, zoneOldest)
        }
        if (!old.enabled) return
        if (!access.granted()) {
            dao.state(old.copy(enabled = false, cursorAt = end, app = null, activity = null))
            return
        }
        // A backward clock change never charges the same interval again.
        if (end <= old.cursorAt) return
        // Android retains raw events for only a few days. Never invent time across a long gap.
        val stale = end - old.cursorAt > 24 * 60 * 60 * 1000L
        val start = if (stale) end - 24 * 60 * 60 * 1000L else old.cursorAt
        val cursor =
            if (stale) UsageCursor(start)
            else UsageCursor(start, old.app, old.activity, old.interactive, old.unlocked)
        val signals = access.events(start, end)
        usageEvents.collect(signals, cursor, start, end, oldestEvent, access.ignored())
        val result = ScreenTimeMath.accumulate(cursor, signals, end, zone)
        database.withTransaction {
            for (span in result.intervals) {
                if (span.day < oldest) continue
                val saved = dao.intervals(span.day, span.app)
                val last = saved.lastOrNull { it.zone == zone.id }
                if (last != null && last.end == span.start && last.zone == zone.id)
                    dao.interval(last.copy(end = span.end))
                else if (saved.size < 1500)
                    dao.interval(AppUsageInterval(span.day, span.app, span.start, span.end, zone.id))
            }
            for ((key, amount) in result.totals) {
                if (key.day >= oldest && dao.increment(key.day, key.app, old.zone, amount) == 0)
                    dao.insert(AppUsage(key.day, key.app, amount, old.zone))
            }
            dao.state(
                old.copy(
                    cursorAt = end,
                    app = result.cursor.app,
                    activity = result.cursor.activity,
                    interactive = result.cursor.interactive,
                    unlocked = result.cursor.unlocked,
                    savedAt = end,
                    gap = old.gap || stale,
                )
            )
        }
    }

    companion object {
        private val mutex = Mutex()
    }
}
