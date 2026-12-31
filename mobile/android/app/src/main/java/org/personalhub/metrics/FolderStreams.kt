package org.personalhub.metrics

import com.fasterxml.jackson.core.Base64Variant
import com.fasterxml.jackson.core.JsonFactory
import com.fasterxml.jackson.core.JsonParser
import com.fasterxml.jackson.core.JsonToken
import com.fasterxml.jackson.core.StreamReadConstraints
import com.fasterxml.jackson.core.StreamReadFeature
import java.io.File
import java.io.FilterInputStream
import java.io.FilterOutputStream
import java.io.InputStream
import java.io.OutputStream
import java.security.SecureRandom
import java.util.Base64
import org.bouncycastle.crypto.engines.AESEngine
import org.bouncycastle.crypto.generators.SCrypt
import org.bouncycastle.crypto.modes.GCMBlockCipher
import org.bouncycastle.crypto.params.AEADParameters
import org.bouncycastle.crypto.params.KeyParameter
import org.json.JSONObject

internal class FolderProtectionMismatch : IllegalArgumentException()
internal class FolderProfileConflict : IllegalArgumentException()
internal class FolderByteCapacity : IllegalArgumentException()

/** Legacy wire format with bounded heap use. Staging files are private and short lived. */
internal object FolderStreams {
    private const val FORMAT = "personal-hub-sync-bundle-v1"
    private const val PLAIN_FORMAT = "personal-hub-sync-unencrypted-v1"
    private val urlBase64 = Base64Variant("hub-url", "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_",
        true, '=', Int.MAX_VALUE).withPaddingAllowed()
    private val factory = JsonFactory.builder()
        .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
        .streamReadConstraints(StreamReadConstraints.builder().maxNestingDepth(40)
            .maxStringLength(256 * 1024).maxNameLength(1024).build())
        .build()

    class LimitedOutput(private val target: OutputStream, private val limit: Long) : OutputStream() {
        var count = 0L
            private set
        override fun write(value: Int) { reserve(1); target.write(value) }
        override fun write(bytes: ByteArray, offset: Int, length: Int) {
            reserve(length); target.write(bytes, offset, length)
        }
        private fun reserve(length: Int) {
            if (length > limit - count) throw FolderByteCapacity()
            count += length
        }
        override fun flush() = target.flush()
        override fun close() = target.close()
    }

    class LimitedInput(input: InputStream, private val limit: Long) : FilterInputStream(input) {
        var count = 0L
            private set
        private fun charge(size: Int): Int {
            if (size > 0) { count += size; if (count > limit) throw FolderByteCapacity() }
            return size
        }
        override fun read(): Int = super.read().also { if (it >= 0) charge(1) }
        override fun read(bytes: ByteArray, offset: Int, length: Int): Int =
            charge(`in`.read(bytes, offset, minOf(length.toLong(), (limit - count + 1)).toInt()))
    }

    class Snapshot(file: File, device: String, profile: String?) : AutoCloseable {
        private val output = LimitedOutput(file.outputStream().buffered(), SYNC_PLAINTEXT_LIMIT.toLong())
        private val keys = HashSet<String>()
        private var finished = false
        init {
            require(device.matches(Regex("[a-f0-9]{32}")))
            val header = JSONObject().put("format", "personal-hub-sync-snapshot-v1")
                .put("profile_id", profile ?: JSONObject.NULL).put("device_id", device)
                .put("generated_at", java.time.Instant.now().toString()).toString().dropLast(1)
            output.write((header + ",\"records\":[").toByteArray(Charsets.UTF_8))
        }
        fun add(record: JSONObject) {
            check(!finished)
            checkPhoneHistoryCapacity(keys.size + 1)
            require(keys.add(record.getString("collection") + "\u0000" + record.getString("record_id")))
            if (keys.size > 1) output.write(','.code)
            output.write(record.toString().toByteArray(Charsets.UTF_8))
        }
        fun finish() {
            output.write("],\"tombstones\":[]}".toByteArray(Charsets.UTF_8))
            output.flush()
            finished = true
        }
        override fun close() = output.close()
    }

