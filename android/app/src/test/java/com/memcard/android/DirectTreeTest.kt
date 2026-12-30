package com.memcard.android

import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.network.WebDavClient
import com.memcard.android.data.network.WebDavEntry
import com.memcard.android.sync.adapters.BucketAdapter
import com.memcard.android.sync.adapters.DirectTree
import kotlinx.coroutines.test.runTest
import org.junit.Assert.*
import org.junit.Test
import java.nio.file.Files

class DirectTreeTest {
    private val root = "retroarch/saves"
    private val game = MonitoredGameEntity(
        title = "Demo", category = "EMU", accessLayer = "PUBLIC", rootPath = "/test",
        serverBucket = "retroarch", remoteTargetPath = root,
    )
    private fun entry(path: String, folder: Boolean = false) =
        WebDavEntry(path.substringAfterLast('/'), path, folder, 1L, 100L, path)

    @Test fun twoCoresKeepBothSlotsAndIgnoreExcludedFiles() = runTest {
        val files = DirectTree.list(game, root) { parent ->
            if (parent == root) listOf(entry("$root/A", true), entry("$root/B", true))
            else listOf(entry("$parent/slot.srm"), entry("$parent/slot.state1"), entry("$parent/x.log"))
        }
        assertEquals(listOf("A/slot.srm", "B/slot.srm"), files.map { it.name })
        val tag = BucketAdapter.computeDirectoryRemoteTag(files)
        assertEquals(tag, BucketAdapter.computeDirectoryRemoteTag(files.reversed()))
        val tmp = Files.createTempDirectory("cores").toFile()
        try {
            val result = DirectTree.download(files, tag, tmp) { path, dest ->
                dest.writeText(path.removePrefix("$root/").take(1))
                dest.length()
            }
            assertEquals(listOf("A", "B"), result.map { it.second.readText() })
            val changed = runCatching {
                DirectTree.download(files.take(1), tag, tmp) { _, _ -> error("unexpected download") }
            }
            assertTrue(changed.exceptionOrNull() is java.io.IOException)
        } finally {
            tmp.deleteRecursively()
        }
    }

    @Test fun invalidOrRepeatedPathsAreRefused() = runTest {
        for (path in listOf("other/slot", "$root/../slot", "$root/folder/slot", "$root/slot")) {
            val result = runCatching { DirectTree.list(game, root) { listOf(entry(path), entry(path)) } }
            assertTrue(result.exceptionOrNull() is IllegalArgumentException)
        }
    }

    @Test fun davBaseAndLiteralPlusArePreserved() {
        val client = WebDavClient("https://example.invalid/custom/dav/", "u", "p")
        val file = "saves/A+B #1%.srm"
        val href = client.fullUrl(file)
        assertEquals("https://example.invalid/custom/dav/saves/A+B%20%231%25.srm", href)
        assertEquals(file, client.relativeHref(href))
        assertEquals(file, client.relativeHref(href.removePrefix("https://example.invalid")))
        assertTrue(runCatching { client.relativeHref("/other/file") }.isFailure)
        assertTrue(runCatching { client.relativeHref("/custom/dav/%2E%2E/slot") }.isFailure)
    }
}
