package org.personalhub.metrics

import android.content.Context
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import java.time.Instant
import java.time.LocalDate
import java.util.UUID
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

object MobileProtocol {
    val sections =
        linkedMapOf(
            "daily" to "Daily overview",
            "weekly" to "Weekly review",
            "tasks" to "Tasks",
            "calendar" to "Calendar",
            "inbox" to "Alerts",
            "watches" to "Watchlists",
            "news" to "News",
            "messages" to "Messages",
            "sources" to "Source health",
            "activity" to "Activity",
            "reflections" to "Reflections",
            "screen_time" to "Desktop screen time",
            "metrics" to "Metrics",
            "places" to "Places",
            "travel" to "Travel history",
        )

    fun query(
        section: String,
        start: String,
        end: String,
        search: String,
        offset: Int,
    ): JSONObject {
        require(section in sections && search.length <= 240 && offset in 0..1_000_000)
        val first = LocalDate.parse(start)
        val last = LocalDate.parse(end)
        require(!last.isBefore(first) && !last.isAfter(first.plusDays(30)))
        return JSONObject()
            .put("section", section)
            .put("start", start)
            .put("end", end)
            .put("search", search)
            .put("offset", offset)
            .put("limit", 30)
    }

    fun validatePage(page: JSONObject, query: JSONObject): JSONObject {
        require(page.getString("format") == "personal-hub-mobile-v1")
        for (key in listOf("section", "start", "end")) require(
            page.getString(key) == query.getString(key),
        )
        Instant.parse(page.getString("fetched_at"))
        java.time.ZoneId.of(page.getString("timezone"))
        val rows = page.getJSONArray("rows")
        require(rows.length() <= 50)
        for (index in 0 until rows.length()) {
            val row = rows.getJSONObject(index)
            for ((key, maximum) in
                mapOf("id" to 512, "title" to 240, "detail" to 6000, "source" to 160, "at" to 64)) {
                val value = row.getString(key)
                require(row.get(key) is String && value.codePointCount(0, value.length) <= maximum)
            }
        }
        require(page.getInt("next_offset") == query.getInt("offset") + rows.length())
        require(!page.getBoolean("has_more") || rows.length() > 0)
        page.getBoolean("limited")
        return page
    }

    fun capture(
        kind: String,
        title: String,
        body: String,
        day: String,
        minutes: String,
        zone: java.time.ZoneId = java.time.ZoneId.systemDefault(),
    ): JSONObject {
        require(kind in setOf("task", "progress", "reflection"))
        require(title.isNotBlank() && title.length <= 240 && body.length <= 20_000)
        LocalDate.parse(day)
        val duration =
            if (minutes.isBlank()) null else minutes.toInt().also { require(it in 1..525600) }
        require(kind == "progress" || duration == null)
        return JSONObject()
            .put("capture_id", UUID.randomUUID().toString())
            .put("kind", kind)
            .put("title", title.trim())
            .put("body", body)
            .put("day", day)
            .put(
                "occurred_at",
                if (kind == "progress")
                    LocalDate.parse(day)
                        .atTime(java.time.LocalTime.now(zone))
                        .atZone(zone)
                        .toInstant()
                        .toString()
                else Instant.now().toString(),
            )
            .put("duration_minutes", duration ?: JSONObject.NULL)
    }
}

