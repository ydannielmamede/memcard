package dev.memcard.app.data

import okhttp3.Credentials
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

data class RemoteGameItem(
    val id: Int,
    val name: String,
    val platform: String,
    val core: String,
    val openConflicts: Int,
    val versionCount: Int,
    val coverUrl: String,
)

data class RemoteConflictItem(
    val id: Int,
    val gameId: Int,
    val gameName: String,
    val relativePath: String,
    val reason: String,
    val detectedAt: String,
)

data class RouteProbeResult(
    val url: String,
    val reachable: Boolean,
    val latencyMs: Long,
    val detail: String,
)

class MemCardApiClient {
    private val http = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(12, TimeUnit.SECONDS)
        .build()

    fun fetchGames(account: PairedAccount): List<RemoteGameItem> {
        val base = account.panelUrl.trimEnd('/')
        val req = Request.Builder()
            .url("$base/api/v1/games/?per_page=100")
            .header("Authorization", "Bearer ${account.apiToken}")
            .build()
        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) throw IOException("Erro ao carregar jogos (HTTP ${resp.code})")
            val root = JSONObject(resp.body?.string().orEmpty())
            val arr = root.optJSONArray("games") ?: return emptyList()
            return buildList {
                for (i in 0 until arr.length()) {
                    val g = arr.getJSONObject(i)
                    val id = g.getInt("id")
                    add(
                        RemoteGameItem(
                            id = id,
                            name = g.optString("name", ""),
                            platform = g.optString("platform", ""),
                            core = g.optString("core", ""),
                            openConflicts = g.optInt("open_conflicts", 0),
                            versionCount = g.optInt("version_count", 0),
                            coverUrl = "$base/api/v1/games/$id/cover/",
                        )
                    )
                }
            }
        }
    }

    fun fetchOpenConflicts(account: PairedAccount): List<RemoteConflictItem> {
        val base = account.panelUrl.trimEnd('/')
        val req = Request.Builder()
            .url("$base/api/v1/conflicts/?status=open")
            .header("Authorization", "Bearer ${account.apiToken}")
            .build()
        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) throw IOException("Erro ao carregar conflitos (HTTP ${resp.code})")
            val root = JSONObject(resp.body?.string().orEmpty())
            val arr = root.optJSONArray("conflicts") ?: return emptyList()
            return buildList {
                for (i in 0 until arr.length()) {
                    val c = arr.getJSONObject(i)
                    add(
                        RemoteConflictItem(
                            id = c.getInt("id"),
                            gameId = c.optInt("game_id", 0),
                            gameName = c.optString("game_name", "Jogo"),
                            relativePath = c.optString("relative_path", ""),
                            reason = c.optString("reason", ""),
                            detectedAt = c.optString("detected_at", ""),
                        )
                    )
                }
            }
        }
    }

    fun resolveConflict(account: PairedAccount, conflictId: Int, chosenSide: String): Boolean {
        val base = account.panelUrl.trimEnd('/')
        val body = JSONObject().put("chosen_side", chosenSide).toString()
        val req = Request.Builder()
            .url("$base/api/v1/conflicts/$conflictId/resolve/")
            .header("Authorization", "Bearer ${account.apiToken}")
            .post(body.toRequestBody("application/json; charset=utf-8".toMediaType()))
            .build()
        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) throw IOException("Falha ao resolver conflito (HTTP ${resp.code})")
            return JSONObject(resp.body?.string().orEmpty()).optBoolean("ok", false)
        }
    }

    fun probeWebDavRoutes(account: PairedAccount): List<RouteProbeResult> {
        val probeClient = OkHttpClient.Builder()
            .connectTimeout(2, TimeUnit.SECONDS)
            .readTimeout(3, TimeUnit.SECONDS)
            .build()
        val basic = Credentials.basic(account.webdavUser, account.webdavPass)
        return account.webdavUrls.map { url ->
            val start = System.currentTimeMillis()
            try {
                val req = Request.Builder()
                    .url("${url.trimEnd('/')}/jksv/")
                    .method("PROPFIND", null)
                    .header("Authorization", basic)
                    .header("Depth", "0")
                    .build()
                probeClient.newCall(req).execute().use { resp ->
                    val elapsed = System.currentTimeMillis() - start
                    val ok = resp.isSuccessful || resp.code == 207
                    RouteProbeResult(
                        url = url,
                        reachable = ok,
                        latencyMs = elapsed,
                        detail = if (ok) "HTTP ${resp.code} (${elapsed}ms)" else "HTTP ${resp.code}",
                    )
                }
            } catch (e: Exception) {
                RouteProbeResult(
                    url = url,
                    reachable = false,
                    latencyMs = System.currentTimeMillis() - start,
                    detail = e.javaClass.simpleName,
                )
            }
        }
    }
}
