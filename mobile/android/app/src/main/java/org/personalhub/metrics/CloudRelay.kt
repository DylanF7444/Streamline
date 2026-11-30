package org.personalhub.metrics

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import java.net.InetAddress
import java.net.Proxy
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject

class CloudRelayException(message: String) : IllegalStateException(message)

class CloudClient(private val connection: JSONObject, private val allowed: () -> Boolean) {
    companion object {
        fun publicAddress(address: InetAddress): Boolean {
            if (address.isAnyLocalAddress || address.isLoopbackAddress || address.isLinkLocalAddress || address.isSiteLocalAddress || address.isMulticastAddress) return false
            val bytes = address.address.map { it.toInt() and 255 }
            if (bytes.size == 4) {
                val (a, b, c) = bytes
                return a != 0 && a < 224 && !(a == 100 && b in 64..127) &&
                    !(a == 192 && b == 0) && !(a == 198 && b in 18..19) &&
                    !(a == 198 && b == 51 && c == 100) && !(a == 203 && b == 0 && c == 113)
            }
            return bytes[0] in 32..63 && !(bytes[0] == 32 && bytes[1] == 1 &&
                ((bytes[2] == 13 && bytes[3] == 184) || bytes[2] <= 1))
        }
    }

    private val client = OkHttpClient.Builder()
        .proxy(Proxy.NO_PROXY).followRedirects(false).followSslRedirects(false)
        .connectTimeout(10, TimeUnit.SECONDS).callTimeout(20, TimeUnit.SECONDS)
        .dns(object : okhttp3.Dns {
            override fun lookup(hostname: String): List<InetAddress> {
                check(allowed())
                return okhttp3.Dns.SYSTEM.lookup(hostname).also { addresses ->
                    require(addresses.isNotEmpty() && addresses.all { publicAddress(it) })
                }
            }
        }).build()

    fun request(method: String, suffix: String, payload: JSONObject? = null): JSONObject {
        if (!allowed()) throw CloudRelayException("Cloud sync paused. Readings remain queued.")
        val origin = CloudProtocol.origin(connection.getString("url"))
        val box = connection.getString("mailbox")
        require(Regex("[a-f0-9]{32}").matches(box))
        val builder = Request.Builder().url("$origin/v1/mailboxes/$box$suffix")
            .header("Authorization", "Bearer " + connection.getString("upload_token"))
            .header("Accept-Encoding", "identity")
        builder.method(method, payload?.toString()?.toRequestBody("application/json".toMediaType()))
        try {
            return client.newCall(builder.build()).execute().use { response ->
                if (!response.isSuccessful) throw CloudRelayException(
                    when (response.code) {
                        401, 403, 404 -> "Relay connection rejected or removed. Reconnect and pair again."
                        429 -> "Relay is busy or full. Records remain queued; retry later."
                        else -> "Relay request failed. Records remain queued; retry later."
                    }
                )
                val bytes = response.body!!.byteStream().use { input ->
                    val output = java.io.ByteArrayOutputStream()
                    val buffer = ByteArray(4096)
                    while (output.size() <= 65536) {
                        val count = input.read(buffer, 0, minOf(buffer.size, 65537 - output.size()))
                        if (count < 0) break
                        output.write(buffer, 0, count)
                    }
                    output.toByteArray()
                }
                require(bytes.size <= 65536)
                check(allowed())
                JSONObject(String(bytes, Charsets.UTF_8))
            }
        } catch (error: CloudRelayException) {
            throw error
        } catch (_: Exception) {
            throw CloudRelayException("Cannot securely reach the relay. Records remain queued; retry later.")
        }
    }
}

object CloudRelay {
    private val guard = Mutex()

    fun network(context: Context): Boolean {
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        if (prefs.getString("mode", "snapshot") != "cloud") return false
        val manager = context.getSystemService(ConnectivityManager::class.java)
        val caps = manager.getNetworkCapabilities(manager.activeNetwork) ?: return false
        if (!caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)) return false
        if (prefs.getBoolean("cloud_cellular", false)) return true
        return !caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) &&
            !caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN) &&
            (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) || caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET))
    }

    suspend fun pair(context: Context, text: String) = guard.withLock {
        val connection = try {
            CloudProtocol.pairing(text, StepProfile.source(context))
        } catch (_: Exception) {
            throw CloudRelayException("Invalid or expired cloud pairing. Match the selected Source ID and copy a fresh cloud pairing string from your PC.")
        }
        CredentialStore(context, cloud = true).save(connection)
        context.getSharedPreferences("metrics", Context.MODE_PRIVATE).edit()
            .putString("mode", "cloud").remove("last_auto_attempt").commit()
        AutoSync.schedule(context)
    }

    suspend fun forget(context: Context, phone: Boolean = StepProfile.phone(context)) = guard.withLock {
        CredentialStore(context, phone, cloud = true).clear()
    }

    // One immutable in-flight batch per source/category is persisted in the Keystore-
    // encrypted connection record. Same-day edits cannot strand a prior receipt.
    suspend fun transfer(context: Context, phone: Boolean, kind: String, batch: JSONObject?, automatic: Boolean): JSONObject? = guard.withLock {
        val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
        val allowed = {
            network(context) && (!automatic || prefs.getBoolean("auto_sync", true)) &&
                (kind != "locations" || prefs.getBoolean("location_transfer", false)) &&
                (kind != "phone_usage" || prefs.getBoolean("screen_time_transfer", false)) &&
                (kind in setOf("locations", "phone_usage") || StepProfile.phone(context) == phone)
        }
        if (!allowed()) return null
        val store = CredentialStore(context, phone, cloud = true)
        val connection = store.load() ?: throw CloudRelayException("Cloud pairing is missing for this source. Pair it in connection settings.")
        val source = if (phone) StepProfile.phoneSource(context) else StepProfile.source(context)
        require(connection.getString("source_id") == source)
        val client = CloudClient(connection, allowed)
        CloudDelivery.exchange(connection, kind, batch, { store.save(it) }) { method, suffix, payload ->
            client.request(method, suffix, payload)
        }
    }

    suspend fun finish(context: Context, phone: Boolean, kind: String) = guard.withLock {
        val store = CredentialStore(context, phone, cloud = true)
        val connection = store.load() ?: return@withLock
        connection.remove("pending_$kind")
        store.save(connection)
    }
}
