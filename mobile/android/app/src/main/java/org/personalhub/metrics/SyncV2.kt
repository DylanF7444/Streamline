package org.personalhub.metrics

import android.content.Context
import android.content.SharedPreferences
import android.net.Uri
import android.os.StatFs
import android.os.SystemClock
import androidx.documentfile.provider.DocumentFile
import java.io.File
import java.time.Instant
import org.json.JSONObject

/** Opt-in incremental transport; existing folder grant and independent category permissions are retained. */
internal object PhoneIncrementalSync {
    fun receives(context: Context): Set<String> {
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        val result = mutableSetOf<String>()
        if (prefs.getBoolean("folder_receive_steps", false)) result.add("measurements")
        if (prefs.getBoolean("folder_receive_usage", false)) result.add("phone_usage")
        if (prefs.getBoolean("folder_receive_travel", false)) result.add("locations")
        if (prefs.getBoolean("folder_receive_playback", false)) result.add("media_usage")
        if (result.any { it != "media_usage" }) result.addAll(setOf("metric_definitions", "metric_sources"))
        return result
    }
    fun sending(selected: Set<String>): Set<String> {
        val result = mutableSetOf<String>()
        if ("steps" in selected) result.add("measurements")
        if ("usage" in selected) result.addAll(setOf("phone_usage", "usage_events"))
        if ("travel" in selected) result.add("locations")
        if ("playback" in selected) result.add("media_usage")
        if (result.any { it != "media_usage" }) result.addAll(setOf("metric_definitions", "metric_sources"))
        return result
    }
    fun ordered(values: Set<String>) = values.sortedWith(compareBy<String> { when(it) { "metric_definitions" -> 0; "metric_sources" -> 1; else -> 2 } }.thenBy { it })
    fun storeContext(prefs: SharedPreferences, tree: Uri, profile: String, device: String): String {
        val base = SyncV2Wire.hash((tree.toString() + "/" + profile + "/" + device).toByteArray()).take(24)
        return if(prefs.getString("folder_sync_v2_store_base", null) == base)
            prefs.getString("folder_sync_v2_store_override", null) ?: base else base
    }
    fun checkStorage(context: Context, prefs: SharedPreferences, budget: SyncV2Budget) {
        budget.check()
        val size = SyncV2Storage.used(context)
        val limit = prefs.getInt("folder_sync_storage_mib", 8192).coerceIn(256, 16384).toLong() * 1024 * 1024
        require(size < limit && StatFs(context.filesDir.path).availableBytes > 256L * 1024 * 1024) {
            "Sync storage is full. Originals and queued changes are retained; free space before retrying."
        }
    }
    /** The durable signed-in identity of this writer, created once per private store. */
    fun registration(store: SyncV2Store, profile: String, device: String, incarnation: String, passphrase: String?): Pair<JSONObject, ByteArray> {
        val value = JSONObject().put("format", "personal-hub-sync-writer-v2").put("profile_id", profile)
            .put("device_id", device).put("incarnation_id", incarnation).put("receives", org.json.JSONArray(SyncV2Wire.registered.sorted()))
        val encoded = store.state("registration")?.let { java.util.Base64.getDecoder().decode(it) }
            ?: SyncV2Wire.encode(SyncV2Wire.bytes(value), passphrase, SyncV2Wire.COMMIT_BYTES, SyncV2Wire.COMMIT_FILE_BYTES).also {
                store.state("registration", java.util.Base64.getEncoder().encodeToString(it))
            }
        require(SyncV2Wire.canonical(SyncV2Wire.parse(SyncV2Wire.decode(encoded, passphrase, SyncV2Wire.COMMIT_BYTES, SyncV2Wire.COMMIT_FILE_BYTES))) == SyncV2Wire.canonical(value))
        return value to encoded
    }
    data class Collected(val pending: Boolean, val waiting: Int)
    /** Move new recorder rows into the private journal. Local only: no shared-folder access. */
    fun collect(context: Context, store: SyncV2Store, selected: Set<String>, contextId: String, budget: SyncV2Budget,
                native: SyncV2Schema, identity: (String) -> JSONObject, checkStorage: () -> Unit): Collected {
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        var pending = false; var waiting = 0
        val sources = SyncV2Sources.open(context)
        val reseed = store.state("capture_seeded") != "yes"
        // Native capture startup is local-only. Disk pressure stops sync
        // setup and retains originals, never shortens phone retention.
        val requiredSpace = sources.filter { it.category in selected }.sumOf {
            File(requireNotNull(it.db.path)).length() + File(it.db.path + "-wal").length()
        } + 128L * 1024 * 1024
        if (reseed) require(StatFs(context.filesDir.path).availableBytes >= requiredSpace)
        val unavailable = mutableSetOf<String>()
        val usageGeneration = prefs.getString("screen_time_generation", null) ?: java.util.UUID.randomUUID().toString().also {
            check(prefs.edit().putString("screen_time_generation", it).commit())
        }
        for (source in sources) {
            try { SyncV2NativeCapture.configure(source.db, source.kind, source.category in selected, reseed,
                contextId, source.origin, if(source.kind == "usage") usageGeneration else null)
                if(source.category in selected && SyncV2NativeCapture.waitingForReseed(source.db)) { pending = true; waiting++ }
            }
            catch (_: IllegalArgumentException) { unavailable.add(source.name); waiting++ }
        }
        store.state("capture_seeded", "yes")
        if (selected.any { it != "playback" }) store.appendLocal(identity("metric_definitions"), PhoneFolderSnapshot.definitionRecord(), validate=native::history)
        for (source in sources.filter { it.category in selected && it.kind != "playback" }.distinctBy { it.origin })
            store.appendLocal(identity("metric_sources"), PhoneFolderSnapshot.sourceRecord(source.origin,
                if(source.name == "health-steps") "Health Connect" else "Android phone", prefs.getString("timezone", "UTC")), validate=native::history)
        val localDeadline = SystemClock.elapsedRealtime() + 5000
        for (source in sources.filter { it.category in selected && it.name !in unavailable }) {
            try {
            var drained = 0
            while (true) {
                checkStorage()
                if(drained >= 8192 || SystemClock.elapsedRealtime() >= localDeadline) { pending = true; break }
                val page = SyncV2NativeCapture.page(source.db)
                if (page.isEmpty()) break
                require(StatFs(context.filesDir.path).availableBytes > 64L * 1024 * 1024)
                waiting += SyncV2Sources.bridgePage(context, source, page, identity(source.collection), store, native::history) { budget.check() }
                drained += page.size
            }
            } catch (_: IllegalArgumentException) { waiting++ }
              catch (_: org.json.JSONException) { waiting++ }
        }
        return Collected(pending, waiting)
    }
    fun run(context: Context, tree: Uri, passphrase: String?, device: String, automatic: Boolean): String {
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        if(prefs.getBoolean("folder_sync_rejoin_pending", false)) return "Checkpoint activation is paused safely. Resume recovery activation before normal exchange; phone originals remain intact."
        val selected = SyncV2Sources.selected(context); val approved = receives(context)
        val generation = prefs.getString("folder_sync_generation", "")
        val budget = SyncV2Budget {
            prefs.getBoolean("folder_sync_v2", false) && prefs.getBoolean("folder_sync_configured", false) &&
                prefs.getString("folder_sync_generation", "") == generation &&
                SyncV2Sources.selected(context) == selected && receives(context) == approved &&
                (!automatic || prefs.getBoolean("folder_sync_automatic", false))
        }
        budget.check()
        val root = requireNotNull(DocumentFile.fromTreeUri(context, tree))
        val rootFiles = SyncV2Documents(context, root, budget)
        val directory = rootFiles.directory(root, ".personal-hub-sync-v2", false)
            ?: return "Upgrade and run incremental sync on this PC first. Phone history is unchanged."
        val folders = SyncV2Documents(context, directory, budget)
        val registryDirectory = requireNotNull(folders.directory(directory, "registry", true))
        val registry = SyncV2Documents(context, registryDirectory, budget)
        val objectsDirectory = requireNotNull(folders.directory(directory, "objects", true))
        val objects = SyncV2Documents(context, objectsDirectory, budget)
        val protocol = SyncV2Schema(SyncV2Wire.parse(context.assets.open("sync-v2.schema.json").use { it.readBytes() }))
        val native = SyncV2Schema(SyncV2Wire.parse(context.assets.open("sync-v2-native.schema.json").use { it.readBytes() }))
        val registrations = mutableListOf<JSONObject>()
        var catalogWaiting = 0
        val catalogs = mutableListOf(registry)
        folders.directory(directory, "recovery-registry", false)?.let { catalogs.add(SyncV2Documents(context, it, budget)) }
        for (catalog in catalogs) for (identifier in catalog.registrations()) {
            try {
            val registration = SyncV2Wire.parse(SyncV2Wire.decode(catalog.read(identifier, SyncV2Wire.COMMIT_FILE_BYTES), passphrase, SyncV2Wire.COMMIT_BYTES, SyncV2Wire.COMMIT_FILE_BYTES))
            protocol.validate("registration", registration)
            require(SyncV2Wire.registrationId(registration) == identifier)
            if(registrations.none { SyncV2Wire.registrationId(it) == identifier }) registrations.add(registration)
            } catch (_: IllegalArgumentException) { catalogWaiting++ }
              catch (_: org.json.JSONException) { catalogWaiting++ }
              catch (_: SyncV2Missing) { catalogWaiting++ }
        }
        val profiles = registrations.map { it.getString("profile_id") }.toSet()
        val savedProfile = prefs.getString("folder_sync_v2_profile", null)
        require(savedProfile != null || profiles.size == 1) { "Select one incremental profile" }
        val profile = savedProfile ?: profiles.single().also { check(prefs.edit().putString("folder_sync_v2_profile", it).commit()) }
        registrations.removeAll { it.getString("profile_id") != profile }
        val contextId = storeContext(prefs, tree, profile, device)
        check(prefs.edit().putString("folder_sync_v2_context", contextId).commit())
        var published = 0; var received = 0; var waiting = catalogWaiting; var pending = false
        SyncV2Store(context, contextId).use { store ->
            val recovery = SyncV2Recovery(context, directory, budget, protocol, profile, passphrase, store)
            fun checkStorage() = PhoneIncrementalSync.checkStorage(context, prefs, budget)
            val savedProfile = store.state("profile")
            require(savedProfile == null || savedProfile == profile)
            store.state("profile", profile)
            val incarnation = store.state("incarnation") ?: SyncV2Wire.randomId().also { store.state("incarnation", it) }
            fun identity(collection: String) = JSONObject().put("profile_id", profile).put("device_id", device)
                .put("incarnation_id", incarnation).put("collection", collection)
            val (registration, registrationBytes) = PhoneIncrementalSync.registration(store, profile, device, incarnation, passphrase)
            try {
                checkStorage()
                val membership = SyncV2Membership(context, directory, budget, protocol, store, recovery, profile, passphrase)
                membership.synchronize()
                if(membership.held(device, incarnation)) {
                    val status = "This writer is retired or waiting for its retirement checkpoint. Publication is held; originals and queued changes remain private for explicit rejoin."
                    prefs.edit().putString("folder_sync_last_status", status).apply()
                    return status
                }
                registry.create(SyncV2Wire.registrationId(registration), registrationBytes)
                val recovered = mutableListOf<JSONObject>()
                for (manifest in recovery.manifests()) {
                    val ids = manifest.getJSONArray("registrations")
                    for(i in 0 until ids.length()) {
                        val id = ids.getString(i)
                        if((registrations + recovered).any { SyncV2Wire.registrationId(it) == id }) continue
                        try {
                            val peer = SyncV2Wire.parse(SyncV2Wire.decode(recovery.read("registry", id, SyncV2Wire.COMMIT_FILE_BYTES), passphrase, SyncV2Wire.COMMIT_BYTES, SyncV2Wire.COMMIT_FILE_BYTES))
                            protocol.validate("registration", peer)
                            require(SyncV2Wire.registrationId(peer) == id && peer.getString("profile_id") == profile)
                            recovered.add(peer); require(registrations.size + recovered.size <= 64)
                        } catch (_: SyncV2Missing) { waiting++ }
                          catch (_: IllegalArgumentException) { waiting++ }
                          catch (_: org.json.JSONException) { waiting++ }
                    }
                }
                registrations.addAll(recovered)
                val collected = collect(context, store, selected, contextId, budget, native, ::identity, ::checkStorage)
                pending = pending || collected.pending; waiting += collected.waiting
                val sending = sending(selected)
                fun publishSelected() {
                for (collection in ordered(sending)) {
                    try {
                    val stream = identity(collection)
                    for(publicationTurn in 0 until 2) {
                        checkStorage()
                        val prepared = store.prepare(stream, passphrase, native::history)
                        val publication = store.pending(stream)
                        if (publication != null) {
                            require(store.cursor(stream, "published").getLong("last_sequence") == publication.previous)
                            for ((identifier, bytes) in store.objects(publication.id)) objects.create(identifier, bytes)
                            objects.create(publication.id, publication.commit)
                            objects.create(publication.indexId, publication.index)
                            budget.check(); store.published(publication); published++
                        }
                        if (!prepared && publication == null) break
                    }
                    } catch (_: IllegalArgumentException) { waiting++ }
                      catch (_: org.json.JSONException) { waiting++ }
                }
                }
                val receiveFirst = store.state("receive_first") == "yes"
                store.state("receive_first", if(receiveFirst) "no" else "yes")
                if(!receiveFirst) publishSelected()
                var downloadPending = false
                val receiver = SyncV2Receiver(store, protocol, native, device, incarnation, passphrase, budget, membership)
                for (peer in registrations) {
                    if (peer.getString("device_id") == device && peer.getString("incarnation_id") == incarnation) continue
                    for (collection in ordered(approved)) {
                        val stream = JSONObject().put("profile_id", profile).put("device_id", peer.getString("device_id"))
                            .put("incarnation_id", peer.getString("incarnation_id")).put("collection", collection)
                        try { var downloaded = 0
                            for(downloadTurn in 0 until 2) { if(!receiver.stage(stream, objects, recovery)) break; downloaded++; checkStorage() }
                            if(downloaded == 2) { downloadPending = true; pending = true }
                        }
                        catch (_: SyncV2Missing) { waiting++ }
                        catch (_: IllegalArgumentException) { waiting++ }
                        catch (_: org.json.JSONException) { waiting++ }
                    }
                }
                for (peer in registrations) {
                    if(peer.getString("device_id") == device && peer.getString("incarnation_id") == incarnation) continue
                    for(collection in sending) {
                        val capabilities = peer.getJSONArray("receives")
                        if((0 until capabilities.length()).none { capabilities.getString(it) == collection }) continue
                        try {
                            val stream = identity(collection); val sid = SyncV2Wire.stream(stream)
                            val progressKey = "peer." + SyncV2Wire.hash((peer.getString("device_id") + "/" + peer.getString("incarnation_id") + "/" + sid).toByteArray())
                            var after = store.state(progressKey)?.toLong() ?: 0L
                            for(n in 0 until 8) {
                                val next = store.readableDatabase.rawQuery("SELECT commit_id,last_sequence FROM outbox WHERE sid=? AND published=1 AND previous_sequence=? LIMIT 1", arrayOf(sid, after.toString())).use { if(it.moveToFirst()) it.getString(0) to it.getLong(1) else null } ?: break
                                val cursor = SyncV2Wire.identity(stream).put("commit_id", next.first).put("last_sequence", next.second)
                                val ack = JSONObject().put("format", "personal-hub-sync-applied-v2").put("receiver_device_id", peer.getString("device_id"))
                                    .put("receiver_incarnation_id", peer.getString("incarnation_id")).put("cursor", cursor)
                                val id = SyncV2Wire.hash(SyncV2Wire.bytes(ack)).take(32)
                                val actual = try { SyncV2Wire.parse(SyncV2Wire.decode(objects.read(id, SyncV2Wire.COMMIT_FILE_BYTES), passphrase, SyncV2Wire.COMMIT_BYTES, SyncV2Wire.COMMIT_FILE_BYTES)) } catch (_: SyncV2Missing) { break }
                                protocol.validate("ack", actual); require(SyncV2Wire.canonical(actual) == SyncV2Wire.canonical(ack))
                                budget.check(); after = next.second; store.state(progressKey, after.toString())
                            }
                        } catch (_: IllegalArgumentException) { waiting++ }
                          catch (_: org.json.JSONException) { waiting++ }
                    }
                }
                while(true) { checkStorage(); val count = receiver.applyOne(approved); if(count == 0) break; received += count }
                if(store.readableDatabase.rawQuery("SELECT 1 FROM inbox LIMIT 1", null).use { it.moveToFirst() }) { pending = true; if(!downloadPending) waiting++ }
                if(receiveFirst) publishSelected()
                if(store.readableDatabase.rawQuery("SELECT 1 FROM streams WHERE local_sequence>prepared_sequence UNION ALL SELECT 1 FROM outbox WHERE published=0 LIMIT 1", null).use { it.moveToFirst() }) pending = true
                while(true) {
                    budget.check()
                    val ack = store.readableDatabase.rawQuery("SELECT ack_id,manifest_json,encoded FROM ack_outbox WHERE published=0 LIMIT 1", null).use { row ->
                        if(!row.moveToFirst()) null else Triple(row.getString(0), row.getString(1), if(row.isNull(2)) null else row.getBlob(2))
                    } ?: break
                    val encoded = ack.third ?: SyncV2Wire.encode(ack.second.toByteArray(), passphrase, SyncV2Wire.COMMIT_BYTES, SyncV2Wire.COMMIT_FILE_BYTES).also {
                        store.writableDatabase.execSQL("UPDATE ack_outbox SET encoded=? WHERE ack_id=?", arrayOf(it, ack.first))
                    }
                    objects.create(ack.first, encoded); budget.check()
                    store.writableDatabase.execSQL("UPDATE ack_outbox SET published=1 WHERE ack_id=?", arrayOf(ack.first))
                }
                waiting += membership.waiting
            } catch (_: SyncV2SliceComplete) { pending = true }
            waiting += recovery.waiting
            val confirmations = store.readableDatabase.rawQuery("SELECT COALESCE(sum(CAST(value AS INTEGER)),0) FROM state WHERE key LIKE 'peer.%'", null).use { it.moveToFirst(); it.getLong(0) }
            val status = "Saved locally. Published $published incremental batches; applied $received shared records; peer-confirmed sequence total $confirmations. " +
                (if(pending) "Catch-up will resume in the next slice. " else "") +
                (if(waiting > 0) "$waiting channels are waiting for storage, scopes, valid records or complete files. " else "") +
                store.summary() + " FolderSync must deliver the folder separately; publication is not PC receipt."
            prefs.edit().putString("folder_sync_last_status", status).putLong("folder_sync_last_success", System.currentTimeMillis()).apply()
            return status
        }
    }
}
