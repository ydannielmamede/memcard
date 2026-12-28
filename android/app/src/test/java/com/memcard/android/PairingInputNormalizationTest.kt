package com.memcard.android

import com.memcard.android.data.network.PairingInputNormalizer
import org.junit.Assert.assertEquals
import org.junit.Test

class PairingInputNormalizationTest {
    @Test
    fun normalizesServerUrlWithMissingOrMixedCaseScheme() {
        assertEquals(
            "http://192.168.0.52:8000",
            PairingInputNormalizer.normalizeServerUrl("192.168.0.52:8000"),
        )
        assertEquals(
            "http://192.168.0.52:8000",
            PairingInputNormalizer.normalizeServerUrl("Http://192.168.0.52:8000/"),
        )
        assertEquals(
            "https://saves.example.com",
            PairingInputNormalizer.normalizeServerUrl("HTTPS://saves.example.com/ "),
        )
        assertEquals(
            "",
            PairingInputNormalizer.normalizeServerUrl("http://"),
        )
    }

    @Test
    fun normalizesPairingCodeFromLabelsSpacesAndDeepLinks() {
        assertEquals(
            "ABCD2345",
            PairingInputNormalizer.normalizePairingCode("Código: abcd-2345 "),
        )
        assertEquals(
            "ABCD2345",
            PairingInputNormalizer.normalizePairingCode("ABCD 2345"),
        )
        assertEquals(
            "WXYZ6789",
            PairingInputNormalizer.normalizePairingCode(
                "memcard://pair?server=http%3A%2F%2F192.168.0.52%3A8000&code=WXYZ6789",
            ),
        )
    }
}
