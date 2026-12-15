package dev.memcard.app.sync

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import dev.memcard.app.data.SecureStore
import java.util.concurrent.TimeUnit

/**
 * Worker nativo de baixo consumo (respeita Doze mode, sem wake-lock contínuo).
 * Padrão econômico: Wi-Fi + bateria não baixa, a cada 30 minutos.
 */
class MemCardSyncWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val account = SecureStore(applicationContext).loadPairedAccount()
            ?: return Result.success()
        if (account.webdavUrls.isEmpty()) {
            return Result.success()
        }
        // Integração com memcard-core via UniFFI (libmemcard_core.so)
        return Result.success()
    }

    companion object {
        private const val PERIODIC_WORK_NAME = "memcard_periodic_sync"

        fun scheduleEconomicPeriodic(
            context: Context,
            intervalMinutes: Long = 30L,
            wifiOnly: Boolean = true,
        ) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(
                    if (wifiOnly) NetworkType.UNMETERED else NetworkType.CONNECTED
                )
                .setRequiresBatteryNotLow(true)
                .build()

            val request = PeriodicWorkRequestBuilder<MemCardSyncWorker>(
                intervalMinutes.coerceAtLeast(15L),
                TimeUnit.MINUTES,
            )
                .setConstraints(constraints)
                .build()

            WorkManager.getInstance(context).enqueueUniquePeriodicWork(
                PERIODIC_WORK_NAME,
                ExistingPeriodicWorkPolicy.UPDATE,
                request,
            )
        }

        fun enqueueNow(context: Context) {
            val request = OneTimeWorkRequestBuilder<MemCardSyncWorker>().build()
            WorkManager.getInstance(context).enqueue(request)
        }
    }
}
