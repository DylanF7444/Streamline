package org.personalhub.metrics

import android.content.Context
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** Paged active-profile projection; never opens another folder's cached history. */
@Composable
internal fun SharedHistoryControls(context: Context, refreshKey: Int, action: (suspend () -> Unit) -> Unit) {
    val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
    val active = prefs.getString("folder_sync_v2_context", null)
    var summary by remember(refreshKey, active) { mutableStateOf("Shared history has not been opened.") }
    var rows by remember(refreshKey, active) { mutableStateOf(emptyList<String>()) }
    var after by remember(refreshKey, active) { mutableStateOf<Pair<String, String>?>(null) }
    fun load(next: Boolean) { action {
        val scopes = PhoneIncrementalSync.receives(context).sorted()
        val start = if(next) after else null
        val page = withContext(Dispatchers.IO) {
            if(active == null || !active.matches(Regex("[a-f0-9]{24}")) || scopes.isEmpty()
                || !prefs.getBoolean("folder_sync_configured", false)) Triple("Enable receiving and sync this folder first.", emptyList<String>(), null)
            else SyncV2Store(context, active).use { store ->
                val args = mutableListOf<String>().apply { addAll(scopes) }
                val predicate = if(start == null) "" else " AND (collection>? OR (collection=? AND record_id>?))".also { args.addAll(listOf(start.first, start.first, start.second)) }
                var last: Pair<String, String>? = null; var bytes = 0
                val entries = store.readableDatabase.rawQuery("SELECT collection,record_id,operation_json FROM history WHERE deleted=0 AND collection IN (${scopes.joinToString(",") { "?" }})$predicate ORDER BY collection,record_id LIMIT 50", args.toTypedArray()).use { cursor -> buildList {
                    while(cursor.moveToNext()) {
                        val text = cursor.getString(2); val size = text.toByteArray().size
                        if(bytes + size > 2 * 1024 * 1024 && isNotEmpty()) break
                        bytes += size
                        val operation = JSONObject(text); val wrapper = operation.getJSONObject("payload"); val data = wrapper.getJSONObject("data")
                        val title = when(cursor.getString(0)) {
                            "measurements" -> "${data.getString("metric_id")}: ${data.opt("value")} ${data.getString("unit")} · ${data.getString("start")}"
                            "phone_usage" -> "${data.getString("app")}: ${data.getLong("duration_millis") / 60000} min · ${data.getString("day")}"
                            "locations" -> "${data.getString("recorded_at")} · accuracy ${data.getDouble("accuracy_m")} m"
                            "media_usage" -> "${data.getString("app")}: ${data.getString("title")} · ${data.getString("start")}"
                            else -> data.optString("name", cursor.getString(0))
                        }
                        add("${cursor.getString(0)} · ${wrapper.getString("origin")}\n$title")
                        last = cursor.getString(0) to cursor.getString(1)
                    }
                } }
                Triple("Showing ${entries.size} entries from this folder's approved received history.", entries, last)
            }
        }
        withContext(Dispatchers.Main) {
            if(prefs.getString("folder_sync_v2_context", null) == active && PhoneIncrementalSync.receives(context).sorted() == scopes) {
                summary = page.first; rows = page.second; after = page.third
            } else { summary = "Folder or receiving choices changed. Open the history again."; rows = emptyList(); after = null }
        }
    } }
    OutlinedButton(onClick = { load(false) }) { Text("Review received shared history") }
    if(after != null) OutlinedButton(onClick = { load(true) }) { Text("Next received page") }
    Text(summary)
    Column { rows.forEach { Text(it) } }
}
