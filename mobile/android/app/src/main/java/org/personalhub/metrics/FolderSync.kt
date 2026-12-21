package org.personalhub.metrics

import android.content.Context
import android.net.Uri
import androidx.documentfile.provider.DocumentFile
import java.io.ByteArrayOutputStream
import java.security.MessageDigest
import java.security.SecureRandom
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.util.Base64
import java.util.UUID
import javax.crypto.AEADBadTagException
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.CancellationException
import org.bouncycastle.crypto.generators.SCrypt
import org.json.JSONArray
import org.json.JSONObject

private const val SYNC_DIRECTORY = ".personal-hub-sync"
private const val SYNC_FORMAT = "personal-hub-sync-bundle-v1"
private const val SYNC_PLAINTEXT_FORMAT = "personal-hub-sync-unencrypted-v1"
private const val SYNC_AAD = "personal-hub-sync-bundle-v1"
private const val SYNC_FILE_LIMIT = 20 * 1024 * 1024
private const val SYNC_PLAINTEXT_LIMIT = 16 * 1024 * 1024
private const val SYNC_RECORD_LIMIT = 50_000
private const val CONFIG_STORE = "private-shared-folder-sync"
private val DEVICE_SHARD = Regex("device-([a-f0-9]{32})\\.sync")

/** Android-compatible encoding for the existing desktop shared-folder shard format. */
object SharedFolderBundle {
    fun encrypt(
        plaintext: ByteArray,
        passphrase: String?,
        salt: ByteArray = random(16),
        nonce: ByteArray = random(12),
    ): ByteArray {
        require(plaintext.size <= SYNC_PLAINTEXT_LIMIT)
        if (passphrase == null) {
            val payload = JSONObject(plaintext.toString(Charsets.UTF_8))
            val result = JSONObject()
                .put("format", SYNC_PLAINTEXT_FORMAT)
                .put("payload", payload)
                .toString()
                .toByteArray(Charsets.US_ASCII)
            require(result.size <= SYNC_FILE_LIMIT)
            return result
        }
        require(passphrase.codePointCount(0, passphrase.length) in 12..1024)
        require(salt.size == 16 && nonce.size == 12)
        val key = SCrypt.generate(passphrase.toByteArray(Charsets.UTF_8), salt, 16384, 8, 1, 32)
        try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
            cipher.updateAAD(SYNC_AAD.toByteArray(Charsets.US_ASCII))
            val encrypted = cipher.doFinal(plaintext)
            val result = JSONObject()
                .put("format", SYNC_FORMAT)
                .put("kdf", "scrypt")
                .put("cipher", "aes-256-gcm")
                .put("salt", Base64.getUrlEncoder().encodeToString(salt))
                .put("nonce", Base64.getUrlEncoder().encodeToString(nonce))
                .put("ciphertext", Base64.getUrlEncoder().encodeToString(encrypted))
                .toString()
                .toByteArray(Charsets.US_ASCII)
            require(result.size <= SYNC_FILE_LIMIT)
            return result
        } finally {
            key.fill(0)
        }
    }

    fun decrypt(bundle: ByteArray, passphrase: String?): ByteArray {
        require(bundle.isNotEmpty() && bundle.size <= SYNC_FILE_LIMIT)
        val envelope = JSONObject(bundle.toString(Charsets.US_ASCII))
        if (passphrase == null) {
            require(envelope.optString("format") == SYNC_PLAINTEXT_FORMAT)
            require(envelope.keys().asSequence().toSet() == setOf("format", "payload"))
            return envelope.getJSONObject("payload").toString().toByteArray(Charsets.UTF_8)
                .also { require(it.size <= SYNC_PLAINTEXT_LIMIT) }
        }
        require(passphrase.codePointCount(0, passphrase.length) in 12..1024)
        require(
            envelope.keys().asSequence().toSet() ==
                setOf("format", "kdf", "cipher", "salt", "nonce", "ciphertext") &&
                envelope.getString("format") == SYNC_FORMAT &&
                envelope.getString("kdf") == "scrypt" &&
                envelope.getString("cipher") == "aes-256-gcm",
        )
        val salt = Base64.getUrlDecoder().decode(envelope.getString("salt"))
        val nonce = Base64.getUrlDecoder().decode(envelope.getString("nonce"))
        val encrypted = Base64.getUrlDecoder().decode(envelope.getString("ciphertext"))
        require(salt.size == 16 && nonce.size == 12)
        val key = SCrypt.generate(passphrase.toByteArray(Charsets.UTF_8), salt, 16384, 8, 1, 32)
        try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
            cipher.updateAAD(SYNC_AAD.toByteArray(Charsets.US_ASCII))
            return cipher.doFinal(encrypted).also { require(it.size <= SYNC_PLAINTEXT_LIMIT) }
        } catch (_: AEADBadTagException) {
            throw IllegalArgumentException("Shared-folder passphrase or file is invalid.")
        } finally {
            key.fill(0)
        }
    }

    private fun random(size: Int) = ByteArray(size).also { SecureRandom().nextBytes(it) }
}

