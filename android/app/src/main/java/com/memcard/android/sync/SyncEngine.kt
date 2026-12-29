package com.memcard.android.sync

import android.content.Context
import android.os.Environment
import com.memcard.android.access.StorageProviderRouter
import com.memcard.android.data.db.CachedConflictEntity
import com.memcard.android.data.db.LocalSafetyBackupEntity
import com.memcard.android.data.db.MemCardDatabase
import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.db.SyncAuditLogEntity
import com.memcard.android.data.network.WebDavClient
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
import com.memcard.android.domain.policy.SanityResult
import com.memcard.android.domain.policy.SaveSanityCheck
import com.memcard.android.sync.adapters.AndroidZipAdapter
import com.memcard.android.sync.adapters.BucketAdapter
import com.memcard.android.sync.adapters.JksvRecompZipAdapter
import com.memcard.android.sync.adapters.LudusaviPcZipAdapter
import com.memcard.android.sync.adapters.RetroArchDirectAdapter
import com.memcard.android.sync.adapters.StandaloneDirectAdapter
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.security.MessageDigest

class SyncEngine(
    private val context: Context,
    private val db: MemCardDatabase,
    private val secretStore: SecretStore,
    private val router: StorageProviderRouter,
    val ringBuffer: SafetyRingBuffer = SafetyRingBuffer(File(context.filesDir, "safety_backups")),
    private val onSyncCompleted: (() -> Unit)? = null,
) {
    private val ludusaviCache = File(context.filesDir, "ludusavi_templates")

    private fun adapterFor(bucket: String): BucketAdapter = when (bucket.lowercase()) {
        ServerBucket.RETROARCH.pathPrefix -> RetroArchDirectAdapter()
        ServerBucket.STANDALONE.pathPrefix -> StandaloneDirectAdapter()
        ServerBucket.JKSV.pathPrefix -> JksvRecompZipAdapter()
        ServerBucket.PC.pathPrefix -> LudusaviPcZipAdapter(ludusaviCache)
        else -> AndroidZipAdapter()
    }

    private fun buildWebDav(): WebDavClient? {
        val url = secretStore.getWebDavBaseUrl() ?: secretStore.getServerUrl() ?: return null
        val user = secretStore.getWebDavUsername() ?: return null
        val pass = secretStore.getWebDavPassword() ?: return null
        return WebDavClient(url, user, pass)
    }

    suspend fun syncGame(
        game: MonitoredGameEntity,
        forceDirection: String? = null,
    ): SyncOutcome = withContext(Dispatchers.IO) {
        val start = System.currentTimeMillis()
        val provider = router.providerForName(game.accessLayer)
        if (!provider.isAvailable()) {
            val status = if (game.accessLayer == "ROOT") SyncStateBadge.BLOCKED_ROOT.name else game.lastKnownStatus
            db.monitoredGameDao().update(game.copy(lastKnownStatus = status))
            return@withContext recordAndReturn(
                game, false, "blocked",
                if (game.accessLayer == "ROOT") "Requer Root (UID 0)." else "Shizuku inativo — adicionado à fila.",
                0L, start,
            )
        }
        val webDav = buildWebDav()
            ?: return@withContext recordAndReturn(game, false, "unpaired", "WebDAV não configurado.", 0L, start)

        val workDir = File(context.cacheDir, "sync_${game.id}_${System.currentTimeMillis()}").apply { mkdirs() }
        try {
            val adapter = adapterFor(game.serverBucket)
            val staged = stageLocalFiles(game, provider, workDir)
            val localHash = computeTreeHash(staged)
            val localBytes = staged.sumOf { it.second.length() }
            val localModifiedMs = staged.maxOfOrNull { it.second.lastModified() } ?: 0L
            val remote = adapter.findLatestRemote(game, webDav)

            if (forceDirection == "push") {
                return@withContext executePush(game, adapter, staged, localHash, webDav, workDir, start)
            }
            if (forceDirection == "pull") {
                if (remote == null) {
                    return@withContext recordAndReturn(game, false, "pull", "Nenhum save na nuvem.", 0L, start)
                }
                return@withContext executePull(game, adapter, staged, remote, webDav, workDir, start)
            }

            if (remote == null) {
                if (staged.isEmpty()) {
                    return@withContext recordAndReturn(game, true, "noop", "Sem saves locais ou remotos.", 0L, start)
                }
                return@withContext executePush(game, adapter, staged, localHash, webDav, workDir, start)
            }

            val remoteHash = remote.etag ?: "${remote.filename}:${remote.sizeBytes}:${remote.modifiedAtMs}"
            val decision = ConflictPolicyResolver.evaluateThreeWay(
                baseHash = game.lastSyncedHash,
                localHash = if (staged.isEmpty()) "" else localHash,
                remoteHash = remoteHash,
                localModifiedMs = localModifiedMs,
                remoteModifiedMs = remote.modifiedAtMs,
                policy = ConflictPolicy.fromApi(game.conflictPolicy),
            )

            when (decision) {
                is ThreeWayDecision.UpToDate -> {
                    db.monitoredGameDao().update(
                        game.copy(lastSyncedAt = System.currentTimeMillis(), lastKnownStatus = SyncStateBadge.SYNCED.name),
                    )
                    recordAndReturn(game, true, "synced", "Já está em dia.", 0L, start)
                }
                is ThreeWayDecision.Pull -> executePull(game, adapter, staged, remote, webDav, workDir, start)
                is ThreeWayDecision.Push -> executePush(game, adapter, staged, localHash, webDav, workDir, start)
                is ThreeWayDecision.Conflict -> when (decision.autoResolution) {
                    AutoResolution.KEEP_LOCAL -> executePush(game, adapter, staged, localHash, webDav, workDir, start)
                    AutoResolution.USE_CLOUD -> executePull(game, adapter, staged, remote, webDav, workDir, start)
                    null -> {
                        db.cachedConflictDao().insert(
                            CachedConflictEntity(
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
                                remoteSha256 = remoteHash,
                            ),
                        )
                        db.monitoredGameDao().update(game.copy(lastKnownStatus = SyncStateBadge.CONFLICT.name))
                        recordAndReturn(
                            game, false, "conflict",
                            "Divergência detectada — escolha qual versão manter.",
                            0L, start, conflictOpened = true,
                        )
                    }
                }
            }
        } catch (e: Throwable) {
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
                val res = syncGame(game, forceDirection = "push")
                if (res.success) db.cachedConflictDao().markResolved(conflict.id)
                res
            }
            is ConflictResolutionAction.UseCloud -> {
                val res = syncGame(game, forceDirection = "pull")
                if (res.success) db.cachedConflictDao().markResolved(conflict.id)
                res
            }
            is ConflictResolutionAction.DownloadCopy -> {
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

    suspend fun restoreLocalBackup(game: MonitoredGameEntity, backup: LocalSafetyBackupEntity): SyncOutcome =
        withContext(Dispatchers.IO) {
            val start = System.currentTimeMillis()
            val provider = router.providerForName(game.accessLayer)
            val tmp = File(context.cacheDir, "restore_${game.id}_${System.currentTimeMillis()}").apply { mkdirs() }
            try {
                val files = ringBuffer.restoreSnapshot(File(backup.archivePath), tmp)
                for (rel in files) {
                    val destPath = "${game.rootPath.trimEnd('/')}/$rel"
                    provider.writeFromFileAtomic(File(tmp, rel), destPath)
                }
                recordAndReturn(game, true, "restore", "${files.size} arquivo(s) restaurado(s) offline.", backup.sizeBytes, start)
            } catch (e: Throwable) {
                recordAndReturn(game, false, "restore", e.message ?: "Falha ao restaurar backup.", 0L, start)
            } finally {
                tmp.deleteRecursively()
            }
        }

    suspend fun checkRemoteHasNewer(game: MonitoredGameEntity): RemoteSaveMeta? = withContext(Dispatchers.IO) {
        val webDav = buildWebDav() ?: return@withContext null
        val remote = runCatching { adapterFor(game.serverBucket).findLatestRemote(game, webDav) }.getOrNull()
            ?: return@withContext null
        val remoteTag = remote.etag ?: "${remote.filename}:${remote.sizeBytes}:${remote.modifiedAtMs}"
        if (game.lastSyncedHash != null && remoteTag != game.lastSyncedHash) remote else null
    }

    private suspend fun executePush(
        game: MonitoredGameEntity,
        adapter: BucketAdapter,
        staged: List<Pair<String, File>>,
        localHash: String,
        webDav: WebDavClient,
        workDir: File,
        start: Long,
    ): SyncOutcome {
        when (val sanity = SaveSanityCheck.validate(staged)) {
            is SanityResult.Blocked -> return recordAndReturn(game, false, "sanity_blocked", sanity.reason, 0L, start)
            is SanityResult.Safe -> Unit
        }
        val pushed = adapter.packAndPush(game, staged, secretStore.getDeviceSlug(), webDav, workDir)
        db.monitoredGameDao().update(
            game.copy(
                lastSyncedHash = pushed.etag ?: "${pushed.filename}:${pushed.sizeBytes}:${pushed.modifiedAtMs}",
                lastSyncedAt = System.currentTimeMillis(),
                lastKnownStatus = SyncStateBadge.SYNCED.name,
            ),
        )
        return recordAndReturn(game, true, "push", "Enviado (${pushed.filename}).", pushed.sizeBytes, start)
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
        if (localStaged.isNotEmpty()) {
            val snap = ringBuffer.createSnapshot(game.id, localStaged)
            db.localSafetyBackupDao().insert(
                LocalSafetyBackupEntity(
                    gameId = game.id,
                    createdAt = snap.createdAtMs,
                    trigger = "Antes do Pull",
                    archivePath = snap.file.absolutePath,
                    sha256 = snap.sha256,
                    sizeBytes = snap.sizeBytes,
                ),
            )
            trimBackupRows(game.id)
        }
        val extractDir = File(workDir, "extract")
        val pulled = adapter.pullAndUnpack(game, remote, webDav, extractDir)
        val provider = router.providerForName(game.accessLayer)
        for ((rel, file) in pulled) {
            val dest = "${game.rootPath.trimEnd('/')}/${rel.replace('\\', '/').trimStart('/')}"
            provider.writeFromFileAtomic(file, dest)
        }
        val newTag = remote.etag ?: "${remote.filename}:${remote.sizeBytes}:${remote.modifiedAtMs}"
        db.monitoredGameDao().update(
            game.copy(
                lastSyncedHash = newTag,
                lastSyncedAt = System.currentTimeMillis(),
                lastKnownStatus = SyncStateBadge.SYNCED.name,
            ),
        )
        return recordAndReturn(game, true, "pull", "Atualizado (${remote.filename}).", remote.sizeBytes, start)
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
            val dest = ZipSafety.resolveSafeChild(stageDir, entry.relativePath)
            provider.readToFile(entry.absolutePath, dest)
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

    companion object {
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
