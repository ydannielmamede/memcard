package com.memcard.android.access

import android.os.Process

/**
 * Resolve caminhos dinamicamente respeitando multi-usuário Android
 * (perfis de trabalho, segundo espaço, etc.) — nunca chumba /0/.
 */
object AndroidUserPaths {
    fun currentUserId(): Int {
        return runCatching {
            val handle = Process.myUserHandle()
            val method = handle.javaClass.getMethod("getIdentifier")
            (method.invoke(handle) as? Int) ?: 0
        }.getOrDefault(Process.myUid() / 100000)
    }

    fun publicStorageRoot(userId: Int = currentUserId()): String =
        "/storage/emulated/$userId"

    fun androidDataPath(packageName: String, userId: Int = currentUserId()): String =
        "${publicStorageRoot(userId)}/Android/data/$packageName"

    fun internalDataPath(packageName: String, userId: Int = currentUserId()): String =
        "/data/user/$userId/$packageName"

    fun expandTemplate(template: String, packageName: String? = null, userId: Int = currentUserId()): String {
        var result = template
            .replace("{storage}", publicStorageRoot(userId))
            .replace("{uid}", userId.toString())
        if (!packageName.isNullOrBlank()) {
            result = result.replace("{pkg}", packageName)
        }
        return result
    }

    fun inferRequiredLayer(path: String): String {
        val norm = path.replace('\\', '/')
        return when {
            norm.startsWith("/data/user/") || norm.startsWith("/data/data/") -> "ROOT"
            norm.contains("/Android/data/") || norm.contains("/Android/obb/") -> "SHIZUKU"
            else -> "PUBLIC"
        }
    }
}
