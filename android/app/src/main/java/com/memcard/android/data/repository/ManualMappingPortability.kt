package com.memcard.android.data.repository

import com.memcard.android.data.db.MonitoredGameEntity
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

@Serializable
data class ExportedGameMapping(
    val title: String,
    val category: String,
    val packageName: String? = null,
    val accessLayer: String,
    val rootPath: String,
    val includeGlobs: String,
    val excludeGlobs: String,
    val serverBucket: String,
    val remoteTargetPath: String,
    val crossSaveMappingJson: String? = null,
    val converterConfigJson: String? = null,
    val syncMode: String = "MANUAL",
    val conflictPolicy: String = "ask",
    val syncStatesOptIn: Boolean = false,
)

@Serializable
data class ExportedMappingsBundle(
    val schemaVersion: Int = 1,
    val mappings: List<ExportedGameMapping>,
)

/**
 * Portabilidade dos mapeamentos manuais em JSON (memcard-android-mappings.json),
 * estritamente sem tokens, senhas ou dados sensíveis.
 */
object ManualMappingPortability {
    private val json = Json { prettyPrint = true; ignoreUnknownKeys = true }

    fun exportToJson(games: List<MonitoredGameEntity>): String {
        val bundle = ExportedMappingsBundle(
            schemaVersion = 1,
            mappings = games.map { g ->
                ExportedGameMapping(
                    title = g.title,
                    category = g.category,
                    packageName = g.packageName,
                    accessLayer = g.accessLayer,
                    rootPath = g.rootPath,
                    includeGlobs = g.includeGlobs,
                    excludeGlobs = g.excludeGlobs,
                    serverBucket = g.serverBucket,
                    remoteTargetPath = g.remoteTargetPath,
                    crossSaveMappingJson = g.crossSaveMappingJson,
                    converterConfigJson = g.converterConfigJson,
                    syncMode = g.syncMode,
                    conflictPolicy = g.conflictPolicy,
                    syncStatesOptIn = g.syncStatesOptIn,
                )
            },
        )
        return json.encodeToString(bundle)
    }

    fun importFromJson(rawJson: String): List<MonitoredGameEntity> {
        val bundle = json.decodeFromString<ExportedMappingsBundle>(rawJson)
        return bundle.mappings.map { m ->
            MonitoredGameEntity(
                title = m.title.trim(),
                category = m.category,
                packageName = m.packageName?.takeIf { it.isNotBlank() },
                accessLayer = m.accessLayer,
                rootPath = m.rootPath,
                includeGlobs = m.includeGlobs,
                excludeGlobs = m.excludeGlobs,
                serverBucket = m.serverBucket,
                remoteTargetPath = m.remoteTargetPath,
                crossSaveMappingJson = m.crossSaveMappingJson,
                converterConfigJson = m.converterConfigJson,
                syncMode = m.syncMode,
                conflictPolicy = m.conflictPolicy,
                syncStatesOptIn = m.syncStatesOptIn,
            )
        }
    }
}
