package com.memcard.android.automation

import android.content.Context
import android.content.Intent
import com.memcard.android.data.db.MemCardDatabase
import com.memcard.android.shizuku.IMemCardSessionCallback
import com.memcard.android.shizuku.ShizukuBridge
import com.memcard.android.sync.SyncEngine
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.util.concurrent.ConcurrentHashMap

/**
 * Máquina de estados orientada a eventos (IUidObserver via Shizuku).
 * - Jogo aberto: apenas checagem leve de metadados; ZERO escrita em disco durante gameplay.
 * - Jogo fechado: debounce 8–10s -> DataSyncForegroundService curto para Push seguro.
 */
class SessionSyncCoordinator(
    private val context: Context,
    private val db: MemCardDatabase,
    private val bridge: ShizukuBridge,
    private val syncEngine: SyncEngine,
    private val notifications: NotificationHelper,
) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val pendingPushJobs = ConcurrentHashMap<String, Job>()

    val callback: IMemCardSessionCallback = object : IMemCardSessionCallback.Stub() {
        override fun onGameForeground(uid: Int, packageName: String) {
            syncEngine.setSessionActive(packageName, true)
            pendingPushJobs.remove(packageName)?.cancel()
            scope.launch {
                for (game in db.monitoredGameDao().findByPackage(packageName)) {
                    val newer = syncEngine.checkRemoteHasNewer(game) ?: continue
                    notifications.notifyGameHasNewerSave(game.id, game.title, packageName, newer.sourceDevice)
                }
            }
        }

        override fun onGameBackgroundOrGone(uid: Int, packageName: String) {
            pendingPushJobs.remove(packageName)?.cancel()
            syncEngine.setSessionActive(packageName, false)
            val job = scope.launch {
                delay(POST_EXIT_DEBOUNCE_MS)
                for (game in db.monitoredGameDao().findByPackage(packageName)) {
                    try {
                        DataSyncForegroundService.startSyncGame(context, game.id, "Verificando save de ${game.title}…")
                    } catch (e: IllegalStateException) {
                        syncEngine.deferSession(game)
                    }
                }
            }
            pendingPushJobs[packageName] = job
        }
    }

    fun syncWatchedUids(enabled: Boolean) {
        scope.launch {
            if (!enabled || !bridge.isShizukuActive()) {
                bridge.updateWatchedUids(intArrayOf(), emptyArray(), false)
                return@launch
            }
            val games = db.monitoredGameDao().getAutoWatchedGames()
                .filter { it.appUid != null && !it.packageName.isNullOrBlank() }
                .distinctBy { it.packageName }
            val uids = games.mapNotNull { it.appUid }.toIntArray()
            val pkgs = games.mapNotNull { it.packageName }.toTypedArray()
            bridge.setSessionCallback(callback)
            bridge.updateWatchedUids(uids, pkgs, uids.isNotEmpty())
        }
    }

    fun forceStopPullAndRelaunch(gameId: Long, packageName: String) {
        scope.launch {
            val game = db.monitoredGameDao().getById(gameId) ?: return@launch
            if (game.packageName != packageName || runCatching { bridge.service?.forceStopPackage(packageName) }.getOrNull() != true) return@launch
            delay(600L)
            pendingPushJobs.remove(packageName)?.cancel()
            syncEngine.setSessionActive(packageName, false)
            val result = syncEngine.syncGame(game)
            if (!result.success) {
                if (result.conflictOpened) notifications.notifyConflict(game.id, game.title)
                return@launch
            }
            val launch = context.packageManager.getLaunchIntentForPackage(packageName)
            if (launch != null) {
                launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                context.startActivity(launch)
            }
        }
    }

    companion object {
        const val POST_EXIT_DEBOUNCE_MS = 9_000L
    }
}
