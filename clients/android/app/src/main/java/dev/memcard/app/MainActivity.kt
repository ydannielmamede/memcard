package dev.memcard.app

import android.Manifest
import android.app.AppOpsManager
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.os.PowerManager
import android.os.Process
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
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
import androidx.compose.ui.unit.dp
import dev.memcard.app.data.LinkedGameMapping
import dev.memcard.app.data.LogRedactor
import dev.memcard.app.data.MemCardApiClient
import dev.memcard.app.data.PairedAccount
import dev.memcard.app.data.PairingClient
import dev.memcard.app.data.QrPairingParser
import dev.memcard.app.data.RemoteConflictItem
import dev.memcard.app.data.RemoteGameItem
import dev.memcard.app.data.RouteProbeResult
import dev.memcard.app.data.SafPathHelper
import dev.memcard.app.data.SecureStore
import dev.memcard.app.data.SyncScopeMode
import dev.memcard.app.sync.MemCardSyncWorker
import dev.memcard.app.ui.QrScannerScreen
import dev.memcard.app.ui.theme.MemCardTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val store = SecureStore(this)
        setContent {
            MemCardTheme {
                MemCardApp(store = store)
            }
        }
    }
}

@Composable
private fun MemCardApp(store: SecureStore) {
    val context = LocalContext.current
    var account by remember { mutableStateOf(store.loadPairedAccount()) }

    if (account == null) {
        PairingScreen(
            onPaired = { paired ->
                store.savePairedAccount(paired)
                MemCardSyncWorker.scheduleEconomicPeriodic(context, wifiOnly = store.isWifiOnly())
                account = paired
            },
        )
    } else {
        MainTabsScreen(
            store = store,
            account = account!!,
            onDisconnect = {
                store.clear()
                account = null
            },
        )
    }
}

