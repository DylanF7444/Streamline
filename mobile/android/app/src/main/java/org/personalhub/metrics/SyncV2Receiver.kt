package org.personalhub.metrics

import android.database.sqlite.SQLiteDatabase
import org.json.JSONArray
import org.json.JSONObject

/** Private download staging; native read-model effects and contiguous receipts share a transaction. */
internal class SyncV2Receiver(private val store: SyncV2Store, private val protocol: SyncV2Schema,
    private val native: SyncV2Schema, private val device: String, private val incarnation: String,
    private val passphrase: String?, private val budget: SyncV2Budget, private val membership: SyncV2Membership? = null,
    private val checkpoint: Map<String, JSONObject>? = null, private val acknowledge: Boolean = true) {
    private fun decode(bytes: ByteArray, metadata: Boolean = false): JSONObject = SyncV2Wire.parse(SyncV2Wire.decode(bytes, passphrase,
        if (metadata) SyncV2Wire.COMMIT_BYTES else SyncV2Wire.BATCH_BYTES,
        if (metadata) SyncV2Wire.COMMIT_FILE_BYTES else SyncV2Wire.FILE_BYTES))
    fun stagedCursor(identity: JSONObject): JSONObject = store.readableDatabase.rawQuery(
        "SELECT cursor_json FROM inbox WHERE sid=? ORDER BY last_sequence DESC LIMIT 1", arrayOf(SyncV2Wire.stream(identity))).use {
            if (it.moveToFirst()) SyncV2Wire.parse(it.getString(0).toByteArray()) else store.cursor(identity)
        }
    fun stage(identity: JSONObject, files: SyncV2ObjectReader, recovery: SyncV2Recovery? = null): Boolean {
        budget.check()
        val cursor = stagedCursor(identity)
        val boundary = checkpoint?.get(SyncV2Wire.stream(identity))
        if(checkpoint != null && boundary == null) return false
        val retirement = membership?.limit(identity)
        val fence = if(boundary != null) minOf(retirement ?: Long.MAX_VALUE, boundary.getLong("last_sequence")) else retirement
        if(fence != null && cursor.getLong("last_sequence") >= fence) return false
        val indexBytes = try { files.read(SyncV2Wire.nextId(cursor), SyncV2Wire.COMMIT_FILE_BYTES) } catch (_: SyncV2Missing) {
            if (recovery == null || recovery.covered(identity) <= cursor.getLong("last_sequence")) return false
            recovery.read("objects", SyncV2Wire.nextId(cursor), SyncV2Wire.COMMIT_FILE_BYTES)
        }
        val index = decode(indexBytes, true); protocol.validate("next", index)
        require(fence == null || index.getLong("last_sequence") <= fence) { "Retired writer updates require explicit rejoin" }
        if(boundary != null && index.getLong("last_sequence") == boundary.getLong("last_sequence")) require(index.get("commit_id") == boundary.get("commit_id"))
        require(SyncV2Wire.canonical(SyncV2Wire.identity(index)) == SyncV2Wire.canonical(identity))
        require(index.getLong("previous_sequence") == cursor.getLong("last_sequence") && index.get("previous_commit_id") == cursor.get("commit_id"))
        val commitId = SyncV2Wire.id(index.getString("commit_id"))
        val originals = recovery?.wrap(files) ?: files
        val commit = decode(originals.read(commitId, SyncV2Wire.COMMIT_FILE_BYTES), true); protocol.validate("commit", commit)
        require(SyncV2Wire.canonical(SyncV2Wire.identity(commit)) == SyncV2Wire.canonical(identity))
        require(commit.getLong("previous_sequence") == cursor.getLong("last_sequence") && commit.get("previous_commit_id") == cursor.get("commit_id"))
        val references = commit.getJSONArray("batches"); require(references.length() in 1..8)
        var expected = cursor.getLong("last_sequence") + 1
        val seen = mutableSetOf<String>(); val operations = JSONArray()
        for (i in 0 until references.length()) {
            val reference = references.getJSONObject(i); val identifier = SyncV2Wire.id(reference.getString("object_id"))
            require(seen.add(identifier) && reference.getLong("first_sequence") == expected)
            val bytes = originals.read(identifier)
            require(bytes.size == reference.getInt("byte_count") && SyncV2Wire.hash(bytes) == reference.getString("sha256"))
            val batch = decode(bytes); protocol.validate("batch", batch)
            require(SyncV2Wire.canonical(SyncV2Wire.identity(batch)) == SyncV2Wire.canonical(identity))
            val records = batch.getJSONArray("operations"); require(records.length() == reference.getInt("operation_count"))
            for (n in 0 until records.length()) {
                val operation = SyncV2Wire.operation(records.getJSONObject(n))
                require(SyncV2Wire.canonical(SyncV2Wire.identity(operation)) == SyncV2Wire.canonical(identity))
                require(operation.getLong("sequence") == expected++)
                native.history(operation)
                operations.put(operation)
            }
            require(reference.getLong("last_sequence") == expected - 1)
        }
        require(operations.length() in 1..4096 && index.getLong("last_sequence") == expected - 1)
        val families = (0 until operations.length()).map { operations.getJSONObject(it).opt("family_id") }.toSet()
        require(families.size == 1)
        val familyId = families.single().let { if (it == JSONObject.NULL || it == null) null else it as String }
        var family: JSONObject? = null; var encodedFamily: ByteArray? = null
        if (familyId != null) {
            encodedFamily = originals.read(SyncV2Wire.id(familyId), SyncV2Wire.COMMIT_FILE_BYTES)
            family = decode(encodedFamily, true); protocol.validate("family", family)
            require(family.getString("family_id") == familyId)
            val members = family.getJSONArray("members"); val unique = mutableSetOf<String>(); var total = 0L
            var member: JSONObject? = null
            for (i in 0 until members.length()) {
                val part = members.getJSONObject(i)
                require(part.getString("profile_id") == identity.getString("profile_id") && part.getString("device_id") == identity.getString("device_id") && part.getString("incarnation_id") == identity.getString("incarnation_id"))
                require(unique.add(part.getString("collection")))
                val first = part.getLong("first_sequence"); val last = part.getLong("last_sequence"); require(last >= first)
                total += last - first + 1
                if (part.getString("collection") == identity.getString("collection")) member = part
            }
            require(total <= 50_000 && member != null)
            require(operations.getJSONObject(0).getLong("sequence") >= member.getLong("first_sequence") && expected - 1 <= member.getLong("last_sequence"))
        }
        val next = SyncV2Wire.identity(identity).put("last_sequence", expected - 1).put("commit_id", commitId)
        val encodedOperations = SyncV2Wire.canonical(operations)
        store.transaction { db ->
            val used = db.rawQuery("SELECT COALESCE(SUM(byte_count),0) FROM inbox", null).use { it.moveToFirst(); it.getLong(0) }
            require(used + encodedOperations.toByteArray().size <= 128L * 1024 * 1024)
            require(SyncV2Wire.canonical(stagedCursor(identity)) == SyncV2Wire.canonical(cursor))
            if (family != null) {
                db.rawQuery("SELECT manifest_json,encoded FROM families WHERE family_id=?", arrayOf(familyId)).use { row ->
                    if (row.moveToFirst()) require(row.getString(0) == SyncV2Wire.canonical(family) && row.getBlob(1).contentEquals(encodedFamily))
                }
                db.execSQL("INSERT OR IGNORE INTO families(family_id,manifest_json,encoded) VALUES(?,?,?)", arrayOf<Any?>(familyId, SyncV2Wire.canonical(family), encodedFamily))
            }
            db.execSQL("INSERT INTO inbox(commit_id,sid,previous_sequence,last_sequence,cursor_json,operations_json,byte_count,family_id) VALUES(?,?,?,?,?,?,?,?)",
                arrayOf<Any?>(commitId, SyncV2Wire.stream(identity), cursor.getLong("last_sequence"), expected - 1, SyncV2Wire.canonical(next), encodedOperations, encodedOperations.toByteArray().size, familyId))
        }; return true
    }
    private data class Staged(val id: String, val sid: String, val previous: Long, val last: Long,
        val cursor: JSONObject, val bytes: Long, val family: String?)
    private fun rows(where: String = "", args: Array<String>? = null): List<Staged> = store.readableDatabase.rawQuery(
        "SELECT commit_id,sid,previous_sequence,last_sequence,cursor_json,byte_count,family_id FROM inbox $where ORDER BY sid,previous_sequence LIMIT 4097", args).use { rows ->
        buildList { while(rows.moveToNext()) add(Staged(rows.getString(0), rows.getString(1), rows.getLong(2), rows.getLong(3), SyncV2Wire.parse(rows.getString(4).toByteArray()), rows.getLong(5), if(rows.isNull(6)) null else rows.getString(6))) }
    }
    fun applyOne(approved: Set<String>): Int {
        budget.check()
        val candidates = rows("WHERE previous_sequence=(SELECT MIN(i.previous_sequence) FROM inbox i WHERE i.sid=inbox.sid)")
            .sortedBy { when(it.cursor.getString("collection")) { "metric_definitions" -> 0; "metric_sources" -> 1; else -> 2 } }
        for (first in candidates) {
            if (first.cursor.getString("collection") !in approved) continue
            val fence = membership?.limit(first.cursor)
            if(fence != null && first.last > fence) continue
            if (store.cursor(first.cursor).getLong("last_sequence") != first.previous) continue
            var unit = listOf(first)
            if (first.family != null) {
                val family = store.readableDatabase.rawQuery("SELECT manifest_json FROM families WHERE family_id=?", arrayOf(first.family)).use { it.moveToFirst(); SyncV2Wire.parse(it.getString(0).toByteArray()) }
                val members = family.getJSONArray("members"); val accumulated = mutableListOf<Staged>(); var complete = true
                for (i in 0 until members.length()) {
                    val member = members.getJSONObject(i)
                    if (member.getString("collection") !in approved) { complete = false; break }
                    val fence = membership?.limit(member)
                    if(fence != null && member.getLong("last_sequence") > fence) { complete = false; break }
                    val cursor = store.cursor(member)
                    if (cursor.getLong("last_sequence") >= member.getLong("last_sequence")) continue
                    if (cursor.getLong("last_sequence") != member.getLong("first_sequence") - 1) { complete = false; break }
                    var after = cursor.getLong("last_sequence")
                    for (row in rows("WHERE family_id=? AND sid=?", arrayOf(first.family, SyncV2Wire.stream(member)))) {
                        if (row.previous != after) break
                        accumulated.add(row); after = row.last
                    }
                    if (after != member.getLong("last_sequence")) { complete = false; break }
                }
                if (!complete) continue
                unit = accumulated
            }
            if (unit.sumOf { it.bytes } > 64 * 1024 * 1024 || unit.sumOf { it.last - it.previous } > 50_000) continue
            try {
                return store.transaction { db ->
                    var count = 0; val touched = mutableSetOf<Pair<String, String>>()
                    for (row in unit) {
                        val operations = db.rawQuery("SELECT operations_json FROM inbox WHERE commit_id=?", arrayOf(row.id)).use { it.moveToFirst(); JSONArray(it.getString(0)) }
                        require(store.cursor(row.cursor).getLong("last_sequence") == row.previous)
                        for (i in 0 until operations.length()) {
                            val operation = operations.getJSONObject(i); native.history(operation)
                            require(operation.getLong("sequence") == row.previous + i + 1)
                            store.record(db, operation, false)
                            touched.add(operation.getString("collection") to operation.getString("record_id")); count++
                        }
                        val checksum = SyncV2Wire.hash((SyncV2Wire.canonical(row.cursor) + (0 until operations.length()).joinToString("") { SyncV2Wire.canonical(operations.getJSONObject(it)) }).toByteArray())
                        db.execSQL("INSERT INTO received(commit_id,sid,last_sequence,digest) VALUES(?,?,?,?)", arrayOf<Any>(row.id, row.sid, row.last, checksum))
                        store.ensure(db, SyncV2Wire.identity(row.cursor))
                        db.execSQL("UPDATE streams SET received_sequence=?,received_commit=? WHERE sid=?", arrayOf<Any>(row.last, row.id, row.sid))
                        val ack = JSONObject().put("format", "personal-hub-sync-applied-v2").put("receiver_device_id", device).put("receiver_incarnation_id", incarnation).put("cursor", row.cursor)
                        val text = SyncV2Wire.canonical(ack); val id = SyncV2Wire.hash(text.toByteArray()).take(32)
                        if(acknowledge) db.execSQL("INSERT OR IGNORE INTO ack_outbox(ack_id,manifest_json) VALUES(?,?)", arrayOf(id, text))
                        db.execSQL("DELETE FROM inbox WHERE commit_id=?", arrayOf(row.id))
                    }
                    for ((collection, record) in touched.sortedBy { when(it.first) { "metric_definitions" -> 0; "metric_sources" -> 1; else -> 2 } }) {
                        val winner = store.heads(db, collection, record).maxWith(compareBy<JSONObject>(
                            { it.getString("kind") == "delete" }, { if(it.isNull("source_revision")) 0L else it.getLong("source_revision") },
                            { it.getString("device_id") }, { it.getString("incarnation_id") }, { it.getLong("sequence") }))
                        if (validateDependencies(db, winner)) db.execSQL("INSERT OR REPLACE INTO history(collection,record_id,operation_json,deleted) VALUES(?,?,?,?)", arrayOf<Any>(collection, record, SyncV2Wire.canonical(winner), if(winner.getString("kind") == "delete") 1 else 0))
                    }
                    budget.check(); count
                }
            } catch (error: IllegalArgumentException) { /* Keep this unit staged; healthy streams may progress. */ }
        }; return 0
    }
    private fun validateDependencies(db: SQLiteDatabase, operation: JSONObject): Boolean {
        if (operation.getString("kind") == "delete") return true
        val collection = operation.getString("collection"); val wrapper = operation.getJSONObject("payload"); val data = wrapper.getJSONObject("data")
        fun known(kind: String, id: String): JSONObject? = db.rawQuery("SELECT operation_json FROM history WHERE collection=? AND record_id=? AND deleted=0", arrayOf(kind, id)).use {
            if (it.moveToFirst()) SyncV2Wire.parse(it.getString(0).toByteArray()).getJSONObject("payload").getJSONObject("data") else null
        }
        if (collection == "metric_sources") {
            val ids = data.getJSONArray("metric_ids")
            for (i in 0 until ids.length()) require(known("metric_definitions", PhoneFolderSnapshot.identity("metric_definitions", ids.getString(i))) != null)
        }
        if (collection in setOf("measurements", "locations", "phone_usage")) {
            val source = requireNotNull(known("metric_sources", PhoneFolderSnapshot.identity("metric_sources", wrapper.getString("source_id"))))
            if (collection == "measurements") {
                val definition = requireNotNull(known("metric_definitions", PhoneFolderSnapshot.identity("metric_definitions", data.getString("metric_id"))))
                require(data.getString("unit") == definition.getString("unit"))
                when(definition.optString("kind", "point")) {
                    "point" -> require(!data.isNull("value") && data.isNull("end"))
                    "interval" -> require(!data.isNull("value") && !data.isNull("end"))
                    "session" -> require(data.isNull("value") && !data.isNull("end"))
                }
                require((0 until source.getJSONArray("metric_ids").length()).any { source.getJSONArray("metric_ids").getString(it) == data.getString("metric_id") })
            }
        }
        db.rawQuery("SELECT operation_json FROM history WHERE collection=? AND record_id=? AND deleted=0", arrayOf(collection, operation.getString("record_id"))).use { rows ->
            if (!rows.moveToFirst()) return true
            val previous = SyncV2Wire.parse(rows.getString(0).toByteArray()).getJSONObject("payload").getJSONObject("data")
            if (collection == "locations") require(SyncV2Compare.equal(collection, previous, data))
            if (collection in setOf("measurements", "phone_usage")) {
                if (data.getLong("revision") < previous.getLong("revision")) return false
                if (data.getLong("revision") == previous.getLong("revision")) require(SyncV2Compare.equal(collection, previous, data))
            }
            if (collection == "metric_definitions") require(SyncV2Compare.equal(collection, previous, data))
            if (collection == "media_usage") {
                val before = JSONObject(previous.toString()).apply { remove("end") }; val after = JSONObject(data.toString()).apply { remove("end") }
                require(SyncV2Compare.equal(collection, before, after))
                if (SyncV2Wire.instant(data.getString("end")) < SyncV2Wire.instant(previous.getString("end"))) return false
            }
        }
        return true
    }
}

