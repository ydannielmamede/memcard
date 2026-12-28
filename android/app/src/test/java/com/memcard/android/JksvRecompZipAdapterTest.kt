package com.memcard.android

import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.sync.N64SrmConverter
import com.memcard.android.sync.adapters.BucketAdapter
import com.memcard.android.sync.adapters.JksvRecompZipAdapter
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream

class JksvRecompZipAdapterTest {
    @Test
    fun utcTimestampAndSanitizeHelpersProduceValidJksvNames() {
        val ts = BucketAdapter.utcTimestamp()
        assertTrue(Regex("""\d{8}T\d{6}Z""").matches(ts))
        assertEquals("Majora_s Mask", BucketAdapter.sanitizeName("Majora/s Mask"))
    }

    @Test
    fun jksvZipWithN64SrmConvertsCleanly() {
        val tmp = Files.createTempDirectory("jksv_test").toFile()
        try {
            val rawFla = ByteArray(131072) { (it % 199 + 3).toByte() }
            val (srm, _) = N64SrmConverter.rawToSrm(rawFla, sourceExt = ".fla")
            val zip = File(tmp, "Android - pixel8 - 20261228T180000Z.zip")
            ZipOutputStream(zip.outputStream()).use { zos ->
                zos.putNextEntry(ZipEntry("mm.srm"))
                zos.write(srm)
                zos.closeEntry()
            }
            ZipFile(zip).use { zf ->
                val entry = zf.getEntry("mm.srm")
                val bytes = zf.getInputStream(entry).use { it.readBytes() }
                assertEquals(N64SrmConverter.SRM_TOTAL_SIZE, bytes.size)
                val (roundTripped, region, ext) = N64SrmConverter.srmToRaw(bytes)
                assertEquals("flashram", region)
                assertEquals(".fla", ext)
                assertEquals(rawFla.size, roundTripped.size)
            }
            // Sanity check instantiating adapter & game entity
            val adapter = JksvRecompZipAdapter()
            val game = MonitoredGameEntity(
                title = "Majora's Mask",
                category = "RECOMP",
                accessLayer = "PUBLIC",
                rootPath = "/storage/emulated/0/Zelda64/saves",
                serverBucket = "jksv",
                remoteTargetPath = "jksv/Majora's Mask",
            )
            assertEquals("jksv", game.serverBucket)
            assertTrue(adapter is BucketAdapter)
        } finally {
            tmp.deleteRecursively()
        }
    }
}
