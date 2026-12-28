package com.memcard.android

import com.memcard.android.sync.SafetyRingBuffer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

class SafetyRingBufferTest {
    @Test
    fun rotatesToFiveLatestBackupsAndRestoresOffline() {
        val tmp = Files.createTempDirectory("ring_test").toFile()
        try {
            val buffer = SafetyRingBuffer(File(tmp, "backups"), maxSlots = 5)
            val saveFile = File(tmp, "slot1.sav")
            for (i in 1..7) {
                saveFile.writeText("save-version-$i")
                buffer.createSnapshot(gameId = 1L, files = listOf("slot1.sav" to saveFile), timestampMs = 1000L + i)
            }
            val remaining = buffer.listSnapshots(1L)
            assertEquals(5, remaining.size)
            assertTrue(remaining.first().name.contains("1007"))

            val restoreDir = File(tmp, "restore")
            val restored = buffer.restoreSnapshot(remaining.first(), restoreDir)
            assertEquals(listOf("slot1.sav"), restored)
            assertEquals("save-version-7", File(restoreDir, "slot1.sav").readText())
        } finally {
            tmp.deleteRecursively()
        }
    }
}
