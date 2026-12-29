package com.memcard.android

import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.os.ParcelFileDescriptor
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.work.WorkManager
import com.memcard.android.access.AndroidUserPaths
import com.memcard.android.access.PublicFileProvider
import com.memcard.android.access.RootStorageProvider
import com.memcard.android.access.SafDocumentProvider
import com.memcard.android.access.ShizukuStorageProvider
import com.memcard.android.access.StorageProviderRouter
import com.memcard.android.automation.PeriodicReconcileWorker
import com.memcard.android.data.db.MemCardDatabase
import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.network.MemCardApiClient
import com.memcard.android.data.network.MobileReleaseInfo
import com.memcard.android.data.security.SecretStore
import com.memcard.android.data.update.AppUpdater
import com.memcard.android.data.update.UpdateDownloadResult
import com.memcard.android.domain.model.ConflictResolutionAction
import com.memcard.android.domain.model.SyncStateBadge
import com.memcard.android.domain.policy.NetworkPolicy
import com.memcard.android.shizuku.PrivilegedUserService
import com.memcard.android.shizuku.ShizukuBridge
import com.memcard.android.sync.SafetyRingBuffer
import com.memcard.android.sync.SyncEngine
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import okio.Buffer
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.FixMethodOrder
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.runners.MethodSorters
import java.io.ByteArrayOutputStream
import java.io.File
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

@RunWith(AndroidJUnit4::class)
@FixMethodOrder(MethodSorters.NAME_ASCENDING)
class DeviceIntegrationTest {

    private val context: Context
        get() = ApplicationProvider.getApplicationContext()

    @Test
    fun t01_secretStoreHardwareKeystoreRoundTrip() {
        val store = SecretStore(context)
        try {
            val token = "mc_test_tok_android16_secret_987654"
            val wdPass = "wd_super_secret_pass_!@#$"
            store.saveServerUrl("https://memcard.example.local")
            store.saveApiToken(token)
            store.saveWebDavCredentials("https://dav.example.local", "memcard-android", wdPass)

            assertTrue(store.isPaired())
            assertEquals("https://memcard.example.local", store.getServerUrl())
            assertEquals(token, store.getApiToken())
            assertEquals("https://dav.example.local", store.getWebDavBaseUrl())
            assertEquals("memcard-android", store.getWebDavUsername())
            assertEquals(wdPass, store.getWebDavPassword())

            // Segredos nunca devem estar em texto puro no SharedPreferences
            val rawPrefs = context.getSharedPreferences("memcard_secrets_encrypted", Context.MODE_PRIVATE).all
            rawPrefs.values.forEach { value ->
                val s = value?.toString().orEmpty()
                assertFalse("ApiToken vazou em texto puro!", s.contains(token))
                assertFalse("Senha WebDAV vazou em texto puro!", s.contains(wdPass))
            }
        } finally {
            store.clearAll()
        }
    }

