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
}
