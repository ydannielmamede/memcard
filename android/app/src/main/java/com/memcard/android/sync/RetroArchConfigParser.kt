package com.memcard.android.sync

data class RetroArchConfig(
    val savefileDirectory: String?,
    val savestateDirectory: String?,
    val sortSavefilesByContent: Boolean,
    val sortSavefilesByCore: Boolean,
    val savefilesInContentDir: Boolean,
    val cloudSyncEnable: Boolean,
    val cloudSyncDriver: String?,
) {
    /** Trava anti-colisão obrigatória conforme docs/clients.md */
    val isCloudSyncCollisionBlocked: Boolean get() = cloudSyncEnable

    fun includeGlobs(syncStatesOptIn: Boolean): List<String> {
        val base = mutableListOf("*.srm", "*.sav", "*.rtc")
        if (syncStatesOptIn) {
            base.add("*.state")
            base.add("*.state*")
        }
        return base
    }
}

object RetroArchConfigParser {
    fun parse(content: String): RetroArchConfig {
        val map = mutableMapOf<String, String>()
        for (rawLine in content.lineSequence()) {
            val line = rawLine.trim()
            if (line.isEmpty() || line.startsWith("#")) continue
            val eq = line.indexOf('=')
            if (eq <= 0) continue
            val key = line.substring(0, eq).trim().lowercase()
            val value = line.substring(eq + 1).trim().trim('"')
            map[key] = value
        }
        return RetroArchConfig(
            savefileDirectory = map["savefile_directory"]?.takeIf { it.isNotBlank() && it != "default" },
            savestateDirectory = map["savestate_directory"]?.takeIf { it.isNotBlank() && it != "default" },
            sortSavefilesByContent = map["sort_savefiles_by_content_enable"].equals("true", ignoreCase = true),
            sortSavefilesByCore = map["sort_savefiles_enable"].equals("true", ignoreCase = true),
            savefilesInContentDir = map["savefiles_in_content_dir"].equals("true", ignoreCase = true),
            cloudSyncEnable = map["cloud_sync_enable"].equals("true", ignoreCase = true),
            cloudSyncDriver = map["cloud_sync_driver"]?.takeIf { it.isNotBlank() },
        )
    }
}
