package com.memcard.android.access

import com.memcard.android.domain.model.AccessLayer
import java.io.File
import java.io.InputStream
import java.util.UUID

class PublicFileProvider : SaveStorageProvider {
    override val layer = AccessLayer.PUBLIC

    override fun isAvailable(): Boolean = true

    override fun exists(path: String): Boolean = File(path).exists()

    override fun listChildren(path: String): List<StorageEntry> {
        val dir = File(path)
        if (!dir.exists() || !dir.isDirectory) return emptyList()
        return (dir.listFiles() ?: emptyArray())
            .sortedWith(compareBy({ !it.isDirectory }, { it.name.lowercase() }))
            .map {
                StorageEntry(
                    name = it.name,
                    absolutePath = it.absolutePath,
                    relativePath = it.name,
                    isDirectory = it.isDirectory,
                    sizeBytes = if (it.isDirectory) 0L else it.length(),
                    lastModifiedMs = it.lastModified(),
                )
            }
    }

    override fun listFilesRecursive(rootPath: String, maxDepth: Int): List<StorageEntry> {
        val root = File(rootPath)
        if (!root.exists()) return emptyList()
        if (root.isFile) {
            return listOf(
                StorageEntry(root.name, root.absolutePath, root.name, false, root.length(), root.lastModified()),
            )
        }
        val out = mutableListOf<StorageEntry>()
        fun walk(dir: File, depth: Int) {
            if (depth > maxDepth) return
            val children = dir.listFiles() ?: return
            for (c in children) {
                if (c.isDirectory) {
                    walk(c, depth + 1)
                } else {
                    val rel = c.relativeTo(root).path.replace('\\', '/')
                    out.add(StorageEntry(c.name, c.absolutePath, rel, false, c.length(), c.lastModified()))
                }
            }
        }
        walk(root, 0)
        return out.sortedBy { it.relativePath }
    }

    override fun readToStream(path: String, consumer: (InputStream) -> Unit) {
        File(path).inputStream().use(consumer)
    }

    override fun readToFile(path: String, dest: File) {
        dest.parentFile?.mkdirs()
        File(path).copyTo(dest, overwrite = true)
    }

    override fun writeFromFileAtomic(src: File, destPath: String) {
        val dst = File(destPath)
        dst.parentFile?.mkdirs()
        val tmp = File(dst.parentFile, "${dst.name}.memcard-tmp.${UUID.randomUUID().toString().take(8)}")
        try {
            src.inputStream().use { input ->
                tmp.outputStream().use { output ->
                    input.copyTo(output, bufferSize = 64 * 1024)
                    output.fd.sync()
                }
            }
            if (!tmp.renameTo(dst)) {
                throw java.io.IOException("Não foi possível trocar o arquivo com segurança.")
            }
        } catch (e: Throwable) {
            tmp.delete()
            throw e
        }
    }
}