/** Builds the narrow Hub history records that are allowed from the phone. */
object PhoneFolderSnapshot {
    private const val EPOCH = "2000-01-01T00:00:00Z"

    fun identity(collection: String, vararg keys: String): String {
        // Match Python json.dumps(..., ensure_ascii=True, separators=(",", ":")).
        // Android JSONArray escapes '/', but the JVM org.json test library does not.
        val values = (listOf(collection) + keys).joinToString(",", "[", "]") { value ->
            buildString {
                append('"')
                for (char in value) {
                    append(when (char) {
                        '"' -> "\\\""
                        '\\' -> "\\\\"
                        '\b' -> "\\b"
                        '\u000c' -> "\\f"
                        '\n' -> "\\n"
                        '\r' -> "\\r"
                        '\t' -> "\\t"
                        else -> if (char.code < 32 || char.code > 126)
                            "\\u%04x".format(java.util.Locale.ROOT, char.code)
                        else char.toString()
                    })
                }
                append('"')
            }
        }
        return MessageDigest.getInstance("SHA-256")
            .digest(values.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
    }

    fun historyRecord(
        collection: String,
        recordId: String,
        updatedAt: String,
        origin: String,
        sourceId: String?,
        data: JSONObject,
    ): JSONObject {
        val payload = JSONObject()
            .put("origin", origin)
            .put("source_id", sourceId ?: JSONObject.NULL)
            .put("data", data)
            .put("restored_at", JSONObject.NULL)
        return record(
            collection,
            recordId,
            updatedAt,
            payload,
        )
    }

    fun record(collection: String, recordId: String, updatedAt: String, payload: JSONObject) =
        JSONObject()
            .put("collection", collection)
            .put("record_id", recordId)
            .put("updated_at", updatedAt)
            .put("payload", payload)

    fun snapshot(
        deviceId: String,
        profileId: String?,
        generatedAt: String,
        records: List<JSONObject>,
    ): ByteArray {
        require(deviceId.matches(Regex("[a-f0-9]{32}")))
        require(records.size <= SYNC_RECORD_LIMIT)
        val keys = records.map { it.getString("collection") + "\u0000" + it.getString("record_id") }
        require(keys.size == keys.toSet().size)
        val payload = JSONObject()
            .put("format", "personal-hub-sync-snapshot-v1")
            .put("profile_id", profileId ?: JSONObject.NULL)
            .put("device_id", deviceId)
            .put("generated_at", generatedAt)
            .put("records", JSONArray(records))
            .put("tombstones", JSONArray())
            .toString()
            .toByteArray(Charsets.UTF_8)
        require(payload.size <= SYNC_PLAINTEXT_LIMIT)
        return payload
    }

    fun definition(): JSONObject = JSONObject()
        .put("metric_id", "steps")
        .put("name", "Steps")
        .put("unit", "count")
        .put("kind", "interval")
        .put("aggregation", "sum")

    fun definitionRecord(updatedAt: String = EPOCH) = historyRecord(
        "metric_definitions",
        identity("metric_definitions", "steps"),
        updatedAt,
        "shared",
        null,
        definition(),
    )

    fun sourceRecord(
        sourceId: String,
        name: String,
        timezone: String?,
        updatedAt: String = EPOCH,
    ): JSONObject {
        val source = JSONObject()
            .put("source_id", sourceId)
            .put("name", name)
            .put("metric_ids", JSONArray().put("steps"))
            .put("reporting_timezone", timezone ?: JSONObject.NULL)
        return historyRecord(
            "metric_sources",
            identity("metric_sources", sourceId),
            updatedAt,
            sourceId,
            null,
            source,
        )
    }
}

private data class FolderSettings(
    val treeUri: Uri,
    val passphrase: String?,
    val deviceId: String,
)

/** Direct phone-to-shared-folder publishing. It never writes the desktop database or vault. */
object PhoneFolderSync {
    private val guard = Mutex()

