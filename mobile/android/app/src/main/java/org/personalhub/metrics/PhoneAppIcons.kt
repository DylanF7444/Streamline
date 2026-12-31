package org.personalhub.metrics

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.util.Base64
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.unit.dp

/** Read only a package already present in usage history. Never enumerate installed apps. */
object PhoneAppIcons {
    fun label(context: Context, app: String): String? = try {
        @Suppress("DEPRECATION")
        val info = context.packageManager.getApplicationInfo(app, 0)
        context.packageManager.getApplicationLabel(info).toString()
            .filter { !Character.isISOControl(it) && Character.getType(it) != Character.FORMAT.toInt() }
            .trim().take(160).takeIf { it.isNotBlank() }
    } catch (_: Exception) { null }

    fun bitmap(context: Context, app: String): Bitmap? = try {
        val drawable = context.packageManager.getApplicationIcon(app)
        Bitmap.createBitmap(32, 32, Bitmap.Config.ARGB_8888).also {
            drawable.setBounds(0, 0, 32, 32)
            drawable.draw(Canvas(it))
        }
    } catch (_: Exception) {
        null // Uninstalled or unavailable packages retain their initials.
    }

    fun rgba(bitmap: Bitmap): String {
        require(bitmap.width == 32 && bitmap.height == 32)
        val colors = IntArray(32 * 32)
        bitmap.getPixels(colors, 0, 32, 0, 0, 32, 32)
        val pixels = ByteArray(32 * 32 * 4)
        colors.forEachIndexed { index, argb ->
            pixels[index * 4] = (argb ushr 16).toByte()
            pixels[index * 4 + 1] = (argb ushr 8).toByte()
            pixels[index * 4 + 2] = argb.toByte()
            pixels[index * 4 + 3] = (argb ushr 24).toByte()
        }
        return Base64.encodeToString(pixels, Base64.NO_WRAP)
    }

    fun capture(context: Context, app: String): String? = bitmap(context, app)?.let {
        try { rgba(it) } finally { it.recycle() }
    }
}

@Composable
fun PhoneAppIcon(context: Context, app: String, label: String) {
    val image = remember(context, app) { PhoneAppIcons.bitmap(context, app)?.asImageBitmap() }
    if (image != null) {
        Image(image, contentDescription = "Icon for $label", modifier = Modifier.size(28.dp))
    } else {
        Surface(Modifier.size(28.dp), shape = MaterialTheme.shapes.small,
            color = MaterialTheme.colorScheme.secondaryContainer) {
            Box(contentAlignment = Alignment.Center) {
                Text(label.substringAfterLast('.').take(2).uppercase(),
                    style = MaterialTheme.typography.labelSmall)
            }
        }
    }
}
