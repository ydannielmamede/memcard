package com.memcard.android.automation

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.provider.Settings
import androidx.core.app.NotificationCompat
import com.memcard.android.MainActivity
import com.memcard.android.R

class NotificationHelper(private val context: Context) {
    private val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager

    fun ensureChannels() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val channels = listOf(
            NotificationChannel(CH_SYNC, context.getString(R.string.notif_channel_sync), NotificationManager.IMPORTANCE_LOW),
            NotificationChannel(CH_SESSION, context.getString(R.string.notif_channel_session), NotificationManager.IMPORTANCE_HIGH),
            NotificationChannel(CH_CONFLICTS, context.getString(R.string.notif_channel_conflicts), NotificationManager.IMPORTANCE_DEFAULT),
            NotificationChannel(CH_SYSTEM, context.getString(R.string.notif_channel_system), NotificationManager.IMPORTANCE_LOW),
        )
        channels.forEach { manager.createNotificationChannel(it) }
    }

    fun buildShortSyncNotification(label: String): Notification {
        ensureChannels()
        return NotificationCompat.Builder(context, CH_SYNC)
            .setSmallIcon(R.drawable.ic_tile_sync)
            .setContentTitle("MemCard · Sincronizando")
            .setContentText(label)
            .setOngoing(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .build()
    }

    /** Notificação de 1 toque quando o jogo abre com save mais novo na nuvem (zero escrita durante gameplay). */
    fun notifyGameHasNewerSave(gameId: Long, gameTitle: String, packageName: String, sourceLabel: String) {
        ensureChannels()
        val actionIntent = Intent(context, SessionActionReceiver::class.java).apply {
            action = SessionActionReceiver.ACTION_FORCE_STOP_PULL_RELAUNCH
            putExtra(SessionActionReceiver.EXTRA_GAME_ID, gameId)
            putExtra(SessionActionReceiver.EXTRA_PACKAGE_NAME, packageName)
        }
        val pi = PendingIntent.getBroadcast(
            context,
            gameId.toInt(),
            actionIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notif = NotificationCompat.Builder(context, CH_SESSION)
            .setSmallIcon(R.drawable.ic_tile_sync)
            .setContentTitle("Save mais novo na nuvem · $gameTitle")
            .setContentText("Salvo em $sourceLabel. Nenhum arquivo foi alterado com o jogo aberto.")
            .setAutoCancel(true)
            .addAction(0, "Fechar jogo, atualizar e reabrir", pi)
            .build()
        manager.notify(NOTIF_SESSION_BASE + gameId.toInt(), notif)
    }

    fun notifyConflict(gameId: Long, gameTitle: String) {
        ensureChannels()
        val openIntent = Intent(context, MainActivity::class.java).apply {
            putExtra("navigate_to", "conflicts")
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP
        }
        val pi = PendingIntent.getActivity(
            context,
            NOTIF_CONFLICT_BASE + gameId.toInt(),
            openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notif = NotificationCompat.Builder(context, CH_CONFLICTS)
            .setSmallIcon(R.drawable.ic_tile_sync)
            .setContentTitle("Conflito em $gameTitle")
            .setContentText("Dois aparelhos alteraram este save. Toque para escolher qual manter.")
            .setAutoCancel(true)
            .setContentIntent(pi)
            .build()
        manager.notify(NOTIF_CONFLICT_BASE + gameId.toInt(), notif)
    }

    /** Alerta único discreto por BOOT_COUNT quando Shizuku está desligado após reinício. */
    fun notifyShizukuOfflineOncePerBoot(pendingCount: Int) {
        ensureChannels()
        val bootCount = runCatching {
            Settings.Global.getInt(context.contentResolver, Settings.Global.BOOT_COUNT, -1)
        }.getOrDefault(-1)
        val prefs = context.getSharedPreferences("memcard_system_notifs", Context.MODE_PRIVATE)
        if (bootCount != -1 && prefs.getInt("last_shizuku_boot_count", -2) == bootCount) {
            return
        }
        prefs.edit().putInt("last_shizuku_boot_count", bootCount).apply()

        val shizukuIntent = context.packageManager.getLaunchIntentForPackage("moe.shizuku.privileged.api")
        val openPi = PendingIntent.getActivity(
            context,
            NOTIF_SHIZUKU_OFFLINE,
            shizukuIntent ?: Intent(context, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notif = NotificationCompat.Builder(context, CH_SYSTEM)
            .setSmallIcon(R.drawable.ic_tile_sync)
            .setContentTitle("Shizuku inativo após reinício")
            .setContentText("Pastas públicas continuam ativas. $pendingCount jogo(s) em /Android/data aguardando na fila.")
            .setAutoCancel(true)
            .addAction(0, "Abrir Shizuku", openPi)
            .build()
        manager.notify(NOTIF_SHIZUKU_OFFLINE, notif)
    }

    companion object {
        const val CH_SYNC = "memcard_sync"
        const val CH_SESSION = "memcard_session"
        const val CH_CONFLICTS = "memcard_conflicts"
        const val CH_SYSTEM = "memcard_system"
        const val NOTIF_FOREGROUND_SYNC = 1001
        const val NOTIF_SHIZUKU_OFFLINE = 1002
        const val NOTIF_SESSION_BASE = 2000
        const val NOTIF_CONFLICT_BASE = 3000
    }
}
