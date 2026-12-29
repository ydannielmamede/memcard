package com.memcard.android

import com.memcard.android.data.media.MediaCacheManager
import com.memcard.android.data.media.MediaKind
import com.memcard.android.data.network.MemCardApiClient
import com.memcard.android.data.network.RemoteGameIndexItem
import com.memcard.android.domain.usecase.RemoteGameMatcher
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.security.MessageDigest

class CloudTimelineAndMediaCacheTest {
    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun matchesRemoteGameByPathThenExactThenSlug() {
        val index = listOf(
            RemoteGameIndexItem(
                id = 10,
                name = "Hollow Knight (PC)",
                platform = "PC",
                versionCount = 3,
                openConflicts = 0,
                hasCover = true,
                hasBanner = false,
                lastModified = null,
                latestRelativePath = "pc/Hollow Knight/save.zip",
            ),
            RemoteGameIndexItem(
                id = 20,
                name = "Stardew Valley",
                platform = "Android",
                versionCount = 5,
                openConflicts = 0,
                hasCover = true,
                hasBanner = true,
                lastModified = null,
                latestRelativePath = "android/Stardew Valley/Android - phone.zip",
            ),
        )

        assertEquals(
            10L,
            RemoteGameMatcher.findMatch("Outro Nome", "pc/Hollow Knight", index)?.id,
        )
        assertEquals(
            20L,
            RemoteGameMatcher.findMatch("stardew valley", "android/other", index)?.id,
        )
        assertEquals(
            20L,
            RemoteGameMatcher.findMatch("Stardew_Valley!", "android/other", index)?.id,
        )
        assertNull(RemoteGameMatcher.findMatch("Unlisted Game", "android/unlisted", index))
    }

    @Test
    fun timelineApiEndpointsAndSha256DownloadValidation() = runTest {
        val server = MockWebServer()
        server.start()
        try {
            val baseUrl = server.url("/").toString().trimEnd('/')
            val client = MemCardApiClient()

            // fetchGamesIndex
            server.enqueue(
                MockResponse().setBody(
                    """{"ok":true,"total":1,"games":[{"id":42,"name":"Celeste","platform":"Android","version_count":2,"open_conflicts":0,"has_cover":true,"has_banner":false,"last_modified":"2026-12-28T10:00:00Z","latest_relative_path":"android/Celeste/save.zip"}]}""",
                ),
            )
            val idx = client.fetchGamesIndex(baseUrl, "tok")
            assertEquals(1, idx.size)
            assertTrue(idx[0].hasCover)
            assertFalse(idx[0].hasBanner)

            // fetchGameDetail
            server.enqueue(
                MockResponse().setBody(
                    """{"ok":true,"game":{"id":42,"name":"Celeste","platform":"Android","core":"Android","has_cover":true,"has_banner":false},"versions":[{"id":99,"filename":"save.zip","relative_path":"android/Celeste/save.zip","kind":"android","size":123,"sha256":"abcdef123456","device":"Pixel","pinned":true,"note":"Boss","integrity_status":"ok","integrity_detail":"","modified_at":"2026-12-28T10:00:00Z","pruned":false}]}""",
                ),
            )
            val detail = client.fetchGameDetail(baseUrl, "tok", 42)
            assertNotNull(detail)
            assertEquals(1, detail!!.versions.size)
            assertTrue(detail.versions[0].pinned)

            // pinVersion
            server.enqueue(MockResponse().setBody("""{"ok":true,"version_id":99,"pinned":true,"note":"Final"}"""))
            val pin = client.pinVersion(baseUrl, "tok", 99, true, "Final")
            assertTrue(pin.ok)
            assertEquals("Final", pin.note)

            // restoreVersion
            server.enqueue(
                MockResponse().setBody("""{"ok":true,"version_id":99,"restored_path":"android/Celeste/save.zip","short_hash":"abcdef12"}"""),
            )
            val restore = client.restoreVersion(baseUrl, "tok", 99)
            assertTrue(restore.ok)
            assertEquals("abcdef12", restore.shortHash)

            // downloadVersion valid SHA-256
            val bytes = "save-payload-ok".toByteArray()
            val sha = sha256Hex(bytes)
            server.enqueue(
                MockResponse()
                    .setHeader("X-MemCard-SHA256", sha)
                    .setBody(okio.Buffer().write(bytes)),
            )
            val outOk = File(tempFolder.root, "ok.zip")
            val dlOk = client.downloadVersion(baseUrl, "tok", 99, outOk)
            assertTrue(dlOk.ok)
            assertTrue(outOk.isFile)

            // downloadVersion bad SHA-256 deletes file
            server.enqueue(
                MockResponse()
                    .setHeader("X-MemCard-SHA256", "f".repeat(64))
                    .setBody(okio.Buffer().write(bytes)),
            )
            val outBad = File(tempFolder.root, "bad.zip")
            val dlBad = client.downloadVersion(baseUrl, "tok", 99, outBad)
            assertFalse(dlBad.ok)
            assertFalse(outBad.exists())

            // fetchMobileRelease prefers api_download_url
            server.enqueue(
                MockResponse().setBody(
                    """{"ok":true,"mobile_apk":{"available":true,"version":"1.1.0","filename":"memcard-android-1.1.0.apk","size_bytes":100,"size_label":"1 KB","sha256":"$sha","download_url":"/connect/download-app/mobile-apk/","api_download_url":"/api/v1/releases/mobile-apk/download/","source":"local"}}""",
                ),
            )
            val rel = client.fetchMobileRelease(baseUrl, "tok", forceRefresh = true)
            assertNotNull(rel)
            assertEquals("/api/v1/releases/mobile-apk/download/", rel!!.downloadUrl)
        } finally {
            server.shutdown()
        }
    }

    @Test
    fun mediaCacheCachesDiskHitsNegative404AndClears() = runTest {
        val server = MockWebServer()
        server.start()
        try {
            val baseUrl = server.url("/").toString().trimEnd('/')
            val cacheDir = tempFolder.newFolder("media_cache")
            val mgr = MediaCacheManager(cacheDir, MemCardApiClient(), secretStore = null)

            server.enqueue(MockResponse().setResponseCode(200).setBody("PNG_BYTES"))
            val f1 = mgr.fetchMediaFile(MediaKind.COVER, 7L, baseUrl, "tok-media")
            val f2 = mgr.fetchMediaFile(MediaKind.COVER, 7L, baseUrl, "tok-media")
            assertNotNull(f1)
            assertEquals(f1!!.absolutePath, f2!!.absolutePath)
            assertEquals(1, server.requestCount)
            assertEquals("Bearer tok-media", server.takeRequest().getHeader("Authorization"))

            // Negative cache on 404
            server.enqueue(MockResponse().setResponseCode(404))
            assertNull(mgr.fetchMediaFile(MediaKind.BANNER, 8L, baseUrl, "tok-media"))
            assertNull(mgr.fetchMediaFile(MediaKind.BANNER, 8L, baseUrl, "tok-media"))
            assertEquals(2, server.requestCount)

            val reclaimed = mgr.clearCache()
            assertTrue(reclaimed > 0L)
            assertEquals(0, cacheDir.listFiles()?.size ?: 0)
        } finally {
            server.shutdown()
        }
    }

    private fun sha256Hex(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
}
