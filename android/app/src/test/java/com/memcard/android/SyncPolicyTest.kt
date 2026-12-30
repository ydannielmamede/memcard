package com.memcard.android

import com.memcard.android.sync.SafetyRingBuffer
import com.memcard.android.sync.SyncPolicy
import org.junit.Assert.*
import org.junit.Test
import java.io.IOException
import java.net.SocketTimeoutException
import java.nio.file.Files

class SyncPolicyTest {
    @Test fun automationCannotOverrideModeOrForceDirection() {
        assertFalse(SyncPolicy.allowed(false, "AUTO", true))
        assertFalse(SyncPolicy.allowed(true, "MANUAL", false))
        assertTrue(SyncPolicy.allowed(true, "MANUAL", true))
        assertTrue(SyncPolicy.allowed(true, "AUTO", false))
        assertNull(SyncPolicy.direction("push", false))
        assertNull(SyncPolicy.direction("pull", false))
        assertEquals("pull", SyncPolicy.direction("pull", true))
    }

    @Test fun networkRetryRequiresAutoMode() {
        assertTrue(SyncPolicy.retry("AUTO", SocketTimeoutException()))
        assertFalse(SyncPolicy.retry("MANUAL", IOException()))
        assertFalse(SyncPolicy.retry("AUTO", IllegalStateException()))
    }

    @Test fun changedBackupIsRefusedBeforeExtraction() {
        val tmp = Files.createTempDirectory("ring").toFile()
        try {
            val ring = SafetyRingBuffer(tmp)
            val slot = tmp.resolve("slot").apply { writeText("v1") }
            val snapshot = ring.createSnapshot(1L, listOf("slot" to slot))
            snapshot.file.appendText("changed")
            val dest = tmp.resolve("restore")
            val failure = runCatching { ring.restoreSnapshot(snapshot.file, dest, snapshot.sha256) }
            assertTrue(failure.exceptionOrNull() is IllegalStateException)
            assertFalse(dest.exists())
        } finally {
            tmp.deleteRecursively()
        }
    }
}
