package org.personalhub.metrics

import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction
import java.security.MessageDigest
import java.security.SecureRandom
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.util.Base64
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import org.bouncycastle.crypto.generators.SCrypt
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener

/** Version isolation and exact bounded wire validation, shared with Python fixtures. */
internal object SyncV2Wire {
    const val BATCH_BYTES = 1024 * 1024
    const val FILE_BYTES = 2 * 1024 * 1024
    const val COMMIT_BYTES = 64 * 1024
    const val COMMIT_FILE_BYTES = 128 * 1024
    const val MAX_SEQUENCE = 9_007_199_254_740_991L
    const val ENCRYPTED = "personal-hub-sync-object-bundle-v2"
    const val PLAIN = "personal-hub-sync-object-unencrypted-v2"
    // Registrations are immutable and released readers reject unknown names. Later
    // collections are found through their own streams, never advertised here.
    val registered = setOf("metric_definitions", "metric_sources", "measurements", "locations", "phone_usage", "media_usage")
    val supported = registered + "usage_events"
    val collections = supported + setOf("settings", "task_lists", "tasks", "calendar_imports", "calendar_events", "feed_subscriptions", "watches", "activity", "reflections", "app_usage", "site_usage", "places", "visits")
    private val opaque = Regex("[a-f0-9]{32}")
    private val profile = Regex("[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
    private val record = Regex("[A-Za-z0-9][A-Za-z0-9._:-]{0,255}")
    val identityKeys = setOf("profile_id", "device_id", "incarnation_id", "collection")

    fun id(value: String): String = value.also { require(opaque.matches(it)) }
    fun hash(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
    fun randomId() = UUID.randomUUID().toString().replace("-", "")
    fun keys(value: JSONObject, allowed: Set<String>, required: Set<String> = allowed) {
        val actual = value.keys().asSequence().toSet()
        require(actual.containsAll(required) && allowed.containsAll(actual))
    }
    fun integer(value: Any?, minimum: Long = 0, maximum: Long = MAX_SEQUENCE): Long {
        require(value is Int || value is Long)
        return (value as Number).toLong().also { require(it in minimum..maximum) }
    }
    fun instant(value: String): Instant = try { OffsetDateTime.parse(value).toInstant() }
        catch (error: java.time.DateTimeException) { throw IllegalArgumentException("Invalid sync timestamp", error) }
    fun identity(value: JSONObject): JSONObject {
        require(profile.matches(value.getString("profile_id")))
        id(value.getString("device_id")); id(value.getString("incarnation_id"))
        require(value.getString("collection") in collections)
        return JSONObject().also { result -> identityKeys.forEach { result.put(it, value.get(it)) } }
    }
    fun stream(value: JSONObject) = identityKeys.sorted().joinToString("/") { value.getString(it) }
    fun canonical(value: Any?): String = when(value) {
        null, JSONObject.NULL -> "null"
        is JSONObject -> value.keys().asSequence().toList().sortedWith { a, b ->
            val left = a.codePoints().toArray(); val right = b.codePoints().toArray()
            var compared = 0
            for (i in 0 until minOf(left.size, right.size)) { compared = left[i].compareTo(right[i]); if (compared != 0) break }
            if (compared == 0) left.size.compareTo(right.size) else compared
        }.joinToString(",", "{", "}") { quote(it) + ":" + canonical(value.get(it)) }
        is JSONArray -> (0 until value.length()).joinToString(",", "[", "]") { canonical(value.get(it)) }
        is String -> quote(value)
        is Boolean -> value.toString()
        is Number -> value.toString().also { require(value.toDouble().isFinite()) }
        else -> error("Invalid JSON value")
    }
    private fun quote(value: String): String = buildString {
        append('"')
        value.forEach { character -> append(when(character) {
            '"' -> "\\\""; '\\' -> "\\\\"; '\b' -> "\\b"; '\u000c' -> "\\f"
            '\n' -> "\\n"; '\r' -> "\\r"; '\t' -> "\\t"
            else -> if (character.code < 32) "\\u%04x".format(character.code) else character.toString()
        }) }
        append('"')
    }
    fun bytes(value: JSONObject) = canonical(value).toByteArray(Charsets.UTF_8)
    fun parse(bytes: ByteArray, limit: Int = FILE_BYTES): JSONObject {
        require(bytes.isNotEmpty() && bytes.size <= limit)
        val text = Charsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
            .onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(bytes)).toString()
        StrictJson(text).validate()
        return JSONObject(text)
    }
    fun encode(payload: ByteArray, passphrase: String?, plainLimit: Int = BATCH_BYTES,
               fileLimit: Int = FILE_BYTES): ByteArray {
        val parsed = parse(payload, plainLimit)
        if (passphrase == null) return bytes(JSONObject().put("format", PLAIN).put("payload", parsed)).also { require(it.size <= fileLimit) }
        require(passphrase.codePointCount(0, passphrase.length) in 12..1024)
        val salt = ByteArray(16).also { SecureRandom().nextBytes(it) }
        val nonce = ByteArray(12).also { SecureRandom().nextBytes(it) }
        val key = SCrypt.generate(passphrase.toByteArray(Charsets.UTF_8), salt, 16384, 8, 1, 32)
        try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
            cipher.updateAAD(ENCRYPTED.toByteArray(Charsets.US_ASCII))
            val encoder = Base64.getUrlEncoder()
            return bytes(JSONObject().put("format", ENCRYPTED).put("kdf", "scrypt").put("cipher", "aes-256-gcm")
                .put("salt", encoder.encodeToString(salt)).put("nonce", encoder.encodeToString(nonce))
                .put("ciphertext", encoder.encodeToString(cipher.doFinal(payload)))).also { require(it.size <= fileLimit) }
        } finally { key.fill(0) }
    }
    fun decode(bundle: ByteArray, passphrase: String?, plainLimit: Int = BATCH_BYTES,
               fileLimit: Int = FILE_BYTES): ByteArray {
        val envelope = parse(bundle, fileLimit)
        if (passphrase == null) {
            keys(envelope, setOf("format", "payload")); require(envelope.getString("format") == PLAIN)
            return bytes(envelope.getJSONObject("payload")).also { require(it.size <= plainLimit) }
        }
        require(passphrase.codePointCount(0, passphrase.length) in 12..1024)
        keys(envelope, setOf("format", "kdf", "cipher", "salt", "nonce", "ciphertext"))
        require(envelope.getString("format") == ENCRYPTED && envelope.getString("kdf") == "scrypt" && envelope.getString("cipher") == "aes-256-gcm")
        val decoder = Base64.getUrlDecoder()
        val salt = decoder.decode(envelope.getString("salt")); val nonce = decoder.decode(envelope.getString("nonce"))
        require(salt.size == 16 && nonce.size == 12)
        val key = SCrypt.generate(passphrase.toByteArray(Charsets.UTF_8), salt, 16384, 8, 1, 32)
        try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
            cipher.updateAAD(ENCRYPTED.toByteArray(Charsets.US_ASCII))
            return cipher.doFinal(decoder.decode(envelope.getString("ciphertext"))).also { parse(it, plainLimit) }
        } finally { key.fill(0) }
    }
    fun operation(value: JSONObject): JSONObject {
        keys(value, identityKeys + setOf("sequence", "kind", "record_id", "updated_at", "payload", "source_revision", "parents", "family_id"),
            identityKeys + setOf("sequence", "kind", "record_id", "updated_at"))
        identity(value); integer(value.get("sequence"), 1)
        require(record.matches(value.getString("record_id"))); instant(value.getString("updated_at"))
        val kind = value.getString("kind"); require(kind in setOf("upsert", "delete", "restore"))
        if (kind == "delete") require(value.isNull("payload") && value.isNull("source_revision"))
        else { require(value.get("payload") is JSONObject); payloadBudget(value.getJSONObject("payload")) }
        if (!value.isNull("source_revision")) integer(value.get("source_revision"), 1)
        if (!value.isNull("family_id")) id(value.getString("family_id"))
        if (value.has("parents")) require(value.get("parents") is JSONArray)
        val parents = value.optJSONArray("parents") ?: JSONArray()
        require(parents.length() <= 32)
        val seen = mutableSetOf<String>()
        for (i in 0 until parents.length()) {
            val parent = parents.getJSONObject(i)
            keys(parent, setOf("device_id", "incarnation_id", "sequence"))
            id(parent.getString("device_id")); id(parent.getString("incarnation_id")); integer(parent.get("sequence"), 1)
            require(seen.add(canonical(parent)))
            if (parent.getString("device_id") == value.getString("device_id") && parent.getString("incarnation_id") == value.getString("incarnation_id"))
                require(parent.getLong("sequence") < value.getLong("sequence"))
        }
        value.put("parents", parents)
        for (optional in setOf("payload", "source_revision", "family_id")) if (!value.has(optional)) value.put(optional, JSONObject.NULL)
        require(bytes(value).size <= 256 * 1024)
        return value
    }
    private fun payloadBudget(value: Any?, depth: Int = 0) {
        require(depth <= 8)
        when(value) {
            is JSONObject -> { require(value.length() <= 1000); value.keys().forEach { require(it.length <= 256); payloadBudget(value.get(it), depth + 1) } }
            is JSONArray -> { require(value.length() <= 10_000); for (i in 0 until value.length()) payloadBudget(value.get(i), depth + 1) }
            is String -> require(value.codePointCount(0, value.length) <= 20_000)
            is Number -> require(value.toDouble().isFinite())
        }
    }
    fun nextId(cursor: JSONObject): String = hash(bytes(identity(cursor)) + "/next/".toByteArray() +
        (if (cursor.isNull("commit_id")) "first" else cursor.getString("commit_id")).toByteArray()).take(32)
    fun registrationId(value: JSONObject) = hash(listOf("profile_id", "device_id", "incarnation_id")
        .joinToString("/") { value.getString(it) }.toByteArray(Charsets.UTF_8)).take(32)
}

