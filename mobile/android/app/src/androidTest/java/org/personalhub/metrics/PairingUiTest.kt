package org.personalhub.metrics

import android.content.Context
import android.graphics.Bitmap
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.unit.dp
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import kotlinx.coroutines.CompletableDeferred
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PairingUiTest {
    @get:Rule val compose = createEmptyComposeRule()

    @Before
    fun reset() {
        InstrumentationRegistry.getInstrumentation()
            .targetContext
            .getSharedPreferences("metrics", Context.MODE_PRIVATE)
            .edit()
            .clear()
            .putString("step_source", "phone")
            .putString("phone_source", "pairing-test-phone")
            .putString("source", "pairing-test-health")
            .putString("timezone", "UTC")
            .putString("mode", "snapshot")
            .commit()
    }

    private fun controls(pair: suspend (String) -> Unit, verify: () -> Unit) {
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            scenario.onActivity { activity ->
                activity.setContent {
                    var busy by remember { mutableStateOf(false) }
                    MaterialTheme {
                        Column(
                            Modifier.fillMaxSize()
                                .imePadding()
                                .verticalScroll(rememberScrollState())
                        ) {
                            Spacer(Modifier.height(800.dp))
                            PairingControls(!busy, pair, { busy = it }, {})
                            Spacer(Modifier.height(300.dp))
                        }
                    }
                }
            }
            verify()
        }
    }

    @Test
    fun pasteRequiresExplicitPairAndShowsNearbyProgressAndSuccess() {
        var calls = 0
        val gate = CompletableDeferred<Unit>()
        controls(
            pair = {
                calls++
                gate.await()
            }
        ) {
            compose
                .onNodeWithTag("pairing-input")
                .performScrollTo()
                .performTextInput("synthetic pairing")
            compose.onNodeWithTag("pairing-status").assertTextEquals(Pairing.READY)
            compose.runOnIdle { assertEquals(0, calls) }
            // Invoke the accessible action while the IME is animating; the real-settings
            // test below separately exercises a physical tap and feedback scrolling.
            compose
                .onNodeWithText("Pair with Personal Hub")
                .performScrollTo()
                .performSemanticsAction(SemanticsActions.OnClick) { it() }
            compose
                .onNodeWithTag("pairing-status")
                .assertTextEquals(Pairing.CONNECTING)
                .assertIsDisplayed()
            compose.onNodeWithText("Pairing…").assertIsNotEnabled()
            gate.complete(Unit)
            compose.waitUntil(10_000) {
                compose.onAllNodesWithText(Pairing.SUCCESS).fetchSemanticsNodes().isNotEmpty()
            }
            compose
                .onNodeWithTag("pairing-status")
                .assertTextEquals(Pairing.SUCCESS)
                .assertIsDisplayed()
            compose.runOnIdle { assertEquals(1, calls) }
        }
    }

    @Test
    fun connectionFailureStaysVisibleAndAllowsRetry() {
        controls(pair = { throw java.net.ConnectException("private details") }) {
            compose
                .onNodeWithTag("pairing-input")
                .performScrollTo()
                .performTextInput("synthetic pairing")
            compose.onNodeWithText("Pair with Personal Hub").performScrollTo().performClick()
            val expected = Pairing.failure(java.net.ConnectException())
            compose.waitUntil(10_000) {
                compose.onAllNodesWithText(expected).fetchSemanticsNodes().isNotEmpty()
            }
            compose.onNodeWithTag("pairing-status").assertTextEquals(expected).assertIsDisplayed()
            compose.onNodeWithText("Pair with Personal Hub").assertIsEnabled()
            val context = InstrumentationRegistry.getInstrumentation().targetContext
            File(context.cacheDir, "pairing-feedback-test.png").outputStream().use { output ->
                compose
                    .onRoot()
                    .captureToImage()
                    .asAndroidBitmap()
                    .compress(Bitmap.CompressFormat.PNG, 100, output)
            }
        }
    }

    @Test
    fun realSettingsShowsMalformedInputErrorAtThePairingControls() {
        ActivityScenario.launch(MainActivity::class.java).use {
            compose.onNodeWithText("Phone & connection").performClick()
            compose
                .onNodeWithText("Connect to Personal Hub / Settings")
                .performScrollTo()
                .performClick()
            compose
                .onNodeWithTag("pairing-input")
                .performScrollTo()
                .performTextInput("not a pairing string")
            compose.onNodeWithText("Pair with Personal Hub").performScrollTo().performClick()
            val expected =
                "The pairing string is invalid. Copy the entire fresh string from Windows without changing it."
            compose.waitUntil(10_000) {
                compose.onAllNodesWithText(expected).fetchSemanticsNodes().isNotEmpty()
            }
            compose.onNodeWithTag("pairing-status").assertTextEquals(expected).assertIsDisplayed()
        }
    }
}
