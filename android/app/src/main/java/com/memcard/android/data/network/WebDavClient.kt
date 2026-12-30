package com.memcard.android.data.network

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.Credentials
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.asRequestBody
import okio.BufferedSink
import org.xmlpull.v1.XmlPullParser
import org.xmlpull.v1.XmlPullParserFactory
import java.io.File
import java.io.InputStream
import java.io.StringReader
import java.net.URI
import okhttp3.HttpUrl.Companion.toHttpUrl
import java.text.SimpleDateFormat
import java.util.Locale
import java.util.TimeZone
import java.util.concurrent.TimeUnit

data class WebDavEntry(
    val name: String,
    val relativePath: String,
    val isDirectory: Boolean,
    val sizeBytes: Long,
    val modifiedAtMs: Long,
    val etag: String?,
)

class WebDavClient(
    private val baseUrl: String,
    private val username: String,
    private val password: String,
    private val http: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .writeTimeout(60, TimeUnit.SECONDS)
        .build(),
) {
    private val authHeader = Credentials.basic(username, password)
    private val rootUrl = baseUrl.trimEnd('/')

    internal fun fullUrl(remotePath: String): String {
        val clean = remotePath.trimStart('/')
        require(clean.split('/').none { it == "." || it == ".." || '\\' in it })
        return "$rootUrl/".toHttpUrl().newBuilder().addPathSegments(clean).build().toString()
    }

    internal fun relativeHref(href: String): String {
        val base = URI(rootUrl).path.trim('/')
        val raw = URI(href).rawPath
        require(!raw.contains("%2f", true) && !raw.contains("%5c", true))
        val path = URI(href).path.trim('/')
        val rel = if (base.isEmpty()) path else {
            require(path == base || path.startsWith("$base/")) { "Resposta fora da raiz WebDAV." }
            path.removePrefix(base).trimStart('/')
        }
        require(rel.split('/').none { it == "." || it == ".." || '\\' in it })
        return rel
    }

    suspend fun ensureCollection(remotePath: String): Boolean = withContext(Dispatchers.IO) {
        val parts = remotePath.trim('/').split('/').filter { it.isNotEmpty() }
        var cur = ""
        for (part in parts) {
            cur = if (cur.isEmpty()) part else "$cur/$part"
            val req = Request.Builder()
                .url(fullUrl("$cur/"))
                .header("Authorization", authHeader)
                .method("MKCOL", null)
                .build()
            val ok = runCatching {
                http.newCall(req).execute().use { it.code in listOf(200, 201, 204, 301, 405) }
            }.getOrDefault(false)
            if (!ok) return@withContext false
        }
        true
    }

    suspend fun list(remotePath: String): List<WebDavEntry> = withContext(Dispatchers.IO) {
        val propBody = """<?xml version="1.0" encoding="utf-8" ?>
            <D:propfind xmlns:D="DAV:">
              <D:prop>
                <D:resourcetype/>
                <D:getcontentlength/>
                <D:getlastmodified/>
                <D:getetag/>
              </D:prop>
            </D:propfind>""".trimIndent()
        val body = object : RequestBody() {
            override fun contentType() = "application/xml; charset=utf-8".toMediaTypeOrNull()
            override fun writeTo(sink: BufferedSink) {
                sink.writeUtf8(propBody)
            }
        }
        val req = Request.Builder()
            .url(fullUrl(remotePath.trimEnd('/') + "/"))
            .header("Authorization", authHeader)
            .header("Depth", "1")
            .method("PROPFIND", body)
            .build()
        http.newCall(req).execute().use { resp ->
            if (resp.code == 404) return@withContext emptyList()
            if (!resp.isSuccessful && resp.code != 207) {
                throw IllegalStateException("PROPFIND falhou: HTTP ${resp.code}")
            }
            val xml = resp.body?.string().orEmpty()
            parsePropfind(xml, remotePath.trim('/'))
        }
    }

    suspend fun downloadToFile(remotePath: String, dest: File): Long = withContext(Dispatchers.IO) {
        val req = Request.Builder()
            .url(fullUrl(remotePath))
            .header("Authorization", authHeader)
            .get()
            .build()
        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) throw IllegalStateException("Download WebDAV falhou: HTTP ${resp.code}")
            dest.parentFile?.mkdirs()
            val tmp = File(dest.parentFile, "${dest.name}.part")
            var total = 0L
            resp.body?.byteStream()?.use { input ->
                tmp.outputStream().use { output ->
                    val buf = ByteArray(64 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n <= 0) break
                        output.write(buf, 0, n)
                        total += n
                    }
                    output.fd.sync()
                }
            } ?: throw IllegalStateException("Resposta WebDAV vazia.")
            if (!tmp.renameTo(dest)) {
                tmp.copyTo(dest, overwrite = true)
                tmp.delete()
            }
            total
        }
    }

    suspend fun downloadStream(remotePath: String, consumer: (InputStream) -> Unit) =
        withContext(Dispatchers.IO) {
            val req = Request.Builder()
                .url(fullUrl(remotePath))
                .header("Authorization", authHeader)
                .get()
                .build()
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) throw IllegalStateException("Download WebDAV falhou: HTTP ${resp.code}")
                resp.body?.byteStream()?.use(consumer)
                    ?: throw IllegalStateException("Resposta WebDAV vazia.")
            }
        }

    suspend fun uploadFileAtomic(
        localFile: File,
        remotePath: String,
        contentType: String = "application/octet-stream",
    ): String? =
        withContext(Dispatchers.IO) {
            val parent = remotePath.trim('/').substringBeforeLast('/', "")
            if (parent.isNotEmpty()) ensureCollection(parent)

            val req = Request.Builder()
                .url(fullUrl(remotePath))
                .header("Authorization", authHeader)
                .put(localFile.asRequestBody(contentType.toMediaTypeOrNull()))
                .build()
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) {
                    throw IllegalStateException("Upload WebDAV falhou: HTTP ${resp.code}")
                }
                resp.header("ETag")?.trim('"')?.takeIf { it.isNotBlank() }
            }
        }

    private fun parsePropfind(xml: String, baseDir: String): List<WebDavEntry> {
        val entries = mutableListOf<WebDavEntry>()
        val factory = XmlPullParserFactory.newInstance().apply { isNamespaceAware = true }
        val parser = factory.newPullParser()
        parser.setInput(StringReader(xml))

        var inResponse = false
        var href = ""
        var isDir = false
        var size = 0L
        var modified = 0L
        var etag: String? = null
        var currentTag = ""

        var event = parser.eventType
        while (event != XmlPullParser.END_DOCUMENT) {
            when (event) {
                XmlPullParser.START_TAG -> {
                    currentTag = parser.name.lowercase(Locale.ROOT)
                    if (currentTag == "response") {
                        inResponse = true
                        href = ""
                        isDir = false
                        size = 0L
                        modified = 0L
                        etag = null
                    } else if (inResponse && currentTag == "collection") {
                        isDir = true
                    }
                }
                XmlPullParser.TEXT -> if (inResponse) {
                    val txt = parser.text.trim()
                    if (txt.isNotEmpty()) {
                        when (currentTag) {
                            "href" -> href = txt
                            "getcontentlength" -> size = txt.toLongOrNull() ?: 0L
                            "getlastmodified" -> modified = parseHttpDate(txt)
                            "getetag" -> etag = txt.trim('"')
                        }
                    }
                }
                XmlPullParser.END_TAG -> {
                    if (parser.name.equals("response", ignoreCase = true) && inResponse) {
                        inResponse = false
                        val rel = relativeHref(href)
                        val name = rel.substringAfterLast('/')
                        if (name.isNotEmpty() && rel != baseDir) {
                            entries.add(
                                WebDavEntry(
                                    name = name,
                                    relativePath = rel,
                                    isDirectory = isDir,
                                    sizeBytes = size,
                                    modifiedAtMs = modified,
                                    etag = etag,
                                ),
                            )
                        }
                    }
                    currentTag = ""
                }
            }
            event = parser.next()
        }
        return entries
    }

    private fun parseHttpDate(value: String): Long {
        val formats = listOf(
            "EEE, dd MMM yyyy HH:mm:ss zzz",
            "EEEE, dd-MMM-yy HH:mm:ss zzz",
            "EEE MMM d HH:mm:ss yyyy",
        )
        for (pattern in formats) {
            runCatching {
                val fmt = SimpleDateFormat(pattern, Locale.US).apply {
                    timeZone = TimeZone.getTimeZone("GMT")
                }
                return fmt.parse(value)?.time ?: 0L
            }
        }
        return 0L
    }
}
