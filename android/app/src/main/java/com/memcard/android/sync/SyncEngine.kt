package com.memcard.android.sync

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Environment
import android.os.PowerManager
import com.memcard.android.access.StorageProviderRouter
import com.memcard.android.data.db.CachedConflictEntity
import com.memcard.android.data.db.LocalSafetyBackupEntity
import com.memcard.android.data.db.MemCardDatabase
import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.db.SyncAuditLogEntity
import com.memcard.android.data.db.SyncQueueEntity
import com.memcard.android.data.db.TrackedFileEntity
import com.memcard.android.data.network.MemCardApiClient
import com.memcard.android.data.network.WebDavClient
import com.memcard.android.data.repository.SettingsPrefs
import com.memcard.android.data.security.SecretStore
import com.memcard.android.domain.model.AutoResolution
import com.memcard.android.domain.model.ConflictPolicy
import com.memcard.android.domain.model.ConflictResolutionAction
import com.memcard.android.domain.model.RemoteSaveMeta
import com.memcard.android.domain.model.ServerBucket
import com.memcard.android.domain.model.SyncOutcome
import com.memcard.android.domain.model.SyncStateBadge
import com.memcard.android.domain.model.ThreeWayDecision
import com.memcard.android.domain.policy.ConflictPolicyResolver
import com.memcard.android.domain.policy.GlobMatcher
import com.memcard.android.domain.policy.NetworkPolicy
import com.memcard.android.domain.policy.SanityResult
import com.memcard.android.domain.policy.SaveSanityCheck
import com.memcard.android.sync.adapters.AndroidZipAdapter
import com.memcard.android.sync.adapters.BucketAdapter
import com.memcard.android.sync.adapters.DirectTree
import com.memcard.android.sync.adapters.JksvRecompZipAdapter
import com.memcard.android.sync.adapters.LudusaviPcZipAdapter
import com.memcard.android.sync.adapters.RetroArchDirectAdapter
import com.memcard.android.sync.adapters.StandaloneDirectAdapter
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.util.concurrent.ConcurrentHashMap
import kotlinx.coroutines.withContext
import java.io.File
import java.security.MessageDigest

