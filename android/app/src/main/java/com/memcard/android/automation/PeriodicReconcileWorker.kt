package com.memcard.android.automation

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.PowerManager
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.memcard.android.MemCardApp
import com.memcard.android.domain.policy.NetworkPolicy
import java.util.concurrent.TimeUnit

class PeriodicReconcileWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val app = applicationContext as MemCardApp
        if (!app.secretStore.isPaired()) return Result.success()

        val pm = applicationContext.getSystemService(Context.POWER_SERVICE) as PowerManager
        if (pm.isPowerSaveMode) return Result.success() // Respeita Economia de Bateria

        val cm = applicationContext.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val active = cm.activeNetwork ?: return Result.retry()
        val caps = cm.getNetworkCapabilities(active) ?: return Result.retry()
        val isUnmetered = caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED)
        val wifiOnlyAlways = app.settingsPrefs.isWifiOnlyAlways()

        val games = app.database.monitoredGameDao().getAll().filter { it.enabled && it.syncMode == "AUTO" }
        val layer2Pending = games.count { it.accessLayer == "SHIZUKU" }
        if (layer2Pending > 0 && !app.shizukuBridge.isShizukuActive()) {
            app.notificationHelper.notifyShizukuOfflineOncePerBoot(layer2Pending)
        }

        // Processa jogos respeitando política de 10 MB e disponibilidade do Shizuku
        val dueQueue = app.database.syncQueueDao().getDue(System.currentTimeMillis())
        for (item in dueQueue) {
            if (item.requiresShizuku && !app.shizukuBridge.isShizukuActive()) continue
            if (!NetworkPolicy.canSyncNow(
                    estimatedBytes = item.estimatedBytes,
                    isConnected = true,
                    isUnmeteredWifi = isUnmetered,
                    wifiOnlyAlways = wifiOnlyAlways,
                    isPowerSaveMode = false,
                    isManualTrigger = false,
                )
            ) {
                continue
            }
            val game = app.database.monitoredGameDao().getById(item.gameId)
            if (game == null || !game.enabled || game.syncMode != "AUTO") {
                app.database.syncQueueDao().remove(item)
                continue
            }
            val outcome = app.syncEngine.syncGame(
                game = game,
                isManualTrigger = false,
            )
            if (outcome.success || outcome.conflictOpened) {
                app.database.syncQueueDao().remove(item)
                if (outcome.conflictOpened) app.notificationHelper.notifyConflict(game.id, game.title)
            }
        }

        // Reconciliação leve de jogos públicos (Camada 1)
        val queued = dueQueue.mapTo(mutableSetOf()) { it.gameId }
        for (game in games.filter { it.id !in queued && it.accessLayer in setOf("PUBLIC", "SAF") }) {
            if (wifiOnlyAlways && !isUnmetered) break
            val outcome = app.syncEngine.syncGame(game, isManualTrigger = false)
            if (outcome.conflictOpened) app.notificationHelper.notifyConflict(game.id, game.title)
        }

        return Result.success()
    }

    companion object {
        private const val WORK_NAME = "memcard_periodic_reconcile"

        fun schedule(context: Context, intervalHours: Long = 6L) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .setRequiresBatteryNotLow(true)
                .build()
            val req = PeriodicWorkRequestBuilder<PeriodicReconcileWorker>(intervalHours, TimeUnit.HOURS)
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(
                WORK_NAME,
                ExistingPeriodicWorkPolicy.KEEP,
                req,
            )
        }
    }
}
