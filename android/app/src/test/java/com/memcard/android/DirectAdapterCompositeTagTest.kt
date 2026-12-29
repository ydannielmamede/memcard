package com.memcard.android

import com.memcard.android.data.network.WebDavEntry
import com.memcard.android.sync.adapters.BucketAdapter
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DirectAdapterCompositeTagTest {
    @Test
    fun compositeTagIsOrderIndependentAndSensitiveToAnyFileChange() {
        val a = WebDavEntry("gameA.srm", "retroarch/saves/gameA.srm", false, 8192L, 1000L, "etag-a1")
        val b = WebDavEntry("gameB.srm", "retroarch/saves/gameB.srm", false, 16384L, 2000L, "etag-b1")
        val dir = WebDavEntry("subdir", "retroarch/saves/subdir", true, 0L, 3000L, null)

        val tag1 = BucketAdapter.computeDirectoryRemoteTag(listOf(a, b, dir))
        val tag2 = BucketAdapter.computeDirectoryRemoteTag(listOf(b, dir, a))
        assertEquals(tag1, tag2)
        assertTrue(tag1.startsWith("dir-"))

        // Changing etag of a secondary file updates tag
        val bUpdated = b.copy(etag = "etag-b2")
        assertNotEquals(tag1, BucketAdapter.computeDirectoryRemoteTag(listOf(a, bUpdated)))

        // Changing size updates tag
        val aResized = a.copy(sizeBytes = 12288L)
        assertNotEquals(tag1, BucketAdapter.computeDirectoryRemoteTag(listOf(aResized, b)))

        // Adding/renaming a file updates tag
        val c = WebDavEntry("gameC.srm", "retroarch/saves/gameC.srm", false, 4096L, 2500L, "etag-c1")
        assertNotEquals(tag1, BucketAdapter.computeDirectoryRemoteTag(listOf(a, b, c)))
    }
}
