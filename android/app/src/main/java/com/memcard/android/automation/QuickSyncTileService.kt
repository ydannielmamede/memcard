package com.memcard.android.automation

import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import com.memcard.android.MemCardApp

/** Quick Settings Tile: dispara sincronização em 1 toque sem abrir o aplicativo. */
class QuickSyncTileService : TileService() {
    override fun onStartListening() {
        super.onStartListening()
        qsTile?.apply {
            state = Tile.STATE_INACTIVE
            label = "MemCard Sync"
            subtitle = "Toque para sincronizar"
            updateTile()
        }
    }

    override fun onClick() {
        super.onClick()
        val app = applicationContext as MemCardApp
        if (!app.secretStore.isPaired()) {
            qsTile?.apply {
                subtitle = "Pareamento pendente"
                updateTile()
            }
            return
        }
        qsTile?.apply {
            state = Tile.STATE_ACTIVE
            subtitle = "Sincronizando…"
            updateTile()
        }
        DataSyncForegroundService.startSyncAll(applicationContext)
    }
}
