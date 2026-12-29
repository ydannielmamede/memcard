package com.memcard.android.ui.games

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
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.CreateNewFolder
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.memcard.android.MemCardApp
import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.domain.model.AccessLayer
import com.memcard.android.domain.model.DiscoveredGameCandidate
import com.memcard.android.domain.model.SyncStateBadge
import com.memcard.android.ui.theme.GameCoverThumb
import com.memcard.android.ui.theme.LayerChip
import com.memcard.android.ui.theme.MemCardThemeColors
import com.memcard.android.ui.theme.StatusBadge
import kotlinx.coroutines.launch

/** Tela 03 · Jogos (cards enxutos + 1 FAB Electric Lime `+ Adicionar` — Q21 & Q26). */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun GamesScreen(
    onOpenGame: (Long) -> Unit,
    onOpenManualWizard: () -> Unit,
) {
    val c = MemCardThemeColors
    val context = LocalContext.current
    val app = context.applicationContext as MemCardApp
    val scope = rememberCoroutineScope()

    val allGames by app.database.monitoredGameDao().observeAll().collectAsState(initial = emptyList())
    var query by remember { mutableStateOf("") }
    var activeFilter by remember { mutableStateOf("Todos") }
    var showAddSheet by remember { mutableStateOf(false) }
    var discovered by remember { mutableStateOf<List<DiscoveredGameCandidate>?>(null) }
    var discovering by remember { mutableStateOf(false) }
    var includeAllApps by remember { mutableStateOf(false) }

    LaunchedEffect(allGames.size) {
        allGames.filter { it.remoteGameId == null }.forEach { game ->
            app.cloudCatalogRepository.resolveRemoteGameId(game)
        }
    }

    fun runDiscovery(showAllApps: Boolean) {
        if (discovering) return
        discovering = true
        scope.launch {
            runCatching { app.presetRepository.refreshFromServer() }
            val existingPaths = allGames.map { it.rootPath.trimEnd('/') }.toSet()
            discovered = app.discoverGamesUseCase.discover(includeAllApps = showAllApps)
                .filterNot { it.rootPath.trimEnd('/') in existingPaths }
            discovering = false
        }
    }

    val filters = listOf("Todos", "Automático", "Manual", "Cross-Save")
    val filtered = remember(allGames, query, activeFilter) {
        allGames.filter { g ->
            val qMatch = query.isBlank() || g.title.contains(query, true) || g.rootPath.contains(query, true)
            val fMatch = when (activeFilter) {
                "Automático" -> g.syncMode == "AUTO"
                "Manual" -> g.syncMode == "MANUAL"
                "Cross-Save" -> g.serverBucket in setOf("jksv", "pc", "retroarch")
                else -> true
            }
            qMatch && fMatch
        }
    }

    Scaffold(
        containerColor = c.Window,
        floatingActionButton = {
            ExtendedFloatingActionButton(
                onClick = { showAddSheet = true },
                containerColor = c.ElectricLime,
                contentColor = c.TextOnLime,
                shape = RoundedCornerShape(16.dp),
                icon = { Icon(Icons.Default.Add, contentDescription = null) },
                text = { Text("Adicionar", fontWeight = FontWeight.SemiBold) },
            )
        },
    ) { pad ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(pad)
                .padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = 12.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("Jogos", style = MaterialTheme.typography.headlineMedium, color = c.TextPrimary)
                Text("${allGames.size} monitorados", style = MaterialTheme.typography.labelMedium, color = c.TextMuted)
            }

            OutlinedTextField(
                value = query,
                onValueChange = { query = it },
                placeholder = { Text("Buscar jogos ou pastas…") },
                leadingIcon = { Icon(Icons.Default.Search, contentDescription = null) },
                singleLine = true,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth(),
            )

            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(filters) { filter ->
                    val selected = filter == activeFilter
                    Surface(
                        color = if (selected) c.TextPrimary else c.Panel,
                        shape = RoundedCornerShape(999.dp),
                        border = if (selected) null else BorderStroke(1.dp, c.Border),
                        modifier = Modifier.clickable { activeFilter = filter },
                    ) {
                        Text(
                            filter,
                            color = if (selected) c.Window else c.TextSecondary,
                            style = MaterialTheme.typography.labelMedium,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
                        )
                    }
                }
            }

            LazyColumn(
                verticalArrangement = Arrangement.spacedBy(10.dp),
                contentPadding = PaddingValues(bottom = 84.dp),
            ) {
                if (filtered.isEmpty()) {
                    item {
                        Surface(
                            color = c.Panel,
                            shape = RoundedCornerShape(16.dp),
                            border = BorderStroke(1.dp, c.Border),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text(
                                "Nenhum jogo monitorado ainda. Toque em “+ Adicionar” para descobrir jogos automaticamente ou adicionar uma pasta manualmente.",
                                color = c.TextSecondary,
                                style = MaterialTheme.typography.bodyMedium,
                                modifier = Modifier.padding(16.dp),
                            )
                        }
                    }
                } else {
                    items(filtered, key = { it.id }) { game ->
                        GameCard(game = game, onClick = { onOpenGame(game.id) })
                    }
                }
            }
        }
    }

    if (showAddSheet) {
        val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
        ModalBottomSheet(
            onDismissRequest = {
                showAddSheet = false
                discovered = null
            },
            sheetState = sheetState,
            containerColor = c.Elevated,
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 18.dp)
                    .padding(bottom = 28.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text("Adicionar jogo", style = MaterialTheme.typography.titleLarge, color = c.TextPrimary)

                if (discovered == null) {
                    SheetOptionCard(
                        title = if (discovering) "Buscando jogos…" else "Descobrir jogos automaticamente",
                        description = "Presets atualizados + scanner leve via Shizuku.",
                        icon = Icons.Default.AutoAwesome,
                        iconTint = c.TextInfo,
                        iconBg = c.SurfaceInfo,
                        onClick = { runDiscovery(includeAllApps) },
                    )
                    SheetOptionCard(
                        title = "Adicionar jogo ou pasta manualmente",
                        description = "Qualquer jogo, pasta ou vínculo Cross-Save (3 passos).",
                        icon = Icons.Default.CreateNewFolder,
                        iconTint = if (c.IsDark) c.ElectricLime else c.TextOnLime,
                        iconBg = c.LimeContainer,
                        onClick = {
                            showAddSheet = false
                            onOpenManualWizard()
                        },
                    )
                } else {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        FilterChip(
                            selected = includeAllApps,
                            onClick = {
                                val next = !includeAllApps
                                includeAllApps = next
                                runDiscovery(next)
                            },
                            label = { Text("Mostrar todos os apps") },
                        )
                        Text(
                            "${discovered!!.size} novo(s)",
                            style = MaterialTheme.typography.labelSmall,
                            color = c.TextMuted,
                        )
                    }

                    val found = discovered!!
                    if (found.isEmpty()) {
                        Text(
                            "Nenhum jogo novo encontrado. Ative “Mostrar todos os apps” ou use a adição manual.",
                            color = c.TextSecondary,
                            style = MaterialTheme.typography.bodyMedium,
                        )
                    } else {
                        found.forEach { cand ->
                            Surface(
                                color = c.Panel,
                                shape = RoundedCornerShape(14.dp),
                                border = BorderStroke(1.dp, c.Border),
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable {
                                        scope.launch {
                                            val newId = app.database.monitoredGameDao().insert(
                                                MonitoredGameEntity(
                                                    presetId = cand.presetId,
                                                    title = cand.title,
                                                    category = cand.category.name,
                                                    packageName = cand.packageName,
                                                    appUid = cand.appUid,
                                                    accessLayer = cand.accessLayer.name,
                                                    rootPath = cand.rootPath,
                                                    includeGlobs = cand.includeGlobs.joinToString(","),
                                                    excludeGlobs = cand.excludeGlobs.joinToString(","),
                                                    serverBucket = cand.bucket.pathPrefix,
                                                    remoteTargetPath = "${cand.bucket.pathPrefix}/${cand.title}",
                                                    lastKnownStatus = if (cand.requiresRoot) SyncStateBadge.BLOCKED_ROOT.name else SyncStateBadge.CLOUD_ONLY.name,
                                                ),
                                            )
                                            showAddSheet = false
                                            discovered = null
                                            onOpenGame(newId)
                                        }
                                    },
                            ) {
                                Row(
                                    modifier = Modifier.padding(14.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                                ) {
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(cand.title, color = c.TextPrimary, fontWeight = FontWeight.SemiBold)
                                        Text(
                                            if (cand.requiresRoot) "Requer Root · ${cand.rootPath}" else "${cand.fileCount} arquivo(s) · ${cand.bucket.pathPrefix}",
                                            color = c.TextSecondary,
                                            style = MaterialTheme.typography.labelSmall,
                                        )
                                    }
                                    LayerChip(cand.accessLayer)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun GameCard(game: MonitoredGameEntity, onClick: () -> Unit) {
    val c = MemCardThemeColors
    val state = runCatching { SyncStateBadge.valueOf(game.lastKnownStatus) }.getOrDefault(SyncStateBadge.CLOUD_ONLY)
    val layer = runCatching { AccessLayer.valueOf(game.accessLayer) }.getOrDefault(AccessLayer.PUBLIC)
    val borderColor = if (state == SyncStateBadge.CONFLICT) c.BorderDanger else c.Border

    Surface(
        color = c.Panel,
        shape = RoundedCornerShape(16.dp),
        border = BorderStroke(1.dp, borderColor),
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick),
    ) {
        Row(
            modifier = Modifier.padding(12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            GameCoverThumb(
                remoteGameId = game.remoteGameId,
                title = game.title,
                sizeDp = 46,
                cornerDp = 12,
            )
            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                Text(game.title, color = c.TextPrimary, style = MaterialTheme.typography.bodyLarge, fontWeight = FontWeight.SemiBold)
                Text(
                    "${if (game.syncMode == "AUTO") "Auto" else "Manual"} · /${game.serverBucket}/",
                    color = c.TextMuted,
                    style = MaterialTheme.typography.labelMedium,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    StatusBadge(state)
                    LayerChip(layer)
                }
            }
            Icon(Icons.Default.MoreVert, contentDescription = "Abrir detalhes", tint = c.TextMuted)
        }
    }
}

@Composable
private fun SheetOptionCard(
    title: String,
    description: String,
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    iconTint: Color,
    iconBg: Color,
    onClick: () -> Unit,
) {
    val c = MemCardThemeColors
    Surface(
        color = c.Panel,
        shape = RoundedCornerShape(14.dp),
        border = BorderStroke(1.dp, c.Border),
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick),
    ) {
        Row(
            modifier = Modifier.padding(14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(38.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(iconBg),
                contentAlignment = Alignment.Center,
            ) {
                Icon(icon, contentDescription = null, tint = iconTint, modifier = Modifier.size(18.dp))
            }
            Column(modifier = Modifier.weight(1f)) {
                Text(title, color = c.TextPrimary, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
                Text(description, color = c.TextSecondary, style = MaterialTheme.typography.labelSmall)
            }
            Icon(Icons.Default.ChevronRight, contentDescription = null, tint = c.TextMuted)
        }
    }
}
