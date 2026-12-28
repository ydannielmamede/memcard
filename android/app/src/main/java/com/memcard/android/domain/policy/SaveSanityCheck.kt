package com.memcard.android.domain.policy

import java.io.File

sealed class SanityResult {
    data object Safe : SanityResult()
    data class Blocked(val reason: String) : SanityResult()
}

/**
 * Mesma proteção de integridade do agente PC (scripts/pc-save-sync.py):
 * bloqueia Push automático se o conjunto estiver vazio ou se arquivo >= 64 B
 * estiver preenchido inteiramente de 0x00 ou 0xFF.
 */
object SaveSanityCheck {
    const val ALL_ZERO_OR_FF_MIN_BYTES = 64

    fun validate(files: List<Pair<String, File>>, previousTotalBytes: Long? = null): SanityResult {
        if (files.isEmpty()) {
            return SanityResult.Blocked("Nenhum arquivo de save encontrado para enviar.")
        }
        var totalBytes = 0L
        for ((relPath, file) in files) {
            if (!file.exists() || !file.isFile) {
                return SanityResult.Blocked("Arquivo ausente ou inválido: $relPath")
            }
            val len = file.length()
            if (len == 0L) {
                return SanityResult.Blocked("Arquivo vazio detectado: $relPath")
            }
            if (len >= ALL_ZERO_OR_FF_MIN_BYTES && isAllZeroOrFf(file)) {
                return SanityResult.Blocked("Save suspeito (todos bytes 0x00 ou 0xFF): $relPath")
            }
            totalBytes += len
        }
        if (previousTotalBytes != null && previousTotalBytes >= 4096 && totalBytes * 10 < previousTotalBytes) {
            return SanityResult.Blocked(
                "Queda abrupta de tamanho (${totalBytes} B vs ${previousTotalBytes} B anterior).",
            )
        }
        return SanityResult.Safe
    }

    fun isAllZeroOrFf(file: File): Boolean {
        if (file.length() < ALL_ZERO_OR_FF_MIN_BYTES) return false
        var seenZero = false
        var seenFf = false
        file.inputStream().use { input ->
            val buf = ByteArray(16 * 1024)
            while (true) {
                val n = input.read(buf)
                if (n <= 0) break
                for (i in 0 until n) {
                    val v = buf[i].toInt() and 0xFF
                    if (v == 0x00) {
                        seenZero = true
                    } else if (v == 0xFF) {
                        seenFf = true
                    } else {
                        return false
                    }
                    if (seenZero && seenFf) return false
                }
            }
        }
        return true
    }
}
