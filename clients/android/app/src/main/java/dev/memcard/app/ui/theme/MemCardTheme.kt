package dev.memcard.app.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp

// Tokens espelhados exatamente de panel/static/css/app.css (MemCard Design System)
object MemCardTokens {
    val DarkBg = Color(0xFF09090B)
    val DarkSurface = Color(0xFF111115)
    val DarkSurface2 = Color(0xFF18181D)
    val DarkText = Color(0xFFF4F4F5)
    val DarkTextSecondary = Color(0xFFA1A1AA)
    val DarkAccent = Color(0xFF6366F1)
    val DarkOk = Color(0xFF34D399)
    val DarkWarn = Color(0xFFFBBF24)
    val DarkDanger = Color(0xFFF87171)

    val LightBg = Color(0xFFFAFAFA)
    val LightSurface = Color(0xFFFFFFFF)
    val LightSurface2 = Color(0xFFF4F4F5)
    val LightText = Color(0xFF09090B)
    val LightTextSecondary = Color(0xFF52525B)
    val LightAccent = Color(0xFF4F46E5)
    val LightOk = Color(0xFF059669)
    val LightWarn = Color(0xFFD97706)
    val LightDanger = Color(0xFFDC2626)
}

private val MemCardDarkColors = darkColorScheme(
    primary = MemCardTokens.DarkAccent,
    onPrimary = Color.White,
    background = MemCardTokens.DarkBg,
    onBackground = MemCardTokens.DarkText,
    surface = MemCardTokens.DarkSurface,
    onSurface = MemCardTokens.DarkText,
    surfaceVariant = MemCardTokens.DarkSurface2,
    onSurfaceVariant = MemCardTokens.DarkTextSecondary,
    secondary = MemCardTokens.DarkOk,
    error = MemCardTokens.DarkDanger,
)

private val MemCardLightColors = lightColorScheme(
    primary = MemCardTokens.LightAccent,
    onPrimary = Color.White,
    background = MemCardTokens.LightBg,
    onBackground = MemCardTokens.LightText,
    surface = MemCardTokens.LightSurface,
    onSurface = MemCardTokens.LightText,
    surfaceVariant = MemCardTokens.LightSurface2,
    onSurfaceVariant = MemCardTokens.LightTextSecondary,
    secondary = MemCardTokens.LightOk,
    error = MemCardTokens.LightDanger,
)

private val MemCardShapes = Shapes(
    small = RoundedCornerShape(6.dp),
    medium = RoundedCornerShape(10.dp),
    large = RoundedCornerShape(14.dp),
)

@Composable
fun MemCardTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit,
) {
    MaterialTheme(
        colorScheme = if (darkTheme) MemCardDarkColors else MemCardLightColors,
        shapes = MemCardShapes,
        content = content,
    )
}
