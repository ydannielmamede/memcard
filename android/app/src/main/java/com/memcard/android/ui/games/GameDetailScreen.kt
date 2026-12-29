package com.memcard.android.ui.games

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.PushPin
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.memcard.android.MemCardApp
import com.memcard.android.automation.GameWrapperShortcutActivity
import com.memcard.android.data.db.LocalSafetyBackupEntity
import com.memcard.android.data.media.MediaKind
import com.memcard.android.domain.model.AccessLayer
import com.memcard.android.domain.model.SyncStateBadge
import com.memcard.android.ui.theme.GameCoverThumb
import com.memcard.android.ui.theme.LayerChip
import com.memcard.android.ui.theme.MemCardTokens
import com.memcard.android.ui.theme.PrimaryLimeButton
import com.memcard.android.ui.theme.SafetyConfirmBottomSheet
import com.memcard.android.ui.theme.StatusBadge
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Tela 04 · Detalhe do Jogo (espelhando Figma 164:152). */
@Composable
fun GameDetailScreen(
    gameId: Long,
    onBack: () -> Unit,
    onOpenTimeline: (Long) -> Unit,
) {
    val context = LocalContext.current
    val app = context.applicationContext as MemCardApp
    val scope = rememberCoroutineScope()

    val game by app.database.monitoredGameDao().observeById(gameId).collectAsState(initial = null)
    val backups by app.database.localSafetyBackupDao().observeForGame(gameId).collectAsState(initial = emptyList())
    var feedback by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var pendingRestore by remember { mutableStateOf<LocalSafetyBackupEntity?>(null) }
    var showPullConfirm by remember { mutableStateOf(false) }
    var bannerBitmap by remember(gameId) { mutableStateOf<ImageBitmap?>(null) }
    var resolvedRemoteId by remember(gameId) { mutableStateOf<Long?>(null) }
    var remoteVersionCount by remember(gameId) { mutableStateOf<Int?>(null) }

    val g = game ?: return
    val state = runCatching { SyncStateBadge.valueOf(g.lastKnownStatus) }.getOrDefault(SyncStateBadge.CLOUD_ONLY)
    val layer = runCatching { AccessLayer.valueOf(g.accessLayer) }.getOrDefault(AccessLayer.PUBLIC)
    val fmt = remember { SimpleDateFormat("dd MMM, HH:mm", Locale("pt", "BR")) }

    LaunchedEffect(g.id, g.remoteGameId) {
        val rid = app.cloudCatalogRepository.resolveRemoteGameId(g)
        resolvedRemoteId = rid
        if (rid != null) {
            val bmp = app.mediaCacheManager.loadBitmap(MediaKind.BANNER, rid, maxDimensionPx = 960)
            bannerBitmap = bmp?.asImageBitmap()
            val srv = app.secretStore.getServerUrl()
            val tok = app.secretStore.getApiToken()
            if (!srv.isNullOrBlank() && !tok.isNullOrBlank()) {
                remoteVersionCount = app.apiClient.fetchGameDetail(srv, tok, rid)?.versions?.size
            }
        }
    }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(MemCardTokens.WindowDark)
            .padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        item {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = onBack) {
                    Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Voltar", tint = MemCardTokens.TextPrimaryDark)
                }
                Text("Jogos", style = MaterialTheme.typography.titleMedium, color = MemCardTokens.TextPrimaryDark)
            }
        }

        // Banner (Fase 2) + Hero compacto
        bannerBitmap?.let { banner ->
            item {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(140.dp)
                        .clip(RoundedCornerShape(16.dp)),
                ) {
                    Image(
                        bitmap = banner,
                        contentDescription = g.title,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize(),
                    )
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .background(
                                Brush.verticalGradient(
                                    colors = listOf(Color.Transparent, MemCardTokens.WindowDark.copy(alpha = 0.85f)),
                                ),
                            ),
                    )
                }
            }
        }

        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(14.dp),
            ) {
                GameCoverThumb(
                    remoteGameId = resolvedRemoteId ?: g.remoteGameId,
                    title = g.title,
                    sizeDp = 58,
                    cornerDp = 14,
                    fallbackColor = Color(0xFF4F46E5),
                )
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(g.title, style = MaterialTheme.typography.titleLarge, color = MemCardTokens.TextPrimaryDark)
                    Text("${g.category} · /${g.remoteTargetPath}", color = MemCardTokens.TextSecondaryDark, style = MaterialTheme.typography.labelMedium)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        LayerChip(layer)
                        StatusBadge(state)
                    }
                }
            }
        }

        // Cartão Este Android × Servidor
        item {
            Surface(
                color = MemCardTokens.PanelDark,
                shape = RoundedCornerShape(16.dp),
                border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("Este Android × Servidor", style = MaterialTheme.typography.titleMedium, color = MemCardTokens.TextPrimaryDark)
                        Text(
                            g.lastSyncedAt?.let { fmt.format(Date(it)) } ?: "Nunca sincronizado",
                            style = MaterialTheme.typography.labelSmall,
                            color = MemCardTokens.TextMutedDark,
                        )
                    }
                    Surface(
                        color = MemCardTokens.ElevatedDark,
                        shape = RoundedCornerShape(12.dp),
                        border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text("Este Android", style = MaterialTheme.typography.labelMedium, color = MemCardTokens.TextPrimaryDark, fontWeight = FontWeight.SemiBold)
                            Text(g.rootPath, fontFamily = MemCardTokens.MonoFontFamily, style = MaterialTheme.typography.labelSmall, color = MemCardTokens.TextSecondaryDark)
                        }
                    }
                    Surface(
                        color = MemCardTokens.ElevatedDark,
                        shape = RoundedCornerShape(12.dp),
                        border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text("Servidor · /${g.serverBucket}/", style = MaterialTheme.typography.labelMedium, color = MemCardTokens.TextSecondaryDark, fontWeight = FontWeight.SemiBold)
                            Text(g.remoteTargetPath, fontFamily = MemCardTokens.MonoFontFamily, style = MaterialTheme.typography.labelSmall, color = MemCardTokens.TextMutedDark)
                        }
                    }
                    PrimaryLimeButton(
                        text = if (busy) "Sincronizando…" else "Sincronizar agora",
                        enabled = !busy,
                        onClick = {
                            busy = true
                            scope.launch {
                                val res = app.syncEngine.syncGame(g)
                                feedback = res.message
                                busy = false
                            }
                        },
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                        OutlinedButton(
                            onClick = {
                                busy = true
                                scope.launch {
                                    feedback = app.syncEngine.syncGame(g, forceDirection = "push").message
                                    busy = false
                                }
                            },
                            enabled = !busy,
                            modifier = Modifier.weight(1f),
                            shape = RoundedCornerShape(12.dp),
                        ) { Text("Enviar (Push)") }
                        OutlinedButton(
                            onClick = { showPullConfirm = true },
                            enabled = !busy,
                            modifier = Modifier.weight(1f),
                            shape = RoundedCornerShape(12.dp),
                        ) { Text("Baixar (Pull)") }
                    }
                    if (feedback != null) {
                        Text(feedback!!, style = MaterialTheme.typography.labelMedium, color = MemCardTokens.TextSuccess)
                    }
                    HorizontalDivider(color = MemCardTokens.BorderSubtleDark)
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column {
                            Text("Auto sync", style = MaterialTheme.typography.bodyLarge, color = MemCardTokens.TextPrimaryDark, fontWeight = FontWeight.SemiBold)
                            Text("Sincronizar ao abrir e fechar o jogo", style = MaterialTheme.typography.labelSmall, color = MemCardTokens.TextMutedDark)
                        }
                        Switch(
                            checked = g.syncMode == "AUTO",
                            onCheckedChange = { isAuto ->
                                scope.launch {
                                    val mode = if (isAuto) "AUTO" else "MANUAL"
                                    app.database.monitoredGameDao().update(g.copy(syncMode = mode))
                                    app.sessionCoordinator.syncWatchedUids(true)
                                }
                            },
                            colors = SwitchDefaults.colors(
                                checkedTrackColor = MemCardTokens.ElectricLime,
                                checkedThumbColor = MemCardTokens.TextOnLime,
                            ),
                        )
                    }
                }
            }
        }

        // Atalho da Tela Inicial
        if (!g.packageName.isNullOrBlank()) {
            item {
                Surface(
                    color = MemCardTokens.PanelDark,
                    shape = RoundedCornerShape(14.dp),
                    border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Row(
                        modifier = Modifier.padding(14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text("Abrir via MemCard", style = MaterialTheme.typography.bodyMedium, color = MemCardTokens.TextPrimaryDark, fontWeight = FontWeight.SemiBold)
                            Text("Baixa o save novo antes de iniciar o jogo.", style = MaterialTheme.typography.labelSmall, color = MemCardTokens.TextMutedDark)
                        }
                        OutlinedButton(
                            onClick = { GameWrapperShortcutActivity.requestPinShortcut(context, g.id, g.title, g.packageName) },
                            shape = RoundedCornerShape(10.dp),
                        ) { Text("Criar atalho") }
                    }
                }
            }
        }

        // Ring-buffer 5 backups locais offline
        item {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text("Backups locais offline", style = MaterialTheme.typography.titleMedium, color = MemCardTokens.TextPrimaryDark)
                Text("${backups.size} / 5 slots", fontFamily = MemCardTokens.MonoFontFamily, style = MaterialTheme.typography.labelMedium, color = MemCardTokens.TextSuccess)
            }
        }
        item {
            Surface(
                color = MemCardTokens.PanelDark,
                shape = RoundedCornerShape(14.dp),
                border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                modifier = Modifier.fillMaxWidth(),
            ) {
                if (backups.isEmpty()) {
                    Text(
                        "Os últimos 5 snapshots locais serão salvos automaticamente antes de qualquer Pull ou resolução de conflito.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MemCardTokens.TextSecondaryDark,
                        modifier = Modifier.padding(14.dp),
                    )
                } else {
                    Column {
                        backups.forEachIndexed { idx, bk ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(horizontal = 14.dp, vertical = 11.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.SpaceBetween,
                            ) {
                                Column {
                                    Text("Slot ${idx + 1} · ${fmt.format(Date(bk.createdAt))}", style = MaterialTheme.typography.bodyMedium, color = MemCardTokens.TextPrimaryDark)
                                    Text("${bk.trigger} · ${bk.sizeBytes / 1024} KB", style = MaterialTheme.typography.labelSmall, color = MemCardTokens.TextMutedDark)
                                }
                                OutlinedButton(onClick = { pendingRestore = bk }, shape = RoundedCornerShape(8.dp)) {
                                    Text("Restaurar")
                                }
                            }
                            if (idx < backups.lastIndex) HorizontalDivider(color = MemCardTokens.BorderSubtleDark)
                        }
                    }
                }
            }
        }

        // Timeline completa na nuvem (Fase 2)
        item {
            Surface(
                color = MemCardTokens.SurfacePinned,
                shape = RoundedCornerShape(14.dp),
                border = BorderStroke(1.dp, MemCardTokens.BorderPinned),
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 24.dp)
                    .clickable { onOpenTimeline(g.id) },
            ) {
                Row(
                    modifier = Modifier.padding(14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Icon(Icons.Default.PushPin, contentDescription = null, tint = MemCardTokens.TextPinned, modifier = Modifier.size(16.dp))
                    Column(modifier = Modifier.weight(1f)) {
                        Text("Timeline completa na nuvem", color = MemCardTokens.TextPinned, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
                        val countLabel = remoteVersionCount?.let { "$it versão(ões) · " }.orEmpty()
                        Text(
                            "${countLabel}Ver histórico, fixar versões, notas e restaurar",
                            color = Color(0xFFA78BFA),
                            style = MaterialTheme.typography.labelSmall,
                        )
                    }
                    Icon(Icons.Default.ChevronRight, contentDescription = null, tint = MemCardTokens.TextPinned)
                }
            }
        }
    }

    if (showPullConfirm) {
        SafetyConfirmBottomSheet(
            title = "Substituir save local?",
            description = "A versão mais recente na nuvem substituirá os arquivos de ${g.title} neste Android.",
            backupSlotNote = "Backup local salvo automaticamente no slot ${(backups.size % 5) + 1}/5 antes da troca.",
            confirmLabel = "Usar versão da nuvem",
            onConfirm = {
                showPullConfirm = false
                busy = true
                scope.launch {
                    feedback = app.syncEngine.syncGame(g, forceDirection = "pull").message
                    busy = false
                }
            },
            onDismiss = { showPullConfirm = false },
        )
    }

    pendingRestore?.let { bk ->
        SafetyConfirmBottomSheet(
            title = "Restaurar backup offline?",
            description = "Os arquivos atuais de ${g.title} serão substituídos pelo snapshot de ${fmt.format(Date(bk.createdAt))}.",
            backupSlotNote = "Restauração 100% local — funciona sem conexão com o servidor.",
            confirmLabel = "Restaurar snapshot",
            onConfirm = {
                val target = bk
                pendingRestore = null
                busy = true
                scope.launch {
                    feedback = app.syncEngine.restoreLocalBackup(g, target).message
                    busy = false
                }
            },
            onDismiss = { pendingRestore = null },
        )
    }
}
