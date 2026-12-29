package com.memcard.android.ui.games

import android.os.Environment
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.CloudOff
import androidx.compose.material.icons.filled.Download
import androidx.compose.material.icons.filled.PushPin
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Restore
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.memcard.android.MemCardApp
import com.memcard.android.data.network.RemoteVersionItem
import com.memcard.android.domain.usecase.RemoteGameMatcher
import com.memcard.android.ui.theme.CompactPill
import com.memcard.android.ui.theme.MemCardTokens
import com.memcard.android.ui.theme.PrimaryLimeButton
import com.memcard.android.ui.theme.SafetyConfirmBottomSheet
import com.memcard.android.ui.theme.SecondaryNeutralButton
import kotlinx.coroutines.launch
import java.io.File
import java.text.SimpleDateFormat
import java.time.Instant
import java.util.Date
import java.util.Locale

/** Tela de Timeline completa na nuvem (Fase 2: Pin, notas, restaurar e baixar cópia). */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun GameTimelineScreen(
    gameId: Long,
    onBack: () -> Unit,
) {
    val context = LocalContext.current
    val app = context.applicationContext as MemCardApp
    val scope = rememberCoroutineScope()

    val game by app.database.monitoredGameDao().observeById(gameId).collectAsState(initial = null)
    val backups by app.database.localSafetyBackupDao().observeForGame(gameId).collectAsState(initial = emptyList())

    var loading by remember { mutableStateOf(true) }
    var busy by remember { mutableStateOf(false) }
    var remoteGameId by remember { mutableStateOf<Long?>(null) }
    var versions by remember { mutableStateOf<List<RemoteVersionItem>>(emptyList()) }
    var activeFilter by remember { mutableStateOf("Todas") }
    var feedback by remember { mutableStateOf<String?>(null) }
    var errorMsg by remember { mutableStateOf<String?>(null) }
    var editingVersion by remember { mutableStateOf<RemoteVersionItem?>(null) }
    var pendingRestoreVersion by remember { mutableStateOf<RemoteVersionItem?>(null) }

    val g = game ?: return

    fun reload(forceRefresh: Boolean = false) {
        scope.launch {
            loading = true
            errorMsg = null
            val srv = app.secretStore.getServerUrl()
            val tok = app.secretStore.getApiToken()
            if (srv.isNullOrBlank() || tok.isNullOrBlank()) {
                errorMsg = "Dispositivo não pareado com servidor."
                loading = false
                return@launch
            }
            val (rid, detail) = app.cloudCatalogRepository.loadTimeline(g, forceRefresh = forceRefresh)
            remoteGameId = rid
            if (detail != null) {
                versions = detail.versions
            } else if (rid != null) {
                errorMsg = "Não foi possível carregar o histórico do servidor."
            } else {
                versions = emptyList()
            }
            loading = false
        }
    }

    LaunchedEffect(g.id) {
        reload(forceRefresh = false)
    }

    val filters = listOf("Todas", "Fixadas", "Com nota")
    val filtered = remember(versions, activeFilter) {
        when (activeFilter) {
            "Fixadas" -> versions.filter { it.pinned }
            "Com nota" -> versions.filter { it.note.isNotBlank() }
            else -> versions
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(MemCardTokens.WindowDark)
            .padding(horizontal = 16.dp),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(top = 8.dp, bottom = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.weight(1f)) {
                IconButton(onClick = onBack) {
                    Icon(
                        Icons.AutoMirrored.Filled.ArrowBack,
                        contentDescription = "Voltar",
                        tint = MemCardTokens.TextPrimaryDark,
                    )
                }
                Column {
                    Text(
                        "Timeline",
                        style = MaterialTheme.typography.titleLarge,
                        color = MemCardTokens.TextPrimaryDark,
                    )
                    Text(
                        g.title,
                        style = MaterialTheme.typography.labelMedium,
                        color = MemCardTokens.TextSecondaryDark,
                        maxLines = 1,
                    )
                }
            }
            IconButton(onClick = { reload(forceRefresh = true) }, enabled = !loading && !busy) {
                Icon(
                    Icons.Default.Refresh,
                    contentDescription = "Atualizar histórico",
                    tint = MemCardTokens.TextPrimaryDark,
                )
            }
        }

        if (feedback != null) {
            Surface(
                color = MemCardTokens.SurfaceSuccess,
                shape = RoundedCornerShape(12.dp),
                border = BorderStroke(1.dp, MemCardTokens.BorderSuccess),
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 8.dp),
            ) {
                Text(
                    feedback!!,
                    color = MemCardTokens.TextSuccess,
                    style = MaterialTheme.typography.labelMedium,
                    modifier = Modifier.padding(12.dp),
                )
            }
        }

        if (errorMsg != null) {
            Surface(
                color = MemCardTokens.SurfaceError,
                shape = RoundedCornerShape(12.dp),
                border = BorderStroke(1.dp, MemCardTokens.BorderDanger),
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 8.dp),
            ) {
                Text(
                    errorMsg!!,
                    color = MemCardTokens.StatusDanger,
                    style = MaterialTheme.typography.labelMedium,
                    modifier = Modifier.padding(12.dp),
                )
            }
        }

        when {
            loading -> {
                Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = MemCardTokens.ElectricLime)
                }
            }

            remoteGameId == null -> {
                Surface(
                    color = MemCardTokens.PanelDark,
                    shape = RoundedCornerShape(16.dp),
                    border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(top = 12.dp),
                ) {
                    Column(
                        modifier = Modifier.padding(18.dp),
                        verticalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Icon(
                                Icons.Default.CloudOff,
                                contentDescription = null,
                                tint = MemCardTokens.TextMutedDark,
                            )
                            Text(
                                "Jogo ainda não indexado na nuvem",
                                style = MaterialTheme.typography.titleMedium,
                                color = MemCardTokens.TextPrimaryDark,
                            )
                        }
                        Text(
                            "Envie um save primeiro ou execute uma varredura no servidor para vincular este jogo ao catálogo remoto.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MemCardTokens.TextSecondaryDark,
                        )
                        PrimaryLimeButton(
                            text = if (busy) "Disparando varredura…" else "Sincronizar catálogo (scan)",
                            enabled = !busy,
                            onClick = {
                                val srv = app.secretStore.getServerUrl() ?: return@PrimaryLimeButton
                                val tok = app.secretStore.getApiToken() ?: return@PrimaryLimeButton
                                busy = true
                                feedback = null
                                scope.launch {
                                    val ok = app.apiClient.triggerScan(srv, tok)
                                    feedback = if (ok) {
                                        "Varredura iniciada — recarregando catálogo."
                                    } else {
                                        "Não foi possível iniciar a varredura no servidor."
                                    }
                                    busy = false
                                    reload(forceRefresh = true)
                                }
                            },
                        )
                    }
                }
            }

            else -> {
                LazyRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.padding(vertical = 8.dp),
                ) {
                    items(filters) { filter ->
                        val selected = filter == activeFilter
                        Surface(
                            color = if (selected) MemCardTokens.TextPrimaryDark else MemCardTokens.PanelDark,
                            shape = RoundedCornerShape(999.dp),
                            border = if (selected) null else BorderStroke(1.dp, MemCardTokens.BorderDark),
                            modifier = Modifier.clickable { activeFilter = filter },
                        ) {
                            Text(
                                filter,
                                color = if (selected) MemCardTokens.WindowDark else MemCardTokens.TextSecondaryDark,
                                style = MaterialTheme.typography.labelMedium,
                                fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                                modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
                            )
                        }
                    }
                }

                LazyColumn(
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                    contentPadding = PaddingValues(bottom = 28.dp),
                ) {
                    if (filtered.isEmpty()) {
                        item {
                            Surface(
                                color = MemCardTokens.PanelDark,
                                shape = RoundedCornerShape(16.dp),
                                border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Text(
                                    if (versions.isEmpty()) {
                                        "Nenhuma versão encontrada na nuvem para este jogo."
                                    } else {
                                        "Nenhuma versão corresponde ao filtro selecionado."
                                    },
                                    color = MemCardTokens.TextSecondaryDark,
                                    style = MaterialTheme.typography.bodyMedium,
                                    modifier = Modifier.padding(16.dp),
                                )
                            }
                        }
                    } else {
                        items(filtered, key = { it.id }) { version ->
                            TimelineVersionCard(
                                version = version,
                                busy = busy,
                                onEditPin = { editingVersion = version },
                                onRestore = { pendingRestoreVersion = version },
                                onDownloadCopy = {
                                    val srv = app.secretStore.getServerUrl() ?: return@TimelineVersionCard
                                    val tok = app.secretStore.getApiToken() ?: return@TimelineVersionCard
                                    busy = true
                                    feedback = null
                                    errorMsg = null
                                    scope.launch {
                                        val slug = RemoteGameMatcher.slugify(g.title).ifBlank { "game-${g.id}" }
                                        val outDir = File(
                                            Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
                                            "MemCard/$slug",
                                        )
                                        val dest = File(outDir, version.filename.ifBlank { "save-${version.id}.bin" })
                                        val res = app.apiClient.downloadVersion(srv, tok, version.id, dest)
                                        if (res.ok) {
                                            feedback = "Cópia salva em Downloads/MemCard/$slug/${dest.name} (${res.sha256.take(8)})"
                                        } else {
                                            errorMsg = res.error ?: "Falha ao baixar cópia."
                                        }
                                        busy = false
                                    }
                                },
                            )
                        }
                    }
                }
            }
        }
    }

    editingVersion?.let { ver ->
        PinNoteBottomSheet(
            version = ver,
            saving = busy,
            onSave = { pinned, note ->
                val srv = app.secretStore.getServerUrl() ?: return@PinNoteBottomSheet
                val tok = app.secretStore.getApiToken() ?: return@PinNoteBottomSheet
                busy = true
                scope.launch {
                    val res = app.apiClient.pinVersion(srv, tok, ver.id, pinned, note)
                    if (res.ok) {
                        versions = versions.map {
                            if (it.id == ver.id) it.copy(pinned = res.pinned, note = res.note) else it
                        }
                        feedback = if (res.pinned) "Versão fixada na nuvem." else "Fixação removida."
                        editingVersion = null
                    } else {
                        errorMsg = res.error ?: "Falha ao atualizar versão."
                    }
                    busy = false
                }
            },
            onDismiss = { editingVersion = null },
        )
    }

    pendingRestoreVersion?.let { ver ->
        SafetyConfirmBottomSheet(
            title = "Restaurar versão da nuvem?",
            description = "A versão ${ver.filename} (${ver.sha256.take(8)}) será restaurada no servidor e aplicada neste Android.",
            backupSlotNote = "Backup local salvo automaticamente no slot ${(backups.size % 5) + 1}/5 antes do Pull.",
            confirmLabel = "Restaurar versão",
            onConfirm = {
                pendingRestoreVersion = null
                val srv = app.secretStore.getServerUrl() ?: return@SafetyConfirmBottomSheet
                val tok = app.secretStore.getApiToken() ?: return@SafetyConfirmBottomSheet
                busy = true
                feedback = null
                errorMsg = null
                scope.launch {
                    val restoreRes = app.apiClient.restoreVersion(srv, tok, ver.id)
                    if (!restoreRes.ok) {
                        errorMsg = restoreRes.error ?: "Falha ao restaurar versão no servidor."
                        busy = false
                        return@launch
                    }
                    val pullRes = app.syncEngine.syncGame(g, forceDirection = "pull")
                    feedback = if (pullRes.success) {
                        "Versão ${restoreRes.shortHash.ifBlank { ver.sha256.take(8) }} restaurada e sincronizada."
                    } else {
                        "Restaurada no servidor, mas o Pull local falhou: ${pullRes.message}"
                    }
                    busy = false
                    reload(forceRefresh = true)
                }
            },
            onDismiss = { pendingRestoreVersion = null },
        )
    }
}

