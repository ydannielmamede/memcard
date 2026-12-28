package com.memcard.android.ui.manual

import android.content.pm.PackageManager
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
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
import com.memcard.android.domain.model.AccessLayer
import com.memcard.android.domain.model.ConflictPolicy
import com.memcard.android.domain.model.ConverterConfig
import com.memcard.android.domain.model.GameCategory
import com.memcard.android.domain.model.ServerBucket
import com.memcard.android.domain.policy.GlobMatcher
import com.memcard.android.domain.policy.NetworkPolicy
import com.memcard.android.ui.theme.MemCardTokens
import com.memcard.android.ui.theme.PrimaryLimeButton
import com.memcard.android.ui.theme.SecondaryNeutralButton
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

/**
 * Tela 05 · Wizard "Adicionar jogo manualmente" em 3 passos (Q28):
 * 1. Jogo e pasta (com explorador multi-camada Pública/Shizuku/Root)
 * 2. Arquivos e destino (preview em tempo real + Cross-Save + globs/N64 retrátil)
 * 3. Sync e confirmar
 */
@Composable
fun ManualAddWizardScreen(
    onCancel: () -> Unit,
    onSaved: (Long) -> Unit,
) {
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
    var explorerEntries by remember { mutableStateOf<List<StorageEntry>>(emptyList()) }

    var includeGlobs by remember { mutableStateOf("**/*") }
    var excludeGlobs by remember { mutableStateOf("*.tmp,*.log,*.bak") }
    var previewFiles by remember { mutableStateOf<List<StorageEntry>>(emptyList()) }
    var selectedBucket by remember { mutableStateOf(ServerBucket.ANDROID) }
    var remoteName by remember { mutableStateOf("") }
    var showAdvanced by remember { mutableStateOf(false) }
    var enableN64Converter by remember { mutableStateOf(false) }
    var syncModeAuto by remember { mutableStateOf(false) }
    var conflictPolicy by remember { mutableStateOf(ConflictPolicy.ASK) }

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

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(MemCardTokens.WindowDark),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 8.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = { if (step > 1) step-- else onCancel() }) {
                Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Voltar", tint = MemCardTokens.TextPrimaryDark)
            }
            Text("Adicionar jogo manualmente", style = MaterialTheme.typography.titleLarge, color = MemCardTokens.TextPrimaryDark)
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
                    color = if (active) MemCardTokens.LimeContainer else MemCardTokens.PanelDark,
                    shape = RoundedCornerShape(999.dp),
                    border = BorderStroke(1.dp, if (active) MemCardTokens.ElectricLime else MemCardTokens.BorderDark),
                    modifier = Modifier.weight(1f),
                ) {
                    Text(
                        lbl,
                        color = if (active) MemCardTokens.ElectricLime else MemCardTokens.TextMutedDark,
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
                                    color = if (active) MemCardTokens.TextPrimaryDark else MemCardTokens.PanelDark,
                                    shape = RoundedCornerShape(999.dp),
                                    border = if (active) null else BorderStroke(1.dp, MemCardTokens.BorderDark),
                                    modifier = Modifier.clickable { category = cat },
                                ) {
                                    Text(
                                        cat.label,
                                        color = if (active) MemCardTokens.WindowDark else MemCardTokens.TextSecondaryDark,
                                        style = MaterialTheme.typography.labelSmall,
                                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                                    )
                                }
                            }
                        }
                    }
                    item {
                        OutlinedTextField(
                            value = packageName,
                            onValueChange = { packageName = it },
                            enabled = !folderOnly,
                            label = { Text(if (folderOnly) "Apenas pasta (sem pacote)" else "Pacote Android (opcional)") },
                            placeholder = { Text("ex.: com.chucklefish.stardewvalley") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                    item {
                        Surface(
                            color = MemCardTokens.PanelDark,
                            shape = RoundedCornerShape(16.dp),
                            border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                Text("Explorador de pastas (3 camadas)", style = MaterialTheme.typography.bodyMedium, color = MemCardTokens.TextPrimaryDark, fontWeight = FontWeight.SemiBold)
                                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                                    listOf(AccessLayer.PUBLIC, AccessLayer.SHIZUKU, AccessLayer.ROOT).forEach { layer ->
                                        val active = layer == selectedLayer
                                        Surface(
                                            color = if (active) MemCardTokens.SurfaceInfo else MemCardTokens.WindowDark,
                                            shape = RoundedCornerShape(8.dp),
                                            border = BorderStroke(1.dp, if (active) MemCardTokens.BorderInfo else MemCardTokens.BorderSubtleDark),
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
                                                color = if (active) MemCardTokens.TextInfo else MemCardTokens.TextMutedDark,
                                                style = MaterialTheme.typography.labelMedium,
                                                modifier = Modifier.padding(vertical = 8.dp, horizontal = 10.dp),
                                            )
                                        }
                                    }
                                }
                                OutlinedTextField(
                                    value = currentPath,
                                    onValueChange = { currentPath = it },
                                    label = { Text("Caminho da pasta") },
                                    singleLine = true,
                                    modifier = Modifier.fillMaxWidth(),
                                )
                                if (selectedLayer == AccessLayer.ROOT && !app.storageRouter.rootProvider.isAvailable()) {
                                    Text(
                                        "Requer Root (UID 0). O Android impede acesso a /data/user/<uid> apenas com Shizuku sem root.",
                                        color = MemCardTokens.StatusWarning,
                                        style = MaterialTheme.typography.labelSmall,
                                    )
                                }
                                explorerEntries.filter { it.isDirectory }.take(6).forEach { entry ->
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .clickable { currentPath = entry.absolutePath }
                                            .padding(vertical = 6.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                                    ) {
                                        Icon(Icons.Default.Folder, contentDescription = null, tint = MemCardTokens.ElectricLime)
                                        Text(entry.name, fontFamily = MemCardTokens.MonoFontFamily, color = MemCardTokens.TextPrimaryDark, style = MaterialTheme.typography.labelMedium)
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
                            color = MemCardTokens.SurfaceSuccess,
                            shape = RoundedCornerShape(14.dp),
                            border = BorderStroke(1.dp, MemCardTokens.BorderSuccess),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                    Icon(Icons.Default.CheckCircle, contentDescription = null, tint = MemCardTokens.StatusOk)
                                    Text(
                                        "${previewFiles.size} arquivo(s) · ${totalBytes / 1024} KB",
                                        color = MemCardTokens.TextSuccess,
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
                                    color = MemCardTokens.TextSuccess,
                                    style = MaterialTheme.typography.labelSmall,
                                )
                            }
                        }
                    }
                    item {
                        Surface(
                            color = MemCardTokens.PanelDark,
                            shape = RoundedCornerShape(14.dp),
                            border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text("Destino no servidor", style = MaterialTheme.typography.labelMedium, color = MemCardTokens.TextSecondaryDark)
                                ServerBucket.entries.forEach { bucket ->
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .clickable { selectedBucket = bucket },
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        RadioButton(selected = selectedBucket == bucket, onClick = { selectedBucket = bucket })
                                        Text(bucket.label, color = MemCardTokens.TextPrimaryDark, style = MaterialTheme.typography.bodyMedium)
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
                            color = MemCardTokens.PanelDark,
                            shape = RoundedCornerShape(12.dp),
                            border = BorderStroke(1.dp, MemCardTokens.BorderDark),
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
                                    Text("Filtros glob e conversor N64", color = MemCardTokens.TextSecondaryDark, style = MaterialTheme.typography.labelMedium)
                                    Icon(if (showAdvanced) Icons.Default.ExpandLess else Icons.Default.ExpandMore, contentDescription = null, tint = MemCardTokens.TextMutedDark)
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
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .clickable { enableN64Converter = !enableN64Converter },
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        RadioButton(selected = enableN64Converter, onClick = { enableN64Converter = !enableN64Converter })
                                        Text("Converter N64 raw ↔ .srm (0x48800)", color = MemCardTokens.TextPrimaryDark, style = MaterialTheme.typography.bodyMedium)
                                    }
                                }
                            }
                        }
                    }
                }

                3 -> {
                    item {
                        Surface(
                            color = MemCardTokens.PanelDark,
                            shape = RoundedCornerShape(14.dp),
                            border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                Text("Modo de sincronização", style = MaterialTheme.typography.titleMedium, color = MemCardTokens.TextPrimaryDark)
                                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.clickable { syncModeAuto = false }) {
                                    RadioButton(selected = !syncModeAuto, onClick = { syncModeAuto = false })
                                    Text("Manual (padrão seguro)", color = MemCardTokens.TextPrimaryDark)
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
                                    Text("Automático ao abrir/fechar jogo", color = MemCardTokens.TextPrimaryDark)
                                }
                            }
                        }
                    }
                    item {
                        Surface(
                            color = MemCardTokens.PanelDark,
                            shape = RoundedCornerShape(14.dp),
                            border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text("Política de conflito", style = MaterialTheme.typography.titleMedium, color = MemCardTokens.TextPrimaryDark)
                                ConflictPolicy.entries.forEach { p ->
                                    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.clickable { conflictPolicy = p }) {
                                        RadioButton(selected = conflictPolicy == p, onClick = { conflictPolicy = p })
                                        Text(p.label, color = MemCardTokens.TextPrimaryDark)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        Surface(color = MemCardTokens.NavBarDark, modifier = Modifier.fillMaxWidth()) {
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
                                val target = "${selectedBucket.pathPrefix}/${remoteName.ifBlank { title }.trim()}"
                                val id = app.database.monitoredGameDao().insert(
                                    MonitoredGameEntity(
                                        title = title.trim(),
                                        category = category.name,
                                        packageName = pkg,
                                        appUid = uid,
                                        accessLayer = selectedLayer.name,
                                        rootPath = currentPath.trim(),
                                        includeGlobs = includeGlobs.trim().ifBlank { "**/*" },
                                        excludeGlobs = excludeGlobs.trim(),
                                        serverBucket = selectedBucket.pathPrefix,
                                        remoteTargetPath = target,
                                        converterConfigJson = converterJson,
                                        syncMode = if (syncModeAuto && uid != null) "AUTO" else "MANUAL",
                                        conflictPolicy = conflictPolicy.apiValue,
                                    ),
                                )
                                app.sessionCoordinator.syncWatchedUids(true)
                                onSaved(id)
                            }
                        },
                    )
                }
                if (step > 1) SecondaryNeutralButton("Voltar", onClick = { step-- })
            }
        }
    }
}
