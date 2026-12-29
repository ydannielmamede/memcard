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
 * Encerra imediatamente após concluir (sem notificação persistente 24/7 por padrão).
 */
class DataSyncForegroundService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val app = application as MemCardApp
        val gameId = intent?.getLongExtra(EXTRA_GAME_ID, -1L) ?: -1L
        val direction = intent?.getStringExtra(EXTRA_DIRECTION)
        val label = intent?.getStringExtra(EXTRA_LABEL) ?: "Sincronizando saves…"
        val notif = app.notificationHelper.buildShortSyncNotification(label)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NotificationHelper.NOTIF_FOREGROUND_SYNC,
                notif,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC,
            )
        } else {
            startForeground(NotificationHelper.NOTIF_FOREGROUND_SYNC, notif)
        }

        scope.launch {
            runCatching {
                if (gameId > 0L) {
                    val game = app.database.monitoredGameDao().getById(gameId)
                    if (game != null) {
                        val res = app.syncEngine.syncGame(game, forceDirection = direction)
                        if (res.conflictOpened) app.notificationHelper.notifyConflict(game.id, game.title)
                    }
                } else {
                    val games = app.database.monitoredGameDao().getAll().filter { it.enabled }
                    for (game in games) {
                        val res = app.syncEngine.syncGame(game)
                        if (res.conflictOpened) app.notificationHelper.notifyConflict(game.id, game.title)
                    }
                }
            }
            MemCardSyncWidgetProvider.requestRefresh(applicationContext)
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf(startId)
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        const val EXTRA_GAME_ID = "game_id"
        const val EXTRA_DIRECTION = "direction"
        const val EXTRA_LABEL = "label"

        fun startSyncGame(context: Context, gameId: Long, label: String, direction: String? = null) {
            val intent = Intent(context, DataSyncForegroundService::class.java).apply {
                putExtra(EXTRA_GAME_ID, gameId)
                putExtra(EXTRA_LABEL, label)
                if (direction != null) putExtra(EXTRA_DIRECTION, direction)
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }

        fun startSyncAll(context: Context) {
            val intent = Intent(context, DataSyncForegroundService::class.java).apply {
                putExtra(EXTRA_LABEL, "Sincronizando todos os jogos…")
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }
    }
}
