package com.memcard.android.sync

import com.memcard.android.access.AndroidUserPaths
import com.memcard.android.access.StorageProviderRouter
import com.memcard.android.domain.model.AccessLayer

data class RetroArchInspection(
    val configPath: String,
    val config: RetroArchConfig,
)

/**
 * Localiza e analisa o retroarch.cfg nas camadas públicas e Shizuku
 * para resolver o diretório real de saves e aplicar a trava anti-colisão do Cloud Sync nativo.
 */
object RetroArchConfigLocator {
    private val CANDIDATE_TEMPLATES = listOf(
        "{storage}/RetroArch/retroarch.cfg",
        "{storage}/Android/data/com.retroarch/files/retroarch.cfg",
        "{storage}/Android/data/com.retroarch.aarch64/files/retroarch.cfg",
        "{storage}/Android/data/com.retroarch.ra32/files/retroarch.cfg",
    )

    fun inspect(router: StorageProviderRouter, userId: Int = AndroidUserPaths.currentUserId()): RetroArchInspection? {
        for (template in CANDIDATE_TEMPLATES) {
            val path = AndroidUserPaths.expandTemplate(template, userId = userId)
            val layer = runCatching { AccessLayer.valueOf(AndroidUserPaths.inferRequiredLayer(path)) }
                .getOrDefault(AccessLayer.PUBLIC)
            val provider = router.providerFor(layer)
            if (!provider.isAvailable() || !provider.exists(path)) continue
            val content = runCatching {
                buildString {
                    provider.readToStream(path) { input ->
                        append(input.bufferedReader(Charsets.UTF_8).use { it.readText() })
                    }
                }
            }.getOrNull() ?: continue
            val parsed = RetroArchConfigParser.parse(content)
            return RetroArchInspection(configPath = path, config = parsed)
        }
        return null
    }
}