    fun configured(context: Context): Boolean = load(context) != null

    fun configure(context: Context, uri: Uri, passphrase: String?) {
        if (passphrase != null) require(passphrase.codePointCount(0, passphrase.length) in 12..1024)
        val root = requireNotNull(DocumentFile.fromTreeUri(context, uri))
        require(root.isDirectory && root.canWrite()) { "Choose a writable shared folder." }
        val old = CredentialStore(context, storageName = CONFIG_STORE).load()
        val deviceId = old?.optString("device_id")?.takeIf { it.matches(Regex("[a-f0-9]{32}")) }
            ?: UUID.randomUUID().toString().replace("-", "")
        val directory = root.findFile(SYNC_DIRECTORY)
        if (directory != null) discoverProfile(directory, passphrase, deviceId, context)
        val config = JSONObject()
            .put("tree_uri", uri.toString())
            .put("device_id", deviceId)
            .put("created_at", old?.optString("created_at") ?: Instant.now().toString())
            .put("protected", passphrase != null)
        if (passphrase != null) config.put("passphrase", passphrase)
        context.contentResolver.takePersistableUriPermission(
            uri,
            android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION or
                android.content.Intent.FLAG_GRANT_WRITE_URI_PERMISSION,
        )
        CredentialStore(context, storageName = CONFIG_STORE).save(config)
        old?.optString("tree_uri")?.let { oldUri ->
            if (oldUri != uri.toString()) {
                try {
                    context.contentResolver.releasePersistableUriPermission(
                        Uri.parse(oldUri),
                        android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION or
                            android.content.Intent.FLAG_GRANT_WRITE_URI_PERMISSION,
                    )
                } catch (_: Exception) {
                    // The old provider may have expired its grant already.
                }
            }
        }
        context.getSharedPreferences("metrics", Context.MODE_PRIVATE).edit()
            .putBoolean("folder_sync_configured", true)
            .putBoolean("folder_sync_automatic", false)
            .putBoolean("folder_share_steps", false)
            .putBoolean("folder_share_usage", false)
            .putBoolean("folder_share_travel", false)
            .putBoolean("folder_share_playback", false)
            .remove("folder_sync_last_status")
            .remove("last_auto_attempt")
            .apply()
    }

    fun forget(context: Context) {
        val config = CredentialStore(context, storageName = CONFIG_STORE).load()
        if (config != null) {
            val uri = Uri.parse(config.getString("tree_uri"))
            val deviceId = config.getString("device_id")
            val root = requireNotNull(DocumentFile.fromTreeUri(context, uri))
            val directory = root?.findFile(SYNC_DIRECTORY)
            val shard = directory?.findFile("device-$deviceId.sync")
            require(shard == null || shard.delete()) {
                "The phone shard could not be removed. Folder settings are still saved."
            }
            try {
                context.contentResolver.releasePersistableUriPermission(
                    uri,
                    android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION or
                        android.content.Intent.FLAG_GRANT_WRITE_URI_PERMISSION,
                )
            } catch (_: Exception) {
                // The provider may have expired the grant already.
            }
        }
        CredentialStore(context, storageName = CONFIG_STORE).clear()
        context.getSharedPreferences("metrics", Context.MODE_PRIVATE).edit()
            .putBoolean("folder_sync_configured", false)
            .putBoolean("folder_sync_automatic", false)
            .putBoolean("folder_share_steps", false)
            .putBoolean("folder_share_usage", false)
            .putBoolean("folder_share_travel", false)
            .putBoolean("folder_share_playback", false)
            .remove("folder_sync_last_success")
            .putString("folder_sync_last_status", "Shared-folder upload disconnected.")
            .apply()
        AutoSync.schedule(context)
    }

    fun automaticEnabled(context: Context): Boolean =
        context.getSharedPreferences("metrics", Context.MODE_PRIVATE).let { prefs ->
            prefs.getBoolean("folder_sync_automatic", false) &&
                prefs.getBoolean("folder_sync_configured", false)
        }

