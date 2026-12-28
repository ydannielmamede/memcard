package com.memcard.android.automation

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.memcard.android.MemCardApp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

class BootCompletedReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        val app = context.applicationContext as MemCardApp
        PeriodicReconcileWorker.schedule(context)
        CoroutineScope(Dispatchers.IO).launch {
            val layer2 = app.database.monitoredGameDao().getAll().count { it.enabled && it.accessLayer == "SHIZUKU" }
            if (layer2 > 0 && !app.shizukuBridge.isShizukuActive()) {
                app.notificationHelper.notifyShizukuOfflineOncePerBoot(layer2)
            }
        }
    }
}
