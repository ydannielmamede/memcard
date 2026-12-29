package com.memcard.android.domain.usecase

import com.memcard.android.data.network.RemoteGameIndexItem

/**
 * Resolve o jogo remoto correspondente no índice do servidor (/api/v1/games/index/).
 * Prioriza prefixo de caminho relativo, depois título exato e por fim slug normalizado.
 */
object RemoteGameMatcher {
    fun findMatch(
        localTitle: String,
        remoteTargetPath: String,
        index: List<RemoteGameIndexItem>,
    ): RemoteGameIndexItem? {
        if (index.isEmpty()) return null
        val normalizedPrefix = remoteTargetPath.replace('\\', '/').trim('/')
        if (normalizedPrefix.isNotEmpty()) {
            val prefixLower = "$normalizedPrefix/".lowercase()
            val byPath = index.firstOrNull { item ->
                val rel = item.latestRelativePath?.replace('\\', '/')?.trimStart('/')?.lowercase()
                    ?: return@firstOrNull false
                rel.startsWith(prefixLower) || rel == normalizedPrefix.lowercase()
            }
            if (byPath != null) return byPath
        }

        val cleanTitle = localTitle.trim()
        if (cleanTitle.isNotEmpty()) {
            val byExact = index.firstOrNull { it.name.trim().equals(cleanTitle, ignoreCase = true) }
            if (byExact != null) return byExact

            val targetSlug = slugify(cleanTitle)
            if (targetSlug.isNotEmpty()) {
                return index.firstOrNull { slugify(it.name) == targetSlug }
            }
        }
        return null
    }

    fun slugify(raw: String): String = raw
        .lowercase()
        .replace(Regex("[^a-z0-9]+"), "-")
        .trim('-')
}
