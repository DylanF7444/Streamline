package org.personalhub.metrics

import android.content.Context
import java.io.IOException
import java.io.InterruptedIOException
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.URI
import java.net.UnknownHostException
import javax.net.ssl.SSLException
import org.json.JSONObject

class PairingProblem(val explanation: String) : IllegalArgumentException(explanation)

class RootResponseException(val statusCode: Int) : IOException("Root rejected request")

object Pairing {
    const val READY =
        "Paste a fresh PC pairing string, then tap Pair with Personal Hub. Pasting alone does not connect."
    const val CONNECTING = "Connecting to your PC… This can take up to 20 seconds."
    const val SUCCESS =
        "Personal Hub paired and local network mode selected. Pairing is saved across restarts. Auto sync uses the interval in connection settings."

    fun parse(text: String, sourceIds: Set<String>): JSONObject {
        val connection =
            try {
                require(text.length <= 8192)
                JSONObject(text.trim()).also { value ->
                    require(
                        value.keys().asSequence().toSet() ==
                            setOf("url", "fingerprint", "token", "source_id")
                    )
                    require(
                        listOf("url", "fingerprint", "token", "source_id").all {
                            value.get(it) is String
                        }
                    )
                    val uri = URI(value.getString("url"))
                    require(uri.scheme == "https" && !uri.host.isNullOrBlank())
                    require(uri.userInfo == null && uri.rawQuery == null && uri.rawFragment == null)
                    require(uri.path.isNullOrEmpty() || uri.path == "/")
                    require(uri.port == -1 || uri.port in 1..65535)
                    require(Regex("[0-9a-fA-F]{64}").matches(value.getString("fingerprint")))
                    require(Regex("[A-Za-z0-9_-]{32,256}").matches(value.getString("token")))
                    require(value.getString("source_id").length in 1..128)
                }
            } catch (_: Exception) {
                throw PairingProblem(
                    "The pairing string is invalid. Copy the entire fresh string from Windows without changing it."
                )
            }
        if (connection.getString("source_id") !in sourceIds)
            throw PairingProblem(
                "This pairing string belongs to a different source. On Windows, register this phone's Source ID and create a new string for it."
            )
        val host = URI(connection.getString("url")).host
        if (host == "localhost" || host == "::1" || host == "[::1]" || host.startsWith("127."))
            throw PairingProblem(
                "The pairing string points to the PC's loopback address. Choose its Wi-Fi or Ethernet address on Windows and create a new string."
            )
        return connection
    }

    fun failure(error: Exception): String =
        when (error) {
            is PairingProblem -> error.explanation
            is RootResponseException ->
                when (error.statusCode) {
                    403 ->
                        "The pairing string expired, was already used, or the source is unavailable. Select the approved source on Windows and create a new string."
                    429 ->
                        "The PC is receiving too many requests. Wait a minute, then create a fresh pairing string and try again."
                    503 ->
                        "The PC receiver is paused. Resume network refresh and unlock Hub, then start the receiver and create a new string."
                    else ->
                        "The PC rejected pairing. Check the approved source and create a fresh pairing string."
                }
            is SSLException ->
                "The PC certificate could not be verified. Check the phone's date and time, then create a fresh pairing string on your PC."
            is InterruptedIOException ->
                "The PC did not respond in time. Keep Hub's receiver running, use the same Wi-Fi, and check Windows Firewall access."
            is ConnectException,
            is NoRouteToHostException,
            is UnknownHostException ->
                "Cannot reach the PC. Start its receiver on the Wi-Fi address, connect both devices to the same network, and check Windows Firewall access."
            is IOException ->
                "The connection to the PC failed. Check the receiver, shared Wi-Fi and Windows Firewall, then try a fresh pairing string."
            else ->
                "Pairing could not finish. Check phone storage and create a fresh pairing string. Existing readings and connections are preserved."
        }
}

fun pairWithHub(context: Context, text: String) {
    val phoneSource = StepProfile.phoneSource(context)
    val connection = Pairing.parse(text, setOf(StepProfile.source(context), phoneSource))
    val claim =
        JSONObject()
            .put("token", connection.getString("token"))
            .put("source_id", connection.getString("source_id"))
    val response = RootClient(connection).post("/v1/pair", claim)
    val credential = response.getString("credential")
    require(response.getString("source_id") == connection.getString("source_id"))
    require(credential.length in 32..256)
    connection.remove("token")
    connection.put("credential", credential)
    CredentialStore(context, phone = connection.getString("source_id") == phoneSource)
        .save(connection)
    context
        .getSharedPreferences("metrics", Context.MODE_PRIVATE)
        .edit()
        .putString("mode", "lan")
        .remove("last_auto_attempt")
        .apply()
    AutoSync.schedule(context)
}
