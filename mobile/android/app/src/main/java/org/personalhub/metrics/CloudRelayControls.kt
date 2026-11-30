package org.personalhub.metrics

import android.content.Context
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
fun CloudRelayControls(context: Context, available: Boolean, phone: Boolean, paired: () -> Unit, busyChanged: (Boolean) -> Unit, message: (String) -> Unit) {
    val prefs = remember { context.getSharedPreferences("metrics", Context.MODE_PRIVATE) }
    var cellular by remember { mutableStateOf(prefs.getBoolean("cloud_cellular", false)) }
    val scope = rememberCoroutineScope()
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Cloud relay uses your private HTTPS server. Its operator can see IP addresses, timing and batch sizes, but receives no content keys. Encrypted batches expire after 30 days; unconfirmed phone records retry. Phone screen time stays local.")
        ToggleRow(cellular, available, "Allow cloud sync over cellular and VPN") {
            cellular = it
            prefs.edit().putBoolean("cloud_cellular", it).remove("last_auto_attempt").commit()
        }
        key(phone) {
            PairingControls(
                available = available,
                pair = { text ->
                    CloudRelay.pair(context, text)
                    withContext(Dispatchers.Main) { paired() }
                },
                busyChanged = busyChanged,
                message = message,
                ready = "On your PC, select this Source ID and Connect selected source to cloud relay. Paste its private cloud pairing string here within five minutes. Pairing allows encrypted cloud delivery of steps; travel still needs separate approval on both devices.",
                connecting = "Saving encrypted cloud pairing…",
                success = "Cloud pairing saved. Use Sync with Personal Hub. Uploads wait for PC confirmation; no local PC receiver is needed.",
                failure = { if (it is CloudRelayException) it.message ?: "Cloud pairing failed." else "Cloud pairing could not be saved. Check the source and copy a fresh string." },
            )
        }
        OutlinedButton(enabled = available, onClick = {
            scope.launch {
                withContext(Dispatchers.IO) { CloudRelay.forget(context, phone) }
                message("Cloud pairing forgotten for this step source. Readings stay on the phone. Disconnect or revoke it on the PC to delete its remote mailbox.")
            }
        }) { Text("Forget cloud connection") }
    }
}
