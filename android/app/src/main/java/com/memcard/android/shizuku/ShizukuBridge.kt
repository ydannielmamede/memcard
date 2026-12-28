package com.memcard.android.shizuku

import android.content.ComponentName
import android.content.Context
import android.content.ServiceConnection
import android.content.pm.PackageManager
import android.os.IBinder
import com.memcard.android.BuildConfig
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import rikka.shizuku.Shizuku

enum class ShizukuState {
    NOT_INSTALLED,
    RUNNING_NO_PERMISSION,
    STOPPED,
    BOUND_SHELL,
    BOUND_ROOT,
}

class ShizukuBridge(private val context: Context) {
    private val _state = MutableStateFlow(ShizukuState.STOPPED)
    val state: StateFlow<ShizukuState> = _state.asStateFlow()

    @Volatile
    var service: IMemCardPrivilegedService? = null
        private set

    private var sessionCallback: IMemCardSessionCallback? = null

    private val userServiceArgs by lazy {
        Shizuku.UserServiceArgs(ComponentName(context.packageName, PrivilegedUserService::class.java.name))
            .daemon(true)
            .processNameSuffix("memcard_shizuku")
            .debuggable(BuildConfig.DEBUG)
            .version(BuildConfig.VERSION_CODE)
    }

    private val connection = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, binder: IBinder?) {
            if (binder == null || !binder.pingBinder()) return
            val svc = IMemCardPrivilegedService.Stub.asInterface(binder)
            service = svc
            sessionCallback?.let { runCatching { svc.registerSessionCallback(it) } }
            val uid = runCatching { svc.uid }.getOrDefault(2000)
            _state.value = if (uid == 0) ShizukuState.BOUND_ROOT else ShizukuState.BOUND_SHELL
        }

        override fun onServiceDisconnected(name: ComponentName?) {
            service = null
            refreshState()
        }
    }

    private val binderListener = Shizuku.OnBinderReceivedListener { refreshState() }
    private val binderDeadListener = Shizuku.OnBinderDeadListener {
        service = null
        _state.value = ShizukuState.STOPPED
    }
    private val permissionListener = Shizuku.OnRequestPermissionResultListener { _, grantResult ->
        if (grantResult == PackageManager.PERMISSION_GRANTED) {
            bindServiceIfReady()
        } else {
            _state.value = ShizukuState.RUNNING_NO_PERMISSION
        }
    }

    fun startListening() {
        runCatching {
            Shizuku.addBinderReceivedListenerSticky(binderListener)
            Shizuku.addBinderDeadListener(binderDeadListener)
            Shizuku.addRequestPermissionResultListener(permissionListener)
        }
        refreshState()
    }

    fun stopListening() {
        runCatching {
            Shizuku.removeBinderReceivedListener(binderListener)
            Shizuku.removeBinderDeadListener(binderDeadListener)
            Shizuku.removeRequestPermissionResultListener(permissionListener)
        }
    }

    fun refreshState() {
        val installed = runCatching {
            context.packageManager.getPackageInfo("moe.shizuku.privileged.api", 0)
            true
        }.getOrDefault(false)
        if (!installed) {
            _state.value = ShizukuState.NOT_INSTALLED
            return
        }
        val alive = runCatching { Shizuku.pingBinder() }.getOrDefault(false)
        if (!alive) {
            _state.value = ShizukuState.STOPPED
            return
        }
        val granted = runCatching {
            Shizuku.checkSelfPermission() == PackageManager.PERMISSION_GRANTED
        }.getOrDefault(false)
        if (!granted) {
            _state.value = ShizukuState.RUNNING_NO_PERMISSION
            return
        }
        if (service != null) {
            val uid = runCatching { service?.uid }.getOrDefault(2000)
            _state.value = if (uid == 0) ShizukuState.BOUND_ROOT else ShizukuState.BOUND_SHELL
        } else {
            bindServiceIfReady()
        }
    }

    fun requestPermission(requestCode: Int = 4100) {
        runCatching {
            if (Shizuku.pingBinder()) Shizuku.requestPermission(requestCode)
        }
    }

    fun bindServiceIfReady() {
        runCatching {
            if (Shizuku.pingBinder() && Shizuku.checkSelfPermission() == PackageManager.PERMISSION_GRANTED) {
                Shizuku.bindUserService(userServiceArgs, connection)
            }
        }
    }

    fun setSessionCallback(callback: IMemCardSessionCallback?) {
        sessionCallback = callback
        service?.let { runCatching { it.registerSessionCallback(callback) } }
    }

    fun updateWatchedUids(uids: IntArray, packages: Array<String>, enabled: Boolean): Boolean {
        return runCatching { service?.setWatchedUids(uids, packages, enabled) ?: false }.getOrDefault(false)
    }

    fun unbindAndDestroyDaemon() {
        runCatching { service?.destroy() }
        runCatching { Shizuku.unbindUserService(userServiceArgs, connection, true) }
        service = null
        refreshState()
    }

    fun isShizukuActive(): Boolean =
        _state.value == ShizukuState.BOUND_SHELL || _state.value == ShizukuState.BOUND_ROOT

    fun isRootActive(): Boolean = _state.value == ShizukuState.BOUND_ROOT
}