@Composable
private fun PairingScreen(onPaired: (PairedAccount) -> Unit) {
    val scope = rememberCoroutineScope()
    var panelUrl by remember { mutableStateOf("http://192.168.0.10:8000") }
    var codeOrJson by remember { mutableStateOf("") }
    var syncMode by remember { mutableStateOf(SyncScopeMode.RECOMPS_ONLY) }
    var status by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var showScanner by remember { mutableStateOf(false) }

    val cameraPermLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) showScanner = true else status = "Permissão de câmera negada."
    }

    if (showScanner) {
        QrScannerScreen(
            onScanned = { raw ->
                showScanner = false
                codeOrJson = raw
                QrPairingParser.parse(raw, panelUrl)?.let { parsed ->
                    panelUrl = parsed.panelUrl
                    codeOrJson = parsed.code
                }
            },
            onCancel = { showScanner = false },
        )
        return
    }

    Scaffold { pad ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(pad)
                .padding(20.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text("Conectar ao MemCard", style = MaterialTheme.typography.headlineSmall)
            Text(
                "No painel web, clique em \"Parear App (QR / Código)\" e escaneie o QR Code ou cole o código/JSON abaixo.",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            OutlinedButton(
                onClick = { cameraPermLauncher.launch(Manifest.permission.CAMERA) },
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Escanear QR Code pela câmera")
            }

            OutlinedTextField(
                value = panelUrl,
                onValueChange = { panelUrl = it },
                label = { Text("Endereço do painel MemCard") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = codeOrJson,
                onValueChange = { codeOrJson = it },
                label = { Text("Código (mc_pair_...) ou JSON do QR") },
                maxLines = 4,
                modifier = Modifier.fillMaxWidth(),
            )

            Text("O que sincronizar:", style = MaterialTheme.typography.labelLarge)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(
                    selected = syncMode == SyncScopeMode.RECOMPS_ONLY,
                    onClick = { syncMode = SyncScopeMode.RECOMPS_ONLY },
                    label = { Text("Só recomps") },
                )
                FilterChip(
                    selected = syncMode == SyncScopeMode.EMULATORS_ONLY,
                    onClick = { syncMode = SyncScopeMode.EMULATORS_ONLY },
                    label = { Text("Emuladores") },
                )
                FilterChip(
                    selected = syncMode == SyncScopeMode.BOTH,
                    onClick = { syncMode = SyncScopeMode.BOTH },
                    label = { Text("Ambos") },
                )
            }

            Button(
                enabled = !busy && QrPairingParser.parse(codeOrJson, panelUrl) != null,
                modifier = Modifier.fillMaxWidth(),
                onClick = {
                    val parsed = QrPairingParser.parse(codeOrJson, panelUrl) ?: return@Button
                    busy = true
                    status = "Pareando com ${parsed.panelUrl}..."
                    scope.launch {
                        try {
                            val paired = withContext(Dispatchers.IO) {
                                PairingClient().claimPairingCode(parsed.panelUrl, parsed.code, syncMode)
                            }
                            onPaired(paired)
                        } catch (e: Exception) {
                            status = "Erro: ${e.message}"
                        } finally {
                            busy = false
                        }
                    }
                },
            ) {
                Text(if (busy) "Conectando..." else "Parear agora")
            }

            if (status.isNotEmpty()) {
                Text(status, style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

@Composable
private fun MainTabsScreen(
    store: SecureStore,
    account: PairedAccount,
    onDisconnect: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val api = remember { MemCardApiClient() }

    var tab by remember { mutableIntStateOf(0) }
    var remoteGames by remember { mutableStateOf<List<RemoteGameItem>>(emptyList()) }
    var conflicts by remember { mutableStateOf<List<RemoteConflictItem>>(emptyList()) }
    var linkedGames by remember { mutableStateOf(store.loadLinkedGames()) }
    var pendingLinkGame by remember { mutableStateOf<RemoteGameItem?>(null) }
    var statusMessage by remember { mutableStateOf("") }
    var routeProbes by remember { mutableStateOf<List<RouteProbeResult>>(emptyList()) }
    var wifiOnly by remember { mutableStateOf(store.isWifiOnly()) }
    var autoTrigger by remember { mutableStateOf(store.isAutoAppTriggerEnabled()) }

    val folderPicker = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenDocumentTree()
    ) { uri: Uri? ->
        val targetGame = pendingLinkGame
        pendingLinkGame = null
        if (uri != null && targetGame != null) {
            val resolved = SafPathHelper.resolveTreeUri(uri.toString())
            if (resolved.isRestrictedAndroidData || resolved.filesystemPath == null) {
                statusMessage = resolved.warning ?: "Pasta não suportada."
            } else {
                val updated = linkedGames.filterNot { it.jksvFolder.equals(targetGame.name, true) } +
                    LinkedGameMapping(
                        name = targetGame.name,
                        jksvFolder = targetGame.name,
                        localDir = resolved.filesystemPath,
                        jksvProfile = account.jksvProfile,
                    )
                store.saveLinkedGames(updated)
                linkedGames = updated
                statusMessage = "✓ ${targetGame.name} vinculado a ${resolved.filesystemPath}"
            }
        }
    }

    LaunchedEffect(account.panelUrl, tab) {
        withContext(Dispatchers.IO) {
            runCatching { api.fetchGames(account) }.onSuccess { remoteGames = it }
            runCatching { api.fetchOpenConflicts(account) }.onSuccess { conflicts = it }
        }
    }

    val hasAllFiles = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
        Environment.isExternalStorageManager()
    } else true
    val pm = context.getSystemService(Context.POWER_SERVICE) as? PowerManager
    val batteryExempt = pm?.isIgnoringBatteryOptimizations(context.packageName) == true
    val hasUsageAccess = hasUsageStatsPermission(context)

    Scaffold(
        bottomBar = {
            NavigationBar {
                NavigationBarItem(selected = tab == 0, onClick = { tab = 0 }, icon = {}, label = { Text("Jogos") })
                NavigationBarItem(
                    selected = tab == 1,
                    onClick = { tab = 1 },
                    icon = {},
                    label = { Text(if (conflicts.isNotEmpty()) "Conflitos (${conflicts.size})" else "Conflitos") },
                )
                NavigationBarItem(selected = tab == 2, onClick = { tab = 2 }, icon = {}, label = { Text("Diagnóstico") })
            }
        },
    ) { pad ->
        LazyColumn(
            modifier = Modifier
                .fillMaxSize()
                .padding(pad)
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            if (statusMessage.isNotEmpty()) {
                item {
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Text(
                            statusMessage,
                            modifier = Modifier.padding(12.dp),
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }
            }

            when (tab) {
                0 -> {
                    item {
                        Text("Meus Jogos", style = MaterialTheme.typography.headlineSmall)
                        Spacer(modifier = Modifier.height(6.dp))
                        Card(modifier = Modifier.fillMaxWidth()) {
                            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text("Servidor: ${account.panelUrl}")
                                Text("Perfil: ${account.jksvProfile.ifBlank { "Padrão" }} · Modo: ${account.syncScope.key}")
                                Text("Último sync: ${store.lastSyncLabel()}", style = MaterialTheme.typography.bodySmall)
                                Button(
                                    onClick = {
                                        MemCardSyncWorker.enqueueNow(context)
                                        statusMessage = "Sincronização disparada em segundo plano."
                                    },
                                    modifier = Modifier.fillMaxWidth(),
                                ) {
                                    Text("Sincronizar agora")
                                }
                            }
                        }
                    }
                    items(remoteGames) { game ->
                        val localLink = linkedGames.firstOrNull { it.jksvFolder.equals(game.name, true) }
                        Card(modifier = Modifier.fillMaxWidth()) {
                            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text(game.name, style = MaterialTheme.typography.titleMedium)
                                Text(
                                    "${game.platform} · ${game.versionCount} versão(ões)",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                                if (localLink != null) {
                                    Text(
                                        "☁ Vinculado: ${localLink.localDir}",
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.secondary,
                                    )
                                }
                                OutlinedButton(onClick = {
                                    pendingLinkGame = game
                                    folderPicker.launch(null)
                                }) {
                                    Text(if (localLink == null) "Vincular pasta local" else "Trocar pasta local")
                                }
                            }
                        }
                    }
                }

                1 -> {
                    item { Text("Conflitos Abertos", style = MaterialTheme.typography.headlineSmall) }
                    if (conflicts.isEmpty()) {
                        item {
                            Text(
                                "Nenhum conflito aberto no momento.",
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    } else {
                        items(conflicts) { c ->
                            Card(modifier = Modifier.fillMaxWidth()) {
                                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                    Text(c.gameName, style = MaterialTheme.typography.titleMedium)
                                    Text(c.relativePath, style = MaterialTheme.typography.bodySmall)
                                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                        Button(onClick = {
                                            scope.launch {
                                                val ok = withContext(Dispatchers.IO) {
                                                    runCatching { api.resolveConflict(account, c.id, "switch") }.getOrDefault(false)
                                                }
                                                if (ok) {
                                                    conflicts = conflicts.filterNot { it.id == c.id }
                                                    MemCardSyncWorker.enqueueNow(context)
                                                    statusMessage = "✓ Conflito de ${c.gameName} resolvido (Switch)."
                                                }
                                            }
                                        }) { Text("Usar Switch") }
                                        OutlinedButton(onClick = {
                                            scope.launch {
                                                val ok = withContext(Dispatchers.IO) {
                                                    runCatching { api.resolveConflict(account, c.id, "android") }.getOrDefault(false)
                                                }
                                                if (ok) {
                                                    conflicts = conflicts.filterNot { it.id == c.id }
                                                    MemCardSyncWorker.enqueueNow(context)
                                                    statusMessage = "✓ Conflito de ${c.gameName} resolvido (Android)."
                                                }
                                            }
                                        }) { Text("Usar Android") }
                                    }
                                }
                            }
                        }
                    }
                }

                2 -> {
                    item { Text("Diagnóstico & Permissões", style = MaterialTheme.typography.headlineSmall) }
                    item {
                        Card(modifier = Modifier.fillMaxWidth()) {
                            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                Text("Dispositivo: ${account.deviceId}")
                                Text("Armazenamento: ${if (hasAllFiles) "Liberado ✓" else "Pendente"}")
                                Text("Exceção de bateria: ${if (batteryExempt) "Ativa ✓" else "Padrão econômico"}")
                                Text("Acesso de uso (auto-sync): ${if (hasUsageAccess) "Liberado ✓" else "Opcional"}")

                                if (!hasAllFiles && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                                    OutlinedButton(onClick = {
                                        context.startActivity(
                                            Intent(
                                                Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                                                Uri.parse("package:${context.packageName}"),
                                            )
                                        )
                                    }) { Text("Liberar acesso às pastas") }
                                }
                                if (!batteryExempt) {
                                    OutlinedButton(onClick = {
                                        context.startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
                                    }) { Text("Configurar bateria (opcional)") }
                                }
                                if (!hasUsageAccess) {
                                    OutlinedButton(onClick = {
                                        context.startActivity(Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS))
                                    }) { Text("Liberar Acesso de Uso (opcional)") }
                                }
                            }
                        }
                    }
                    item {
                        Card(modifier = Modifier.fillMaxWidth()) {
                            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text("Sync periódico apenas no Wi-Fi")
                                    Switch(checked = wifiOnly, onCheckedChange = {
                                        wifiOnly = it
                                        store.setWifiOnly(it)
                                        MemCardSyncWorker.scheduleEconomicPeriodic(context, wifiOnly = it)
                                    })
                                }
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text("Auto-sync ao abrir/fechar jogo (pausa com tela apagada)")
                                    Switch(checked = autoTrigger, onCheckedChange = {
                                        autoTrigger = it
                                        store.setAutoAppTriggerEnabled(it)
                                    })
                                }
                                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                    Button(onClick = {
                                        scope.launch {
                                            routeProbes = withContext(Dispatchers.IO) {
                                                api.probeWebDavRoutes(account)
                                            }
                                        }
                                    }) { Text("Testar rotas") }
                                    OutlinedButton(onClick = {
                                        val rawLogs = buildString {
                                            appendLine("MemCard Android Diagnostic (${account.deviceId})")
                                            appendLine("Panel: ${account.panelUrl}")
                                            store.loadSyncHistory().forEach { h ->
                                                appendLine("${h.timestamp} [${if (h.ok) "OK" else "ERR"}] ${h.summary} (${h.origin})")
                                            }
                                        }
                                        val safeLogs = LogRedactor.redact(rawLogs)
                                        val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                                        cm.setPrimaryClip(ClipData.newPlainText("MemCard Logs", safeLogs))
                                        statusMessage = "✓ Logs redigidos copiados para a área de transferência."
                                    }) { Text("Copiar logs") }
                                }
                                routeProbes.forEach { p ->
                                    Text(
                                        "${if (p.reachable) "✓" else "✗"} ${p.url} — ${p.detail}",
                                        style = MaterialTheme.typography.bodySmall,
                                    )
                                }
                                OutlinedButton(onClick = onDisconnect) { Text("Desconectar servidor") }
                            }
                        }
                    }
                    items(store.loadSyncHistory()) { h ->
                        Text(
                            "${h.timestamp} · ${if (h.ok) "✓" else "✗"} ${h.summary}",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
            }
        }
    }
}

private fun hasUsageStatsPermission(context: Context): Boolean {
    val appOps = context.getSystemService(Context.APP_OPS_SERVICE) as? AppOpsManager ?: return false
    val mode = appOps.unsafeCheckOpNoThrow(
        AppOpsManager.OPSTR_GET_USAGE_STATS,
        Process.myUid(),
        context.packageName,
    )
    return mode == AppOpsManager.MODE_ALLOWED
}
