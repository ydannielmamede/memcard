package com.memcard.android.sync.adapters

import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.network.WebDavClient
import com.memcard.android.domain.model.RemoteSaveMeta
import java.io.File

/**
 * Adaptador direto para /retroarch/saves/<core>/ (e /states/ opt-in).
 * 100% compatível com Desktop e RetroArch 1.22+.
 */
class RetroArchDirectAdapter : BucketAdapter {
    override suspend fun findLatestRemote(game: MonitoredGameEntity, webDav: WebDavClient): RemoteSaveMeta? {
        val dir = game.remoteTargetPath.ifBlank { "retroarch/saves" }.trim('/')
        val entries = webDav.list(dir).filter { !it.isDirectory }
        if (entries.isEmpty()) return null
        val filtered = if (game.syncStatesOptIn) entries else entries.filterNot { isStateFile(it.name) }
        val latest = filtered.maxByOrNull { it.modifiedAtMs } ?: return null
        return RemoteSaveMeta(
            remotePath = latest.relativePath,
            filename = latest.name,
            sizeBytes = filtered.sumOf { it.sizeBytes },
            modifiedAtMs = latest.modifiedAtMs,
            etag = BucketAdapter.computeDirectoryRemoteTag(filtered),
            sourceDevice = "RetroArch",
        )
    }

    override suspend fun packAndPush(
        game: MonitoredGameEntity,
        stagedFiles: List<Pair<String, File>>,
        deviceSlug: String,
        webDav: WebDavClient,
        workDir: File,
    ): RemoteSaveMeta {
        val dir = game.remoteTargetPath.ifBlank { "retroarch/saves" }.trim('/')
        var total = 0L
        var lastPath = ""
        var lastName = ""
        for ((rel, file) in stagedFiles) {
            if (!game.syncStatesOptIn && isStateFile(rel)) continue
            val remotePath = "$dir/${rel.replace('\\', '/').trimStart('/')}"
            webDav.uploadFileAtomic(file, remotePath)
            total += file.length()
            lastPath = remotePath
            lastName = File(rel).name
        }
        return RemoteSaveMeta(lastPath, lastName, total, System.currentTimeMillis(), null, sourceDevice = deviceSlug)
    }

    override suspend fun pullAndUnpack(
        game: MonitoredGameEntity,
        remote: RemoteSaveMeta,
        webDav: WebDavClient,
        extractDir: File,
    ): List<Pair<String, File>> {
        val dir = game.remoteTargetPath.ifBlank { "retroarch/saves" }.trim('/')
        val entries = webDav.list(dir).filter { !it.isDirectory }
            .filter { game.syncStatesOptIn || !isStateFile(it.name) }
        val out = mutableListOf<Pair<String, File>>()
        for (entry in entries) {
            val dest = File(extractDir, entry.name)
            webDav.downloadToFile(entry.relativePath, dest)
            out.add(entry.name to dest)
        }
        return out
    }

    private fun isStateFile(name: String): Boolean {
        val lower = name.lowercase()
        return lower.endsWith(".state") || lower.contains(".state")
    }
}
