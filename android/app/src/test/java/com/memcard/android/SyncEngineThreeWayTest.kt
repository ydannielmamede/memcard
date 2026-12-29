package com.memcard.android

import com.memcard.android.domain.model.AutoResolution
import com.memcard.android.domain.model.ConflictPolicy
import com.memcard.android.domain.model.ThreeWayDecision
import com.memcard.android.domain.policy.ConflictPolicyResolver
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SyncEngineThreeWayTest {
    @Test
    fun evaluatesAllThreeWayBranchesAndPolicies() {
        assertTrue(ConflictPolicyResolver.evaluateThreeWay("base", "same", "same", 10, 10, ConflictPolicy.ASK) is ThreeWayDecision.UpToDate)
        assertTrue(ConflictPolicyResolver.evaluateThreeWay("base", "base", "remote2", 10, 20, ConflictPolicy.ASK) is ThreeWayDecision.Pull)
        assertTrue(ConflictPolicyResolver.evaluateThreeWay("base", "local2", "base", 20, 10, ConflictPolicy.ASK) is ThreeWayDecision.Push)

        val askConflict = ConflictPolicyResolver.evaluateThreeWay("base", "local2", "remote2", 20, 30, ConflictPolicy.ASK)
        assertTrue(askConflict is ThreeWayDecision.Conflict)
        assertNull((askConflict as ThreeWayDecision.Conflict).autoResolution)

        val preferAndroid = ConflictPolicyResolver.evaluateThreeWay("base", "local2", "remote2", 20, 30, ConflictPolicy.PREFER_ANDROID)
        assertEquals(AutoResolution.KEEP_LOCAL, (preferAndroid as ThreeWayDecision.Conflict).autoResolution)

        val preferPc = ConflictPolicyResolver.evaluateThreeWay("base", "local2", "remote2", 30, 20, ConflictPolicy.PREFER_PC)
        assertEquals(AutoResolution.USE_CLOUD, (preferPc as ThreeWayDecision.Conflict).autoResolution)
    }

    @Test
    fun evaluatesDualBaselineWithoutFalseConflictsOrRepeatedPushes() {
        // After Push: local SHA-256 and remote ETag unchanged -> UpToDate
        assertTrue(
            ConflictPolicyResolver.evaluateThreeWayDual(
                baseLocalHash = "sha1",
                baseRemoteTag = "etag1",
                localHash = "sha1",
                remoteTag = "etag1",
                localModifiedMs = 100L,
                remoteModifiedMs = 100L,
                policy = ConflictPolicy.ASK,
            ) is ThreeWayDecision.UpToDate,
        )

        // Remote advances while local matches baseline -> Pull
        assertTrue(
            ConflictPolicyResolver.evaluateThreeWayDual(
                baseLocalHash = "sha1",
                baseRemoteTag = "etag1",
                localHash = "sha1",
                remoteTag = "etag2",
                localModifiedMs = 100L,
                remoteModifiedMs = 200L,
                policy = ConflictPolicy.ASK,
            ) is ThreeWayDecision.Pull,
        )

        // Local advances while remote matches baseline -> Push
        assertTrue(
            ConflictPolicyResolver.evaluateThreeWayDual(
                baseLocalHash = "sha1",
                baseRemoteTag = "etag1",
                localHash = "sha2",
                remoteTag = "etag1",
                localModifiedMs = 200L,
                remoteModifiedMs = 100L,
                policy = ConflictPolicy.ASK,
            ) is ThreeWayDecision.Push,
        )

        // Both advance -> Conflict respecting policies
        val askConflict = ConflictPolicyResolver.evaluateThreeWayDual(
            baseLocalHash = "sha1",
            baseRemoteTag = "etag1",
            localHash = "sha2",
            remoteTag = "etag2",
            localModifiedMs = 200L,
            remoteModifiedMs = 300L,
            policy = ConflictPolicy.ASK,
        )
        assertTrue(askConflict is ThreeWayDecision.Conflict)
        assertNull((askConflict as ThreeWayDecision.Conflict).autoResolution)

        val preferAndroid = ConflictPolicyResolver.evaluateThreeWayDual(
            baseLocalHash = "sha1",
            baseRemoteTag = "etag1",
            localHash = "sha2",
            remoteTag = "etag2",
            localModifiedMs = 200L,
            remoteModifiedMs = 300L,
            policy = ConflictPolicy.PREFER_ANDROID,
        )
        assertEquals(AutoResolution.KEEP_LOCAL, (preferAndroid as ThreeWayDecision.Conflict).autoResolution)

        val preferPc = ConflictPolicyResolver.evaluateThreeWayDual(
            baseLocalHash = "sha1",
            baseRemoteTag = "etag1",
            localHash = "sha2",
            remoteTag = "etag2",
            localModifiedMs = 300L,
            remoteModifiedMs = 200L,
            policy = ConflictPolicy.PREFER_PC,
        )
        assertEquals(AutoResolution.USE_CLOUD, (preferPc as ThreeWayDecision.Conflict).autoResolution)

        val preferNewest = ConflictPolicyResolver.evaluateThreeWayDual(
            baseLocalHash = "sha1",
            baseRemoteTag = "etag1",
            localHash = "sha2",
            remoteTag = "etag2",
            localModifiedMs = 400L,
            remoteModifiedMs = 200L,
            policy = ConflictPolicy.PREFER_NEWEST,
        )
        assertEquals(AutoResolution.KEEP_LOCAL, (preferNewest as ThreeWayDecision.Conflict).autoResolution)

        // First sync with matching content SHA-256 -> UpToDate
        assertTrue(
            ConflictPolicyResolver.evaluateThreeWayDual(
                baseLocalHash = null,
                baseRemoteTag = null,
                localHash = "AbC123",
                remoteTag = "etag-remote",
                remoteContentSha256 = "abc123",
                localModifiedMs = 100L,
                remoteModifiedMs = 100L,
                policy = ConflictPolicy.ASK,
            ) is ThreeWayDecision.UpToDate,
        )
    }
}