internal object SyncV2Compare {
    fun equal(collection: String, left: JSONObject, right: JSONObject): Boolean {
        fun defaults(value: JSONObject): JSONObject {
            val copy = JSONObject(value.toString())
            val values: Map<String, Any> = when(collection) {
                "measurements" -> mapOf("value" to JSONObject.NULL, "end" to JSONObject.NULL, "timezone" to "UTC", "reporting_date" to JSONObject.NULL, "step_buckets" to JSONArray())
                "phone_usage" -> mapOf("intervals" to JSONArray())
                "locations" -> mapOf("provider" to "gps", "mocked" to false)
                "metric_definitions" -> mapOf("kind" to "point", "aggregation" to "latest")
                "metric_sources" -> mapOf("reporting_timezone" to JSONObject.NULL)
                "media_usage" -> mapOf("artist" to "", "album" to "", "media_kind" to "unknown")
                else -> emptyMap()
            }
            values.forEach { (key, default) -> if(!copy.has(key)) copy.put(key, default) }
            for (key in setOf("start", "end", "recorded_at")) if(!copy.isNull(key)) copy.put(key, SyncV2Wire.instant(copy.getString(key)).toString())
            return copy
        }
        return same(defaults(left), defaults(right))
    }
    private fun same(left: Any?, right: Any?): Boolean = when {
        left is Number && right is Number -> left.toDouble() == right.toDouble()
        left is JSONObject && right is JSONObject -> left.keys().asSequence().toSet() == right.keys().asSequence().toSet() && left.keys().asSequence().all { same(left.get(it), right.get(it)) }
        left is JSONArray && right is JSONArray -> left.length() == right.length() && (0 until left.length()).all { same(left.get(it), right.get(it)) }
        else -> left == right
    }
}
