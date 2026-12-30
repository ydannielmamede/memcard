package com.memcard.android.sync

import com.memcard.android.data.db.CachedConflictEntity
import com.memcard.android.domain.model.RemoteSaveMeta
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class ApplyGuardTest {
    @get:Rule val temp = TemporaryFolder()

    @Test fun interruptionDoesNotReleaseMixedFilesOrAnotherGame() {
        ApplyGuard(temp.root, 1).begin("old", "new")
        val resumed = ApplyGuard(temp.root, 1)
        assertTrue(resumed.pending)
        assertFalse(ApplyGuard(temp.root, 2).pending)
        assertFalse(resumed.recover("mixture"))
        assertTrue(runCatching { resumed.verify("new", "old") }.isFailure)
        assertTrue(resumed.pending)
        assertTrue(resumed.recover("old"))
        assertFalse(resumed.pending)
    }

    @Test fun interruptedRecoveryCannotPromotePartialProgress() {
        val guard = ApplyGuard(temp.root, 1)
        guard.begin("", "new")
        guard.begin("mixture", "backup")
        assertFalse(guard.recover("mixture"))
        guard.verify("backup", "backup")
        assertFalse(guard.pending)
        guard.begin("", "new")
        assertTrue(guard.recover(""))
    }

    @Test fun conflictReviewMustMatchBothCopies() {
        val item = CachedConflictEntity(1, 2, "Demo", "A", 0, 4, 1, "local", "B", "b/file", 1, 3, 1, "tag")
        val remote = RemoteSaveMeta("b/file", "file", 3, 1, "tag")
        assertTrue(item.matchesCopies("local", remote, "tag"))
        assertFalse(item.matchesCopies("other", remote, "tag"))
        assertFalse(item.matchesCopies("local", remote, "changed"))
        assertFalse(item.matchesCopies("local", remote.copy(remotePath = "x/file"), "tag"))
        assertFalse(item.matchesCopies("local", null, null))
        assertFalse(item.copy(resolved = true).matchesCopies("local", remote, "tag"))
    }
}
