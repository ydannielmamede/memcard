package com.memcard.android.sync.adapters

import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.network.WebDavEntry
import com.memcard.android.domain.policy.GlobMatcher
import com.memcard.android.sync.ZipSafety
import java.io.File
import java.io.IOException

/** Directory listings use Depth 1. Never accept a partial tree as a complete save. */
internal object DirectTree {
    private const val MAX_DIRECTORIES = 256
    private const val MAX_ENTRIES = 10000
    private const val MAX_DEPTH = 6

    fun isState(path: String): Boolean =
        path.split('/').any { it.equals("states", true) } ||
            path.substringAfterLast('/').contains(".state", true)

    fun validate(path: String): String {
        require(path.split('/').all {
            it.isNotEmpty() && it != "." && it != ".." && !it.contains('\\') && it.none(Char::isISOControl)
        }) { "Caminho de save inválido." }
        return path
    }

    suspend fun list(
        game: MonitoredGameEntity,
        dir: String,
        listChildren: suspend (String) -> List<WebDavEntry>,
    ): List<WebDavEntry> {
        val queue = ArrayDeque<Pair<String, Int>>()
        queue.add(validate(dir) to 0)
        val paths = mutableSetOf<String>()
        val files = mutableListOf<WebDavEntry>()
        var dirs = 1
        while (queue.isNotEmpty()) {
            val (parent, depth) = queue.removeFirst()
            for (entry in listChildren(parent)) {
                val path = validate(entry.relativePath)
                require(path == "$parent/${entry.name}" && '/' !in entry.name && paths.add(path)) {
                    "Resposta WebDAV ambígua ou fora da pasta do jogo."
                }
                check(paths.size <= MAX_ENTRIES) { "Escolha uma pasta de saves menor." }
                val rel = path.removePrefix("$dir/")
                if (entry.name.startsWith(".memcard-") || entry.name.endsWith(".part")) continue
                if (game.serverBucket.equals("retroarch", true) && !game.syncStatesOptIn && isState(rel)) continue
                if (entry.isDirectory) {
                    check(depth < MAX_DEPTH && ++dirs <= MAX_DIRECTORIES) { "Escolha uma pasta de saves menor." }
                    queue.add(path to depth + 1)
                } else {
                    // Keep the server path for GET and the full game-relative path for hashing and restore.
                    files.add(entry.copy(name = rel))
                }
            }
        }
        val matched = GlobMatcher.filterPaths(
            files.map { it.name }, game.includeGlobs.split(','), game.excludeGlobs.split(','),
        ).toSet()
        return files.filter { it.name in matched }
    }

    suspend fun download(
        entries: List<WebDavEntry>,
        expectedTag: String?,
        dest: File,
        fetch: suspend (String, File) -> Long,
    ): List<Pair<String, File>> {
        if (entries.isEmpty() || BucketAdapter.computeDirectoryRemoteTag(entries) != expectedTag) {
            throw IOException("A pasta mudou durante a comparação.")
        }
        return entries.map { entry ->
            val file = ZipSafety.resolveSafeChild(dest, validate(entry.name))
            file.parentFile?.mkdirs()
            val size = fetch(entry.relativePath, file)
            if (size != entry.sizeBytes || !file.isFile || file.length() != size) {
                throw IOException("Tamanho do save diferente do informado pelo servidor.")
            }
            entry.name to file
        }
    }
}
