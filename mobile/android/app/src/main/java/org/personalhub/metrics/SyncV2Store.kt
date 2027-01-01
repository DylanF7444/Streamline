package org.personalhub.metrics

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import java.time.Instant
import org.json.JSONArray
import org.json.JSONObject

/** Private replication database. Received observations never enter sensor Room DBs. */
internal class SyncV2Store(context: Context, contextId: String = "default") : SQLiteOpenHelper(context, "personal-hub-sync-v2-${contextId.also { require(it.matches(Regex("[a-z0-9]{1,32}"))) }}.db", null, 2) {
    override fun onConfigure(db: SQLiteDatabase) { db.setForeignKeyConstraintsEnabled(true); db.execSQL("PRAGMA synchronous=FULL") }
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execSQL("CREATE TABLE streams (sid TEXT PRIMARY KEY, identity_json TEXT NOT NULL, local_sequence INTEGER NOT NULL DEFAULT 0, prepared_sequence INTEGER NOT NULL DEFAULT 0, prepared_commit TEXT, published_sequence INTEGER NOT NULL DEFAULT 0, published_commit TEXT, received_sequence INTEGER NOT NULL DEFAULT 0, received_commit TEXT)")
        db.execSQL("CREATE TABLE operations (sid TEXT NOT NULL, sequence INTEGER NOT NULL, collection TEXT NOT NULL, record_id TEXT NOT NULL, operation_json TEXT NOT NULL, local INTEGER NOT NULL, PRIMARY KEY(sid,sequence)) WITHOUT ROWID")
        db.execSQL("CREATE INDEX operation_record ON operations(collection,record_id)")
        db.execSQL("CREATE TABLE heads (collection TEXT NOT NULL, record_id TEXT NOT NULL, sid TEXT NOT NULL, sequence INTEGER NOT NULL, PRIMARY KEY(collection,record_id,sid,sequence)) WITHOUT ROWID")
        db.execSQL("CREATE TABLE native_receipts (source TEXT NOT NULL, raw_id INTEGER NOT NULL, payload_digest TEXT NOT NULL, PRIMARY KEY(source,raw_id,payload_digest)) WITHOUT ROWID")
        db.execSQL("CREATE TABLE outbox (commit_id TEXT PRIMARY KEY, sid TEXT NOT NULL, previous_sequence INTEGER NOT NULL, last_sequence INTEGER NOT NULL, previous_commit TEXT, commit_bytes BLOB NOT NULL, index_id TEXT NOT NULL, index_bytes BLOB NOT NULL, published INTEGER NOT NULL DEFAULT 0, UNIQUE(sid,previous_sequence))")
        db.execSQL("CREATE TABLE objects (object_id TEXT PRIMARY KEY, commit_id TEXT NOT NULL, position INTEGER NOT NULL, content BLOB NOT NULL)")
        db.execSQL("CREATE TABLE inbox (commit_id TEXT PRIMARY KEY, sid TEXT NOT NULL, previous_sequence INTEGER NOT NULL, last_sequence INTEGER NOT NULL, cursor_json TEXT NOT NULL, operations_json TEXT NOT NULL, byte_count INTEGER NOT NULL, family_id TEXT, UNIQUE(sid,previous_sequence))")
        db.execSQL("CREATE TABLE families (family_id TEXT PRIMARY KEY, manifest_json TEXT NOT NULL, encoded BLOB NOT NULL)")
        db.execSQL("CREATE TABLE received (commit_id TEXT PRIMARY KEY, sid TEXT NOT NULL, last_sequence INTEGER NOT NULL, digest TEXT NOT NULL)")
        db.execSQL("CREATE TABLE ack_outbox (ack_id TEXT PRIMARY KEY, manifest_json TEXT NOT NULL, encoded BLOB, published INTEGER NOT NULL DEFAULT 0)")
        db.execSQL("CREATE TABLE history (collection TEXT NOT NULL, record_id TEXT NOT NULL, operation_json TEXT NOT NULL, deleted INTEGER NOT NULL, PRIMARY KEY(collection,record_id)) WITHOUT ROWID")
        db.execSQL("CREATE TABLE local_candidates (collection TEXT NOT NULL, record_id TEXT NOT NULL, payload TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(collection,record_id)) WITHOUT ROWID")
        createUploads(db)
    }
    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        require(oldVersion == 1 && newVersion == 2) { "Unsupported sync journal migration" }
        createUploads(db)
    }
    private fun createUploads(db: SQLiteDatabase) = db.execSQL("CREATE TABLE upload_sections (day TEXT NOT NULL, position INTEGER NOT NULL, content BLOB NOT NULL, PRIMARY KEY(day,position))")
    fun <T> transaction(action: (SQLiteDatabase) -> T): T {
        val db = writableDatabase
        // Nested callers share their owner's transaction. Android nested
        // begin/end markers can poison an outer commit after a caught error.
        if(db.inTransaction()) return action(db)
        db.beginTransaction()
        try { val result = action(db); db.setTransactionSuccessful(); return result } finally { db.endTransaction() }
    }
    fun state(key: String): String? = readableDatabase.rawQuery("SELECT value FROM state WHERE key=?", arrayOf(key)).use { if (it.moveToFirst()) it.getString(0) else null }
    fun state(key: String, value: String) { writableDatabase.execSQL("INSERT OR REPLACE INTO state(key,value) VALUES(?,?)", arrayOf(key, value)) }
    fun ensure(db: SQLiteDatabase, identity: JSONObject) {
        SyncV2Wire.identity(identity)
        db.execSQL("INSERT OR IGNORE INTO streams(sid,identity_json) VALUES(?,?)", arrayOf(SyncV2Wire.stream(identity), SyncV2Wire.canonical(identity)))
    }
    fun cursor(identity: JSONObject, kind: String = "received"): JSONObject {
        require(kind in setOf("received", "prepared", "published"))
        val cursor = SyncV2Wire.identity(identity).put("last_sequence", 0).put("commit_id", JSONObject.NULL)
        readableDatabase.rawQuery("SELECT ${kind}_sequence,${kind}_commit FROM streams WHERE sid=?", arrayOf(SyncV2Wire.stream(identity))).use {
            if (it.moveToFirst()) cursor.put("last_sequence", it.getLong(0)).put("commit_id", if (it.isNull(1)) JSONObject.NULL else it.getString(1))
        }; return cursor
    }
    fun heads(db: SQLiteDatabase, collection: String, record: String): List<JSONObject> = db.rawQuery(
        "SELECT o.operation_json FROM heads h JOIN operations o ON o.sid=h.sid AND o.sequence=h.sequence WHERE h.collection=? AND h.record_id=? ORDER BY h.sid,h.sequence LIMIT 33",
        arrayOf(collection, record)).use { rows -> buildList { while (rows.moveToNext()) add(SyncV2Wire.parse(rows.getString(0).toByteArray())) }.also { require(it.size <= 32) } }
    fun record(db: SQLiteDatabase, operation: JSONObject, local: Boolean) {
        SyncV2Wire.operation(operation)
        val identity = SyncV2Wire.identity(operation); ensure(db, identity)
        val sid = SyncV2Wire.stream(identity); val sequence = operation.getLong("sequence")
        val encoded = SyncV2Wire.canonical(operation)
        db.rawQuery("SELECT operation_json FROM operations WHERE sid=? AND sequence=?", arrayOf(sid, sequence.toString())).use { rows ->
            if (rows.moveToFirst()) { require(rows.getString(0) == encoded); return }
        }
        val collection = operation.getString("collection"); val record = operation.getString("record_id")
        val parents = operation.getJSONArray("parents")
        for (i in 0 until parents.length()) {
            val parent = parents.getJSONObject(i)
            val parentIdentity = SyncV2Wire.identity(operation).put("device_id", parent.getString("device_id")).put("incarnation_id", parent.getString("incarnation_id"))
            val parentSid = SyncV2Wire.stream(parentIdentity)
            db.rawQuery("SELECT record_id,operation_json FROM operations WHERE sid=? AND sequence=?", arrayOf(parentSid, parent.getLong("sequence").toString())).use { rows ->
                require(rows.moveToFirst() && rows.getString(0) == record)
                if (operation.getString("kind") == "upsert") require(SyncV2Wire.parse(rows.getString(1).toByteArray()).getString("kind") != "delete")
            }
            db.execSQL("DELETE FROM heads WHERE collection=? AND record_id=? AND sid=? AND sequence=?", arrayOf(collection, record, parentSid, parent.getLong("sequence")))
        }
        db.execSQL("INSERT INTO operations(sid,sequence,collection,record_id,operation_json,local) VALUES(?,?,?,?,?,?)", arrayOf(sid, sequence, collection, record, encoded, if (local) 1 else 0))
        db.execSQL("INSERT INTO heads(collection,record_id,sid,sequence) VALUES(?,?,?,?)", arrayOf(collection, record, sid, sequence))
    }
    fun appendLocal(identity: JSONObject, record: JSONObject, source: String? = null, rawId: Long? = null, rawDigest: String? = null,
                    validate: (JSONObject) -> Unit = {}): Boolean = transaction { db ->
        val digest = rawDigest ?: SyncV2Wire.hash(SyncV2Wire.bytes(record.getJSONObject("payload")))
        require(digest.matches(Regex("[a-f0-9]{64}")))
        if (source != null && rawId != null) db.rawQuery("SELECT 1 FROM native_receipts WHERE source=? AND raw_id=? AND payload_digest=?", arrayOf(source, rawId.toString(), digest)).use {
            if (it.moveToFirst()) return@transaction false
        }
        val collection = identity.getString("collection"); val recordId = record.getString("record_id")
        val payload = record.getJSONObject("payload")
        val heads = heads(db, collection, recordId)
        val current = heads.filter { it.getString("kind") != "delete" }.maxByOrNull { it.optLong("source_revision", 0) }
        var stale = false
        if(current != null) {
            val before = current.getJSONObject("payload").getJSONObject("data"); val after = payload.getJSONObject("data")
            if(collection == "measurements") stale = after.getLong("revision") < before.getLong("revision") ||
                after.getLong("revision") == before.getLong("revision") && !SyncV2Compare.equal(collection, before, after)
            if(collection == "phone_usage") stale = after.getLong("duration_millis") < before.getLong("duration_millis")
            if(collection == "usage_events") stale = after.getLong("revision") < before.getLong("revision")
            if(collection in setOf("locations", "metric_definitions")) stale = !SyncV2Compare.equal(collection, before, after)
            if(collection == "media_usage") {
                val left = JSONObject(before.toString()).apply { remove("end") }; val right = JSONObject(after.toString()).apply { remove("end") }
                stale = !SyncV2Compare.equal(collection, left, right) || SyncV2Wire.instant(after.getString("end")) < SyncV2Wire.instant(before.getString("end"))
            }
        }
        if (collection == "phone_usage" && heads.isNotEmpty() && !stale) {
            val previous = heads.filter { it.getString("kind") != "delete" }.maxByOrNull { it.optLong("source_revision", 0) }
            if (previous != null) {
                val before = JSONObject(previous.getJSONObject("payload").getJSONObject("data").toString()).apply { remove("revision") }
                val after = JSONObject(payload.getJSONObject("data").toString()).apply { remove("revision") }
                val revision = if (SyncV2Compare.equal(collection, before, after)) previous.getLong("source_revision")
                    else maxOf(payload.getJSONObject("data").getLong("revision"), previous.getLong("source_revision") + 1)
                require(revision <= SyncV2Wire.MAX_SEQUENCE)
                payload.getJSONObject("data").put("revision", revision)
            }
        }
        // Usage events name their phone as origin; removing that phone also stops them.
        val sourceId = if(collection == "usage_events") payload.getString("origin")
            else payload.optString("source_id").takeUnless { payload.isNull("source_id") }
        val sourceDeleted = sourceId != null && this.heads(db, "metric_sources", PhoneFolderSnapshot.identity("metric_sources", sourceId)).any { it.getString("kind") == "delete" }
        val suppressed = heads.any { it.getString("kind") == "delete" } || sourceDeleted
        if(suppressed || stale) db.execSQL("INSERT OR REPLACE INTO local_candidates(collection,record_id,payload,updated_at) VALUES(?,?,?,?)", arrayOf(collection, recordId, SyncV2Wire.canonical(payload), record.getString("updated_at")))
        else db.execSQL("DELETE FROM local_candidates WHERE collection=? AND record_id=?", arrayOf(collection, recordId))
        val same = heads.size == 1 && heads[0].getString("kind") != "delete" && samePortable(collection, heads[0].getJSONObject("payload"), payload)
        if (!suppressed && !stale && !same) {
            ensure(db, identity)
            val sid = SyncV2Wire.stream(identity)
            val previousSequence = db.rawQuery("SELECT local_sequence FROM streams WHERE sid=?", arrayOf(sid)).use { it.moveToFirst(); it.getLong(0) }
            require(previousSequence < SyncV2Wire.MAX_SEQUENCE)
            val sequence = previousSequence + 1
            require(sequence in 1..SyncV2Wire.MAX_SEQUENCE)
            val parents = JSONArray(heads.map { head -> JSONObject().put("device_id", head.getString("device_id")).put("incarnation_id", head.getString("incarnation_id")).put("sequence", head.getLong("sequence")) })
            val data = payload.getJSONObject("data")
            val operation = SyncV2Wire.identity(identity).put("sequence", sequence).put("kind", "upsert")
                .put("record_id", recordId).put("updated_at", record.getString("updated_at")).put("payload", payload)
                .put("source_revision", if (data.has("revision")) data.get("revision") else JSONObject.NULL)
                .put("parents", parents).put("family_id", JSONObject.NULL)
            validate(operation)
            db.execSQL("UPDATE streams SET local_sequence=? WHERE sid=?", arrayOf<Any>(sequence, sid))
            this.record(db, operation, true)
        }
        if (source != null && rawId != null) db.execSQL("INSERT INTO native_receipts(source,raw_id,payload_digest) VALUES(?,?,?)", arrayOf<Any>(source, rawId, digest))
        !suppressed && !stale && !same
    }
    private fun samePortable(collection: String, before: JSONObject, after: JSONObject): Boolean {
        if(before.getString("origin") != after.getString("origin") || before.opt("source_id") != after.opt("source_id")) return false
        if(!SyncV2Compare.equal(collection, before.getJSONObject("data"), after.getJSONObject("data"))) return false
        for(field in listOf("restored_at", "icon_rgba", "app_label"))
            if(after.has(field) && !after.isNull(field) && before.opt(field) != after.opt(field)) return false
        return true
    }
    data class Prepared(val id: String, val sid: String, val previous: Long, val last: Long,
                        val previousCommit: String?, val commit: ByteArray, val indexId: String, val index: ByteArray)
    fun prepare(identity: JSONObject, passphrase: String?, validate: (JSONObject) -> Unit = {}): Boolean {
        val cursor = cursor(identity, "prepared")
        val after = cursor.getLong("last_sequence")
        val sid = SyncV2Wire.stream(identity)
        val operations = mutableListOf<JSONObject>()
        readableDatabase.rawQuery("SELECT operation_json FROM operations WHERE sid=? AND local=1 AND sequence>? ORDER BY sequence LIMIT 512", arrayOf(sid, after.toString())).use { rows ->
            var bytes = 512
            while (rows.moveToNext()) {
                val text = rows.getString(0); val size = text.toByteArray().size
                if (bytes + size > SyncV2Wire.BATCH_BYTES - 1024 && operations.isNotEmpty()) break
                operations.add(SyncV2Wire.operation(SyncV2Wire.parse(text.toByteArray()))); bytes += size + 1
            }
        }
        if (operations.isEmpty()) return false
        operations.forEach(validate)
        operations.forEachIndexed { i, op -> require(op.getLong("sequence") == after + i + 1) }
        val batch = SyncV2Wire.identity(identity).put("format", "personal-hub-sync-operations-v2").put("operations", JSONArray(operations))
        val encoded = SyncV2Wire.encode(SyncV2Wire.bytes(batch), passphrase)
        val objectId = SyncV2Wire.randomId(); val commitId = SyncV2Wire.randomId()
        val last = operations.last().getLong("sequence")
        val reference = JSONObject().put("object_id", objectId).put("first_sequence", after + 1).put("last_sequence", last)
            .put("operation_count", operations.size).put("byte_count", encoded.size).put("sha256", SyncV2Wire.hash(encoded))
        val commit = SyncV2Wire.identity(identity).put("format", "personal-hub-sync-commit-v2")
            .put("previous_commit_id", cursor.get("commit_id")).put("previous_sequence", after).put("batches", JSONArray().put(reference))
        val commitBytes = SyncV2Wire.encode(SyncV2Wire.bytes(commit), passphrase, SyncV2Wire.COMMIT_BYTES, SyncV2Wire.COMMIT_FILE_BYTES)
        val index = SyncV2Wire.identity(identity).put("format", "personal-hub-sync-next-v2").put("previous_commit_id", cursor.get("commit_id"))
            .put("previous_sequence", after).put("commit_id", commitId).put("last_sequence", last)
        val indexBytes = SyncV2Wire.encode(SyncV2Wire.bytes(index), passphrase, SyncV2Wire.COMMIT_BYTES, SyncV2Wire.COMMIT_FILE_BYTES)
        transaction { db ->
            require(SyncV2Wire.canonical(cursor(identity, "prepared")) == SyncV2Wire.canonical(cursor))
            ensure(db, identity)
            val values = ContentValues().apply {
                put("commit_id", commitId); put("sid", sid); put("previous_sequence", after); put("last_sequence", last)
                if (cursor.isNull("commit_id")) putNull("previous_commit") else put("previous_commit", cursor.getString("commit_id"))
                put("commit_bytes", commitBytes); put("index_id", SyncV2Wire.nextId(cursor)); put("index_bytes", indexBytes)
            }
            db.insertOrThrow("outbox", null, values)
            db.insertOrThrow("objects", null, ContentValues().apply { put("object_id", objectId); put("commit_id", commitId); put("position", 0); put("content", encoded) })
            db.execSQL("UPDATE streams SET prepared_sequence=?,prepared_commit=? WHERE sid=?", arrayOf<Any>(last, commitId, sid))
        }; return true
    }
    fun pending(identity: JSONObject): Prepared? = readableDatabase.rawQuery("SELECT commit_id,sid,previous_sequence,last_sequence,previous_commit,commit_bytes,index_id,index_bytes FROM outbox WHERE sid=? AND published=0 ORDER BY previous_sequence LIMIT 1", arrayOf(SyncV2Wire.stream(identity))).use { row ->
        if (!row.moveToFirst()) null else Prepared(row.getString(0), row.getString(1), row.getLong(2), row.getLong(3), if (row.isNull(4)) null else row.getString(4), row.getBlob(5), row.getString(6), row.getBlob(7))
    }
    /** The publication after [previous], whether or not it was already sent another way. */
    fun following(identity: JSONObject, previous: Long): Pair<Prepared, Boolean>? = readableDatabase.rawQuery("SELECT commit_id,sid,previous_sequence,last_sequence,previous_commit,commit_bytes,index_id,index_bytes,published FROM outbox WHERE sid=? AND previous_sequence=?", arrayOf(SyncV2Wire.stream(identity), previous.toString())).use { row ->
        if (!row.moveToFirst()) null else Prepared(row.getString(0), row.getString(1), row.getLong(2), row.getLong(3), if (row.isNull(4)) null else row.getString(4), row.getBlob(5), row.getString(6), row.getBlob(7)) to (row.getInt(8) == 1)
    }
    /** Section sizes per day, in file order. */
    fun uploadDays(): Map<String, List<Long>> = readableDatabase.rawQuery("SELECT day,length(content) FROM upload_sections ORDER BY day,position", null).use { rows ->
        val result = linkedMapOf<String, MutableList<Long>>()
        while (rows.moveToNext()) result.getOrPut(rows.getString(0)) { mutableListOf() }.add(rows.getLong(1))
        result
    }
    fun uploadSection(day: String, position: Int): ByteArray = readableDatabase.rawQuery("SELECT content FROM upload_sections WHERE day=? AND position=?", arrayOf(day, position.toString())).use { require(it.moveToFirst()); it.getBlob(0) }
    fun objects(commitId: String): List<Pair<String, ByteArray>> = readableDatabase.rawQuery("SELECT object_id,content FROM objects WHERE commit_id=? ORDER BY position", arrayOf(commitId)).use { rows -> buildList { while(rows.moveToNext()) add(rows.getString(0) to rows.getBlob(1)) } }
    fun published(publication: Prepared) = transaction { db ->
        db.rawQuery("SELECT published_sequence,published_commit FROM streams WHERE sid=?", arrayOf(publication.sid)).use { row ->
            require(row.moveToFirst()); require(row.getLong(0) == publication.previous && (if (row.isNull(1)) null else row.getString(1)) == publication.previousCommit)
        }
        db.execSQL("UPDATE outbox SET published=1 WHERE commit_id=?", arrayOf(publication.id))
        db.execSQL("UPDATE streams SET published_sequence=?,published_commit=? WHERE sid=?", arrayOf<Any>(publication.last, publication.id, publication.sid))
    }
    fun summary(): String = readableDatabase.rawQuery("SELECT (SELECT count(*) FROM outbox WHERE published=0),(SELECT count(*) FROM inbox),(SELECT count(*) FROM history WHERE deleted=0)", null).use { it.moveToFirst(); "${it.getInt(0)} publications queued; ${it.getInt(1)} imports staged; ${it.getInt(2)} shared records received." }
}
