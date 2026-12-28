package com.memcard.android.data.network

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.util.concurrent.TimeUnit

data class PairingClaimResult(
    val ok: Boolean,
    val deviceName: String = "",
    val deviceSlug: String = "",
    val apiToken: String = "",
    val webdavAvailable: Boolean = false,
    val error: String? = null,
)

data class WebDavProvisionResult(
    val ok: Boolean,
    val baseUrl: String = "",
    val username: String = "",
    val password: String = "",
    val error: String? = null,
)

data class PresetsFetchResult(
    val notModified: Boolean,
    val body: String? = null,
    val etag: String? = null,
    val error: String? = null,
)

data class ServerHealthResult(
    val online: Boolean,
    val latencyMs: Long = 0L,
    val panelVersion: String = "",
)

object PairingInputNormalizer {
    private val schemeRegex = Regex("^([a-zA-Z][a-zA-Z0-9+.-]*)://(.*)$")

    fun normalizeServerUrl(raw: String): String {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return ""
        val candidate = when {
            trimmed.startsWith("http://", ignoreCase = true) ->
                "http://" + trimmed.substring(7)
            trimmed.startsWith("https://", ignoreCase = true) ->
                "https://" + trimmed.substring(8)
            trimmed.contains("://") -> return ""
            else -> "http://$trimmed"
        }.trimEnd('/')
        val match = schemeRegex.matchEntire(candidate) ?: return ""
        val rest = match.groupValues[2]
        if (rest.isEmpty() || rest.any { it.isWhitespace() }) return ""
        val authority = rest.substringBefore('/').substringBefore('?').substringBefore('#')
        if (authority.isBlank()) return ""
        return candidate
    }

    fun normalizePairingCode(raw: String): String {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return ""
        val codeIdx = trimmed.indexOf("code=", ignoreCase = true)
        val extracted = when {
            codeIdx >= 0 ->
                trimmed.substring(codeIdx + 5).substringBefore('&').substringBefore('#')
            trimmed.contains(':') -> trimmed.substringAfterLast(':')
            else -> trimmed
        }
        return extracted
            .filter { it.isLetterOrDigit() && it.code < 128 }
            .uppercase()
            .take(8)
    }
}

