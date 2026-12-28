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
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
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
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.memcard.android.BuildConfig
import com.memcard.android.MemCardApp
import com.memcard.android.data.repository.ManualMappingPortability
import com.memcard.android.domain.model.SyncStateBadge
import com.memcard.android.shizuku.ShizukuState
import com.memcard.android.ui.theme.MemCardTokens
import com.memcard.android.ui.theme.StatusBadge
import kotlinx.coroutines.launch

/** Tela 07 · Configurações & Permissões (espelhando Figma 165:241). */
@Composable
fun SettingsScreen(
    onRepair: () -> Unit,
) {
    val context = LocalContext.current
    val app = context.applicationContext as MemCardApp
    val scope = rememberCoroutineScope()

    val shizukuState by app.shizukuBridge.state.collectAsState()
    val wifiOnly by app.settingsPrefs.wifiOnlyAlways.collectAsState()
    val invisibleMode by app.settingsPrefs.invisibleMode.collectAsState()
    val persistentOem by app.settingsPrefs.persistentOemService.collectAsState()
    val syncStatesOptIn by app.settingsPrefs.syncStatesOptIn.collectAsState()
    var feedback by remember { mutableStateOf<String?>(null) }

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
            .background(MemCardTokens.WindowDark)
            .padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        item {
            Text(
                "Configurações",
                style = MaterialTheme.typography.headlineMedium,
                color = MemCardTokens.TextPrimaryDark,
                modifier = Modifier.padding(top = 12.dp),
            )
        }

        // Servidor pareado
        item {
            Surface(
                color = MemCardTokens.PanelDark,
                shape = RoundedCornerShape(16.dp),
                border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        Column {
                            Text(
                                app.secretStore.getServerUrl() ?: "Não pareado",
                                fontFamily = MemCardTokens.MonoFontFamily,
                                style = MaterialTheme.typography.bodyMedium,
                                color = MemCardTokens.TextPrimaryDark,
                            )
                            Text("Dispositivo: ${app.secretStore.getDeviceName()}", style = MaterialTheme.typography.labelSmall, color = MemCardTokens.TextSecondaryDark)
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

        item { Text("PERMISSÕES E EXECUÇÃO", style = MaterialTheme.typography.labelSmall, color = MemCardTokens.TextMutedDark) }
        item {
            Surface(
                color = MemCardTokens.PanelDark,
                shape = RoundedCornerShape(16.dp),
                border = BorderStroke(1.dp, MemCardTokens.BorderDark),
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
                    HorizontalDivider(color = MemCardTokens.BorderSubtleDark)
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
                    HorizontalDivider(color = MemCardTokens.BorderSubtleDark)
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
                    HorizontalDivider(color = MemCardTokens.BorderSubtleDark)
                    SettingSwitchRow("Modo invisível", "Sem notificação fixa 24/7 (padrão)", invisibleMode) {
                        app.settingsPrefs.setInvisibleMode(it)
                        if (!it) app.shizukuBridge.unbindAndDestroyDaemon()
                    }
                    HorizontalDivider(color = MemCardTokens.BorderSubtleDark)
                    SettingSwitchRow("Forçar serviço visível", "Para OEMs que matam IPC em segundo plano", persistentOem) {
                        app.settingsPrefs.setPersistentOemService(it)
                    }
                }
            }
        }

        item { Text("REDE E RETROARCH", style = MaterialTheme.typography.labelSmall, color = MemCardTokens.TextMutedDark) }
        item {
            Surface(
                color = MemCardTokens.PanelDark,
                shape = RoundedCornerShape(16.dp),
                border = BorderStroke(1.dp, MemCardTokens.BorderDark),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column {
                    SettingSwitchRow("Somente Wi-Fi sempre", "Padrão: ≤ 10 MB em dados móveis", wifiOnly) {
                        app.settingsPrefs.setWifiOnlyAlways(it)
                    }
                    HorizontalDivider(color = MemCardTokens.BorderSubtleDark)
                    SettingSwitchRow("Save States (.state*)", "Opt-in · maior uso de dados e risco ARM64/x86", syncStatesOptIn) {
                        app.settingsPrefs.setSyncStatesOptIn(it)
                    }
                    HorizontalDivider(color = MemCardTokens.BorderSubtleDark)
                    SettingRow("Trava Cloud Sync nativo", "Bloqueia colisão no retroarch.cfg", trailing = {
                        StatusBadge(SyncStateBadge.SYNCED, "Protegido")
                    })
                }
            }
        }

        item { Text("PORTABILIDADE E ATUALIZAÇÃO", style = MaterialTheme.typography.labelSmall, color = MemCardTokens.TextMutedDark) }
        item {
            Surface(
                color = MemCardTokens.PanelDark,
                shape = RoundedCornerShape(16.dp),
                border = BorderStroke(1.dp, MemCardTokens.BorderDark),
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
                    HorizontalDivider(color = MemCardTokens.BorderSubtleDark)
                    SettingRow(
                        title = "Versão instalada (mobile-apk)",
                        subtitle = "Auto-update com SHA-256 na Fase 2",
                        trailing = { StatusBadge(SyncStateBadge.SYNCED, "v${BuildConfig.VERSION_NAME}") },
                    )
                }
            }
        }

        if (feedback != null) {
            item { Text(feedback!!, color = MemCardTokens.TextSuccess, style = MaterialTheme.typography.labelMedium) }
        }
    }
}

@Composable
private fun SettingRow(
    title: String,
    subtitle: String,
    trailing: @Composable () -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 14.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(title, color = MemCardTokens.TextPrimaryDark, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
            Text(subtitle, color = MemCardTokens.TextMutedDark, style = MaterialTheme.typography.labelSmall)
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
    SettingRow(
        title = title,
        subtitle = subtitle,
        trailing = {
            Switch(
                checked = checked,
                onCheckedChange = onCheckedChange,
                colors = SwitchDefaults.colors(
                    checkedTrackColor = MemCardTokens.ElectricLime,
                    checkedThumbColor = MemCardTokens.TextOnLime,
                ),
            )
        },
    )
}