    suspend fun upload(context: Context, automatic: Boolean = false): String =
        guard.withLock {
            val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
            if (automatic && !prefs.getBoolean("folder_sync_automatic", false))
                return "Automatic folder upload is off. Phone history is unchanged."
            val config = load(context)
                ?: return "Choose a shared folder and save its sync protection first."
            if (automatic && !prefs.getBoolean("folder_sync_automatic", false))
                return "Automatic folder upload was paused. Phone history is unchanged."
            try {
                val root = requireNotNull(DocumentFile.fromTreeUri(context, config.treeUri))
                require(root.isDirectory && root.canWrite()) { "Shared folder is unavailable." }
                val directory = root.findFile(SYNC_DIRECTORY)
                    ?: root.createDirectory(SYNC_DIRECTORY)
                    ?: throw IllegalStateException("Shared sync folder could not be created.")
                require(directory.isDirectory && directory.canWrite())
                val profileId = discoverProfile(directory, config.passphrase, config.deviceId, context)
                val playbackGeneration = PlaybackHistory.generation(context)
                val (records, counts) = buildRecords(context, prefs)
                val plain = PhoneFolderSnapshot.snapshot(
                    config.deviceId,
                    profileId,
                    Instant.now().toString(),
                    records,
                )
                val bundle = SharedFolderBundle.encrypt(plain, config.passphrase)
                if (counts.playback > 0 && (!prefs.getBoolean("folder_share_playback",false) || playbackGeneration != PlaybackHistory.generation(context)))
                    return "Playback sharing or recording changed before publication. Retry the upload; phone originals are preserved."
                if (automatic && !prefs.getBoolean("folder_sync_automatic", false))
                    return "Automatic folder upload was paused before publishing. Phone history is unchanged."
                publish(directory, "device-${config.deviceId}.sync", bundle, context)
                val status = "Uploaded ${counts.steps} step, ${counts.usage} app-usage, ${counts.travel} travel and ${counts.playback} playback records to the shared folder. Phone originals are preserved."
                prefs.edit()
                    .putLong("folder_sync_last_success", System.currentTimeMillis())
                    .putString("folder_sync_last_status", status)
                    .apply()
                status
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                val status = "Shared-folder upload failed. Check the selected folder, provider access, passphrase, and free space; phone originals are preserved."
                prefs.edit().putString("folder_sync_last_status", status).apply()
                status
            }
        }

    private data class Counts(val steps: Int, val usage: Int, val travel: Int, val playback: Int = 0)

