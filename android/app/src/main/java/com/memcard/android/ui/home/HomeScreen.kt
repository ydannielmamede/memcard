package com.memcard.android.ui.home

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Security
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.memcard.android.MemCardApp
import com.memcard.android.automation.DataSyncForegroundService
import com.memcard.android.domain.model.SyncStateBadge
import com.memcard.android.shizuku.ShizukuState
import com.memcard.android.ui.theme.BrandMark
import com.memcard.android.ui.theme.CompactPill
import com.memcard.android.ui.theme.MemCardTokens
import com.memcard.android.ui.theme.PrimaryLimeButton
import com.memcard.android.ui.theme.StatusBadge
import kotlinx.coroutines.launch

/** Tela 02 · Início (espelhando Figma 163:67). */
@Composable
fun HomeScreen(
    onOpenConflicts: () -> Unit,
    onOpenGame: (Long) -> Unit,
) {
    val context = LocalContext.current
    val app = context.applicationContext as MemCardApp
    val scope = rememberCoroutineScope()

    val shizukuState by app.shizukuBridge.state.collectAsState()
    val openConflicts by app.database.cachedConflictDao().observeOpenCount().collectAsState(initial = 0)
    val queueCount by app.database.syncQueueDao().observeCount().collectAsState(initial = 0)
    val recentLogs by app.database.syncAuditLogDao().observeRecent(6).collectAsState(initial = emptyList())
    val games by app.database.monitoredGameDao().observeAll().collectAsState(initial = emptyList())

    var serverOnline by remember { mutableStateOf<Boolean?>(null) }
    var latencyMs by remember { mutableStateOf(0L) }
    val serverHost = remember {
        app.secretStore.getServerUrl()?.removePrefix("https://")?.removePrefix("http://") ?: "desconectado"
    }

    LaunchedEffect(Unit) {
        scope.launch {
            val srv = app.secretStore.getServerUrl() ?: return@launch
            val tok = app.secretStore.getApiToken() ?: return@launch
            val h = app.apiClient.checkHealth(srv, tok)
            serverOnline = h.online
            latencyMs = h.latencyMs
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
                    .padding(top = 12.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    BrandMark(28)
                    Text("Início", style = MaterialTheme.typography.headlineMedium, color = MemCardTokens.TextPrimaryDark)
                }
                CompactPill(
                    label = serverHost,
                    background = MemCardTokens.PanelDark,
                    foreground = MemCardTokens.TextSecondaryDark,
                    border = MemCardTokens.BorderDark,
                )
            }
        }

        // Card Saúde & Camadas
        item {
            Surface(
                color = MemCardTokens.PanelDark,
                shape = RoundedCornerShape(16.dp),
                border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text("Servidor pessoal", style = MaterialTheme.typography.labelMedium, color = MemCardTokens.TextMutedDark)
                            Text(
                                when (serverOnline) {
                                    true -> "Conectado · ${latencyMs} ms"
                                    false -> "Sem conexão"
                                    null -> "Verificando…"
                                },
                                style = MaterialTheme.typography.titleMedium,
                                color = MemCardTokens.TextPrimaryDark,
                            )
                        }
                        StatusBadge(
                            state = if (serverOnline == false) SyncStateBadge.CONFLICT else SyncStateBadge.SYNCED,
                            overrideLabel = if (serverOnline == false) "Offline" else "Online",
                        )
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        val shzActive = shizukuState == ShizukuState.BOUND_SHELL || shizukuState == ShizukuState.BOUND_ROOT
                        CompactPill(
                            label = if (shzActive) "Shizuku ativo" else "Sem Shizuku",
                            background = if (shzActive) MemCardTokens.SurfaceInfo else MemCardTokens.ElevatedDark,
                            foreground = if (shzActive) MemCardTokens.TextInfo else MemCardTokens.TextMutedDark,
                            border = if (shzActive) MemCardTokens.BorderInfo else MemCardTokens.BorderDark,
                            icon = Icons.Default.Security,
                        )
                        CompactPill(
                            label = "Público",
                            background = MemCardTokens.ElevatedDark,
                            foreground = MemCardTokens.TextSecondaryDark,
                            border = MemCardTokens.BorderDark,
                            icon = Icons.Default.Folder,
                        )
                        CompactPill(
                            label = if (shizukuState == ShizukuState.BOUND_ROOT) "Root" else "Sem Root",
                            background = MemCardTokens.ElevatedDark,
                            foreground = if (shizukuState == ShizukuState.BOUND_ROOT) MemCardTokens.StatusWarning else MemCardTokens.TextMutedDark,
                            border = MemCardTokens.BorderDark,
                        )
                    }
                    HorizontalDivider(color = MemCardTokens.BorderSubtleDark)
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("Limite móvel 10 MB", style = MaterialTheme.typography.labelMedium, color = MemCardTokens.TextSecondaryDark)
                        Text("Fila offline: $queueCount", style = MaterialTheme.typography.labelMedium, color = if (queueCount > 0) MemCardTokens.StatusWarning else MemCardTokens.TextMutedDark)
                    }
                }
            }
        }

        // Banner condicional de conflitos
        if (openConflicts > 0) {
            item {
                Surface(
                    color = MemCardTokens.SurfaceError,
                    shape = RoundedCornerShape(14.dp),
                    border = BorderStroke(1.dp, MemCardTokens.BorderDanger),
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable(onClick = onOpenConflicts),
                ) {
                    Row(
                        modifier = Modifier.padding(14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Icon(Icons.Default.Warning, contentDescription = null, tint = MemCardTokens.StatusDanger, modifier = Modifier.size(18.dp))
                        Column(modifier = Modifier.weight(1f)) {
                            Text("$openConflicts conflito(s) aguardando decisão", color = MemCardTokens.StatusDanger, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
                            Text("Nenhum save foi sobrescrito.", color = Color(0xFFD9A4B0), style = MaterialTheme.typography.labelSmall)
                        }
                        Text("Revisar →", color = MemCardTokens.StatusDanger, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
        }

        // Único CTA Electric Lime da tela
        item {
            PrimaryLimeButton(
                text = "Sincronizar agora · ${games.size} jogo(s)",
                enabled = games.isNotEmpty(),
                onClick = { DataSyncForegroundService.startSyncAll(context) },
            )
        }

        // Atividade recente
        item {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text("Atividade recente", style = MaterialTheme.typography.titleMedium, color = MemCardTokens.TextPrimaryDark)
                Text("Histórico local", style = MaterialTheme.typography.labelMedium, color = MemCardTokens.TextMutedDark)
            }
        }

        item {
            Surface(
                color = MemCardTokens.PanelDark,
                shape = RoundedCornerShape(16.dp),
                border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                modifier = Modifier.fillMaxWidth(),
            ) {
                if (recentLogs.isEmpty()) {
                    Text(
                        "Nenhuma sincronização registrada ainda. Adicione um jogo na aba Jogos para começar.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MemCardTokens.TextSecondaryDark,
                        modifier = Modifier.padding(16.dp),
                    )
                } else {
                    Column {
                        recentLogs.forEachIndexed { idx, log ->
                            val badgeState = when (log.status) {
                                "conflict" -> SyncStateBadge.CONFLICT
                                "error" -> SyncStateBadge.PUSH_NEEDED
                                else -> if (log.action == "pull") SyncStateBadge.PULL_NEEDED else SyncStateBadge.SYNCED
                            }
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable(enabled = log.gameId != null) { log.gameId?.let(onOpenGame) }
                                    .padding(horizontal = 14.dp, vertical = 12.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(12.dp),
                            ) {
                                Box(
                                    modifier = Modifier
                                        .size(36.dp)
                                        .clip(RoundedCornerShape(10.dp))
                                        .background(Color(0xFF334155)),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    Text(
                                        log.gameTitle.take(2).uppercase(),
                                        color = MemCardTokens.TextPrimaryDark,
                                        style = MaterialTheme.typography.labelMedium,
                                        fontWeight = FontWeight.Bold,
                                    )
                                }
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(log.gameTitle, color = MemCardTokens.TextPrimaryDark, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
                                    Text(log.detail, color = MemCardTokens.TextSecondaryDark, style = MaterialTheme.typography.labelSmall, maxLines = 1)
                                }
                                StatusBadge(badgeState, log.action.replaceFirstChar { it.uppercase() })
                            }
                            if (idx < recentLogs.lastIndex) {
                                HorizontalDivider(color = MemCardTokens.BorderSubtleDark)
                            }
                        }
                    }
                }
            }
        }

        item {
            Text(
                "0 leituras durante jogos ativos · Modo invisível ativo",
                style = MaterialTheme.typography.labelSmall,
                color = MemCardTokens.TextMutedDark,
                textAlign = TextAlign.Center,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 16.dp),
            )
        }
    }
}
