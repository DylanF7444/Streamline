package org.personalhub.metrics

import java.net.URI
import java.security.SecureRandom
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import org.json.JSONObject

object CloudProtocol {
    private val mailbox = Regex("[a-f0-9]{32}")
    private val identity = Regex("[a-f0-9]{64}")
    private val token = Regex("[A-Za-z0-9_-]{43,128}")

    fun origin(value: String): String {
        val uri = URI(value)
        val host = uri.host ?: error("Use a public HTTPS relay hostname.")
        require(value.length <= 253 && uri.scheme == "https" && uri.port in listOf(-1, 443))
        require(uri.userInfo == null && uri.rawQuery == null && uri.rawFragment == null)
        require(uri.path.isNullOrEmpty() || uri.path == "/")
        require(Regex("[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?").matches(host))
        require(host.contains('.') && !host.split('.').all { part -> part.all { it.isDigit() } })
        require(!listOf(".local", ".localhost", ".internal").any { host.lowercase().endsWith(it) })
        return "https://${host.lowercase()}"
    }

    fun pairing(text: String, source: String, now: Long = System.currentTimeMillis() / 1000): JSONObject {
        require(text.length <= 8192)
        val value = JSONObject(text)
        require(value.keys().asSequence().toSet() == setOf("format", "url", "mailbox", "upload_token", "key", "source_id", "expires_at"))
        require(value.getString("format") == "personal-hub-cloud-pair-v1")
        require(value.getString("source_id") == source) { "Pairing belongs to another step source. Select the matching source first." }
        require(value.getLong("expires_at") in now..(now + 600)) { "Cloud pairing expired. Disconnect and reconnect the source on the PC." }
        origin(value.getString("url"))
        require(mailbox.matches(value.getString("mailbox")))
        require(token.matches(value.getString("upload_token")))
        require(Base64.getDecoder().decode(value.getString("key")).size == 32)
        return value
    }

    fun id(key: ByteArray, plain: ByteArray): String =
        Mac.getInstance("HmacSHA256").run {
            init(SecretKeySpec(key, "HmacSHA256"))
            doFinal("batch\n".toByteArray(Charsets.UTF_8) + plain).joinToString("") { "%02x".format(it) }
        }

    fun seal(key: ByteArray, box: String, id: String, kind: String, plain: ByteArray, nonce: ByteArray = ByteArray(12).also { SecureRandom().nextBytes(it) }): JSONObject {
        require(key.size == 32 && plain.size <= 600000 && nonce.size == 12)
        require(mailbox.matches(box) && identity.matches(id) && kind in setOf("batch", "receipt"))
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
        cipher.updateAAD("personal-hub-cloud-v1\n$box\n$id\n$kind".toByteArray(Charsets.UTF_8))
        return JSONObject().put("v", 1).put("id", id)
            .put("nonce", Base64.getEncoder().encodeToString(nonce))
            .put("body", Base64.getEncoder().encodeToString(cipher.doFinal(plain)))
    }

    fun open(key: ByteArray, box: String, value: JSONObject, kind: String): ByteArray {
        require(value.keys().asSequence().toSet() == setOf("v", "id", "nonce", "body"))
        require(value.getInt("v") == 1 && identity.matches(value.getString("id")))
        require(mailbox.matches(box) && kind in setOf("batch", "receipt"))
        val nonce = Base64.getDecoder().decode(value.getString("nonce"))
        val body = Base64.getDecoder().decode(value.getString("body"))
        require(nonce.size == 12 && body.size in 16..600016)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
        cipher.updateAAD("personal-hub-cloud-v1\n$box\n${value.getString("id")}\n$kind".toByteArray(Charsets.UTF_8))
        val plain = cipher.doFinal(body)
        if (kind == "batch") require(id(key, plain) == value.getString("id"))
        return plain
    }
}


/** Pure delivery state machine, shared by manual/background sync and JVM acceptance. */
object CloudDelivery {
    fun exchange(
        connection: JSONObject,
        kind: String,
        batch: JSONObject?,
        save: (JSONObject) -> Unit,
        send: (String, String, JSONObject?) -> JSONObject,
    ): JSONObject? {
        require(kind in setOf("metrics", "locations", "phone_usage"))
        val key = Base64.getDecoder().decode(connection.getString("key"))
        val box = connection.getString("mailbox")
        val name = "pending_$kind"
        var pending = connection.optJSONObject(name)
        if (pending == null) {
            if (batch == null || batch.getJSONArray("records").length() == 0) return null
            require(batch.getString("source_id") == connection.getString("source_id"))
            val plain = JSONObject().put("kind", kind).put("batch", batch).toString().toByteArray(Charsets.UTF_8)
            pending = CloudProtocol.seal(key, box, CloudProtocol.id(key, plain), "batch", plain)
            connection.put(name, pending)
            save(connection)
        }
        val identifier = pending.getString("id")
        val response = send("GET", "/receipts/$identifier", null)
        require(response.keys().asSequence().toSet() == setOf("receipt"))
        if (!response.isNull("receipt")) {
            val receipt = response.getJSONObject("receipt")
            require(receipt.getString("id") == identifier)
            require(String(CloudProtocol.open(key, box, receipt, "receipt"), Charsets.UTF_8) == "imported")
            return JSONObject(String(CloudProtocol.open(key, box, pending, "batch"), Charsets.UTF_8)).getJSONObject("batch")
        }
        send("PUT", "/batches/$identifier", pending)
        return null
    }
}
