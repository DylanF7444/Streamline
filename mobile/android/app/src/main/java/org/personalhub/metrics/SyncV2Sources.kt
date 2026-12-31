package org.personalhub.metrics

import android.content.Context
import androidx.sqlite.db.SupportSQLiteDatabase
import java.time.Instant
import java.util.UUID
import org.json.JSONArray
import org.json.JSONObject

internal object SyncV2Sources {
    data class Source(val name: String, val kind: String, val collection: String,
                      val origin: String, val db: SupportSQLiteDatabase, val category: String = kind)
    fun open(context: Context): List<Source> {
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        val health = prefs.getString("source", null) ?: UUID.randomUUID().toString().also { check(prefs.edit().putString("source", it).commit()) }
        val phone = StepProfile.phoneSource(context)
        return listOf(
            Source("phone-steps", "steps", "measurements", phone, QueueDatabase.phone(context).openHelper.writableDatabase),
            Source("health-steps", "steps", "measurements", health, QueueDatabase.get(context).openHelper.writableDatabase),
            Source("travel", "travel", "locations", phone, LocationDatabase.get(context).openHelper.writableDatabase),
            Source("usage", "usage", "phone_usage", phone, ScreenTimeDatabase.get(context).openHelper.writableDatabase),
            Source("usage-events", "events", "usage_events", phone, UsageEventDatabase.get(context).openHelper.writableDatabase, "usage"),
            Source("playback", "playback", "media_usage", PlaybackHistory.device(context), PlaybackDatabase.get(context).openHelper.writableDatabase),
        )
    }
    fun selected(context: Context): Set<String> {
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        return listOf("steps", "usage", "travel", "playback").filter { prefs.getBoolean("folder_share_$it", false) }.toSet()
    }
    /** [kind] is the sharing category the user turned off, which can cover several recorders. */
    fun disable(context: Context, kind: String? = null) {
        for (source in open(context).filter { kind == null || it.category == kind })
            SyncV2NativeCapture.configure(source.db, source.kind, false)
    }
    fun bridgePage(context: Context, source: Source, page: List<SyncV2NativeCapture.Raw>,
                   identity: JSONObject, store: SyncV2Store, validate: (JSONObject) -> Unit, check: () -> Unit): Int {
        var invalid = 0
        val valid = mutableListOf<Pair<SyncV2NativeCapture.Raw, JSONObject>>()
        // Reject native images before entering the central page transaction.
        // Only valid rows can receive a journal sequence or bridge receipt.
        for(raw in page) {
            check()
            try {
                val record = record(context, source, raw); val payload = record.getJSONObject("payload")
                val candidate = SyncV2Wire.identity(identity).put("sequence", 1).put("kind", "upsert")
                    .put("record_id", record.getString("record_id")).put("updated_at", record.getString("updated_at"))
                    .put("payload", payload).put("parents", JSONArray()).put("family_id", JSONObject.NULL)
                    .put("source_revision", payload.getJSONObject("data").opt("revision") ?: JSONObject.NULL)
                validate(candidate); valid.add(raw to record)
            } catch (_: IllegalArgumentException) { SyncV2NativeCapture.quarantineInvalid(source.db, raw.id); invalid++ }
              catch (_: org.json.JSONException) { SyncV2NativeCapture.quarantineInvalid(source.db, raw.id); invalid++ }
        }
        store.transaction {
            for((raw, record) in valid) {
                check()
                store.appendLocal(identity, record, source.name, raw.id, SyncV2Wire.hash(raw.payload.toByteArray()), validate)
            }
        }
        source.db.beginTransaction()
        try { valid.forEach { SyncV2NativeCapture.consumed(source.db, it.first.id) }; source.db.setTransactionSuccessful() }
        finally { source.db.endTransaction() }
        return invalid
    }
    fun record(context: Context, source: Source, raw: SyncV2NativeCapture.Raw): JSONObject {
        val data = SyncV2Wire.parse(raw.payload.toByteArray(), 256 * 1024)
        val native = when(source.kind) {
            "usage" -> {
                val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
                val generation = if(data.has("generation") && !data.isNull("generation")) data.getString("generation") else prefs.getString("screen_time_generation", null) ?: UUID.randomUUID().toString().also {
                    check(prefs.edit().putString("screen_time_generation", it).commit())
                }
                val spans = data.getJSONArray("spans"); require(spans.length() <= 1500)
                val intervals = (0 until spans.length()).map { i -> val span = spans.getJSONObject(i)
                    AppUsageInterval(span.getString("day"), span.getString("app"), span.getLong("start"), span.getLong("end"), span.getString("zone")) }
                ScreenTimeWire.record(source.origin, generation, AppUsage(data.getString("day"), data.getString("app"), data.getLong("durationMillis"), data.getString("timezone")), intervals)
            }
            "playback" -> PlaybackWire.record(source.origin, PlayingSpan(data.getString("id"), data.getString("app"), data.getString("title"), data.getString("artist"), data.getString("album"), data.getLong("start"), data.getLong("end")))
            else -> data
        }
        if (source.kind == "events") return UsageEventWire.record(native, Instant.now())
        val nativeId = if (source.kind == "playback") native.getString("session_id") else native.getString("record_id")
        val identifier = if (source.kind == "playback") PhoneFolderSnapshot.identity(source.collection, nativeId)
            else PhoneFolderSnapshot.identity(source.collection, source.origin, nativeId)
        return PhoneFolderSnapshot.historyRecord(source.collection, identifier, Instant.now().toString(), source.origin,
            if (source.kind == "playback") null else source.origin, native).also { record ->
                if(source.kind == "usage") {
                    val wrapper = record.getJSONObject("payload"); val app = native.getString("app")
                    PhoneAppIcons.label(context, app)?.let { wrapper.put("app_label", it) }
                    PhoneAppIcons.capture(context, app)?.let { wrapper.put("icon_rgba", it) }
                }
            }
    }
}
