package org.personalhub.metrics

import android.content.Context
import android.net.Uri
import androidx.documentfile.provider.DocumentFile
import java.io.File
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
internal const val SYNC_FILE_LIMIT = 96 * 1024 * 1024
internal const val SYNC_PLAINTEXT_LIMIT = 64 * 1024 * 1024
private const val SYNC_PROFILE_READ_LIMIT = 256L * 1024 * 1024
internal const val SYNC_RECORD_LIMIT = 50_000
internal class PhoneHistoryCapacity : IllegalStateException()

internal fun checkPhoneHistoryCapacity(count: Int) {
    if (count > SYNC_RECORD_LIMIT) throw PhoneHistoryCapacity()
}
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
        iconRgba: String? = null,
        appLabel: String? = null,
    ): JSONObject {
        val payload = JSONObject()
            .put("origin", origin)
            .put("source_id", sourceId ?: JSONObject.NULL)
            .put("data", data)
            .put("restored_at", JSONObject.NULL)
        if (iconRgba != null) {
            require(collection == "phone_usage")
            require(iconRgba.length == 5464 && java.util.Base64.getDecoder().decode(iconRgba).size == 4096)
            payload.put("icon_rgba", iconRgba)
        }
        if (appLabel != null) {
            require(collection == "phone_usage" && appLabel.isNotBlank() && appLabel.length <= 160)
            payload.put("app_label", appLabel)
        }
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

internal data class FolderSettings(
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
        val preferences = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        val keepIncremental = old != null && preferences.getBoolean("folder_sync_v2", false) && old.optString("tree_uri") == uri.toString()
        if (keepIncremental) {
            val previous = requireNotNull(old)
            require(previous.optBoolean("protected", true) == (passphrase != null) && (passphrase == null || previous.optString("passphrase") == passphrase)) {
                "Incremental protection changes require a new profile. Preserve the old folder and disconnect before configuring a new one."
            }
        }
        val deviceId = old?.optString("device_id")?.takeIf { it.matches(Regex("[a-f0-9]{32}")) }
            ?: UUID.randomUUID().toString().replace("-", "")
        val directory = root.findFile(SYNC_DIRECTORY)
        if (directory != null) discoverProfile(directory, passphrase, context)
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
        SyncV2Sources.disable(context)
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
            .putBoolean("folder_sync_v2", keepIncremental)
            .putBoolean("folder_upload_daily", keepIncremental && preferences.getBoolean("folder_upload_daily", false))
            .putString("folder_sync_generation", UUID.randomUUID().toString())
            .remove("folder_sync_v2_profile")
            .remove("folder_sync_v2_context")
            .remove("folder_sync_rejoin_candidate")
            .putBoolean("folder_sync_rejoin_pending", false)
            .putBoolean("folder_sync_automatic", false)
            .putBoolean("folder_share_steps", false)
            .putBoolean("folder_share_usage", false)
            .putBoolean("folder_share_travel", false)
            .putBoolean("folder_share_playback", false)
            .putBoolean("folder_receive_steps", false)
            .putBoolean("folder_receive_usage", false)
            .putBoolean("folder_receive_travel", false)
            .putBoolean("folder_receive_playback", false)
            .remove("folder_sync_last_status")
            .remove("last_auto_attempt")
            .apply()
    }

    fun forget(context: Context) {
        SyncV2Sources.disable(context)
        val config = CredentialStore(context, storageName = CONFIG_STORE).load()
        if (config != null) {
            val uri = Uri.parse(config.getString("tree_uri"))
            val deviceId = config.getString("device_id")
            val root = requireNotNull(DocumentFile.fromTreeUri(context, uri))
            val directory = root?.findFile(SYNC_DIRECTORY)
            val incremental = context.getSharedPreferences("metrics", Context.MODE_PRIVATE).getBoolean("folder_sync_v2", false)
            val shard = if (incremental) null else directory?.findFile("device-$deviceId.sync")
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
            .putBoolean("folder_sync_v2", false)
            .putBoolean("folder_upload_daily", false)
            .putString("folder_sync_generation", UUID.randomUUID().toString())
            .remove("folder_sync_v2_profile")
            .remove("folder_sync_v2_context")
            .putBoolean("folder_sync_automatic", false)
            .putBoolean("folder_share_steps", false)
            .putBoolean("folder_share_usage", false)
            .putBoolean("folder_share_travel", false)
            .putBoolean("folder_share_playback", false)
            .putBoolean("folder_receive_steps", false)
            .putBoolean("folder_receive_usage", false)
            .putBoolean("folder_receive_travel", false)
            .putBoolean("folder_receive_playback", false)
            .remove("folder_sync_last_success")
            .remove("location_folder_last_success")
            .remove("location_folder_last_count")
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
                if (prefs.getBoolean("folder_sync_v2", false))
                    return@withLock if (prefs.getBoolean("folder_upload_daily", false))
                        PhoneDailyUpload.run(context, config.treeUri, config.passphrase, config.deviceId, automatic)
                    else PhoneIncrementalSync.run(context, config.treeUri, config.passphrase, config.deviceId, automatic)
                // Refuse an impossible legacy upload before touching peer archives.
                if (prefs.getBoolean("folder_share_travel", false)) LocationHistory.guard.withLock {
                    val dao = LocationDatabase.get(context).locations()
                    dao.prune(System.currentTimeMillis() - TravelStorage.RETENTION_MILLIS)
                    checkPhoneHistoryCapacity(dao.count())
                }
                val root = requireNotNull(DocumentFile.fromTreeUri(context, config.treeUri))
                require(root.isDirectory && root.canWrite()) { "Shared folder is unavailable." }
                val directory = root.findFile(SYNC_DIRECTORY)
                    ?: root.createDirectory(SYNC_DIRECTORY)
                    ?: throw IllegalStateException("Shared sync folder could not be created.")
                require(directory.isDirectory && directory.canWrite())
                val staging = File(context.cacheDir, "legacy-folder-staging")
                staging.mkdirs()
                // Clean stale private files without touching another active attempt.
                staging.listFiles()?.filter { it.isFile && it.lastModified() < System.currentTimeMillis() - 86_400_000L }?.forEach { it.delete() }
                val profileId = discoverProfile(directory, config.passphrase, context)
                val playbackGeneration = PlaybackHistory.generation(context)
                val travelGeneration = LocationHistory.generation(context)
                val plain = File.createTempFile("snapshot-", ".stage", staging)
                val bundle = File.createTempFile("bundle-", ".stage", staging)
                try {
                    val counts = FolderStreams.Snapshot(plain, config.deviceId, profileId).use { snapshot ->
                        buildRecords(context, prefs, snapshot::add).also { snapshot.finish() }
                    }
                    FolderStreams.seal(plain, bundle, config.passphrase)
                    if (counts.playback > 0 && (!prefs.getBoolean("folder_share_playback",false) || playbackGeneration != PlaybackHistory.generation(context)))
                        return "Playback sharing or recording changed before publication. Retry the upload; phone originals are preserved."
                    if (counts.travel > 0 && (!prefs.getBoolean("folder_share_travel", false) || travelGeneration != LocationHistory.generation(context)))
                        return "Travel sharing or history changed before publication. Retry the upload; no travel snapshot was published."
                    if (automatic && !prefs.getBoolean("folder_sync_automatic", false))
                        return "Automatic folder upload was paused before publishing. Phone history is unchanged."
                    publish(directory, "device-${config.deviceId}.sync", bundle, context)
                    val status = "Uploaded ${counts.steps} step, ${counts.usage} app-usage, ${counts.travel} travel and ${counts.playback} playback records to the shared folder. Phone originals are preserved."
                    val edit = prefs.edit()
                        .putLong("folder_sync_last_success", System.currentTimeMillis())
                        .putString("folder_sync_last_status", status)
                    if (counts.travel > 0) edit.putLong("location_folder_last_success", System.currentTimeMillis())
                        .putInt("location_folder_last_count", counts.travel)
                    edit.apply()
                    status
                } finally { plain.delete(); bundle.delete() }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: PhoneHistoryCapacity) {
                val status = "Shared-folder upload exceeds the 50,000-record limit across all categories. Phone history is preserved. Export travel history before deleting phone copies, or turn off travel sharing to upload other categories."
                prefs.edit().putString("folder_sync_last_status", status).apply()
                status
            } catch (_: FolderProtectionMismatch) {
                val status = "Shared-folder protection does not match, or an encrypted file is incomplete or damaged. Check the Windows folder passphrase and let FolderSync finish, then retry. Phone originals are preserved."
                prefs.edit().putString("folder_sync_last_status", status).apply()
                status
            } catch (_: FolderProfileConflict) {
                val status = "This folder contains multiple Personal Hub profiles. Choose the exact shared folder used by the intended PC. Phone originals are preserved."
                prefs.edit().putString("folder_sync_last_status", status).apply()
                status
            } catch (_: FolderByteCapacity) {
                val status = "Shared-folder history exceeds a file or discovery size limit. Phone originals and the previous published snapshot are preserved. Use incremental sync after upgrading all participating devices."
                prefs.edit().putString("folder_sync_last_status", status).apply()
                status
            } catch (_: SecurityException) {
                val status = "Android no longer allows access to the selected shared folder. Grant folder access again in Settings and check its provider. Phone originals are preserved."
                prefs.edit().putString("folder_sync_last_status", status).apply()
                status
            } catch (_: Exception) {
                val status = "Shared-folder upload failed. Check the selected folder, provider access, passphrase, and free space; phone originals are preserved."
                prefs.edit().putString("folder_sync_last_status", status).apply()
                status
            }
        }

    internal suspend fun recover(context: Context, action: String): String = guard.withLock {
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        try {
            val config = requireNotNull(load(context))
            PhoneSyncRejoin.run(context, config, action).also { prefs.edit().putString("folder_sync_last_status", it).apply() }
        } catch (cancelled: CancellationException) { throw cancelled }
          catch (_: SyncV2SliceComplete) { "Private recovery progress saved. Resume copying or activation; originals remain intact." }
          catch (invalid: IllegalArgumentException) {
              // Domain preconditions are fixed local messages; never show provider
              // exception text, file names or decrypted content in status.
              "Recovery needs a complete checkpoint for the currently approved receive categories and matching folder. Original history and old private queues are retained."
          }
    }

    private data class Counts(val steps: Int, val usage: Int, val travel: Int, val playback: Int = 0)

    private suspend fun buildRecords(context: Context, prefs: android.content.SharedPreferences, append: (JSONObject) -> Unit): Counts {
        val shareSteps = prefs.getBoolean("folder_share_steps", false)
        val shareUsage = prefs.getBoolean("folder_share_usage", false)
        val shareTravel = prefs.getBoolean("folder_share_travel", false)
        if (shareTravel) LocationHistory.guard.withLock {
            val dao = LocationDatabase.get(context).locations()
            dao.prune(System.currentTimeMillis() - TravelStorage.RETENTION_MILLIS)
            checkPhoneHistoryCapacity(dao.count())
        }
        var recordCount = 0
        fun add(record: JSONObject) {
            checkPhoneHistoryCapacity(recordCount + 1)
            append(record)
            recordCount += 1
        }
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
                    add(PhoneFolderSnapshot.historyRecord("media_usage",
                        PhoneFolderSnapshot.identity("media_usage",row.id), data.getString("end"), device, null, data))
                    playbackCount += 1
                }
                offset += page.size
                checkPhoneHistoryCapacity(recordCount)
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
                        add(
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
                    checkPhoneHistoryCapacity(recordCount)
                }
                if (sourceCount > 0) sources[sourceId] = sourceName to timezone
            }
        }

        val phoneSource = StepProfile.phoneSource(context)
        if (shareUsage) {
            val dao = ScreenTimeDatabase.get(context).usage()
            val decorated = mutableSetOf<String>()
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
                    // Decoration gets its own change clock; daily usage revisions stay intact.
                    val decorate = decorated.size < 128 && decorated.add(usage.app)
                    val label = if (decorate) PhoneAppIcons.label(context, usage.app) else null
                    val icon = if (decorate)
                        PhoneAppIcons.capture(context, usage.app) else null
                    add(
                        PhoneFolderSnapshot.historyRecord(
                            "phone_usage",
                            PhoneFolderSnapshot.identity("phone_usage", phoneSource, data.getString("record_id")),
                            if (icon != null || label != null) Instant.now().toString() else LocalDate.parse(data.getString("day"))
                                .atStartOfDay(ZoneId.of(data.getString("timezone")))
                                .toInstant()
                                .toString(),
                            phoneSource,
                            phoneSource,
                            data,
                            icon,
                            label,
                        ),
                    )
                    usageCount += 1
                }
                offset += page.size
                checkPhoneHistoryCapacity(recordCount)
            }
            val events = UsageEventDatabase.get(context).events()
            offset = 0
            while (true) {
                val page = events.page(offset)
                if (page.isEmpty()) break
                for (row in page) {
                    add(UsageEventWire.record(JSONObject(row.payload)))
                    usageCount += 1
                }
                offset += page.size
                checkPhoneHistoryCapacity(recordCount)
            }
            if (usageCount > 0) sources.putIfAbsent(phoneSource, "Android phone" to null)
        }

        if (shareTravel) LocationHistory.guard.withLock {
            val dao = LocationDatabase.get(context).locations()
            dao.prune(System.currentTimeMillis() - TravelStorage.RETENTION_MILLIS)
            var offset = 0
            while (true) {
                val page = dao.page(offset)
                if (page.isEmpty()) break
                for (point in page) {
                    val data = JSONObject(point.payload)
                    val id = data.getString("record_id")
                    add(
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
                checkPhoneHistoryCapacity(recordCount)
            }
            if (travelCount > 0) sources.putIfAbsent(phoneSource, "Android phone" to null)
        }

        if (sources.isNotEmpty()) {
            add(PhoneFolderSnapshot.definitionRecord())
            for ((sourceId, details) in sources) {
                add(PhoneFolderSnapshot.sourceRecord(sourceId, details.first, details.second))
            }
        }
        checkPhoneHistoryCapacity(recordCount)
        return Counts(stepCount, usageCount, travelCount, playbackCount)
    }

    private fun publish(directory: DocumentFile, name: String, bytes: File, context: Context) {
        require(bytes.length() <= SYNC_FILE_LIMIT)
        val children = directory.listFiles()
        require(children.size <= 1_000) { "The shared folder contains too many files." }
        val matching = children.filter { it.name == name }
        require(matching.size <= 1) { "The shared folder contains duplicate phone shard names." }
        val temporaryName = ".$name-${UUID.randomUUID()}.tmp"
        val temporary = directory.createFile("application/octet-stream", temporaryName)
            ?: throw IllegalStateException("Temporary shared-folder file could not be created.")
        try {
            context.contentResolver.openOutputStream(temporary.uri, "wt")!!.use {
                bytes.inputStream().use { input -> input.copyTo(it) }
                it.flush()
            }
            verifyPublished(temporary, bytes, context)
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
                        bytes.inputStream().use { input -> input.copyTo(it) }
                        it.flush()
                    }
                    temporary.delete()
                }
            } else if (!temporary.renameTo(name)) {
                val target = directory.createFile("application/octet-stream", name)
                    ?: throw IllegalStateException("Shared-folder file could not be created.")
                context.contentResolver.openOutputStream(target.uri, "wt")!!.use {
                    bytes.inputStream().use { input -> input.copyTo(it) }
                    it.flush()
                }
                temporary.delete()
            }
            verifyPublished(requireNotNull(directory.findFile(name)), bytes, context)
        } catch (error: Exception) {
            temporary.delete()
            throw error
        }
    }

    private fun verifyPublished(document: DocumentFile, expected: File, context: Context) {
        fun digest(input: java.io.InputStream): ByteArray = input.use {
            val hash = MessageDigest.getInstance("SHA-256")
            val buffer = ByteArray(8192)
            var total = 0L
            while (true) {
                val count = it.read(buffer)
                if (count < 0) break
                total += count
                require(total <= expected.length()) { "Incomplete shared-folder write" }
                hash.update(buffer, 0, count)
            }
            require(total == expected.length()) { "Incomplete shared-folder write" }
            hash.digest()
        }
        require(MessageDigest.isEqual(digest(expected.inputStream()),
            digest(requireNotNull(context.contentResolver.openInputStream(document.uri)))))
    }

    internal fun discoverProfile(
        directory: DocumentFile,
        passphrase: String?,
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
            if (reportedSize > 0) {
                if (reportedSize > SYNC_FILE_LIMIT || totalBytes + reportedSize > SYNC_PROFILE_READ_LIMIT)
                    throw FolderByteCapacity()
            }
            val staging = File(context.cacheDir, "legacy-folder-staging").also { it.mkdirs() }
            FolderStreams.LimitedInput(requireNotNull(context.contentResolver.openInputStream(document.uri)),
                minOf(SYNC_FILE_LIMIT.toLong(), SYNC_PROFILE_READ_LIMIT - totalBytes)).use { input ->
                FolderStreams.profile(input, passphrase, deviceId, staging)?.let { profiles.add(it) }
                // Providers can report zero/stale sizes. Charge actual reads.
                totalBytes += input.count
            }
        }
        if (profiles.size > 1) throw FolderProfileConflict()
        return profiles.firstOrNull()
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