    private suspend fun buildRecords(context: Context, prefs: android.content.SharedPreferences): Pair<List<JSONObject>, Counts> {
        val shareSteps = prefs.getBoolean("folder_share_steps", false)
        val shareUsage = prefs.getBoolean("folder_share_usage", false)
        val shareTravel = prefs.getBoolean("folder_share_travel", false)
        val records = mutableListOf<JSONObject>()
        val sources = linkedMapOf<String, Pair<String, String?>>()
        var stepCount = 0
        var usageCount = 0
        var travelCount = 0
        var playbackCount = 0
        if (prefs.getBoolean("folder_share_playback", false)) {
            val dao = PlaybackDatabase.get(context).playback()
            dao.prune(System.currentTimeMillis()-30L*86400000)
            val device = PlaybackHistory.device(context)
            var offset = 0
            while (true) {
                val page = dao.page(offset)
                if (page.isEmpty()) break
                for (row in page) {
                    val data = PlaybackWire.record(device,row.span())
                    records.add(PhoneFolderSnapshot.historyRecord("media_usage",
                        PhoneFolderSnapshot.identity("media_usage",row.id), data.getString("end"), device, null, data))
                    playbackCount += 1
                }
                offset += page.size
                require(records.size <= SYNC_RECORD_LIMIT)
            }
        }

        if (shareSteps) {
            val timezone = prefs.getString("timezone", "UTC") ?: "UTC"
            val healthSource = prefs.getString("source", null)
                ?: UUID.randomUUID().toString().also {
                    check(prefs.edit().putString("source", it).commit())
                }
            val stepSources = listOf(
                Triple(StepProfile.phoneSource(context), "Phone step sensor", QueueDatabase.phone(context).readings()),
                Triple(healthSource, "Health Connect", QueueDatabase.get(context).readings()),
            )
            for ((sourceId, sourceName, dao) in stepSources) {
                var offset = 0
                var sourceCount = 0
                while (true) {
                    val page = dao.page(1000, offset)
                    if (page.isEmpty()) break
                    for (reading in page) {
                        val data = JSONObject(reading.payload)
                        val id = data.getString("record_id")
                        records.add(
                            PhoneFolderSnapshot.historyRecord(
                                "measurements",
                                PhoneFolderSnapshot.identity("measurements", sourceId, id),
                                data.getString("start"),
                                sourceId,
                                sourceId,
                                data,
                            ),
                        )
                        stepCount += 1
                        sourceCount += 1
                    }
                    offset += page.size
                    require(records.size <= SYNC_RECORD_LIMIT) { "Phone shared history exceeds its record limit." }
                }
                if (sourceCount > 0) sources[sourceId] = sourceName to timezone
            }
        }

        val phoneSource = StepProfile.phoneSource(context)
        if (shareUsage) {
            val dao = ScreenTimeDatabase.get(context).usage()
            val generation = prefs.getString("screen_time_generation", null)
                ?: UUID.randomUUID().toString().also {
                    check(prefs.edit().putString("screen_time_generation", it).commit())
                }
            var offset = 0
            while (true) {
                val page = dao.timedPage(offset)
                if (page.isEmpty()) break
                for ((usage, spans) in page) {
                    val oldest =
                        LocalDate.now(ZoneId.of(usage.timezone)).minusDays(29).toString()
                    if (usage.day < oldest) continue
                    val data =
                        ScreenTimeWire.record(
                            phoneSource,
                            generation,
                            usage,
                            spans,
                        )
                    records.add(
                        PhoneFolderSnapshot.historyRecord(
                            "phone_usage",
                            PhoneFolderSnapshot.identity("phone_usage", phoneSource, data.getString("record_id")),
                            LocalDate.parse(data.getString("day"))
                                .atStartOfDay(ZoneId.of(data.getString("timezone")))
                                .toInstant()
                                .toString(),
                            phoneSource,
                            phoneSource,
                            data,
                        ),
                    )
                    usageCount += 1
                }
                offset += page.size
                require(records.size <= SYNC_RECORD_LIMIT) { "Phone shared history exceeds its record limit." }
            }
            if (usageCount > 0) sources.putIfAbsent(phoneSource, "Android phone" to null)
        }

        if (shareTravel) {
            val dao = LocationDatabase.get(context).locations()
            dao.prune(System.currentTimeMillis() - 90L * 86400000)
            var offset = 0
            while (true) {
                val page = dao.page(offset)
                if (page.isEmpty()) break
                for (point in page) {
                    val data = JSONObject(point.payload)
                    val id = data.getString("record_id")
                    records.add(
                        PhoneFolderSnapshot.historyRecord(
                            "locations",
                            PhoneFolderSnapshot.identity("locations", phoneSource, id),
                            data.getString("recorded_at"),
                            phoneSource,
                            phoneSource,
                            data,
                        ),
                    )
                    travelCount += 1
                }
                offset += page.size
                require(records.size <= SYNC_RECORD_LIMIT) { "Phone shared history exceeds its record limit." }
            }
            if (travelCount > 0) sources.putIfAbsent(phoneSource, "Android phone" to null)
        }

        if (sources.isNotEmpty()) {
            records.add(PhoneFolderSnapshot.definitionRecord())
            for ((sourceId, details) in sources) {
                records.add(PhoneFolderSnapshot.sourceRecord(sourceId, details.first, details.second))
            }
        }
        require(records.size <= SYNC_RECORD_LIMIT) { "Phone shared history exceeds its record limit." }
        return records to Counts(stepCount, usageCount, travelCount, playbackCount)
    }

