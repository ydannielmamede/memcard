package com.memcard.android.sync

import java.io.File

/** Proteção obrigatória anti-Zip Slip para qualquer extração de arquivo ZIP. */
object ZipSafety {
    fun resolveSafeChild(destDir: File, entryName: String): File {
        val normalized = entryName.replace('\\', '/').trimStart('/')
        require(!normalized.contains('\u0000')) { "Nome de entrada ZIP inválido." }
        val canonicalBase = destDir.canonicalFile
        val candidate = File(canonicalBase, normalized).canonicalFile
        val basePath = canonicalBase.path.let { if (it.endsWith(File.separator)) it else "$it${File.separator}" }
        require(candidate.path.startsWith(basePath) || candidate.path == canonicalBase.path) {
            "Tentativa de Zip Slip bloqueada: $entryName"
        }
        return candidate
    }
}
