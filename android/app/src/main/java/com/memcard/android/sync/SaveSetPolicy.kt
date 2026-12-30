package com.memcard.android.sync

/** Inputs are verified content fingerprints, "deleted" (explicit removal), or null (absent). */
internal object SaveSetPolicy {
    enum class Decision { DEFER, WAIT, CONFIRM, APPLY, PUBLISH, CONFLICT }

    fun decide(
        base: String?, local: String?, remote: String?,
        readable: Boolean, sameBinding: Boolean, playing: Boolean,
    ): Decision = when {
        !readable || !sameBinding || playing -> Decision.DEFER
        base != null && (local == null || remote == null) -> Decision.DEFER
        local == null && remote == null -> Decision.WAIT
        local == remote -> Decision.CONFIRM
        base == null && (local == null || remote == null) && (local ?: remote) == "deleted" -> Decision.DEFER
        base == "deleted" -> Decision.CONFLICT
        local == base -> Decision.APPLY
        remote == base -> Decision.PUBLISH
        else -> Decision.CONFLICT
    }
}
