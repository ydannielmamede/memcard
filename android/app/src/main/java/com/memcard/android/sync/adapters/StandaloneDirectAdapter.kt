package com.memcard.android.sync.adapters

import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.network.WebDavClient
import com.memcard.android.domain.model.RemoteSaveMeta
import java.io.File

/** Adaptador direto para emuladores standalone em /standalone/<emulador>/. */
class StandaloneDirectAdapter : BucketAdapter {
    override suspend fun findLatestRemote(game: MonitoredGameEntity, webDav: WebDavClient): RemoteSaveMeta? {
        val dir = game.remoteTargetPath.ifBlank { "standalone/${BucketAdapter.sanitizeName(game.title)}" }.trim('/')
        val entries = webDav.list(dir).filter { !it.isDirectory }
        val latest = entries.maxByOrNull { it.modifiedAtMs } ?: return null
        return RemoteSaveMeta(
            remotePath = latest.relativePath,
            filename = latest.name,
            sizeBytes = entries.sumOf { it.sizeBytes },
            modifiedAtMs = latest.modifiedAtMs,
            etag = BucketAdapter.computeDirectoryRemoteTag(entries),
            sourceDevice = "Standalone",
        )
    }

    override suspend fun packAndPush(
        game: MonitoredGameEntity,
        stagedFiles: List<Pair<String, File>>,
        deviceSlug: String,
        webDav: WebDavClient,
        workDir: File,
    ): RemoteSaveMeta {
        val dir = game.remoteTargetPath.ifBlank { "standalone/${BucketAdapter.sanitizeName(game.title)}" }.trim('/')
        var total = 0L
        var lastPath = ""
        var lastName = ""
        for ((rel, file) in stagedFiles) {
            val clean = rel.replace('\\', '/').trimStart('/')
            val remotePath = "$dir/$clean"
            webDav.uploadFileAtomic(file, remotePath)
            total += file.length()
            lastPath = remotePath
            lastName = File(clean).name
        }
        return RemoteSaveMeta(lastPath, lastName, total, System.currentTimeMillis(), null, sourceDevice = deviceSlug)
    }

    override suspend fun pullAndUnpack(
        game: MonitoredGameEntity,
        remote: RemoteSaveMeta,
        webDav: WebDavClient,
        extractDir: File,
    ): List<Pair<String, File>> {
        val dir = game.remoteTargetPath.ifBlank { "standalone/${BucketAdapter.sanitizeName(game.title)}" }.trim('/')
        val entries = webDav.list(dir).filter { !it.isDirectory }
        val out = mutableListOf<Pair<String, File>>()
        for (entry in entries) {
            val dest = File(extractDir, entry.name)
            webDav.downloadToFile(entry.relativePath, dest)
            out.add(entry.name to dest)
        }
        return out
    }
}
