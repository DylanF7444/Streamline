package org.personalhub.metrics

import android.animation.ValueAnimator
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearOutSlowInEasing
import androidx.compose.animation.core.animateIntAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.text
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import java.text.NumberFormat

/**
 * Short, optional motion. Everything here follows the phone's own animation setting ("Remove
 * animations"), is read only while drawing, and never delays input or stored values.
 */
internal object CompanionMotion {
    const val ENTER_MILLIS = 180
    const val MOVE_MILLIS = 220
    const val DRAW_MILLIS = 380

    fun allowed(): Boolean = ValueAnimator.areAnimatorsEnabled()

    /** Later rows start slightly later, but a long list never keeps anyone waiting. */
    fun delayMillis(index: Int): Int = index.coerceIn(0, 5) * 25

    /** Which side a destination arrives from: 1 right, -1 left, 0 when nothing changed. */
    fun direction(previous: Int, next: Int): Int = next.compareTo(previous).coerceIn(-1, 1)
}

/** Runs from 0 to 1 whenever [key] changes; already 1 when the phone turns animations off. */
@Composable
internal fun rememberReveal(
    key: Any?,
    millis: Int = CompanionMotion.DRAW_MILLIS,
    delayMillis: Int = 0,
): State<Float> {
    val progress = remember(key) { Animatable(if (CompanionMotion.allowed()) 0f else 1f) }
    LaunchedEffect(progress) {
        if (progress.value < 1f)
            progress.animateTo(1f, tween(millis, delayMillis, LinearOutSlowInEasing))
    }
    return progress.asState()
}

/** Fades new content in as it settles into place. Its size and touch targets are final at once. */
@Composable
internal fun Modifier.enter(key: Any?, index: Int = 0, rise: Dp = 8.dp): Modifier {
    val shown =
        rememberReveal(key, CompanionMotion.ENTER_MILLIS, CompanionMotion.delayMillis(index))
    return graphicsLayer {
        // No offscreen buffer for a card-sized fade.
        compositingStrategy = CompositingStrategy.ModulateAlpha
        alpha = shown.value
        translationY = (1f - shown.value) * rise.toPx()
    }
}

/** Opens and closes the rows that belong to a "Show / Hide" button. */
@Composable
internal fun Disclosure(visible: Boolean, content: @Composable ColumnScope.() -> Unit) {
    AnimatedVisibility(
        visible = visible,
        enter =
            fadeIn(tween(CompanionMotion.ENTER_MILLIS)) +
                expandVertically(tween(CompanionMotion.MOVE_MILLIS, easing = FastOutSlowInEasing)),
        exit =
            fadeOut(tween(CompanionMotion.ENTER_MILLIS)) +
                shrinkVertically(tween(CompanionMotion.ENTER_MILLIS, easing = FastOutSlowInEasing)),
    ) {
        Column(verticalArrangement = Arrangement.spacedBy(14.dp), content = content)
    }
}

/**
 * The day's total, counting from the previous value to the new one. The exact total is what is
 * read aloud and found by its text, never a number in passing.
 */
@Composable
internal fun RollingTotal(total: Long?) {
    val exact = total?.let { NumberFormat.getIntegerInstance().format(it) } ?: "—"
    val shown =
        total?.let {
            val value by
                animateIntAsState(
                    it.coerceIn(0, Int.MAX_VALUE.toLong()).toInt(),
                    tween(CompanionMotion.DRAW_MILLIS),
                    label = "total",
                )
            NumberFormat.getIntegerInstance().format(value)
        }
    Text(
        shown ?: exact,
        Modifier.clearAndSetSemantics { text = AnnotatedString(exact) },
        style = MaterialTheme.typography.displayLarge,
        color = MaterialTheme.colorScheme.primary,
    )
}
