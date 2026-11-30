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
import androidx.room.Query
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.room.withTransaction
import java.time.Instant
import java.time.ZoneId
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

@Entity(tableName = "app_usage", primaryKeys = ["day", "app"])
data class AppUsage(val day: String, val app: String, val durationMillis: Long)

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
    @Query("SELECT * FROM app_usage ORDER BY day, app LIMIT 500 OFFSET :offset")
    abstract suspend fun page(offset: Int): List<AppUsage>
    @Query("SELECT * FROM app_usage WHERE day = :day ORDER BY durationMillis DESC, app")
    abstract fun day(day: String): Flow<List<AppUsage>>

    @Query("SELECT * FROM usage_state WHERE id = 1") abstract fun observeState(): Flow<UsageState?>

    @Query("SELECT * FROM usage_state WHERE id = 1") abstract suspend fun state(): UsageState?

    @Insert(onConflict = OnConflictStrategy.REPLACE) abstract suspend fun state(value: UsageState)

    @Query(
        "UPDATE app_usage SET durationMillis = durationMillis + :amount WHERE day = :day AND app = :app"
    )
    abstract suspend fun increment(day: String, app: String, amount: Long): Int

    @Insert abstract suspend fun insert(value: AppUsage)

    @Query("DELETE FROM app_usage WHERE day < :oldest") abstract suspend fun prune(oldest: String)

    @Query("DELETE FROM app_usage") abstract suspend fun clear()
}

@Database(entities = [AppUsage::class, UsageState::class], version = 1, exportSchema = false)
abstract class ScreenTimeDatabase : RoomDatabase() {
    abstract fun usage(): ScreenTimeDao

    companion object {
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
                            .build()
                            .also { instance = it }
                }
    }
}

interface ScreenTimeAccess {
    fun granted(): Boolean

    fun events(start: Long, end: Long): List<UsageSignal>
}

class AndroidScreenTimeAccess(private val context: Context) : ScreenTimeAccess {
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
) {
    private val dao = database.usage()

    suspend fun enable(now: Long = System.currentTimeMillis()) =
        mutex.withLock {
            check(access.granted()) { "Allow Usage access in Android Settings first" }
            val old = dao.state() ?: UsageState()
            if (!old.enabled)
                dao.state(
                    old.copy(
                        enabled = true,
                        zone = if (old.savedAt == 0L) ZoneId.systemDefault().id else old.zone,
                        cursorAt = now,
                        app = context.packageName,
                        activity = MainActivity::class.java.name,
                        interactive = true,
                        unlocked = true,
                    )
                )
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
                        (dao.state() ?: UsageState()).copy(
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
            check(context.getSharedPreferences("metrics", Context.MODE_PRIVATE).edit()
                .putBoolean("screen_time_transfer", false)
                .putString("screen_time_generation", java.util.UUID.randomUUID().toString()).commit())
            ScreenTimeTransfer.clearDelivery(context)
            database.withTransaction {
                dao.clear()
                dao.state(UsageState(cursorAt = now))
            }
        }

    private suspend fun collectLocked(end: Long) {
        val old = dao.state() ?: return
        val zone = ZoneId.of(old.zone)
        val oldest = Instant.ofEpochMilli(end).atZone(zone).toLocalDate().minusDays(29).toString()
        dao.prune(oldest)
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
        val result = ScreenTimeMath.accumulate(cursor, access.events(start, end), end, zone)
        database.withTransaction {
            for ((key, amount) in result.totals) {
                if (key.day >= oldest && dao.increment(key.day, key.app, amount) == 0)
                    dao.insert(AppUsage(key.day, key.app, amount))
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
