package com.memcard.android.domain.usecase

import android.content.Context
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import com.memcard.android.access.AndroidUserPaths
import com.memcard.android.access.StorageProviderRouter
import com.memcard.android.data.repository.PresetRepository
import com.memcard.android.domain.model.AccessLayer
import com.memcard.android.domain.model.DiscoveredGameCandidate
import com.memcard.android.domain.model.GameCategory
import com.memcard.android.domain.model.ServerBucket
import com.memcard.android.sync.RetroArchConfigLocator
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Descoberta de jogos em 2 níveis automáticos (sempre para confirmação manual do usuário):
 * - Nível 1: android-presets.json
 * - Nível 2: scanner heurístico leve (profundidade máx. 3, filtros de ruído Unity/Firebase/cache)
 */
class DiscoverGamesUseCase(
    private val context: Context,
    private val presetRepository: PresetRepository,
    private val router: StorageProviderRouter,
) {
    suspend fun discover(includeAllApps: Boolean = false): List<DiscoveredGameCandidate> =
        withContext(Dispatchers.IO) {
            val userId = AndroidUserPaths.currentUserId()
            val pm = context.packageManager
            val installed = pm.getInstalledApplications(PackageManager.GET_META_DATA)
            val installedByPkg = installed.associateBy { it.packageName }
            val presets = presetRepository.loadPresets()
            val candidates = mutableListOf<DiscoveredGameCandidate>()
            val seenPackages = mutableSetOf<String>()

            // Nível 1: Catálogo curado
            val retroArchInspection = RetroArchConfigLocator.inspect(router, userId)
            for (preset in presets) {
                val matchedPkg = preset.packageNames.firstOrNull { installedByPkg.containsKey(it) }
                val appInfo = matchedPkg?.let { installedByPkg[it] }
                val candidateTemplates = if (preset.id == "retroarch" && retroArchInspection?.config?.savefileDirectory != null) {
                    listOf(retroArchInspection.config.savefileDirectory) + preset.candidatePaths
                } else {
                    preset.candidatePaths
                }
                for (template in candidateTemplates) {
                    val expanded = AndroidUserPaths.expandTemplate(template, matchedPkg ?: preset.packageNames.firstOrNull(), userId)
                    val layerName = AndroidUserPaths.inferRequiredLayer(expanded)
                    val layer = runCatching { AccessLayer.valueOf(layerName) }.getOrDefault(AccessLayer.PUBLIC)
                    val provider = router.providerFor(layer)
                    if (!provider.isAvailable()) {
                        if (layer == AccessLayer.ROOT && appInfo != null && preset.requiresRootHint) {
                            candidates.add(
                                DiscoveredGameCandidate(
                                    title = preset.title,
                                    packageName = matchedPkg,
                                    appUid = appInfo.uid,
                                    rootPath = expanded,
                                    category = parseCategory(preset.category),
                                    accessLayer = AccessLayer.ROOT,
                                    bucket = parseBucket(preset.defaultBucket),
                                    presetId = preset.id,
                                    includeGlobs = preset.includeGlobs,
                                    excludeGlobs = preset.excludeGlobs,
                                    fileCount = 0,
                                    totalBytes = 0L,
                                    requiresRoot = true,
                                    isHeuristic = false,
                                ),
                            )
                            if (matchedPkg != null) seenPackages.add(matchedPkg)
                        }
                        continue
                    }
                    if (!provider.exists(expanded)) continue
                    val files = provider.listFilesRecursive(expanded, maxDepth = 3)
                    if (files.isEmpty()) continue
                    candidates.add(
                        DiscoveredGameCandidate(
                            title = preset.title,
                            packageName = matchedPkg,
                            appUid = appInfo?.uid,
                            rootPath = expanded,
                            category = parseCategory(preset.category),
                            accessLayer = layer,
                            bucket = parseBucket(preset.defaultBucket),
                            presetId = preset.id,
                            includeGlobs = preset.includeGlobs,
                            excludeGlobs = preset.excludeGlobs,
                            fileCount = files.size,
                            totalBytes = files.sumOf { it.sizeBytes },
                            requiresRoot = layer == AccessLayer.ROOT,
                            isHeuristic = false,
                        ),
                    )
                    if (matchedPkg != null) seenPackages.add(matchedPkg)
                    break
                }
            }

            // Nível 2: Scanner heurístico assistido (profundidade máx. 3)
            if (router.shizukuProvider.isAvailable()) {
                val targetApps = installed.filter { info ->
                    info.packageName !in seenPackages &&
                        info.packageName != context.packageName &&
                        (includeAllApps || info.category == ApplicationInfo.CATEGORY_GAME)
                }
                for (info in targetApps) {
                    val dataFilesPath = "${AndroidUserPaths.androidDataPath(info.packageName, userId)}/files"
                    if (!router.shizukuProvider.exists(dataFilesPath)) continue
                    val entries = router.shizukuProvider.listFilesRecursive(dataFilesPath, maxDepth = 3)
                        .filterNot { isNoisePath(it.relativePath) }
                        .filter { hasSaveExtension(it.name) }
                    if (entries.isEmpty()) continue
                    val label = pm.getApplicationLabel(info).toString()
                    candidates.add(
                        DiscoveredGameCandidate(
                            title = label,
                            packageName = info.packageName,
                            appUid = info.uid,
                            rootPath = dataFilesPath,
                            category = GameCategory.NATIVE,
                            accessLayer = AccessLayer.SHIZUKU,
                            bucket = ServerBucket.ANDROID,
                            presetId = null,
                            includeGlobs = listOf("**/*.sav", "**/*.dat", "**/*.bin", "**/*.json", "**/*.srm"),
                            excludeGlobs = listOf("*.tmp", "*.log", "cache/*"),
                            fileCount = entries.size,
                            totalBytes = entries.sumOf { it.sizeBytes },
                            requiresRoot = false,
                            isHeuristic = true,
                        ),
                    )
                }
            }
            candidates.sortedWith(compareBy({ it.isHeuristic }, { it.title.lowercase() }))
        }

    private fun isNoisePath(relPath: String): Boolean {
        val parts = relPath.lowercase().split('/')
        return parts.any { it in NOISE_DIRS }
    }

    private fun hasSaveExtension(name: String): Boolean {
        val lower = name.lowercase()
        return SAVE_EXTENSIONS.any { lower.endsWith(it) }
    }

    private fun parseCategory(value: String): GameCategory = when (value.lowercase()) {
        "recomp" -> GameCategory.RECOMP
        "retroarch" -> GameCategory.RETROARCH
        "standalone" -> GameCategory.STANDALONE
        else -> GameCategory.NATIVE
    }

    private fun parseBucket(value: String): ServerBucket = when (value.lowercase()) {
        "retroarch" -> ServerBucket.RETROARCH
        "jksv" -> ServerBucket.JKSV
        "pc" -> ServerBucket.PC
        "standalone" -> ServerBucket.STANDALONE
        else -> ServerBucket.ANDROID
    }

    companion object {
        private val NOISE_DIRS = setOf(
            "cache", "code_cache", "unityshadercache", "il2cpp", "unity",
            "firebase", "crashlytics", "analytics", "shaders", "logs", "webview", "oat",
        )
        private val SAVE_EXTENSIONS = listOf(
            ".sav", ".dat", ".bin", ".json", ".slot", ".xml", ".sqlite", ".db",
            ".srm", ".eep", ".fla", ".sra", ".dsv", ".mem", ".gci", ".ps2", ".jkr", ".omwsave",
        )
    }
}
