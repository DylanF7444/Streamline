package org.personalhub.metrics

import android.content.Context
import androidx.documentfile.provider.DocumentFile
import org.json.JSONObject

/** Read-only retirement enforcement; no source grants or deletion of originals. */
internal class SyncV2Membership(private val context: Context, private val root: DocumentFile,
    private val budget: SyncV2Budget, private val protocol: SyncV2Schema, private val store: SyncV2Store,
    private val recovery: SyncV2Recovery, private val profile: String, private val passphrase: String?) {
    private val targets = mutableSetOf<String>()
    private val pending = mutableSetOf<String>()
    private val fences = mutableMapOf<String, Long>()
    private val fenceCommits = mutableMapOf<String, String>()
    private val forked = mutableSetOf<String>()
    var waiting = 0; private set
    private fun target(value: JSONObject) = value.getString("target_device_id") + "/" + value.getString("target_incarnation_id")
    private fun retain(value: JSONObject) {
        val target = target(value); targets.add(target)
        val cursors = value.getJSONArray("covered")
        for(i in 0 until cursors.length()) {
            val cursor = cursors.getJSONObject(i); val key = target + "/" + cursor.getString("collection")
            val sequence = cursor.getLong("last_sequence"); val commit = cursor.getString("commit_id")
            if(fences[key] == sequence && fenceCommits[key] != commit) { forked.add(target); waiting++ }
            if(sequence > (fences[key] ?: 0)) fenceCommits[key] = commit
            fences[key] = maxOf(fences[key] ?: 0, cursor.getLong("last_sequence"))
        }
    }
    fun held(device: String, incarnation: String) = "$device/$incarnation" in targets || "$device/$incarnation" in pending
    fun limit(identity: JSONObject): Long? {
        val key = identity.getString("device_id") + "/" + identity.getString("incarnation_id")
        if(key in forked) return 0
        return if(key in targets) fences[key + "/" + identity.getString("collection")] ?: 0 else null
    }
    fun synchronize() {
        budget.check()
        val known = mutableSetOf<String>()
        store.readableDatabase.rawQuery("SELECT key,value FROM state WHERE key LIKE 'membership.%' LIMIT 4097", null).use { rows ->
            while(rows.moveToNext()) {
                budget.check(); require(known.size < 4096)
                val value = SyncV2Wire.parse(rows.getString(1).toByteArray()); protocol.validate("retirement", value)
                require(value.getString("profile_id") == profile)
                val id = value.getString("retirement_id"); require(rows.getString(0) == "membership.$id")
                known.add(id); retain(value)
            }
        }
        val folders = SyncV2Documents(context, root, budget)
        val directory = folders.directory(root, "membership", false) ?: return
        val files = SyncV2Documents(context, directory, budget)
        for(id in files.registrations(4096)) {
            if(id in known) continue
            try {
                val value = SyncV2Wire.parse(SyncV2Wire.decode(files.read(id, SyncV2Wire.COMMIT_FILE_BYTES), passphrase, SyncV2Wire.COMMIT_BYTES, SyncV2Wire.COMMIT_FILE_BYTES))
                protocol.validate("retirement", value); require(value.getString("retirement_id") == id)
                if(value.getString("profile_id") != profile) continue
                pending.add(target(value))
                recovery.verifyRetirement(value)
                budget.check(); store.state("membership.$id", SyncV2Wire.canonical(value))
                retain(value); pending.remove(target(value))
            } catch (_: SyncV2Missing) { waiting++ }
              catch (_: IllegalArgumentException) { waiting++ }
              catch (_: org.json.JSONException) { waiting++ }
        }
    }
}
