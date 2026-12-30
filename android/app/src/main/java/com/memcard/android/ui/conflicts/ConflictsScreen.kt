package com.memcard.android.ui.conflicts

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.Shield
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.memcard.android.MemCardApp
import com.memcard.android.data.db.CachedConflictEntity
import com.memcard.android.domain.model.ConflictResolutionAction
import com.memcard.android.domain.model.SyncStateBadge
import com.memcard.android.ui.theme.CompactPill
import com.memcard.android.ui.theme.MemCardThemeColors
import com.memcard.android.ui.theme.MemCardTokens
import com.memcard.android.ui.theme.PrimaryLimeButton
import com.memcard.android.ui.theme.SafetyConfirmBottomSheet
import com.memcard.android.ui.theme.SecondaryNeutralButton
import com.memcard.android.ui.theme.StatusBadge
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Tela 06 · Conflitos (cards empilhados verticalmente em 390dp — Q27). */
@Composable
fun ConflictsScreen() {
    val c = MemCardThemeColors
    val context = LocalContext.current
    val app = context.applicationContext as MemCardApp
    val scope = rememberCoroutineScope()

    val conflicts by app.database.cachedConflictDao().observeOpen().collectAsState(initial = emptyList())
    val queue by app.database.syncQueueDao().observeAll().collectAsState(initial = emptyList())
    val games by app.database.monitoredGameDao().observeAll().collectAsState(initial = emptyList())
    val titles = games.associate { it.id to it.title }
    var selectedId by remember { mutableStateOf<Long?>(null) }
    var feedback by remember { mutableStateOf<String?>(null) }
    var showCloudConfirm by remember { mutableStateOf<CachedConflictEntity?>(null) }

    val active = conflicts.firstOrNull { it.id == selectedId } ?: conflicts.firstOrNull()
    val fmt = remember { SimpleDateFormat("dd MMM, HH:mm", Locale("pt", "BR")) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(c.Window)
            .padding(horizontal = 16.dp),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(top = 12.dp, bottom = 10.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("Pendências", style = MaterialTheme.typography.headlineMedium, color = c.TextPrimary)
            if (conflicts.isNotEmpty()) {
                StatusBadge(SyncStateBadge.CONFLICT, "${conflicts.size} aberto(s)")
            }
        }

        if (queue.isNotEmpty()) {
            Text("Aguardando sincronização · ${queue.size}", color = c.TextPrimary)
            LazyColumn(modifier = Modifier.fillMaxWidth().heightIn(max = 120.dp)) {
                items(queue.size) { index ->
                    val task = queue[index]
                    Text(
                        "${titles[task.gameId] ?: "Jogo"} · ${task.reason}",
                        modifier = Modifier.padding(vertical = 6.dp),
                        color = c.TextSecondary,
                    )
                }
            }
        }

        if (active == null) {
            Surface(
                color = c.Panel,
                shape = RoundedCornerShape(16.dp),
                border = BorderStroke(1.dp, c.Border),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text(
                    feedback ?: "Nenhum conflito aberto.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = c.TextSecondary,
                    modifier = Modifier.padding(18.dp),
                )
            }
            return@Column
        }

        LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(conflicts, key = { it.id }) { item ->
                val sel = item.id == active.id
                Surface(
                    color = if (sel) c.SurfaceError else c.Panel,
                    shape = RoundedCornerShape(999.dp),
                    border = BorderStroke(1.dp, if (sel) c.StatusDanger else c.Border),
                    modifier = Modifier.clickable { selectedId = item.id },
                ) {
                    Text(
                        item.gameTitle,
                        color = if (sel) c.TextPrimary else c.TextSecondary,
                        style = MaterialTheme.typography.labelMedium,
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                    )
                }
            }
        }

        val cloudNewer = active.remoteModifiedAtMs >= active.localModifiedAtMs

        LazyColumn(
            modifier = Modifier
                .weight(1f)
                .padding(vertical = 12.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            item {
                Surface(
                    color = c.SurfaceError,
                    shape = RoundedCornerShape(12.dp),
                    border = BorderStroke(1.dp, c.BorderDanger),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Row(
                        modifier = Modifier.padding(12.dp),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(Icons.Default.Warning, contentDescription = null, tint = c.StatusDanger, modifier = Modifier.size(18.dp))
                        Text(
                            "Dois aparelhos alteraram este save. Escolha qual versão manter — nada foi sobrescrito.",
                            color = c.TextPrimary,
                            style = MaterialTheme.typography.labelMedium,
                        )
                    }
                }
            }

            item {
                ComparisonCard(
                    title = "Nuvem",
                    device = active.remoteDeviceName,
                    whenText = if (active.remoteModifiedAtMs > 0) fmt.format(Date(active.remoteModifiedAtMs)) else "Remoto",
                    sizeText = "${active.remoteSizeBytes / 1024} KB · ${active.remoteFileCount} arq.",
                    hash = active.remoteSha256.removePrefix("set:"),
                    isNewer = cloudNewer,
                    context = context,
                )
            }

            item {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    HorizontalDivider(modifier = Modifier.weight(1f), color = c.Border)
                    CompactPill("VS", c.Elevated, c.TextSecondary, c.Border)
                    HorizontalDivider(modifier = Modifier.weight(1f), color = c.Border)
                }
            }

            item {
                ComparisonCard(
                    title = "Este Android",
                    device = active.localDeviceName,
                    whenText = if (active.localModifiedAtMs > 0) fmt.format(Date(active.localModifiedAtMs)) else "Local",
                    sizeText = "${active.localSizeBytes / 1024} KB · ${active.localFileCount} arq.",
                    hash = active.localSha256,
                    isNewer = !cloudNewer,
                    context = context,
                )
            }

            item {
                Surface(
                    color = c.SurfaceSuccess,
                    shape = RoundedCornerShape(10.dp),
                    border = BorderStroke(1.dp, c.BorderSuccess),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Row(
                        modifier = Modifier.padding(10.dp),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(Icons.Default.Shield, contentDescription = null, tint = c.StatusOk, modifier = Modifier.size(16.dp))
                        Text(
                            "Um backup local (slot 1/5) será criado automaticamente antes de substituir.",
                            color = c.TextSuccess,
                            style = MaterialTheme.typography.labelSmall,
                        )
                    }
                }
            }

            if (feedback != null) {
                item { Text(feedback!!, color = c.TextInfo, style = MaterialTheme.typography.labelMedium) }
            }
        }

        Column(
            modifier = Modifier.padding(bottom = 12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            PrimaryLimeButton("Continuar de ${active.remoteDeviceName.ifBlank { "outro aparelho" }}", onClick = { showCloudConfirm = active })
            SecondaryNeutralButton("Continuar deste Android", onClick = {
                scope.launch {
                    feedback = app.syncEngine.resolveConflict(active, ConflictResolutionAction.KeepLocal).message
                }
            })
            if (!active.remoteSha256.startsWith("set:")) TextButton(onClick = {
                scope.launch {
                    feedback = app.syncEngine.resolveConflict(active, ConflictResolutionAction.DownloadCopy).message
                }
            }) {
                Text("Baixar cópia para testar (Downloads)", color = c.TextInfo)
            }
        }
    }

    showCloudConfirm?.let { conflict ->
        SafetyConfirmBottomSheet(
            title = "Substituir save local?",
            description = "A versão da nuvem (${conflict.remoteDeviceName}) substituirá o save atual de ${conflict.gameTitle} neste Android.",
            backupSlotNote = "Antes da troca, o MemCard salva uma cópia do progresso local disponível.",
            confirmLabel = "Usar versão da nuvem",
            onConfirm = {
                showCloudConfirm = null
                scope.launch {
                    feedback = app.syncEngine.resolveConflict(conflict, ConflictResolutionAction.UseCloud).message
                }
            },
            onDismiss = { showCloudConfirm = null },
        )
    }
}

