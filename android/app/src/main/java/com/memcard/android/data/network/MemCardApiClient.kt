package com.memcard.android.data.network

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.File
import java.security.MessageDigest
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

data class RemoteGameIndexItem(
    val id: Long,
    val name: String,
    val platform: String,
    val versionCount: Int,
    val openConflicts: Int,
    val hasCover: Boolean,
    val hasBanner: Boolean,
    val lastModified: String?,
    val latestRelativePath: String?,
)

data class RemoteVersionItem(
    val id: Long,
    val filename: String,
    val relativePath: String,
    val kind: String,
    val sizeBytes: Long,
    val sha256: String,
    val device: String?,
    val pinned: Boolean,
    val note: String,
    val integrityStatus: String,
    val integrityDetail: String,
    val modifiedAt: String?,
    val pruned: Boolean,
)

data class RemoteGameDetail(
    val id: Long,
    val name: String,
    val platform: String,
    val core: String,
    val hasCover: Boolean,
    val hasBanner: Boolean,
    val versions: List<RemoteVersionItem>,
)

data class VersionPinResult(
    val ok: Boolean,
    val pinned: Boolean = false,
    val note: String = "",
    val error: String? = null,
)

data class VersionRestoreResult(
    val ok: Boolean,
    val restoredPath: String = "",
    val shortHash: String = "",
    val error: String? = null,
)

data class VersionDownloadResult(
    val ok: Boolean,
    val bytesDownloaded: Long = 0L,
    val sha256: String = "",
    val error: String? = null,
)

