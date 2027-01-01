package org.personalhub.metrics

import android.content.Context
import android.content.SharedPreferences
import android.net.Uri
import androidx.documentfile.provider.DocumentFile
import java.io.ByteArrayOutputStream
import java.time.LocalDate
import java.util.zip.GZIPOutputStream
import org.json.JSONObject

/** Text and compression of one file section; the desktop reader is sync/v2/uploads.py. */
internal object PhoneUploadFile {
    const val DIRECTORY = "phone-uploads"
    private const val HEADER = "personal-hub-phone-upload-v1"
    class Entry(val kind: String, val id: String, val envelope: ByteArray)

    fun name(day: LocalDate, incarnation: String) = "phone-$day-${SyncV2Wire.id(incarnation)}.phub"
    fun text(entries: List<Entry>): ByteArray {
        val output = ByteArrayOutputStream()
        output.write("$HEADER\n".toByteArray())
        for (entry in entries) {
            require(entry.kind in setOf("registry", "objects", "next")); SyncV2Wire.id(entry.id)
            require(entry.envelope.isNotEmpty() && entry.envelope.none { it == '\n'.code.toByte() })
            output.write("${entry.kind} ${entry.id} ".toByteArray()); output.write(entry.envelope); output.write('\n'.code)
        }
        return output.toByteArray()
    }
    fun section(entries: List<Entry>): ByteArray = ByteArrayOutputStream().also { output ->
        GZIPOutputStream(output).use { it.write(text(entries)) }
    }.toByteArray()
}

/**
 * Upload-only sync: every run appends new publications to one file for the day.
 * Nothing is read from a PC. The streams, order and identities are those of
 * incremental sync, so a PC continues exactly where it stopped.
 */
internal object PhoneDailyUpload {
    private const val SECTION_BYTES = 1024 * 1024
    private const val KEEP_DAYS = 30L