/** JSONTokener is deliberately preceded by a strict grammar/duplicate-key pass. */
private class StrictJson(private val text: String) {
    private var index = 0
    private fun space() { while (index < text.length && text[index] in " \t\r\n") index++ }
    private fun expect(char: Char) { space(); require(index < text.length && text[index++] == char) }
    private fun string(): String {
        space(); val start = index; expect('"')
        while (index < text.length) {
            val char = text[index++]
            require(char.code >= 32)
            if (char == '"') return JSONTokener(text.substring(start, index)).nextValue() as String
            if (char == '\\') {
                require(index < text.length); val escaped = text[index++]
                require(escaped in "\"\\/bfnrtu")
                if (escaped == 'u') { require(index + 4 <= text.length && text.substring(index, index + 4).all { it in "0123456789abcdefABCDEF" }); index += 4 }
            }
        }
        error("Incomplete JSON string")
    }
    private fun value(depth: Int) {
        require(depth <= 32); space(); require(index < text.length)
        when(text[index]) {
            '{' -> {
                index++; space(); if (index < text.length && text[index] == '}') { index++; return }
                val names = mutableSetOf<String>()
                while (true) { require(names.add(string())); expect(':'); value(depth + 1); space()
                    require(index < text.length); val end = text[index++]; if (end == '}') break; require(end == ',') }
            }
            '[' -> {
                index++; space(); if (index < text.length && text[index] == ']') { index++; return }
                while (true) { value(depth + 1); space(); require(index < text.length); val end = text[index++]; if (end == ']') break; require(end == ',') }
            }
            '"' -> string()
            else -> {
                val start = index
                while (index < text.length && text[index] !in " \t\r\n,]}") index++
                val token = text.substring(start, index)
                require(token in setOf("true", "false", "null") || Regex("-?(0|[1-9][0-9]*)(\\.[0-9]+)?([eE][+-]?[0-9]+)?").matches(token))
            }
        }
    }
    fun validate() { value(0); space(); require(index == text.length) }
}