class SyncEngine(
    private val context: Context,
    private val db: MemCardDatabase,
    private val secretStore: SecretStore,
    private val router: StorageProviderRouter,
    val ringBuffer: SafetyRingBuffer = SafetyRingBuffer(File(context.filesDir, "safety_backups")),
    private val apiClient: MemCardApiClient? = null,
    private val settingsPrefs: SettingsPrefs? = null,
    private val onSyncCompleted: (() -> Unit)? = null,
) {
    // All callers (worker, activity and foreground service) share this engine.
    private val operationLock = Mutex()
    private val activePackages = ConcurrentHashMap.newKeySet<String>()

    fun setSessionActive(pkg: String, active: Boolean) {
        if (active) activePackages.add(pkg) else activePackages.remove(pkg)
    }

    private fun busy(game: MonitoredGameEntity) = game.packageName?.let(activePackages::contains) == true

    private val ludusaviCache = File(context.filesDir, "ludusavi_templates")

    private fun adapterFor(bucket: String): BucketAdapter = when (bucket.lowercase()) {
        ServerBucket.RETROARCH.pathPrefix -> RetroArchDirectAdapter()
        ServerBucket.STANDALONE.pathPrefix -> StandaloneDirectAdapter()
        ServerBucket.JKSV.pathPrefix -> JksvRecompZipAdapter()
        ServerBucket.PC.pathPrefix -> LudusaviPcZipAdapter(ludusaviCache)
        else -> AndroidZipAdapter()
    }

    private fun effectiveGame(game: MonitoredGameEntity): MonitoredGameEntity {
        if (game.serverBucket.equals(ServerBucket.RETROARCH.pathPrefix, ignoreCase = true)) {
            val globalOptIn = settingsPrefs?.syncStatesOptIn?.value == true
            if (globalOptIn && !game.syncStatesOptIn) {
                return game.copy(syncStatesOptIn = true)
            }
        }
        return game
    }

    private fun setFile(id: Long) = File(context.filesDir, "save-set-$id.json")

    private fun openSet(game: MonitoredGameEntity) = SaveSetBinding.open(
        setFile(game.id), game, secretStore.getServerUrl().orEmpty(), secretStore.getApiToken().orEmpty(),
    )

    suspend fun setLabel(game: MonitoredGameEntity): String? = withContext(Dispatchers.IO) {
        if (!setFile(game.id).exists()) return@withContext null
        runCatching { openSet(effectiveGame(game)).label }.getOrDefault("Vínculo precisa de revisão")
    }

    suspend fun undoRevision(game: MonitoredGameEntity): String? = withContext(Dispatchers.IO) {
        if (!setFile(game.id).exists()) return@withContext null
        runCatching { openSet(effectiveGame(game)).undoRevision }.getOrNull()
            ?.takeIf { game.lastSyncedRemoteTag == "set:$it" }
    }

    suspend fun undoSetChoice(game: MonitoredGameEntity, revision: String): SyncOutcome = operationLock.withLock {
        val current = db.monitoredGameDao().getById(game.id)
        if (current != game || !game.enabled || busy(game) || undoRevision(game) != revision ||
            db.cachedConflictDao().getOpenForGame(game.id) != null || ApplyGuard(context.filesDir, game.id).pending) {
            return@withLock SyncOutcome(game.id, false, "blocked", "A escolha mudou ou o jogo está aberto.")
        }
        syncLocked(game, "undo:$revision", true, null)
    }

    private suspend fun checkDedicated(game: MonitoredGameEntity) {
        val path = File(game.rootPath).canonicalFile.toPath()
        check(game.accessLayer == "PUBLIC" && path.nameCount >= 2 && !path.startsWith(context.filesDir.toPath()))
        check(db.monitoredGameDao().getAll().none { other ->
            if (other.id == game.id || !other.enabled || other.accessLayer == "SAF") false
            else File(other.rootPath).canonicalFile.toPath().let { it.startsWith(path) || path.startsWith(it) }
        }) { "A pasta também pertence a outro jogo." }
    }

    suspend fun bindSet(game: MonitoredGameEntity, id: Long, player: String, profile: String, format: String) =
        withContext(Dispatchers.IO) {
            operationLock.withLock {
                val current = db.monitoredGameDao().getById(game.id)
                check(current == game && !busy(game) && !ApplyGuard(context.filesDir, game.id).pending)
                check(db.cachedConflictDao().getOpenForGame(game.id) == null) { "Resolva a pendência anterior primeiro." }
                val effective = effectiveGame(game)
                checkDedicated(effective)
                val link = SaveSetBinding.bind(setFile(game.id), effective, secretStore.getServerUrl().orEmpty(),
                    secretStore.getApiToken().orEmpty(), id, player, profile, format)
                db.monitoredGameDao().update(game.copy(lastSyncedAt = null, lastSyncedHash = null,
                    lastSyncedRemoteTag = null, lastKnownStatus = SyncStateBadge.CLOUD_ONLY.name))
                link.label
            }
        }

    private fun checkedPaths(game: MonitoredGameEntity, paths: Set<String>) {
        val includes = game.includeGlobs.split(',').map { it.trim() }.filter { it.isNotEmpty() }
        val excludes = game.excludeGlobs.split(',').map { it.trim() }.filter { it.isNotEmpty() }
        check(GlobMatcher.filterPaths(paths.toList(), includes, excludes).toSet() == paths &&
            paths.none { it.contains(".memcard-tmp.") || (game.serverBucket.equals("retroarch", true) &&
                !game.syncStatesOptIn && DirectTree.isState(it)) }) {
            "A pasta inclui arquivos fora do perfil. Separe os saves antes de sincronizar."
        }
    }

    private suspend fun syncSet(
        game: MonitoredGameEntity, workDir: File, start: Long, manual: Boolean,
        force: String?, expected: CachedConflictEntity?,
    ): SyncOutcome {
        checkDedicated(game)
        val link = openSet(game)
        val head = link.head()
        val remote = head.tree
        val sizes = link.inspect(game)
        checkedPaths(game, sizes.keys)
        if (remote != null) checkedPaths(game, remote.paths)
        val bytes = maxOf(remote?.bytes ?: 0L, sizes.values.sum())
        val (online, wifi, saving) = readNetworkState()
        val wifiOnly = settingsPrefs?.isWifiOnlyAlways() == true
        if (!NetworkPolicy.canSyncNow(bytes, online, wifi, wifiOnly, saving, manual)) {
            enqueueDeferred(game, "Aguardando rede para o conjunto", bytes, false, NetworkPolicy.requiresWifi(bytes, wifiOnly))
            return recordAndReturn(game, false, "deferred", "Aguardando rede para o conjunto.", 0, start)
        }
        check(workDir.usableSpace > bytes * 6 + 65536) { "Espaço insuficiente para preparar a revisão." }
        val provider = router.providerForName(game.accessLayer)
        suspend fun checkSession() {
            val current = db.monitoredGameDao().getById(game.id)
            check(current != null && effectiveGame(current) == game && !busy(game)) { "A sessão ou o perfil mudou." }
        }
        checkSession()
        val staged = stageLocalFiles(game, provider, workDir)
        val local = SetTree.local(staged)
        check(sizes == local.files.associate { it.path to it.size } && link.inspect(game) == sizes)
        val decision = SaveSetPolicy.decide(link.comparisonBase(head), local.content, remote?.content, true, true, busy(game))
        val tag = "set:${head.revision}"
        val dao = db.cachedConflictDao()
        val undo = force?.takeIf { it.startsWith("undo:") }?.removePrefix("undo:")
        if (undo != null) {
            val previous = link.undoFiles(game.id, head, local, undo, File(workDir, "undo"))
            checkedPaths(game, previous.map { it.first }.toSet())
            check(File(game.rootPath).usableSpace > SetTree.local(previous).bytes + 65536)
            backupCurrent(game, staged, "Antes de desfazer a escolha")
            checkSession()
            check(link.head().revision == undo) { "A revisão mudou. Compare novamente." }
            applyAndVerify(game, staged, previous, workDir)
            // The old winner remains the base. A concurrent change becomes a conflict.
            return syncSet(game, File(workDir, "after-undo").apply { mkdirs() }, start, true, null, null)
        }
        val choice = if (force == null) decision else {
            check(expected != null && expected.localSha256 == local.content && expected.remoteSha256 == tag &&
                expected.remotePath == "set/${head.set}" && decision == SaveSetPolicy.Decision.CONFLICT) {
                "A escolha mudou. Compare os dois progressos novamente."
            }
            if (force == "push") SaveSetPolicy.Decision.PUBLISH else SaveSetPolicy.Decision.APPLY
        }
        if (expected != null) {
            check(remote != null && remote.paths == local.paths) {
                "As versões têm arquivos diferentes. Confira os backups antes de escolher."
            }
        }
        var transferred = 0L
        var revision = head.revision
        var finalFiles = staged
        when (choice) {
            SaveSetPolicy.Decision.WAIT -> return recordAndReturn(game, true, "noop", "Aguardando o primeiro save.", 0, start)
            SaveSetPolicy.Decision.DEFER -> error("Cópia ausente ou jogo aberto. Confira o progresso antes de continuar.")
            SaveSetPolicy.Decision.CONFLICT -> {
                val existing = dao.getOpenForGame(game.id)
                val row = CachedConflictEntity(
                    id = existing?.id ?: 0, gameId = game.id, gameTitle = game.title,
                    localDeviceName = secretStore.getDeviceName(), localModifiedAtMs = staged.maxOf { it.second.lastModified() },
                    localSizeBytes = local.bytes, localFileCount = local.files.size, localSha256 = requireNotNull(local.content),
                    remoteDeviceName = head.origin, remotePath = "set/${head.set}",
                    remoteModifiedAtMs = runCatching { java.time.Instant.parse(head.created).toEpochMilli() }.getOrDefault(0L),
                    remoteSizeBytes = requireNotNull(remote).bytes, remoteFileCount = remote.files.size, remoteSha256 = tag,
                )
                if (existing == null) dao.insert(row) else dao.update(row)
                val current = requireNotNull(db.monitoredGameDao().getById(game.id))
                db.monitoredGameDao().update(current.copy(lastKnownStatus = SyncStateBadge.CONFLICT.name))
                return recordAndReturn(game, false, "conflict", "Escolha o progresso em Pendências.", 0, start, true)
            }
            SaveSetPolicy.Decision.PUBLISH -> {
                when (val sanity = SaveSanityCheck.validate(staged)) {
                    is SanityResult.Blocked -> error(sanity.reason)
                    is SanityResult.Safe -> Unit
                }
                checkSession()
                val repeated = stageLocalFiles(game, provider, File(workDir, "stable"))
                check(SetTree.local(repeated).content == local.content) { "Save em gravação. Tente novamente." }
                val alternate = if (expected != null) link.transport.download(head, File(workDir, "alternative")) else null
                val operation = link.operation(requireNotNull(local.content), head)
                if (alternate != null) {
                    link.preserveChoice(game.id, alternate, requireNotNull(local.content),
                        requireNotNull(remote?.content), operation = operation)
                }
                checkSession()
                revision = link.transport.publish(head, local, staged.toMap(), operation)
                transferred = local.bytes
            }
            SaveSetPolicy.Decision.APPLY -> {
                requireNotNull(remote)
                check(remote.paths.containsAll(local.paths)) { "A troca removeria arquivos. Confira o histórico." }
                check(File(game.rootPath).usableSpace > remote.bytes + 65536)
                val incoming = link.transport.download(head, File(workDir, "incoming"))
                checkSession()
                check(link.head().revision == revision && link.inspect(game) == sizes) { "O progresso mudou." }
                if (expected != null) {
                    link.preserveChoice(game.id, staged, requireNotNull(remote.content),
                        requireNotNull(local.content), revision = requireNotNull(head.revision))
                    checkSession()
                }
                backupCurrent(game, staged, "Antes de aplicar conjunto")
                applyAndVerify(game, staged, incoming, workDir)
                finalFiles = incoming
                transferred = remote.bytes
            }
            SaveSetPolicy.Decision.CONFIRM -> Unit
        }
        checkSession()
        val final = if (choice == SaveSetPolicy.Decision.CONFIRM) head else link.head()
        val result = requireNotNull(final.tree)
        check(final.revision == revision && result.content == (if (choice == SaveSetPolicy.Decision.PUBLISH) local.content else remote?.content))
        if (choice != SaveSetPolicy.Decision.CONFIRM || !final.confirmed) {
            val readBack = stageLocalFiles(game, provider, File(workDir, "confirm"))
            check(SetTree.local(readBack).content == result.content &&
                link.inspect(game) == result.files.associate { it.path to it.size }) {
                "O aparelho ainda precisa confirmar a versão."
            }
            checkSession()
            link.acknowledge(final)
            if (!final.confirmed) link.transport.confirm(final)
            val latest = link.head()
            check(latest.revision == revision && latest.confirmed) { "Uma nova revisão está disponível." }
        }
        link.acknowledge(final)
        val current = requireNotNull(db.monitoredGameDao().getById(game.id))
        check(effectiveGame(current) == game)
        db.monitoredGameDao().update(current.copy(lastSyncedHash = treeIdentity(finalFiles),
            lastSyncedRemoteTag = "set:$revision", lastSyncedAt = System.currentTimeMillis(),
            lastKnownStatus = SyncStateBadge.SYNCED.name))
        updateTrackedFiles(game.id, finalFiles)
        dao.markAllResolvedForGame(game.id)
        db.syncQueueDao().clearForGame(game.id)
        return recordAndReturn(game, true, "synced", "Conjunto confirmado neste Android.", transferred, start)
    }

    private fun buildWebDav(): WebDavClient? {
        val url = secretStore.getWebDavBaseUrl() ?: secretStore.getServerUrl() ?: return null
        val user = secretStore.getWebDavUsername() ?: return null
        val pass = secretStore.getWebDavPassword() ?: return null
        return WebDavClient(url, user, pass)
    }

    private fun readNetworkState(): Triple<Boolean, Boolean, Boolean> {
        val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager
        val pm = context.getSystemService(Context.POWER_SERVICE) as? PowerManager
        val active = cm?.activeNetwork
        val caps = active?.let { cm.getNetworkCapabilities(it) }
        val isConnected = caps != null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
        val isUnmetered = caps?.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED) == true
        val isPowerSave = pm?.isPowerSaveMode == true
        return Triple(isConnected, isUnmetered, isPowerSave)
    }

    suspend fun deferSession(game: MonitoredGameEntity) {
        enqueueDeferred(game, "Aguardando sincronização em segundo plano", 0L, game.accessLayer == "SHIZUKU", false)
    }

    private suspend fun enqueueDeferred(
        game: MonitoredGameEntity,
        reason: String,
        estimatedBytes: Long,
        requiresShizuku: Boolean,
        requiresWifi: Boolean,
    ) {
        db.syncQueueDao().replaceForGame(
            SyncQueueEntity(
                gameId = game.id,
                direction = "sync",
                reason = reason,
                estimatedBytes = estimatedBytes,
                requiresShizuku = requiresShizuku,
                requiresWifi = requiresWifi,
            ),
        )
    }

    suspend fun syncGame(
        game: MonitoredGameEntity,
        forceDirection: String? = null,
        isManualTrigger: Boolean = true,
        expectedConflict: CachedConflictEntity? = null,
    ): SyncOutcome = operationLock.withLock {
        val current = db.monitoredGameDao().getById(game.id)
            ?: return@withLock SyncOutcome(game.id, false, "missing", "Jogo removido.")
        if (!SyncPolicy.allowed(current.enabled, current.syncMode, isManualTrigger)) {
            db.syncQueueDao().clearForGame(game.id)
            return@withLock SyncOutcome(game.id, false, "disabled", "Sincronização desativada.")
        }
        if (busy(current)) return@withLock SyncOutcome(game.id, false, "playing", "Feche o jogo para sincronizar.")
        if (expectedConflict != null &&
            (forceDirection !in listOf("pull", "push") || !isManualTrigger ||
                db.cachedConflictDao().getOpenForGame(current.id) != expectedConflict)
        ) {
            return@withLock SyncOutcome(game.id, false, "stale", "A escolha mudou. Confira as versões novamente.")
        }
        val outcome = syncLocked(current, SyncPolicy.direction(forceDirection, isManualTrigger), isManualTrigger, expectedConflict)
        if (expectedConflict != null && outcome.success) db.cachedConflictDao().markResolved(expectedConflict.id)
        outcome
    }

    private suspend fun syncLocked(
        game: MonitoredGameEntity,
        forceDirection: String?,
        isManualTrigger: Boolean,
        expectedConflict: CachedConflictEntity?,
    ): SyncOutcome = withContext(Dispatchers.IO) {
        val start = System.currentTimeMillis()
        val provider = router.providerForName(game.accessLayer)
        if (forceDirection?.startsWith("undo:") == true && !setFile(game.id).exists()) {
            return@withContext SyncOutcome(game.id, false, "blocked", "Vínculo indisponível.")
        }
        if (!provider.isAvailable()) {
            if (game.accessLayer == "SHIZUKU") {
                enqueueDeferred(
                    game = game,
                    reason = "Shizuku inativo",
                    estimatedBytes = 0L,
                    requiresShizuku = true,
                    requiresWifi = false,
                )
            }
            val status = if (game.accessLayer == "ROOT") SyncStateBadge.BLOCKED_ROOT.name else game.lastKnownStatus
            db.monitoredGameDao().update(game.copy(lastKnownStatus = status))
            return@withContext recordAndReturn(
                game,
                false,
                "blocked",
                if (game.accessLayer == "ROOT") "Requer Root (UID 0)." else "Shizuku inativo — adicionado à fila.",
                0L,
                start,
            )
        }

        val guard = ApplyGuard(context.filesDir, game.id)
        if (guard.pending) {
            val checkDir = File(context.cacheDir, "verify_restore_${game.id}")
            try {
                val current = stageLocalFiles(effectiveGame(game), provider, checkDir)
                if (!guard.recover(treeIdentity(current))) {
                    return@withContext SyncOutcome(game.id, false, "partial", "Restauração interrompida. Confira os backups do jogo.")
                }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                return@withContext SyncOutcome(game.id, false, "partial", "Não foi possível validar o save restaurado.")
            } finally {
                checkDir.deleteRecursively()
            }
        }

        // Trava anti-colisão obrigatória para RetroArch com Cloud Sync nativo ativo
        if (game.serverBucket.equals(ServerBucket.RETROARCH.pathPrefix, ignoreCase = true)) {
            val inspection = RetroArchConfigLocator.inspect(router)
            if (inspection != null && inspection.config.isCloudSyncCollisionBlocked) {
                return@withContext recordAndReturn(
                    game,
                    false,
                    "retroarch_blocked",
                    "Cloud Sync nativo do RetroArch ativo no retroarch.cfg — desative-o para evitar colisão.",
                    0L,
                    start,
                )
            }
        }

        val wifiOnlyAlways = settingsPrefs?.isWifiOnlyAlways() == true
        val (isConnected, isUnmetered, isPowerSave) = readNetworkState()
        if (setFile(game.id).exists()) {
            try {
                val current = effectiveGame(game)
                val binding = openSet(current)
                // The provider and server identity must still match before an
                // offline launch can rely on this installation's last receipt.
                check(binding.base != null || game.lastSyncedHash == null)
                if (!isConnected) binding.inspect(current)
            } catch (_: Exception) {
                return@withContext SyncOutcome(game.id, false, "blocked", "Confira a pasta, o perfil e o pareamento.")
            }
        }
        if (!NetworkPolicy.canSyncNow(
                estimatedBytes = 0L,
                isConnected = isConnected,
                isUnmeteredWifi = isUnmetered,
                wifiOnlyAlways = wifiOnlyAlways,
                isPowerSaveMode = isPowerSave,
                isManualTrigger = isManualTrigger,
            )
        ) {
            val reason = when {
                !isConnected -> "Sem conexão de rede"
                !isManualTrigger && isPowerSave -> "Economia de bateria ativa"
                else -> "Aguardando Wi-Fi"
            }
            enqueueDeferred(
                game = game,
                reason = reason,
                estimatedBytes = 0L,
                requiresShizuku = game.accessLayer == "SHIZUKU",
                requiresWifi = wifiOnlyAlways,
            )
            return@withContext recordAndReturn(game, false, "deferred", "$reason — adicionado à fila.", 0L, start)
        }

        val effGame = effectiveGame(game)
        val workDir = File(context.cacheDir, "sync_${game.id}_${System.currentTimeMillis()}").apply { mkdirs() }
        try {
            if (setFile(game.id).exists()) {
                return@withContext syncSet(effGame, workDir, start, isManualTrigger, forceDirection, expectedConflict)
            }
            val webDav = buildWebDav()
                ?: return@withContext recordAndReturn(game, false, "unpaired", "WebDAV não configurado.", 0L, start)
            val adapter = adapterFor(effGame.serverBucket)
            val staged = stageLocalFiles(effGame, provider, workDir)
            val localHash = if (staged.isEmpty()) "" else computeTreeHash(staged)
            val localBytes = staged.sumOf { it.second.length() }
            val localModifiedMs = staged.maxOfOrNull { it.second.lastModified() } ?: 0L
            val remote = adapter.findLatestRemote(effGame, webDav)

            if (expectedConflict != null && !expectedConflict.matchesCopies(localHash, remote, remote?.let(::remoteTagOf))) {
                return@withContext recordAndReturn(game, false, "stale",
                    "O progresso mudou. Sincronize novamente para comparar as versões.", 0L, start)
            }
            val estimatedBytes = maxOf(localBytes, remote?.sizeBytes ?: 0L)
            if (!NetworkPolicy.canSyncNow(
                    estimatedBytes = estimatedBytes,
                    isConnected = isConnected,
                    isUnmeteredWifi = isUnmetered,
                    wifiOnlyAlways = wifiOnlyAlways,
                    isPowerSaveMode = isPowerSave,
                    isManualTrigger = isManualTrigger,
                )
            ) {
                val requiresWifi = NetworkPolicy.requiresWifi(estimatedBytes, wifiOnlyAlways)
                val reason = if (requiresWifi) "Save > 10 MB aguardando Wi-Fi" else "Aguardando rede"
                enqueueDeferred(
                    game = game,
                    reason = reason,
                    estimatedBytes = estimatedBytes,
                    requiresShizuku = game.accessLayer == "SHIZUKU",
                    requiresWifi = requiresWifi,
                )
                return@withContext recordAndReturn(game, false, "deferred", "$reason — adicionado à fila.", 0L, start)
            }

            if (busy(game)) return@withContext recordAndReturn(game, false, "playing", "Jogo aberto. Sincronização adiada.", 0L, start)
            if (forceDirection == "push") {
                return@withContext executePush(effGame, adapter, staged, localHash, webDav, workDir, start, remote)
            }
            if (forceDirection == "pull") {
                if (remote == null) {
                    return@withContext recordAndReturn(game, false, "pull", "Nenhum save na nuvem.", 0L, start)
                }
                return@withContext executePull(effGame, adapter, staged, remote, webDav, workDir, start)
            }

            if (remote == null) {
                if (!game.lastSyncedRemoteTag.isNullOrBlank()) {
                    return@withContext recordAndReturn(game, false, "missing_remote",
                        "A cópia da nuvem desapareceu. Verifique antes de reenviar.", 0L, start)
                }
                if (staged.isEmpty()) {
                    return@withContext recordAndReturn(game, true, "noop", "Sem saves locais ou remotos.", 0L, start)
                }
                return@withContext executePush(effGame, adapter, staged, localHash, webDav, workDir, start, remote)
            }

            val remoteTag = remoteTagOf(remote)
            val decision = ConflictPolicyResolver.evaluateThreeWayDual(
                baseLocalHash = game.lastSyncedHash,
                baseRemoteTag = game.lastSyncedRemoteTag,
                localHash = localHash,
                remoteTag = remoteTag,
                remoteContentSha256 = remote.sha256,
                localModifiedMs = localModifiedMs,
                remoteModifiedMs = remote.modifiedAtMs,
                policy = ConflictPolicy.fromApi(game.conflictPolicy),
            )

            when (decision) {
                is ThreeWayDecision.UpToDate -> {
                    db.monitoredGameDao().update(
                        game.copy(lastSyncedHash = localHash, lastSyncedRemoteTag = remoteTag,
                            lastSyncedAt = System.currentTimeMillis(), lastKnownStatus = SyncStateBadge.SYNCED.name),
                    )
                    db.syncQueueDao().clearForGame(game.id)
                    recordAndReturn(game, true, "synced", "Já está em dia.", 0L, start)
                }
                is ThreeWayDecision.Pull -> executePull(effGame, adapter, staged, remote, webDav, workDir, start)
                is ThreeWayDecision.Push -> executePush(effGame, adapter, staged, localHash, webDav, workDir, start, remote)
                is ThreeWayDecision.Conflict -> when (decision.autoResolution) {
                    AutoResolution.KEEP_LOCAL -> executePush(effGame, adapter, staged, localHash, webDav, workDir, start, remote)
                    AutoResolution.USE_CLOUD -> executePull(effGame, adapter, staged, remote, webDav, workDir, start)
                    null -> {
                        val existingConflict = db.cachedConflictDao().getOpenForGame(game.id)
                        val updatedConflict = CachedConflictEntity(
                            id = existingConflict?.id ?: 0L,
                            gameId = game.id,
                            gameTitle = game.title,
                            localDeviceName = secretStore.getDeviceName(),
                            localModifiedAtMs = localModifiedMs,
                            localSizeBytes = localBytes,
                            localFileCount = staged.size,
                            localSha256 = localHash,
                            remoteDeviceName = remote.sourceDevice,
                            remotePath = remote.remotePath,
                            remoteModifiedAtMs = remote.modifiedAtMs,
                            remoteSizeBytes = remote.sizeBytes,
                            remoteFileCount = staged.size.coerceAtLeast(1),
                            remoteSha256 = remoteTag,
                            detectedAtMs = System.currentTimeMillis(),
                            resolved = false,
                        )
                        if (existingConflict != null) {
                            db.cachedConflictDao().update(updatedConflict)
                        } else {
                            db.cachedConflictDao().insert(updatedConflict)
                        }
                        db.monitoredGameDao().update(game.copy(lastKnownStatus = SyncStateBadge.CONFLICT.name))
                        recordAndReturn(
                            game,
                            false,
                            "conflict",
                            "Divergência detectada — escolha qual versão manter.",
                            0L,
                            start,
                            conflictOpened = true,
                        )
                    }
                }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (SyncPolicy.retry(game.syncMode, e)) {
                enqueueDeferred(game, "Transferência interrompida", 0L, game.accessLayer == "SHIZUKU", wifiOnlyAlways)
            }
            recordAndReturn(game, false, "error", e.message ?: "Erro durante sincronização.", 0L, start)
        } finally {
            workDir.deleteRecursively()
        }
    }

    suspend fun resolveConflict(
        conflict: CachedConflictEntity,
        action: ConflictResolutionAction,
    ): SyncOutcome = withContext(Dispatchers.IO) {
        val game = db.monitoredGameDao().getById(conflict.gameId)
            ?: return@withContext SyncOutcome(conflict.gameId, false, "error", "Jogo não encontrado.")
        when (action) {
            is ConflictResolutionAction.KeepLocal -> {
                syncGame(game, forceDirection = "push", expectedConflict = conflict)
            }
            is ConflictResolutionAction.UseCloud -> {
                syncGame(game, forceDirection = "pull", expectedConflict = conflict)
            }
            is ConflictResolutionAction.DownloadCopy -> {
                if (setFile(game.id).exists()) return@withContext SyncOutcome(
                    game.id, false, "blocked", "Use o histórico de conjuntos para obter uma cópia.")
                val webDav = buildWebDav()
                    ?: return@withContext SyncOutcome(game.id, false, "error", "WebDAV não configurado.")
                val downloadsDir = File(
                    Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
                    "MemCard/${game.title.lowercase().replace(Regex("[^a-z0-9]+"), "-")}",
                ).apply { mkdirs() }
                val dest = File(downloadsDir, conflict.remotePath.substringAfterLast('/'))
                val bytes = webDav.downloadToFile(conflict.remotePath, dest)
                SyncOutcome(game.id, true, "download_copy", "Cópia salva em Downloads/MemCard/", bytesTransferred = bytes)
            }
        }
    }

    private suspend fun backupCurrent(game: MonitoredGameEntity, localStaged: List<Pair<String, File>>, label: String) {
        if (localStaged.isNotEmpty()) {
            val snap = ringBuffer.createSnapshot(game.id, localStaged)
            db.localSafetyBackupDao().insert(
                LocalSafetyBackupEntity(
                    gameId = game.id,
                    createdAt = snap.createdAtMs,
                    trigger = label,
                    archivePath = snap.file.absolutePath,
                    sha256 = snap.sha256,
                    sizeBytes = snap.sizeBytes,
                ),
            )
            trimBackupRows(game.id)
        }
    }

    suspend fun restoreLocalBackup(game: MonitoredGameEntity, backup: LocalSafetyBackupEntity): SyncOutcome =
        operationLock.withLock {
            val current = db.monitoredGameDao().getById(game.id)
                ?: return@withLock SyncOutcome(game.id, false, "missing", "Jogo removido.")
            if (busy(current) || backup.gameId != current.id) {
                return@withLock SyncOutcome(game.id, false, "blocked", "Restauração indisponível.")
            }
            restoreLocked(current, backup)
        }

    private suspend fun restoreLocked(game: MonitoredGameEntity, backup: LocalSafetyBackupEntity): SyncOutcome =
        withContext(Dispatchers.IO) {
            val start = System.currentTimeMillis()
            val provider = router.providerForName(game.accessLayer)
            val tmp = File(context.cacheDir, "restore_${game.id}_${System.currentTimeMillis()}").apply { mkdirs() }
            try {
                val archive = File(backup.archivePath)
                val files = ringBuffer.restoreSnapshot(archive, File(tmp, "extract"), backup.sha256)
                check(files.isNotEmpty() && !busy(game)) { "Restauração interrompida." }
                val current = effectiveGame(game)
                val previous = stageLocalFiles(current, provider, File(tmp, "previous"))
                val restoredPairs = files.map { rel -> rel to File(File(tmp, "extract"), rel) }
                backupCurrent(game, previous, "Antes de restaurar")
                applyAndVerify(current, previous, restoredPairs, tmp)
                db.monitoredGameDao().update(
                    game.copy(
                        // Preserve the last common base until a successful transfer.
                        lastKnownStatus = SyncStateBadge.PUSH_NEEDED.name,
                    ),
                )
                updateTrackedFiles(game.id, restoredPairs)
                recordAndReturn(game, true, "restore", "${files.size} arquivo(s) restaurado(s) offline.", backup.sizeBytes, start)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                recordAndReturn(game, false, "restore", e.message ?: "Falha ao restaurar backup.", 0L, start)
            } finally {
                tmp.deleteRecursively()
            }
        }

    suspend fun checkRemoteHasNewer(game: MonitoredGameEntity): RemoteSaveMeta? = withContext(Dispatchers.IO) {
        if (setFile(game.id).exists()) {
            val head = try {
                openSet(effectiveGame(game)).head()
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                // A foreground notification is advisory. Never fall back to the
                // legacy remote or launch a transfer while the game is running.
                return@withContext null
            }
            if (head.tree == null || game.lastSyncedRemoteTag == "set:${head.revision}") return@withContext null
            return@withContext RemoteSaveMeta("set/${head.set}", "main", head.tree.bytes, 0,
                "set:${head.revision}", sourceDevice = head.origin)
        }
        val webDav = buildWebDav() ?: return@withContext null
        val effGame = effectiveGame(game)
        val remote = runCatching { adapterFor(effGame.serverBucket).findLatestRemote(effGame, webDav) }.getOrNull()
            ?: return@withContext null
        val remoteTag = remoteTagOf(remote)
        if (!game.lastSyncedRemoteTag.isNullOrBlank() && remoteTag != game.lastSyncedRemoteTag) remote else null
    }

    private suspend fun executePush(
        game: MonitoredGameEntity,
        adapter: BucketAdapter,
        staged: List<Pair<String, File>>,
        localHash: String,
        webDav: WebDavClient,
        workDir: File,
        start: Long,
        expectedRemote: RemoteSaveMeta?,
    ): SyncOutcome {
        when (val sanity = SaveSanityCheck.validate(staged)) {
            is SanityResult.Blocked -> return recordAndReturn(game, false, "sanity_blocked", sanity.reason, 0L, start)
            is SanityResult.Safe -> Unit
        }
        check(adapter.findLatestRemote(game, webDav) == expectedRemote) {
            "A nuvem mudou. Sincronize novamente para comparar as versões."
        }
        check(!busy(game)) { "Jogo reaberto. Envio adiado." }
        val pushed = adapter.packAndPush(game, staged, secretStore.getDeviceSlug(), webDav, workDir)
        val authoritative = adapter.findLatestRemote(game, webDav)
            ?: error("Envio sem confirmação do servidor.")
        if (adapter !is RetroArchDirectAdapter && adapter !is StandaloneDirectAdapter) {
            check(authoritative.remotePath == pushed.remotePath && authoritative.sizeBytes == pushed.sizeBytes) {
                "Outra versão apareceu durante o envio. Verifique as cópias."
            }
        }
        val remoteTag = remoteTagOf(authoritative)
        val persisted = db.monitoredGameDao().getById(game.id) ?: game
        db.monitoredGameDao().update(
            persisted.copy(
                lastSyncedHash = localHash,
                lastSyncedRemoteTag = remoteTag,
                lastSyncedAt = System.currentTimeMillis(),
                lastKnownStatus = SyncStateBadge.SYNCED.name,
            ),
        )
        updateTrackedFiles(game.id, staged)
        db.syncQueueDao().clearForGame(game.id)

        val client = apiClient
        val srv = secretStore.getServerUrl()
        val tok = secretStore.getApiToken()
        if (client != null && !srv.isNullOrBlank() && !tok.isNullOrBlank()) {
            runCatching { client.triggerScan(srv, tok) }
        }

        return recordAndReturn(game, true, "push", "Enviado (${pushed.filename}).", pushed.sizeBytes, start)
    }

    private fun treeIdentity(files: List<Pair<String, File>>): String =
        if (files.isEmpty()) "" else computeTreeHash(files)

    private suspend fun applyAndVerify(
        game: MonitoredGameEntity,
        previous: List<Pair<String, File>>,
        incoming: List<Pair<String, File>>,
        workDir: File,
    ): String {
        val targets = incoming.map { it.first }.toSet()
        check(incoming.isNotEmpty() && targets.size == incoming.size && previous.all { it.first in targets }) {
            "Os conjuntos têm arquivos diferentes. Confira as cópias antes de substituir."
        }
        val current = db.monitoredGameDao().getById(game.id)
        check(current != null && effectiveGame(current) == game && !busy(game)) {
            "O jogo foi aberto ou o perfil mudou. Aplicação adiada."
        }
        val provider = router.providerForName(game.accessLayer)
        val before = treeIdentity(previous)
        val after = treeIdentity(incoming)
        check(treeIdentity(stageLocalFiles(game, provider, File(workDir, "before"))) == before) {
            "O progresso local mudou durante a transferência."
        }
        val guard = ApplyGuard(context.filesDir, game.id)
        guard.begin(before, after)
        for ((rel, file) in incoming) {
            check(!busy(game)) { "Jogo aberto durante a troca. Confira os backups." }
            provider.writeRelativeFileAtomic(game.rootPath, rel, file)
        }
        val observed = stageLocalFiles(game, provider, File(workDir, "verified"))
        guard.verify(after, treeIdentity(observed))
        return after
    }

    private suspend fun executePull(
        game: MonitoredGameEntity,
        adapter: BucketAdapter,
        localStaged: List<Pair<String, File>>,
        remote: RemoteSaveMeta,
        webDav: WebDavClient,
        workDir: File,
        start: Long,
    ): SyncOutcome {
        backupCurrent(game, localStaged, "Antes do Pull")
        val extractDir = File(workDir, "extract")
        val pulled = adapter.pullAndUnpack(game, remote, webDav, extractDir)
        check(pulled.isNotEmpty() && pulled.map { it.first }.distinct().size == pulled.size) {
            "Pacote vazio ou com destinos duplicados."
        }
        check(adapter.findLatestRemote(game, webDav) == remote) {
            "A versão da nuvem mudou durante o download. Nenhum arquivo foi aplicado."
        }
        val pulledLocalHash = applyAndVerify(game, localStaged, pulled, workDir)
        val newRemoteTag = remoteTagOf(remote)
        val persisted = db.monitoredGameDao().getById(game.id) ?: game
        db.monitoredGameDao().update(
            persisted.copy(
                lastSyncedHash = pulledLocalHash,
                lastSyncedRemoteTag = newRemoteTag,
                lastSyncedAt = System.currentTimeMillis(),
                lastKnownStatus = SyncStateBadge.SYNCED.name,
            ),
        )
        updateTrackedFiles(game.id, pulled)
        db.syncQueueDao().clearForGame(game.id)
        return recordAndReturn(game, true, "pull", "Atualizado (${remote.filename}).", remote.sizeBytes, start)
    }

    private suspend fun updateTrackedFiles(gameId: Long, files: List<Pair<String, File>>) {
        db.trackedFileDao().clearForGame(gameId)
        if (files.isEmpty()) return
        val entities = files.map { (rel, file) ->
            TrackedFileEntity(
                gameId = gameId,
                relPath = rel.replace('\\', '/').trimStart('/'),
                sizeBytes = file.length(),
                mtimeMs = file.lastModified(),
                lastSha256 = computeFileSha256(file),
            )
        }
        db.trackedFileDao().upsertAll(entities)
    }

    private suspend fun trimBackupRows(gameId: Long) {
        val rows = db.localSafetyBackupDao().getForGame(gameId)
        if (rows.size <= SafetyRingBuffer.DEFAULT_MAX_SLOTS) return
        rows.drop(SafetyRingBuffer.DEFAULT_MAX_SLOTS).forEach { row ->
            runCatching { File(row.archivePath).delete() }
            db.localSafetyBackupDao().delete(row)
        }
    }

    private fun stageLocalFiles(
        game: MonitoredGameEntity,
        provider: com.memcard.android.access.SaveStorageProvider,
        workDir: File,
    ): List<Pair<String, File>> {
        val entries = provider.listFilesRecursive(game.rootPath, maxDepth = 6)
        val includes = game.includeGlobs.split(',').map { it.trim() }.filter { it.isNotEmpty() }
        val excludes = game.excludeGlobs.split(',').map { it.trim() }.filter { it.isNotEmpty() }
        val matched = GlobMatcher.filterPaths(entries.map { it.relativePath }, includes, excludes).toSet()
        val stageDir = File(workDir, "stage").apply { mkdirs() }
        val out = mutableListOf<Pair<String, File>>()
        for (entry in entries.filter { it.relativePath in matched }) {
            if (game.serverBucket.equals("retroarch", true) && !game.syncStatesOptIn &&
                DirectTree.isState(entry.relativePath)) continue
            if (entry.relativePath.split('/').any { it.startsWith(".memcard-") || it.endsWith(".part") }) continue
            val dest = ZipSafety.resolveSafeChild(stageDir, entry.relativePath)
            provider.readToFile(entry.absolutePath, dest)
            if (entry.lastModifiedMs > 0) dest.setLastModified(entry.lastModifiedMs)
            out.add(entry.relativePath to dest)
        }
        return out
    }

    private suspend fun recordAndReturn(
        game: MonitoredGameEntity,
        success: Boolean,
        action: String,
        message: String,
        bytes: Long,
        startMs: Long,
        conflictOpened: Boolean = false,
    ): SyncOutcome {
        val duration = (System.currentTimeMillis() - startMs).coerceAtLeast(1)
        db.syncAuditLogDao().insert(
            SyncAuditLogEntity(
                gameId = game.id,
                gameTitle = game.title,
                action = action,
                status = if (success) "ok" else if (conflictOpened) "conflict" else "error",
                detail = message,
                bytesTransferred = bytes,
                durationMs = duration,
            ),
        )
        db.syncAuditLogDao().trimToRecent()
        onSyncCompleted?.invoke()
        return SyncOutcome(game.id, success, action, message, bytes, duration, conflictOpened)
    }

    private fun remoteTagOf(remote: RemoteSaveMeta): String =
        remote.etag?.takeIf { it.isNotBlank() } ?: "${remote.filename}:${remote.sizeBytes}:${remote.modifiedAtMs}"

    companion object {
        fun computeFileSha256(file: File): String {
            val md = MessageDigest.getInstance("SHA-256")
            file.inputStream().use { input ->
                val buf = ByteArray(32 * 1024)
                while (true) {
                    val n = input.read(buf)
                    if (n <= 0) break
                    md.update(buf, 0, n)
                }
            }
            return md.digest().joinToString("") { "%02x".format(it) }
        }

        fun computeTreeHash(files: List<Pair<String, File>>): String {
            val md = MessageDigest.getInstance("SHA-256")
            for ((rel, f) in files.sortedBy { it.first }) {
                md.update(rel.replace('\\', '/').toByteArray(Charsets.UTF_8))
                md.update(0.toByte())
                f.inputStream().use { input ->
                    val buf = ByteArray(32 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n <= 0) break
                        md.update(buf, 0, n)
                    }
                }
            }
            return md.digest().joinToString("") { "%02x".format(it) }
        }
    }
}
