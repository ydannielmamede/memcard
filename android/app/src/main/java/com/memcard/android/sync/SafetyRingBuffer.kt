package com.memcard.android.sync

import java.io.File
import java.io.FileOutputStream
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream

data class RingBackupRecord(
    val file: File,
    val sha256: String,
    val sizeBytes: Long,
    val createdAtMs: Long,
)

/**
 * Ring-buffer local de até 5 backups por jogo no armazenamento interno do app.
 * Executado obrigatoriamente antes de qualquer Pull, restauração ou resolução de conflito.
 */
class SafetyRingBuffer(
    private val baseDir: File,
    private val maxSlots: Int = DEFAULT_MAX_SLOTS,
) {
    fun gameDir(gameId: Long): File = File(baseDir, gameId.toString()).apply { mkdirs() }

    fun createSnapshot(
        gameId: Long,
        files: List<Pair<String, File>>,
        timestampMs: Long = System.currentTimeMillis(),
    ): RingBackupRecord {
        val dir = gameDir(gameId)
        val zipFile = File(dir, "backup-$timestampMs.zip")
        ZipOutputStream(FileOutputStream(zipFile)).use { zos ->
            for ((relPath, src) in files.sortedBy { it.first }) {
                if (!src.exists() || !src.isFile) continue
                val clean = relPath.replace('\\', '/').trimStart('/')
                if (clean.contains("..")) continue
                zos.putNextEntry(ZipEntry(clean))
                src.inputStream().use { input -> input.copyTo(zos, 64 * 1024) }
                zos.closeEntry()
            }
        }
        val sha = sha256Of(zipFile)
        val size = zipFile.length()
        pruneOldest(gameId)
        return RingBackupRecord(zipFile, sha, size, timestampMs)
    }

    fun listSnapshots(gameId: Long): List<File> =
        gameDir(gameId)
            .listFiles { f -> f.isFile && f.name.endsWith(".zip") }
            ?.sortedByDescending { it.name }
            .orEmpty()

    fun pruneOldest(gameId: Long) {
        val sorted = listSnapshots(gameId)
        if (sorted.size <= maxSlots) return
        sorted.drop(maxSlots).forEach { it.delete() }
    }

    fun restoreSnapshot(archive: File, destDir: File, expectedSha256: String? = null): List<String> {
        require(archive.exists()) { "Backup local não encontrado: ${archive.name}" }
        check(expectedSha256 == null || sha256Of(archive) == expectedSha256) { "Backup local inválido." }
        destDir.mkdirs()
        val restored = mutableListOf<String>()
        ZipFile(archive).use { zf ->
            val entries = zf.entries()
            while (entries.hasMoreElements()) {
                val entry = entries.nextElement()
                if (entry.isDirectory) continue
                val target = ZipSafety.resolveSafeChild(destDir, entry.name)
                target.parentFile?.mkdirs()
                zf.getInputStream(entry).use { input ->
                    target.outputStream().use { out -> input.copyTo(out, 64 * 1024) }
                }
                restored.add(entry.name)
            }
        }
        return restored
    }

    fun sha256Of(file: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buf = ByteArray(64 * 1024)
            while (true) {
                val n = input.read(buf)
                if (n <= 0) break
                md.update(buf, 0, n)
            }
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }

    companion object {
        const val DEFAULT_MAX_SLOTS = 5
    }
}
