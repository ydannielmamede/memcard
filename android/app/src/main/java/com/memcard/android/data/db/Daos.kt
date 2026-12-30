package com.memcard.android.data.db

import androidx.room.Dao
import androidx.room.Delete
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import androidx.room.Transaction
import androidx.room.Update
import kotlinx.coroutines.flow.Flow

@Dao
interface MonitoredGameDao {
    @Query("SELECT * FROM monitored_games ORDER BY title COLLATE NOCASE ASC")
    fun observeAll(): Flow<List<MonitoredGameEntity>>

    @Query("SELECT * FROM monitored_games ORDER BY title COLLATE NOCASE ASC")
    suspend fun getAll(): List<MonitoredGameEntity>

    @Query("SELECT * FROM monitored_games WHERE id = :id")
    suspend fun getById(id: Long): MonitoredGameEntity?

    @Query("SELECT * FROM monitored_games WHERE id = :id")
    fun observeById(id: Long): Flow<MonitoredGameEntity?>

    @Query("SELECT * FROM monitored_games WHERE enabled = 1 AND syncMode = 'AUTO' AND appUid IS NOT NULL")
    suspend fun getAutoWatchedGames(): List<MonitoredGameEntity>

    @Query("SELECT * FROM monitored_games WHERE packageName = :pkg AND enabled = 1 AND syncMode = 'AUTO'")
    suspend fun findByPackage(pkg: String): List<MonitoredGameEntity>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(entity: MonitoredGameEntity): Long

    @Update
    suspend fun update(entity: MonitoredGameEntity)

    @Delete
    suspend fun delete(entity: MonitoredGameEntity)
}

@Dao
interface TrackedFileDao {
    @Query("SELECT * FROM tracked_files WHERE gameId = :gameId")
    suspend fun getForGame(gameId: Long): List<TrackedFileEntity>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAll(items: List<TrackedFileEntity>)

    @Query("DELETE FROM tracked_files WHERE gameId = :gameId")
    suspend fun clearForGame(gameId: Long)
}

@Dao
interface SyncQueueDao {
    @Query("SELECT * FROM sync_queue ORDER BY createdAt ASC")
    fun observeAll(): Flow<List<SyncQueueEntity>>

    @Query("SELECT * FROM sync_queue WHERE nextAttemptAt <= :nowMs ORDER BY createdAt ASC")
    suspend fun getDue(nowMs: Long): List<SyncQueueEntity>

    @Query("SELECT COUNT(*) FROM sync_queue")
    fun observeCount(): Flow<Int>

    @Insert
    suspend fun enqueue(item: SyncQueueEntity): Long

    @Delete
    suspend fun remove(item: SyncQueueEntity)

    @Query("DELETE FROM sync_queue WHERE gameId = :gameId")
    suspend fun clearForGame(gameId: Long)

    @Transaction
    suspend fun replaceForGame(item: SyncQueueEntity) {
        clearForGame(item.gameId)
        enqueue(item)
    }
}

@Dao
interface LocalSafetyBackupDao {
    @Query("SELECT * FROM local_safety_backups WHERE gameId = :gameId ORDER BY createdAt DESC")
    fun observeForGame(gameId: Long): Flow<List<LocalSafetyBackupEntity>>

    @Query("SELECT * FROM local_safety_backups WHERE gameId = :gameId ORDER BY createdAt DESC")
    suspend fun getForGame(gameId: Long): List<LocalSafetyBackupEntity>

    @Query("SELECT * FROM local_safety_backups WHERE id = :id")
    suspend fun getById(id: Long): LocalSafetyBackupEntity?

    @Insert
    suspend fun insert(backup: LocalSafetyBackupEntity): Long

    @Delete
    suspend fun delete(backup: LocalSafetyBackupEntity)
}

@Dao
interface CachedConflictDao {
    @Query("SELECT * FROM cached_conflicts WHERE resolved = 0 ORDER BY detectedAtMs DESC")
    fun observeOpen(): Flow<List<CachedConflictEntity>>

    @Query("SELECT * FROM cached_conflicts WHERE resolved = 0 ORDER BY detectedAtMs DESC")
    suspend fun getOpen(): List<CachedConflictEntity>

    @Query("SELECT COUNT(*) FROM cached_conflicts WHERE resolved = 0")
    fun observeOpenCount(): Flow<Int>

    @Query("SELECT * FROM cached_conflicts WHERE gameId = :gameId AND resolved = 0 LIMIT 1")
    suspend fun getOpenForGame(gameId: Long): CachedConflictEntity?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(conflict: CachedConflictEntity): Long

    @Update
    suspend fun update(conflict: CachedConflictEntity)

    @Query("UPDATE cached_conflicts SET resolved = 1 WHERE id = :conflictId")
    suspend fun markResolved(conflictId: Long)

    @Query("UPDATE cached_conflicts SET resolved = 1 WHERE gameId = :gameId")
    suspend fun markAllResolvedForGame(gameId: Long)
}

@Dao
interface SyncAuditLogDao {
    @Query("SELECT * FROM sync_audit_log ORDER BY timestampMs DESC LIMIT :limit")
    fun observeRecent(limit: Int = 20): Flow<List<SyncAuditLogEntity>>

    @Query("SELECT * FROM sync_audit_log ORDER BY timestampMs DESC LIMIT 1")
    suspend fun getLatest(): SyncAuditLogEntity?

    @Insert
    suspend fun insert(entry: SyncAuditLogEntity): Long

    @Query("DELETE FROM sync_audit_log WHERE id NOT IN (SELECT id FROM sync_audit_log ORDER BY timestampMs DESC LIMIT 200)")
    suspend fun trimToRecent()
}
