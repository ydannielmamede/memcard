package com.memcard.android.domain.policy

import com.memcard.android.domain.model.AutoResolution
import com.memcard.android.domain.model.ConflictPolicy
import com.memcard.android.domain.model.ThreeWayDecision

object ConflictPolicyResolver {
    fun evaluateThreeWay(
        baseHash: String?,
        localHash: String,
        remoteHash: String,
        localModifiedMs: Long,
        remoteModifiedMs: Long,
        policy: ConflictPolicy,
    ): ThreeWayDecision {
        if (localHash == remoteHash) return ThreeWayDecision.UpToDate
        if (baseHash.isNullOrBlank()) {
            // Sem baseline prévio: só trata como conflito se ambos têm dados diferentes
            return if (localHash.isEmpty()) ThreeWayDecision.Pull
            else if (remoteHash.isEmpty()) ThreeWayDecision.Push
            else resolveConflict(policy, localModifiedMs, remoteModifiedMs)
        }
        val localChanged = localHash != baseHash
        val remoteChanged = remoteHash != baseHash
        return when {
            !localChanged && remoteChanged -> ThreeWayDecision.Pull
            localChanged && !remoteChanged -> ThreeWayDecision.Push
            !localChanged && !remoteChanged -> ThreeWayDecision.UpToDate
            else -> resolveConflict(policy, localModifiedMs, remoteModifiedMs)
        }
    }

    /**
     * Avalia divergência 3-vias comparando cada lado contra sua própria baseline
     * (hash SHA-256 local vs ETag/tag composta remota).
     */
    fun evaluateThreeWayDual(
        baseLocalHash: String?,
        baseRemoteTag: String?,
        localHash: String,
        remoteTag: String,
        remoteContentSha256: String? = null,
        localModifiedMs: Long,
        remoteModifiedMs: Long,
        policy: ConflictPolicy,
    ): ThreeWayDecision {
        if (localHash.isEmpty() && remoteTag.isEmpty()) return ThreeWayDecision.UpToDate
        if (baseLocalHash.isNullOrBlank() && baseRemoteTag.isNullOrBlank()) {
            return when {
                localHash.isEmpty() -> ThreeWayDecision.Pull
                remoteTag.isEmpty() -> ThreeWayDecision.Push
                !remoteContentSha256.isNullOrBlank() && remoteContentSha256.equals(localHash, ignoreCase = true) ->
                    ThreeWayDecision.UpToDate
                else -> resolveConflict(policy, localModifiedMs, remoteModifiedMs)
            }
        }
        val localChanged = localHash != (baseLocalHash ?: "")
        val remoteChanged = remoteTag != (baseRemoteTag ?: "")
        return when {
            !localChanged && !remoteChanged -> ThreeWayDecision.UpToDate
            !localChanged && remoteChanged -> ThreeWayDecision.Pull
            localChanged && !remoteChanged -> ThreeWayDecision.Push
            else -> resolveConflict(policy, localModifiedMs, remoteModifiedMs)
        }
    }

    private fun resolveConflict(
        policy: ConflictPolicy,
        localModifiedMs: Long,
        remoteModifiedMs: Long,
    ): ThreeWayDecision.Conflict {
        val auto = when (policy) {
            ConflictPolicy.ASK -> null
            ConflictPolicy.PREFER_ANDROID -> AutoResolution.KEEP_LOCAL
            ConflictPolicy.PREFER_PC, ConflictPolicy.PREFER_SWITCH -> AutoResolution.USE_CLOUD
            ConflictPolicy.PREFER_NEWEST ->
                if (localModifiedMs >= remoteModifiedMs) AutoResolution.KEEP_LOCAL else AutoResolution.USE_CLOUD
        }
        return ThreeWayDecision.Conflict(policy = policy, autoResolution = auto)
    }
}