/** Encrypted, bounded snapshots and durable capture queue; Android backup is disabled. */
class MobileData(
    private val context: Context,
    private val networkAvailable: () -> Boolean = { AutoSync.localNetwork(context) },
    private val transport: (JSONObject, String, JSONObject) -> JSONObject =
        { connection, path, payload ->
            RootClient(connection).post(path, payload)
        },
) {
    companion object {
        private val guard = Any()
        private const val MAX_AGE_SECONDS = 7 * 86400L
    }

    private val store = CredentialStore(context, storageName = "private-mobile-workspace")
    private val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)

    private fun state(): JSONObject =
        (store.load() ?: JSONObject()).apply {
            if (!has("pending")) put("pending", JSONArray())
            if (!has("pages")) put("pages", JSONObject())
            val pages = getJSONObject("pages")
            for (key in pages.keys().asSequence().toList()) {
                val saved = pages.getJSONObject(key).getLong("saved")
                val age = Instant.now().epochSecond - saved
                if (age < 0 || age > MAX_AGE_SECONDS) pages.remove(key)
            }
        }

    private fun connection(): JSONObject {
        check(!prefs.getBoolean("mobile_paused", false)) { "paused" }
        check(networkAvailable()) { "local_network" }
        return CredentialStore(context).load() ?: error("pair_first")
    }

    private fun owner(connection: JSONObject) =
        connection.getString("source_id") + ":" + connection.getString("fingerprint")

    private fun cacheKey(query: JSONObject) = query.toString()

    fun pending(): List<JSONObject> =
        synchronized(guard) {
            val data = state()
            store.save(data)
            val values = data.getJSONArray("pending")
            (0 until values.length()).map { values.getJSONObject(it) }
        }

    fun enqueue(payload: JSONObject) =
        synchronized(guard) {
            val data = state()
            val queue = data.getJSONArray("pending")
            check(queue.length() < 500) { "queue_full" }
            val destination = CredentialStore(context).load()?.let { owner(it) } ?: ""
            queue.put(JSONObject().put("payload", payload).put("destination", destination))
            check(queue.toString().toByteArray().size <= 4 * 1024 * 1024) { "queue_full" }
            store.save(data)
        }

    fun discard(id: String) =
        synchronized(guard) {
            val data = state()
            val queue = data.getJSONArray("pending")
            data.put(
                "pending",
                JSONArray(
                    (0 until queue.length())
                        .map { queue.getJSONObject(it) }
                        .filter { it.getJSONObject("payload").getString("capture_id") != id },
                ),
            )
            store.save(data)
        }

    fun cached(query: JSONObject): JSONObject? =
        synchronized(guard) {
            val data = state()
            store.save(data)
            val connection = CredentialStore(context).load() ?: return null
            val cached = data.getJSONObject("pages").optJSONObject(cacheKey(query)) ?: return null
            if (cached.getString("owner") != owner(connection)) return null
            MobileProtocol.validatePage(cached.getJSONObject("page"), query)
        }

    fun clearDownloads() =
        synchronized(guard) {
            val data = state()
            data.put("pages", JSONObject())
            data.put("cache_generation", data.optLong("cache_generation") + 1)
            store.save(data)
        }

    fun draft(): JSONObject = synchronized(guard) { state().optJSONObject("draft") ?: JSONObject() }

    fun draft(title: String, body: String, kind: String, day: String, minutes: String) =
        synchronized(guard) {
            val data = state()
            data.put(
                "draft",
                JSONObject()
                    .put("title", title)
                    .put("body", body)
                    .put("kind", kind)
                    .put("day", day)
                    .put("minutes", minutes),
            )
            store.save(data)
        }

    fun fetch(query: JSONObject): JSONObject {
        val selected = connection()
        val generation = synchronized(guard) { state().optLong("cache_generation") }
        val page =
            MobileProtocol.validatePage(transport(selected, "/v1/mobile/query", query), query)
        synchronized(guard) {
            // Recheck pause before retaining content returned during an in-flight pause.
            check(!prefs.getBoolean("mobile_paused", false))
            val data = state()
            check(data.optLong("cache_generation") == generation) { "downloads_cleared" }
            val pages = data.getJSONObject("pages")
            pages.put(
                cacheKey(query),
                JSONObject()
                    .put("owner", owner(selected))
                    .put("saved", Instant.now().epochSecond)
                    .put("page", page),
            )
            while (pages.length() > 12) {
                val oldest =
                    pages.keys().asSequence().minBy { pages.getJSONObject(it).getLong("saved") }
                pages.remove(oldest)
            }
            store.save(data)
        }
        return page
    }

    fun sendPending(): Int {
        var sent = 0
        for (entry in pending()) {
            val selected = connection() // Transport and pause checked before every request.
            val destination = owner(selected)
            val payload = entry.getJSONObject("payload")
            val id = payload.getString("capture_id")
            synchronized(guard) {
                val data = state()
                val queue = data.getJSONArray("pending")
                val saved =
                    (0 until queue.length())
                        .map { queue.getJSONObject(it) }
                        .firstOrNull { it.getJSONObject("payload").getString("capture_id") == id }
                        ?: return@synchronized
                check(saved.getString("destination") in setOf("", destination)) { "different_pc" }
                saved.put("destination", destination)
                store.save(data) // Bind destination durably before sending.
            }
            val result = transport(selected, "/v1/mobile/capture", payload)
            check(result.getString("capture_id") == id && result.getString("state") == "saved")
            discard(id)
            sent++
        }
        return sent
    }

    fun failure(error: Exception): String =
        when (error) {
            is RootResponseException ->
                when (error.statusCode) {
                    401 -> "Pair this step source with the PC again. Existing entries stay queued."
                    403 ->
                        "On the PC, open Metrics → Devices and transfer → Desktop access for companion and approve this source. Unlock Hub and turn off privacy masking."
                    404 -> "Update the desktop app to support companion review."
                    400 ->
                        "The PC could not accept this entry or query. Check dates, phone time and entered values. Entries remain queued."
                    503 -> "Resume network refresh and unlock the desktop app."
                    else ->
                        "The PC is busy or unavailable. Retry later; queued entries are retained."
                }
            else ->
                when (error.message) {
                    "paused" -> "Desktop transfers are paused on this phone."
                    "local_network" ->
                        "Use the same Wi-Fi or Ethernet network as your PC, without cellular or VPN."
                    "pair_first" ->
                        "Open Phone & connection, choose Local network, and pair this source with your PC."
                    "different_pc" ->
                        "A queued entry belongs to another PC or step source. Select its original source and pairing to send it."
                    "queue_full" ->
                        "The capture queue is full (500). Send or discard entries before adding more."
                    else ->
                        "Could not finish. Check the PC receiver, pairing, dates and entered values. Saved downloads and queued entries are preserved."
                }
        }
}

