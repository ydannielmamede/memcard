package com.memcard.android.sync

import java.io.IOException

internal object SyncPolicy {
    fun allowed(enabled: Boolean, mode: String, manual: Boolean) =
        enabled && (manual || mode == "AUTO")

    // A deferred operation must compare the two copies again, even after a manual override.
    fun direction(requested: String?, manual: Boolean) = requested.takeIf { manual }

    fun retry(mode: String, error: Exception) = mode == "AUTO" && error is IOException
}
