package com.memcard.android.automation

import android.app.Activity
import android.app.AlertDialog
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
import kotlinx.coroutines.cancel

/**
 * Atalho na tela inicial ("Abrir via MemCard"): compara o progresso antes de iniciar.
 */
class GameWrapperShortcutActivity : Activity() {
    private val scope = CoroutineScope(Dispatchers.Main)

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val gameId = intent.getLongExtra(EXTRA_GAME_ID, -1L)
        val pkg = intent.getStringExtra(EXTRA_PACKAGE_NAME).orEmpty()
        val app = application as MemCardApp
        scope.launch {
            val game = app.database.monitoredGameDao().getById(gameId)
            val launch = packageManager.getLaunchIntentForPackage(pkg)
            if (game == null || game.packageName != pkg || launch == null) {
                finish()
                return@launch
            }
            fun openGame() {
                startActivity(launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                finish()
            }
            val result = app.syncEngine.syncGame(game)
            if (result.success) {
                openGame()
                return@launch
            }
            val dialog = AlertDialog.Builder(this@GameWrapperShortcutActivity)
                .setTitle(game.title)
                .setMessage(result.message)
                .setOnCancelListener { finish() }
                .setNegativeButton("Cancelar") { _, _ -> finish() }
                .setPositiveButton("Abrir MemCard") { _, _ ->
                    startActivity(Intent(this@GameWrapperShortcutActivity, com.memcard.android.MainActivity::class.java))
                    finish()
                }
            if (result.action == "deferred" && !game.lastSyncedHash.isNullOrBlank()) {
                dialog.setNeutralButton("Jogar offline") { _, _ -> openGame() }
            }
            dialog.show()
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
