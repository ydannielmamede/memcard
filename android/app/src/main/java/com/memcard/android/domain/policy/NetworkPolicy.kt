package com.memcard.android.domain.policy

object NetworkPolicy {
    const val MOBILE_DATA_LIMIT_BYTES: Long = 10L * 1024L * 1024L // 10 MB

    fun requiresWifi(estimatedBytes: Long, wifiOnlyAlways: Boolean): Boolean {
        if (wifiOnlyAlways) return true
        return estimatedBytes > MOBILE_DATA_LIMIT_BYTES
    }

    fun canSyncNow(
        estimatedBytes: Long,
        isConnected: Boolean,
        isUnmeteredWifi: Boolean,
        wifiOnlyAlways: Boolean,
        isPowerSaveMode: Boolean,
        isManualTrigger: Boolean,
    ): Boolean {
        if (!isConnected) return false
        if (!isManualTrigger && isPowerSaveMode) return false
        if (requiresWifi(estimatedBytes, wifiOnlyAlways) && !isUnmeteredWifi) return false
        return true
    }
}
