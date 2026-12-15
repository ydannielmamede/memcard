package dev.memcard.app.data

import android.os.Build
import dev.memcard.app.BuildConfig
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

class PairingClient {
    private val http = OkHttpClient.Builder()
        .connectTimeout(6, TimeUnit.SECONDS)
        .readTimeout(12, TimeUnit.SECONDS)
        .build()

    fun claimPairingCode(
        panelBaseUrl: String,
        code: String,
        syncScope: SyncScopeMode = SyncScopeMode.RECOMPS_ONLY,
    ): PairedAccount {
        val base = panelBaseUrl.trim().trimEnd('/')
        val bodyJson = JSONObject().apply {
            put("code", code.trim())
            put("device_name", Build.MODEL ?: "Android")
            put("hostname", (Build.MODEL ?: "android").lowercase().replace(" ", "-"))
            put("os", "android")
            put("app_version", BuildConfig.VERSION_NAME)
        }
        val req = Request.Builder()
            .url("$base/api/v1/pairing/claim/")
            .post(bodyJson.toString().toRequestBody("application/json; charset=utf-8".toMediaType()))
            .build()

        http.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) {
                throw IOException("Pareamento falhou (HTTP ${resp.code}): $raw")
            }
            val obj = JSONObject(raw)
            val webdav = obj.getJSONObject("webdav")
            val api = obj.getJSONObject("api")
            val defaults = obj.getJSONObject("sync_defaults")
            val urlsArr = webdav.getJSONArray("urls")
            val webdavUrls = buildList {
                for (i in 0 until urlsArr.length()) {
                    add(urlsArr.getString(i))
                }
            }
            return PairedAccount(
                deviceId = obj.getString("device_id"),
                panelUrl = base,
                webdavUrls = webdavUrls,
                webdavUser = webdav.getString("username"),
                webdavPass = webdav.getString("password"),
                apiToken = api.getString("token"),
                jksvProfile = defaults.optString("jksv_profile", ""),
                syncScope = syncScope,
                recompRoots = listOf(
                    "/storage/emulated/0/Games",
                    "/storage/emulated/0/Documents",
                    "/storage/emulated/0/Download",
                ),
            )
        }
    }
}
