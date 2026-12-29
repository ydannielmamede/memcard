package com.memcard.android.data.db

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase

@Database(
    entities = [
        MonitoredGameEntity::class,
        TrackedFileEntity::class,
        SyncQueueEntity::class,
        LocalSafetyBackupEntity::class,
        CachedConflictEntity::class,
        SyncAuditLogEntity::class,
    ],
    version = 2,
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

        val MIGRATION_1_2 = object : Migration(1, 2) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE monitored_games ADD COLUMN lastSyncedRemoteTag TEXT")
            }
        }

        fun getInstance(context: Context): MemCardDatabase =
            INSTANCE ?: synchronized(this) {
                INSTANCE ?: Room.databaseBuilder(
                    context.applicationContext,
                    MemCardDatabase::class.java,
                    "memcard_android.db",
                )
                    .setJournalMode(JournalMode.WRITE_AHEAD_LOGGING)
                    .addMigrations(MIGRATION_1_2)
                    .fallbackToDestructiveMigration()
                    .build()
                    .also { INSTANCE = it }
            }
    }
}
