package com.memcard.android.sync.adapters

import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.network.WebDavClient
import com.memcard.android.domain.model.CrossSaveMappingEntry
import com.memcard.android.domain.model.RemoteSaveMeta
import com.memcard.android.sync.ZipSafety
import kotlinx.serialization.json.Json
import org.snakeyaml.engine.v2.api.Dump
import org.snakeyaml.engine.v2.api.DumpSettings
import org.snakeyaml.engine.v2.api.Load
import org.snakeyaml.engine.v2.api.LoadSettings
import java.io.File
import java.io.FileOutputStream
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream

/**
 * Adaptador Cross-Save para /pc/<Jogo>/ no formato Ludusavi
 * (mapping.yaml + arquivos sob drive-0/... ou drive-C/...).
 */
class LudusaviPcZipAdapter(private val templateCacheDir: File) : BucketAdapter {
    private val json = Json { ignoreUnknownKeys = true }

    override suspend fun findLatestRemote(game: MonitoredGameEntity, webDav: WebDavClient): RemoteSaveMeta? {
        val dir = game.remoteTargetPath.ifBlank { "pc/${BucketAdapter.sanitizeName(game.title)}" }.trim('/')
        val latest = webDav.list(dir)
            .filter { !it.isDirectory && it.name.endsWith(".zip", ignoreCase = true) }
            .maxByOrNull { it.modifiedAtMs } ?: return null
        return RemoteSaveMeta(latest.relativePath, latest.name, latest.sizeBytes, latest.modifiedAtMs, latest.etag, sourceDevice = "PC (Ludusavi)")
    }