@Composable
fun MobileWorkspace(context: Context, available: Boolean) {
    val zone = rememberAppTimezone(context)
    val data = remember { MobileData(context) }
    val prefs = remember { context.getSharedPreferences("metrics", Context.MODE_PRIVATE) }
    val scope = rememberCoroutineScope()
    var section by remember { mutableStateOf("daily") }
    var start by remember { mutableStateOf(LocalDate.now(zone).toString()) }
    var end by remember { mutableStateOf(LocalDate.now(zone).toString()) }
    var search by remember { mutableStateOf("") }
    var offset by remember { mutableIntStateOf(0) }
    var page by remember { mutableStateOf<JSONObject?>(null) }
    var pending by remember { mutableStateOf<List<JSONObject>>(emptyList()) }
    var busy by remember { mutableStateOf(false) }
    var paused by remember { mutableStateOf(prefs.getBoolean("mobile_paused", false)) }
    var status by remember {
        mutableStateOf(
            "Refresh to retrieve data from the PC. Downloads are available offline for seven days.",
        )
    }
    var capture by remember { mutableStateOf(false) }
    var kind by remember { mutableStateOf("progress") }
    var title by remember { mutableStateOf("") }
    var body by remember { mutableStateOf("") }
    var minutes by remember { mutableStateOf("") }
    var captureDay by remember { mutableStateOf(LocalDate.now(zone).toString()) }
    var confirmDiscard by remember { mutableStateOf<String?>(null) }
    var draftLoaded by remember { mutableStateOf(false) }
    var previousOffsets by remember { mutableStateOf<List<Int>>(emptyList()) }
    LaunchedEffect(Unit) {
        try {
            val draft = withContext(Dispatchers.IO) { data.draft() }
            title = draft.optString("title")
            body = draft.optString("body")
            kind = draft.optString("kind", "progress")
            captureDay = draft.optString("day", LocalDate.now(zone).toString())
            minutes = draft.optString("minutes")
            draftLoaded = true
        } catch (error: Exception) {
            if (error is kotlinx.coroutines.CancellationException) throw error
            status = data.failure(error)
        }
    }
    LaunchedEffect(title, body, kind, captureDay, minutes, draftLoaded) {
        if (!draftLoaded) return@LaunchedEffect
        kotlinx.coroutines.delay(400)
        withContext(Dispatchers.IO) { data.draft(title, body, kind, captureDay, minutes) }
    }

    fun run(block: suspend () -> Unit) {
        busy = true
        scope.launch {
            try {
                block()
            } catch (error: Exception) {
                if (error is kotlinx.coroutines.CancellationException) throw error
                status = data.failure(error)
            } finally {
                busy = false
            }
        }
    }

    LaunchedEffect(section, start, end, search, offset) {
        page = null
        try {
            val query = MobileProtocol.query(section, start, end, search, offset)
            page =
                withContext(Dispatchers.IO) {
                    data.cached(query) ?: if (offset > 0) data.fetch(query) else null
                }
            pending = withContext(Dispatchers.IO) { data.pending() }
        } catch (error: Exception) {
            if (error is kotlinx.coroutines.CancellationException) throw error
            status = data.failure(error)
        }
    }
    LaunchedEffect(Unit) {
        while (true) {
            kotlinx.coroutines.delay(60_000)
            try {
                val query = MobileProtocol.query(section, start, end, search, offset)
                page = withContext(Dispatchers.IO) { data.cached(query) }
            } catch (cancelled: kotlinx.coroutines.CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                page = null
            }
        }
    }
    val enabled = available && !busy
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        FilterChip(
            selected = !capture,
            onClick = { capture = false },
            label = { Text("Review desktop") },
        )
        FilterChip(
            selected = capture,
            onClick = { capture = true },
            label = { Text("Capture (${pending.size})") },
        )
    }
    Text("PC data and mobile capture", style = MaterialTheme.typography.titleLarge)
    Text(
        "Pair in Phone & connection, then approve desktop access for that source on Windows. Desktop transfers use the pinned local network connection, including when steps use the cloud relay.",
    )
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        Text("Pause desktop transfers")
        Switch(
            checked = paused,
            onCheckedChange = {
                paused = it
                prefs.edit().putBoolean("mobile_paused", it).apply()
            },
        )
    }
    Text(status, color = MaterialTheme.colorScheme.primary)
    if (!capture) {
        Row(
            Modifier.horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            for ((id, label) in MobileProtocol.sections) FilterChip(
                selected = section == id,
                enabled = enabled,
                onClick = {
                    section = id
                    offset = 0
                    previousOffsets = emptyList()
                },
                label = { Text(label) },
            )
        }
        Text(MobileProtocol.sections.getValue(section), style = MaterialTheme.typography.titleLarge)
        OutlinedTextField(
            start,
            {
                start = it.take(10)
                offset = 0
            },
            label = { Text("From (YYYY-MM-DD)") },
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            end,
            {
                end = it.take(10)
                offset = 0
            },
            label = { Text("Through (YYYY-MM-DD)") },
            modifier = Modifier.fillMaxWidth(),
        )
        Text(
            "Dates apply to logging, calendar, metrics and visits. Tasks, alerts, news and watches show current retained data. Weekly review uses the Monday–Sunday week containing From.",
        )
        OutlinedTextField(
            search,
            {
                search = it.take(240)
                offset = 0
            },
            label = { Text("Search this section") },
            modifier = Modifier.fillMaxWidth(),
        )
        Button(
            enabled = enabled && !paused,
            onClick = {
                run {
                    val query = MobileProtocol.query(section, start, end, search, offset)
                    val received = withContext(Dispatchers.IO) { data.fetch(query) }
                    if (
                        query.toString() ==
                            MobileProtocol.query(section, start, end, search, offset).toString()
                    )
                        page = received
                    status =
                        "Desktop snapshot received. Provider data reflects the PC's last refresh."
                }
            },
        ) {
            Text("Refresh from desktop")
        }
        page?.let { snapshot ->
            Text(
                "Downloaded: ${snapshot.getString("fetched_at")}\nDesktop timezone: ${snapshot.getString("timezone")}\nOffline snapshot • refresh to check for changes",
                style = MaterialTheme.typography.labelLarge,
            )
            if (snapshot.getBoolean("limited"))
                Text(
                    "This section reached its review limit. Narrow the dates or review the full history on your PC.",
                )
            val rows = snapshot.getJSONArray("rows")
            if (rows.length() == 0) Text("No matching data in this desktop snapshot.")
            // The saved copy is read again every minute; only another download is new.
            val shownDownload = "$section $start $end $offset ${snapshot.getString("fetched_at")}"
            for (index in 0 until rows.length()) {
                val row = rows.getJSONObject(index)
                Card(Modifier.fillMaxWidth().enter(shownDownload, index)) {
                    Column(
                        Modifier.padding(12.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Text(row.getString("title"), style = MaterialTheme.typography.titleMedium)
                        Text(
                            "${row.getString("source")} • ${row.getString("at")}",
                            style = MaterialTheme.typography.labelMedium,
                        )
                        Text(row.getString("detail"))
                    }
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(
                    enabled = enabled && offset > 0,
                    onClick = {
                        offset = previousOffsets.lastOrNull() ?: 0
                        previousOffsets = previousOffsets.dropLast(1)
                    },
                ) {
                    Text("Previous page")
                }
                OutlinedButton(
                    enabled = enabled && snapshot.getBoolean("has_more"),
                    onClick = {
                        previousOffsets = previousOffsets + offset
                        offset = snapshot.getInt("next_offset")
                    },
                ) {
                    Text("Next page")
                }
            }
        }
            ?: Text(
                "No download for this view. Choose a section and refresh while the PC receiver is running.",
            )
        if (page == null && offset > 0)
            OutlinedButton(
                onClick = {
                    offset = previousOffsets.lastOrNull() ?: 0
                    previousOffsets = previousOffsets.dropLast(1)
                },
            ) {
                Text("Previous page")
            }
        TextButton(
            enabled = enabled,
            onClick = {
                run {
                    withContext(Dispatchers.IO) { data.clearDownloads() }
                    page = null
                    status = "Downloaded desktop data cleared. Queued captures are retained."
                }
            },
        ) {
            Text("Clear downloaded desktop data")
        }
    } else {
        Text(
            "New entries are saved on this phone, then sent to the selected paired PC. They create separate local records; existing desktop records are unchanged.",
        )
        Row(
            Modifier.horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            for ((id, label) in
                mapOf(
                    "progress" to "Progress",
                    "reflection" to "Reflection",
                    "task" to "Task",
                )) FilterChip(
                selected = kind == id,
                onClick = {
                    kind = id
                    minutes = ""
                },
                label = { Text(label) },
            )
        }
        OutlinedTextField(
            title,
            { title = it.take(240) },
            label = { Text("Title") },
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            body,
            { body = it.take(20_000) },
            label = { Text("Notes / reflection") },
            minLines = 3,
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            captureDay,
            { captureDay = it.take(10) },
            label = {
                Text(if (kind == "task") "Due date (YYYY-MM-DD)" else "Log date (YYYY-MM-DD)")
            },
            modifier = Modifier.fillMaxWidth(),
        )
        if (kind == "progress")
            OutlinedTextField(
                minutes,
                { minutes = it.take(6) },
                label = { Text("Entered minutes (optional)") },
                modifier = Modifier.fillMaxWidth(),
            )
        Button(
            enabled = enabled && title.isNotBlank(),
            onClick = {
                run {
                    val payload = MobileProtocol.capture(kind, title, body, captureDay, minutes, zone)
                    withContext(Dispatchers.IO) { data.enqueue(payload) }
                    title = ""
                    body = ""
                    minutes = ""
                    withContext(Dispatchers.IO) { data.draft("", "", kind, captureDay, "") }
                    pending = withContext(Dispatchers.IO) { data.pending() }
                    status = "Saved on this phone. Send queued entries when your PC is reachable."
                }
            },
        ) {
            Text("Save to phone queue")
        }
        Button(
            enabled = enabled && !paused && pending.isNotEmpty(),
            onClick = {
                run {
                    try {
                        val sent = withContext(Dispatchers.IO) { data.sendPending() }
                        status = "$sent entries confirmed by the desktop."
                    } finally {
                        pending = withContext(Dispatchers.IO) { data.pending() }
                    }
                }
            },
        ) {
            Text("Send queued entries to desktop")
        }
        for (entry in pending) {
            val payload = entry.getJSONObject("payload")
            val id = payload.getString("capture_id")
            key(id) {
                Column(
                    Modifier.fillMaxWidth().enter(id),
                    verticalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                    Text(
                        "${payload.getString("kind")} • ${payload.getString("day")}\n${payload.getString("title")}",
                    )
                    Text(
                        "Destination: ${entry.getString("destination").substringBefore(':').ifBlank { "Next paired PC" }}",
                        style = MaterialTheme.typography.labelMedium,
                    )
                    TextButton(
                        enabled = enabled,
                        onClick = { confirmDiscard = id },
                    ) {
                        Text("Discard queued entry")
                    }
                }
            }
        }
    }
    confirmDiscard?.let { id ->
        AlertDialog(
            onDismissRequest = { confirmDiscard = null },
            title = { Text("Discard queued entry?") },
            text = {
                Text(
                    "This removes the phone's queued copy. An entry already received by the PC remains there.",
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        confirmDiscard = null
                        run {
                            withContext(Dispatchers.IO) { data.discard(id) }
                            pending = withContext(Dispatchers.IO) { data.pending() }
                        }
                    },
                ) {
                    Text("Discard")
                }
            },
            dismissButton = { TextButton(onClick = { confirmDiscard = null }) { Text("Cancel") } },
        )
    }
}