    @Test
    fun t02_roomMigrationV1ToV2PreservesDataAndWal() = runBlocking {
        val dbName = "test_mig_v1_v2.db"
        val dbFile = context.getDatabasePath(dbName)
        dbFile.parentFile?.mkdirs()
        if (dbFile.exists()) dbFile.delete()
        File("${dbFile.absolutePath}-wal").delete()
        File("${dbFile.absolutePath}-shm").delete()

        // Cria banco com schema exato da v1 (sem lastSyncedRemoteTag)
        val rawDb = SQLiteDatabase.openOrCreateDatabase(dbFile, null)
        try {
            rawDb.execSQL(
                """
                CREATE TABLE IF NOT EXISTS `monitored_games` (
                    `id` INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
                    `presetId` TEXT,
                    `title` TEXT NOT NULL,
                    `category` TEXT NOT NULL,
                    `packageName` TEXT,
                    `appUid` INTEGER,
                    `accessLayer` TEXT NOT NULL,
                    `rootPath` TEXT NOT NULL,
                    `safTreeUri` TEXT,
                    `includeGlobs` TEXT NOT NULL,
                    `excludeGlobs` TEXT NOT NULL,
                    `serverBucket` TEXT NOT NULL,
                    `remoteTargetPath` TEXT NOT NULL,
                    `remoteGameId` INTEGER,
                    `crossSaveMappingJson` TEXT,
                    `converterConfigJson` TEXT,
                    `syncMode` TEXT NOT NULL,
                    `conflictPolicy` TEXT NOT NULL,
                    `lastSyncedHash` TEXT,
                    `lastSyncedAt` INTEGER,
                    `lastKnownStatus` TEXT NOT NULL,
                    `enabled` INTEGER NOT NULL,
                    `syncStatesOptIn` INTEGER NOT NULL
                )
                """.trimIndent(),
            )
            rawDb.execSQL("CREATE INDEX IF NOT EXISTS `index_monitored_games_packageName` ON `monitored_games` (`packageName`)")
            rawDb.execSQL("CREATE INDEX IF NOT EXISTS `index_monitored_games_serverBucket` ON `monitored_games` (`serverBucket`)")
            rawDb.execSQL(
                """
                CREATE TABLE IF NOT EXISTS `tracked_files` (
                    `gameId` INTEGER NOT NULL,
                    `relPath` TEXT NOT NULL,
                    `sizeBytes` INTEGER NOT NULL,
                    `mtimeMs` INTEGER NOT NULL,
                    `lastSha256` TEXT NOT NULL,
                    PRIMARY KEY(`gameId`, `relPath`),
                    FOREIGN KEY(`gameId`) REFERENCES `monitored_games`(`id`) ON UPDATE NO ACTION ON DELETE CASCADE
                )
                """.trimIndent(),
            )
            rawDb.execSQL(
                """
                CREATE TABLE IF NOT EXISTS `sync_queue` (
                    `id` INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
                    `gameId` INTEGER NOT NULL,
                    `direction` TEXT NOT NULL,
                    `reason` TEXT NOT NULL,
                    `estimatedBytes` INTEGER NOT NULL,
                    `requiresShizuku` INTEGER NOT NULL,
                    `requiresWifi` INTEGER NOT NULL,
                    `retryCount` INTEGER NOT NULL,
                    `nextAttemptAt` INTEGER NOT NULL,
                    `createdAt` INTEGER NOT NULL,
                    FOREIGN KEY(`gameId`) REFERENCES `monitored_games`(`id`) ON UPDATE NO ACTION ON DELETE CASCADE
                )
                """.trimIndent(),
            )
            rawDb.execSQL("CREATE INDEX IF NOT EXISTS `index_sync_queue_gameId` ON `sync_queue` (`gameId`)")
            rawDb.execSQL("CREATE INDEX IF NOT EXISTS `index_sync_queue_nextAttemptAt` ON `sync_queue` (`nextAttemptAt`)")
            rawDb.execSQL(
                """
                CREATE TABLE IF NOT EXISTS `local_safety_backups` (
                    `id` INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
                    `gameId` INTEGER NOT NULL,
                    `createdAt` INTEGER NOT NULL,
                    `trigger` TEXT NOT NULL,
                    `archivePath` TEXT NOT NULL,
                    `sha256` TEXT NOT NULL,
                    `sizeBytes` INTEGER NOT NULL,
                    FOREIGN KEY(`gameId`) REFERENCES `monitored_games`(`id`) ON UPDATE NO ACTION ON DELETE CASCADE
                )
                """.trimIndent(),
            )
            rawDb.execSQL("CREATE INDEX IF NOT EXISTS `index_local_safety_backups_gameId_createdAt` ON `local_safety_backups` (`gameId`, `createdAt`)")
            rawDb.execSQL(
                """
                CREATE TABLE IF NOT EXISTS `cached_conflicts` (
                    `id` INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
                    `gameId` INTEGER NOT NULL,
                    `gameTitle` TEXT NOT NULL,
                    `localDeviceName` TEXT NOT NULL,
                    `localModifiedAtMs` INTEGER NOT NULL,
                    `localSizeBytes` INTEGER NOT NULL,
                    `localFileCount` Int NOT NULL,
                    `localSha256` TEXT NOT NULL,
                    `remoteDeviceName` TEXT NOT NULL,
                    `remotePath` TEXT NOT NULL,
                    `remoteModifiedAtMs` INTEGER NOT NULL,
                    `remoteSizeBytes` INTEGER NOT NULL,
                    `remoteFileCount` INTEGER NOT NULL,
                    `remoteSha256` TEXT NOT NULL,
                    `detectedAtMs` INTEGER NOT NULL,
                    `resolved` INTEGER NOT NULL,
                    FOREIGN KEY(`gameId`) REFERENCES `monitored_games`(`id`) ON UPDATE NO ACTION ON DELETE CASCADE
                )
                """.replace("Int NOT NULL", "INTEGER NOT NULL").trimIndent(),
            )
            rawDb.execSQL("CREATE INDEX IF NOT EXISTS `index_cached_conflicts_gameId` ON `cached_conflicts` (`gameId`)")
            rawDb.execSQL(
                """
                CREATE TABLE IF NOT EXISTS `sync_audit_log` (
                    `id` INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
                    `gameId` INTEGER,
                    `gameTitle` TEXT NOT NULL,
                    `action` TEXT NOT NULL,
                    `status` TEXT NOT NULL,
                    `detail` TEXT NOT NULL,
                    `bytesTransferred` INTEGER NOT NULL,
                    `durationMs` INTEGER NOT NULL,
                    `timestampMs` INTEGER NOT NULL
                )
                """.trimIndent(),
            )
            rawDb.execSQL("CREATE INDEX IF NOT EXISTS `index_sync_audit_log_timestampMs` ON `sync_audit_log` (`timestampMs`)")
            rawDb.execSQL(
                """
                INSERT INTO monitored_games (
                    title, category, accessLayer, rootPath, includeGlobs, excludeGlobs,
                    serverBucket, remoteTargetPath, syncMode, conflictPolicy, lastSyncedHash,
                    lastKnownStatus, enabled, syncStatesOptIn
                ) VALUES (
                    'Vampire Survivors', 'NATIVE', 'SHIZUKU', '/storage/emulated/0/Android/data/com.poncle.vampiresurvivors/files',
                    '*.sav', '*.tmp', 'android', 'android/Vampire Survivors', 'MANUAL', 'ask', 'abc123',
                    'SYNCED', 1, 0
                )
                """.trimIndent(),
            )
            rawDb.version = 1
        } finally {
            rawDb.close()
        }

        val migratedDb = Room.databaseBuilder(context, MemCardDatabase::class.java, dbName)
            .setJournalMode(androidx.room.RoomDatabase.JournalMode.WRITE_AHEAD_LOGGING)
            .addMigrations(MemCardDatabase.MIGRATION_1_2)
            .build()
        try {
            val games = migratedDb.monitoredGameDao().getAll()
            assertEquals(1, games.size)
            assertEquals("Vampire Survivors", games[0].title)
            assertEquals("abc123", games[0].lastSyncedHash)
            assertNull(games[0].lastSyncedRemoteTag)
        } finally {
            migratedDb.close()
            dbFile.delete()
            File("${dbFile.absolutePath}-wal").delete()
            File("${dbFile.absolutePath}-shm").delete()
        }
    }

