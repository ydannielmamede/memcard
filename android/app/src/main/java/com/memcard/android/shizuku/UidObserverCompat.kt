package com.memcard.android.shizuku

import android.annotation.SuppressLint
import android.os.IBinder
import android.util.Log
import java.lang.reflect.Proxy
import java.util.concurrent.ConcurrentHashMap

/**
 * Adaptador por reflexão segura para registrar IUidObserver no IActivityManager
 * entre Android 10 e Android 16 sem polling em loop.
 */
object UidObserverCompat {
    private const val TAG = "UidObserverCompat"
    private const val UID_OBSERVER_GONE = 1 shl 1
    private const val UID_OBSERVER_IDLE = 1 shl 2
    private const val UID_OBSERVER_PROCSTATE = 1 shl 0
    private const val PROCESS_STATE_TOP = 2
    private const val PROCESS_STATE_CACHED_ACTIVITY = 14

    private var activeProxy: Any? = null
    private val lastForegroundState = ConcurrentHashMap<Int, Boolean>()

    @SuppressLint("PrivateApi")
    fun register(
        watchedUids: Set<Int>,
        uidToPackage: Map<Int, String>,
        onForeground: (Int, String) -> Unit,
        onBackgroundOrGone: (Int, String) -> Unit,
    ): Boolean {
        unregister()
        if (watchedUids.isEmpty()) return true
        return runCatching {
            val amClass = Class.forName("android.app.ActivityManager")
            val getService = amClass.getMethod("getService")
            val iActivityManager = getService.invoke(null) ?: return false
            val observerClass = Class.forName("android.app.IUidObserver")
            val stubClass = Class.forName("android.app.IUidObserver\$Stub")

            val proxy = Proxy.newProxyInstance(
                observerClass.classLoader,
                arrayOf(observerClass, IBinder::class.java),
            ) { _, method, args ->
                when (method.name) {
                    "asBinder" -> null
                    "onUidStateChanged" -> {
                        val uid = (args?.getOrNull(0) as? Int) ?: return@newProxyInstance null
                        val procState = (args.getOrNull(1) as? Int) ?: return@newProxyInstance null
                        if (uid in watchedUids) {
                            val pkg = uidToPackage[uid] ?: "uid:$uid"
                            val wasFg = lastForegroundState[uid] == true
                            val isFg = procState <= PROCESS_STATE_TOP
                            if (isFg && !wasFg) {
                                lastForegroundState[uid] = true
                                onForeground(uid, pkg)
                            } else if (!isFg && wasFg && procState >= PROCESS_STATE_CACHED_ACTIVITY) {
                                lastForegroundState[uid] = false
                                onBackgroundOrGone(uid, pkg)
                            }
                        }
                        null
                    }
                    "onUidGone" -> {
                        val uid = (args?.getOrNull(0) as? Int) ?: return@newProxyInstance null
                        if (uid in watchedUids && lastForegroundState.remove(uid) == true) {
                            onBackgroundOrGone(uid, uidToPackage[uid] ?: "uid:$uid")
                        }
                        null
                    }
                    "onUidIdle" -> {
                        val uid = (args?.getOrNull(0) as? Int) ?: return@newProxyInstance null
                        if (uid in watchedUids && lastForegroundState.remove(uid) == true) {
                            onBackgroundOrGone(uid, uidToPackage[uid] ?: "uid:$uid")
                        }
                        null
                    }
                    else -> null
                }
            }

            // Try registering via ActivityManager service; exact signature differs across Android 10-16
            val registerMethod = iActivityManager.javaClass.methods.firstOrNull {
                it.name == "registerUidObserver" && it.parameterTypes.size >= 4
            } ?: run {
                Log.w(TAG, "registerUidObserver indisponível nesta versão do Android")
                return false
            }

            val flags = UID_OBSERVER_PROCSTATE or UID_OBSERVER_GONE or UID_OBSERVER_IDLE
            val params = when (registerMethod.parameterTypes.size) {
                4 -> arrayOf(proxy, flags, -1, "com.memcard.android")
                else -> arrayOf(proxy, flags, -1, "com.memcard.android")
            }
            // Note: dynamic Proxy cannot always be cast directly to Stub across Binder; fail gracefully
            if (stubClass.isInstance(proxy)) {
                registerMethod.invoke(iActivityManager, *params)
                activeProxy = proxy
                true
            } else {
                Log.i(TAG, "IUidObserver requer stub Binder nativo; usando fallback WorkManager/atalho.")
                false
            }
        }.onFailure {
            Log.w(TAG, "Falha ao registrar IUidObserver: ${it.message}")
        }.getOrDefault(false)
    }

    @SuppressLint("PrivateApi")
    fun unregister() {
        val prev = activeProxy ?: return
        activeProxy = null
        lastForegroundState.clear()
        runCatching {
            val amClass = Class.forName("android.app.ActivityManager")
            val iActivityManager = amClass.getMethod("getService").invoke(null) ?: return
            val unreg = iActivityManager.javaClass.methods.firstOrNull { it.name == "unregisterUidObserver" }
            unreg?.invoke(iActivityManager, prev)
        }
    }
}