class MemCardApiClient(
    private val http: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(20, TimeUnit.SECONDS)
        .build(),
) {
    private val json = Json { ignoreUnknownKeys = true }
    private val jsonMedia = "application/json; charset=utf-8".toMediaType()

    suspend fun claimPairing(
        serverUrl: String,
        code: String,
        deviceName: String,
    ): PairingClaimResult = withContext(Dispatchers.IO) {
        val cleanUrl = PairingInputNormalizer.normalizeServerUrl(serverUrl)
        if (cleanUrl.isBlank()) {
            return@withContext PairingClaimResult(
                ok = false,
                error = "Informe um endereço de servidor válido (ex.: 192.168.0.52:8000).",
            )
        }
        val cleanCode = PairingInputNormalizer.normalizePairingCode(code)
        if (cleanCode.length != 8) {
            return@withContext PairingClaimResult(
                ok = false,
                error = "O código deve ter 8 caracteres (ex.: ABCD-2345).",
            )
        }
        val payload = """{"code":${quoteJson(cleanCode)},"device_name":${quoteJson(deviceName)}}"""
        val req = Request.Builder()
            .url("$cleanUrl/api/v1/device-pairings/claim/")
            .post(payload.toRequestBody(jsonMedia))
            .build()
        runCatching {
            http.newCall(req).execute().use { resp ->
                val text = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) {
                    return@withContext PairingClaimResult(
                        ok = false,
                        error = extractError(text) ?: "Código inválido ou expirado (${resp.code}).",
                    )
                }
                val root = json.parseToJsonElement(text).jsonObject
                val dev = root["device"]?.jsonObject
                val tok = root["api_token"]?.jsonObject
                val token = tok?.get("token")?.jsonPrimitive?.content.orEmpty()
                if (token.isBlank()) {
                    return@withContext PairingClaimResult(ok = false, error = "Token ausente na resposta.")
                }
                PairingClaimResult(
                    ok = true,
                    deviceName = dev?.get("name")?.jsonPrimitive?.content ?: deviceName,
                    deviceSlug = dev?.get("slug")?.jsonPrimitive?.content ?: "android",
                    apiToken = token,
                    webdavAvailable = root["webdav_available"]?.jsonPrimitive?.booleanOrNull ?: false,
                )
            }
        }.getOrElse { e ->
            PairingClaimResult(ok = false, error = "Falha de conexão: ${e.message ?: "erro de rede"}")
        }
    }

    suspend fun provisionWebDav(serverUrl: String, apiToken: String): WebDavProvisionResult =
        withContext(Dispatchers.IO) {
            val cleanUrl = PairingInputNormalizer.normalizeServerUrl(serverUrl)
            if (cleanUrl.isBlank()) {
                return@withContext WebDavProvisionResult(
                    ok = false,
                    error = "Endereço de servidor inválido para provisionar WebDAV.",
                )
            }
            val req = Request.Builder()
                .url("$cleanUrl/api/v1/device-pairings/webdav/")
                .header("Authorization", "Bearer $apiToken")
                .post("{}".toRequestBody(jsonMedia))
                .build()
            runCatching {
                http.newCall(req).execute().use { resp ->
                    val text = resp.body?.string().orEmpty()
                    if (!resp.isSuccessful) {
                        return@withContext WebDavProvisionResult(
                            ok = false,
                            error = extractError(text) ?: "WebDAV indisponível (${resp.code}).",
                        )
                    }
                    val root = json.parseToJsonElement(text).jsonObject
                    val wd = root["webdav"]?.jsonObject
                    WebDavProvisionResult(
                        ok = true,
                        baseUrl = wd?.get("base_url")?.jsonPrimitive?.content.orEmpty().trimEnd('/'),
                        username = wd?.get("username")?.jsonPrimitive?.content.orEmpty(),
                        password = wd?.get("password")?.jsonPrimitive?.content.orEmpty(),
                    )
                }
            }.getOrElse { e ->
                WebDavProvisionResult(ok = false, error = e.message ?: "Erro ao provisionar WebDAV.")
            }
        }

    suspend fun checkHealth(serverUrl: String, apiToken: String): ServerHealthResult =
        withContext(Dispatchers.IO) {
            val start = System.currentTimeMillis()
            val req = Request.Builder()
                .url("${serverUrl.trimEnd('/')}/api/v1/")
                .header("Authorization", "Bearer $apiToken")
                .get()
                .build()
            runCatching {
                http.newCall(req).execute().use { resp ->
                    val latency = (System.currentTimeMillis() - start).coerceAtLeast(1)
                    if (!resp.isSuccessful) return@withContext ServerHealthResult(online = false)
                    val root = runCatching { json.parseToJsonElement(resp.body?.string().orEmpty()).jsonObject }.getOrNull()
                    ServerHealthResult(
                        online = true,
                        latencyMs = latency,
                        panelVersion = root?.get("panel_version")?.jsonPrimitive?.content.orEmpty(),
                    )
                }
            }.getOrElse { ServerHealthResult(online = false) }
        }

    suspend fun fetchAndroidPresets(
        serverUrl: String,
        apiToken: String,
        etag: String?,
    ): PresetsFetchResult = withContext(Dispatchers.IO) {
        val builder = Request.Builder()
            .url("${serverUrl.trimEnd('/')}/api/v1/presets/android/")
            .header("Authorization", "Bearer $apiToken")
            .get()
        if (!etag.isNullOrBlank()) {
            builder.header("If-None-Match", etag)
        }
        runCatching {
            http.newCall(builder.build()).execute().use { resp ->
                if (resp.code == 304) {
                    return@withContext PresetsFetchResult(notModified = true, etag = resp.header("ETag") ?: etag)
                }
                if (!resp.isSuccessful) {
                    return@withContext PresetsFetchResult(notModified = false, error = "HTTP ${resp.code}")
                }
                PresetsFetchResult(
                    notModified = false,
                    body = resp.body?.string(),
                    etag = resp.header("ETag"),
                )
            }
        }.getOrElse { e ->
            PresetsFetchResult(notModified = false, error = e.message)
        }
    }

    suspend fun triggerScan(serverUrl: String, apiToken: String): Boolean = withContext(Dispatchers.IO) {
        val req = Request.Builder()
            .url("${serverUrl.trimEnd('/')}/api/scan/")
            .header("Authorization", "Bearer $apiToken")
            .post("{}".toRequestBody(jsonMedia))
            .build()
        runCatching { http.newCall(req).execute().use { it.isSuccessful } }.getOrDefault(false)
    }

    private fun extractError(body: String): String? = runCatching {
        val obj: JsonObject = json.parseToJsonElement(body).jsonObject
        obj["detail"]?.jsonPrimitive?.content ?: obj["error"]?.jsonPrimitive?.content
    }.getOrNull()

    private fun quoteJson(s: String): String =
        "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"") + "\""
}
