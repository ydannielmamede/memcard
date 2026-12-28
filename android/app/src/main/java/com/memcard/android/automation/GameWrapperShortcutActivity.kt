package com.memcard.android.automation

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.os.Bundle
import androidx.core.content.pm.ShortcutInfoCompat
import androidx.core.content.pm.ShortcutManagerCompat
import androidx.core.graphics.drawable.IconCompat
import com.memcard.android.MemCardApp
import com.memcard.android.R
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

/**
 * Atalho na tela inicial ("Abrir via MemCard"): Pull rápido -> abre o jogo.
 */
class GameWrapperShortcutActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val gameId = intent.getLongExtra(EXTRA_GAME_ID, -1L)
        val pkg = intent.getStringExtra(EXTRA_PACKAGE_NAME).orEmpty()
        val app = application as MemCardApp

        CoroutineScope(Dispatchers.IO).launch {
            if (gameId > 0L) {
                val game = app.database.monitoredGameDao().getById(gameId)
                if (game != null) {
                    runCatching { app.syncEngine.syncGame(game, forceDirection = "pull") }
                }
            }
            if (pkg.isNotBlank()) {
                val launch = packageManager.getLaunchIntentForPackage(pkg)
                if (launch != null) {
                    launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    startActivity(launch)
                }
            }
            finish()
        }
    }

    companion object {
        const val EXTRA_GAME_ID = "game_id"
        const val EXTRA_PACKAGE_NAME = "package_name"

        fun requestPinShortcut(context: Context, gameId: Long, gameTitle: String, packageName: String) {
            if (!ShortcutManagerCompat.isRequestPinShortcutSupported(context)) return
            val launchIntent = Intent(context, GameWrapperShortcutActivity::class.java).apply {
                action = Intent.ACTION_VIEW
                putExtra(EXTRA_GAME_ID, gameId)
                putExtra(EXTRA_PACKAGE_NAME, packageName)
            }
            val shortcut = ShortcutInfoCompat.Builder(context, "memcard_wrap_$gameId")
                .setShortLabel(gameTitle.take(16))
                .setLongLabel("Abrir $gameTitle via MemCard")
                .setIcon(IconCompat.createWithResource(context, R.mipmap.ic_launcher))
                .setIntent(launchIntent)
                .build()
            ShortcutManagerCompat.requestPinShortcut(context, shortcut, null)
        }
    }
}
