package com.memcard.android.data.db

import androidx.room.Entity
import androidx.room.ForeignKey
import androidx.room.Index
import androidx.room.PrimaryKey

@Entity(
    tableName = "monitored_games",
    indices = [Index(value = ["packageName"]), Index(value = ["serverBucket"])],
)
data class MonitoredGameEntity(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val presetId: String? = null,
    val title: String,
    val category: String,
    val packageName: String? = null,
    val appUid: Int? = null,
    val accessLayer: String,
    val rootPath: String,
    val safTreeUri: String? = null,
    val includeGlobs: String = "**/*",
    val excludeGlobs: String = "*.tmp,*.log,*.bak",
    val serverBucket: String = "android",
    val remoteTargetPath: String,
    val remoteGameId: Long? = null,
    val crossSaveMappingJson: String? = null,
    val converterConfigJson: String? = null,
    val syncMode: String = "MANUAL",
    val conflictPolicy: String = "ask",
    val lastSyncedHash: String? = null,
    val lastSyncedRemoteTag: String? = null,
    val lastSyncedAt: Long? = null,
    val lastKnownStatus: String = "CLOUD_ONLY",
    val enabled: Boolean = true,
    val syncStatesOptIn: Boolean = false,
)

@Entity(
    tableName = "tracked_files",
    primaryKeys = ["gameId", "relPath"],
    foreignKeys = [
        ForeignKey(
            entity = MonitoredGameEntity::class,
            parentColumns = ["id"],
            childColumns = ["gameId"],
            onDelete = ForeignKey.CASCADE,
        ),
    ],
)
data class TrackedFileEntity(
    val gameId: Long,
    val relPath: String,
    val sizeBytes: Long,
    val mtimeMs: Long,
    val lastSha256: String,
)

@Entity(
    tableName = "sync_queue",
    indices = [Index(value = ["gameId"]), Index(value = ["nextAttemptAt"])],
    foreignKeys = [
        ForeignKey(
            entity = MonitoredGameEntity::class,
            parentColumns = ["id"],
            childColumns = ["gameId"],
            onDelete = ForeignKey.CASCADE,
        ),
    ],
)
data class SyncQueueEntity(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val gameId: Long,
    val direction: String,
    val reason: String,
    val estimatedBytes: Long,
    val requiresShizuku: Boolean,
    val requiresWifi: Boolean,
    val retryCount: Int = 0,
    val nextAttemptAt: Long = System.currentTimeMillis(),
    val createdAt: Long = System.currentTimeMillis(),
)

@Entity(
    tableName = "local_safety_backups",
    indices = [Index(value = ["gameId", "createdAt"])],
    foreignKeys = [
        ForeignKey(
            entity = MonitoredGameEntity::class,
            parentColumns = ["id"],
            childColumns = ["gameId"],
            onDelete = ForeignKey.CASCADE,
        ),
    ],
)
data class LocalSafetyBackupEntity(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val gameId: Long,
    val createdAt: Long = System.currentTimeMillis(),
    val trigger: String,
    val archivePath: String,
    val sha256: String,
    val sizeBytes: Long,
)

@Entity(
    tableName = "cached_conflicts",
    indices = [Index(value = ["gameId"])],
    foreignKeys = [
        ForeignKey(
            entity = MonitoredGameEntity::class,
            parentColumns = ["id"],
            childColumns = ["gameId"],
            onDelete = ForeignKey.CASCADE,
        ),
    ],
)
data class CachedConflictEntity(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val gameId: Long,
    val gameTitle: String,
    val localDeviceName: String,
    val localModifiedAtMs: Long,
    val localSizeBytes: Long,
    val localFileCount: Int,
    val localSha256: String,
    val remoteDeviceName: String,
    val remotePath: String,
    val remoteModifiedAtMs: Long,
    val remoteSizeBytes: Long,
    val remoteFileCount: Int,
    val remoteSha256: String,
    val detectedAtMs: Long = System.currentTimeMillis(),
    val resolved: Boolean = false,
)

@Entity(
    tableName = "sync_audit_log",
    indices = [Index(value = ["timestampMs"])],
)
data class SyncAuditLogEntity(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val gameId: Long? = null,
    val gameTitle: String,
    val action: String,
    val status: String,
    val detail: String,
    val bytesTransferred: Long = 0L,
    val durationMs: Long = 0L,
    val timestampMs: Long = System.currentTimeMillis(),
)