    fun seal(plain: File, bundle: File, passphrase: String?) {
        require(plain.length() <= SYNC_PLAINTEXT_LIMIT)
        LimitedOutput(bundle.outputStream().buffered(), SYNC_FILE_LIMIT.toLong()).use { out ->
            if (passphrase == null) {
                out.write("{\"format\":\"$PLAIN_FORMAT\",\"payload\":".toByteArray())
                // Legacy desktop envelopes are ASCII; escape Unicode without
                // replacing labels or buffering the whole snapshot as text.
                plain.reader(Charsets.UTF_8).buffered().use { reader ->
                    val chars = CharArray(8192)
                    while (true) {
                        val count = reader.read(chars)
                        if (count < 0) break
                        val escaped = buildString {
                            for (index in 0 until count) {
                                val char = chars[index]
                                if (char.code > 127) append("\\u").append(char.code.toString(16).padStart(4, '0'))
                                else append(char)
                            }
                        }
                        out.write(escaped.toByteArray(Charsets.US_ASCII))
                    }
                }
                out.write('}'.code)
            } else {
                val salt = ByteArray(16).also { SecureRandom().nextBytes(it) }
                val nonce = ByteArray(12).also { SecureRandom().nextBytes(it) }
                val header = JSONObject().put("format", FORMAT).put("kdf", "scrypt")
                    .put("cipher", "aes-256-gcm").put("salt", Base64.getUrlEncoder().encodeToString(salt))
                    .put("nonce", Base64.getUrlEncoder().encodeToString(nonce)).toString().dropLast(1)
                out.write((header + ",\"ciphertext\":\"").toByteArray())
                val nonClosing = object : FilterOutputStream(out) {
                    override fun write(bytes: ByteArray, offset: Int, length: Int) = out.write(bytes, offset, length)
                    override fun close() = flush()
                }
                Base64.getUrlEncoder().wrap(nonClosing).use { encoded ->
                    plain.inputStream().use { transform(it, encoded, passphrase, salt, nonce, true) }
                }
                out.write("\"}".toByteArray())
            }
        }
    }

    /** Authenticate every protected byte before reading any profile metadata. */
    fun profile(input: InputStream, passphrase: String?, device: String, staging: File): String? {
        val fields = HashSet<String>()
        var format: String? = null; var profile: String? = null; var payload = false
        var salt: ByteArray? = null; var nonce: ByteArray? = null
        var kdf: String? = null; var algorithm: String? = null; var ciphertext = false
        val encrypted = File.createTempFile("cipher-", ".stage", staging)
        val plain = File.createTempFile("plain-", ".stage", staging)
        try {
            factory.createParser(input).use { parser ->
                require(parser.nextToken() == JsonToken.START_OBJECT)
                while (parser.nextToken() != JsonToken.END_OBJECT) {
                    require(parser.currentToken() == JsonToken.FIELD_NAME)
                    val key = parser.currentName(); require(fields.add(key))
                    require(parser.nextToken() != null)
                    when (key) {
                        "format" -> format = text(parser)
                        "kdf" -> kdf = text(parser)
                        "cipher" -> algorithm = text(parser)
                        "salt" -> salt = Base64.getUrlDecoder().decode(text(parser))
                        "nonce" -> nonce = Base64.getUrlDecoder().decode(text(parser))
                        "payload" -> {
                            if (passphrase != null) throw FolderProtectionMismatch()
                            require(parser.currentToken() == JsonToken.START_OBJECT)
                            // Count normalized UTF-8 payload bytes, independently
                            // of envelope ASCII escaping and insignificant spaces.
                            LimitedOutput(plain.outputStream().buffered(), SYNC_PLAINTEXT_LIMIT.toLong()).use { out ->
                                factory.createGenerator(out).use { it.copyCurrentStructure(parser) }
                            }
                            payload = true
                        }
                        "ciphertext" -> {
                            if (passphrase == null) throw FolderProtectionMismatch()
                            require(parser.currentToken() == JsonToken.VALUE_STRING)
                            LimitedOutput(encrypted.outputStream().buffered(), SYNC_PLAINTEXT_LIMIT.toLong() + 16).use {
                                parser.readBinaryValue(urlBase64, it)
                            }
                            ciphertext = true
                        }
                        else -> throw IllegalArgumentException("Invalid shared-folder envelope")
                    }
                }
                require(parser.nextToken() == null)
            }
            if (passphrase == null) {
                if (format != PLAIN_FORMAT) throw FolderProtectionMismatch()
                require(payload && fields == setOf("format", "payload"))
            } else {
            if (format != FORMAT) throw FolderProtectionMismatch()
            require(fields == setOf("format", "kdf", "cipher", "salt", "nonce", "ciphertext"))
            require(kdf == "scrypt" && algorithm == "aes-256-gcm" && ciphertext)
            val actualSalt = requireNotNull(salt); val actualNonce = requireNotNull(nonce)
            require(actualSalt.size == 16 && actualNonce.size == 12)
            try {
                LimitedOutput(plain.outputStream().buffered(), SYNC_PLAINTEXT_LIMIT.toLong()).use { out ->
                    encrypted.inputStream().use { transform(it, out, passphrase, actualSalt, actualNonce, false) }
                }
            } catch (_: org.bouncycastle.crypto.InvalidCipherTextException) { throw FolderProtectionMismatch() }
            }
            factory.createParser(plain).use { parser ->
                require(parser.nextToken() == JsonToken.START_OBJECT)
                profile = header(parser, device)
                require(parser.nextToken() == null)
            }
            return profile
        } finally { encrypted.delete(); plain.delete() }
    }

