package org.personalhub.metrics

import android.content.Context
import java.security.MessageDigest
import java.time.LocalDate
import java.util.UUID
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject

/** Daily revisions retain their identity across retries, transports and PC forwarding. */
object ScreenTimeWire {
    fun record(
        source: String,
        generation: String,
        value: AppUsage,
        intervals: List<AppUsageInterval> = emptyList(),
    ): JSONObject {
        require(value.durationMillis in 0..90_000_000L)
        LocalDate.parse(value.day)
        val zone = java.time.ZoneId.of(value.timezone).id
        val identity = "$source/$generation/$zone/${value.day}/${value.app}"
        return JSONObject()
            .put("record_id", UUID.nameUUIDFromBytes(identity.toByteArray(Charsets.UTF_8)).toString())
            .put("day", value.day).put("timezone", zone).put("app", value.app)
            .put("duration_millis", value.durationMillis).put("revision", value.durationMillis + 1)
            .also { record ->
                val spans = intervals.filter { it.zone == zone }.map {
                    JSONObject().put("start", java.time.Instant.ofEpochMilli(it.start).toString())
                        .put("end", java.time.Instant.ofEpochMilli(it.end).toString())
                }
                if (spans.isNotEmpty()) record.put("intervals", JSONArray(spans))
            }
    }

    fun batch(source: String, records: List<JSONObject>): JSONObject = JSONObject()
        .put("format", "personal-hub-phone-usage-v1").put("source_id", source)
        .put("records", JSONArray(records))
}

object ScreenTimeTransfer {
    private val guard = Mutex()
    const val DELIVERY_STORAGE = "private-screen-time-delivery"

    suspend fun clearDelivery(context: Context) {
        // Stop later batches before waiting for any already-started request.
        check(context.getSharedPreferences("metrics", Context.MODE_PRIVATE).edit()
            .putBoolean("screen_time_transfer", false).commit())
        guard.withLock {
            check(context.getSharedPreferences(DELIVERY_STORAGE, Context.MODE_PRIVATE)
                .edit().clear().commit()) { "Screen-time delivery cache could not be cleared. Try again." }
            CloudRelay.finish(context, true, "phone_usage")
        }
    }

    suspend fun sync(context: Context, automatic: Boolean = false): String = guard.withLock {
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        val mode = prefs.getString("mode", "snapshot")
        val allowed = {
            prefs.getBoolean("screen_time_transfer", false) &&
                prefs.getString("mode", "snapshot") == mode &&
                (!automatic || prefs.getBoolean("auto_sync", true)) &&
                (if (mode == "cloud") CloudRelay.network(context)
                 else mode == "lan" && AutoSync.localNetwork(context))
        }
        // No keys, identifiers, DNS or network access before transfer/network consent.
        if (!allowed()) return "Phone screen-time transfer is off or waiting for an allowed network."
        val source = StepProfile.phoneSource(context)
        val cloud = mode == "cloud"
        val connection = CredentialStore(context, phone = true, cloud = cloud).load()
            ?: return "Pair the phone sensor Source ID in the selected transfer mode first."
        require(connection.getString("source_id") == source)
        val target = source + mode + connection.getString(if (cloud) "mailbox" else "fingerprint")
        val targetHash = MessageDigest.getInstance("SHA-256").digest(target.toByteArray())
            .joinToString("") { "%02x".format(it) }
        val store = CredentialStore(context, storageName = DELIVERY_STORAGE)
        val state = store.load()?.takeIf { it.optString("target") == targetHash }
            ?: JSONObject().put("target", targetHash).put("acks", JSONObject())
        val acks = state.getJSONObject("acks")
        val dao = ScreenTimeDatabase.get(context).usage()
        val zone = (dao.state() ?: UsageState()).zone
        val generation = prefs.getString("screen_time_generation", null) ?: UUID.randomUUID().toString().also {
            check(prefs.edit().putString("screen_time_generation", it).commit())
        }
        acks.keys().asSequence().toList().forEach {
            val ack = acks.getJSONObject(it)
            val ackZone = runCatching {
                java.time.ZoneId.of(ack.optString("timezone", zone)).id
            }.getOrDefault(zone)
            val oldest = LocalDate.now(java.time.ZoneId.of(ackZone)).minusDays(29).toString()
            if (ack.optString("day") < oldest) acks.remove(it)
        }
        var delivered = 0
        var offset = state.optInt("offset", 0).coerceAtLeast(0)
        // One bounded run; later intervals continue remaining pages.
        repeat(50) {
            if (!allowed()) return "Screen-time transfer paused; saved totals remain on the phone."
            val page = dao.timedPage(offset)
            val pending =
                page
                    .filter {
                        it.first.day >=
                            LocalDate.now(java.time.ZoneId.of(it.first.timezone)).minusDays(29).toString()
                    }
                    .map {
                        ScreenTimeWire.record(
                            source,
                            generation,
                            it.first,
                            it.second,
                        )
                    }
                .filter { acks.optJSONObject(it.getString("record_id"))?.optLong("revision", 0) != it.getLong("revision") }
            val batch = ScreenTimeWire.batch(source, pending)
            val confirmed = if (cloud) {
                CloudRelay.transfer(context, true, "phone_usage", batch, automatic)
                    ?: return "$delivered screen-time totals confirmed; pending totals wait for PC confirmation."
            } else {
                if (pending.isNotEmpty()) {
                    if (!allowed()) return "Screen-time transfer paused."
                    val result = RootClient(connection).post("/v1/phone-usage/batches", batch)
                    require(result.getInt("accepted") + result.getInt("unchanged") + result.getInt("suppressed") == pending.size)
                }
                batch
            }
            val records = confirmed.getJSONArray("records")
            for (index in 0 until records.length()) {
                val record = records.getJSONObject(index)
                acks.put(record.getString("record_id"), JSONObject()
                    .put("revision", record.getLong("revision"))
                    .put("day", record.getString("day"))
                    .put("timezone", record.getString("timezone")))
            }
            require(acks.length() <= 25_000) { "Screen-time delivery history limit reached." }
            state.put("offset", offset)
            store.save(state)
            if (cloud) CloudRelay.finish(context, true, "phone_usage")
            delivered += records.length()
            // A receipt may acknowledge an older in-flight batch. Revisit this page
            // next run before advancing, so newer same-day revisions cannot be lost.
            if (cloud && records.toString() != batch.getJSONArray("records").toString())
                return "$delivered screen-time totals confirmed; newer revisions remain pending."
            if (page.size < 500) {
                state.put("offset", 0)
                store.save(state)
                return "Screen-time sync complete; $delivered daily app totals confirmed."
            }
            offset += page.size
            state.put("offset", offset)
            store.save(state)
        }
        "$delivered screen-time totals confirmed; remaining totals wait for the next sync."
    }
}
