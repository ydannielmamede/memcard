package com.memcard.android.sync.adapters

import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.network.WebDavClient
import com.memcard.android.domain.model.RemoteSaveMeta
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

interface BucketAdapter {
    suspend fun findLatestRemote(game: MonitoredGameEntity, webDav: WebDavClient): RemoteSaveMeta?
    suspend fun packAndPush(
        game: MonitoredGameEntity,
        stagedFiles: List<Pair<String, File>>,
        deviceSlug: String,
        webDav: WebDavClient,
        workDir: File,
    ): RemoteSaveMeta

    suspend fun pullAndUnpack(
        game: MonitoredGameEntity,
        remote: RemoteSaveMeta,
        webDav: WebDavClient,
        extractDir: File,
    ): List<Pair<String, File>>

    companion object {
        fun utcTimestamp(): String {
            val fmt = SimpleDateFormat("yyyyMMdd'T'HHmmss'Z'", Locale.US)
            fmt.timeZone = TimeZone.getTimeZone("UTC")
            return fmt.format(Date())
        }

        fun sanitizeName(raw: String): String =
            raw.trim().replace(Regex("[/\\\\:*?\"<>|]"), "_").ifBlank { "jogo" }
    }
}
