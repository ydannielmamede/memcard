package com.memcard.android.ui.theme

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDownward
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Cloud
import androidx.compose.material.icons.filled.Gamepad
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Security
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Shield
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material.icons.outlined.Gamepad
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.WarningAmber
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.memcard.android.MemCardApp
import com.memcard.android.data.media.MediaKind
import com.memcard.android.domain.model.AccessLayer
import com.memcard.android.domain.model.SyncStateBadge

@Composable
fun PrimaryLimeButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
) {
    Button(
        onClick = onClick,
        enabled = enabled,
        modifier = modifier
            .fillMaxWidth()
            .height(48.dp),
        shape = RoundedCornerShape(14.dp),
        colors = ButtonDefaults.buttonColors(
            containerColor = MemCardTokens.ElectricLime,
            contentColor = MemCardTokens.TextOnLime,
            disabledContainerColor = MemCardTokens.BorderDark,
            disabledContentColor = MemCardTokens.TextMutedDark,
        ),
        contentPadding = PaddingValues(horizontal = 18.dp),
    ) {
        Text(text, style = MaterialTheme.typography.labelLarge)
    }
}

@Composable
fun SecondaryNeutralButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
) {
    OutlinedButton(
        onClick = onClick,
        enabled = enabled,
        modifier = modifier
            .fillMaxWidth()
            .height(48.dp),
        shape = RoundedCornerShape(14.dp),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline),
        colors = ButtonDefaults.outlinedButtonColors(
            containerColor = MemCardTokens.ElevatedDark,
            contentColor = MaterialTheme.colorScheme.onSurface,
        ),
        contentPadding = PaddingValues(horizontal = 18.dp),
    ) {
        Text(text, style = MaterialTheme.typography.labelLarge)
    }
}

@Composable
fun StatusBadge(
    state: SyncStateBadge,
    overrideLabel: String? = null,
    modifier: Modifier = Modifier,
) {
    val (bg, fg, bd, icon) = when (state) {
        SyncStateBadge.SYNCED -> Quad(MemCardTokens.SurfaceSuccess, MemCardTokens.TextSuccess, MemCardTokens.BorderSuccess, Icons.Default.Check)
        SyncStateBadge.PUSH_NEEDED -> Quad(MemCardTokens.SurfaceWarning, MemCardTokens.StatusWarning, MemCardTokens.BorderWarning, Icons.Default.ArrowUpward)
        SyncStateBadge.PULL_NEEDED -> Quad(MemCardTokens.SurfaceInfo, MemCardTokens.TextInfo, MemCardTokens.BorderInfo, Icons.Default.ArrowDownward)
        SyncStateBadge.CONFLICT -> Quad(MemCardTokens.SurfaceError, MemCardTokens.StatusDanger, MemCardTokens.BorderDanger, Icons.Default.Warning)
        SyncStateBadge.CLOUD_ONLY, SyncStateBadge.BLOCKED_ROOT -> Quad(MemCardTokens.ElevatedDark, MemCardTokens.TextSecondaryDark, MemCardTokens.BorderDark, Icons.Default.Cloud)
    }
    CompactPill(overrideLabel ?: state.label, bg, fg, bd, icon, modifier)
}

@Composable
fun LayerChip(layer: AccessLayer, modifier: Modifier = Modifier) {
    val (bg, fg, bd, icon) = when (layer) {
        AccessLayer.PUBLIC, AccessLayer.SAF -> Quad(MemCardTokens.ElevatedDark, MemCardTokens.TextSecondaryDark, MemCardTokens.BorderDark, null)
        AccessLayer.SHIZUKU -> Quad(MemCardTokens.SurfaceInfo, MemCardTokens.TextInfo, MemCardTokens.BorderInfo, Icons.Default.Security)
        AccessLayer.ROOT -> Quad(MemCardTokens.SurfaceWarning, MemCardTokens.StatusWarning, MemCardTokens.BorderWarning, Icons.Default.Warning)
    }
    CompactPill(layer.label, bg, fg, bd, icon, modifier)
}