    fun run(context: Context, tree: Uri, passphrase: String?, device: String, automatic: Boolean,
            today: LocalDate = LocalDate.now(AppTimezone.zone(context))): String {
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        if(prefs.getBoolean("folder_sync_rejoin_pending", false)) return "Checkpoint activation is paused safely. Turn off the daily upload file and resume recovery first; phone originals remain intact."
        val profile = prefs.getString("folder_sync_v2_profile", null)
            ?: return "Turn off the daily upload file and sync once with this PC's folder first. Phone history is unchanged."
        val selected = SyncV2Sources.selected(context)
        val generation = prefs.getString("folder_sync_generation", "")
        val budget = SyncV2Budget {
            prefs.getBoolean("folder_sync_v2", false) && prefs.getBoolean("folder_sync_configured", false) &&
                prefs.getBoolean("folder_upload_daily", false) && prefs.getString("folder_sync_generation", "") == generation &&
                SyncV2Sources.selected(context) == selected && (!automatic || prefs.getBoolean("folder_sync_automatic", false))
        }
        budget.check()
        val root = requireNotNull(DocumentFile.fromTreeUri(context, tree))
        val folders = SyncV2Documents(context, root, budget)
        val directory = requireNotNull(folders.directory(root, PhoneUploadFile.DIRECTORY, true))
        val native = SyncV2Schema(SyncV2Wire.parse(context.assets.open("sync-v2-native.schema.json").use { it.readBytes() }))
        val contextId = PhoneIncrementalSync.storeContext(prefs, tree, profile, device)
        check(prefs.edit().putString("folder_sync_v2_context", contextId).commit())
        var added = 0; var waiting = 0; var pending = false; var size = 0L
        SyncV2Store(context, contextId).use { store ->
            fun checkStorage() = PhoneIncrementalSync.checkStorage(context, prefs, budget)
            val saved = store.state("profile"); require(saved == null || saved == profile); store.state("profile", profile)
            val incarnation = store.state("incarnation") ?: SyncV2Wire.randomId().also { store.state("incarnation", it) }
            fun identity(collection: String) = JSONObject().put("profile_id", profile).put("device_id", device)
                .put("incarnation_id", incarnation).put("collection", collection)
            if(retired(store, device, incarnation)) {
                val status = "This phone was retired from sync. Uploads are held; originals and queued changes remain private."
                prefs.edit().putString("folder_sync_last_status", status).apply()
                return status
            }
            val (registration, registrationBytes) = PhoneIncrementalSync.registration(store, profile, device, incarnation, passphrase)
            val files = SyncV2Documents(context, directory, budget)
            try {
                checkStorage()
                val collections = PhoneIncrementalSync.ordered(PhoneIncrementalSync.sending(selected))
                if(store.state("upload_started") != "yes") start(context, folders, root, store, budget, passphrase, profile, device, incarnation)
                val collected = PhoneIncrementalSync.collect(context, store, selected, contextId, budget, native, ::identity, ::checkStorage)
                pending = collected.pending; waiting += collected.waiting
                for(collection in collections) try {
                    while(store.prepare(identity(collection), passphrase, native::history)) checkStorage()
                } catch (_: IllegalArgumentException) { waiting++ }
                  catch (_: org.json.JSONException) { waiting++ }
                while(true) {
                    checkStorage()
                    val count = appendSection(store, collections.map(::identity), today.toString(),
                        PhoneUploadFile.Entry("registry", SyncV2Wire.registrationId(registration), registrationBytes))
                    if(count == 0) break
                    added += count
                }
                size = deliver(store, files, incarnation, today)
            } catch (_: SyncV2SliceComplete) {
                // Saved sections reach the file now if they can, or in the next run.
                pending = true
                size = try { deliver(store, SyncV2Documents(context, directory, SyncV2Budget(budget.allowed)), incarnation, today) }
                    catch (_: SyncV2SliceComplete) { 0L }
            }
        }
        val status = "Saved to this phone's upload file for $today (${"%.1f".format(java.util.Locale.ROOT, size / 1048576.0)} MB). Added $added new batches. " +
            (if(pending) "More history will be added in the next run. " else "") +
            (if(waiting > 0) "$waiting groups are waiting for storage or valid records. " else "") +
            "Run FolderSync once a day to send it to your PC; the PC shows what arrived."
        prefs.edit().putString("folder_sync_last_status", status).putLong("folder_sync_last_success", System.currentTimeMillis()).apply()
        return status
    }

    /** Retirements this phone had already verified while it still read the shared folder. */
    private fun retired(store: SyncV2Store, device: String, incarnation: String): Boolean =
        store.readableDatabase.rawQuery("SELECT value FROM state WHERE key LIKE 'membership.%' LIMIT 4097", null).use { rows ->
            var found = false
            while(rows.moveToNext()) {
                val value = SyncV2Wire.parse(rows.getString(0).toByteArray())
                if(value.getString("target_device_id") == device && value.getString("target_incarnation_id") == incarnation) found = true
            }; found
        }

    /**
     * Begin after the last publication every known PC confirmed. Files may have been
     * published on this phone but never delivered, so "published" is not enough.
     */
    private fun start(context: Context, folders: SyncV2Documents, root: DocumentFile, store: SyncV2Store, budget: SyncV2Budget,
                      passphrase: String?, profile: String, device: String, incarnation: String) {
        val protocol = SyncV2Schema(SyncV2Wire.parse(context.assets.open("sync-v2.schema.json").use { it.readBytes() }))
        val peers = mutableListOf<String>()
        val registry = folders.directory(root, ".personal-hub-sync-v2", false)?.let { folders.directory(it, "registry", false) }
        if(registry != null) {
            val catalog = SyncV2Documents(context, registry, budget)
            for(id in catalog.registrations()) {
                val value = try {
                    SyncV2Wire.parse(SyncV2Wire.decode(catalog.read(id, SyncV2Wire.COMMIT_FILE_BYTES), passphrase, SyncV2Wire.COMMIT_BYTES, SyncV2Wire.COMMIT_FILE_BYTES))
                        .also { protocol.validate("registration", it) }
                } catch (_: IllegalArgumentException) { continue } catch (_: org.json.JSONException) { continue } catch (_: SyncV2Missing) { continue }
                if(value.getString("profile_id") != profile) continue
                if(value.getString("device_id") == device && value.getString("incarnation_id") == incarnation) continue
                peers.add(value.getString("device_id") + "/" + value.getString("incarnation_id"))
            }
        }
        store.transaction {
            for(collection in SyncV2Wire.registered) {
                val sid = SyncV2Wire.stream(JSONObject().put("profile_id", profile).put("device_id", device)
                    .put("incarnation_id", incarnation).put("collection", collection))
                val confirmed = peers.minOfOrNull { peer -> store.state("peer." + SyncV2Wire.hash("$peer/$sid".toByteArray()))?.toLong() ?: 0L } ?: 0L
                store.state("upload.$sid", confirmed.toString())
            }
            store.state("upload_started", "yes")
        }
    }

