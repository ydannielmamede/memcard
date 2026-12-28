package com.memcard.android

import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.repository.ManualMappingPortability
import com.memcard.android.domain.policy.GlobMatcher
import com.memcard.android.domain.policy.NetworkPolicy
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class GlobMatcherAndPortabilityTest {
    @Test
    fun filtersIncludeAndExcludeGlobs() {
        val paths = listOf(
            "slot1/save.sav",
            "slot2/temp.tmp",
            "cache/shader.bin",
            "game.log",
            "SaveData.dat",
        )
        val matched = GlobMatcher.filterPaths(
            relPaths = paths,
            includeGlobs = listOf("*.sav", "*.dat", "slot[0-9]/*"),
            excludeGlobs = listOf("*.tmp", "*.log", "cache/*"),
        )
        assertEquals(listOf("slot1/save.sav", "SaveData.dat"), matched)
    }

    @Test
    fun portabilityExportAndImportOmitsSecrets() {
        val games = listOf(
            MonitoredGameEntity(
                title = "Hollow Knight",
                category = "NATIVE",
                packageName = "com.teamcherry.hk",
                accessLayer = "SHIZUKU",
                rootPath = "/storage/emulated/0/Android/data/com.teamcherry.hk/files",
                remoteTargetPath = "pc/Hollow Knight",
                serverBucket = "pc",
            ),
        )
        val json = ManualMappingPortability.exportToJson(games)
        assertFalse(json.contains("token", ignoreCase = true))
        assertFalse(json.contains("password", ignoreCase = true))

        val reimported = ManualMappingPortability.importFromJson(json)
        assertEquals(1, reimported.size)
        assertEquals("Hollow Knight", reimported[0].title)
        assertEquals("pc", reimported[0].serverBucket)
    }

    @Test
    fun networkPolicyEnforces10MbRule() {
        assertFalse(NetworkPolicy.requiresWifi(5L * 1024 * 1024, wifiOnlyAlways = false))
        assertTrue(NetworkPolicy.requiresWifi(12L * 1024 * 1024, wifiOnlyAlways = false))
        assertTrue(NetworkPolicy.requiresWifi(1L, wifiOnlyAlways = true))
    }
}
