package com.memcard.android.data.repository

import android.content.Context
import com.memcard.android.data.network.MemCardApiClient
import com.memcard.android.data.security.SecretStore
import com.memcard.android.domain.model.AndroidPreset
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.io.File

class PresetRepository(
    private val context: Context,
    private val apiClient: MemCardApiClient,
    private val secretStore: SecretStore,
) {
    private val json = Json { ignoreUnknownKeys = true }
    private val cacheFile get() = File(context.filesDir, "android-presets-cache.json")
    private val prefs get() = context.getSharedPreferences("memcard_presets_meta", Context.MODE_PRIVATE)

    fun loadPresets(): List<AndroidPreset> {
        val raw = if (cacheFile.exists()) {
            cacheFile.readText(Charsets.UTF_8)
        } else {
            context.assets.open("android-presets.json").bufferedReader().use { it.readText() }
        }
        return parsePresetsJson(raw)
    }

    suspend fun refreshFromServer(): Boolean {
        val server = secretStore.getServerUrl() ?: return false
        val token = secretStore.getApiToken() ?: return false
        val currentEtag = prefs.getString("etag", null)
        val result = apiClient.fetchAndroidPresets(server, token, currentEtag)
        if (result.notModified) return true
        val body = result.body ?: return false
        val parsed = runCatching { parsePresetsJson(body) }.getOrNull() ?: return false
        if (parsed.isEmpty()) return false
        cacheFile.writeText(body, Charsets.UTF_8)
        prefs.edit().putString("etag", result.etag).apply()
        return true
    }

    companion object {
        fun parsePresetsJson(raw: String): List<AndroidPreset> {
            val root = Json { ignoreUnknownKeys = true }.parseToJsonElement(raw).jsonObject
            val arr = root["presets"]?.jsonArray ?: return emptyList()
            return arr.mapNotNull { elem ->
                runCatching {
                    val obj = elem.jsonObject
                    val hints = obj["cross_save_hints"]?.jsonObject
                    val conv = obj["converter"]?.jsonObject
                    AndroidPreset(
                        id = obj["id"]?.jsonPrimitive?.content.orEmpty(),
                        title = obj["title"]?.jsonPrimitive?.content.orEmpty(),
                        category = obj["category"]?.jsonPrimitive?.content ?: "native",
                        packageNames = obj["package_names"]?.jsonArray?.map { it.jsonPrimitive.content }.orEmpty(),
                        candidatePaths = obj["candidate_paths"]?.jsonArray?.map { it.jsonPrimitive.content }.orEmpty(),
                        includeGlobs = obj["include_globs"]?.jsonArray?.map { it.jsonPrimitive.content }.orEmpty(),
                        excludeGlobs = obj["exclude_globs"]?.jsonArray?.map { it.jsonPrimitive.content }.orEmpty(),
                        defaultBucket = obj["default_bucket"]?.jsonPrimitive?.content ?: "android",
                        requiresRootHint = obj["requires_root_hint"]?.jsonPrimitive?.booleanOrNull ?: false,
                        converterType = conv?.get("type")?.jsonPrimitive?.content,
                        converterRegion = conv?.get("default_region")?.jsonPrimitive?.content,
                        jksvFolder = hints?.get("jksv_folder")?.jsonPrimitive?.content,
                        pcFolder = hints?.get("pc_folder")?.jsonPrimitive?.content,
                        retroArchCore = hints?.get("retroarch_core")?.jsonPrimitive?.content,
                        standaloneDir = hints?.get("standalone_dir")?.jsonPrimitive?.content,
                    )
                }.getOrNull()
            }.filter { it.id.isNotBlank() && it.title.isNotBlank() }
        }
    }
}
