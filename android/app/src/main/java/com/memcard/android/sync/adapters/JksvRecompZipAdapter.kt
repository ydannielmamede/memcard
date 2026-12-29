package com.memcard.android.sync.adapters

import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.network.WebDavClient
import com.memcard.android.domain.model.ConverterConfig
import com.memcard.android.domain.model.RemoteSaveMeta
import com.memcard.android.sync.N64SrmConverter
import com.memcard.android.sync.ZipSafety
import kotlinx.serialization.json.Json
import java.io.File
import java.io.FileOutputStream
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream

/**
 * Adaptador Cross-Save para /jksv/<Jogo>/ (Nintendo Switch JKSV & Recomps PC).
 * Usa prefixo "Android - " já reconhecido por parser.py e switch-pc-sync.py,
 * com suporte opcional ao conversor N64 raw <-> .srm (0x48800).
 */
class JksvRecompZipAdapter : BucketAdapter {
    private val json = Json { ignoreUnknownKeys = true }

    override suspend fun findLatestRemote(game: MonitoredGameEntity, webDav: WebDavClient): RemoteSaveMeta? {
        val dir = game.remoteTargetPath.ifBlank { "jksv/${BucketAdapter.sanitizeName(game.title)}" }.trim('/')
        val latest = webDav.list(dir)
            .filter { !it.isDirectory && it.name.endsWith(".zip", ignoreCase = true) }
            .maxByOrNull { it.modifiedAtMs } ?: return null
        val source = when {
            latest.name.startsWith("pc", true) -> "PC Recomp"
            latest.name.startsWith("android", true) -> "Android"
            else -> "Switch (JKSV)"
        }
        return RemoteSaveMeta(latest.relativePath, latest.name, latest.sizeBytes, latest.modifiedAtMs, latest.etag, sourceDevice = source)
    }

    override suspend fun packAndPush(
        game: MonitoredGameEntity,
        stagedFiles: List<Pair<String, File>>,
        deviceSlug: String,
        webDav: WebDavClient,
        workDir: File,
    ): RemoteSaveMeta {
        val dir = game.remoteTargetPath.ifBlank { "jksv/${BucketAdapter.sanitizeName(game.title)}" }.trim('/')
        val converter = parseConverter(game.converterConfigJson)
        val zipName = "Android - $deviceSlug - ${BucketAdapter.utcTimestamp()}.zip"
        val zipFile = File(workDir, zipName)
        ZipOutputStream(FileOutputStream(zipFile)).use { zos ->
            for ((rel, file) in stagedFiles.sortedBy { it.first }) {
                val ext = ".${file.extension.lowercase()}"
                if (converter?.enabled == true && converter.type == "n64_raw_srm" && ext in N64_RAW_EXTS) {
                    val (srmBytes, _) = N64SrmConverter.rawToSrm(
                        rawData = file.readBytes(),
                        saveType = converter.defaultRegion.ifBlank { "auto" },
                        swap32 = converter.swap32,
                        sourceExt = ext,
                    )
                    val outName = rel.substringBeforeLast('.') + ".srm"
                    zos.putNextEntry(ZipEntry(outName))
                    zos.write(srmBytes)
                    zos.closeEntry()
                } else {
                    val clean = rel.replace('\\', '/').trimStart('/')
                    zos.putNextEntry(ZipEntry(clean))
                    file.inputStream().use { input -> input.copyTo(zos, 64 * 1024) }
                    zos.closeEntry()
                }
            }
        }
        val remotePath = "$dir/$zipName"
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
        val tmpZip = File(extractDir, "_jksv_dl.zip")
        webDav.downloadToFile(remote.remotePath, tmpZip)
        val converter = parseConverter(game.converterConfigJson)
        val out = mutableListOf<Pair<String, File>>()
        ZipFile(tmpZip).use { zf ->
            val entries = zf.entries()
            while (entries.hasMoreElements()) {
                val entry = entries.nextElement()
                if (entry.isDirectory) continue
                val rawBytes = zf.getInputStream(entry).use { it.readBytes() }
                if (
                    converter?.enabled == true &&
                    converter.type == "n64_raw_srm" &&
                    entry.name.endsWith(".srm", true) &&
                    rawBytes.size == N64SrmConverter.SRM_TOTAL_SIZE
                ) {
                    val (rawSave, _, ext) = N64SrmConverter.srmToRaw(
                        srmData = rawBytes,
                        saveType = converter.defaultRegion.ifBlank { "auto" },
                        swap32 = converter.swap32,
                    )
                    val outName = entry.name.substringBeforeLast('.') + ext
                    val target = ZipSafety.resolveSafeChild(extractDir, outName)
                    target.parentFile?.mkdirs()
                    target.writeBytes(rawSave)
                    out.add(outName to target)
                } else {
                    val target = ZipSafety.resolveSafeChild(extractDir, entry.name)
                    target.parentFile?.mkdirs()
                    target.writeBytes(rawBytes)
                    out.add(entry.name to target)
                }
            }
        }
        tmpZip.delete()
        return out
    }

    private fun parseConverter(raw: String?): ConverterConfig? {
        if (raw.isNullOrBlank()) return null
        return runCatching { json.decodeFromString<ConverterConfig>(raw) }.getOrNull()
    }

    companion object {
        private val N64_RAW_EXTS = setOf(".eep", ".sra", ".fla", ".mpk", ".bin")
    }
}
