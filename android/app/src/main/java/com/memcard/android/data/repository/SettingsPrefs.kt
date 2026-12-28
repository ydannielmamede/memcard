package com.memcard.android.data.repository

import android.content.Context
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** Preferências não sensíveis (nunca guarda tokens ou senhas). */
class SettingsPrefs(context: Context) {
    private val prefs = context.getSharedPreferences("memcard_ui_prefs", Context.MODE_PRIVATE)

    private val _darkMode = MutableStateFlow(prefs.getBoolean(KEY_DARK_MODE, true))
    val darkMode: StateFlow<Boolean> = _darkMode.asStateFlow()

    private val _wifiOnlyAlways = MutableStateFlow(prefs.getBoolean(KEY_WIFI_ONLY, false))
    val wifiOnlyAlways: StateFlow<Boolean> = _wifiOnlyAlways.asStateFlow()

    private val _invisibleMode = MutableStateFlow(prefs.getBoolean(KEY_INVISIBLE_MODE, true))
    val invisibleMode: StateFlow<Boolean> = _invisibleMode.asStateFlow()

    private val _persistentOemService = MutableStateFlow(prefs.getBoolean(KEY_PERSISTENT_OEM, false))
    val persistentOemService: StateFlow<Boolean> = _persistentOemService.asStateFlow()

    private val _syncStatesOptIn = MutableStateFlow(prefs.getBoolean(KEY_SYNC_STATES, false))
    val syncStatesOptIn: StateFlow<Boolean> = _syncStatesOptIn.asStateFlow()

    fun isWifiOnlyAlways(): Boolean = _wifiOnlyAlways.value

    fun setDarkMode(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_DARK_MODE, enabled).apply()
        _darkMode.value = enabled
    }

    fun setWifiOnlyAlways(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_WIFI_ONLY, enabled).apply()
        _wifiOnlyAlways.value = enabled
    }

    fun setInvisibleMode(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_INVISIBLE_MODE, enabled).apply()
        _invisibleMode.value = enabled
    }

    fun setPersistentOemService(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_PERSISTENT_OEM, enabled).apply()
        _persistentOemService.value = enabled
    }

    fun setSyncStatesOptIn(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_SYNC_STATES, enabled).apply()
        _syncStatesOptIn.value = enabled
    }

    companion object {
        private const val KEY_DARK_MODE = "dark_mode"
        private const val KEY_WIFI_ONLY = "wifi_only_always"
        private const val KEY_INVISIBLE_MODE = "invisible_mode"
        private const val KEY_PERSISTENT_OEM = "persistent_oem_service"
        private const val KEY_SYNC_STATES = "sync_states_opt_in"
    }
}