@Composable
private fun ComparisonCard(
    title: String,
    device: String,
    whenText: String,
    sizeText: String,
    hash: String,
    isNewer: Boolean,
    context: Context,
) {
    val c = MemCardThemeColors
    Surface(
        color = c.Panel,
        shape = RoundedCornerShape(16.dp),
        border = BorderStroke(if (isNewer) 1.5.dp else 1.dp, if (isNewer) c.ElectricLime else c.Border),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Column {
                    Text(title, style = MaterialTheme.typography.titleMedium, color = c.TextPrimary)
                    Text(device, style = MaterialTheme.typography.labelMedium, color = c.TextSecondary)
                }
                if (isNewer) {
                    CompactPill("Mais recente", c.ElectricLime, c.TextOnLime, c.ElectricLime)
                }
            }
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(whenText, style = MaterialTheme.typography.labelMedium, color = c.TextPrimary)
                Text(sizeText, fontFamily = MemCardTokens.MonoFontFamily, style = MaterialTheme.typography.labelMedium, color = c.TextSecondary)
            }
            Surface(color = c.Elevated, shape = RoundedCornerShape(8.dp), modifier = Modifier.fillMaxWidth()) {
                Row(
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        "Identificador  ${hash.take(16)}…",
                        fontFamily = MemCardTokens.MonoFontFamily,
                        style = MaterialTheme.typography.labelSmall,
                        color = c.TextSecondary,
                    )
                    Spacer(Modifier.weight(1f))
                    IconButton(
                        onClick = {
                            val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                            cm.setPrimaryClip(ClipData.newPlainText("Identificador", hash))
                        },
                        modifier = Modifier.size(28.dp),
                    ) {
                        Icon(Icons.Default.ContentCopy, contentDescription = "Copiar identificador", tint = c.TextSecondary, modifier = Modifier.size(14.dp))
                    }
                }
            }
        }
    }
}
