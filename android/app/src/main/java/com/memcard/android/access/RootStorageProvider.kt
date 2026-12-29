package com.memcard.android.access

import com.memcard.android.domain.model.AccessLayer
import com.memcard.android.shizuku.ShizukuBridge
import com.topjohnwu.superuser.Shell
import java.io.File
import java.io.InputStream
import java.util.UUID

/**
 * Camada 3 (Root opcional UID 0) para /data/user/<uid>/<pkg>.
 * Usa Shizuku em modo Root (preferencial via PFD pipe) ou libsu preservando
 * owner uid:gid, chmod e restorecon SELinux antes do rename atômico.
 */
class RootStorageProvider(private val bridge: ShizukuBridge) :
    ShizukuStorageProvider(bridge, layer = AccessLayer.ROOT, preserveOwner = true) {

    override fun isAvailable(): Boolean =
        bridge.isRootActive() || runCatching { Shell.isAppGrantedRoot() == true }.getOrDefault(false)

    override fun exists(path: String): Boolean {
        if (bridge.isRootActive()) return super.exists(path)
        if (Shell.isAppGrantedRoot() != true) return false
        return runCatching { Shell.cmd("test -e ${shellQuote(path)}").exec().isSuccess }.getOrDefault(false)
    }

    override fun listChildren(path: String): List<StorageEntry> {
        if (bridge.isRootActive()) return super.listChildren(path)
        if (Shell.isAppGrantedRoot() != true) return emptyList()
        val cmd = "find ${shellQuote(path)} -mindepth 1 -maxdepth 1 -exec stat -c '%F|%s|%Y|%n' {} + 2>/dev/null"
        val res = runCatching { Shell.cmd(cmd).exec() }.getOrNull() ?: return emptyList()
        if (!res.isSuccess) return emptyList()
        return res.out
            .mapNotNull { parseStatLine(it, rootPrefix = null) }
            .sortedWith(compareBy({ !it.isDirectory }, { it.name.lowercase() }))
    }

    override fun listFilesRecursive(rootPath: String, maxDepth: Int): List<StorageEntry> {
        if (bridge.isRootActive()) return super.listFilesRecursive(rootPath, maxDepth)
        if (Shell.isAppGrantedRoot() != true) return emptyList()
        val cleanRoot = rootPath.trimEnd('/')
        val cmd = "find ${shellQuote(cleanRoot)} -maxdepth ${maxDepth.coerceAtLeast(1)} -type f -exec stat -c '%F|%s|%Y|%n' {} + 2>/dev/null"
        val res = runCatching { Shell.cmd(cmd).exec() }.getOrNull() ?: return emptyList()
        if (!res.isSuccess) return emptyList()
        return res.out
            .mapNotNull { parseStatLine(it, rootPrefix = cleanRoot) }
            .sortedBy { it.relativePath }
    }

    private fun parseStatLine(line: String, rootPrefix: String?): StorageEntry? {
        val parts = line.split('|', limit = 4)
        if (parts.size < 4) return null
        val type = parts[0].trim().lowercase()
        val size = parts[1].trim().toLongOrNull() ?: 0L
        val mtimeSec = parts[2].trim().toLongOrNull() ?: 0L
        val absPath = parts[3].trim()
        if (absPath.isEmpty()) return null
        val name = absPath.substringAfterLast('/')
        val isDir = type.contains("directory")
        val rel = if (rootPrefix != null && absPath.startsWith("$rootPrefix/")) {
            absPath.removePrefix("$rootPrefix/")
        } else {
            name
        }
        return StorageEntry(
            name = name,
            absolutePath = absPath,
            relativePath = rel,
            isDirectory = isDir,
            sizeBytes = if (isDir) 0L else size,
            lastModifiedMs = mtimeSec * 1000L,
        )
    }

    override fun writeFromFileAtomic(src: File, destPath: String) {
        if (bridge.isRootActive()) {
            super.writeFromFileAtomic(src, destPath)
            return
        }
        if (Shell.isAppGrantedRoot() != true) {
            throw IllegalStateException("Este caminho exige acesso Root (UID 0).")
        }
        val escapedSrc = shellQuote(src.absolutePath)
        val escapedDst = shellQuote(destPath)
        val tmpPath = "$destPath.memcard-tmp.${UUID.randomUUID().toString().take(8)}"
        val escapedTmp = shellQuote(tmpPath)
        val parent = File(destPath).parent ?: "/"
        val escapedParent = shellQuote(parent)

        val script = """
            mkdir -p $escapedParent &&
            OWNER=${'$'}(stat -c '%u:%g' $escapedDst 2>/dev/null || stat -c '%u:%g' $escapedParent) &&
            MODE=${'$'}(stat -c '%a' $escapedDst 2>/dev/null || echo 600) &&
            cp $escapedSrc $escapedTmp &&
            sync $escapedTmp &&
            chown "${'$'}OWNER" $escapedTmp &&
            chmod "${'$'}MODE" $escapedTmp &&
            mv -f $escapedTmp $escapedDst &&
            restorecon $escapedDst 2>/dev/null || true
        """.trimIndent()
        val result = Shell.cmd(script).exec()
        if (!result.isSuccess) {
            Shell.cmd("rm -f $escapedTmp").exec()
            throw IllegalStateException("Escrita Root falhou em $destPath")
        }
    }

    override fun readToFile(path: String, dest: File) {
        if (bridge.isRootActive()) {
            super.readToFile(path, dest)
            return
        }
        dest.parentFile?.mkdirs()
        val res = Shell.cmd("cp ${shellQuote(path)} ${shellQuote(dest.absolutePath)}").exec()
        if (!res.isSuccess) throw IllegalStateException("Leitura Root falhou em $path")
    }

    override fun readToStream(path: String, consumer: (InputStream) -> Unit) {
        if (bridge.isRootActive()) {
            super.readToStream(path, consumer)
            return
        }
        val tmp = File.createTempFile("mc_root_read_", ".bin")
        try {
            readToFile(path, tmp)
            tmp.inputStream().use(consumer)
        } finally {
            tmp.delete()
        }
    }

    private fun shellQuote(s: String): String = "'" + s.replace("'", "'\\''") + "'"
}
