package com.memcard.android

import com.memcard.android.data.network.MemCardApiClient
import com.memcard.android.data.network.MobileReleaseInfo
import com.memcard.android.data.update.AppUpdater
import com.memcard.android.data.update.SemVerComparator
import com.memcard.android.data.update.UpdateDownloadResult
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.security.MessageDigest

class AppUpdaterAndSemVerTest {
    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun comparesSemVerStringsProperly() {
        assertTrue(SemVerComparator.isNewer("1.1.0", "1.0.0"))
        assertTrue(SemVerComparator.isNewer("1.0.10", "1.0.2"))
        assertTrue(SemVerComparator.isNewer("v1.2.0", "1.1.9"))
        assertFalse(SemVerComparator.isNewer("1.0.0", "1.0.0"))
        assertFalse(SemVerComparator.isNewer("1.0.0", "1.1.0"))
        assertFalse(SemVerComparator.isNewer("", "1.0.0"))
    }

    @Test
    fun downloadsAndVerifiesMatchingSha256() = runTest {
        val server = MockWebServer()
        server.start()
        try {
            val payload = "fake-apk-release-1.1.0".toByteArray()
            val expectedSha = sha256Hex(payload)
            server.enqueue(
                MockResponse()
                    .setResponseCode(200)
                    .setBody(okio.Buffer().write(payload)),
            )

            val updatesDir = tempFolder.newFolder("updates_ok")
            val updater = AppUpdater(
                apiClient = MemCardApiClient(),
                secretStore = null,
                updatesDir = updatesDir,
                serverUrlOverride = server.url("/").toString().trimEnd('/'),
                apiTokenOverride = "tok-secret-123",
            )
            val release = MobileReleaseInfo(
                available = true,
                version = "1.1.0",
                filename = "memcard-android-1.1.0.apk",
                sizeBytes = payload.size.toLong(),
                sizeLabel = "1 KB",
                sha256 = expectedSha,
                downloadUrl = "/api/v1/releases/mobile-apk/download/",
                source = "local",
            )

            val result = updater.downloadAndVerify(release)
            assertTrue(result is UpdateDownloadResult.Verified)
            val verified = result as UpdateDownloadResult.Verified
            assertEquals(expectedSha, verified.sha256)
            assertTrue(verified.apkFile.isFile)
            assertEquals(0, updatesDir.listFiles()?.count { it.name.endsWith(".part") } ?: 0)

            val recorded = server.takeRequest()
            assertEquals("Bearer tok-secret-123", recorded.getHeader("Authorization"))
        } finally {
            server.shutdown()
        }
    }

    @Test
    fun rejectsMismatchedSha256AndDoesNotLeakAuthToExternalHost() = runTest {
        val apiServer = MockWebServer()
        val externalServer = MockWebServer()
        apiServer.start()
        externalServer.start()
        try {
            val payload = "corrupted-apk-bytes".toByteArray()
            val wrongSha = "0".repeat(64)
            externalServer.enqueue(
                MockResponse()
                    .setResponseCode(200)
                    .setBody(okio.Buffer().write(payload)),
            )

            val updatesDir = tempFolder.newFolder("updates_bad")
            val updater = AppUpdater(
                apiClient = MemCardApiClient(),
                secretStore = null,
                updatesDir = updatesDir,
                serverUrlOverride = apiServer.url("/").toString().trimEnd('/'),
                apiTokenOverride = "tok-secret-123",
            )
            val release = MobileReleaseInfo(
                available = true,
                version = "1.2.0",
                filename = "memcard-android-1.2.0.apk",
                sizeBytes = payload.size.toLong(),
                sizeLabel = "1 KB",
                sha256 = wrongSha,
                downloadUrl = externalServer.url("/releases/memcard.apk").toString(),
                source = "github",
            )

            val result = updater.downloadAndVerify(release)
            assertTrue(result is UpdateDownloadResult.Failed)
            assertEquals(0, updatesDir.listFiles()?.size ?: 0)

            val recorded = externalServer.takeRequest()
            assertNull(recorded.getHeader("Authorization"))
        } finally {
            apiServer.shutdown()
            externalServer.shutdown()
        }
    }

    private fun sha256Hex(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
}
