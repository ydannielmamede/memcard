package com.memcard.android.sync

import com.memcard.android.data.db.CachedConflictEntity
import com.memcard.android.domain.model.RemoteSaveMeta
import java.io.File

/** A marker outlives cancellation and process death, including offline launch attempts. */
internal class ApplyGuard(directory: File, gameId: Long) {
    private val marker = File(directory, "applying-$gameId")
    val pending get() = marker.exists()

    fun begin(before: String, after: String) {
        check(after.isNotEmpty())
        // An explicit recovery may replace a pending marker, but a partial tree
        // must never become a known good base after a second interruption.
        val record = if (pending) listOf(after) else listOf(before, after)
        marker.outputStream().use {
            it.write(record.joinToString("\n").toByteArray())
            it.fd.sync()
        }
    }

    fun recover(actual: String): Boolean {
        if (!pending) return true
        val records = marker.readText().split('\n')
        if (records.size !in 1..2 || records.last().isEmpty() || actual !in records) return false
        return marker.delete()
    }

    fun verify(expected: String, actual: String) {
        check(actual == expected && pending && recover(actual)) {
            "A cópia no aparelho não confere. Abra os backups do jogo antes de continuar."
        }
    }
}

internal fun CachedConflictEntity.matchesCopies(localHash: String, remote: RemoteSaveMeta?, tag: String?): Boolean =
    !resolved && localSha256 == localHash && remote != null && remote.remotePath == remotePath &&
        remote.sizeBytes == remoteSizeBytes && remoteSha256 == tag
