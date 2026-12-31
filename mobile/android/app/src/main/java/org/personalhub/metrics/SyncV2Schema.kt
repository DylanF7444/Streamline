package org.personalhub.metrics

import java.time.Duration
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.util.UUID
import org.json.JSONArray
import org.json.JSONObject

/** Evaluates the checked-in schema subset emitted by the Python native contracts. */
internal class SyncV2Schema(private val schemas: JSONObject) {
    fun validate(name: String, value: Any?) {
        val root = schemas.getJSONObject(name)
        try { check(root, root, value, 0) }
        catch (error: java.time.DateTimeException) { throw IllegalArgumentException("Invalid native date or timezone", error) }
    }
    private fun check(schema: JSONObject, root: JSONObject, value: Any?, depth: Int) {
        require(depth <= 32)
        if (schema.has("\$ref")) {
            val path = schema.getString("\$ref"); require(path.startsWith("#/"))
            var referenced = root
            for (part in path.substring(2).split('/')) referenced = referenced.getJSONObject(part.replace("~1", "/").replace("~0", "~"))
            check(referenced, root, value, depth + 1); return
        }
        schema.optJSONArray("anyOf")?.let { choices ->
            require((0 until choices.length()).any { runCatching { check(choices.getJSONObject(it), root, value, depth + 1) }.isSuccess })
            return
        }
        if (schema.has("const")) require(SyncV2Wire.canonical(value) == SyncV2Wire.canonical(schema.get("const")))
        schema.optJSONArray("enum")?.let { values -> require((0 until values.length()).any { values.get(it) == value }) }
        when(schema.optString("type")) {
            "null" -> require(value == null || value == JSONObject.NULL)
            "boolean" -> require(value is Boolean)
            "integer" -> { require(value is Int || value is Long); numeric(schema, value as Number) }
            "number" -> { require(value is Number); numeric(schema, value) }
            "string" -> {
                require(value is String)
                val length = value.codePointCount(0, value.length)
                require(length >= schema.optInt("minLength", 0) && length <= schema.optInt("maxLength", Int.MAX_VALUE))
                if (schema.has("pattern")) require(Regex(schema.getString("pattern")).containsMatchIn(value))
                when(schema.optString("format")) {
                    "date-time" -> OffsetDateTime.parse(value)
                    "date" -> LocalDate.parse(value)
                    "uuid" -> require(UUID.fromString(value).toString() == value.lowercase())
                }
            }
            "object" -> {
                require(value is JSONObject)
                val required = schema.optJSONArray("required") ?: JSONArray()
                for (i in 0 until required.length()) require(value.has(required.getString(i)))
                val properties = schema.optJSONObject("properties") ?: JSONObject()
                for (name in value.keys()) {
                    if (properties.has(name)) check(properties.getJSONObject(name), root, value.get(name), depth + 1)
                    else if (schema.opt("additionalProperties") == false) throw IllegalArgumentException("Unknown native field")
                    else schema.optJSONObject("additionalProperties")?.let { check(it, root, value.get(name), depth + 1) }
                }
            }
            "array" -> {
                require(value is JSONArray)
                require(value.length() >= schema.optInt("minItems", 0) && value.length() <= schema.optInt("maxItems", 10_000))
                val items = schema.optJSONObject("items") ?: JSONObject()
                for (i in 0 until value.length()) check(items, root, value.get(i), depth + 1)
            }
        }
    }
    private fun numeric(schema: JSONObject, value: Number) {
        val number = value.toDouble(); require(number.isFinite())
        if (schema.has("minimum")) require(number >= schema.getDouble("minimum"))
        if (schema.has("maximum")) require(number <= schema.getDouble("maximum"))
        if (schema.has("exclusiveMinimum")) require(number > schema.getDouble("exclusiveMinimum"))
        if (schema.has("exclusiveMaximum")) require(number < schema.getDouble("exclusiveMaximum"))
    }
    fun history(operation: JSONObject) {
        try { historyChecked(operation) }
        catch (error: java.time.DateTimeException) { throw IllegalArgumentException("Invalid history date or timezone", error) }
    }
    private fun historyChecked(operation: JSONObject) {
        SyncV2Wire.operation(operation)
        val collection = operation.getString("collection")
        require(collection in SyncV2Wire.supported)
        if (operation.getString("kind") == "delete") return
        val wrapper = operation.getJSONObject("payload")
        validate("wrapper", wrapper)
        val data = wrapper.getJSONObject("data")
        validate(collection, data)
        val source = wrapper.optString("source_id").takeUnless { wrapper.isNull("source_id") }
        val sourced = collection in setOf("measurements", "locations", "phone_usage")
        require(!sourced || source != null && wrapper.getString("origin") == source)
        require(sourced || source == null)
        if(collection == "metric_sources") require(wrapper.getString("origin") == data.getString("source_id"))
        if(collection == "metric_definitions") require(wrapper.getString("origin") == "shared")
        val key = when(collection) {
            "metric_definitions" -> "metric_id"
            "metric_sources" -> "source_id"
            "media_usage" -> "session_id"
            else -> "record_id"
        }
        val expected = if (sourced) PhoneFolderSnapshot.identity(collection, requireNotNull(source), data.getString(key))
            else PhoneFolderSnapshot.identity(collection, data.getString(key))
        require(expected == operation.getString("record_id"))
        require((if (data.has("revision")) data.get("revision") else JSONObject.NULL) == operation.opt("source_revision"))
        if (operation.getString("kind") == "restore") require(!wrapper.isNull("restored_at"))
        if (!wrapper.isNull("icon_rgba")) {
            require(collection == "phone_usage")
            val encoded = wrapper.getString("icon_rgba")
            require(encoded.matches(Regex("[A-Za-z0-9+/]{5462}==")))
            require(java.util.Base64.getDecoder().decode(encoded).size == 4096)
        }
        if (!wrapper.isNull("app_label")) {
            require(collection == "phone_usage")
            val label = wrapper.getString("app_label")
            require(label.trim() == label && label.isNotEmpty() && label.none { it.code < 32 || it.code == 127 })
        }
        when(collection) {
            "metric_definitions" -> {
                require((data.optString("kind", "point") == "session") == (data.optString("aggregation", "latest") == "duration"))
                if (data.optString("kind") == "session") require(data.getString("unit") == "seconds")
            }
            "metric_sources" -> if (!data.isNull("reporting_timezone")) ZoneId.of(data.getString("reporting_timezone"))
            "locations" -> {
                ZoneId.of(data.getString("timezone"))
                require(OffsetDateTime.parse(data.getString("recorded_at")).year in 2000..2100)
                require(SyncV2Wire.instant(data.getString("recorded_at")).atOffset(java.time.ZoneOffset.UTC).year in 2000..2100)
            }
            "measurements" -> {
                val zone = ZoneId.of(data.optString("timezone", "UTC"))
                val start = SyncV2Wire.instant(data.getString("start"))
                val end = if (data.isNull("end")) null else SyncV2Wire.instant(data.getString("end"))
                require(end == null || end > start)
                val buckets = data.optJSONArray("step_buckets") ?: JSONArray()
                if (data.getString("metric_id") == "steps") {
                    val amount = data.getDouble("value"); require(amount >= 0 && amount % 1.0 == 0.0)
                    val day = LocalDate.parse(data.getString("reporting_date"))
                    require(start == day.atStartOfDay(zone).toInstant() && end == day.plusDays(1).atStartOfDay(zone).toInstant())
                    require(data.getString("record_id") == "steps:${data.optString("timezone", "UTC")}:$day")
                    var previous = start; var total = 0L
                    for (i in 0 until buckets.length()) {
                        val bucket = buckets.getJSONObject(i)
                        val first = SyncV2Wire.instant(bucket.getString("start")); val last = SyncV2Wire.instant(bucket.getString("end"))
                        require(first >= previous && last > first && last <= end && Duration.between(first, last).seconds <= 86400)
                        previous = last; total += bucket.getLong("count")
                    }
                    require(total <= amount)
                } else require(buckets.length() == 0)
            }
            "phone_usage" -> {
                val zone = ZoneId.of(data.getString("timezone")); val day = LocalDate.parse(data.getString("day"))
                val spans = data.optJSONArray("intervals") ?: JSONArray()
                var previous: java.time.Instant? = null; var duration = 0L
                for (i in 0 until spans.length()) {
                    val span = spans.getJSONObject(i)
                    val start = SyncV2Wire.instant(span.getString("start")); val end = SyncV2Wire.instant(span.getString("end"))
                    require(end > start && Duration.between(start, end).toMillis() <= 90_000_000)
                    require(start.atZone(zone).toLocalDate() == day && end.minusNanos(1).atZone(zone).toLocalDate() == day)
                    require(previous == null || start >= previous); previous = end
                    duration += Duration.between(start, end).toMillis()
                }
                require(duration <= data.getLong("duration_millis"))
            }
            "usage_events" -> {
                require(wrapper.getString("origin") == data.getString("device_id"))
                val hour = SyncV2Wire.instant(data.getString("hour")).atOffset(java.time.ZoneOffset.UTC)
                require(hour.minute == 0 && hour.second == 0 && hour.nano == 0 && hour.year in 2000..2100)
                val unlocks = UsageEventWire.unlocks(data); val switches = UsageEventWire.switches(data)
                require((unlocks + switches.map { it.at }).all { it in 0 until UsageEventWire.HOUR })
                require(unlocks == unlocks.sorted() && switches == switches.sortedBy { it.at })
                require(switches.all { item -> item.app.none { it.code < 32 || it.code == 127 || it in "\\/" } })
                require(data.getInt("revision") == unlocks.size + switches.size)
            }
            "media_usage" -> {
                require(source == null && wrapper.getString("origin") == data.getString("device_id"))
                val app = data.getString("app"); require(app.none { it.code < 32 || it in "\\/" })
                val duration = Duration.between(SyncV2Wire.instant(data.getString("start")), SyncV2Wire.instant(data.getString("end")))
                require(!duration.isNegative && !duration.isZero && duration <= Duration.ofSeconds(600))
            }
        }
    }
}
