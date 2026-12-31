package org.personalhub.metrics

import android.app.NotificationManager
import android.content.ComponentName
import android.content.Context
import androidx.room.*
import java.util.UUID
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

@Entity(tableName = "playing")
data class PlaybackRow(
    @PrimaryKey val id: String, val app: String, val title: String, val artist: String,
    val album: String, val start: Long, val end: Long,
) {
    fun span() = PlayingSpan(id, app, title, artist, album, start, end)
}

@Dao
interface PlaybackDao {
    @Query("SELECT * FROM playing WHERE end > :start AND start < :end ORDER BY start DESC LIMIT 100 OFFSET :offset")
    fun day(start: Long, end: Long, offset: Int): Flow<List<PlaybackRow>>
    @Query("SELECT SUM(MIN(end, :end)-MAX(start, :start)) FROM playing WHERE end > :start AND start < :end")
    fun total(start: Long, end: Long): Flow<Long?>
    @Query("SELECT * FROM playing ORDER BY start LIMIT 500 OFFSET :offset")
    suspend fun page(offset: Int): List<PlaybackRow>
    @Query("SELECT COUNT(*) FROM playing") suspend fun count(): Int
    @Insert(onConflict = OnConflictStrategy.REPLACE) suspend fun save(rows: List<PlaybackRow>)
    @Query("DELETE FROM playing WHERE end < :oldest") suspend fun prune(oldest: Long)
    @Query("DELETE FROM playing") suspend fun clear()
}

@Database(entities = [PlaybackRow::class], version = 1, exportSchema = false)
abstract class PlaybackDatabase : RoomDatabase() {
    abstract fun playback(): PlaybackDao
    companion object {
        @Volatile private var instance: PlaybackDatabase? = null
        fun get(context: Context): PlaybackDatabase = instance ?: synchronized(this) {
            instance ?: Room.databaseBuilder(context.applicationContext, PlaybackDatabase::class.java, "personal-hub-playback.db")
                .addCallback(SyncV2NativeCapture.callback("playback")).build().also { instance = it }
        }
    }
}

object PlaybackHistory {
    private val guard = Mutex()
    fun prefs(context: Context) = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
    fun granted(context: Context): Boolean = context.getSystemService(NotificationManager::class.java)
        .isNotificationListenerAccessGranted(ComponentName(context, PlaybackListener::class.java))
    fun enabled(context: Context) = prefs(context).getBoolean("playback_enabled", false)
    fun device(context: Context): String = synchronized(this) {
        prefs(context).getString("playback_device", null) ?: UUID.randomUUID().toString().replace("-", "").also {
            check(prefs(context).edit().putString("playback_device", it).commit())
        }
    }
    fun generation(context: Context) = prefs(context).getString("playback_generation", "") ?: ""
    fun setEnabled(context: Context, value: Boolean) {
        check(!value || granted(context)) { "Allow notification access first" }
        check(prefs(context).edit().putBoolean("playback_enabled", value)
            .putString("playback_generation", UUID.randomUUID().toString()).commit())
        PlaybackListener.refresh(context)
    }
    suspend fun save(context: Context, spans: List<PlayingSpan>, generation: String) = guard.withLock {
        if (!enabled(context) || !granted(context) || generation != generation(context)) return@withLock
        if (spans.isEmpty()) return@withLock
        val database = PlaybackDatabase.get(context)
        database.withTransaction {
            val dao = database.playback()
            dao.prune(System.currentTimeMillis()-30L*86400000)
            val rows = spans.map { PlaybackRow(it.id,it.app,it.title,it.artist,it.album,it.start,it.end) }
            dao.save(rows)
            check(dao.count() <= 20_000) { "Playback history is full; delete old history" }
            check(enabled(context) && granted(context) && generation == generation(context)) { "Playback recording changed" }
        }
    }
    suspend fun clear(context: Context) {
        setEnabled(context, false)
        check(prefs(context).edit().putBoolean("folder_share_playback", false).commit())
        guard.withLock { PlaybackDatabase.get(context).playback().clear() }
    }
}
