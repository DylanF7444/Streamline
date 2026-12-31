package org.personalhub.metrics

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Color
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.test.core.app.ActivityScenario
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.util.Base64
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class PhoneAppIconsTest {
    @get:Rule val compose = createEmptyComposeRule()

    private val context: Context
        get() = InstrumentationRegistry.getInstrumentation().targetContext

    @Test fun convertsLocalDrawableAndPreservesRgbaChannelOrder() {
        assertEquals("Personal Hub Companion", PhoneAppIcons.label(context, context.packageName))
        assertNull(PhoneAppIcons.label(context, "missing.synthetic.package"))
        assertNotNull(PhoneAppIcons.bitmap(context, context.packageName))
        assertNull(PhoneAppIcons.bitmap(context, "missing.synthetic.package"))
        val bitmap = Bitmap.createBitmap(32, 32, Bitmap.Config.ARGB_8888)
        bitmap.eraseColor(Color.rgb(17, 34, 51))
        val encoded = PhoneAppIcons.rgba(bitmap)
        val pixels = Base64.getDecoder().decode(encoded)
        assertEquals(5464, encoded.length)
        assertEquals(4096, pixels.size)
        assertArrayEquals(byteArrayOf(17, 34, 51, -1), pixels.take(4).toByteArray())
        bitmap.recycle()
    }

    @Test fun rendersAppIconAndMissingPackageFallback() {
        ActivityScenario.launch(MainActivity::class.java).use { activity ->
                compose.onNode(hasText("Screen time") and hasClickAction()).performClick()
            activity.onActivity {
                it.setContent {
                    MaterialTheme {
                        Row {
                            PhoneAppIcon(context, context.packageName, "Companion")
                            PhoneAppIcon(context, "missing.synthetic.package", "Reader")
                        }
                    }
                }
            }
            compose.onNodeWithContentDescription("Icon for Companion").assertIsDisplayed()
            compose.onNodeWithText("RE").assertIsDisplayed()
            File(context.cacheDir, "phone-app-icons-test.png").outputStream().use {
                compose.onRoot().captureToImage().asAndroidBitmap()
                    .compress(Bitmap.CompressFormat.PNG, 100, it)
            }
        }
    }
}
