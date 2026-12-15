package dev.memcard.app.sync

import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import dev.memcard.app.data.SecureStore
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/**
 * Monitor opcional estilo Steam Cloud no Android (desligado por padrão).
 * Eficiência energética: suspende 100% quando a tela apaga (`ACTION_SCREEN_OFF`)
 * e retoma apenas com a tela ligada (`ACTION_SCREEN_ON`), sem wake-lock contínuo.
 */
class AppLaunchMonitor(
    private val context: Context,
    private val scope: CoroutineScope,
) {
    private var screenOn = true
    private var pollJob: Job? = null
    private var activeTrackedPackage: String? = null

    private val screenReceiver = object : BroadcastReceiver() {
        override fun onReceive(ctx: Context?, intent: Intent?) {
            when (intent?.action) {
                Intent.ACTION_SCREEN_OFF -> {
                    screenOn = false
                    pollJob?.cancel()
                    pollJob = null
                }
                Intent.ACTION_SCREEN_ON -> {
                    screenOn = true
                    startPollingIfEnabled()
                }
            }
        }
    }

    fun start() {
        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_ON)
            addAction(Intent.ACTION_SCREEN_OFF)
        }
        context.registerReceiver(screenReceiver, filter)
        startPollingIfEnabled()
    }

    fun stop() {
        pollJob?.cancel()
        pollJob = null
        runCatching { context.unregisterReceiver(screenReceiver) }
    }

    private fun startPollingIfEnabled() {
        val store = SecureStore(context)
        if (!screenOn || !store.isAutoAppTriggerEnabled()) return
        if (pollJob?.isActive == true) return

        pollJob = scope.launch(Dispatchers.IO) {
            while (isActive && screenOn && store.isAutoAppTriggerEnabled()) {
                val tracked = store.loadMonitoredPackages()
                if (tracked.isNotEmpty()) {
                    val fg = detectForegroundPackage()
                    if (fg != null && fg in tracked && activeTrackedPackage != fg) {
                        // Jogo abriu -> pull pré-jogo
                        activeTrackedPackage = fg
                        MemCardSyncWorker.enqueueNow(context)
                    } else if (activeTrackedPackage != null && fg != null && fg != activeTrackedPackage) {
                        // Jogo fechou -> push pós-jogo
                        activeTrackedPackage = null
                        MemCardSyncWorker.enqueueNow(context)
                    }
                }
                delay(4000L)
            }
        }
    }

    private fun detectForegroundPackage(): String? {
        val usm = context.getSystemService(Context.USAGE_STATS_SERVICE) as? UsageStatsManager
            ?: return null
        val end = System.currentTimeMillis()
        val events = usm.queryEvents(end - 10_000L, end)
        val ev = UsageEvents.Event()
        var lastPkg: String? = null
        while (events.hasNextEvent()) {
            events.getNextEvent(ev)
            if (ev.eventType == UsageEvents.Event.ACTIVITY_RESUMED) {
                lastPkg = ev.packageName
            }
        }
        return lastPkg
    }
}
