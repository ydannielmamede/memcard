package dev.memcard.app.data

import android.content.Context
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

enum class SyncScopeMode(val key: String) {
    RECOMPS_ONLY("recomps_only"),
    EMULATORS_ONLY("emulators_only"),
    BOTH("both"),
}

data class PairedAccount(
    val deviceId: String,
    val panelUrl: String,
    val webdavUrls: List<String>,
    val webdavUser: String,
    val webdavPass: String,
    val apiToken: String,
    val jksvProfile: String,
    val syncScope: SyncScopeMode,
    val recompRoots: List<String>,
)

class SecureStore(context: Context) {
    private val masterKey = MasterKey.Builder(context)
        .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
        .build()

    private val prefs = EncryptedSharedPreferences.create(
        context,
        "memcard_secure_prefs",
        masterKey,
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
    )

    fun savePairedAccount(account: PairedAccount) {
        prefs.edit()
            .putString("device_id", account.deviceId)
            .putString("panel_url", account.panelUrl)
            .putString("webdav_urls", account.webdavUrls.joinToString("\n"))
            .putString("webdav_user", account.webdavUser)
            .putString("webdav_pass", account.webdavPass)
            .putString("api_token", account.apiToken)
            .putString("jksv_profile", account.jksvProfile)
            .putString("sync_scope", account.syncScope.key)
            .putString("recomp_roots", account.recompRoots.joinToString("\n"))
            .apply()
    }

    fun loadPairedAccount(): PairedAccount? {
        val token = prefs.getString("api_token", null) ?: return null
        val panelUrl = prefs.getString("panel_url", null) ?: return null
        val scopeKey = prefs.getString("sync_scope", SyncScopeMode.RECOMPS_ONLY.key)
        val scope = SyncScopeMode.entries.firstOrNull { it.key == scopeKey }
            ?: SyncScopeMode.RECOMPS_ONLY
        val webdavUrls = (prefs.getString("webdav_urls", "") ?: "")
            .lines()
            .map { it.trim() }
            .filter { it.isNotEmpty() }
        val recompRoots = (prefs.getString("recomp_roots", "") ?: "")
            .lines()
            .map { it.trim() }
            .filter { it.isNotEmpty() }
            .ifEmpty {
                listOf(
                    "/storage/emulated/0/Games",
                    "/storage/emulated/0/Documents",
                    "/storage/emulated/0/Download",
                )
            }
        return PairedAccount(
            deviceId = prefs.getString("device_id", "android") ?: "android",
            panelUrl = panelUrl,
            webdavUrls = webdavUrls,
            webdavUser = prefs.getString("webdav_user", "") ?: "",
            webdavPass = prefs.getString("webdav_pass", "") ?: "",
            apiToken = token,
            jksvProfile = prefs.getString("jksv_profile", "") ?: "",
            syncScope = scope,
            recompRoots = recompRoots,
        )
    }

    fun clear() {
        prefs.edit().clear().apply()
    }
}
