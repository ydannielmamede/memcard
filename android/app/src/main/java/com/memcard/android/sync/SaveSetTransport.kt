package com.memcard.android.sync

import kotlinx.serialization.json.JsonPrimitive
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okio.BufferedSink
import okio.source
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.text.Normalizer
import java.util.UUID
import java.util.concurrent.TimeUnit

internal const val SET_LIMIT = 64L * 1024 * 1024
private val digestPattern = Regex("[a-f0-9]{64}")
private val reservedName = Regex("(?i)con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³]")
private fun quote(value: String) = JsonPrimitive(value).toString()
internal fun digest(value: String): String = MessageDigest.getInstance("SHA-256")
    .digest(value.toByteArray()).joinToString("") { "%02x".format(it) }

internal data class SetEntry(val path: String, val size: Long, val sha: String) {
    init {
        require(size in 0..SET_LIMIT && digestPattern.matches(sha))
        require(path.length in 1..1024 && Normalizer.isNormalized(path, Normalizer.Form.NFC))
        val parts = path.split('/')
        require(parts.size <= 7)
        for (part in parts) {
            require(part.isNotEmpty() && part.toByteArray().size <= 255 && !part.endsWith('.') && !part.endsWith(' '))
            require(!reservedName.matches(part.substringBefore('.').trim()))
            require(!part.startsWith(".memcard-") && !part.endsWith(".part"))
            require(part.none { it in "\\:*?\"<>|" || it.isISOControl() || it.isSurrogate() || it.category == CharCategory.FORMAT })
        }
    }

    // Same canonical key order and UTF-8 representation as the Django contract.
    fun canonical() = """{"path":${quote(path)},"root":"main","sha256":"$sha","size":$size}"""
}

internal class SetTree(entries: List<SetEntry>) {
    val files = entries.sortedBy { it.path }
    val bytes = files.sumOf { it.size }
    val paths = files.map { it.path }.toSet()
    private val encoded = files.joinToString(",", "[", "]") { it.canonical() }
    val content = if (files.isEmpty()) null else digest("""{"files":$encoded,"roots":["main"]}""")

    init {
        require(files.size <= 512 && bytes <= SET_LIMIT && encoded.toByteArray().size <= 256 * 1024 - 256)
        val names = mutableSetOf<String>()
        val folders = mutableMapOf<String, String>()
        for (file in files) {
            val key = file.path.lowercase()
            require(names.add(key) && key !in folders)
            var parent = file.path.substringBeforeLast('/', "")
            while (parent.isNotEmpty()) {
                val normalized = parent.lowercase()
                require(normalized !in names && folders.getOrPut(normalized) { parent } == parent)
                parent = parent.substringBeforeLast('/', "")
            }
        }
    }

    fun manifest(operation: String, base: String?) =
        """{"schema":1,"operation":${quote(operation)},"base":${base?.let(::quote)},"roots":["main"],"files":$encoded,"deleted":[]}"""

    companion object {
        fun local(files: List<Pair<String, File>>) = SetTree(files.map { (path, file) ->
            SetEntry(path, file.length(), SyncEngine.computeFileSha256(file))
        })

        fun parse(manifest: JSONObject): SetTree {
            val roots = manifest.getJSONArray("roots")
            require(manifest.getInt("schema") == 1 && roots.length() == 1 && roots.getString(0) == "main")
            require(manifest.getJSONArray("deleted").length() == 0)
            val files = manifest.getJSONArray("files")
            require(files.length() in 1..512)
            return SetTree(List(files.length()) { i ->
                val entry = files.getJSONObject(i)
                require(entry.getString("root") == "main")
                SetEntry(entry.getString("path"), entry.getLong("size"), entry.getString("sha256"))
            })
        }
    }
}

internal data class SetHead(
    val set: String, val device: Long, val revision: String?, val tree: SetTree?,
    val confirmed: Boolean, val origin: String, val created: String?,
    val recoveredRevision: String? = null,
    val localOperation: String? = null,
)

internal class SaveSetTransport(private val endpoint: String, private val token: String) {
    init {
        val url = endpoint.toHttpUrl()
        require(token.isNotBlank() && (url.isHttps || url.host in setOf("127.0.0.1", "::1")))
        require(url.username.isEmpty() && url.password.isEmpty() && url.query == null && url.fragment == null)
    }

    private fun request(suffix: String = "", body: RequestBody? = null): okhttp3.Response {
        val builder = Request.Builder().url(endpoint + suffix).header("Authorization", "Bearer $token")
        if (body != null) builder.post(body)
        val response = http.newCall(builder.build()).execute()
        if (response.isSuccessful) return response
        response.close()
        when (response.code) {
            408, 429, 502, 503, 504 -> throw IOException("Servidor temporariamente indisponível.")
            409 -> error("As versões mudaram. Compare novamente.")
            else -> error("O painel recusou a operação (HTTP ${response.code}).")
        }
    }

