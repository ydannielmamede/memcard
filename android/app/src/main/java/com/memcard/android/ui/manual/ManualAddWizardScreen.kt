package com.memcard.android.ui.manual

import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Cloud
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.SdStorage
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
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
import com.memcard.android.access.AndroidUserPaths
import com.memcard.android.access.StorageEntry
import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.network.RemoteGameIndexItem
import com.memcard.android.domain.model.AccessLayer
import com.memcard.android.domain.model.ConflictPolicy
import com.memcard.android.domain.model.ConverterConfig
import com.memcard.android.domain.model.CrossSaveMappingEntry
import com.memcard.android.domain.model.GameCategory
import com.memcard.android.domain.model.ServerBucket
import com.memcard.android.domain.policy.GlobMatcher
import com.memcard.android.domain.policy.NetworkPolicy
import com.memcard.android.ui.theme.MemCardThemeColors
import com.memcard.android.ui.theme.MemCardTokens
import com.memcard.android.ui.theme.PrimaryLimeButton
import com.memcard.android.ui.theme.SecondaryNeutralButton
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

private data class InstalledAppOption(
    val label: String,
    val packageName: String,
    val isGame: Boolean,
)

/**
 * Tela 05 · Wizard "Adicionar jogo manualmente" em 3 passos (Q28):
 * 1. Jogo e pasta (vínculo opcional de app, "Apenas pasta", explorador multi-camada Pública/SAF/Shizuku/Root)
 * 2. Arquivos e destino (preview em tempo real + vínculo a jogo existente + Cross-Save + globs/N64 retrátil)
 * 3. Sync e confirmar
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ManualAddWizardScreen(
    onCancel: () -> Unit,
    onSaved: (Long) -> Unit,
) {
    val c = MemCardThemeColors
    val context = LocalContext.current
    val app = context.applicationContext as MemCardApp
    val scope = rememberCoroutineScope()

    var step by remember { mutableIntStateOf(1) }
    var title by remember { mutableStateOf("") }
    var category by remember { mutableStateOf(GameCategory.NATIVE) }
    var packageName by remember { mutableStateOf("") }
    var folderOnly by remember { mutableStateOf(false) }

    var selectedLayer by remember { mutableStateOf(AccessLayer.PUBLIC) }
    var currentPath by remember { mutableStateOf(AndroidUserPaths.publicStorageRoot()) }
    var safTreeUri by remember { mutableStateOf<String?>(null) }
    var explorerEntries by remember { mutableStateOf<List<StorageEntry>>(emptyList()) }

    var includeGlobs by remember { mutableStateOf("**/*") }
    var excludeGlobs by remember { mutableStateOf("*.tmp,*.log,*.bak") }
    var previewFiles by remember { mutableStateOf<List<StorageEntry>>(emptyList()) }
    var selectedBucket by remember { mutableStateOf(ServerBucket.ANDROID) }
    var remoteName by remember { mutableStateOf("") }
    var linkedRemoteGameId by remember { mutableStateOf<Long?>(null) }
    var crossSaveLocalRel by remember { mutableStateOf("") }
    var crossSaveRemoteRel by remember { mutableStateOf("") }
    var showAdvanced by remember { mutableStateOf(false) }
    var enableN64Converter by remember { mutableStateOf(false) }
    var syncModeAuto by remember { mutableStateOf(false) }
    var conflictPolicy by remember { mutableStateOf(ConflictPolicy.ASK) }

    // App picker sheet state
    var showAppPicker by remember { mutableStateOf(false) }
    var appPickerSearch by remember { mutableStateOf("") }
    var appPickerShowAll by remember { mutableStateOf(false) }
    var installedApps by remember { mutableStateOf<List<InstalledAppOption>>(emptyList()) }

    // Remote server game picker sheet state
    var showRemotePicker by remember { mutableStateOf(false) }
    var remotePickerSearch by remember { mutableStateOf("") }
    var remoteGames by remember { mutableStateOf<List<RemoteGameIndexItem>>(emptyList()) }
    var loadingRemoteGames by remember { mutableStateOf(false) }

    val safTreeLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        val flags = Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
        runCatching { context.contentResolver.takePersistableUriPermission(uri, flags) }
        val uriStr = uri.toString()
        safTreeUri = uriStr
        selectedLayer = AccessLayer.SAF
        currentPath = uriStr
    }

    // Atualiza listagem do explorador conforme camada / caminho
    LaunchedEffect(selectedLayer, currentPath) {
        explorerEntries = withContext(Dispatchers.IO) {
            val prov = app.storageRouter.providerFor(selectedLayer)
            if (prov.isAvailable()) prov.listChildren(currentPath) else emptyList()
        }
    }

    // Preview em tempo real no Passo 2
    LaunchedEffect(step, currentPath, selectedLayer, includeGlobs, excludeGlobs) {
        if (step != 2) return@LaunchedEffect
        previewFiles = withContext(Dispatchers.IO) {
            val prov = app.storageRouter.providerFor(selectedLayer)
            if (!prov.isAvailable()) return@withContext emptyList()
            val all = prov.listFilesRecursive(currentPath, maxDepth = 4)
            val matched = GlobMatcher.filterPaths(
                relPaths = all.map { it.relativePath },
                includeGlobs = includeGlobs.split(',').map { it.trim() },
                excludeGlobs = excludeGlobs.split(',').map { it.trim() },
            ).toSet()
            all.filter { it.relativePath in matched }
        }
    }

    // Carrega lista de apps instalados quando o picker abre
    LaunchedEffect(showAppPicker) {
        if (!showAppPicker || installedApps.isNotEmpty()) return@LaunchedEffect
        installedApps = withContext(Dispatchers.IO) {
            val pm = context.packageManager
            pm.getInstalledApplications(PackageManager.GET_META_DATA)
                .filter { it.packageName != context.packageName }
                .map { info ->
                    val label = runCatching { pm.getApplicationLabel(info).toString() }.getOrDefault(info.packageName)
                    InstalledAppOption(
                        label = label,
                        packageName = info.packageName,
                        isGame = info.category == ApplicationInfo.CATEGORY_GAME,
                    )
                }
                .sortedWith(compareBy({ !it.isGame }, { it.label.lowercase() }))
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(c.Window),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 8.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = { if (step > 1) step-- else onCancel() }) {
                Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Voltar", tint = c.TextPrimary)
            }
            Text("Adicionar jogo manualmente", style = MaterialTheme.typography.titleLarge, color = c.TextPrimary)
        }

        // Indicador 3 passos
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            listOf(1 to "1. Jogo e pasta", 2 to "2. Arquivos", 3 to "3. Sync").forEach { (idx, lbl) ->
                val active = step == idx
                Surface(
                    color = if (active) c.LimeContainer else c.Panel,
                    shape = RoundedCornerShape(999.dp),
                    border = BorderStroke(1.dp, if (active) c.ElectricLime else c.Border),
                    modifier = Modifier.weight(1f),
                ) {
                    Text(
                        lbl,
                        color = if (active) (if (c.IsDark) c.ElectricLime else c.TextOnLime) else c.TextMuted,
                        style = MaterialTheme.typography.labelSmall,
                        modifier = Modifier.padding(vertical = 7.dp, horizontal = 8.dp),
                    )
                }
            }
        }

        LazyColumn(
            modifier = Modifier
                .weight(1f)
                .padding(horizontal = 16.dp, vertical = 12.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            when (step) {
                1 -> {
                    item {
                        OutlinedTextField(
                            value = title,
                            onValueChange = {
                                title = it
                                if (remoteName.isBlank()) remoteName = it
                            },
                            label = { Text("Nome do jogo") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                    item {
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            GameCategory.entries.forEach { cat ->
                                val active = cat == category
                                Surface(
                                    color = if (active) c.TextPrimary else c.Panel,
                                    shape = RoundedCornerShape(999.dp),
                                    border = if (active) null else BorderStroke(1.dp, c.Border),
                                    modifier = Modifier.clickable { category = cat },
                                ) {
                                    Text(
                                        cat.label,
                                        color = if (active) c.Window else c.TextSecondary,
                                        style = MaterialTheme.typography.labelSmall,
                                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                                    )
                                }
                            }
                        }
                    }
                    item {
                        Surface(
                            color = c.Panel,
                            shape = RoundedCornerShape(14.dp),
                            border = BorderStroke(1.dp, c.Border),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(
                                            "Apenas pasta (sem aplicativo vinculado)",
                                            color = c.TextPrimary,
                                            style = MaterialTheme.typography.bodyMedium,
                                            fontWeight = FontWeight.Medium,
                                        )
                                        Text(
                                            "Sincronização manual ou periódica via WorkManager.",
                                            color = c.TextMuted,
                                            style = MaterialTheme.typography.labelSmall,
                                        )
                                    }
                                    Switch(
                                        checked = folderOnly,
                                        onCheckedChange = { checked ->
                                            folderOnly = checked
                                            if (checked) {
                                                packageName = ""
                                                syncModeAuto = false
                                            }
                                        },
                                        colors = SwitchDefaults.colors(
                                            checkedTrackColor = c.ElectricLime,
                                            checkedThumbColor = c.TextOnLime,
                                        ),
                                    )
                                }
                                if (!folderOnly) {
                                    OutlinedTextField(
                                        value = packageName,
                                        onValueChange = { packageName = it },
                                        label = { Text("Pacote Android (opcional)") },
                                        placeholder = { Text("ex.: com.chucklefish.stardewvalley") },
                                        singleLine = true,
                                        modifier = Modifier.fillMaxWidth(),
                                    )
                                    OutlinedButton(
                                        onClick = { showAppPicker = true },
                                        shape = RoundedCornerShape(10.dp),
                                        modifier = Modifier.fillMaxWidth(),
                                    ) {
                                        Text("Escolher app instalado")
                                    }
                                }
                            }
                        }
                    }
                    item {
                        Surface(
                            color = c.Panel,
                            shape = RoundedCornerShape(16.dp),
                            border = BorderStroke(1.dp, c.Border),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                Text("Explorador de pastas (3 camadas)", style = MaterialTheme.typography.bodyMedium, color = c.TextPrimary, fontWeight = FontWeight.SemiBold)
                                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                                    listOf(AccessLayer.PUBLIC, AccessLayer.SHIZUKU, AccessLayer.ROOT).forEach { layer ->
                                        val active = layer == selectedLayer
                                        Surface(
                                            color = if (active) c.SurfaceInfo else c.Window,
                                            shape = RoundedCornerShape(8.dp),
                                            border = BorderStroke(1.dp, if (active) c.BorderInfo else c.BorderSubtle),
                                            modifier = Modifier
                                                .weight(1f)
                                                .clickable {
                                                    selectedLayer = layer
                                                    val pkg = packageName.trim().ifBlank { "exemplo.jogo" }
                                                    currentPath = when (layer) {
                                                        AccessLayer.PUBLIC, AccessLayer.SAF -> AndroidUserPaths.publicStorageRoot()
                                                        AccessLayer.SHIZUKU -> AndroidUserPaths.androidDataPath(pkg)
                                                        AccessLayer.ROOT -> AndroidUserPaths.internalDataPath(pkg)
                                                    }
                                                },
                                        ) {
                                            Text(
                                                if (layer == AccessLayer.ROOT) "Root" else layer.label,
                                                color = if (active) c.TextInfo else c.TextMuted,
                                                style = MaterialTheme.typography.labelMedium,
                                                modifier = Modifier.padding(vertical = 8.dp, horizontal = 10.dp),
                                            )
                                        }
                                    }
                                }
                                OutlinedButton(
                                    onClick = { safTreeLauncher.launch(null) },
                                    shape = RoundedCornerShape(10.dp),
                                    modifier = Modifier.fillMaxWidth(),
                                ) {
                                    Icon(Icons.Default.SdStorage, contentDescription = null, modifier = Modifier.padding(end = 6.dp))
                                    Text("Escolher via SAF (microSD / pasta externa)")
                                }
                                OutlinedTextField(
                                    value = currentPath,
                                    onValueChange = { currentPath = it },
                                    label = { Text(if (selectedLayer == AccessLayer.SAF) "Árvore SAF selecionada" else "Caminho da pasta") },
                                    singleLine = true,
                                    modifier = Modifier.fillMaxWidth(),
                                )
                                if (selectedLayer == AccessLayer.ROOT && !app.storageRouter.rootProvider.isAvailable()) {
                                    Text(
                                        "Requer Root (UID 0). O Android impede acesso a /data/user/<uid> apenas com Shizuku sem root.",
                                        color = c.StatusWarning,
                                        style = MaterialTheme.typography.labelSmall,
                                    )
                                }
                                val parentPath = if (selectedLayer != AccessLayer.SAF) {
                                    currentPath.trimEnd('/').substringBeforeLast('/', "").takeIf { it.isNotEmpty() && it != currentPath.trimEnd('/') }
                                } else null
                                if (parentPath != null) {
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .clickable { currentPath = parentPath }
                                            .padding(vertical = 6.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                                    ) {
                                        Icon(Icons.Default.ArrowUpward, contentDescription = null, tint = c.TextSecondary)
                                        Text(".. (Subir pasta)", fontFamily = MemCardTokens.MonoFontFamily, color = c.TextSecondary, style = MaterialTheme.typography.labelMedium)
                                    }
                                }
                                explorerEntries.filter { it.isDirectory }.take(8).forEach { entry ->
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .clickable {
                                                if (selectedLayer == AccessLayer.SAF) {
                                                    safTreeUri = entry.absolutePath
                                                }
                                                currentPath = entry.absolutePath
                                            }
                                            .padding(vertical = 6.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                                    ) {
                                        Icon(Icons.Default.Folder, contentDescription = null, tint = if (c.IsDark) c.ElectricLime else c.TextOnLime)
                                        Text(entry.name, fontFamily = MemCardTokens.MonoFontFamily, color = c.TextPrimary, style = MaterialTheme.typography.labelMedium)
                                    }
                                }
                            }
                        }
                    }
                }

                2 -> {
                    val totalBytes = previewFiles.sumOf { it.sizeBytes }
                    item {
                        Surface(
                            color = c.SurfaceSuccess,
                            shape = RoundedCornerShape(14.dp),
                            border = BorderStroke(1.dp, c.BorderSuccess),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                    Icon(Icons.Default.CheckCircle, contentDescription = null, tint = c.StatusOk)
                                    Text(
                                        "${previewFiles.size} arquivo(s) · ${totalBytes / 1024} KB",
                                        color = c.TextSuccess,
                                        style = MaterialTheme.typography.bodyMedium,
                                        fontWeight = FontWeight.SemiBold,
                                    )
                                }
                                Text(
                                    if (totalBytes > NetworkPolicy.MOBILE_DATA_LIMIT_BYTES) {
                                        "> 10 MB · sincronização restrita a Wi-Fi"
                                    } else {
                                        "≤ 10 MB · permitido em Wi-Fi e dados móveis"
                                    },
                                    color = c.TextSuccess,
                                    style = MaterialTheme.typography.labelSmall,
                                )
                            }
                        }
                    }
                    item {
                        Surface(
                            color = c.Panel,
                            shape = RoundedCornerShape(14.dp),
                            border = BorderStroke(1.dp, c.Border),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                Text("Destino no servidor", style = MaterialTheme.typography.labelMedium, color = c.TextSecondary)
                                OutlinedButton(
                                    onClick = {
                                        showRemotePicker = true
                                        if (remoteGames.isEmpty() && !loadingRemoteGames) {
                                            loadingRemoteGames = true
                                            scope.launch {
                                                val srv = app.secretStore.getServerUrl()
                                                val tok = app.secretStore.getApiToken()
                                                if (!srv.isNullOrBlank() && !tok.isNullOrBlank()) {
                                                    remoteGames = app.apiClient.fetchGamesIndex(srv, tok)
                                                }
                                                loadingRemoteGames = false
                                            }
                                        }
                                    },
                                    shape = RoundedCornerShape(10.dp),
                                    modifier = Modifier.fillMaxWidth(),
                                ) {
                                    Icon(Icons.Default.Cloud, contentDescription = null, modifier = Modifier.padding(end = 6.dp))
                                    Text(
                                        if (linkedRemoteGameId != null) "Vinculado: $remoteName" else "Vincular a jogo existente no servidor",
                                    )
                                }
                                ServerBucket.entries.forEach { bucket ->
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .clickable { selectedBucket = bucket },
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        RadioButton(selected = selectedBucket == bucket, onClick = { selectedBucket = bucket })
                                        Text(bucket.label, color = c.TextPrimary, style = MaterialTheme.typography.bodyMedium)
                                    }
                                }
                                OutlinedTextField(
                                    value = remoteName,
                                    onValueChange = { remoteName = it },
                                    label = { Text("Nome da pasta remota") },
                                    singleLine = true,
                                    modifier = Modifier.fillMaxWidth(),
                                )
                            }
                        }
                    }
                    item {
                        Surface(
                            color = c.Panel,
                            shape = RoundedCornerShape(12.dp),
                            border = BorderStroke(1.dp, c.Border),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clickable { showAdvanced = !showAdvanced },
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text("Filtros glob, Cross-Save e conversor N64", color = c.TextSecondary, style = MaterialTheme.typography.labelMedium)
                                    Icon(if (showAdvanced) Icons.Default.ExpandLess else Icons.Default.ExpandMore, contentDescription = null, tint = c.TextMuted)
                                }
                                if (showAdvanced) {
                                    OutlinedTextField(
                                        value = includeGlobs,
                                        onValueChange = { includeGlobs = it },
                                        label = { Text("Inclusão (separada por vírgula)") },
                                        modifier = Modifier.fillMaxWidth(),
                                    )
                                    OutlinedTextField(
                                        value = excludeGlobs,
                                        onValueChange = { excludeGlobs = it },
                                        label = { Text("Exclusão (separada por vírgula)") },
                                        modifier = Modifier.fillMaxWidth(),
                                    )
                                    HorizontalDivider(color = c.BorderSubtle)
                                    Text("Mapeamento Cross-Save (opcional)", color = c.TextSecondary, style = MaterialTheme.typography.labelSmall)
                                    OutlinedTextField(
                                        value = crossSaveLocalRel,
                                        onValueChange = { crossSaveLocalRel = it },
                                        label = { Text("Caminho local relativo") },
                                        placeholder = { Text("ex.: SaveData.dat") },
                                        singleLine = true,
                                        modifier = Modifier.fillMaxWidth(),
                                    )
                                    OutlinedTextField(
                                        value = crossSaveRemoteRel,
                                        onValueChange = { crossSaveRemoteRel = it },
                                        label = { Text("Caminho remoto relativo") },
                                        placeholder = { Text("ex.: drive-0/home/user/SaveData.dat") },
                                        singleLine = true,
                                        modifier = Modifier.fillMaxWidth(),
                                    )
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .clickable { enableN64Converter = !enableN64Converter },
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        RadioButton(selected = enableN64Converter, onClick = { enableN64Converter = !enableN64Converter })
                                        Text("Converter N64 raw ↔ .srm (0x48800)", color = c.TextPrimary, style = MaterialTheme.typography.bodyMedium)
                                    }
                                }
                            }
                        }
                    }
                }

                3 -> {
                    item {
                        Surface(
                            color = c.Panel,
                            shape = RoundedCornerShape(14.dp),
                            border = BorderStroke(1.dp, c.Border),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                Text("Modo de sincronização", style = MaterialTheme.typography.titleMedium, color = c.TextPrimary)
                                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.clickable { syncModeAuto = false }) {
                                    RadioButton(selected = !syncModeAuto, onClick = { syncModeAuto = false })
                                    Text("Manual (padrão seguro)", color = c.TextPrimary)
                                }
                                Row(
                                    verticalAlignment = Alignment.CenterVertically,
                                    modifier = Modifier.clickable(enabled = !folderOnly && packageName.isNotBlank()) { syncModeAuto = true },
                                ) {
                                    RadioButton(
                                        selected = syncModeAuto,
                                        enabled = !folderOnly && packageName.isNotBlank(),
                                        onClick = { syncModeAuto = true },
                                    )
                                    Text("Automático ao abrir/fechar jogo", color = c.TextPrimary)
                                }
                            }
                        }
                    }
                    item {
                        Surface(
                            color = c.Panel,
                            shape = RoundedCornerShape(14.dp),
                            border = BorderStroke(1.dp, c.Border),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text("Política de conflito", style = MaterialTheme.typography.titleMedium, color = c.TextPrimary)
                                ConflictPolicy.entries.forEach { p ->
                                    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.clickable { conflictPolicy = p }) {
                                        RadioButton(selected = conflictPolicy == p, onClick = { conflictPolicy = p })
                                        Text(p.label, color = c.TextPrimary)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        Surface(color = c.NavBar, modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (step < 3) {
                    PrimaryLimeButton(
                        text = "Continuar",
                        enabled = if (step == 1) title.isNotBlank() && currentPath.isNotBlank() else true,
                        onClick = { step++ },
                    )
                } else {
                    PrimaryLimeButton(
                        text = "Salvar jogo",
                        enabled = title.isNotBlank(),
                        onClick = {
                            scope.launch {
                                val pkg = if (folderOnly) null else packageName.trim().takeIf { it.isNotBlank() }
                                val uid = pkg?.let { p ->
                                    runCatching { context.packageManager.getApplicationInfo(p, PackageManager.GET_META_DATA).uid }.getOrNull()
                                }
                                val converterJson = if (enableN64Converter) {
                                    Json.encodeToString(ConverterConfig(enabled = true))
                                } else null
                                val crossSaveJson = if (crossSaveLocalRel.isNotBlank() && crossSaveRemoteRel.isNotBlank()) {
                                    Json.encodeToString(
                                        listOf(
                                            CrossSaveMappingEntry(
                                                localRelPath = crossSaveLocalRel.trim(),
                                                remoteRelPath = crossSaveRemoteRel.trim(),
                                            ),
                                        ),
                                    )
                                } else null
                                val target = "${selectedBucket.pathPrefix}/${remoteName.ifBlank { title }.trim()}"
                                val id = app.database.monitoredGameDao().insert(
                                    MonitoredGameEntity(
                                        title = title.trim(),
                                        category = category.name,
                                        packageName = pkg,
                                        appUid = uid,
                                        accessLayer = selectedLayer.name,
                                        rootPath = currentPath.trim(),
                                        safTreeUri = if (selectedLayer == AccessLayer.SAF) (safTreeUri ?: currentPath.trim()) else null,
                                        includeGlobs = includeGlobs.trim().ifBlank { "**/*" },
                                        excludeGlobs = excludeGlobs.trim(),
                                        serverBucket = selectedBucket.pathPrefix,
                                        remoteTargetPath = target,
                                        remoteGameId = linkedRemoteGameId,
                                        crossSaveMappingJson = crossSaveJson,
                                        converterConfigJson = converterJson,
                                        syncMode = if (syncModeAuto && uid != null) "AUTO" else "MANUAL",
                                        conflictPolicy = conflictPolicy.apiValue,
                                    ),
                                )
                                val monitorEnabled = app.settingsPrefs.invisibleMode.value || app.settingsPrefs.persistentOemService.value
                                app.sessionCoordinator.syncWatchedUids(monitorEnabled)
                                onSaved(id)
                            }
                        },
                    )
                }
                if (step > 1) SecondaryNeutralButton("Voltar", onClick = { step-- })
            }
        }
    }

    if (showAppPicker) {
        val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
        val filteredApps = remember(installedApps, appPickerSearch, appPickerShowAll) {
            installedApps.filter { opt ->
                val catOk = appPickerShowAll || opt.isGame
                val qOk = appPickerSearch.isBlank() ||
                    opt.label.contains(appPickerSearch, true) ||
                    opt.packageName.contains(appPickerSearch, true)
                catOk && qOk
            }
        }
        ModalBottomSheet(
            onDismissRequest = { showAppPicker = false },
            sheetState = sheetState,
            containerColor = c.Elevated,
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp)
                    .padding(bottom = 24.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Text("Escolher app instalado", style = MaterialTheme.typography.titleLarge, color = c.TextPrimary)
                OutlinedTextField(
                    value = appPickerSearch,
                    onValueChange = { appPickerSearch = it },
                    placeholder = { Text("Buscar por nome ou pacote…") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                FilterChip(
                    selected = appPickerShowAll,
                    onClick = { appPickerShowAll = !appPickerShowAll },
                    label = { Text("Mostrar todos os apps") },
                )
                LazyColumn(modifier = Modifier.heightIn(max = 360.dp)) {
                    items(filteredApps, key = { it.packageName }) { opt ->
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable {
                                    packageName = opt.packageName
                                    if (title.isBlank()) {
                                        title = opt.label
                                        if (remoteName.isBlank()) remoteName = opt.label
                                    }
                                    if (app.shizukuBridge.isShizukuActive()) {
                                        selectedLayer = AccessLayer.SHIZUKU
                                        currentPath = "${AndroidUserPaths.androidDataPath(opt.packageName)}/files"
                                    }
                                    showAppPicker = false
                                }
                                .padding(vertical = 10.dp),
                        ) {
                            Text(opt.label, color = c.TextPrimary, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
                            Text(opt.packageName, fontFamily = MemCardTokens.MonoFontFamily, color = c.TextMuted, style = MaterialTheme.typography.labelSmall)
                        }
                        HorizontalDivider(color = c.BorderSubtle)
                    }
                }
            }
        }
    }

    if (showRemotePicker) {
        val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
        val filteredRemote = remember(remoteGames, remotePickerSearch) {
            remoteGames.filter { rg ->
                remotePickerSearch.isBlank() ||
                    rg.name.contains(remotePickerSearch, true) ||
                    rg.platform.contains(remotePickerSearch, true)
            }
        }
        ModalBottomSheet(
            onDismissRequest = { showRemotePicker = false },
            sheetState = sheetState,
            containerColor = c.Elevated,
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp)
                    .padding(bottom = 24.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Text("Vincular a jogo no servidor", style = MaterialTheme.typography.titleLarge, color = c.TextPrimary)
                OutlinedTextField(
                    value = remotePickerSearch,
                    onValueChange = { remotePickerSearch = it },
                    placeholder = { Text("Buscar no catálogo…") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                when {
                    loadingRemoteGames -> Text("Carregando catálogo…", color = c.TextSecondary, style = MaterialTheme.typography.bodyMedium)
                    filteredRemote.isEmpty() -> Text("Nenhum jogo encontrado no servidor.", color = c.TextSecondary, style = MaterialTheme.typography.bodyMedium)
                    else -> LazyColumn(modifier = Modifier.heightIn(max = 360.dp)) {
                        items(filteredRemote, key = { it.id }) { rg ->
                            Column(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable {
                                        linkedRemoteGameId = rg.id
                                        remoteName = rg.name
                                        val prefix = rg.latestRelativePath?.substringBefore('/')?.lowercase()
                                        selectedBucket = when (prefix) {
                                            "retroarch" -> ServerBucket.RETROARCH
                                            "jksv" -> ServerBucket.JKSV
                                            "pc" -> ServerBucket.PC
                                            "standalone" -> ServerBucket.STANDALONE
                                            else -> ServerBucket.ANDROID
                                        }
                                        showRemotePicker = false
                                    }
                                    .padding(vertical = 10.dp),
                            ) {
                                Text(rg.name, color = c.TextPrimary, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
                                Text(
                                    "${rg.platform} · ${rg.latestRelativePath ?: "sem arquivo"}",
                                    fontFamily = MemCardTokens.MonoFontFamily,
                                    color = c.TextMuted,
                                    style = MaterialTheme.typography.labelSmall,
                                )
                            }
                            HorizontalDivider(color = c.BorderSubtle)
                        }
                    }
                }
            }
        }
    }
}
