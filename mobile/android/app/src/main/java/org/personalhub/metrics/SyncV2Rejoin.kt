package org.personalhub.metrics

import android.content.Context
import android.os.StatFs
import androidx.documentfile.provider.DocumentFile
import org.json.JSONArray
import org.json.JSONObject

/** A separate private receiving database; activation never clears recorder history. */
internal object PhoneSyncRejoin {
    private const val KEY = "folder_sync_rejoin_candidate"
    fun run(context: Context, config: FolderSettings, action: String): String {
        require(action in setOf("prepare", "resume", "activate"))
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        require(prefs.getBoolean("folder_sync_v2", false) && prefs.getBoolean("folder_sync_configured", false))
        val generation = prefs.getString("folder_sync_generation", "")
        val profile = requireNotNull(prefs.getString("folder_sync_v2_profile", null)) { "Run incremental sync once before recovery" }
        val selected = SyncV2Sources.selected(context); val approved = PhoneIncrementalSync.receives(context)
        val needed = selected.flatMap { when(it) { "steps" -> listOf("measurements"); "usage" -> listOf("phone_usage"); "travel" -> listOf("locations"); "playback" -> listOf("media_usage"); else -> emptyList() } }.toSet()
        require(approved.isNotEmpty() && approved.containsAll(needed)) { "Approve receiving the currently shared history categories before checkpoint recovery" }
        val base = SyncV2Wire.hash((config.treeUri.toString() + "/" + profile + "/" + config.deviceId).toByteArray()).take(24)
        val budget = SyncV2Budget {
            prefs.getBoolean("folder_sync_v2", false) && prefs.getBoolean("folder_sync_configured", false) &&
                prefs.getString("folder_sync_generation", "") == generation &&
                SyncV2Sources.selected(context) == selected && PhoneIncrementalSync.receives(context) == approved
        }
        budget.check()
        require(StatFs(context.filesDir.path).availableBytes > 256L * 1024 * 1024)
        val storageLimit = prefs.getInt("folder_sync_storage_mib",8192).coerceIn(256,16384).toLong()*1024*1024
        require(SyncV2Storage.used(context) < storageLimit) { "Private replication storage needs review" }
        val tree = requireNotNull(DocumentFile.fromTreeUri(context, config.treeUri))
        val directory = SyncV2Documents(context, tree, budget).directory(tree, ".personal-hub-sync-v2", false) ?: throw SyncV2Missing()
        val protocol = SyncV2Schema(SyncV2Wire.parse(context.assets.open("sync-v2.schema.json").use { it.readBytes() }))
        val native = SyncV2Schema(SyncV2Wire.parse(context.assets.open("sync-v2-native.schema.json").use { it.readBytes() }))
        var state = prefs.getString(KEY, null)?.let { SyncV2Wire.parse(it.toByteArray()) }
        if(action == "prepare") {
            require(context.databaseList().count { it.startsWith("personal-hub-sync-v2-") && it.endsWith(".db") } < 32) { "Private recovery storage needs review before another candidate" }
            val incarnation = SyncV2Wire.randomId(); val id = SyncV2Wire.hash((base + "/rejoin/" + incarnation).toByteArray()).take(24)
            SyncV2Store(context, id).use { staged ->
                val recovery = SyncV2Recovery(context, directory, budget, protocol, profile, config.passphrase, staged)
                val manifest = recovery.manifests().firstOrNull { root ->
                    val scopes = root.getJSONArray("collections"); approved.all { key -> (0 until scopes.length()).any { scopes.getString(it) == key } }
                } ?: throw IllegalArgumentException("No sealed checkpoint covers the currently approved collections")
                state = JSONObject().put("base", base).put("context", id).put("incarnation", incarnation)
                    .put("manifest", manifest).put("approved", JSONArray(approved.sorted())).put("selected", JSONArray(selected.sorted())).put("ready", false)
                staged.state("profile", profile); staged.state("incarnation", incarnation)
                check(prefs.edit().putString(KEY, SyncV2Wire.canonical(requireNotNull(state))).commit())
            }
        }
        val candidate = requireNotNull(state) { "Prepare a private checkpoint candidate first" }
        require(candidate.getString("base") == base && candidate.getJSONArray("approved").toString() == JSONArray(approved.sorted()).toString() && candidate.getJSONArray("selected").toString() == JSONArray(selected.sorted()).toString()) { "Recovery context changed; prepare a fresh candidate" }
        val id = candidate.getString("context"); val manifest = candidate.getJSONObject("manifest")
        SyncV2Store(context, id).use { staged ->
            val recovery = SyncV2Recovery(context, directory, budget, protocol, profile, config.passphrase, staged)
            val boundaries = recovery.pin(manifest).filter { it.getString("collection") in approved }.associateBy { SyncV2Wire.stream(it) }
            val originals = object : SyncV2ObjectReader {
                override fun read(id: String, limit: Int) = recovery.read("objects", id, limit)
            }
            val receiver = SyncV2Receiver(staged, protocol, native, config.deviceId, candidate.getString("incarnation"), config.passphrase, budget, checkpoint=boundaries, acknowledge=false)
            if(action != "activate") {
                candidate.put("ready", false)
                try {
                    for(boundary in boundaries.values) {
                        val identity = SyncV2Wire.identity(boundary)
                        while(receiver.stage(identity, originals)) { budget.check(); require(SyncV2Storage.used(context) < storageLimit) }
                    }
                    while(receiver.applyOne(approved) > 0) { budget.check(); require(SyncV2Storage.used(context) < storageLimit) }
                    val complete = boundaries.values.all { SyncV2Wire.canonical(staged.cursor(it)) == SyncV2Wire.canonical(it) } &&
                        staged.readableDatabase.rawQuery("SELECT 1 FROM inbox LIMIT 1", null).use { !it.moveToFirst() }
                    candidate.put("ready", complete)
                } catch (_: SyncV2SliceComplete) { /* The private candidate resumes without publication. */ }
                budget.check()
                check(prefs.edit().putString(KEY, SyncV2Wire.canonical(candidate)).commit())
                return if(candidate.getBoolean("ready")) "Checkpoint ${manifest.getString("checkpoint_id").take(12)} verified privately. Original recorder data, unsent old operations and native queues are retained. Review before choosing Use checkpoint."
                    else "Private checkpoint recovery progress saved. Resume copying; no writer or acknowledgement was published."
            }
            require(candidate.getBoolean("ready") && boundaries.values.all { SyncV2Wire.canonical(staged.cursor(it)) == SyncV2Wire.canonical(it) })
            budget.check()
            // Holding normal exchange before multi-database binding makes a crash
            // restartable. Repeating this activation never reuses the old stream.
            check(prefs.edit().putBoolean("folder_sync_rejoin_pending", true).putBoolean("folder_sync_automatic", false).commit())
            for(source in SyncV2Sources.open(context)) {
                budget.check(); SyncV2NativeCapture.bindRejoined(source.db, id, source.origin, source.category in selected)
            }
            staged.state("capture_seeded", "yes")
            val old = prefs.getString("folder_sync_v2_context", base)
            budget.check()
            check(prefs.edit().putString("folder_sync_v2_store_override", id).putString("folder_sync_v2_store_base", base)
                .putString("folder_sync_v2_context", id).putString("folder_sync_v2_quarantine_context", old)
                .putBoolean("folder_sync_rejoin_pending", false).remove(KEY).commit())
            return "Checkpoint activated under a new writer incarnation. Recorder originals and old private journals/queues remain on this phone. Old unsent versions were not republished. Automatic folder upload is off; resume it deliberately after review."
        }
    }
}