data class MobileReleaseInfo(
    val available: Boolean,
    val version: String,
    val filename: String,
    val sizeBytes: Long,
    val sizeLabel: String,
    val sha256: String,
    val downloadUrl: String,
    val source: String,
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

    suspend fun fetchGamesIndex(
        serverUrl: String,
        apiToken: String,
    ): List<RemoteGameIndexItem> = withContext(Dispatchers.IO) {
        val req = Request.Builder()
            .url("${serverUrl.trimEnd('/')}/api/v1/games/index/")
            .header("Authorization", "Bearer $apiToken")
            .get()
            .build()
        runCatching {
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@withContext emptyList()
                val root = json.parseToJsonElement(resp.body?.string().orEmpty()).jsonObject
                val arr = root["games"]?.jsonArray ?: return@withContext emptyList()
                arr.mapNotNull { el ->
                    val obj = el.jsonObject
                    val id = obj["id"]?.jsonPrimitive?.longOrNull ?: return@mapNotNull null
                    RemoteGameIndexItem(
                        id = id,
                        name = obj["name"].stringOrNull().orEmpty(),
                        platform = obj["platform"].stringOrNull().orEmpty(),
                        versionCount = obj["version_count"]?.jsonPrimitive?.intOrNull ?: 0,
                        openConflicts = obj["open_conflicts"]?.jsonPrimitive?.intOrNull ?: 0,
                        hasCover = obj["has_cover"]?.jsonPrimitive?.booleanOrNull ?: false,
                        hasBanner = obj["has_banner"]?.jsonPrimitive?.booleanOrNull ?: false,
                        lastModified = obj["last_modified"].stringOrNull(),
                        latestRelativePath = obj["latest_relative_path"].stringOrNull(),
                    )
                }
            }
        }.getOrDefault(emptyList())
    }

    suspend fun fetchGameDetail(
        serverUrl: String,
        apiToken: String,
        remoteGameId: Long,
    ): RemoteGameDetail? = withContext(Dispatchers.IO) {
        val req = Request.Builder()
            .url("${serverUrl.trimEnd('/')}/api/v1/games/$remoteGameId/")
            .header("Authorization", "Bearer $apiToken")
            .get()
            .build()
        runCatching {
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@withContext null
                val root = json.parseToJsonElement(resp.body?.string().orEmpty()).jsonObject
                val g = root["game"]?.jsonObject ?: return@withContext null
                val versions = root["versions"]?.jsonArray?.mapNotNull { el ->
                    val v = el.jsonObject
                    val vid = v["id"]?.jsonPrimitive?.longOrNull ?: return@mapNotNull null
                    RemoteVersionItem(
                        id = vid,
                        filename = v["filename"].stringOrNull().orEmpty(),
                        relativePath = v["relative_path"].stringOrNull().orEmpty(),
                        kind = v["kind"].stringOrNull().orEmpty(),
                        sizeBytes = v["size"]?.jsonPrimitive?.longOrNull ?: 0L,
                        sha256 = v["sha256"].stringOrNull().orEmpty(),
                        device = v["device"].stringOrNull(),
                        pinned = v["pinned"]?.jsonPrimitive?.booleanOrNull ?: false,
                        note = v["note"].stringOrNull().orEmpty(),
                        integrityStatus = v["integrity_status"].stringOrNull() ?: "ok",
                        integrityDetail = v["integrity_detail"].stringOrNull().orEmpty(),
                        modifiedAt = v["modified_at"].stringOrNull(),
                        pruned = v["pruned"]?.jsonPrimitive?.booleanOrNull ?: false,
                    )
                }.orEmpty()
                RemoteGameDetail(
                    id = g["id"]?.jsonPrimitive?.longOrNull ?: remoteGameId,
                    name = g["name"].stringOrNull().orEmpty(),
                    platform = g["platform"].stringOrNull().orEmpty(),
                    core = g["core"].stringOrNull().orEmpty(),
                    hasCover = g["has_cover"]?.jsonPrimitive?.booleanOrNull ?: false,
                    hasBanner = g["has_banner"]?.jsonPrimitive?.booleanOrNull ?: false,
                    versions = versions,
                )
            }
        }.getOrNull()
    }

    suspend fun pinVersion(
        serverUrl: String,
        apiToken: String,
        versionId: Long,
        pinned: Boolean,
        note: String,
    ): VersionPinResult = withContext(Dispatchers.IO) {
        val cleanNote = note.trim().take(240)
        val payload = """{"pinned":$pinned,"note":${quoteJson(cleanNote)}}"""
        val req = Request.Builder()
            .url("${serverUrl.trimEnd('/')}/api/v1/versions/$versionId/pin/")
            .header("Authorization", "Bearer $apiToken")
            .post(payload.toRequestBody(jsonMedia))
            .build()
        runCatching {
            http.newCall(req).execute().use { resp ->
                val text = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) {
                    return@withContext VersionPinResult(
                        ok = false,
                        error = extractError(text) ?: "Falha ao fixar versão (HTTP ${resp.code}).",
                    )
                }
                val root = json.parseToJsonElement(text).jsonObject
                VersionPinResult(
                    ok = true,
                    pinned = root["pinned"]?.jsonPrimitive?.booleanOrNull ?: pinned,
                    note = root["note"].stringOrNull() ?: cleanNote,
                )
            }
        }.getOrElse { e ->
            VersionPinResult(ok = false, error = e.message ?: "Erro de rede ao fixar versão.")
        }
    }

    suspend fun restoreVersion(
        serverUrl: String,
        apiToken: String,
        versionId: Long,
    ): VersionRestoreResult = withContext(Dispatchers.IO) {
        val payload = """{"confirm_text":"CONFIRMAR"}"""
        val req = Request.Builder()
            .url("${serverUrl.trimEnd('/')}/api/v1/versions/$versionId/restore/")
            .header("Authorization", "Bearer $apiToken")
            .post(payload.toRequestBody(jsonMedia))
            .build()
        runCatching {
            http.newCall(req).execute().use { resp ->
                val text = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) {
                    return@withContext VersionRestoreResult(
                        ok = false,
                        error = extractError(text) ?: "Falha ao restaurar versão (HTTP ${resp.code}).",
                    )
                }
                val root = json.parseToJsonElement(text).jsonObject
                VersionRestoreResult(
                    ok = true,
                    restoredPath = root["restored_path"].stringOrNull().orEmpty(),
                    shortHash = root["short_hash"].stringOrNull().orEmpty(),
                )
            }
        }.getOrElse { e ->
            VersionRestoreResult(ok = false, error = e.message ?: "Erro de rede ao restaurar versão.")
        }
    }

    suspend fun downloadVersion(
        serverUrl: String,
        apiToken: String,
        versionId: Long,
        destFile: File,
    ): VersionDownloadResult = withContext(Dispatchers.IO) {
        val url = "${serverUrl.trimEnd('/')}/api/v1/versions/$versionId/download/"
        val req = Request.Builder()
            .url(url)
            .header("Authorization", "Bearer $apiToken")
            .get()
            .build()
        runCatching {
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) {
                    return@withContext VersionDownloadResult(
                        ok = false,
                        error = "Falha no download (HTTP ${resp.code}).",
                    )
                }
                val expectedSha = resp.header("X-MemCard-SHA256")?.trim().orEmpty()
                destFile.parentFile?.mkdirs()
                val (bytes, sha) = streamResponseToFileWithSha256(resp, destFile) { _, _ -> }
                if (expectedSha.isNotEmpty() && !sha.equals(expectedSha, ignoreCase = true)) {
                    destFile.delete()
                    return@withContext VersionDownloadResult(
                        ok = false,
                        error = "SHA-256 divergente — arquivo descartado.",
                    )
                }
                VersionDownloadResult(ok = true, bytesDownloaded = bytes, sha256 = sha)
            }
        }.getOrElse { e ->
            runCatching { destFile.delete() }
            VersionDownloadResult(ok = false, error = e.message ?: "Erro ao baixar versão.")
        }
    }

    suspend fun fetchMobileRelease(
        serverUrl: String,
        apiToken: String,
        forceRefresh: Boolean = true,
    ): MobileReleaseInfo? = withContext(Dispatchers.IO) {
        val suffix = if (forceRefresh) "?refresh=1" else ""
        val req = Request.Builder()
            .url("${serverUrl.trimEnd('/')}/api/v1/releases/$suffix")
            .header("Authorization", "Bearer $apiToken")
            .get()
            .build()
        runCatching {
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@withContext null
                val root = json.parseToJsonElement(resp.body?.string().orEmpty()).jsonObject
                val mobile = root["mobile_apk"]?.jsonObject ?: return@withContext null
                val apiUrl = mobile["api_download_url"].stringOrNull().orEmpty()
                val fallbackUrl = mobile["download_url"].stringOrNull().orEmpty()
                MobileReleaseInfo(
                    available = mobile["available"]?.jsonPrimitive?.booleanOrNull ?: false,
                    version = mobile["version"].stringOrNull().orEmpty(),
                    filename = mobile["filename"].stringOrNull().orEmpty(),
                    sizeBytes = mobile["size_bytes"]?.jsonPrimitive?.longOrNull ?: 0L,
                    sizeLabel = mobile["size_label"].stringOrNull() ?: "—",
                    sha256 = mobile["sha256"].stringOrNull().orEmpty(),
                    downloadUrl = apiUrl.ifBlank { fallbackUrl },
                    source = mobile["source"].stringOrNull().orEmpty(),
                )
            }
        }.getOrNull()
    }

    suspend fun downloadToFileWithSha256(
        url: String,
        apiToken: String?,
        sendAuthHeader: Boolean,
        destFile: File,
        onProgress: (Long, Long) -> Unit = { _, _ -> },
    ): Pair<Long, String> = withContext(Dispatchers.IO) {
        val builder = Request.Builder().url(url).get()
        if (sendAuthHeader && !apiToken.isNullOrBlank()) {
            builder.header("Authorization", "Bearer $apiToken")
        }
        http.newCall(builder.build()).execute().use { resp ->
            if (!resp.isSuccessful) {
                throw IllegalStateException("Download falhou (HTTP ${resp.code}).")
            }
            destFile.parentFile?.mkdirs()
            streamResponseToFileWithSha256(resp, destFile, onProgress)
        }
    }

    internal fun executeGetBytes(
        url: String,
        apiToken: String,
    ): Pair<Int, ByteArray?> {
        val req = Request.Builder()
            .url(url)
            .header("Authorization", "Bearer $apiToken")
            .get()
            .build()
        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) return resp.code to null
            return resp.code to resp.body?.bytes()
        }
    }

    private fun streamResponseToFileWithSha256(
        resp: okhttp3.Response,
        destFile: File,
        onProgress: (Long, Long) -> Unit,
    ): Pair<Long, String> {
        val body = resp.body ?: throw IllegalStateException("Resposta sem corpo.")
        val total = body.contentLength()
        val digest = MessageDigest.getInstance("SHA-256")
        var copied = 0L
        body.byteStream().use { input ->
            destFile.outputStream().use { output ->
                val buffer = ByteArray(32 * 1024)
                while (true) {
                    val read = input.read(buffer)
                    if (read <= 0) break
                    output.write(buffer, 0, read)
                    digest.update(buffer, 0, read)
                    copied += read
                    onProgress(copied, total)
                }
                output.flush()
            }
        }
        val shaHex = digest.digest().joinToString("") { "%02x".format(it) }
        return copied to shaHex
    }

    private fun kotlinx.serialization.json.JsonElement?.stringOrNull(): String? {
        if (this == null || this is JsonNull) return null
        return runCatching { this.jsonPrimitive.content }.getOrNull()
    }

    private fun extractError(body: String): String? = runCatching {
        val obj: JsonObject = json.parseToJsonElement(body).jsonObject
        obj["detail"]?.jsonPrimitive?.content ?: obj["error"]?.jsonPrimitive?.content
    }.getOrNull()

    private fun quoteJson(s: String): String =
        "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"") + "\""
}