    @Test
    fun t03_androidUserPathsDynamicResolution() {
        val uid = AndroidUserPaths.currentUserId()
        assertTrue(uid >= 0)
        assertTrue(AndroidUserPaths.publicStorageRoot().startsWith("/storage/emulated/"))
        assertEquals("SHIZUKU", AndroidUserPaths.inferRequiredLayer("/storage/emulated/0/Android/data/pkg/files"))
        assertEquals("ROOT", AndroidUserPaths.inferRequiredLayer("/data/user/0/pkg/files"))
        assertEquals("PUBLIC", AndroidUserPaths.inferRequiredLayer("/storage/emulated/0/RetroArch/saves"))
    }

    @Test
    fun t04_syncEngineThreeWayPushPullConflictAndRingBufferE2E() = runBlocking {
        data class StoredObj(val bytes: ByteArray, val etag: String, val mtimeMs: Long)

        val objects = ConcurrentHashMap<String, StoredObj>()
        val etagSeq = AtomicInteger(1)
        val putCount = AtomicInteger(0)
        val httpDateFmt = SimpleDateFormat("EEE, dd MMM yyyy HH:mm:ss zzz", Locale.US).apply {
            timeZone = TimeZone.getTimeZone("GMT")
        }

        val server = MockWebServer()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val rawPath = request.path.orEmpty().substringBefore('?')
                val path = java.net.URLDecoder.decode(rawPath, "UTF-8").trim('/')
                return when (request.method) {
                    "MKCOL" -> MockResponse().setResponseCode(201)
                    "PUT" -> {
                        val bytes = request.body.readByteArray()
                        val etag = "etag-${etagSeq.getAndIncrement()}"
                        val now = System.currentTimeMillis() + etagSeq.get() * 2_000L
                        objects[path] = StoredObj(bytes, etag, now)
                        putCount.incrementAndGet()
                        MockResponse().setResponseCode(201).addHeader("ETag", "\"$etag\"")
                    }
                    "PROPFIND" -> {
                        val prefix = if (path.isEmpty()) "" else "$path/"
                        val matching = objects.entries.filter { it.key.startsWith(prefix) }
                        val itemsXml = matching.joinToString("\n") { (k, obj) ->
                            val encodedHref = k.replace(" ", "%20")
                            """
                            <D:response>
                              <D:href>/$encodedHref</D:href>
                              <D:propstat>
                                <D:prop>
                                  <D:getcontentlength>${obj.bytes.size}</D:getcontentlength>
                                  <D:getlastmodified>${httpDateFmt.format(Date(obj.mtimeMs))}</D:getlastmodified>
                                  <D:getetag>"${obj.etag}"</D:getetag>
                                </D:prop>
                                <D:status>HTTP/1.1 200 OK</D:status>
                              </D:propstat>
                            </D:response>
                            """.trimIndent()
                        }
                        val xml = """<?xml version="1.0" encoding="utf-8"?><D:multistatus xmlns:D="DAV:">$itemsXml</D:multistatus>"""
                        MockResponse().setResponseCode(207).setBody(xml)
                    }
                    "GET" -> {
                        val obj = objects[path] ?: return MockResponse().setResponseCode(404)
                        MockResponse()
                            .setResponseCode(200)
                            .addHeader("ETag", "\"${obj.etag}\"")
                            .setBody(Buffer().write(obj.bytes))
                    }
                    else -> MockResponse().setResponseCode(405)
                }
            }
        }
        server.start()

        val testRoot = File(context.cacheDir, "e2e_sync_${System.currentTimeMillis()}").apply { mkdirs() }
        val backupDir = File(context.cacheDir, "e2e_backups_${System.currentTimeMillis()}").apply { mkdirs() }
        val saveFile = File(testRoot, "slot1.sav")
        val saveV1 = ByteArray(1024) { idx -> ((idx * 17 + 3) and 0xFF).toByte() }
        val saveV2 = ByteArray(1024) { idx -> ((idx * 31 + 9) and 0xFF).toByte() }
        val saveV3Local = ByteArray(1024) { idx -> ((idx * 43 + 5) and 0xFF).toByte() }
        val saveV3Remote = ByteArray(1024) { idx -> ((idx * 59 + 1) and 0xFF).toByte() }
        saveFile.writeBytes(saveV1)

        val db = Room.inMemoryDatabaseBuilder(context, MemCardDatabase::class.java).build()
        val secretStore = SecretStore(context)
        val bridge = ShizukuBridge(context)
        val router = StorageProviderRouter(
            publicProvider = PublicFileProvider(),
            safProvider = SafDocumentProvider(context),
            shizukuProvider = ShizukuStorageProvider(bridge),
            rootProvider = RootStorageProvider(bridge),
        )
        val engine = SyncEngine(
            context = context,
            db = db,
            secretStore = secretStore,
            router = router,
            ringBuffer = SafetyRingBuffer(backupDir),
        )

        try {
            val baseUrl = server.url("/").toString().trimEnd('/')
            secretStore.saveServerUrl(baseUrl)
            secretStore.saveApiToken("dummy-tok")
            secretStore.saveWebDavCredentials(baseUrl, "user", "pass")
            secretStore.saveDeviceName("SM-G781B")
            secretStore.saveDeviceSlug("sm-g781b")

            val gameId = db.monitoredGameDao().insert(
                MonitoredGameEntity(
                    title = "E2E Test Game",
                    category = "NATIVE",
                    accessLayer = "PUBLIC",
                    rootPath = testRoot.absolutePath,
                    includeGlobs = "*.sav",
                    excludeGlobs = "*.tmp",
                    serverBucket = "android",
                    remoteTargetPath = "android/E2E Test Game",
                    conflictPolicy = "ask",
                ),
            )

            // (a) Push inicial
            var game = db.monitoredGameDao().getById(gameId)!!
            val pushRes = engine.syncGame(game)
            assertTrue("Push inicial falhou: ${pushRes.message}", pushRes.success)
            assertEquals("push", pushRes.action)
            assertEquals(1, putCount.get())

            game = db.monitoredGameDao().getById(gameId)!!
            assertNotNull(game.lastSyncedHash)
            assertNotNull(game.lastSyncedRemoteTag)
            assertEquals(1, db.trackedFileDao().getForGame(gameId).size)

            // (b) Sync imediato seguinte -> UpToDate sem novo PUT
            val noopRes = engine.syncGame(game)
            assertTrue(noopRes.success)
            assertEquals("synced", noopRes.action)
            assertEquals(1, putCount.get())

            // (c) Remoto avança -> Pull cria backup local (slot 1/5) e atualiza arquivo
            val remoteV2Zip = zipSingleFile("slot1.sav", saveV2)
            val v2Etag = "etag-${etagSeq.getAndIncrement()}"
            objects["android/E2E Test Game/PC - desktop - 20261229T120000Z.zip"] =
                StoredObj(remoteV2Zip, v2Etag, System.currentTimeMillis() + 10_000L)

            game = db.monitoredGameDao().getById(gameId)!!
            val pullRes = engine.syncGame(game)
            assertTrue("Pull falhou: ${pullRes.message}", pullRes.success)
            assertEquals("pull", pullRes.action)
            assertArrayEquals(saveV2, saveFile.readBytes())
            val backupsAfterPull = db.localSafetyBackupDao().getForGame(gameId)
            assertEquals(1, backupsAfterPull.size)

            // (d) Ambos avançam -> Conflito real deduplicado, local preservado intacto
            saveFile.writeBytes(saveV3Local)
            val remoteV3Zip = zipSingleFile("slot1.sav", saveV3Remote)
            val v3Etag = "etag-${etagSeq.getAndIncrement()}"
            objects["android/E2E Test Game/PC - desktop - 20261229T120500Z.zip"] =
                StoredObj(remoteV3Zip, v3Etag, System.currentTimeMillis() + 20_000L)

            game = db.monitoredGameDao().getById(gameId)!!
            val conflict1 = engine.syncGame(game)
            assertTrue(conflict1.conflictOpened)
            assertArrayEquals(saveV3Local, saveFile.readBytes())
            assertEquals(1, db.cachedConflictDao().getOpen().size)

            // Repetir sync não deve duplicar o registro de conflito aberto
            val conflict2 = engine.syncGame(db.monitoredGameDao().getById(gameId)!!)
            assertTrue(conflict2.conflictOpened)
            assertEquals(1, db.cachedConflictDao().getOpen().size)

            // (e) Resolver mantendo local -> Push e fecha conflito
            val openConflict = db.cachedConflictDao().getOpen().first()
            val resolveRes = engine.resolveConflict(openConflict, ConflictResolutionAction.KeepLocal)
            assertTrue(resolveRes.success)
            assertEquals(0, db.cachedConflictDao().getOpen().size)
            assertEquals(2, putCount.get())

            // (f) Restaurar backup local offline -> volta exatamente para saveV1
            val restoreRes = engine.restoreLocalBackup(db.monitoredGameDao().getById(gameId)!!, backupsAfterPull.first())
            assertTrue(restoreRes.success)
            assertArrayEquals(saveV1, saveFile.readBytes())
        } finally {
            secretStore.clearAll()
            db.close()
            server.shutdown()
            testRoot.deleteRecursively()
            backupDir.deleteRecursively()
        }
    }

    @Test
    fun t05_largeFile12MbStreamingThroughPrivilegedPfdPipe() {
        val totalBytes = 12 * 1024 * 1024 // 12 MB (> 10 MB e >> 1 MB Binder buffer)
        assertTrue(NetworkPolicy.requiresWifi(totalBytes.toLong(), wifiOnlyAlways = false))

        val dir = File(context.cacheDir, "pfd_stream_${System.currentTimeMillis()}").apply { mkdirs() }
        val targetFile = File(dir, "big_save.bin")
        val tmpSuffix = ".memcard-tmp.test"
        val tmpPath = "${targetFile.absolutePath}$tmpSuffix"
        val svc = PrivilegedUserService()
        try {
            val writeDigest = MessageDigest.getInstance("SHA-256")
            val writePfd = svc.openWriteAtomicPipe(targetFile.absolutePath, tmpSuffix, preserveOwner = false)
            ParcelFileDescriptor.AutoCloseOutputStream(writePfd).use { output ->
                val chunk = ByteArray(64 * 1024)
                var written = 0
                while (written < totalBytes) {
                    val step = minOf(chunk.size, totalBytes - written)
                    for (i in 0 until step) {
                        chunk[i] = ((written + i) * 31 + 7).toByte()
                    }
                    output.write(chunk, 0, step)
                    writeDigest.update(chunk, 0, step)
                    written += step
                }
                output.flush()
            }
            val expectedSha = writeDigest.digest().joinToString("") { "%02x".format(it) }
            assertTrue("commitAtomicWrite falhou", svc.commitAtomicWrite(tmpPath, targetFile.absolutePath, false))
            assertEquals(totalBytes.toLong(), targetFile.length())

            val readDigest = MessageDigest.getInstance("SHA-256")
            var totalRead = 0L
            val readPfd = svc.openReadPipe(targetFile.absolutePath)
            ParcelFileDescriptor.AutoCloseInputStream(readPfd).use { input ->
                val buf = ByteArray(64 * 1024)
                while (true) {
                    val n = input.read(buf)
                    if (n <= 0) break
                    readDigest.update(buf, 0, n)
                    totalRead += n
                }
                readPfd.checkError()
            }
            val readSha = readDigest.digest().joinToString("") { "%02x".format(it) }
            assertEquals(totalBytes.toLong(), totalRead)
            assertEquals(expectedSha, readSha)
        } finally {
            // Nunca chamar svc.destroy() pois executa exitProcess(0)
            dir.deleteRecursively()
        }
    }

    @Test
    fun t06_rootLayerGracefulDenialOnNonRootedDevice() = runBlocking {
        val bridge = ShizukuBridge(context)
        val rootProvider = RootStorageProvider(bridge)
        assertFalse("Dispositivo não-rooteado não deveria reportar Root disponível", rootProvider.isAvailable())
        assertFalse(rootProvider.exists("/data/user/0/com.android.settings"))

        val db = Room.inMemoryDatabaseBuilder(context, MemCardDatabase::class.java).build()
        val secretStore = SecretStore(context)
        val router = StorageProviderRouter(
            publicProvider = PublicFileProvider(),
            safProvider = SafDocumentProvider(context),
            shizukuProvider = ShizukuStorageProvider(bridge),
            rootProvider = rootProvider,
        )
        val engine = SyncEngine(context, db, secretStore, router)
        try {
            val id = db.monitoredGameDao().insert(
                MonitoredGameEntity(
                    title = "Root Only Game",
                    category = "NATIVE",
                    accessLayer = "ROOT",
                    rootPath = "/data/user/0/com.example.rootonly/files",
                    remoteTargetPath = "android/Root Only Game",
                ),
            )
            val game = db.monitoredGameDao().getById(id)!!
            val res = engine.syncGame(game)
            assertFalse(res.success)
            assertEquals("blocked", res.action)
            assertEquals("Requer Root (UID 0).", res.message)
            assertEquals(SyncStateBadge.BLOCKED_ROOT.name, db.monitoredGameDao().getById(id)!!.lastKnownStatus)
        } finally {
            db.close()
        }
    }

    @Test
    fun t07_workManagerPeriodicReconcileScheduled() {
        PeriodicReconcileWorker.schedule(context, intervalHours = 6L)
        val infos = WorkManager.getInstance(context)
            .getWorkInfosForUniqueWork("memcard_periodic_reconcile")
            .get()
        assertTrue("PeriodicReconcileWorker deveria estar agendado", infos.isNotEmpty())
    }

    @Test
    fun t08_appUpdaterSha256VerificationPassesAndRejectsTampered() = runBlocking {
        val payload = "memcard-fake-apk-bytes-v1.2.1".toByteArray(Charsets.UTF_8)
        val validSha = MessageDigest.getInstance("SHA-256").digest(payload).joinToString("") { "%02x".format(it) }
        val wrongSha = "0".repeat(64)

        val server = MockWebServer()
        server.enqueue(MockResponse().setResponseCode(200).setBody(Buffer().write(payload)))
        server.enqueue(MockResponse().setResponseCode(200).setBody(Buffer().write(payload)))
        server.start()

        val updatesDir = File(context.cacheDir, "upd_test_${System.currentTimeMillis()}").apply { mkdirs() }
        try {
            val srv = server.url("/").toString().trimEnd('/')
            val updater = AppUpdater(
                apiClient = MemCardApiClient(),
                secretStore = null,
                updatesDir = updatesDir,
                serverUrlOverride = srv,
                apiTokenOverride = "tok",
            )
            val good = updater.downloadAndVerify(
                MobileReleaseInfo(true, "1.2.1", "memcard.apk", payload.size.toLong(), "29 B", validSha, "/api/v1/releases/mobile-apk/download/", "local"),
            )
            assertTrue("Download válido deveria passar SHA-256", good is UpdateDownloadResult.Verified)
            assertTrue((good as UpdateDownloadResult.Verified).apkFile.exists())

            val bad = updater.downloadAndVerify(
                MobileReleaseInfo(true, "1.2.2", "memcard.apk", payload.size.toLong(), "29 B", wrongSha, "/api/v1/releases/mobile-apk/download/", "local"),
            )
            assertTrue("Download adulterado deveria ser rejeitado", bad is UpdateDownloadResult.Failed)
            assertFalse(File(updatesDir, "memcard-update-1.2.2.apk").exists())
        } finally {
            server.shutdown()
            updatesDir.deleteRecursively()
        }
    }

    private fun zipSingleFile(name: String, content: ByteArray): ByteArray {
        val baos = ByteArrayOutputStream()
        ZipOutputStream(baos).use { zos ->
            zos.putNextEntry(ZipEntry(name))
            zos.write(content)
            zos.closeEntry()
        }
        return baos.toByteArray()
    }
}
