package com.memcard.android.automation

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.memcard.android.MemCardApp

class SessionActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACTION_FORCE_STOP_PULL_RELAUNCH) return
        val gameId = intent.getLongExtra(EXTRA_GAME_ID, -1L)
        val pkg = intent.getStringExtra(EXTRA_PACKAGE_NAME).orEmpty()
        if (gameId <= 0L || pkg.isBlank()) return
        val app = context.applicationContext as MemCardApp
        app.sessionCoordinator.forceStopPullAndRelaunch(gameId, pkg)
    }

    companion object {
        const val ACTION_FORCE_STOP_PULL_RELAUNCH = "com.memcard.android.ACTION_FORCE_STOP_PULL_RELAUNCH"
        const val EXTRA_GAME_ID = "game_id"
        const val EXTRA_PACKAGE_NAME = "package_name"
    }
}
