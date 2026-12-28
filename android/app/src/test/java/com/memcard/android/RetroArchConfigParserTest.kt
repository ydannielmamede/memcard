package com.memcard.android

import com.memcard.android.sync.RetroArchConfigParser
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RetroArchConfigParserTest {
    @Test
    fun detectsCloudSyncCollisionAndSeparatesSaveStates() {
        val cfg = RetroArchConfigParser.parse(
            """
            # RetroArch config
            savefile_directory = "/storage/emulated/0/RetroArch/saves"
            savestate_directory = "/storage/emulated/0/RetroArch/states"
            sort_savefiles_by_content_enable = "false"
            sort_savefiles_enable = "true"
            cloud_sync_enable = "true"
            cloud_sync_driver = "webdav"
            """.trimIndent(),
        )
        assertTrue(cfg.isCloudSyncCollisionBlocked)
        assertEquals("webdav", cfg.cloudSyncDriver)
        assertTrue(cfg.sortSavefilesByCore)
        assertFalse(cfg.includeGlobs(syncStatesOptIn = false).any { it.contains("state") })
        assertTrue(cfg.includeGlobs(syncStatesOptIn = true).any { it.contains("state") })
    }

    @Test
    fun allowsSyncWhenCloudSyncDisabled() {
        val cfg = RetroArchConfigParser.parse("""cloud_sync_enable = "false"""")
        assertFalse(cfg.isCloudSyncCollisionBlocked)
    }
}
