package com.memcard.android.data.repository

import com.memcard.android.data.db.MonitoredGameDao
import com.memcard.android.data.db.MonitoredGameEntity
import com.memcard.android.data.network.MemCardApiClient
import com.memcard.android.data.network.RemoteGameDetail
import com.memcard.android.data.network.RemoteGameIndexItem
import com.memcard.android.data.security.SecretStore
import com.memcard.android.domain.usecase.RemoteGameMatcher
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

class CloudCatalogRepository(
    private val apiClient: MemCardApiClient,
    private val secretStore: SecretStore,
    private val gameDao: MonitoredGameDao,
    private val ttlMs: Long = 120_000L,
) {
    private val mutex = Mutex()
    private var cachedIndex: List<RemoteGameIndexItem> = emptyList()
    private var cachedAtMs: Long = 0L

    suspend fun getIndex(forceRefresh: Boolean = false): List<RemoteGameIndexItem> {
        val srv = secretStore.getServerUrl() ?: return emptyList()
        val tok = secretStore.getApiToken() ?: return emptyList()
        return mutex.withLock {
            val now = System.currentTimeMillis()
            if (!forceRefresh && cachedIndex.isNotEmpty() && now - cachedAtMs < ttlMs) {
                return@withLock cachedIndex
            }
            val fetched = apiClient.fetchGamesIndex(srv, tok)
            if (fetched.isNotEmpty() || forceRefresh) {
                cachedIndex = fetched
                cachedAtMs = now
            }
            cachedIndex
        }
    }

    suspend fun resolveRemoteGameId(
        game: MonitoredGameEntity,
        forceRefresh: Boolean = false,
    ): Long? {
        if (game.remoteGameId != null && !forceRefresh) return game.remoteGameId
        val index = getIndex(forceRefresh = forceRefresh)
        val matched = RemoteGameMatcher.findMatch(
            localTitle = game.title,
            remoteTargetPath = game.remoteTargetPath,
            index = index,
        ) ?: return game.remoteGameId
        if (matched.id != game.remoteGameId) {
            gameDao.update(game.copy(remoteGameId = matched.id))
        }
        return matched.id
    }

    suspend fun loadTimeline(
        game: MonitoredGameEntity,
        forceRefresh: Boolean = false,
    ): Pair<Long?, RemoteGameDetail?> {
        val srv = secretStore.getServerUrl() ?: return game.remoteGameId to null
        val tok = secretStore.getApiToken() ?: return game.remoteGameId to null
        val remoteId = resolveRemoteGameId(game, forceRefresh = forceRefresh)
            ?: return null to null
        val detail = apiClient.fetchGameDetail(srv, tok, remoteId)
        return remoteId to detail
    }
}
