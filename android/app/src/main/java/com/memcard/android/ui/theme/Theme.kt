package com.memcard.android.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.runtime.staticCompositionLocalOf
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
    val NavBarLight = Color(0xFFFFFFFF)
    val BorderLight = Color(0xFFD8DDE6)
    val BorderSubtleLight = Color(0xFFE6E9EF)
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

@Immutable
data class MemCardColors(
    val Window: Color,
    val Panel: Color,
    val Elevated: Color,
    val NavBar: Color,
    val Border: Color,
    val BorderSubtle: Color,
    val TextPrimary: Color,
    val TextSecondary: Color,
    val TextMuted: Color,
    val ElectricLime: Color,
    val TextOnLime: Color,
    val LimeContainer: Color,
    val LimeBorder: Color,
    val StatusOk: Color,
    val SurfaceSuccess: Color,
    val TextSuccess: Color,
    val BorderSuccess: Color,
    val StatusWarning: Color,
    val SurfaceWarning: Color,
    val BorderWarning: Color,
    val StatusDanger: Color,
    val SurfaceError: Color,
    val BorderDanger: Color,
    val TextInfo: Color,
    val SurfaceInfo: Color,
    val BorderInfo: Color,
    val SurfacePinned: Color,
    val TextPinned: Color,
    val BorderPinned: Color,
    val IsDark: Boolean,
)

val DarkMemCardColors = MemCardColors(
    Window = MemCardTokens.WindowDark,
    Panel = MemCardTokens.PanelDark,
    Elevated = MemCardTokens.ElevatedDark,
    NavBar = MemCardTokens.NavBarDark,
    Border = MemCardTokens.BorderDark,
    BorderSubtle = MemCardTokens.BorderSubtleDark,
    TextPrimary = MemCardTokens.TextPrimaryDark,
    TextSecondary = MemCardTokens.TextSecondaryDark,
    TextMuted = MemCardTokens.TextMutedDark,
    ElectricLime = MemCardTokens.ElectricLime,
    TextOnLime = MemCardTokens.TextOnLime,
    LimeContainer = MemCardTokens.LimeContainer,
    LimeBorder = MemCardTokens.LimeBorder,
    StatusOk = MemCardTokens.StatusOk,
    SurfaceSuccess = MemCardTokens.SurfaceSuccess,
    TextSuccess = MemCardTokens.TextSuccess,
    BorderSuccess = MemCardTokens.BorderSuccess,
    StatusWarning = MemCardTokens.StatusWarning,
    SurfaceWarning = MemCardTokens.SurfaceWarning,
    BorderWarning = MemCardTokens.BorderWarning,
    StatusDanger = MemCardTokens.StatusDanger,
    SurfaceError = MemCardTokens.SurfaceError,
    BorderDanger = MemCardTokens.BorderDanger,
    TextInfo = MemCardTokens.TextInfo,
    SurfaceInfo = MemCardTokens.SurfaceInfo,
    BorderInfo = MemCardTokens.BorderInfo,
    SurfacePinned = MemCardTokens.SurfacePinned,
    TextPinned = MemCardTokens.TextPinned,
    BorderPinned = MemCardTokens.BorderPinned,
    IsDark = true,
)

val LightMemCardColors = MemCardColors(
    Window = MemCardTokens.WindowLight,
    Panel = MemCardTokens.PanelLight,
    Elevated = MemCardTokens.ElevatedLight,
    NavBar = MemCardTokens.NavBarLight,
    Border = MemCardTokens.BorderLight,
    BorderSubtle = MemCardTokens.BorderSubtleLight,
    TextPrimary = MemCardTokens.TextPrimaryLight,
    TextSecondary = MemCardTokens.TextSecondaryLight,
    TextMuted = MemCardTokens.TextMutedLight,
    ElectricLime = MemCardTokens.ElectricLime,
    TextOnLime = MemCardTokens.TextOnLime,
    LimeContainer = Color(0xFFEAF7D8),
    LimeBorder = Color(0xFF9AC962),
    StatusOk = Color(0xFF0D7A4C),
    SurfaceSuccess = Color(0xFFE8F7F0),
    TextSuccess = Color(0xFF0D7A4C),
    BorderSuccess = Color(0xFFA7DFC6),
    StatusWarning = Color(0xFF8A5A00),
    SurfaceWarning = Color(0xFFFEF5E5),
    BorderWarning = Color(0xFFECD09B),
    StatusDanger = Color(0xFFCC294C),
    SurfaceError = Color(0xFFFDECEF),
    BorderDanger = Color(0xFFF0B4C1),
    TextInfo = Color(0xFF0369A1),
    SurfaceInfo = Color(0xFFE8F4FC),
    BorderInfo = Color(0xFFAED7EE),
    SurfacePinned = Color(0xFFF3EFFD),
    TextPinned = Color(0xFF5B21B6),
    BorderPinned = Color(0xFFCDBEF5),
    IsDark = false,
)

val LocalMemCardColors = staticCompositionLocalOf { DarkMemCardColors }

val MemCardThemeColors: MemCardColors
    @Composable
    @ReadOnlyComposable
    get() = LocalMemCardColors.current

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
    primaryContainer = Color(0xFFEAF7D8),
    onPrimaryContainer = MemCardTokens.TextOnLime,
    background = MemCardTokens.WindowLight,
    onBackground = MemCardTokens.TextPrimaryLight,
    surface = MemCardTokens.PanelLight,
    onSurface = MemCardTokens.TextPrimaryLight,
    surfaceVariant = MemCardTokens.ElevatedLight,
    onSurfaceVariant = MemCardTokens.TextSecondaryLight,
    outline = MemCardTokens.BorderLight,
    outlineVariant = MemCardTokens.BorderSubtleLight,
    error = Color(0xFFCC294C),
    onError = Color.White,
    errorContainer = Color(0xFFFDECEF),
    onErrorContainer = Color(0xFFCC294C),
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
    val palette = if (darkTheme) DarkMemCardColors else LightMemCardColors
    CompositionLocalProvider(LocalMemCardColors provides palette) {
        MaterialTheme(
            colorScheme = if (darkTheme) ObsidianDarkScheme else MemCardLightScheme,
            typography = MemCardTypography,
            content = content,
        )
    }
}
