package com.memcard.android.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/** Tokens oficiais Obsidian + Electric Lime (alinhados ao Figma `android` e docs/figma/design-tokens.md) */
object MemCardTokens {
    // Dark (padrão)
    val WindowDark = Color(0xFF0B0C0E)
    val PanelDark = Color(0xFF17191D)
    val ElevatedDark = Color(0xFF191C20)
    val NavBarDark = Color(0xFF121418)
    val BorderDark = Color(0xFF2A2D34)
    val BorderSubtleDark = Color(0xFF1F2228)
    val TextPrimaryDark = Color(0xFFF4F5F7)
    val TextSecondaryDark = Color(0xFFA9ADB7)
    val TextMutedDark = Color(0xFF8E93A0)

    // Light (opcional)
    val WindowLight = Color(0xFFF6F7F9)
    val PanelLight = Color(0xFFFFFFFF)
    val ElevatedLight = Color(0xFFEEF0F4)
    val BorderLight = Color(0xFFD8DDE6)
    val TextPrimaryLight = Color(0xFF111318)
    val TextSecondaryLight = Color(0xFF525866)
    val TextMutedLight = Color(0xFF666D7D)

    // Marca & Status
    val ElectricLime = Color(0xFFB9F478)
    val TextOnLime = Color(0xFF182810)
    val LimeContainer = Color(0xFF1F2A17)
    val LimeBorder = Color(0xFF3F5A26)

    val StatusOk = Color(0xFF65DDA1)
    val SurfaceSuccess = Color(0xFF14251C)
    val TextSuccess = Color(0xFF88E7A9)
    val BorderSuccess = Color(0xFF2E4A3F)

    val StatusWarning = Color(0xFFF1C47D)
    val SurfaceWarning = Color(0xFF2B2317)
    val BorderWarning = Color(0xFF5A4A1E)

    val StatusDanger = Color(0xFFFF718D)
    val SurfaceError = Color(0xFF2D161D)
    val BorderDanger = Color(0xFF5D2433)

    val TextInfo = Color(0xFF7DD3FC)
    val SurfaceInfo = Color(0xFF14222E)
    val BorderInfo = Color(0xFF234157)

    val SurfacePinned = Color(0xFF1A1625)
    val TextPinned = Color(0xFFC4B5FD)
    val BorderPinned = Color(0xFF5B468F)

    val MonoFontFamily: FontFamily = FontFamily.Monospace
}

private val ObsidianDarkScheme = darkColorScheme(
    primary = MemCardTokens.ElectricLime,
    onPrimary = MemCardTokens.TextOnLime,
    primaryContainer = MemCardTokens.LimeContainer,
    onPrimaryContainer = MemCardTokens.ElectricLime,
    background = MemCardTokens.WindowDark,
    onBackground = MemCardTokens.TextPrimaryDark,
    surface = MemCardTokens.PanelDark,
    onSurface = MemCardTokens.TextPrimaryDark,
    surfaceVariant = MemCardTokens.ElevatedDark,
    onSurfaceVariant = MemCardTokens.TextSecondaryDark,
    outline = MemCardTokens.BorderDark,
    outlineVariant = MemCardTokens.BorderSubtleDark,
    error = MemCardTokens.StatusDanger,
    onError = Color(0xFF181014),
    errorContainer = MemCardTokens.SurfaceError,
    onErrorContainer = MemCardTokens.StatusDanger,
)

private val MemCardLightScheme = lightColorScheme(
    primary = MemCardTokens.ElectricLime,
    onPrimary = MemCardTokens.TextOnLime,
    background = MemCardTokens.WindowLight,
    onBackground = MemCardTokens.TextPrimaryLight,
    surface = MemCardTokens.PanelLight,
    onSurface = MemCardTokens.TextPrimaryLight,
    surfaceVariant = MemCardTokens.ElevatedLight,
    onSurfaceVariant = MemCardTokens.TextSecondaryLight,
    outline = MemCardTokens.BorderLight,
    error = Color(0xFFCC294C),
)

private val MemCardTypography = Typography(
    headlineMedium = TextStyle(fontSize = 24.sp, lineHeight = 30.sp, fontWeight = FontWeight.Bold),
    titleLarge = TextStyle(fontSize = 20.sp, lineHeight = 26.sp, fontWeight = FontWeight.Bold),
    titleMedium = TextStyle(fontSize = 17.sp, lineHeight = 22.sp, fontWeight = FontWeight.SemiBold),
    bodyLarge = TextStyle(fontSize = 15.sp, lineHeight = 21.sp, fontWeight = FontWeight.Normal),
    bodyMedium = TextStyle(fontSize = 13.sp, lineHeight = 18.sp, fontWeight = FontWeight.Normal),
    labelLarge = TextStyle(fontSize = 15.sp, lineHeight = 20.sp, fontWeight = FontWeight.SemiBold),
    labelMedium = TextStyle(fontSize = 12.sp, lineHeight = 16.sp, fontWeight = FontWeight.Medium),
    labelSmall = TextStyle(fontSize = 11.sp, lineHeight = 14.sp, fontWeight = FontWeight.SemiBold),
)

@Composable
fun MemCardTheme(
    darkTheme: Boolean = true,
    content: @Composable () -> Unit,
) {
    MaterialTheme(
        colorScheme = if (darkTheme) ObsidianDarkScheme else MemCardLightScheme,
        typography = MemCardTypography,
        content = content,
    )
}
