package org.personalhub.metrics

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.unit.dp

private val destinations = listOf("Today", "Screen time", "Listening", "Travel", "Settings")

/** The page already on screen, so the next one can arrive from its own side. */
private class ShownPage(var index: Int, var direction: Int = 0)

/** Presentation only: choosing a destination never enables a collector or transfer. */
@Composable
fun HubCompanionTheme(content: @Composable () -> Unit) {
    val colors = if (isSystemInDarkTheme()) darkColorScheme(
        primary = Color(0xFFA7DFCF), onPrimary = Color(0xFF132B23),
        primaryContainer = Color(0xFF293F39), onPrimaryContainer = Color(0xFFDDEFE7),
        secondaryContainer = Color(0xFF293F39), onSecondaryContainer = Color(0xFFA7DFCF),
        background = Color(0xFF171A21), onBackground = Color(0xFFEDF3F0),
        surface = Color(0xFF21252F), onSurface = Color(0xFFEDF3F0),
        surfaceVariant = Color(0xFF292F38), onSurfaceVariant = Color(0xFFB4C2BD),
        surfaceContainerLowest = Color(0xFF171A21), surfaceContainerLow = Color(0xFF1C2028),
        surfaceContainer = Color(0xFF21252F), surfaceContainerHigh = Color(0xFF252B34),
        surfaceContainerHighest = Color(0xFF292F38),
        outline = Color(0xFF74817C),
    ) else lightColorScheme(
        primary = Color(0xFF22674F), onPrimary = Color.White,
        primaryContainer = Color(0xFFDFEEE6), onPrimaryContainer = Color(0xFF163D2D),
        secondaryContainer = Color(0xFFDFEEE6), onSecondaryContainer = Color(0xFF22674F),
        background = Color(0xFFF4F6F5), onBackground = Color(0xFF202D28),
        surface = Color.White, onSurface = Color(0xFF202D28),
        surfaceVariant = Color(0xFFEDF1EF), onSurfaceVariant = Color(0xFF53675E),
        surfaceContainerLowest = Color.White, surfaceContainerLow = Color(0xFFF4F6F5),
        surfaceContainer = Color(0xFFEDF1EF), surfaceContainerHigh = Color(0xFFE7EEEA),
        surfaceContainerHighest = Color(0xFFDFE8E2),
        outline = Color(0xFF687B71),
    )
    MaterialTheme(colorScheme = colors, content = content)
}

@Composable
fun CompanionWorkspace(
    selected: String,
    onSelect: (String) -> Unit,
    content: @Composable ColumnScope.() -> Unit,
) {
    val scroll = rememberScrollState()
    LaunchedEffect(selected) { scroll.scrollTo(0) }
    val index = destinations.indexOf(selected)
    val page = remember { ShownPage(index) }
    if (page.index != index) {
        page.direction = CompanionMotion.direction(page.index, index)
        page.index = index
    }
    val shown = rememberReveal(selected, CompanionMotion.ENTER_MILLIS)
    Surface(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().systemBarsPadding().imePadding()) {
            Column(
                Modifier.weight(1f).fillMaxWidth()
                    // On the viewport, not the scrolled page, so the layer stays screen-sized.
                    .graphicsLayer {
                        alpha = shown.value
                        translationX = (1f - shown.value) * page.direction * 24.dp.toPx()
                    }
                    .verticalScroll(scroll).padding(20.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp),
                content = content,
            )
            NavigationBar(containerColor = MaterialTheme.colorScheme.surface) {
                destinations.forEachIndexed { index, name ->
                    NavigationBarItem(
                        selected = selected == name,
                        onClick = { onSelect(name) },
                        icon = { DestinationMark(index) },
                        label = { Text(name, maxLines = 2) },
                    )
                }
            }
        }
    }
}

@Composable
private fun DestinationMark(index: Int) {
    val color = LocalContentColor.current
    Canvas(Modifier.size(22.dp)) {
        val stroke = 1.8.dp.toPx()
        if (index == 0) {
            drawCircle(color, size.minDimension * .32f, style = androidx.compose.ui.graphics.drawscope.Stroke(stroke))
            drawLine(color, center, Offset(center.x, size.height * .25f), stroke)
            drawLine(color, center, Offset(size.width * .7f, center.y), stroke)
        } else if (index == 1) {
            drawRect(color, Offset(size.width * .18f, size.height * .12f),
                Size(size.width * .64f, size.height * .74f),
                style = androidx.compose.ui.graphics.drawscope.Stroke(stroke))
            drawLine(color, Offset(size.width * .32f, size.height * .69f),
                Offset(size.width * .68f, size.height * .69f), stroke)
        } else if (index == 2) {
            drawCircle(color, size.width * .15f, Offset(size.width * .3f, size.height * .73f))
            drawLine(color, Offset(size.width * .44f, size.height * .73f),
                Offset(size.width * .44f, size.height * .24f), stroke)
            drawLine(color, Offset(size.width * .44f, size.height * .24f),
                Offset(size.width * .8f, size.height * .16f), stroke)
        } else if (index == 3) {
            drawCircle(color, size.width * .22f, Offset(center.x, size.height * .35f),
                style = androidx.compose.ui.graphics.drawscope.Stroke(stroke))
            drawLine(color, Offset(size.width * .3f, size.height * .47f),
                Offset(center.x, size.height * .88f), stroke)
            drawLine(color, Offset(size.width * .7f, size.height * .47f),
                Offset(center.x, size.height * .88f), stroke)
        } else {
            for (row in 0..2) {
                val y = size.height * (.25f + .25f * row)
                drawLine(color, Offset(size.width * .18f, y), Offset(size.width * .82f, y), stroke)
                if (index == 4) drawCircle(color, stroke * 1.3f, Offset(size.width * (.3f + row * .17f), y))
            }
        }
    }
}
