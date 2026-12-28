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
