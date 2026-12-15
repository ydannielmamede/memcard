package dev.memcard.app.data

import android.content.Context
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import org.json.JSONArray
import org.json.JSONObject

enum class SyncScopeMode(val key: String) {
    RECOMPS_ONLY("recomps_only"),
    EMULATORS_ONLY("emulators_only"),
    BOTH("both"),
}

data class LinkedGameMapping(
    val name: String,
    val jksvFolder: String,
    val localDir: String,
    val jksvProfile: String = "",
    val enabled: Boolean = true,
)

data class SyncHistoryEntry(
    val timestamp: String,
    val summary: String,
    val origin: String,
    val ok: Boolean,
)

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
            .lines().map { it.trim() }.filter { it.isNotEmpty() }
        val recompRoots = (prefs.getString("recomp_roots", "") ?: "")
            .lines().map { it.trim() }.filter { it.isNotEmpty() }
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

    fun loadLinkedGames(): List<LinkedGameMapping> {
        val raw = prefs.getString("linked_games_json", null) ?: return emptyList()
        return try {
            val arr = JSONArray(raw)
            buildList {
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    add(
                        LinkedGameMapping(
                            name = o.getString("name"),
                            jksvFolder = o.getString("jksv_folder"),
                            localDir = o.getString("local_dir"),
                            jksvProfile = o.optString("jksv_profile", ""),
                            enabled = o.optBoolean("enabled", true),
                        )
                    )
                }
            }
        } catch (_: Exception) {
            emptyList()
        }
    }

    fun saveLinkedGames(games: List<LinkedGameMapping>) {
        val arr = JSONArray()
        games.forEach { g ->
            arr.put(
                JSONObject()
                    .put("name", g.name)
                    .put("jksv_folder", g.jksvFolder)
                    .put("local_dir", g.localDir)
                    .put("jksv_profile", g.jksvProfile)
                    .put("enabled", g.enabled)
            )
        }
        prefs.edit().putString("linked_games_json", arr.toString()).apply()
    }

    fun appendSyncHistory(entry: SyncHistoryEntry) {
        val current = loadSyncHistory().toMutableList()
        current.add(0, entry)
        val trimmed = current.take(30)
        val arr = JSONArray()
        trimmed.forEach { e ->
            arr.put(
                JSONObject()
                    .put("timestamp", e.timestamp)
                    .put("summary", e.summary)
                    .put("origin", e.origin)
                    .put("ok", e.ok)
            )
        }
        prefs.edit()
            .putString("sync_history_json", arr.toString())
            .putString("last_sync_label", "${entry.timestamp} · ${entry.summary}")
            .apply()
    }

    fun loadSyncHistory(): List<SyncHistoryEntry> {
        val raw = prefs.getString("sync_history_json", null) ?: return emptyList()
        return try {
            val arr = JSONArray(raw)
            buildList {
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    add(
                        SyncHistoryEntry(
                            timestamp = o.optString("timestamp", ""),
                            summary = o.optString("summary", ""),
                            origin = o.optString("origin", ""),
                            ok = o.optBoolean("ok", true),
                        )
                    )
                }
            }
        } catch (_: Exception) {
            emptyList()
        }
    }

    fun lastSyncLabel(): String = prefs.getString("last_sync_label", "Nunca sincronizado") ?: "Nunca sincronizado"

    fun isAutoAppTriggerEnabled(): Boolean = prefs.getBoolean("auto_app_trigger", false)
    fun setAutoAppTriggerEnabled(enabled: Boolean) {
        prefs.edit().putBoolean("auto_app_trigger", enabled).apply()
    }

    fun isWifiOnly(): Boolean = prefs.getBoolean("wifi_only", true)
    fun setWifiOnly(wifiOnly: Boolean) {
        prefs.edit().putBoolean("wifi_only", wifiOnly).apply()
    }

    fun loadMonitoredPackages(): Set<String> =
        prefs.getStringSet("monitored_packages", emptySet())?.toSet() ?: emptySet()

    fun saveMonitoredPackages(packages: Set<String>) {
        prefs.edit().putStringSet("monitored_packages", packages).apply()
    }

    fun clear() {
        prefs.edit().clear().apply()
    }
}
