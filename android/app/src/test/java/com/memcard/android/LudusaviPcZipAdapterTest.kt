package com.memcard.android

import com.memcard.android.domain.model.CrossSaveMappingEntry
import com.memcard.android.sync.ZipSafety
import com.memcard.android.sync.adapters.LudusaviPcZipAdapter
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

class LudusaviPcZipAdapterTest {
    @Test
    fun packAndUnpackRoundTripWithMappingYaml() {
        val tmp = Files.createTempDirectory("ludusavi_test").toFile()
        try {
            val cacheDir = File(tmp, "cache")
            val srcFile = File(tmp, "SaveData.dat").apply { writeText("player-progress-123") }
            val outZip = File(tmp, "Android - pixel8 - 20261228T180000Z.zip")
            val mappings = listOf(
                CrossSaveMappingEntry(
                    localRelPath = "SaveData.dat",
                    remoteRelPath = "drive-0/home/user/.config/game/SaveData.dat",
                ),
            )
            val adapter = LudusaviPcZipAdapter(cacheDir)
            val yaml = adapter.packLudusaviZipToFile("Test Game", listOf("SaveData.dat" to srcFile), mappings, outZip)
            assertTrue(yaml.contains("drive-0/home/user/.config/game/SaveData.dat"))
            assertTrue(outZip.exists())

            val extractDir = File(tmp, "extract").apply { mkdirs() }
            val unpacked = adapter.unpackLudusaviZip(outZip, extractDir, mappings, gameId = 7L)
            assertEquals(1, unpacked.size)
            assertEquals("SaveData.dat", unpacked[0].first)
            assertEquals("player-progress-123", unpacked[0].second.readText())
            assertTrue(File(cacheDir, "7-mapping.yaml").exists())
        } finally {
            tmp.deleteRecursively()
        }
    }

    @Test(expected = IllegalArgumentException::class)
    fun zipSafetyRejectsTraversal() {
        val tmp = Files.createTempDirectory("zipsafety_test").toFile()
        try {
            ZipSafety.resolveSafeChild(tmp, "../../etc/passwd")
        } finally {
            tmp.deleteRecursively()
        }
    }
}
