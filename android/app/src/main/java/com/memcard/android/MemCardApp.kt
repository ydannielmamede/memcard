package com.memcard.android

import android.app.Application
import com.memcard.android.access.PublicFileProvider
import com.memcard.android.access.RootStorageProvider
import com.memcard.android.access.SafDocumentProvider
import com.memcard.android.access.ShizukuStorageProvider
import com.memcard.android.access.StorageProviderRouter
import com.memcard.android.automation.NotificationHelper
import com.memcard.android.automation.PeriodicReconcileWorker
import com.memcard.android.automation.SessionSyncCoordinator
import com.memcard.android.data.db.MemCardDatabase
import com.memcard.android.data.media.MediaCacheManager
import com.memcard.android.data.network.MemCardApiClient
import com.memcard.android.data.repository.CloudCatalogRepository
import com.memcard.android.data.repository.PresetRepository
import com.memcard.android.data.repository.SettingsPrefs
import com.memcard.android.data.security.SecretStore
import com.memcard.android.data.update.AppUpdater
import com.memcard.android.domain.usecase.DiscoverGamesUseCase
import com.memcard.android.shizuku.ShizukuBridge
import com.memcard.android.sync.SyncEngine
import com.memcard.android.widget.MemCardSyncWidgetProvider
import java.io.File

class MemCardApp : Application() {
    lateinit var secretStore: SecretStore
        private set
    lateinit var settingsPrefs: SettingsPrefs
        private set
    lateinit var database: MemCardDatabase
        private set
    lateinit var apiClient: MemCardApiClient
        private set
    lateinit var shizukuBridge: ShizukuBridge
        private set
    lateinit var storageRouter: StorageProviderRouter
        private set
    lateinit var presetRepository: PresetRepository
        private set
    lateinit var discoverGamesUseCase: DiscoverGamesUseCase
        private set
    lateinit var syncEngine: SyncEngine
        private set
    lateinit var notificationHelper: NotificationHelper
        private set
    lateinit var sessionCoordinator: SessionSyncCoordinator
        private set
    lateinit var cloudCatalogRepository: CloudCatalogRepository
        private set
    lateinit var mediaCacheManager: MediaCacheManager
        private set
    lateinit var appUpdater: AppUpdater
        private set

    override fun onCreate() {
        super.onCreate()
        secretStore = SecretStore(this)
        settingsPrefs = SettingsPrefs(this)
        database = MemCardDatabase.getInstance(this)
        apiClient = MemCardApiClient()
        shizukuBridge = ShizukuBridge(this)
        storageRouter = StorageProviderRouter(
            publicProvider = PublicFileProvider(),
            safProvider = SafDocumentProvider(this),
            shizukuProvider = ShizukuStorageProvider(shizukuBridge),
            rootProvider = RootStorageProvider(shizukuBridge),
        )
        presetRepository = PresetRepository(this, apiClient, secretStore)
        discoverGamesUseCase = DiscoverGamesUseCase(this, presetRepository, storageRouter)
        syncEngine = SyncEngine(
            context = this,
            db = database,
            secretStore = secretStore,
            router = storageRouter,
            onSyncCompleted = { MemCardSyncWidgetProvider.requestRefresh(this) },
        )
        cloudCatalogRepository = CloudCatalogRepository(
            apiClient = apiClient,
            secretStore = secretStore,
            gameDao = database.monitoredGameDao(),
        )
        mediaCacheManager = MediaCacheManager(
            cacheRoot = File(cacheDir, "media_cache"),
            apiClient = apiClient,
            secretStore = secretStore,
        )
        appUpdater = AppUpdater(
            apiClient = apiClient,
            secretStore = secretStore,
            updatesDir = File(cacheDir, "updates"),
        )
        notificationHelper = NotificationHelper(this).also { it.ensureChannels() }
        sessionCoordinator = SessionSyncCoordinator(
            context = this,
            db = database,
            bridge = shizukuBridge,
            syncEngine = syncEngine,
            notifications = notificationHelper,
        )

        shizukuBridge.startListening()
        PeriodicReconcileWorker.schedule(this)
    }

    override fun onTerminate() {
        shizukuBridge.stopListening()
        super.onTerminate()
    }
}
