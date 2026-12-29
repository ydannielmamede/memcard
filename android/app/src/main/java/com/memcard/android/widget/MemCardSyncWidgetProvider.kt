package com.memcard.android.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.widget.RemoteViews
import com.memcard.android.MainActivity
import com.memcard.android.R
import com.memcard.android.automation.DataSyncForegroundService
import com.memcard.android.data.db.MemCardDatabase
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Widget de tela inicial MemCard (Obsidian + Electric Lime).
 * Zero polling (updatePeriodMillis=0): atualiza apenas após syncs ou toque manual.
 */
class MemCardSyncWidgetProvider : AppWidgetProvider() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == ACTION_WIDGET_SYNC_NOW) {
            val manager = AppWidgetManager.getInstance(context)
            val ids = manager.getAppWidgetIds(ComponentName(context, MemCardSyncWidgetProvider::class.java))
            if (ids.isNotEmpty()) {
                val views = buildViews(context, statusText = "Sincronizando…", hasConflict = false)
                manager.updateAppWidget(ids, views)
            }
            DataSyncForegroundService.startSyncAll(context)
            return
        }
        super.onReceive(context, intent)
    }

    override fun onUpdate(
        context: Context,
        appWidgetManager: AppWidgetManager,
        appWidgetIds: IntArray,
    ) {
        if (appWidgetIds.isEmpty()) return
        val pendingResult = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                val db = MemCardDatabase.getInstance(context)
                val games = db.monitoredGameDao().getAll()
                val conflicts = db.cachedConflictDao().getOpen()
                val latest = db.syncAuditLogDao().getLatest()

                val statusText = when {
                    conflicts.isNotEmpty() -> "${conflicts.size} conflito(s) aberto(s)"
                    games.isEmpty() -> "Nenhum jogo monitorado"
                    latest != null -> {
                        val time = SimpleDateFormat("HH:mm", Locale("pt", "BR"))
                            .format(Date(latest.timestampMs))
                        "${games.size} jogo(s) · último $time"
                    }
                    else -> "${games.size} jogo(s) monitorado(s)"
                }

                val views = buildViews(
                    context = context,
                    statusText = statusText,
                    hasConflict = conflicts.isNotEmpty(),
                )
                appWidgetManager.updateAppWidget(appWidgetIds, views)
            } finally {
                pendingResult.finish()
            }
        }
    }

    private fun buildViews(
        context: Context,
        statusText: String,
        hasConflict: Boolean,
    ): RemoteViews {
        val views = RemoteViews(context.packageName, R.layout.widget_memcard_sync)
        views.setTextViewText(R.id.widget_status, statusText)
        views.setTextColor(
            R.id.widget_status,
            Color.parseColor(if (hasConflict) "#FF718D" else "#A9ADB7"),
        )

        val openAppIntent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val openAppPi = PendingIntent.getActivity(
            context,
            0,
            openAppIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        views.setOnClickPendingIntent(R.id.widget_root, openAppPi)

        val syncIntent = Intent(context, MemCardSyncWidgetProvider::class.java).apply {
            action = ACTION_WIDGET_SYNC_NOW
        }
        val syncPi = PendingIntent.getBroadcast(
            context,
            1,
            syncIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        views.setOnClickPendingIntent(R.id.widget_sync_button, syncPi)
        return views
    }

    companion object {
        const val ACTION_WIDGET_SYNC_NOW = "com.memcard.android.action.WIDGET_SYNC_NOW"

        fun requestRefresh(context: Context) {
            val manager = AppWidgetManager.getInstance(context)
            val component = ComponentName(context, MemCardSyncWidgetProvider::class.java)
            val ids = manager.getAppWidgetIds(component)
            if (ids.isEmpty()) return
            val intent = Intent(context, MemCardSyncWidgetProvider::class.java).apply {
                action = AppWidgetManager.ACTION_APPWIDGET_UPDATE
                putExtra(AppWidgetManager.EXTRA_APPWIDGET_IDS, ids)
            }
            context.sendBroadcast(intent)
        }
    }
}