    override suspend fun packAndPush(
        game: MonitoredGameEntity,
        stagedFiles: List<Pair<String, File>>,
        deviceSlug: String,
        webDav: WebDavClient,
        workDir: File,
    ): RemoteSaveMeta {
        val dir = game.remoteTargetPath.ifBlank { "pc/${BucketAdapter.sanitizeName(game.title)}" }.trim('/')
        val mappings = parseCrossSaveMappings(game.crossSaveMappingJson)
        val templateFile = File(templateCacheDir, "${game.id}-mapping.yaml")

        val stagedByLogical = linkedMapOf<String, File>()
        val existingEntries = loadExistingZipMap(game, templateFile, workDir)

        for ((localRel, file) in stagedFiles) {
            val cleanLocal = localRel.replace('\\', '/').trimStart('/')
            val logicalPath = resolveLogicalPath(cleanLocal, mappings, existingEntries)
            stagedByLogical[logicalPath] = file
        }

        val zipName = "Android - $deviceSlug - ${BucketAdapter.utcTimestamp()}.zip"
        val zipFile = File(workDir, zipName)
        val filesMeta = linkedMapOf<String, Map<String, Any>>()

        ZipOutputStream(FileOutputStream(zipFile)).use { zos ->
            for ((logicalPath, file) in stagedByLogical.toSortedMap()) {
                val bytes = file.readBytes()
                val sha = sha1Hex(bytes)
                zos.putNextEntry(ZipEntry(logicalPath))
                zos.write(bytes)
                zos.closeEntry()
                filesMeta[logicalPath] = mapOf(
                    "hash" to sha,
                    "size" to bytes.size.toLong(),
                )
            }
            val mappingYaml = buildMappingYaml(game.title, filesMeta)
            templateCacheDir.mkdirs()
            templateFile.writeText(mappingYaml, Charsets.UTF_8)
            zos.putNextEntry(ZipEntry(MAPPING_FILE))
            zos.write(mappingYaml.toByteArray(Charsets.UTF_8))
            zos.closeEntry()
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
        val tmpZip = File(extractDir, "_pc_ludusavi.zip")
        webDav.downloadToFile(remote.remotePath, tmpZip)
        val result = unpackLudusaviZip(tmpZip, extractDir, parseCrossSaveMappings(game.crossSaveMappingJson), game.id)
        tmpZip.delete()
        return result
    }

    fun unpackLudusaviZip(
        zipFile: File,
        extractDir: File,
        mappings: List<CrossSaveMappingEntry>,
        gameId: Long,
    ): List<Pair<String, File>> {
        val out = mutableListOf<Pair<String, File>>()
        templateCacheDir.mkdirs()
        ZipFile(zipFile).use { zf ->
            zf.getEntry(MAPPING_FILE)?.let { mappingEntry ->
                val yamlBytes = zf.getInputStream(mappingEntry).use { it.readBytes() }
                File(templateCacheDir, "$gameId-mapping.yaml").writeBytes(yamlBytes)
            }
            val entries = zf.entries()
            while (entries.hasMoreElements()) {
                val entry = entries.nextElement()
                if (entry.isDirectory || entry.name == MAPPING_FILE) continue
                val norm = entry.name.replace('\\', '/')
                if (!norm.startsWith("drive-")) continue
                val mappedLocal = mappings.firstOrNull {
                    norm.endsWith(it.remoteRelPath.replace('\\', '/').trimStart('/'), ignoreCase = true)
                }?.localRelPath ?: norm.substringAfterLast('/')
                val target = ZipSafety.resolveSafeChild(extractDir, mappedLocal)
                target.parentFile?.mkdirs()
                zf.getInputStream(entry).use { input ->
                    target.outputStream().use { os -> input.copyTo(os, 64 * 1024) }
                }
                out.add(mappedLocal to target)
            }
        }
        return out
    }

    fun packLudusaviZipToFile(
        gameTitle: String,
        stagedFiles: List<Pair<String, File>>,
        mappings: List<CrossSaveMappingEntry>,
        outputZip: File,
    ): String {
        val filesMeta = linkedMapOf<String, Map<String, Any>>()
        ZipOutputStream(FileOutputStream(outputZip)).use { zos ->
            for ((localRel, file) in stagedFiles.sortedBy { it.first }) {
                val logical = resolveLogicalPath(localRel, mappings, emptyList())
                val bytes = file.readBytes()
                zos.putNextEntry(ZipEntry(logical))
                zos.write(bytes)
                zos.closeEntry()
                filesMeta[logical] = mapOf("hash" to sha1Hex(bytes), "size" to bytes.size.toLong())
            }
            val yaml = buildMappingYaml(gameTitle, filesMeta)
            zos.putNextEntry(ZipEntry(MAPPING_FILE))
            zos.write(yaml.toByteArray(Charsets.UTF_8))
            zos.closeEntry()
            return yaml
        }
    }

    private fun resolveLogicalPath(
        localRel: String,
        mappings: List<CrossSaveMappingEntry>,
        existingPaths: List<String>,
    ): String {
        val clean = localRel.replace('\\', '/').trimStart('/')
        mappings.firstOrNull { it.localRelPath.equals(clean, ignoreCase = true) }?.let {
            val remote = it.remoteRelPath.replace('\\', '/').trimStart('/')
            return if (remote.startsWith("drive-")) remote else "drive-0/$remote"
        }
        existingPaths.firstOrNull { it.endsWith("/$clean", ignoreCase = true) }?.let { return it }
        return "drive-0/memcard/$clean"
    }

    private fun loadExistingZipMap(game: MonitoredGameEntity, templateFile: File, workDir: File): List<String> {
        if (!templateFile.exists()) return emptyList()
        return runCatching {
            val loader = Load(LoadSettings.builder().build())
            val parsed = loader.loadFromString(templateFile.readText(Charsets.UTF_8)) as? Map<*, *> ?: return emptyList()
            val backups = parsed["backups"] as? List<*> ?: return emptyList()
            val first = backups.firstOrNull() as? Map<*, *> ?: return emptyList()
            val files = first["files"] as? Map<*, *> ?: return emptyList()
            files.keys.mapNotNull { it?.toString() }
        }.getOrDefault(emptyList())
    }

    private fun buildMappingYaml(gameTitle: String, filesMeta: Map<String, Map<String, Any>>): String {
        val root = mapOf(
            "name" to gameTitle,
            "drives" to mapOf("drive-0" to ""),
            "backups" to listOf(
                mapOf(
                    "name" to ".",
                    "when" to BucketAdapter.utcTimestamp(),
                    "files" to filesMeta,
                ),
            ),
        )
        val dumper = Dump(DumpSettings.builder().build())
        return dumper.dumpToString(root)
    }

    private fun parseCrossSaveMappings(raw: String?): List<CrossSaveMappingEntry> {
        if (raw.isNullOrBlank()) return emptyList()
        return runCatching { json.decodeFromString<List<CrossSaveMappingEntry>>(raw) }.getOrDefault(emptyList())
    }

    private fun sha1Hex(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-1").digest(bytes).joinToString("") { "%02x".format(it) }

    companion object {
        const val MAPPING_FILE = "mapping.yaml"
    }
}
