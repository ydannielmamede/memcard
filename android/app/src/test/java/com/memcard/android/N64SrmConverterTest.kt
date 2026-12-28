package com.memcard.android

import com.memcard.android.sync.N64SrmConverter
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test

class N64SrmConverterTest {
    @Test
    fun roundTripFlashramPreservesBaseSrmOtherRegions() {
        val base = ByteArray(N64SrmConverter.SRM_TOTAL_SIZE) { 0xFF.toByte() }
        // Coloca dados simulados no Controller Pak (0x00800)
        base[0x00800] = 0x42
        base[0x00801] = 0x24

        val rawFla = ByteArray(131072) { (it % 251 + 1).toByte() }
        val (srm, region) = N64SrmConverter.rawToSrm(rawFla, baseSrm = base, sourceExt = ".fla")
        assertEquals("flashram", region)
        assertEquals(N64SrmConverter.SRM_TOTAL_SIZE, srm.size)
        // Controller Pak intacto
        assertEquals(0x42.toByte(), srm[0x00800])
        assertEquals(0x24.toByte(), srm[0x00801])

        val (extracted, outRegion, ext) = N64SrmConverter.srmToRaw(srm)
        assertEquals("flashram", outRegion)
        assertEquals(".fla", ext)
        assertArrayEquals(rawFla, extracted)
    }

    @Test
    fun swap32IsSymmetric() {
        val data = byteArrayOf(0x01, 0x02, 0x03, 0x04, 0x10, 0x20, 0x30, 0x40)
        val swapped = N64SrmConverter.swapWords32(data)
        assertArrayEquals(byteArrayOf(0x04, 0x03, 0x02, 0x01, 0x40, 0x30, 0x20, 0x10), swapped)
        assertArrayEquals(data, N64SrmConverter.swapWords32(swapped))
    }

    @Test
    fun eeprom512RoundTrip() {
        val eep = ByteArray(512) { (it % 127 + 5).toByte() }
        val (srm, region) = N64SrmConverter.rawToSrm(eep, sourceExt = ".eep")
        assertEquals("eeprom", region)
        val (rawOut, outRegion, ext) = N64SrmConverter.srmToRaw(srm, saveType = "eeprom", eepromSize = 512)
        assertEquals("eeprom", outRegion)
        assertEquals(".eep", ext)
        assertArrayEquals(eep, rawOut)
    }
}
