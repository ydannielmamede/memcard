package com.memcard.android.sync.adapters

import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.network.WebDavClient
import com.memcard.android.domain.model.RemoteSaveMeta
import java.io.File

/** Adaptador direto para emuladores standalone em /standalone/<emulador>/. */
class StandaloneDirectAdapter : BucketAdapter {
    override suspend fun findLatestRemote(game: MonitoredGameEntity, webDav: WebDavClient): RemoteSaveMeta? {
        val dir = game.remoteTargetPath.ifBlank { "standalone/${BucketAdapter.sanitizeName(game.title)}" }.trim('/')
        val entries = DirectTree.list(game, dir, webDav::list)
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
            val clean = DirectTree.validate(rel.replace('\\', '/'))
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
        val entries = DirectTree.list(game, dir, webDav::list)
        val files = DirectTree.download(entries, remote.etag, extractDir, webDav::downloadToFile)
        if (findLatestRemote(game, webDav)?.etag != remote.etag) {
            throw java.io.IOException("A pasta mudou durante o download.")
        }
        return files
    }
}