    private fun publish(directory: DocumentFile, name: String, bytes: ByteArray, context: Context) {
        require(bytes.size <= SYNC_FILE_LIMIT)
        val children = directory.listFiles()
        require(children.size <= 1_000) { "The shared folder contains too many files." }
        val matching = children.filter { it.name == name }
        require(matching.size <= 1) { "The shared folder contains duplicate phone shard names." }
        val temporaryName = ".$name-${UUID.randomUUID()}.tmp"
        val temporary = directory.createFile("application/octet-stream", temporaryName)
            ?: throw IllegalStateException("Temporary shared-folder file could not be created.")
        try {
            context.contentResolver.openOutputStream(temporary.uri, "wt")!!.use {
                it.write(bytes)
                it.flush()
            }
            val existing = matching.firstOrNull()
            if (existing != null) {
                val backupName = ".$name-${UUID.randomUUID()}.bak"
                if (existing.renameTo(backupName)) {
                    val backup = directory.findFile(backupName)
                    if (!temporary.renameTo(name)) {
                        backup?.renameTo(name)
                        throw IllegalStateException("The shared-folder file could not be replaced.")
                    }
                    backup?.delete()
                } else {
                    context.contentResolver.openOutputStream(existing.uri, "wt")!!.use {
                        it.write(bytes)
                        it.flush()
                    }
                    temporary.delete()
                }
            } else if (!temporary.renameTo(name)) {
                val target = directory.createFile("application/octet-stream", name)
                    ?: throw IllegalStateException("Shared-folder file could not be created.")
                context.contentResolver.openOutputStream(target.uri, "wt")!!.use {
                    it.write(bytes)
                    it.flush()
                }
                temporary.delete()
            }
        } catch (error: Exception) {
            temporary.delete()
            throw error
        }
    }

    private fun discoverProfile(
        directory: DocumentFile,
        passphrase: String?,
        ownDeviceId: String,
        context: Context,
    ): String? {
        require(directory.isDirectory)
        val children = directory.listFiles()
        require(children.size <= 1_000) { "The shared folder contains too many files." }
        val deviceIds = mutableSetOf<String>()
        val profiles = mutableSetOf<String>()
        var shardCount = 0
        var totalBytes = 0L
        for (document in children) {
            val name = document.name ?: continue
            val match = DEVICE_SHARD.matchEntire(name) ?: continue
            val deviceId = match.groupValues[1]
            require(++shardCount <= 100) { "The shared folder has too many device shards." }
            require(deviceIds.add(deviceId)) { "The shared folder has duplicate device shard names." }
            require(document.isFile)
            val reportedSize = document.length()
            if (reportedSize >= 0) {
                totalBytes += reportedSize
                require(totalBytes <= 50L * 1024 * 1024) { "Shared device files exceed the read limit." }
            }
            val bytes = readBounded(document, context)
            if (reportedSize < 0) {
                totalBytes += bytes.size
                require(totalBytes <= 50L * 1024 * 1024) { "Shared device files exceed the read limit." }
            }
            val snapshot = JSONObject(SharedFolderBundle.decrypt(bytes, passphrase).toString(Charsets.UTF_8))
            require(snapshot.optString("format") == "personal-hub-sync-snapshot-v1")
            require(snapshot.getString("device_id") == deviceId)
            if (snapshot.isNull("profile_id").not()) {
                val profileId = snapshot.getString("profile_id")
                require(profileId.matches(Regex("[A-Za-z0-9][A-Za-z0-9._:-]{0,255}")))
                profiles.add(profileId)
            }
            if (deviceId == ownDeviceId && snapshot.optString("format") != "personal-hub-sync-snapshot-v1")
                throw IllegalArgumentException("Phone sync file is invalid.")
        }
        require(profiles.size <= 1) { "The selected folder contains multiple Personal Hub profiles." }
        return profiles.firstOrNull()
    }

    private fun readBounded(document: DocumentFile, context: Context): ByteArray {
        val input = requireNotNull(document.uri).let { uri ->
            // DocumentFile deliberately does not expose an unbounded convenience read.
            context.contentResolver.openInputStream(uri)
        } ?: throw IllegalStateException("A shared device file could not be opened.")
        return input.use { stream ->
            val output = ByteArrayOutputStream()
            val buffer = ByteArray(8192)
            while (true) {
                val count = stream.read(buffer)
                if (count < 0) break
                output.write(buffer, 0, count)
                require(output.size() <= SYNC_FILE_LIMIT) { "A shared device file exceeds its size limit." }
            }
            output.toByteArray()
        }
    }

    private fun load(context: Context): FolderSettings? {
        val value = CredentialStore(context, storageName = CONFIG_STORE).load() ?: return null
        return FolderSettings(
            Uri.parse(value.getString("tree_uri")),
            if (value.optBoolean("protected", true)) value.getString("passphrase") else null,
            value.getString("device_id"),
        )
    }
}
