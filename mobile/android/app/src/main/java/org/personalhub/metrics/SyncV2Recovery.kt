package org.personalhub.metrics

import android.content.Context
import androidx.documentfile.provider.DocumentFile
import org.json.JSONObject

/** Read-only replay of sealed replicas; original writer identities are preserved. */
internal class SyncV2Recovery(private val context: Context, private val root: DocumentFile,
    private val budget: SyncV2Budget, private val protocol: SyncV2Schema,
    private val profile: String, private val passphrase: String?, private val store: SyncV2Store) {
    private val folders = SyncV2Documents(context, root, budget)
    private var known: List<JSONObject>? = null
    private val pages = mutableMapOf<String, JSONObject>()
    private val positions = mutableMapOf<String, Long>()
    private var pinned = false
    var waiting = 0; private set
    private fun adapter(vararg path: String): SyncV2Documents {
        var directory = root
        for (name in path) directory = folders.directory(directory, name, false) ?: throw SyncV2Missing()
        return SyncV2Documents(context, directory, budget)
    }
    private fun decode(bytes: ByteArray, schema: String): JSONObject = SyncV2Wire.parse(
        SyncV2Wire.decode(bytes, passphrase, SyncV2Wire.COMMIT_BYTES, SyncV2Wire.COMMIT_FILE_BYTES)
    ).also { protocol.validate(schema, it) }
    private fun sameReplica(value: JSONObject, peer: JSONObject) {
        require(value.getString("profile_id") == profile)
        require(value.getString("replica_device_id") == peer.getString("device_id"))
        require(value.getString("replica_incarnation_id") == peer.getString("incarnation_id"))
    }
    private fun manifest(id: String, peer: JSONObject): JSONObject {
        SyncV2Wire.id(id)
        return decode(adapter("recovery", id, "catalog").read(id, SyncV2Wire.COMMIT_FILE_BYTES), "recovery").also {
            sameReplica(it, peer); require(it.getString("checkpoint_id") == id)
        }
    }
    fun manifests(): List<JSONObject> {
        known?.let { return it }
        val result = mutableListOf<JSONObject>()
        val registry = try { adapter("recovery-registry") } catch (_: SyncV2Missing) { return emptyList<JSONObject>().also { known = it } }
        for (id in registry.registrations()) {
            try {
                val peer = decode(registry.read(id, SyncV2Wire.COMMIT_FILE_BYTES), "registration")
                require(SyncV2Wire.registrationId(peer) == id)
                if (peer.getString("profile_id") != profile) continue
                val key = "recovery.tip.$id"
                var previous: String? = null
                store.state(key)?.let { saved ->
                    try {
                        val cached = SyncV2Wire.parse(saved.toByteArray()); protocol.validate("recovery", cached)
                        sameReplica(cached, peer); previous = cached.getString("checkpoint_id"); result.add(cached)
                    } catch (_: IllegalArgumentException) { /* Advisory private cache. */ }
                      catch (_: org.json.JSONException) { }
                }
                if(previous == null) {
                    try {
                        val hint = decode(adapter("recovery-heads").read(id, SyncV2Wire.COMMIT_FILE_BYTES), "recovery_next")
                        sameReplica(hint, peer)
                        val current = manifest(hint.getString("checkpoint_id"), peer)
                        require(current.get("previous_checkpoint_id") == hint.get("previous_checkpoint_id"))
                        result.add(current); previous = current.getString("checkpoint_id")
                        store.state(key, SyncV2Wire.canonical(current))
                    } catch (_: SyncV2Missing) { /* Optional, eventually consistent discovery hint. */ }
                      catch (_: IllegalArgumentException) { }
                      catch (_: org.json.JSONException) { }
                }
                for (generation in 0 until 64) {
                    val announcementId = SyncV2Wire.hash(listOf(profile, peer.getString("device_id"), peer.getString("incarnation_id"), "recovery", previous ?: "first").joinToString("/").toByteArray()).take(32)
                    val next = try { decode(adapter("recovery-index").read(announcementId, SyncV2Wire.COMMIT_FILE_BYTES), "recovery_next") }
                        catch (_: SyncV2Missing) { break }
                    sameReplica(next, peer)
                    require(if (previous == null) next.isNull("previous_checkpoint_id") else next.getString("previous_checkpoint_id") == previous)
                    val current = manifest(next.getString("checkpoint_id"), peer)
                    require(if (previous == null) current.isNull("previous_checkpoint_id") else current.getString("previous_checkpoint_id") == previous)
                    result.add(current); previous = current.getString("checkpoint_id")
                    store.state(key, SyncV2Wire.canonical(current))
                }
            } catch (_: SyncV2Missing) { waiting++ }
              catch (_: IllegalArgumentException) { waiting++ }
              catch (_: org.json.JSONException) { waiting++ }
        }
        return result.asReversed().also { known = it }
    }
    private fun previous(current: JSONObject): JSONObject? {
        if(pinned) return null
        if(current.isNull("previous_checkpoint_id")) return null
        val peer = JSONObject().put("device_id", current.getString("replica_device_id"))
            .put("incarnation_id", current.getString("replica_incarnation_id"))
        return manifest(current.getString("previous_checkpoint_id"), peer)
    }
    fun pin(selected: JSONObject): List<JSONObject> {
        protocol.validate("recovery", selected)
        val peer = JSONObject().put("device_id", selected.getString("replica_device_id")).put("incarnation_id", selected.getString("replica_incarnation_id"))
        val verified = manifest(selected.getString("checkpoint_id"), peer)
        require(SyncV2Wire.canonical(verified) == SyncV2Wire.canonical(selected)) { "Selected checkpoint changed" }
        known = listOf(verified); pinned = true; positions.clear()
        val cursors = mutableListOf<JSONObject>(); val seen = mutableSetOf<String>()
        val collections = verified.getJSONArray("collections").let { values -> (0 until values.length()).map { values.getString(it) }.toSet() }
        val refs = verified.getJSONArray("coverage")
        for(i in 0 until refs.length()) {
            val values = referenced(verified, refs.getJSONObject(i), "recovery_coverage").getJSONArray("cursors")
            for(n in 0 until values.length()) {
                val cursor = values.getJSONObject(n); val sid = SyncV2Wire.stream(cursor)
                require(cursor.getString("profile_id") == profile && cursor.getString("collection") in collections && seen.add(sid))
                positions[sid] = cursor.getLong("last_sequence"); cursors.add(cursor)
            }
        }
        require(cursors.size <= 2048); return cursors
    }
    private fun referenced(current: JSONObject, reference: JSONObject, schema: String): JSONObject {
        val id = SyncV2Wire.id(reference.getString("object_id"))
        val key = current.getString("checkpoint_id") + "/" + id + "/" + reference.getString("sha256")
        pages[key]?.let { return it }
        val bytes = adapter("recovery", current.getString("checkpoint_id"), "catalog").read(id, SyncV2Wire.COMMIT_FILE_BYTES)
        require(bytes.size == reference.getInt("byte_count") && SyncV2Wire.hash(bytes) == reference.getString("sha256"))
        return decode(bytes, schema).also { if(pages.size < 128) pages[key] = it }
    }
    fun verifyRetirement(value: JSONObject) {
        protocol.validate("retirement", value)
        require(value.getString("profile_id") == profile)
        val reference = value.getJSONObject("checkpoint"); require(reference.getInt("byte_count") <= SyncV2Wire.COMMIT_FILE_BYTES)
        val id = SyncV2Wire.id(reference.getString("object_id"))
        val bytes = adapter("recovery", id, "catalog").read(id, SyncV2Wire.COMMIT_FILE_BYTES)
        require(bytes.size == reference.getInt("byte_count") && SyncV2Wire.hash(bytes) == reference.getString("sha256"))
        val current = decode(bytes, "recovery")
        require(current.getString("checkpoint_id") == id && current.getString("profile_id") == profile)
        require(current.getString("replica_device_id") == value.getString("replica_device_id") && current.getString("replica_incarnation_id") == value.getString("replica_incarnation_id"))
        val covered = mutableMapOf<String, String>(); val actual = mutableMapOf<String, String>()
        val claims = value.getJSONArray("covered")
        for(i in 0 until claims.length()) {
            val cursor = claims.getJSONObject(i)
            require(cursor.getString("profile_id") == profile && cursor.getString("device_id") == value.getString("target_device_id") && cursor.getString("incarnation_id") == value.getString("target_incarnation_id") && cursor.getLong("last_sequence") > 0)
            require(covered.put(cursor.getString("collection"), SyncV2Wire.canonical(cursor)) == null)
        }
        val refs = current.getJSONArray("coverage")
        for(i in 0 until refs.length()) {
            val cursors = referenced(current, refs.getJSONObject(i), "recovery_coverage").getJSONArray("cursors")
            for(n in 0 until cursors.length()) {
                val cursor = cursors.getJSONObject(n)
                require(cursor.getString("profile_id") == profile)
                if(cursor.getString("device_id") == value.getString("target_device_id") && cursor.getString("incarnation_id") == value.getString("target_incarnation_id"))
                    require(actual.put(cursor.getString("collection"), SyncV2Wire.canonical(cursor)) == null)
            }
        }
        require(actual == covered)
    }
    fun covered(identity: JSONObject): Long {
        val sid = SyncV2Wire.stream(identity); positions[sid]?.let { return it }
        var covered = 0L
        for (tip in manifests()) {
            try {
            var current: JSONObject? = tip
            for (depth in 0 until 64) {
                val item = current ?: break
                val collections = item.getJSONArray("collections")
                if((0 until collections.length()).any { collections.getString(it) == identity.getString("collection") }) {
                    val refs = item.getJSONArray("coverage")
                    for(i in 0 until refs.length()) {
                        val cursors = referenced(item, refs.getJSONObject(i), "recovery_coverage").getJSONArray("cursors")
                        for(n in 0 until cursors.length()) {
                            val cursor = cursors.getJSONObject(n)
                            require(cursor.getString("profile_id") == profile)
                            if(SyncV2Wire.stream(cursor) == sid) covered = maxOf(covered, cursor.getLong("last_sequence"))
                        }
                    }; break
                }
                current = previous(item)
            }
            } catch (_: SyncV2Missing) { waiting++ }
              catch (_: IllegalArgumentException) { waiting++ }
              catch (_: org.json.JSONException) { waiting++ }
        }
        positions[sid] = covered; return covered
    }
    fun read(kind: String, id: String, limit: Int): ByteArray {
        require(kind in setOf("objects", "registry")); SyncV2Wire.id(id)
        val key = "$kind:$id"; val queue = java.util.ArrayDeque(manifests()); val seen = mutableSetOf<String>()
        while(queue.isNotEmpty() && seen.size < 128) {
            val current = queue.removeFirst(); if(!seen.add(current.getString("checkpoint_id"))) continue
            try {
            var reference = current.getJSONObject("catalog")
            for (depth in 0 until 4) {
                if(key < reference.getString("first_key") || key > reference.getString("last_key")) break
                val page = referenced(current, reference, "recovery_catalog")
                val items = page.getJSONArray("items"); val children = page.getJSONArray("children")
                require((items.length() > 0) != (children.length() > 0))
                if(items.length() > 0) {
                    var previous = ""
                    for (n in 0 until items.length()) {
                        val item = items.getJSONObject(n); val itemKey = item.getString("kind") + ":" + item.getString("object_id")
                        require(itemKey > previous); previous = itemKey
                    }
                    for (n in 0 until items.length()) {
                        val item = items.getJSONObject(n)
                        if(item.getString("kind") + ":" + item.getString("object_id") != key) continue
                        val archive = if(item.isNull("archive_checkpoint_id")) current.getString("checkpoint_id") else item.getString("archive_checkpoint_id")
                        SyncV2Wire.id(archive)
                        val bytes = adapter("recovery", archive, "archive-$kind").read(id, limit)
                        require(bytes.size == item.getInt("byte_count") && SyncV2Wire.hash(bytes) == item.getString("sha256"))
                        return bytes
                    }; break
                }
                var selected: JSONObject? = null; var previous = ""
                for(n in 0 until children.length()) {
                    val child = children.getJSONObject(n)
                    require(child.getString("first_key") > previous && child.getString("last_key") >= child.getString("first_key"))
                    previous = child.getString("last_key")
                    if(key >= child.getString("first_key") && key <= child.getString("last_key")) selected = child
                }
                reference = selected ?: break
            }
            previous(current)?.let { queue.add(it) }
            } catch (_: SyncV2Missing) { waiting++ }
              catch (_: IllegalArgumentException) { waiting++ }
              catch (_: org.json.JSONException) { waiting++ }
        }
        throw SyncV2Missing()
    }
    fun wrap(primary: SyncV2ObjectReader) = object : SyncV2ObjectReader {
        override fun read(id: String, limit: Int): ByteArray = try { primary.read(id, limit) }
            catch (_: SyncV2Missing) { this@SyncV2Recovery.read("objects", id, limit) }
    }
}
