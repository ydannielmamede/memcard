package com.memcard.android.ui.settings

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.memcard.android.BuildConfig
import com.memcard.android.MemCardApp
import com.memcard.android.automation.DataSyncForegroundService
import com.memcard.android.data.repository.ManualMappingPortability
import com.memcard.android.data.update.InstallLaunchResult
import com.memcard.android.data.update.UpdateCheckResult
import com.memcard.android.data.update.UpdateDownloadResult
import com.memcard.android.domain.model.SyncStateBadge
import com.memcard.android.shizuku.ShizukuState
import com.memcard.android.sync.RetroArchConfigLocator
import com.memcard.android.sync.RetroArchInspection
import com.memcard.android.ui.theme.MemCardThemeColors
import com.memcard.android.ui.theme.MemCardTokens
import com.memcard.android.ui.theme.StatusBadge
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** Tela 07 · Configurações & Permissões (espelhando Figma 165:241). */
@Composable
fun SettingsScreen(
    onRepair: () -> Unit,
) {
    val c = MemCardThemeColors
    val context = LocalContext.current
    val app = context.applicationContext as MemCardApp
    val scope = rememberCoroutineScope()

    val shizukuState by app.shizukuBridge.state.collectAsState()
    val darkMode by app.settingsPrefs.darkMode.collectAsState()
    val wifiOnly by app.settingsPrefs.wifiOnlyAlways.collectAsState()
    val invisibleMode by app.settingsPrefs.invisibleMode.collectAsState()
    val persistentOem by app.settingsPrefs.persistentOemService.collectAsState()
    val syncStatesOptIn by app.settingsPrefs.syncStatesOptIn.collectAsState()
    var feedback by remember { mutableStateOf<String?>(null) }
    var checkingUpdate by remember { mutableStateOf(false) }
    var downloadingUpdate by remember { mutableStateOf(false) }
    var downloadProgress by remember { mutableStateOf(0f) }
    var updateResult by remember { mutableStateOf<UpdateCheckResult?>(null) }
    var updateMessage by remember { mutableStateOf<String?>(null) }
    var retroArchInspection by remember { mutableStateOf<RetroArchInspection?>(null) }

    LaunchedEffect(shizukuState) {
        retroArchInspection = withContext(Dispatchers.IO) {
            RetroArchConfigLocator.inspect(app.storageRouter)
        }
    }

    val hasAllFiles = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
        Environment.isExternalStorageManager()
    } else true
    val pm = context.getSystemService(PowerManager::class.java)
    val ignoringBattery = pm?.isIgnoringBatteryOptimizations(context.packageName) ?: false

    val exportLauncher = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        scope.launch {
            val games = app.database.monitoredGameDao().getAll()
            val payload = ManualMappingPortability.exportToJson(games)
            context.contentResolver.openOutputStream(uri)?.use { it.write(payload.toByteArray(Charsets.UTF_8)) }
            feedback = "${games.size} mapeamento(s) exportado(s) sem segredos."
        }
    }

    val importLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        scope.launch {
            val raw = context.contentResolver.openInputStream(uri)?.bufferedReader()?.use { it.readText() }.orEmpty()
            val imported = runCatching { ManualMappingPortability.importFromJson(raw) }.getOrNull()
            if (imported == null) {
                feedback = "Arquivo JSON inválido."
                return@launch
            }
            imported.forEach { app.database.monitoredGameDao().insert(it) }
            feedback = "${imported.size} mapeamento(s) importado(s)."
        }
    }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(c.Window)
            .padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        item {
            Text(
                "Configurações",
                style = MaterialTheme.typography.headlineMedium,
                color = c.TextPrimary,
                modifier = Modifier.padding(top = 12.dp),
            )
        }

        // Servidor pareado
        item {
            Surface(
                color = c.Panel,
                shape = RoundedCornerShape(16.dp),
                border = BorderStroke(1.dp, c.Border),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Column {
                            Text(
                                app.secretStore.getServerUrl() ?: "Não pareado",
                                fontFamily = MemCardTokens.MonoFontFamily,
                                style = MaterialTheme.typography.bodyMedium,
                                color = c.TextPrimary,
                            )
                            Text("Dispositivo: ${app.secretStore.getDeviceName()}", style = MaterialTheme.typography.labelSmall, color = c.TextSecondary)
                        }
                        StatusBadge(
                            if (app.secretStore.isPaired()) SyncStateBadge.SYNCED else SyncStateBadge.CLOUD_ONLY,
                            if (app.secretStore.isPaired()) "Conectado" else "Offline",
                        )
                    }
                    OutlinedButton(onClick = onRepair, shape = RoundedCornerShape(10.dp), modifier = Modifier.fillMaxWidth()) {
                        Text("Re-parear via QR Code")
                    }
                }
            }
        }

        item { Text("APARÊNCIA", style = MaterialTheme.typography.labelSmall, color = c.TextMuted) }
        item {
            Surface(
                color = c.Panel,
                shape = RoundedCornerShape(16.dp),
                border = BorderStroke(1.dp, c.Border),
                modifier = Modifier.fillMaxWidth(),
            ) {
                SettingSwitchRow(
                    title = "Tema escuro",
                    subtitle = if (darkMode) "Obsidian + Electric Lime (padrão)" else "Modo claro ativo",
                    checked = darkMode,
                    onCheckedChange = { app.settingsPrefs.setDarkMode(it) },
                )
            }
        }

        item { Text("PERMISSÕES E EXECUÇÃO", style = MaterialTheme.typography.labelSmall, color = c.TextMuted) }
        item {
            Surface(
                color = c.Panel,
                shape = RoundedCornerShape(16.dp),
                border = BorderStroke(1.dp, c.Border),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column {
                    SettingRow(
                        title = "Armazenamento completo",
                        subtitle = "Pastas públicas e microSD",
                        trailing = {
                            if (hasAllFiles) StatusBadge(SyncStateBadge.SYNCED, "Concedido")
                            else OutlinedButton(onClick = {
                                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                                    context.startActivity(
                                        Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:${context.packageName}")),
                                    )
                                }
                            }) { Text("Liberar") }
                        },
                    )
                    HorizontalDivider(color = c.BorderSubtle)
                    SettingRow(
                        title = "Shizuku (/Android/data)",
                        subtitle = "UID 2000 · Depuração sem fio",
                        trailing = {
                            val active = shizukuState == ShizukuState.BOUND_SHELL || shizukuState == ShizukuState.BOUND_ROOT
                            if (active) StatusBadge(SyncStateBadge.SYNCED, "Ativo")
                            else OutlinedButton(onClick = {
                                if (shizukuState == ShizukuState.RUNNING_NO_PERMISSION) app.shizukuBridge.requestPermission()
                                else {
                                    val launch = context.packageManager.getLaunchIntentForPackage("moe.shizuku.privileged.api")
                                    if (launch != null) context.startActivity(launch)
                                }
                            }) { Text("Ativar") }
                        },
                    )
                    HorizontalDivider(color = c.BorderSubtle)
                    SettingRow(
                        title = "Otimização de bateria",
                        subtitle = "Evita encerrar sync pós-jogo",
                        trailing = {
                            if (ignoringBattery) StatusBadge(SyncStateBadge.SYNCED, "Livre")
                            else OutlinedButton(onClick = {
                                context.startActivity(
                                    Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:${context.packageName}")),
                                )
                            }) { Text("Liberar") }
                        },
                    )
                    HorizontalDivider(color = c.BorderSubtle)
                    SettingSwitchRow("Modo invisível", "Sem notificação fixa 24/7 (padrão)", invisibleMode) { enabled ->
                        app.settingsPrefs.setInvisibleMode(enabled)
                        if (enabled || persistentOem) {
                            app.sessionCoordinator.syncWatchedUids(true)
                        } else {
                            app.sessionCoordinator.syncWatchedUids(false)
                            app.shizukuBridge.unbindAndDestroyDaemon()
                        }
                    }
                    HorizontalDivider(color = c.BorderSubtle)
                    SettingSwitchRow("Forçar serviço visível", "Para OEMs que matam IPC em segundo plano", persistentOem) { enabled ->
                        app.settingsPrefs.setPersistentOemService(enabled)
                        if (enabled) {
                            DataSyncForegroundService.startPersistentMonitor(context)
                            app.sessionCoordinator.syncWatchedUids(true)
                        } else {
                            DataSyncForegroundService.stopPersistentMonitor(context)
                            app.sessionCoordinator.syncWatchedUids(invisibleMode)
                        }
                    }
                }
            }
        }

        item { Text("REDE E RETROARCH", style = MaterialTheme.typography.labelSmall, color = c.TextMuted) }
        item {
            Surface(
                color = c.Panel,
                shape = RoundedCornerShape(16.dp),
                border = BorderStroke(1.dp, c.Border),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column {
                    SettingSwitchRow("Somente Wi-Fi sempre", "Padrão: ≤ 10 MB em dados móveis", wifiOnly) {
                        app.settingsPrefs.setWifiOnlyAlways(it)
                    }
                    HorizontalDivider(color = c.BorderSubtle)
                    SettingSwitchRow("Save States (.state*)", "Opt-in · maior uso de dados e risco ARM64/x86", syncStatesOptIn) {
                        app.settingsPrefs.setSyncStatesOptIn(it)
                    }
                    HorizontalDivider(color = c.BorderSubtle)
                    val ra = retroArchInspection
                    SettingRow(
                        title = "Trava Cloud Sync nativo",
                        subtitle = ra?.configPath ?: "retroarch.cfg não encontrado",
                        trailing = {
                            when {
                                ra == null -> StatusBadge(SyncStateBadge.CLOUD_ONLY, "Não encontrado")
                                ra.config.isCloudSyncCollisionBlocked -> StatusBadge(SyncStateBadge.CONFLICT, "Colisão ativa")
                                else -> StatusBadge(SyncStateBadge.SYNCED, "Protegido")
                            }
                        },
                    )
                }
            }
        }

        item { Text("PORTABILIDADE E ATUALIZAÇÃO", style = MaterialTheme.typography.labelSmall, color = c.TextMuted) }
        item {
            Surface(
                color = c.Panel,
                shape = RoundedCornerShape(16.dp),
                border = BorderStroke(1.dp, c.Border),
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 24.dp),
            ) {
                Column {
                    SettingRow(
                        title = "Jogos manuais (JSON)",
                        subtitle = "Backup sem segredos",
                        trailing = {
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                OutlinedButton(onClick = { exportLauncher.launch("memcard-android-mappings.json") }) { Text("Exportar") }
                                OutlinedButton(onClick = { importLauncher.launch(arrayOf("application/json")) }) { Text("Importar") }
                            }
                        },
                    )
                    HorizontalDivider(color = c.BorderSubtle)
                    SettingRow(
                        title = "Cache de capas e banners",
                        subtitle = "Armazenado localmente para economizar dados",
                        trailing = {
                            OutlinedButton(
                                onClick = {
                                    val reclaimed = app.mediaCacheManager.clearCache()
                                    val kb = (reclaimed / 1024L).coerceAtLeast(0L)
                                    feedback = "Cache de mídia limpo ($kb KB liberados)."
                                },
                            ) { Text("Limpar cache") }
                        },
                    )
                    HorizontalDivider(color = c.BorderSubtle)
                    SettingRow(
                        title = "Versão instalada (mobile-apk)",
                        subtitle = "v${BuildConfig.VERSION_NAME} · verificação SHA-256 obrigatória",
                        trailing = {
                            OutlinedButton(
                                enabled = !checkingUpdate && !downloadingUpdate,
                                onClick = {
                                    checkingUpdate = true
                                    updateMessage = null
                                    scope.launch {
                                        val res = app.appUpdater.checkForUpdate(BuildConfig.VERSION_NAME)
                                        updateResult = res
                                        updateMessage = when (res) {
                                            is UpdateCheckResult.UpToDate -> "Você já está na versão mais recente."
                                            is UpdateCheckResult.Unavailable -> res.reason
                                            is UpdateCheckResult.Error -> res.message
                                            is UpdateCheckResult.Available -> "Nova versão v${res.release.version} disponível (${res.release.sizeLabel})."
                                        }
                                        checkingUpdate = false
                                    }
                                },
                            ) { Text(if (checkingUpdate) "Buscando…" else "Verificar") }
                        },
                    )
                    val availableRelease = (updateResult as? UpdateCheckResult.Available)?.release
                    if (availableRelease != null) {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 14.dp, vertical = 10.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Text(
                                "SHA-256: ${availableRelease.sha256.take(16)}…",
                                fontFamily = MemCardTokens.MonoFontFamily,
                                style = MaterialTheme.typography.labelSmall,
                                color = c.TextMuted,
                            )
                            if (downloadingUpdate) {
                                LinearProgressIndicator(
                                    progress = { downloadProgress },
                                    color = c.ElectricLime,
                                    trackColor = c.Border,
                                    modifier = Modifier.fillMaxWidth(),
                                )
                            }
                            OutlinedButton(
                                enabled = !downloadingUpdate,
                                modifier = Modifier.fillMaxWidth(),
                                onClick = {
                                    downloadingUpdate = true
                                    downloadProgress = 0f
                                    updateMessage = "Baixando v${availableRelease.version} e validando SHA-256…"
                                    scope.launch {
                                        when (
                                            val dl = app.appUpdater.downloadAndVerify(availableRelease) { copied, total ->
                                                if (total > 0L) downloadProgress = (copied.toFloat() / total.toFloat()).coerceIn(0f, 1f)
                                            }
                                        ) {
                                            is UpdateDownloadResult.Failed -> {
                                                updateMessage = dl.reason
                                            }
                                            is UpdateDownloadResult.Verified -> {
                                                when (val launch = app.appUpdater.launchInstaller(context, dl.apkFile)) {
                                                    is InstallLaunchResult.Launched -> updateMessage = "Instalador aberto (SHA-256 validado)."
                                                    is InstallLaunchResult.PermissionRequired -> updateMessage = "Autorize a instalação de apps deste app e toque novamente."
                                                    is InstallLaunchResult.Error -> updateMessage = launch.message
                                                }
                                            }
                                        }
                                        downloadingUpdate = false
                                    }
                                },
                            ) {
                                Text(if (downloadingUpdate) "Baixando…" else "Baixar e instalar v${availableRelease.version}")
                            }
                        }
                    }
                    if (!updateMessage.isNullOrBlank()) {
                        Text(
                            updateMessage!!,
                            style = MaterialTheme.typography.labelSmall,
                            color = if (updateResult is UpdateCheckResult.Error) c.StatusDanger else c.TextSuccess,
                            modifier = Modifier.padding(start = 14.dp, end = 14.dp, bottom = 12.dp),
                        )
                    }
                }
            }
        }

        if (feedback != null) {
            item { Text(feedback!!, color = c.TextSuccess, style = MaterialTheme.typography.labelMedium) }
        }
    }
}

@Composable
private fun SettingRow(
    title: String,
    subtitle: String,
    trailing: @Composable () -> Unit,
) {
    val c = MemCardThemeColors
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 14.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(title, color = c.TextPrimary, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
            Text(subtitle, color = c.TextMuted, style = MaterialTheme.typography.labelSmall)
        }
        trailing()
    }
}

@Composable
private fun SettingSwitchRow(
    title: String,
    subtitle: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    val c = MemCardThemeColors
    SettingRow(
        title = title,
        subtitle = subtitle,
        trailing = {
            Switch(
                checked = checked,
                onCheckedChange = onCheckedChange,
                colors = SwitchDefaults.colors(
                    checkedTrackColor = c.ElectricLime,
                    checkedThumbColor = c.TextOnLime,
                ),
            )
        },
    )
}
