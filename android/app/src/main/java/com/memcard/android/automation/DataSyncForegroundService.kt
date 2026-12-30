package com.memcard.android.automation

import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import com.memcard.android.MemCardApp
import com.memcard.android.widget.MemCardSyncWidgetProvider
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

/**
 * ForegroundService dataSync curto (2–5s) executado apenas durante a transferência.
 * Também suporta o toggle opcional de serviço visível para OEMs agressivos.
 */
class DataSyncForegroundService : Service() {
    private var pending = 0
    private var latestStart = 0
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val app = application as MemCardApp
        val action = intent?.action

        if (action == ACTION_STOP_PERSISTENT_MONITOR) {
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return START_NOT_STICKY
        }

        if (action == ACTION_START_PERSISTENT_MONITOR) {
            startForegroundCompat(
                app.notificationHelper.buildShortSyncNotification("Monitoramento OEM ativo"),
            )
            return START_STICKY
        }

        val gameId = intent?.getLongExtra(EXTRA_GAME_ID, -1L) ?: -1L
        val direction = intent?.getStringExtra(EXTRA_DIRECTION)
        val label = intent?.getStringExtra(EXTRA_LABEL) ?: "Sincronizando saves…"
        val notif = app.notificationHelper.buildShortSyncNotification(label)
        startForegroundCompat(notif)

        pending++
        latestStart = startId
        scope.launch {
            runCatching {
                when {
                    action == ACTION_DRAIN_QUEUE -> {
                        val due = app.database.syncQueueDao().getDue(System.currentTimeMillis())
                        for (item in due) {
                            if (item.requiresShizuku && !app.shizukuBridge.isShizukuActive()) continue
                            val game = app.database.monitoredGameDao().getById(item.gameId)
                            if (game == null) {
                                app.database.syncQueueDao().remove(item)
                                continue
                            }
                            val res = app.syncEngine.syncGame(
                                game = game,
                                isManualTrigger = false,
                            )
                            if (res.conflictOpened) app.notificationHelper.notifyConflict(game.id, game.title)
                        }
                    }
                    gameId > 0L -> {
                        val game = app.database.monitoredGameDao().getById(gameId)
                        if (game != null) {
                            val res = app.syncEngine.syncGame(
                                game = game,
                                forceDirection = direction,
                                isManualTrigger = intent?.getBooleanExtra(EXTRA_IS_MANUAL, true) ?: true,
                            )
                            if (res.conflictOpened) app.notificationHelper.notifyConflict(game.id, game.title)
                        }
                    }
                    else -> {
                        val games = app.database.monitoredGameDao().getAll().filter { it.enabled }
                        for (game in games) {
                            val res = app.syncEngine.syncGame(game, isManualTrigger = true)
                            if (res.conflictOpened) app.notificationHelper.notifyConflict(game.id, game.title)
                        }
                    }
                }
            }
            scope.launch(Dispatchers.Main) { finishTransfer(app) }
        }
        return if (app.settingsPrefs.persistentOemService.value) START_STICKY else START_NOT_STICKY
    }

    private fun finishTransfer(app: MemCardApp) {
        if (--pending > 0) return
        MemCardSyncWidgetProvider.requestRefresh(applicationContext)
        if (app.settingsPrefs.persistentOemService.value) {
            startForegroundCompat(
                app.notificationHelper.buildShortSyncNotification("Monitoramento OEM ativo"),
            )
        } else {
            if (stopSelfResult(latestStart)) stopForeground(STOP_FOREGROUND_REMOVE)
        }
    }

    private fun startForegroundCompat(notif: android.app.Notification) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NotificationHelper.NOTIF_FOREGROUND_SYNC,
                notif,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC,
            )
        } else {
            startForeground(NotificationHelper.NOTIF_FOREGROUND_SYNC, notif)
        }
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        const val EXTRA_GAME_ID = "game_id"
        const val EXTRA_DIRECTION = "direction"
        const val EXTRA_LABEL = "label"
        const val EXTRA_IS_MANUAL = "is_manual"

        const val ACTION_DRAIN_QUEUE = "com.memcard.android.action.DRAIN_QUEUE"
        const val ACTION_START_PERSISTENT_MONITOR = "com.memcard.android.action.START_PERSISTENT_MONITOR"
        const val ACTION_STOP_PERSISTENT_MONITOR = "com.memcard.android.action.STOP_PERSISTENT_MONITOR"

        private fun dispatch(context: Context, intent: Intent) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }

        fun startSyncGame(
            context: Context,
            gameId: Long,
            label: String,
            direction: String? = null,
            isManualTrigger: Boolean = false,
        ) {
            val intent = Intent(context, DataSyncForegroundService::class.java).apply {
                putExtra(EXTRA_GAME_ID, gameId)
                putExtra(EXTRA_LABEL, label)
                putExtra(EXTRA_IS_MANUAL, isManualTrigger)
                if (direction != null) putExtra(EXTRA_DIRECTION, direction)
            }
            dispatch(context, intent)
        }

        fun startSyncAll(context: Context) {
            val intent = Intent(context, DataSyncForegroundService::class.java).apply {
                putExtra(EXTRA_LABEL, "Sincronizando todos os jogos…")
                putExtra(EXTRA_IS_MANUAL, true)
            }
            dispatch(context, intent)
        }

        fun startDrainQueue(context: Context) {
            val intent = Intent(context, DataSyncForegroundService::class.java).apply {
                action = ACTION_DRAIN_QUEUE
                putExtra(EXTRA_LABEL, "Processando fila pendente…")
                putExtra(EXTRA_IS_MANUAL, false)
            }
            dispatch(context, intent)
        }

        fun startPersistentMonitor(context: Context) {
            val intent = Intent(context, DataSyncForegroundService::class.java).apply {
                action = ACTION_START_PERSISTENT_MONITOR
            }
            dispatch(context, intent)
        }

        fun stopPersistentMonitor(context: Context) {
            val intent = Intent(context, DataSyncForegroundService::class.java).apply {
                action = ACTION_STOP_PERSISTENT_MONITOR
            }
            runCatching { context.stopService(intent) }
        }
    }
}
