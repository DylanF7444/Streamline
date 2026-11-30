package org.personalhub.metrics

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
fun PairingControls(
    available: Boolean,
    pair: suspend (String) -> Unit,
    busyChanged: (Boolean) -> Unit,
    message: (String) -> Unit,
    ready: String = Pairing.READY,
    connecting: String = Pairing.CONNECTING,
    success: String = Pairing.SUCCESS,
    failure: (Exception) -> String = { Pairing.failure(it) },
) {
    var enrollment by remember { mutableStateOf("") }
    var feedback by remember { mutableStateOf(ready) }
    var pairing by remember { mutableStateOf(false) }
    var failed by remember { mutableStateOf(false) }
    var attempted by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current
    val bringIntoView = remember { BringIntoViewRequester() }
    LaunchedEffect(feedback, attempted) { if (attempted) bringIntoView.bringIntoView() }
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            OutlinedTextField(
                value = enrollment,
                onValueChange = { enrollment = it.take(8192) },
                enabled = available && !pairing,
                label = { Text("Paste PC pairing string") },
                visualTransformation = PasswordVisualTransformation(),
                modifier = Modifier.fillMaxWidth().testTag("pairing-input"),
                maxLines = 3,
            )
            Button(
                enabled = available && !pairing && enrollment.isNotBlank(),
                modifier = Modifier.fillMaxWidth(),
                onClick = {
                    val text = enrollment
                    focus.clearFocus()
                    keyboard?.hide()
                    pairing = true
                    attempted = true
                    failed = false
                    feedback = connecting
                    busyChanged(true)
                    scope.launch {
                        try {
                            withContext(Dispatchers.IO) { pair(text) }
                            enrollment = ""
                            feedback = success
                        } catch (cancelled: CancellationException) {
                            throw cancelled
                        } catch (error: Exception) {
                            failed = true
                            feedback = failure(error)
                        } finally {
                            pairing = false
                            busyChanged(false)
                        }
                        message(feedback)
                    }
                },
            ) {
                Text(if (pairing) "Pairing…" else "Pair with Personal Hub")
            }
            if (pairing) LinearProgressIndicator(Modifier.fillMaxWidth())
            Text(
                feedback,
                color =
                    if (failed) MaterialTheme.colorScheme.error
                    else MaterialTheme.colorScheme.primary,
                modifier =
                    Modifier.fillMaxWidth()
                        .testTag("pairing-status")
                        .bringIntoViewRequester(bringIntoView)
                        .semantics { liveRegion = LiveRegionMode.Polite },
            )
        }
    }
}
