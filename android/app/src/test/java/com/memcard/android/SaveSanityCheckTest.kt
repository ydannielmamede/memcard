package com.memcard.android

import com.memcard.android.domain.policy.SanityResult
import com.memcard.android.domain.policy.SaveSanityCheck
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

class SaveSanityCheckTest {
    @Test
    fun blocksEmptyAndAllZeroOrFfFiles() {
        val tmp = Files.createTempDirectory("sanity_test").toFile()
        try {
            assertTrue(SaveSanityCheck.validate(emptyList()) is SanityResult.Blocked)

            val zeros = File(tmp, "zero.sav").apply { writeBytes(ByteArray(128) { 0x00 }) }
            assertTrue(SaveSanityCheck.validate(listOf("zero.sav" to zeros)) is SanityResult.Blocked)

            val ffs = File(tmp, "ff.sav").apply { writeBytes(ByteArray(64) { 0xFF.toByte() }) }
            assertTrue(SaveSanityCheck.validate(listOf("ff.sav" to ffs)) is SanityResult.Blocked)

            val valid = File(tmp, "ok.sav").apply {
                writeBytes(ByteArray(128) { (it + 1).toByte() })
            }
            assertTrue(SaveSanityCheck.validate(listOf("ok.sav" to valid)) is SanityResult.Safe)
        } finally {
            tmp.deleteRecursively()
        }
    }
}
