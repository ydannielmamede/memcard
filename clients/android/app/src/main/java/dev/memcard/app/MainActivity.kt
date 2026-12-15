package dev.memcard.app

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import dev.memcard.app.data.PairedAccount
import dev.memcard.app.data.PairingClient
import dev.memcard.app.data.SecureStore
import dev.memcard.app.data.SyncScopeMode
import dev.memcard.app.sync.MemCardSyncWorker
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
                MemCardSyncWorker.scheduleEconomicPeriodic(context)
                account = paired
            },
        )
    } else {
        MainTabsScreen(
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
    var code by remember { mutableStateOf("") }
    var syncMode by remember { mutableStateOf(SyncScopeMode.RECOMPS_ONLY) }
    var status by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }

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
                "No painel web, clique em \"Parear App (QR / Código)\" e cole o código abaixo.",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            OutlinedTextField(
                value = panelUrl,
                onValueChange = { panelUrl = it },
                label = { Text("Endereço do painel MemCard") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = code,
                onValueChange = { code = it },
                label = { Text("Código de pareamento (mc_pair_...)") },
                singleLine = true,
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
                enabled = !busy && code.trim().startsWith("mc_pair_"),
                modifier = Modifier.fillMaxWidth(),
                onClick = {
                    busy = true
                    status = "Pareando com o servidor..."
                    scope.launch {
                        try {
                            val paired = withContext(Dispatchers.IO) {
                                PairingClient().claimPairingCode(panelUrl, code, syncMode)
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
private fun MainTabsScreen(account: PairedAccount, onDisconnect: () -> Unit) {
    val context = LocalContext.current
    var tab by remember { mutableIntStateOf(0) }
    val hasAllFiles = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
        Environment.isExternalStorageManager()
    } else {
        true
    }

    Scaffold(
        bottomBar = {
            NavigationBar {
                NavigationBarItem(selected = tab == 0, onClick = { tab = 0 }, icon = {}, label = { Text("Jogos") })
                NavigationBarItem(selected = tab == 1, onClick = { tab = 1 }, icon = {}, label = { Text("Conflitos") })
                NavigationBarItem(selected = tab == 2, onClick = { tab = 2 }, icon = {}, label = { Text("Diagnóstico") })
            }
        },
    ) { pad ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(pad)
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            when (tab) {
                0 -> {
                    Text("Meus Jogos", style = MaterialTheme.typography.headlineSmall)
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text("Servidor: ${account.panelUrl}")
                            Text("Perfil: ${account.jksvProfile.ifBlank { "Padrão" }}")
                            Text("Modo: ${account.syncScope.key}")
                            Spacer(modifier = Modifier.height(6.dp))
                            Button(
                                onClick = { MemCardSyncWorker.enqueueNow(context) },
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Text("Sincronizar agora")
                            }
                        }
                    }
                }
                1 -> {
                    Text("Conflitos", style = MaterialTheme.typography.headlineSmall)
                    Text(
                        "Nenhum conflito aberto no momento.",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                2 -> {
                    Text("Diagnóstico & Permissões", style = MaterialTheme.typography.headlineSmall)
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text("Dispositivo: ${account.deviceId}")
                            Text("Acesso a arquivos: ${if (hasAllFiles) "Liberado ✓" else "Pendente"}")
                            if (!hasAllFiles && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                                OutlinedButton(onClick = {
                                    val intent = Intent(
                                        Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                                        Uri.parse("package:${context.packageName}"),
                                    )
                                    context.startActivity(intent)
                                }) {
                                    Text("Liberar acesso às pastas de save")
                                }
                            }
                            OutlinedButton(onClick = onDisconnect) {
                                Text("Desconectar servidor")
                            }
                        }
                    }
                }
            }
        }
    }
}