    private fun text(parser: JsonParser): String {
        require(parser.currentToken() == JsonToken.VALUE_STRING)
        return parser.text.also { require(it.length <= 1024) }
    }

    private fun header(parser: JsonParser, device: String): String? {
        require(parser.currentToken() == JsonToken.START_OBJECT)
        var format: String? = null; var actualDevice: String? = null; var profile: String? = null
        while (parser.nextToken() != JsonToken.END_OBJECT) {
            require(parser.currentToken() == JsonToken.FIELD_NAME)
            val name = parser.currentName()
            require(parser.nextToken() != null)
            when (name) {
                "format" -> format = text(parser)
                "device_id" -> actualDevice = text(parser)
                "profile_id" -> if (parser.currentToken() != JsonToken.VALUE_NULL) profile = text(parser)
                else -> parser.skipChildren()
            }
        }
        require(format == "personal-hub-sync-snapshot-v1" && actualDevice == device)
        profile?.let { require(it.matches(Regex("[A-Za-z0-9][A-Za-z0-9._:-]{0,255}"))) }
        return profile
    }

    private fun transform(input: InputStream, output: OutputStream, passphrase: String,
                          salt: ByteArray, nonce: ByteArray, encrypt: Boolean) {
        require(passphrase.codePointCount(0, passphrase.length) in 12..1024)
        val key = SCrypt.generate(passphrase.toByteArray(Charsets.UTF_8), salt, 16384, 8, 1, 32)
        try {
            // The established AES-GCM implementation can stream without the Android
            // JCE provider buffering an entire large ciphertext. Decrypted staging
            // is never consumed until doFinal has verified its authentication tag.
            val cipher = GCMBlockCipher.newInstance(AESEngine.newInstance())
            cipher.init(encrypt, AEADParameters(KeyParameter(key), 128, nonce, FORMAT.toByteArray(Charsets.US_ASCII)))
            // Decryption keeps a tag/block between updates, so the next output
            // can be larger than getOutputSize() reported before the first read.
            val buffer = ByteArray(8192); val transformed = ByteArray(buffer.size + 32)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                val written = cipher.processBytes(buffer, 0, count, transformed, 0)
                output.write(transformed, 0, written)
            }
            output.write(transformed, 0, cipher.doFinal(transformed, 0))
        } finally { key.fill(0) }
    }
}
