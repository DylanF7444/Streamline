package org.personalhub.metrics

import android.content.ComponentName
import android.content.Context
import android.media.MediaMetadata
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.os.SystemClock
import android.service.notification.NotificationListenerService
import kotlinx.coroutines.*

/** System-bound listener used only for media-session access. Never reads notifications. */
class PlaybackListener : NotificationListenerService() {
    private var scope: CoroutineScope? = null
    private val tracker = PlaybackTracker()
    private var generation = ""
    private var lastPrune = 0L
    override fun onListenerConnected() {
        super.onListenerConnected()
        scope?.cancel()
        tracker.reset()
        scope = CoroutineScope(SupervisorJob() + Dispatchers.IO).also { worker ->
            worker.launch {
                while (isActive) {
                    try { poll() }
                    catch (cancelled: CancellationException) { throw cancelled }
                    catch (_: SecurityException) { tracker.reset(); PlaybackHistory.setEnabled(this@PlaybackListener, false) }
                    catch (_: Exception) { tracker.reset(); state = "Playback unavailable; check access and storage" }
                    delay(5_000)
                }
            }
        }
        state = "Media access connected"
    }
    private suspend fun poll() {
        val clock = System.currentTimeMillis()
        if (clock-lastPrune > 3600000) {
            PlaybackDatabase.get(this).playback().prune(clock-30L*86400000)
            lastPrune = clock
        }
        if (!PlaybackHistory.enabled(this)) { tracker.reset(); state = "Playback recording paused"; return }
        if (!PlaybackHistory.granted(this)) { PlaybackHistory.setEnabled(this, false); tracker.reset(); return }
        val nextGeneration = PlaybackHistory.generation(this)
        if (generation != nextGeneration) { tracker.reset(); generation = nextGeneration }
        val manager = getSystemService(MediaSessionManager::class.java)
        val sessions = manager.getActiveSessions(ComponentName(this, PlaybackListener::class.java))
        check(sessions.size <= 16)
        val excluded = PlaybackHistory.prefs(this).getString("playback_excluded", "")!!.split(',').map { it.trim() }.toSet()
        val samples = sessions.mapNotNull { controller ->
            if (controller.packageName in excluded) return@mapNotNull null
            val playback = controller.playbackState ?: return@mapNotNull null
            if (playback.state != PlaybackState.STATE_PLAYING) return@mapNotNull null
            // Remote/cast sessions describe playback elsewhere, not this phone.
            if (controller.playbackInfo?.playbackType != android.media.session.MediaController.PlaybackInfo.PLAYBACK_TYPE_LOCAL) return@mapNotNull null
            val meta = controller.metadata ?: return@mapNotNull null
            val title = clean(meta.getString(MediaMetadata.METADATA_KEY_TITLE) ?: meta.getString(MediaMetadata.METADATA_KEY_DISPLAY_TITLE) ?: "")
            if (title.isBlank()) return@mapNotNull null
            MediaObservation(controller.packageName, title,
                clean(meta.getString(MediaMetadata.METADATA_KEY_ARTIST) ?: ""),
                clean(meta.getString(MediaMetadata.METADATA_KEY_ALBUM) ?: ""), playback.position.takeIf { it >= 0 })
        }
        val rows = tracker.observe(samples, System.currentTimeMillis(), SystemClock.elapsedRealtime())
        PlaybackHistory.save(this, rows, generation)
        state = if (samples.isEmpty()) "Waiting for a supported player" else "Recording playback • ${samples.size} player(s)"
    }
    private fun clean(value: String) = value.filter { !it.isISOControl() && Character.getType(it) != Character.FORMAT.toInt() }.trim().take(512)
    override fun onListenerDisconnected() {
        scope?.cancel(); scope = null; tracker.reset(); state = "Notification access disconnected; recording paused"
        // Permission removal requires an explicit enable after permission is restored.
        if (!PlaybackHistory.granted(this)) PlaybackHistory.setEnabled(this, false)
        super.onListenerDisconnected()
    }
    override fun onDestroy() { scope?.cancel(); tracker.reset(); super.onDestroy() }
    companion object {
        @Volatile var state = "Notification access not connected"; private set
        fun refresh(context: Context) {
            if (PlaybackHistory.granted(context)) requestRebind(ComponentName(context, PlaybackListener::class.java))
        }
    }
}
