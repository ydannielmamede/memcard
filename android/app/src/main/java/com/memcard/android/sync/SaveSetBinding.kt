package com.memcard.android.sync

import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.sync.adapters.DirectTree
import org.json.JSONObject
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.UUID

/** One dedicated public directory per game. State is private and contains no bearer token. */
internal class SaveSetBinding private constructor(
    private val file: File,
    private val state: JSONObject,
    val transport: SaveSetTransport,
) {
    val label: String get() = "${state.getString("player")} · ${state.getString("profile")} · ${state.getString("format")}"
    val base: String? get() = state.optString("base").ifEmpty { null }

    fun head(): SetHead {
        val content = state.optString("pendingContent").ifEmpty { null }
        val operation = if (content != null) state.getString("operation") else null
        val head = transport.head(operation, content)
        verify(head)
        return head
    }

    // A receipt proves publication only. The phone must still reread the files before acknowledging.
    fun comparisonBase(head: SetHead): String? =
        if (head.recoveredRevision == null) base else state.getString("pendingContent")

    private fun verify(it: SetHead) {
        if (state.getString("format") == "retroarch-sram-v1") {
            check(it.tree?.paths?.all { path -> !DirectTree.isState(path) &&
                File(path).extension.lowercase() in setOf("srm", "sav", "rtc") } != false)
        }
        check(it.set == state.getString("set") && it.device == state.getLong("device")) {
            "A conta ou o aparelho mudou. Confira o pareamento."
        }
    }

    fun operation(content: String, head: SetHead): String {
        val pending = digest("${head.revision}/$content")
        if (state.optString("pending") == pending) return state.getString("operation")
        val operation = UUID.randomUUID().toString()
        state.put("pending", pending).put("operation", operation).put("pendingContent", content)
        persist()
        return operation
    }

    private val alternatives get() = SafetyRingBuffer(File(file.parentFile, "set-alternatives"), 2)

    fun preserveChoice(gameId: Long, files: List<Pair<String, File>>, winner: String, expected: String,
                       revision: String? = null, operation: String? = null) {
        require((revision != null) xor (operation != null))
        val snapshot = alternatives.createSnapshot(gameId, files)
        val checkDir = Files.createTempDirectory(requireNotNull(file.parentFile).toPath(), "verify-").toFile()
        try {
            val restored = alternatives.restoreSnapshot(snapshot.file, checkDir, snapshot.sha256)
            check(SetTree.local(restored.map { it to File(checkDir, it) }).content == expected) {
                "A cópia para desfazer não confere."
            }
            java.io.FileOutputStream(snapshot.file, true).use { it.fd.sync() }
            state.put("choice", JSONObject()
                .put("archive", snapshot.file.name).put("sha", snapshot.sha256)
                .put("expectedRevision", revision).put("expectedOperation", operation)
                .put("winner", winner).put("alternative", expected))
            persist()
        } finally {
            checkDir.deleteRecursively()
        }
    }

    val undoRevision: String? get() {
        val choice = state.optJSONObject("choice") ?: return null
        return choice.optString("revision").takeIf {
            it.isNotEmpty() && it == state.optString("revision") && choice.getString("winner") == base
        }
    }

    fun undoFiles(gameId: Long, head: SetHead, current: SetTree, expected: String, dir: File): List<Pair<String, File>> {
        check(undoRevision == expected && head.revision == expected && head.confirmed &&
            head.tree?.content == base && current.content == base && !state.has("pending")) {
            "O progresso mudou. Compare as versões novamente."
        }
        val choice = state.getJSONObject("choice")
        val archive = alternatives.listSnapshots(gameId).single { it.name == choice.getString("archive") }
        val paths = alternatives.restoreSnapshot(archive, dir, choice.getString("sha"))
        val files = paths.map { it to ZipSafety.resolveSafeChild(dir, it) }
        val restored = SetTree.local(files)
        check(restored.content == choice.getString("alternative") && restored.paths == current.paths) {
            "A cópia anterior não corresponde ao conjunto."
        }
        return files
    }

    fun acknowledge(head: SetHead) {
        val content = requireNotNull(head.tree?.content)
        if (base == content && state.optString("revision") == head.revision && !state.has("pending")) return
        recordBase(content, requireNotNull(head.revision), head.localOperation)
    }

    private fun recordBase(content: String, revision: String, localOperation: String?) {
        state.optJSONObject("choice")?.let { choice ->
            val matches = choice.optString("expectedRevision") == revision ||
                (localOperation != null && choice.optString("expectedOperation") == localOperation)
            if (matches && choice.getString("winner") == content && !choice.has("revision")) {
                choice.put("revision", revision)
            } else if (choice.optString("revision") != revision) {
                state.remove("choice")
            }
        }
        state.put("base", content).put("revision", revision)
        state.remove("pendingContent")
        state.remove("pending")
        state.remove("operation")
        persist()
    }

    private fun persist() {
        val tmp = File.createTempFile("save-set-", ".tmp", file.parentFile)
        try {
            tmp.outputStream().use { out ->
                out.write(state.toString().toByteArray())
                out.fd.sync()
            }
            Files.move(tmp.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
        } finally {
            tmp.delete()
        }
    }

    fun inspect(game: MonitoredGameEntity): Map<String, Long> {
        val root = File(game.rootPath)
        check(game.accessLayer == "PUBLIC" && root.isAbsolute && root.parentFile != null &&
            root.isDirectory && root.canRead() && root.canWrite()) { "Confira a pasta e a permissão do jogo." }
        check(root.canonicalPath == state.getString("root") && !Files.isSymbolicLink(root.toPath()))
        val files = mutableMapOf<String, Long>()
        var bytes = 0L
        var directories = 0
        fun visit(dir: File, depth: Int) {
            check(depth <= 6 && ++directories <= 256)
            val children = checkNotNull(dir.listFiles()) { "Não foi possível ler toda a pasta." }
            for (child in children) {
                check(!Files.isSymbolicLink(child.toPath()) && child.canRead())
                if (child.isDirectory) {
                    visit(child, depth + 1)
                } else {
                    val rel = child.relativeTo(root).invariantSeparatorsPath
                    val size = child.length()
                    check(child.isFile && files.size < 512 && size in 0..(SET_LIMIT - bytes))
                    check(!rel.contains(".memcard-tmp."))
                    if (state.getString("format") == "retroarch-sram-v1") {
                        check(!DirectTree.isState(rel) && child.extension.lowercase() in setOf("srm", "sav", "rtc")) {
                            "Use uma pasta exclusiva de SRAM, sem estados de emulação."
                        }
                    }
                    files[rel] = size
                    bytes += size
                }
            }
        }
        visit(root, 0)
        return files
    }

    companion object {
        private val identifier = Regex("[a-z0-9][a-z0-9_-]{0,63}")

        private fun spec(game: MonitoredGameEntity): String = digest(listOf(
            game.id, game.packageName, game.accessLayer, game.rootPath, game.includeGlobs, game.excludeGlobs,
            game.serverBucket, game.remoteTargetPath, game.remoteGameId, game.crossSaveMappingJson,
            game.converterConfigJson, game.syncStatesOptIn,
        ).joinToString("") { "${it.toString().length}:$it" })

        private fun connect(file: File, state: JSONObject, game: MonitoredGameEntity, server: String, token: String): SaveSetBinding {
            val host = server.trimEnd('/')
            check(host.isNotBlank() && digest(host) == state.getString("server") && spec(game) == state.getString("game")) {
                "Servidor, pasta ou perfil alterado. Revise o vínculo."
            }
            val id = state.getLong("id")
            val player = state.getString("player")
            val profile = state.getString("profile")
            val format = state.getString("format")
            require(id > 0 && identifier.matches(player) && identifier.matches(profile))
            require(format in setOf("raw-v1", "retroarch-sram-v1", "jksv-v1"))
            val endpoint = "$host/api/v1/games/$id/save-sets/$player/$profile/$format/"
            return SaveSetBinding(file, state, SaveSetTransport(endpoint, token))
        }

        fun open(file: File, game: MonitoredGameEntity, server: String, token: String) =
            connect(file, JSONObject(file.readText()), game, server, token)

        fun bind(file: File, game: MonitoredGameEntity, server: String, token: String,
                 id: Long, player: String, profile: String, format: String): SaveSetBinding {
            check(!file.exists() && game.enabled && game.accessLayer == "PUBLIC")
            check(game.remoteGameId == null || game.remoteGameId == id)
            val state = JSONObject().put("id", id).put("player", player).put("profile", profile)
                .put("format", format).put("server", digest(server.trimEnd('/'))).put("game", spec(game))
                .put("root", File(game.rootPath).canonicalPath)
            val link = connect(file, state, game, server, token)
            link.inspect(game)
            val head = link.transport.head()
            state.put("set", head.set).put("device", head.device)
            link.persist()
            return link
        }
    }
}
