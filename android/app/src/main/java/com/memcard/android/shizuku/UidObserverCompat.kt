package com.memcard.android.shizuku

import android.annotation.SuppressLint
import android.os.Binder
import android.os.IBinder
import android.os.Parcel
import android.util.Log
import java.lang.reflect.Proxy
import java.util.concurrent.ConcurrentHashMap

/**
 * Rastreador puro de transições de sessão por UID (foreground/background/gone/idle).
 * Extraído para permitir testes unitários JVM determinísticos.
 */
class UidSessionStateTracker(
    private val watchedUids: Set<Int>,
    private val uidToPackage: Map<Int, String>,
    private val onForeground: (Int, String) -> Unit,
    private val onBackgroundOrGone: (Int, String) -> Unit,
) {
    private val lastForegroundState = ConcurrentHashMap<Int, Boolean>()

    fun onUidStateChanged(uid: Int, procState: Int) {
        if (uid !in watchedUids) return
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

    fun onUidGone(uid: Int) {
        if (uid !in watchedUids) return
        if (lastForegroundState.remove(uid) == true) {
            onBackgroundOrGone(uid, uidToPackage[uid] ?: "uid:$uid")
        }
    }

    fun onUidIdle(uid: Int) {
        if (uid !in watchedUids) return
        if (lastForegroundState.remove(uid) == true) {
            onBackgroundOrGone(uid, uidToPackage[uid] ?: "uid:$uid")
        }
    }

    fun clear() {
        lastForegroundState.clear()
    }

    companion object {
        const val PROCESS_STATE_TOP = 2
        const val PROCESS_STATE_CACHED_ACTIVITY = 14
    }
}

/**
 * Adaptador por reflexão segura com Binder real para registrar IUidObserver no IActivityManager
 * entre Android 10 e Android 16 sem polling em loop.
 */
object UidObserverCompat {
    private const val TAG = "UidObserverCompat"
    private const val DESCRIPTOR = "android.app.IUidObserver"
    private const val UID_OBSERVER_PROCSTATE = 1 shl 0
    private const val UID_OBSERVER_GONE = 1 shl 1
    private const val UID_OBSERVER_IDLE = 1 shl 2

    private var activeProxy: Any? = null
    private var activeTracker: UidSessionStateTracker? = null

    private class UidObserverBinder(
        private val tracker: UidSessionStateTracker,
        private val txStateChanged: Int,
        private val txGone: Int,
        private val txIdle: Int,
    ) : Binder() {
        override fun onTransact(code: Int, data: Parcel, reply: Parcel?, flags: Int): Boolean {
            return when {
                txStateChanged > 0 && code == txStateChanged -> {
                    data.enforceInterface(DESCRIPTOR)
                    val uid = data.readInt()
                    val procState = data.readInt()
                    tracker.onUidStateChanged(uid, procState)
                    true
                }
                txGone > 0 && code == txGone -> {
                    data.enforceInterface(DESCRIPTOR)
                    tracker.onUidGone(data.readInt())
                    true
                }
                txIdle > 0 && code == txIdle -> {
                    data.enforceInterface(DESCRIPTOR)
                    tracker.onUidIdle(data.readInt())
                    true
                }
                code in IBinder.FIRST_CALL_TRANSACTION..IBinder.LAST_CALL_TRANSACTION -> {
                    // Ignora com segurança callbacks oneway mais novos (Android 14–16)
                    true
                }
                else -> super.onTransact(code, data, reply, flags)
            }
        }
    }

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
            val iActivityManager = amClass.getMethod("getService").invoke(null) ?: return false
            val observerClass = Class.forName(DESCRIPTOR)
            val stubClass = Class.forName("$DESCRIPTOR\$Stub")

            val txStateChanged = readTransactionCode(stubClass, "TRANSACTION_onUidStateChanged")
            val txGone = readTransactionCode(stubClass, "TRANSACTION_onUidGone")
            val txIdle = readTransactionCode(stubClass, "TRANSACTION_onUidIdle")
            if (txStateChanged <= 0 && txGone <= 0) {
                Log.w(TAG, "Códigos de transação IUidObserver\$Stub indisponíveis.")
                return false
            }

            val tracker = UidSessionStateTracker(
                watchedUids = watchedUids,
                uidToPackage = uidToPackage,
                onForeground = onForeground,
                onBackgroundOrGone = onBackgroundOrGone,
            )
            val binder = UidObserverBinder(tracker, txStateChanged, txGone, txIdle)
            val proxy = Proxy.newProxyInstance(
                observerClass.classLoader,
                arrayOf(observerClass),
            ) { self, method, args ->
                when (method.name) {
                    "asBinder" -> binder
                    "onUidStateChanged" -> {
                        val uid = (args?.getOrNull(0) as? Int) ?: return@newProxyInstance null
                        val procState = (args.getOrNull(1) as? Int) ?: return@newProxyInstance null
                        tracker.onUidStateChanged(uid, procState)
                        null
                    }
                    "onUidGone" -> {
                        val uid = (args?.getOrNull(0) as? Int) ?: return@newProxyInstance null
                        tracker.onUidGone(uid)
                        null
                    }
                    "onUidIdle" -> {
                        val uid = (args?.getOrNull(0) as? Int) ?: return@newProxyInstance null
                        tracker.onUidIdle(uid)
                        null
                    }
                    "hashCode" -> System.identityHashCode(self)
                    "equals" -> self === args?.getOrNull(0)
                    "toString" -> "MemCardUidObserverProxy@${Integer.toHexString(System.identityHashCode(self))}"
                    else -> null
                }
            }

            val registerMethod = iActivityManager.javaClass.methods.firstOrNull {
                it.name == "registerUidObserver" &&
                    it.parameterTypes.size == 4 &&
                    it.parameterTypes[0].name == DESCRIPTOR
            } ?: run {
                Log.w(TAG, "registerUidObserver(IUidObserver, int, int, String) indisponível.")
                return false
            }

            val flags = UID_OBSERVER_PROCSTATE or UID_OBSERVER_GONE or UID_OBSERVER_IDLE
            registerMethod.invoke(iActivityManager, proxy, flags, -1, "com.memcard.android")
            activeTracker = tracker
            activeProxy = proxy
            Log.i(TAG, "IUidObserver registrado para ${watchedUids.size} UID(s).")
            true
        }.onFailure {
            Log.w(TAG, "Falha ao registrar IUidObserver: ${it.message}")
        }.getOrDefault(false)
    }

    @SuppressLint("PrivateApi")
    fun unregister() {
        val prev = activeProxy
        activeProxy = null
        activeTracker?.clear()
        activeTracker = null
        if (prev == null) return
        runCatching {
            val amClass = Class.forName("android.app.ActivityManager")
            val iActivityManager = amClass.getMethod("getService").invoke(null) ?: return
            val unreg = iActivityManager.javaClass.methods.firstOrNull {
                it.name == "unregisterUidObserver" && it.parameterTypes.size == 1
            }
            unreg?.invoke(iActivityManager, prev)
        }
    }

    private fun readTransactionCode(stubClass: Class<*>, fieldName: String): Int =
        runCatching {
            stubClass.getDeclaredField(fieldName).apply { isAccessible = true }.getInt(null)
        }.getOrDefault(-1)
}