    private fun json(suffix: String = "", body: RequestBody? = null): JSONObject =
        request(suffix, body).use { response ->
            val source = requireNotNull(response.body).source()
            require(!source.request(1024 * 1024 + 1L))
            JSONObject(source.readUtf8())
        }

    private fun receipt(data: JSONObject, set: String, operation: String, content: String?): String {
        val id = data.getString("revision")
        require(UUID.fromString(id).toString() == id && data.getString("head_at_decision") == id)
        require(data.getBoolean("accepted") && data.getString("set") == set)
        require(data.getString("operation") == operation && data.getString("content_id") == content)
        return id
    }

    fun head(operation: String? = null, content: String? = null): SetHead {
        val suffix = if (operation != null) "?operation=" + UUID.fromString(operation) else ""
        val data = json(suffix)
        require(data.getInt("schema") == 1 && data.getBoolean("uploads_enabled"))
        val set = data.getString("set")
        val device = data.getLong("device")
        require(digestPattern.matches(set) && device > 0 && data.has("head"))
        if (data.isNull("head")) return SetHead(set, device, null, null, false, "", null)
        val recovered = data.optJSONObject("operation_receipt")?.takeIf { it.getBoolean("accepted") }?.let {
            require(it.getLong("device") == device && content != null && digestPattern.matches(content))
            receipt(it, set, requireNotNull(operation), content)
        }
        val head = data.getJSONObject("head")
        val manifest = head.getJSONObject("manifest")
        val tree = SetTree.parse(manifest)
        val publication = head.getJSONObject("receipt")
        val id = receipt(publication, set, manifest.getString("operation"), tree.content)
        val localOperation = publication.getString("operation").takeIf { publication.optLong("device") == device }
        return SetHead(set, device, id, tree, head.getBoolean("confirmed_here"),
            head.optString("device_name", "Nuvem"), head.optString("created_at", ""), recovered, localOperation)
    }

    fun publish(head: SetHead, local: SetTree, files: Map<String, File>, operation: String): String {
        require(local.content != null && local.paths == files.keys)
        require(head.tree?.paths?.all(local.paths::contains) != false)
        val payload = object : RequestBody() {
            override fun contentType() = "application/octet-stream".toMediaType()
            override fun contentLength() = local.bytes
            override fun writeTo(sink: BufferedSink) {
                for (entry in local.files) files.getValue(entry.path).source().use { sink.writeAll(it) }
            }
        }
        val body = MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("manifest", local.manifest(operation, head.revision))
            .addFormDataPart("payload", "set.bin", payload).build()
        val result = json(body = body).getJSONObject("receipt")
        require(result.getLong("device") == head.device)
        return receipt(result, head.set, operation, local.content)
    }

    fun download(head: SetHead, directory: File): List<Pair<String, File>> {
        val tree = requireNotNull(head.tree)
        require(directory.mkdirs() || directory.isDirectory)
        require(directory.usableSpace > tree.bytes + 65536)
        return request("revisions/${head.revision}/payload/").use { response ->
            val stream = requireNotNull(response.body).byteStream()
            val buffer = ByteArray(64 * 1024)
            val pairs = tree.files.map { entry ->
                val file = ZipSafety.resolveSafeChild(directory, entry.path)
                file.parentFile?.mkdirs()
                require(file.createNewFile())
                file.outputStream().use { out ->
                    var left = entry.size
                    while (left > 0) {
                        val count = stream.read(buffer, 0, minOf(left, buffer.size.toLong()).toInt())
                        if (count <= 0) throw IOException("Download incompleto.")
                        out.write(buffer, 0, count)
                        left -= count
                    }
                }
                require(SyncEngine.computeFileSha256(file) == entry.sha) { "Conteúdo remoto divergente." }
                entry.path to file
            }
            require(stream.read() == -1)
            pairs
        }
    }

    fun confirm(head: SetHead) {
        val id = requireNotNull(head.revision)
        val body = JSONObject().put("content_id", requireNotNull(head.tree).content).toString()
            .toRequestBody("application/json".toMediaType())
        val ack = json("revisions/$id/confirm/", body)
        require(ack.getBoolean("ok") && ack.getString("revision") == id && ack.getLong("device") == head.device)
    }

    companion object {
        private val http = OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
            .callTimeout(90, TimeUnit.SECONDS).build()
    }
}
