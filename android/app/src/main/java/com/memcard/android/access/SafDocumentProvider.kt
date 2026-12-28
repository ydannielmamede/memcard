package com.memcard.android.access

import android.content.Context
import android.net.Uri
import androidx.documentfile.provider.DocumentFile
import com.memcard.android.domain.model.AccessLayer
import java.io.File
import java.io.InputStream

class SafDocumentProvider(private val context: Context) : SaveStorageProvider {
    override val layer = AccessLayer.SAF

    override fun isAvailable(): Boolean = true

    override fun exists(path: String): Boolean {
        val tree = DocumentFile.fromTreeUri(context, Uri.parse(path)) ?: return false
        return tree.exists()
    }

    override fun listChildren(path: String): List<StorageEntry> {
        val tree = DocumentFile.fromTreeUri(context, Uri.parse(path)) ?: return emptyList()
        return tree.listFiles()
            .sortedWith(compareBy({ !it.isDirectory }, { (it.name ?: "").lowercase() }))
            .map { doc ->
                val name = doc.name ?: "item"
                StorageEntry(
                    name = name,
                    absolutePath = doc.uri.toString(),
                    relativePath = name,
                    isDirectory = doc.isDirectory,
                    sizeBytes = if (doc.isDirectory) 0L else doc.length(),
                    lastModifiedMs = doc.lastModified(),
                )
            }
    }

    override fun listFilesRecursive(rootPath: String, maxDepth: Int): List<StorageEntry> {
        val root = DocumentFile.fromTreeUri(context, Uri.parse(rootPath)) ?: return emptyList()
        val out = mutableListOf<StorageEntry>()
        fun walk(dir: DocumentFile, prefix: String, depth: Int) {
            if (depth > maxDepth) return
            for (doc in dir.listFiles()) {
                val name = doc.name ?: continue
                val rel = if (prefix.isEmpty()) name else "$prefix/$name"
                if (doc.isDirectory) {
                    walk(doc, rel, depth + 1)
                } else {
                    out.add(StorageEntry(name, doc.uri.toString(), rel, false, doc.length(), doc.lastModified()))
                }
            }
        }
        walk(root, "", 0)
        return out.sortedBy { it.relativePath }
    }

    override fun readToStream(path: String, consumer: (InputStream) -> Unit) {
        context.contentResolver.openInputStream(Uri.parse(path))?.use(consumer)
            ?: throw IllegalStateException("Não foi possível abrir URI SAF: $path")
    }

    override fun readToFile(path: String, dest: File) {
        dest.parentFile?.mkdirs()
        readToStream(path) { input ->
            dest.outputStream().use { out -> input.copyTo(out, 64 * 1024) }
        }
    }

    override fun writeFromFileAtomic(src: File, destPath: String) {
        val uri = Uri.parse(destPath)
        context.contentResolver.openOutputStream(uri, "wt")?.use { out ->
            src.inputStream().use { input -> input.copyTo(out, 64 * 1024) }
            out.flush()
        } ?: throw IllegalStateException("Não foi possível gravar via SAF: $destPath")
    }
}
