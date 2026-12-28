package com.memcard.android.data.db

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase

@Database(
    entities = [
        MonitoredGameEntity::class,
        TrackedFileEntity::class,
        SyncQueueEntity::class,
        LocalSafetyBackupEntity::class,
        CachedConflictEntity::class,
        SyncAuditLogEntity::class,
    ],
    version = 1,
    exportSchema = false,
)
abstract class MemCardDatabase : RoomDatabase() {
    abstract fun monitoredGameDao(): MonitoredGameDao
    abstract fun trackedFileDao(): TrackedFileDao
    abstract fun syncQueueDao(): SyncQueueDao
    abstract fun localSafetyBackupDao(): LocalSafetyBackupDao
    abstract fun cachedConflictDao(): CachedConflictDao
    abstract fun syncAuditLogDao(): SyncAuditLogDao

    companion object {
        @Volatile
        private var INSTANCE: MemCardDatabase? = null

        fun getInstance(context: Context): MemCardDatabase =
            INSTANCE ?: synchronized(this) {
                INSTANCE ?: Room.databaseBuilder(
                    context.applicationContext,
                    MemCardDatabase::class.java,
                    "memcard_android.db",
                )
                    .setJournalMode(JournalMode.WRITE_AHEAD_LOGGING)
                    .fallbackToDestructiveMigration()
                    .build()
                    .also { INSTANCE = it }
            }
    }
}
