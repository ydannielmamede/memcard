package com.memcard.android.access

import com.memcard.android.domain.model.AccessLayer
import java.io.File
import java.io.InputStream

data class StorageEntry(
    val name: String,
    val absolutePath: String,
    val relativePath: String,
    val isDirectory: Boolean,
    val sizeBytes: Long,
    val lastModifiedMs: Long,
)

interface SaveStorageProvider {
    val layer: AccessLayer
    fun isAvailable(): Boolean
    fun exists(path: String): Boolean
    fun listChildren(path: String): List<StorageEntry>
    fun listFilesRecursive(rootPath: String, maxDepth: Int = 6): List<StorageEntry>
    fun readToStream(path: String, consumer: (InputStream) -> Unit)
    fun readToFile(path: String, dest: File)
    fun writeFromFileAtomic(src: File, destPath: String)

    fun writeRelativeFileAtomic(rootPath: String, relativePath: String, src: File) {
        val cleanRel = relativePath.replace('\\', '/').trimStart('/')
        writeFromFileAtomic(src, "${rootPath.trimEnd('/')}/$cleanRel")
    }
}
