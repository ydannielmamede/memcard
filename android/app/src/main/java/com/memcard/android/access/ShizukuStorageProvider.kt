package com.memcard.android.access

import android.os.ParcelFileDescriptor
import com.memcard.android.domain.model.AccessLayer
import com.memcard.android.shizuku.ShizukuBridge
import java.io.File
import java.io.InputStream
import java.util.UUID

/**
 * Camada 2 (Shizuku UID 2000 shell) para /Android/data e /Android/obb.
 * Utiliza exclusivamente streaming ParcelFileDescriptor em chunks de 64 KiB (nunca byte[] no Binder).
 */
open class ShizukuStorageProvider(
    private val bridge: ShizukuBridge,
    override val layer: AccessLayer = AccessLayer.SHIZUKU,
    private val preserveOwner: Boolean = false,
) : SaveStorageProvider {

    override fun isAvailable(): Boolean =
        if (preserveOwner) bridge.isRootActive() else bridge.isShizukuActive()

    override fun exists(path: String): Boolean {
        val svc = bridge.service ?: return false
        return runCatching { svc.statPath(path) != null }.getOrDefault(false)
    }

    override fun listChildren(path: String): List<StorageEntry> {
        val svc = bridge.service ?: return emptyList()
        val results = mutableListOf<StorageEntry>()
        var offset = 0
        val pageSize = 100
        while (true) {
            val page = runCatching { svc.listDirectory(path, offset, pageSize) }.getOrNull().orEmpty()
            if (page.isEmpty()) break
            for (item in page) {
                results.add(
                    StorageEntry(
                        name = item.name,
                        absolutePath = item.path,
                        relativePath = item.name,
                        isDirectory = item.isDirectory,
                        sizeBytes = item.sizeBytes,
                        lastModifiedMs = item.lastModifiedMs,
                    ),
                )
            }
            if (page.size < pageSize) break
            offset += pageSize
        }
        return results
    }

    override fun listFilesRecursive(rootPath: String, maxDepth: Int): List<StorageEntry> {
        val svc = bridge.service ?: return emptyList()
        val stat = runCatching { svc.statPath(rootPath) }.getOrNull() ?: return emptyList()
        if (!stat.isDirectory) {
            return listOf(StorageEntry(stat.name, stat.path, stat.name, false, stat.sizeBytes, stat.lastModifiedMs))
        }
        val out = mutableListOf<StorageEntry>()
        fun walk(dirPath: String, prefix: String, depth: Int) {
            if (depth > maxDepth) return
            for (entry in listChildren(dirPath)) {
                val rel = if (prefix.isEmpty()) entry.name else "$prefix/${entry.name}"
                if (entry.isDirectory) {
                    walk(entry.absolutePath, rel, depth + 1)
                } else {
                    out.add(entry.copy(relativePath = rel))
                }
            }
        }
        walk(rootPath, "", 0)
        return out.sortedBy { it.relativePath }
    }

    override fun readToStream(path: String, consumer: (InputStream) -> Unit) {
        val svc = bridge.service ?: throw IllegalStateException("Shizuku inativo.")
        val pfd = svc.openReadPipe(path)
            ?: throw IllegalStateException("Não foi possível abrir pipe de leitura: $path")
        ParcelFileDescriptor.AutoCloseInputStream(pfd).use { input ->
            consumer(input)
            pfd.checkError()
        }
    }

    override fun readToFile(path: String, dest: File) {
        dest.parentFile?.mkdirs()
        readToStream(path) { input ->
            dest.outputStream().use { out ->
                val buf = ByteArray(STREAM_CHUNK_BYTES)
                while (true) {
                    val n = input.read(buf)
                    if (n <= 0) break
                    out.write(buf, 0, n)
                }
                out.fd.sync()
            }
        }
    }

    override fun writeFromFileAtomic(src: File, destPath: String) {
        val svc = bridge.service ?: throw IllegalStateException("Shizuku inativo.")
        val suffix = ".memcard-tmp.${UUID.randomUUID().toString().take(8)}"
        val tmpPath = "$destPath$suffix"
        val pfd = svc.openWriteAtomicPipe(destPath, suffix, preserveOwner)
            ?: throw IllegalStateException("Não foi possível abrir pipe de escrita: $destPath")
        try {
            ParcelFileDescriptor.AutoCloseOutputStream(pfd).use { output ->
                src.inputStream().use { input ->
                    val buf = ByteArray(STREAM_CHUNK_BYTES)
                    while (true) {
                        val n = input.read(buf)
                        if (n <= 0) break
                        output.write(buf, 0, n)
                    }
                    output.flush()
                }
            }
            if (!svc.commitAtomicWrite(tmpPath, destPath, preserveOwner)) {
                svc.abortAtomicWrite(tmpPath)
                throw IllegalStateException("Falha no commit atômico de $destPath")
            }
        } catch (e: Throwable) {
            runCatching { svc.abortAtomicWrite(tmpPath) }
            throw e
        }
    }

    companion object {
        private const val STREAM_CHUNK_BYTES = 64 * 1024
    }
}