@Composable
fun CompactPill(
    label: String,
    background: Color,
    foreground: Color,
    border: Color,
    icon: ImageVector? = null,
    modifier: Modifier = Modifier,
) {
    Row(
        modifier = modifier
            .clip(RoundedCornerShape(999.dp))
            .background(background)
            .border(1.dp, border, RoundedCornerShape(999.dp))
            .padding(horizontal = 8.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        if (icon != null) {
            Icon(icon, contentDescription = null, tint = foreground, modifier = Modifier.size(12.dp))
        }
        Text(label, color = foreground, style = MaterialTheme.typography.labelSmall)
    }
}

@Composable
fun BrandMark(sizeDp: Int = 28) {
    Box(
        modifier = Modifier
            .size(sizeDp.dp)
            .clip(RoundedCornerShape((sizeDp / 4).dp))
            .background(MemCardTokens.ElectricLime),
        contentAlignment = Alignment.Center,
    ) {
        Box(
            modifier = Modifier
                .size(width = (sizeDp * 0.5).dp, height = (sizeDp * 0.61).dp)
                .clip(RoundedCornerShape((sizeDp * 0.1).dp))
                .background(MemCardTokens.TextOnLime),
        ) {
            Box(
                modifier = Modifier
                    .padding(top = (sizeDp * 0.09).dp, start = (sizeDp * 0.09).dp, end = (sizeDp * 0.09).dp)
                    .fillMaxWidth()
                    .height((sizeDp * 0.16).dp)
                    .clip(RoundedCornerShape(2.dp))
                    .background(MemCardTokens.ElectricLime),
            )
        }
    }
}

data class NavTabItem(
    val route: String,
    val label: String,
    val selectedIcon: ImageVector,
    val unselectedIcon: ImageVector,
)

val MemCardTabs = listOf(
    NavTabItem("home", "Início", Icons.Filled.Home, Icons.Outlined.Home),
    NavTabItem("games", "Jogos", Icons.Filled.Gamepad, Icons.Outlined.Gamepad),
    NavTabItem("conflicts", "Conflitos", Icons.Filled.Warning, Icons.Outlined.WarningAmber),
    NavTabItem("settings", "Configurações", Icons.Filled.Settings, Icons.Outlined.Settings),
)

@Composable
fun MemCardNavBar(
    currentRoute: String,
    openConflictsCount: Int,
    onNavigate: (String) -> Unit,
) {
    NavigationBar(
        containerColor = MemCardTokens.NavBarDark,
        tonalElevation = 0.dp,
        modifier = Modifier.border(BorderStroke(1.dp, MemCardTokens.BorderSubtleDark)),
    ) {
        MemCardTabs.forEach { tab ->
            val selected = currentRoute == tab.route
            NavigationBarItem(
                selected = selected,
                onClick = { onNavigate(tab.route) },
                icon = {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            imageVector = if (selected) tab.selectedIcon else tab.unselectedIcon,
                            contentDescription = tab.label,
                            modifier = Modifier.size(20.dp),
                        )
                        if (tab.route == "conflicts" && openConflictsCount > 0) {
                            Spacer(Modifier.width(3.dp))
                            Box(
                                modifier = Modifier
                                    .size(16.dp)
                                    .clip(CircleShape)
                                    .background(MemCardTokens.StatusDanger),
                                contentAlignment = Alignment.Center,
                            ) {
                                Text(
                                    openConflictsCount.coerceAtMost(99).toString(),
                                    color = Color(0xFF181014),
                                    fontSize = 9.sp,
                                    fontWeight = FontWeight.Bold,
                                )
                            }
                        }
                    }
                },
                label = {
                    Text(
                        tab.label,
                        fontSize = 11.sp,
                        fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                        maxLines = 1,
                    )
                },
                colors = NavigationBarItemDefaults.colors(
                    selectedIconColor = MemCardTokens.ElectricLime,
                    selectedTextColor = MemCardTokens.ElectricLime,
                    indicatorColor = MemCardTokens.LimeContainer,
                    unselectedIconColor = MemCardTokens.TextMutedDark,
                    unselectedTextColor = MemCardTokens.TextMutedDark,
                ),
            )
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SafetyConfirmBottomSheet(
    title: String,
    description: String,
    backupSlotNote: String,
    confirmLabel: String,
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
) {
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = sheetState,
        containerColor = MemCardTokens.ElevatedDark,
        dragHandle = {
            Box(
                modifier = Modifier
                    .padding(vertical = 10.dp)
                    .size(width = 38.dp, height = 4.dp)
                    .clip(RoundedCornerShape(999.dp))
                    .background(Color(0xFF525866)),
            )
        },
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .padding(bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text(title, style = MaterialTheme.typography.titleLarge, color = MemCardTokens.TextPrimaryDark)
            Text(description, style = MaterialTheme.typography.bodyMedium, color = MemCardTokens.TextSecondaryDark)
            Surface(
                color = MemCardTokens.SurfaceSuccess,
                shape = RoundedCornerShape(12.dp),
                border = BorderStroke(1.dp, MemCardTokens.BorderSuccess),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(
                    modifier = Modifier.padding(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Icon(Icons.Default.Shield, contentDescription = null, tint = MemCardTokens.StatusOk, modifier = Modifier.size(16.dp))
                    Text(backupSlotNote, color = MemCardTokens.TextSuccess, style = MaterialTheme.typography.bodyMedium)
                }
            }
            PrimaryLimeButton(confirmLabel, onClick = onConfirm)
            SecondaryNeutralButton("Cancelar", onClick = onDismiss)
        }
    }
}

private data class Quad<A, B, C, D>(val first: A, val second: B, val third: C, val fourth: D)

@Composable
fun GameCoverThumb(
    remoteGameId: Long?,
    title: String,
    sizeDp: Int = 46,
    cornerDp: Int = 12,
    fallbackColor: Color = Color(0xFF334155),
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val app = remember(context) { context.applicationContext as? MemCardApp }
    var imageBitmap by remember(remoteGameId) { mutableStateOf<ImageBitmap?>(null) }

    LaunchedEffect(remoteGameId) {
        if (remoteGameId == null || app == null) {
            imageBitmap = null
            return@LaunchedEffect
        }
        val bmp = app.mediaCacheManager.loadBitmap(MediaKind.COVER, remoteGameId, maxDimensionPx = 256)
        imageBitmap = bmp?.asImageBitmap()
    }

    Box(
        modifier = modifier
            .size(sizeDp.dp)
            .clip(RoundedCornerShape(cornerDp.dp))
            .background(fallbackColor),
        contentAlignment = Alignment.Center,
    ) {
        val img = imageBitmap
        if (img != null) {
            Image(
                bitmap = img,
                contentDescription = title,
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize(),
            )
        } else {
            Text(
                text = title.take(2).uppercase(),
                color = MemCardTokens.TextPrimaryDark,
                style = if (sizeDp >= 54) MaterialTheme.typography.titleLarge else MaterialTheme.typography.labelMedium,
                fontWeight = FontWeight.Bold,
            )
        }
    }
}
