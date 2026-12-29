package com.memcard.android.data.media

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.LruCache
import com.memcard.android.data.network.MemCardApiClient
import com.memcard.android.data.security.SecretStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.util.concurrent.ConcurrentHashMap

enum class MediaKind(val endpointSegment: String, val filePrefix: String) {
    COVER("cover", "cover"),
    BANNER("banner", "banner"),
}

/**
 * Cache local de capas e banners (disco em cacheDir/media_cache + LruCache em memória).
 * Inclui cache negativo de 10 minutos para respostas 404.
 */
class MediaCacheManager(
    private val cacheRoot: File,
    private val apiClient: MemCardApiClient,
    private val secretStore: SecretStore?,
    private val negativeCacheTtlMs: Long = 10 * 60 * 1000L,
) {
    private val memoryCache: LruCache<String, Bitmap> by lazy {
        val maxKb = 12 * 1024
        object : LruCache<String, Bitmap>(maxKb) {
            override fun sizeOf(key: String, value: Bitmap): Int =
                (value.byteCount / 1024).coerceAtLeast(1)
        }
    }

    private val missingUntilMs = ConcurrentHashMap<String, Long>()

    private fun cacheKey(kind: MediaKind, remoteGameId: Long): String =
        "${kind.filePrefix}_$remoteGameId"

    private fun fileFor(kind: MediaKind, remoteGameId: Long): File =
        File(cacheRoot, "${cacheKey(kind, remoteGameId)}.img")

    /**
     * Busca a mídia em disco ou faz download autenticado do servidor.
     * Puro IO (100% testável em JVM com MockWebServer).
     */
    suspend fun fetchMediaFile(
        kind: MediaKind,
        remoteGameId: Long,
        serverUrl: String,
        apiToken: String,
    ): File? = withContext(Dispatchers.IO) {
        val key = cacheKey(kind, remoteGameId)
        val diskFile = fileFor(kind, remoteGameId)
        if (diskFile.isFile && diskFile.length() > 0L) {
            return@withContext diskFile
        }
        val missingExpiry = missingUntilMs[key]
        if (missingExpiry != null && System.currentTimeMillis() < missingExpiry) {
            return@withContext null
        }

        val url = "${serverUrl.trimEnd('/')}/api/v1/games/$remoteGameId/${kind.endpointSegment}/"
        val (code, bytes) = runCatching { apiClient.executeGetBytes(url, apiToken) }
            .getOrElse { return@withContext null }

        if (code == 404) {
            missingUntilMs[key] = System.currentTimeMillis() + negativeCacheTtlMs
            return@withContext null
        }
        if (bytes == null || bytes.isEmpty()) return@withContext null

        cacheRoot.mkdirs()
        val tmp = File(cacheRoot, "$key.tmp")
        return@withContext runCatching {
            tmp.writeBytes(bytes)
            if (diskFile.exists()) diskFile.delete()
            if (!tmp.renameTo(diskFile)) {
                diskFile.writeBytes(bytes)
                tmp.delete()
            }
            missingUntilMs.remove(key)
            diskFile
        }.getOrElse {
            runCatching { tmp.delete() }
            null
        }
    }

    suspend fun loadBitmap(
        kind: MediaKind,
        remoteGameId: Long,
        maxDimensionPx: Int = 512,
    ): Bitmap? = withContext(Dispatchers.IO) {
        val key = "${cacheKey(kind, remoteGameId)}_$maxDimensionPx"
        memoryCache.get(key)?.let { return@withContext it }

        val diskFile = fileFor(kind, remoteGameId)
        val resolvedFile = if (diskFile.isFile && diskFile.length() > 0L) {
            diskFile
        } else {
            val srv = secretStore?.getServerUrl() ?: return@withContext null
            val tok = secretStore.getApiToken() ?: return@withContext null
            fetchMediaFile(kind, remoteGameId, srv, tok) ?: return@withContext null
        }

        val bmp = decodeSampledBitmap(resolvedFile, maxDimensionPx) ?: return@withContext null
        memoryCache.put(key, bmp)
        bmp
    }

    fun clearCache(): Long {
        var reclaimed = 0L
        if (cacheRoot.isDirectory) {
            cacheRoot.listFiles()?.forEach { file ->
                reclaimed += file.length()
                runCatching { file.delete() }
            }
        }
        missingUntilMs.clear()
        runCatching { memoryCache.evictAll() }
        return reclaimed
    }

    private fun decodeSampledBitmap(file: File, maxDimensionPx: Int): Bitmap? {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(file.absolutePath, bounds)
        val width = bounds.outWidth
        val height = bounds.outHeight
        if (width <= 0 || height <= 0) return null
        var sampleSize = 1
        while (width / sampleSize > maxDimensionPx || height / sampleSize > maxDimensionPx) {
            sampleSize *= 2
        }
        val opts = BitmapFactory.Options().apply { inSampleSize = sampleSize }
        return BitmapFactory.decodeFile(file.absolutePath, opts)
    }
}