    private fun appendSection(store: SyncV2Store, streams: List<JSONObject>, day: String, registration: PhoneUploadFile.Entry): Int {
        val entries = mutableListOf<PhoneUploadFile.Entry>()
        val publications = mutableListOf<Pair<SyncV2Store.Prepared, Boolean>>()
        val positions = linkedMapOf<String, Long>()
        var bytes = 0
        collecting@ for(stream in streams) {
            val sid = SyncV2Wire.stream(stream)
            var after = store.state("upload.$sid")?.toLong() ?: 0L
            while(true) {
                val (publication, published) = store.following(stream, after) ?: break
                val objects = store.objects(publication.id)
                val size = objects.sumOf { it.second.size } + publication.commit.size + publication.index.size
                // One database cell holds a section, so it stays well below Android's 2 MiB row window.
                if(entries.isNotEmpty() && bytes + size > SECTION_BYTES) break@collecting
                objects.forEach { (id, content) -> entries.add(PhoneUploadFile.Entry("objects", id, content)) }
                entries.add(PhoneUploadFile.Entry("objects", publication.id, publication.commit))
                entries.add(PhoneUploadFile.Entry("next", publication.indexId, publication.index))
                publications.add(publication to published)
                after = publication.last; positions[sid] = after; bytes += size
            }
        }
        if(entries.isEmpty()) return 0
        store.transaction { db ->
            val position = db.rawQuery("SELECT COALESCE(max(position)+1,0) FROM upload_sections WHERE day=?", arrayOf(day)).use { it.moveToFirst(); it.getInt(0) }
            // Every file names its writer, so it can be read without any other file.
            val content = PhoneUploadFile.section(if(position == 0) listOf(registration) + entries else entries)
            db.execSQL("INSERT INTO upload_sections(day,position,content) VALUES(?,?,?)", arrayOf<Any>(day, position, content))
            publications.filter { !it.second }.forEach { store.published(it.first) }
            positions.forEach { (sid, sequence) -> store.state("upload.$sid", sequence.toString()) }
        }
        return publications.size
    }

    /** Make each recent file match its saved sections: append, resume or rebuild. Returns today's size. */
    private fun deliver(store: SyncV2Store, files: SyncV2Documents, incarnation: String, today: LocalDate): Long {
        val present = files.entries()
        var current = 0L
        for((day, sizes) in store.uploadDays()) {
            val date = LocalDate.parse(day); val name = PhoneUploadFile.name(date, incarnation)
            val existing = present[name]; val total = sizes.sum()
            if(existing?.size != total) {
                require(existing == null || existing.size < total) { "An upload file is larger than its saved history" }
                var position = 0L; var first = 0
                // A whole number of sections is already there; anything else is rewritten.
                var end = 0L
                sizes.forEachIndexed { index, size -> end += size; if(existing?.size == end) { position = end; first = index + 1 } }
                files.write(name, existing, position, (first until sizes.size).asSequence().map { store.uploadSection(day, it) })
            } else if(date < today.minusDays(KEEP_DAYS)) {
                store.writableDatabase.execSQL("DELETE FROM upload_sections WHERE day=?", arrayOf(day))
            }
            if(date == today) current = total
        }
        return current
    }
}
