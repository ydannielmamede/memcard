package com.memcard.android

import com.memcard.android.shizuku.UidSessionStateTracker
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class UidObserverStateTrackerTest {
    @Test
    fun emitsDeduplicatedForegroundAndBackgroundTransitionsForWatchedUidsOnly() {
        val fgEvents = mutableListOf<Pair<Int, String>>()
        val bgEvents = mutableListOf<Pair<Int, String>>()
        val tracker = UidSessionStateTracker(
            watchedUids = setOf(10101, 10202),
            uidToPackage = mapOf(10101 to "com.example.game1", 10202 to "com.example.game2"),
            onForeground = { uid, pkg -> fgEvents.add(uid to pkg) },
            onBackgroundOrGone = { uid, pkg -> bgEvents.add(uid to pkg) },
        )

        // Unwatched UID never fires callbacks
        tracker.onUidStateChanged(99999, UidSessionStateTracker.PROCESS_STATE_TOP)
        tracker.onUidStateChanged(99999, UidSessionStateTracker.PROCESS_STATE_CACHED_ACTIVITY)
        tracker.onUidGone(99999)
        assertTrue(fgEvents.isEmpty())
        assertTrue(bgEvents.isEmpty())

        // Entering TOP fires once; repeated TOP states do not re-fire
        tracker.onUidStateChanged(10101, UidSessionStateTracker.PROCESS_STATE_TOP)
        tracker.onUidStateChanged(10101, 1)
        tracker.onUidStateChanged(10101, UidSessionStateTracker.PROCESS_STATE_TOP)
        assertEquals(listOf(10101 to "com.example.game1"), fgEvents)

        // Transitioning to cached fires background once
        tracker.onUidStateChanged(10101, UidSessionStateTracker.PROCESS_STATE_CACHED_ACTIVITY)
        tracker.onUidStateChanged(10101, 16)
        assertEquals(listOf(10101 to "com.example.game1"), bgEvents)

        // onUidGone / onUidIdle fire only if UID was previously foreground
        tracker.onUidGone(10101)
        assertEquals(1, bgEvents.size)

        tracker.onUidStateChanged(10202, UidSessionStateTracker.PROCESS_STATE_TOP)
        tracker.onUidGone(10202)
        assertEquals(2, fgEvents.size)
        assertEquals(10202 to "com.example.game2", bgEvents.last())

        tracker.onUidStateChanged(10202, UidSessionStateTracker.PROCESS_STATE_TOP)
        tracker.onUidIdle(10202)
        assertEquals(3, bgEvents.size)
    }
}
