package org.personalhub.metrics

import androidx.room.RoomDatabase
import androidx.sqlite.db.SupportSQLiteDatabase

/** Supplementary local journal tables; collector rows and identities remain native.
 *
 * The trigger and original observation commit together. Keeping the latest image
 * per native identity bounds repeated active-interval updates while offline. The
 * monotonically allocated raw id makes cross-database draining idempotent after
 * process death. Retention/phone-local clearing never emits shared deletion.
 */
internal object SyncV2NativeCapture {
    data class Spec(val table: String, val key: String, val image: String, val extra: Boolean = false)
    private val specs = mapOf(
        "events" to Spec("usage_event_hours", "NEW.id", "NEW.payload"),
        "steps" to Spec("readings", "NEW.recordId", "NEW.payload"),
        "travel" to Spec("locations", "NEW.id", "NEW.payload"),
        "playback" to Spec("playing", "NEW.id", "json_object('id',NEW.id,'app',NEW.app,'title',NEW.title,'artist',NEW.artist,'album',NEW.album,'start',NEW.start,'end',NEW.end)"),
        "usage" to Spec("app_usage", "json_array(NEW.day,NEW.app,NEW.timezone,(SELECT generation FROM hub_v2_capture_control WHERE id=1))",
            "json_object('day',NEW.day,'app',NEW.app,'durationMillis',NEW.durationMillis,'timezone',NEW.timezone,'generation',(SELECT generation FROM hub_v2_capture_control WHERE id=1),'spans',json(COALESCE((SELECT json_group_array(json_object('day',day,'app',app,'start',start,'end',end,'zone',zone)) FROM (SELECT * FROM usage_intervals WHERE day=NEW.day AND app=NEW.app AND zone=NEW.timezone ORDER BY start LIMIT 1501)),'[]')))", true),
    )
    fun callback(kind: String) = object : RoomDatabase.Callback() {
        override fun onOpen(db: SupportSQLiteDatabase) { install(db, kind) }
    }
    fun install(db: SupportSQLiteDatabase, kind: String) {
        val spec = requireNotNull(specs[kind])
        db.execSQL("CREATE TABLE IF NOT EXISTS hub_v2_capture_control (id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 0)")
        db.execSQL("INSERT OR IGNORE INTO hub_v2_capture_control(id,enabled) VALUES(1,0)")
        val columns = db.query("PRAGMA table_info(hub_v2_capture_control)").use { rows -> buildSet { while(rows.moveToNext()) add(rows.getString(1)) } }
        for(name in listOf("generation", "context_id", "origin")) if(name !in columns)
            db.execSQL("ALTER TABLE hub_v2_capture_control ADD COLUMN $name TEXT")
        for((name, definition) in mapOf("raw_count" to "INTEGER NOT NULL DEFAULT 0", "raw_bytes" to "INTEGER NOT NULL DEFAULT 0",
            "needs_reseed" to "INTEGER NOT NULL DEFAULT 0", "max_rows" to "INTEGER NOT NULL DEFAULT 2000000", "max_bytes" to "INTEGER NOT NULL DEFAULT 2147483648"))
            if(name !in columns) db.execSQL("ALTER TABLE hub_v2_capture_control ADD COLUMN $name $definition")
        db.execSQL("CREATE TABLE IF NOT EXISTS hub_v2_capture (id INTEGER PRIMARY KEY AUTOINCREMENT, native_key TEXT NOT NULL UNIQUE, payload TEXT NOT NULL)")
        db.execSQL("CREATE TABLE IF NOT EXISTS hub_v2_capture_quarantine (context_id TEXT NOT NULL,raw_id INTEGER NOT NULL,native_key TEXT NOT NULL,payload TEXT NOT NULL,origin TEXT,PRIMARY KEY(context_id,raw_id)) WITHOUT ROWID")
        if("raw_count" !in columns) db.execSQL("UPDATE hub_v2_capture_control SET raw_count=(SELECT count(*) FROM hub_v2_capture),raw_bytes=(SELECT COALESCE(sum(length(CAST(payload AS BLOB))),0) FROM hub_v2_capture) WHERE id=1")
        db.execSQL("CREATE TRIGGER IF NOT EXISTS hub_v2_raw_insert AFTER INSERT ON hub_v2_capture BEGIN UPDATE hub_v2_capture_control SET raw_count=raw_count+1,raw_bytes=raw_bytes+length(CAST(NEW.payload AS BLOB)) WHERE id=1; END")
        db.execSQL("CREATE TRIGGER IF NOT EXISTS hub_v2_raw_delete AFTER DELETE ON hub_v2_capture BEGIN UPDATE hub_v2_capture_control SET raw_count=raw_count-1,raw_bytes=raw_bytes-length(CAST(OLD.payload AS BLOB)) WHERE id=1; END")
        for (action in listOf("insert", "update")) {
            db.execSQL("DROP TRIGGER IF EXISTS hub_v2_${kind}_$action")
            if (spec.extra) db.execSQL("DROP TRIGGER IF EXISTS hub_v2_usage_span_$action")
        }
        // Some older Android SQLite builds have no JSON1 extension. Installing
        // an unresolved function in a disabled trigger can still break native
        // collector writes, so unsupported adapters remain entirely uninstalled.
        if ((spec.extra || kind == "playback") && !hasJson(db)) {
            db.execSQL("UPDATE hub_v2_capture_control SET enabled=0 WHERE id=1")
            return
        }
        for (action in listOf("INSERT", "UPDATE")) {
            val changed = if(action == "UPDATE" && kind in setOf("steps", "travel", "events")) " AND OLD.payload IS NOT NEW.payload" else ""
            db.execSQL("CREATE TRIGGER hub_v2_${kind}_${action.lowercase()} AFTER $action ON ${spec.table} WHEN (SELECT enabled FROM hub_v2_capture_control WHERE id=1)=1$changed BEGIN ${captureBody(spec.key, spec.image)} END")
        }
        if (spec.extra) for (action in listOf("INSERT", "UPDATE")) {
            // Usage span changes and total changes collapse to one final image in
            // their native transaction, with no separate asynchronous read-back.
            val image = spec.image.replace("NEW.timezone", "u.timezone").replace("NEW.day", "u.day").replace("NEW.app", "u.app").replace("NEW.durationMillis", "u.durationMillis")
            val parent = "u.day=NEW.day AND u.app=NEW.app AND u.timezone=NEW.zone"
            val exists = "EXISTS(SELECT 1 FROM app_usage u WHERE $parent)"
            val key = "json_array(NEW.day,NEW.app,NEW.zone,(SELECT generation FROM hub_v2_capture_control WHERE id=1))"
            val captured = "(SELECT $image FROM app_usage u WHERE $parent)"
            db.execSQL("CREATE TRIGGER hub_v2_usage_span_${action.lowercase()} AFTER $action ON usage_intervals WHEN (SELECT enabled FROM hub_v2_capture_control WHERE id=1)=1 AND $exists BEGIN ${captureBody(key, captured)} END")
        }
    }
    private fun captureBody(key: String, image: String): String {
        val oldBytes = "COALESCE((SELECT length(CAST(payload AS BLOB)) FROM hub_v2_capture WHERE native_key=$key),0)"
        val oldCount = "(SELECT count(*) FROM hub_v2_capture WHERE native_key=$key)"
        val fits = "(SELECT raw_count-$oldCount+1<=max_rows AND raw_bytes-$oldBytes+length(CAST($image AS BLOB))<=max_bytes FROM hub_v2_capture_control WHERE id=1)"
        return "DELETE FROM hub_v2_capture WHERE native_key=$key AND $fits; " +
            "INSERT INTO hub_v2_capture(native_key,payload) SELECT $key,$image WHERE $fits; " +
            "UPDATE hub_v2_capture_control SET enabled=0,needs_reseed=1 WHERE id=1 AND NOT EXISTS(SELECT 1 FROM hub_v2_capture WHERE native_key=$key AND payload IS $image);"
    }
    private fun hasJson(db: SupportSQLiteDatabase): Boolean = try {
        db.query("SELECT json_valid('{}')").use { it.moveToFirst() && it.getInt(0) == 1 }
    } catch (_: android.database.sqlite.SQLiteException) { false }
    fun configure(db: SupportSQLiteDatabase, kind: String, enabled: Boolean, reseed: Boolean = false,
                  contextId: String? = null, origin: String? = null, generation: String? = null) {
        val spec = requireNotNull(specs[kind])
        require(!enabled || !(spec.extra || kind == "playback") || hasJson(db)) {
            "Incremental $kind sharing requires SQLite JSON support; native collection remains available."
        }
        db.beginTransaction()
        try {
            val before = db.query("SELECT enabled FROM hub_v2_capture_control WHERE id=1").use { it.moveToFirst(); it.getInt(0) == 1 }
            if (!enabled) {
                db.execSQL("UPDATE hub_v2_capture_control SET enabled=0 WHERE id=1")
            } else {
                var changedContext = false
                if(contextId != null) {
                    require(contextId.matches(Regex("[a-f0-9]{24}")))
                    val previous = db.query("SELECT context_id FROM hub_v2_capture_control WHERE id=1").use { it.moveToFirst(); if(it.isNull(0)) null else it.getString(0) }
                    if(previous != contextId) {
                        changedContext = true
                        // Queues from a different folder remain private. A new
                        // folder grant never silently forwards those old buffers.
                        db.execSQL("INSERT INTO hub_v2_capture_quarantine(context_id,raw_id,native_key,payload,origin) SELECT COALESCE((SELECT context_id FROM hub_v2_capture_control WHERE id=1),'unbound'),id,native_key,payload,(SELECT origin FROM hub_v2_capture_control WHERE id=1) FROM hub_v2_capture")
                        db.execSQL("DELETE FROM hub_v2_capture")
                        db.execSQL("UPDATE hub_v2_capture_control SET context_id=?,origin=? WHERE id=1", arrayOf(contextId, origin))
                    }
                }
                if(kind == "usage" && generation != null) db.execSQL("UPDATE hub_v2_capture_control SET generation=? WHERE id=1", arrayOf(generation))
                if(!before || reseed || changedContext) {
                // One consistent SQL snapshot on first opt-in, without materializing
                // the archive in the app heap. Later changes use the same journal.
                val key = spec.key.replace("NEW.", "n.")
                val image = spec.image.replace("NEW.", "n.")
                val total = db.query("SELECT count(*),COALESCE(sum(length(CAST($image AS BLOB))),0) FROM ${spec.table} n").use { it.moveToFirst(); it.getLong(0) to it.getLong(1) }
                val overlap = db.query("SELECT count(*),COALESCE(sum(length(CAST(payload AS BLOB))),0) FROM hub_v2_capture WHERE native_key IN (SELECT $key FROM ${spec.table} n)").use { it.moveToFirst(); it.getLong(0) to it.getLong(1) }
                val fits = db.query("SELECT raw_count-?+?<=max_rows AND raw_bytes-?+?<=max_bytes FROM hub_v2_capture_control WHERE id=1", arrayOf(overlap.first, total.first, overlap.second, total.second)).use { it.moveToFirst(); it.getInt(0) == 1 }
                if(fits) {
                    db.execSQL("DELETE FROM hub_v2_capture WHERE native_key IN (SELECT $key FROM ${spec.table} n)")
                    db.execSQL("INSERT INTO hub_v2_capture(native_key,payload) SELECT $key,$image FROM ${spec.table} n")
                    db.execSQL("UPDATE hub_v2_capture_control SET enabled=1,needs_reseed=0 WHERE id=1")
                } else db.execSQL("UPDATE hub_v2_capture_control SET enabled=0,needs_reseed=1 WHERE id=1")
                }
            }
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }
    fun waitingForReseed(db: SupportSQLiteDatabase): Boolean = db.query("SELECT needs_reseed FROM hub_v2_capture_control WHERE id=1").use { it.moveToFirst() && it.getInt(0) == 1 }
    fun bindRejoined(db: SupportSQLiteDatabase, contextId: String, origin: String, enabled: Boolean) {
        require(contextId.matches(Regex("[a-f0-9]{24}")))
        db.beginTransaction()
        try {
            val previous = db.query("SELECT context_id FROM hub_v2_capture_control WHERE id=1").use { it.moveToFirst(); if(it.isNull(0)) null else it.getString(0) }
            if(previous != contextId) {
                db.execSQL("INSERT INTO hub_v2_capture_quarantine(context_id,raw_id,native_key,payload,origin) SELECT COALESCE((SELECT context_id FROM hub_v2_capture_control WHERE id=1),'unbound'),id,native_key,payload,(SELECT origin FROM hub_v2_capture_control WHERE id=1) FROM hub_v2_capture")
                db.execSQL("DELETE FROM hub_v2_capture")
            }
            // Checkpoint rejoin never seeds old recorder history as fresh local
            // observations. Native originals remain in their existing Room DB.
            db.execSQL("UPDATE hub_v2_capture_control SET context_id=?,origin=?,enabled=?,needs_reseed=0 WHERE id=1", arrayOf<Any>(contextId,origin,if(enabled) 1 else 0))
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }
    fun rotateUsageGeneration(db: SupportSQLiteDatabase, generation: String) {
        val installed = db.query("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hub_v2_capture_control'").use { it.moveToFirst() }
        if(installed) db.execSQL("UPDATE hub_v2_capture_control SET generation=? WHERE id=1", arrayOf(generation))
    }
    data class Raw(val id: Long, val key: String, val payload: String)
    fun page(db: SupportSQLiteDatabase): List<Raw> = db.query("SELECT id,native_key,payload FROM hub_v2_capture ORDER BY id LIMIT 128").use { rows ->
        val result = mutableListOf<Raw>(); var bytes = 0
        while (rows.moveToNext()) {
            val payload = rows.getString(2); val size = payload.toByteArray(Charsets.UTF_8).size
            require(size <= 256 * 1024)
            if (bytes + size > 1024 * 1024 && result.isNotEmpty()) break
            result.add(Raw(rows.getLong(0), rows.getString(1), payload)); bytes += size
        }; result
    }
    fun consumed(db: SupportSQLiteDatabase, id: Long) { db.execSQL("DELETE FROM hub_v2_capture WHERE id=?", arrayOf(id)) }
    fun quarantineInvalid(db: SupportSQLiteDatabase, id: Long) {
        db.beginTransaction()
        try {
            db.execSQL("INSERT INTO hub_v2_capture_quarantine(context_id,raw_id,native_key,payload,origin) SELECT 'invalid:'||COALESCE((SELECT context_id FROM hub_v2_capture_control WHERE id=1),'unbound'),id,native_key,payload,(SELECT origin FROM hub_v2_capture_control WHERE id=1) FROM hub_v2_capture WHERE id=?", arrayOf(id))
            consumed(db, id)
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }
}
