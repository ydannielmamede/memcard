package dev.memcard.app

import dev.memcard.app.data.LogRedactor
import dev.memcard.app.data.QrPairingParser
import dev.memcard.app.data.SafPathHelper
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidHelpersTest {
    @Test
    fun logRedactorStripsTokensAndPasswords() {
        val raw = """
            Authorization: Bearer mc_abcdef1234567890
            {"password":"super-secret","code":"mc_pair_xyz987654321"}
        """.trimIndent()
        val redacted = LogRedactor.redact(raw)
        assertFalse(redacted.contains("mc_abcdef1234567890"))
        assertFalse(redacted.contains("super-secret"))
        assertFalse(redacted.contains("mc_pair_xyz987654321"))
        assertTrue(redacted.contains("<redacted"))
    }

    @Test
    fun qrPairingParserHandlesJsonAndPlainCode() {
        val qrJson = """
            {"v":1,"code":"mc_pair_abc123456","panel_urls":["http://192.168.0.10:8000/"],"webdav_urls":["http://192.168.0.10:8080"]}
        """.trimIndent()
        val parsed = QrPairingParser.parse(qrJson)
        assertNotNull(parsed)
        assertEquals("http://192.168.0.10:8000", parsed!!.panelUrl)
        assertEquals("mc_pair_abc123456", parsed.code)
        assertEquals(listOf("http://192.168.0.10:8080"), parsed.webdavUrls)

        val plain = QrPairingParser.parse("mc_pair_plain999", "http://10.0.0.5:8000")
        assertNotNull(plain)
        assertEquals("http://10.0.0.5:8000", plain!!.panelUrl)
        assertNull(QrPairingParser.parse("invalid-token", "http://10.0.0.5:8000"))
    }

    @Test
    fun safPathHelperResolvesPrimaryAndFlagsAndroidData() {
        val ok = SafPathHelper.resolveTreeUri(
            "content://com.android.externalstorage.documents/tree/primary%3AGames%2FSuperOdyssey"
        )
        assertEquals("/storage/emulated/0/Games/SuperOdyssey", ok.filesystemPath)
        assertFalse(ok.isRestrictedAndroidData)
        assertNull(ok.warning)

        val blocked = SafPathHelper.resolveTreeUri(
            "content://com.android.externalstorage.documents/tree/primary%3AAndroid%2Fdata%2Fdev.eden.emu"
        )
        assertTrue(blocked.isRestrictedAndroidData)
        assertNotNull(blocked.warning)
    }
}