@Composable
private fun TimelineVersionCard(
    version: RemoteVersionItem,
    busy: Boolean,
    onEditPin: () -> Unit,
    onRestore: () -> Unit,
    onDownloadCopy: () -> Unit,
) {
    val borderColor = if (version.pinned) MemCardTokens.BorderPinned else MemCardTokens.BorderDark
    val surfaceColor = if (version.pinned) MemCardTokens.SurfacePinned else MemCardTokens.PanelDark
    val formattedDate = remember(version.modifiedAt) { formatIsoDate(version.modifiedAt) }

    Surface(
        color = surfaceColor,
        shape = RoundedCornerShape(16.dp),
        border = BorderStroke(1.dp, borderColor),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (version.pinned) {
                    CompactPill(
                        label = "Fixada",
                        background = MemCardTokens.SurfacePinned,
                        foreground = MemCardTokens.TextPinned,
                        border = MemCardTokens.BorderPinned,
                        icon = Icons.Default.PushPin,
                    )
                }
                if (!version.device.isNullOrBlank()) {
                    CompactPill(
                        label = version.device,
                        background = MemCardTokens.ElevatedDark,
                        foreground = MemCardTokens.TextSecondaryDark,
                        border = MemCardTokens.BorderDark,
                    )
                }
                if (version.integrityStatus != "ok") {
                    CompactPill(
                        label = version.integrityStatus,
                        background = MemCardTokens.SurfaceWarning,
                        foreground = MemCardTokens.StatusWarning,
                        border = MemCardTokens.BorderWarning,
                        icon = Icons.Default.Warning,
                    )
                }
                if (version.pruned) {
                    CompactPill(
                        label = "Arquivada",
                        background = MemCardTokens.ElevatedDark,
                        foreground = MemCardTokens.TextMutedDark,
                        border = MemCardTokens.BorderDark,
                    )
                }
            }

            Text(
                version.filename.ifBlank { version.relativePath },
                style = MaterialTheme.typography.bodyLarge,
                color = MemCardTokens.TextPrimaryDark,
                fontWeight = FontWeight.SemiBold,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(
                    formattedDate,
                    style = MaterialTheme.typography.labelSmall,
                    color = MemCardTokens.TextSecondaryDark,
                )
                Text(
                    formatBytes(version.sizeBytes),
                    style = MaterialTheme.typography.labelSmall,
                    color = MemCardTokens.TextSecondaryDark,
                )
                Text(
                    version.sha256.take(10),
                    fontFamily = MemCardTokens.MonoFontFamily,
                    style = MaterialTheme.typography.labelSmall,
                    color = MemCardTokens.TextMutedDark,
                )
            }

            if (version.note.isNotBlank()) {
                Surface(
                    color = MemCardTokens.ElevatedDark,
                    shape = RoundedCornerShape(10.dp),
                    border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text(
                        version.note,
                        style = MaterialTheme.typography.bodyMedium,
                        color = MemCardTokens.TextPrimaryDark,
                        modifier = Modifier.padding(10.dp),
                    )
                }
            }

            Row(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                OutlinedButton(
                    onClick = onEditPin,
                    enabled = !busy,
                    shape = RoundedCornerShape(10.dp),
                    modifier = Modifier.weight(1f),
                ) {
                    Icon(Icons.Default.PushPin, contentDescription = null, modifier = Modifier.size(14.dp))
                    Text(
                        if (version.pinned) " Nota" else " Fixar",
                        style = MaterialTheme.typography.labelMedium,
                    )
                }
                OutlinedButton(
                    onClick = onRestore,
                    enabled = !busy && !version.pruned,
                    shape = RoundedCornerShape(10.dp),
                    modifier = Modifier.weight(1f),
                ) {
                    Icon(Icons.Default.Restore, contentDescription = null, modifier = Modifier.size(14.dp))
                    Text(" Restaurar", style = MaterialTheme.typography.labelMedium)
                }
                OutlinedButton(
                    onClick = onDownloadCopy,
                    enabled = !busy && !version.pruned,
                    shape = RoundedCornerShape(10.dp),
                ) {
                    Icon(
                        Icons.Default.Download,
                        contentDescription = "Baixar cópia",
                        modifier = Modifier.size(16.dp),
                    )
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun PinNoteBottomSheet(
    version: RemoteVersionItem,
    saving: Boolean,
    onSave: (Boolean, String) -> Unit,
    onDismiss: () -> Unit,
) {
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    var pinned by remember(version.id) { mutableStateOf(version.pinned) }
    var note by remember(version.id) { mutableStateOf(version.note) }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = sheetState,
        containerColor = MemCardTokens.ElevatedDark,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .padding(bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text(
                "Fixar versão e nota",
                style = MaterialTheme.typography.titleLarge,
                color = MemCardTokens.TextPrimaryDark,
            )
            Text(
                version.filename,
                fontFamily = MemCardTokens.MonoFontFamily,
                style = MaterialTheme.typography.labelSmall,
                color = MemCardTokens.TextMutedDark,
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        "Manter versão fixada",
                        style = MaterialTheme.typography.bodyLarge,
                        color = MemCardTokens.TextPrimaryDark,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Text(
                        "Protege esta versão contra retenção automática.",
                        style = MaterialTheme.typography.labelSmall,
                        color = MemCardTokens.TextMutedDark,
                    )
                }
                Switch(
                    checked = pinned,
                    onCheckedChange = { pinned = it },
                    colors = SwitchDefaults.colors(
                        checkedTrackColor = MemCardTokens.ElectricLime,
                        checkedThumbColor = MemCardTokens.TextOnLime,
                    ),
                )
            }
            OutlinedTextField(
                value = note,
                onValueChange = { if (it.length <= 240) note = it },
                label = { Text("Nota (opcional, máx. 240 caracteres)") },
                modifier = Modifier.fillMaxWidth(),
                minLines = 2,
                maxLines = 4,
            )
            PrimaryLimeButton(
                text = if (saving) "Salvando…" else "Salvar alterações",
                enabled = !saving,
                onClick = { onSave(pinned, note) },
            )
            SecondaryNeutralButton("Cancelar", onClick = onDismiss)
        }
    }
}

private fun formatIsoDate(raw: String?): String {
    if (raw.isNullOrBlank()) return "—"
    return runCatching {
        val instant = Instant.parse(raw)
        val fmt = SimpleDateFormat("dd MMM, HH:mm", Locale("pt", "BR"))
        fmt.format(Date.from(instant))
    }.getOrDefault(raw.take(16))
}

private fun formatBytes(bytes: Long): String {
    if (bytes <= 0L) return "0 B"
    return when {
        bytes >= 1024L * 1024L -> String.format(Locale("pt", "BR"), "%.1f MB", bytes / (1024.0 * 1024.0))
        bytes >= 1024L -> "${bytes / 1024L} KB"
        else -> "$bytes B"
    }
}
