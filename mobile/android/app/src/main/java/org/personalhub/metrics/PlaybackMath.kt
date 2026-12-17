package org.personalhub.metrics

import java.time.Instant
import java.util.UUID
import org.json.JSONObject

/** Only adjacent, matching PLAYING observations count. No guessed gaps or audio capture. */
data class MediaObservation(
    val app: String, val title: String, val artist: String = "", val album: String = "",
    val position: Long? = null,
)

data class PlayingSpan(
    val id: String, val app: String, val title: String, val artist: String,
    val album: String, val start: Long, val end: Long,
)

class PlaybackTracker {
    private data class Previous(val item: MediaObservation, val wall: Long, val tick: Long, val id: String, val first: Long, val played: Long)
    private var previous = emptyMap<String, Previous>()
    fun reset() { previous = emptyMap() }

    fun observe(items: List<MediaObservation>, wall: Long, tick: Long): List<PlayingSpan> {
        require(items.size <= 16)
        val result = mutableListOf<PlayingSpan>()
        val next = mutableMapOf<String, Previous>()
        val unique = items.groupBy { it.app }.filterValues { it.size == 1 }.values.map { it.single() }
        for (item in unique) {
            require(item.app.matches(Regex("[A-Za-z0-9_.]{1,255}")))
            require(item.title.isNotBlank() && item.title.length <= 512 && item.artist.length <= 512 && item.album.length <= 512)
            val old = previous[item.app]
            var id = UUID.randomUUID().toString()
            var first = wall
            var played = 0L
            if (old != null) {
                val same = old.item.copy(position = null) == item.copy(position = null)
                val elapsed = tick - old.tick
                val repeat = item.position != null && old.item.position != null && item.position + 2_000 < old.item.position
                if (same && elapsed in 1..15_000 && kotlin.math.abs(wall-old.wall-elapsed) <= 2_000 && !repeat) {
                    played = old.played + elapsed
                    if (wall-old.first in 1..600_000) {
                        id = old.id
                        first = old.first
                        if (played >= 60_000) result.add(PlayingSpan(id, item.app, item.title, item.artist, item.album, first, wall))
                    }
                }
            }
            next[item.app] = Previous(item, wall, tick, id, first, played)
        }
        previous = next
        return result
    }
}

object PlaybackWire {
    fun record(device: String, span: PlayingSpan): JSONObject {
        require(device.matches(Regex("[a-f0-9]{32}")))
        UUID.fromString(span.id)
        require(span.start > 0 && span.end-span.start in 1..600_000)
        require(span.app.matches(Regex("[A-Za-z0-9_.]{1,255}")))
        require(span.title.isNotBlank() && span.title.length <= 512 && span.artist.length <= 512 && span.album.length <= 512)
        return JSONObject().put("session_id", span.id).put("device_id", device)
            .put("platform", "android").put("app", span.app).put("title", span.title)
            .put("artist", span.artist).put("album", span.album).put("media_kind", "unknown")
            .put("start", Instant.ofEpochMilli(span.start).toString())
            .put("end", Instant.ofEpochMilli(span.end).toString())
    }
}
