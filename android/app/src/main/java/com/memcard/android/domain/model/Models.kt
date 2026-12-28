package com.memcard.android.domain.model

import kotlinx.serialization.Serializable

enum class GameCategory(val label: String) {
    NATIVE("Nativo"),
    RECOMP("Recomp"),
    RETROARCH("RetroArch"),
    STANDALONE("Standalone"),
}

enum class AccessLayer(val label: String) {
    PUBLIC("Pública"),
    SAF("SAF"),
    SHIZUKU("Shizuku"),
    ROOT("Requer Root"),
}

enum class ServerBucket(val pathPrefix: String, val label: String) {
    ANDROID("android", "Android (/android/)"),
    RETROARCH("retroarch", "RetroArch (/retroarch/)"),
    JKSV("jksv", "Recomps / JKSV (/jksv/)"),
    PC("pc", "PC Ludusavi (/pc/)"),
    STANDALONE("standalone", "Standalone (/standalone/)"),
}

enum class SyncMode(val label: String) {
    MANUAL("Manual"),
    AUTO("Automático"),
}

enum class ConflictPolicy(val apiValue: String, val label: String) {
    ASK("ask", "Perguntar sempre"),
    PREFER_ANDROID("prefer_android", "Preferir Android"),
    PREFER_PC("prefer_pc", "Preferir PC"),
    PREFER_SWITCH("prefer_switch", "Preferir nuvem (Recomp)"),
    PREFER_NEWEST("prefer_newest", "Mais recente"),
    ;

    companion object {
        fun fromApi(value: String?): ConflictPolicy =
            entries.firstOrNull { it.apiValue.equals(value, ignoreCase = true) } ?: ASK
    }
}

enum class SyncStateBadge(val label: String) {
    SYNCED("Em dia"),
    PUSH_NEEDED("Enviar"),
    PULL_NEEDED("Puxar"),
    CONFLICT("Conflito"),
    CLOUD_ONLY("Só nuvem"),
    BLOCKED_ROOT("Bloqueado"),
}

@Serializable
data class ConverterConfig(
    val type: String = "n64_raw_srm",
    val defaultRegion: String = "flashram",
    val swap32: Boolean = false,
    val enabled: Boolean = false,
)

@Serializable
data class CrossSaveMappingEntry(
    val localRelPath: String,
    val remoteRelPath: String,
)

@Serializable
data class AndroidPreset(
    val id: String,
    val title: String,
    val category: String,
    val packageNames: List<String> = emptyList(),
    val candidatePaths: List<String> = emptyList(),
    val includeGlobs: List<String> = emptyList(),
    val excludeGlobs: List<String> = emptyList(),
    val defaultBucket: String = "android",
    val requiresRootHint: Boolean = false,
    val converterType: String? = null,
    val converterRegion: String? = null,
    val jksvFolder: String? = null,
    val pcFolder: String? = null,
    val retroArchCore: String? = null,
    val standaloneDir: String? = null,
)

data class DiscoveredGameCandidate(
    val title: String,
    val packageName: String?,
    val appUid: Int?,
    val rootPath: String,
    val category: GameCategory,
    val accessLayer: AccessLayer,
    val bucket: ServerBucket,
    val presetId: String?,
    val includeGlobs: List<String>,
    val excludeGlobs: List<String>,
    val fileCount: Int,
    val totalBytes: Long,
    val requiresRoot: Boolean,
    val isHeuristic: Boolean,
)

data class RemoteSaveMeta(
    val remotePath: String,
    val filename: String,
    val sizeBytes: Long,
    val modifiedAtMs: Long,
    val etag: String?,
    val sha256: String? = null,
    val sourceDevice: String = "Nuvem",
)

sealed class ThreeWayDecision {
    data object UpToDate : ThreeWayDecision()
    data object Pull : ThreeWayDecision()
    data object Push : ThreeWayDecision()
    data class Conflict(
        val policy: ConflictPolicy,
        val autoResolution: AutoResolution? = null,
    ) : ThreeWayDecision()
}

enum class AutoResolution {
    KEEP_LOCAL,
    USE_CLOUD,
}

sealed class ConflictResolutionAction {
    data object KeepLocal : ConflictResolutionAction()
    data object UseCloud : ConflictResolutionAction()
    data object DownloadCopy : ConflictResolutionAction()
}

data class SyncOutcome(
    val gameId: Long,
    val success: Boolean,
    val action: String,
    val message: String,
    val bytesTransferred: Long = 0L,
    val durationMs: Long = 0L,
    val conflictOpened: Boolean = false,
)
