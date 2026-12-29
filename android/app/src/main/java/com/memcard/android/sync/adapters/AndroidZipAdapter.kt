package com.memcard.android.sync.adapters

import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.network.WebDavClient
import com.memcard.android.domain.model.RemoteSaveMeta
import com.memcard.android.sync.ZipSafety
import java.io.File
import java.io.FileOutputStream
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream

/**
 * Adaptador para o novo bucket oficial /android/<Jogo>/.
 * Formato: <Android - slug - timestamp>.zip com layout plano + .memcard-android.json.
 */
class AndroidZipAdapter : BucketAdapter {
    override suspend fun findLatestRemote(game: MonitoredGameEntity, webDav: WebDavClient): RemoteSaveMeta? {
        val dir = game.remoteTargetPath.ifBlank { "android/${BucketAdapter.sanitizeName(game.title)}" }
        val entries = webDav.list(dir)
            .filter { !it.isDirectory && it.name.endsWith(".zip", ignoreCase = true) }
            .sortedByDescending { it.modifiedAtMs }
        val latest = entries.firstOrNull() ?: return null
        return RemoteSaveMeta(
            remotePath = latest.relativePath,
            filename = latest.name,
            sizeBytes = latest.sizeBytes,
            modifiedAtMs = latest.modifiedAtMs,
            etag = latest.etag,
            sourceDevice = inferDevice(latest.name),
        )
    }

    override suspend fun packAndPush(
        game: MonitoredGameEntity,
        stagedFiles: List<Pair<String, File>>,
        deviceSlug: String,
        webDav: WebDavClient,
        workDir: File,
    ): RemoteSaveMeta {
        val folder = game.remoteTargetPath.ifBlank { "android/${BucketAdapter.sanitizeName(game.title)}" }.trim('/')
        val ts = BucketAdapter.utcTimestamp()
        val zipName = "Android - $deviceSlug - $ts.zip"
        val zipFile = File(workDir, zipName)
        val treeDigest = MessageDigest.getInstance("SHA-256")
        ZipOutputStream(FileOutputStream(zipFile)).use { zos ->
            for ((rel, file) in stagedFiles.sortedBy { it.first }) {
                val clean = rel.replace('\\', '/').trimStart('/')
                treeDigest.update(clean.toByteArray())
                zos.putNextEntry(ZipEntry(clean))
                file.inputStream().use { input ->
                    val buf = ByteArray(64 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n <= 0) break
                        treeDigest.update(buf, 0, n)
                        zos.write(buf, 0, n)
                    }
                }
                zos.closeEntry()
            }
            val shaHex = treeDigest.digest().joinToString("") { "%02x".format(it) }
            val manifest = """{"package":${q(game.packageName ?: "")},"deviceSlug":${q(deviceSlug)},"sha256Tree":${q(shaHex)},"createdAt":${q(ts)}}"""
            zos.putNextEntry(ZipEntry(MANIFEST_NAME))
            zos.write(manifest.toByteArray(Charsets.UTF_8))
            zos.closeEntry()
        }
        val remotePath = "$folder/$zipName"
        val etag = webDav.uploadFileAtomic(zipFile, remotePath, "application/zip")
        return RemoteSaveMeta(remotePath, zipName, zipFile.length(), System.currentTimeMillis(), etag, sourceDevice = deviceSlug)
    }

    override suspend fun pullAndUnpack(
        game: MonitoredGameEntity,
        remote: RemoteSaveMeta,
        webDav: WebDavClient,
        extractDir: File,
    ): List<Pair<String, File>> {
        extractDir.mkdirs()
        val tmpZip = File(extractDir, "_download.zip")
        webDav.downloadToFile(remote.remotePath, tmpZip)
        val out = mutableListOf<Pair<String, File>>()
        ZipFile(tmpZip).use { zf ->
            val entries = zf.entries()
            while (entries.hasMoreElements()) {
                val entry = entries.nextElement()
                if (entry.isDirectory || entry.name == MANIFEST_NAME) continue
                val target = ZipSafety.resolveSafeChild(extractDir, entry.name)
                target.parentFile?.mkdirs()
                zf.getInputStream(entry).use { input ->
                    target.outputStream().use { os -> input.copyTo(os, 64 * 1024) }
                }
                out.add(entry.name to target)
            }
        }
        tmpZip.delete()
        return out
    }

    private fun inferDevice(filename: String): String = when {
        filename.startsWith("Android", true) -> "Android"
        filename.startsWith("PC", true) -> "PC"
        else -> "Nuvem"
    }

    private fun q(s: String): String = "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"") + "\""

    companion object {
        const val MANIFEST_NAME = ".memcard-android.json"
    }
}
