package com.memcard.android.shizuku

import android.os.ParcelFileDescriptor
import android.os.Process
import android.system.Os
import android.util.Log
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.system.exitProcess

/**
 * UserService executado pelo Shizuku no processo privilegiado :memcard_shizuku
 * (UID 2000 shell ou UID 0 root).
 *
 * - Trava singleton via arquivo PID anti-órfãos (daemon=true quirk), restrita a shell/root.
 * - Streaming de arquivos via ParcelFileDescriptor.createReliablePipe() em chunks de 64 KiB,
 *   com barreira CompletableFuture garantindo flush+fsync antes do rename em commitAtomicWrite.
 * - Preservação obrigatória de uid:gid, chmod e restorecon em escrita Camada 3 (Root).
 */
class PrivilegedUserService : IMemCardPrivilegedService.Stub() {
    private val ioExec = Executors.newCachedThreadPool()
    private val inflightWrites = ConcurrentHashMap<String, CompletableFuture<Throwable?>>()
    private val watchedUids = ConcurrentHashMap.newKeySet<Int>()
    private val uidToPackage = ConcurrentHashMap<Int, String>()

    @Volatile
    private var sessionCallback: IMemCardSessionCallback? = null

    init {
        acquireSingletonPidLock()
    }

    private fun acquireSingletonPidLock() {
        val myUid = Process.myUid()
        if (myUid != 2000 && myUid != 0) return
        runCatching {
            val lockFile = File(PID_LOCK_PATH)
            val myPid = Process.myPid()
            if (lockFile.exists()) {
                val oldPid = lockFile.readText().trim().toIntOrNull()
                if (oldPid != null && oldPid > 0 && oldPid != myPid) {
                    val cmdlineFile = File("/proc/$oldPid/cmdline")
                    if (cmdlineFile.exists()) {
                        val cmdline = runCatching { cmdlineFile.readText() }.getOrDefault("")
                        if (cmdline.contains("memcard")) {
                            Log.i(TAG, "Encerrando instância órfã :memcard_shizuku PID=$oldPid")
                            runCatching { Process.killProcess(oldPid) }
                        }
                    }
                }
            }
            lockFile.parentFile?.mkdirs()
            lockFile.writeText(myPid.toString())
            runCatching { Os.chmod(lockFile.absolutePath, 0b110_000_000) } // 0600
        }.onFailure {
            Log.w(TAG, "Não foi possível gravar trava PID: ${it.message}")
        }
    }

    override fun getUid(): Int = Process.myUid()

    override fun getPid(): Int = Process.myPid()

    override fun isRootAvailable(): Boolean = Process.myUid() == 0

    override fun listDirectory(path: String, offset: Int, limit: Int): MutableList<FileEntryParcel> {
        val dir = File(path)
        if (!dir.exists() || !dir.isDirectory) return mutableListOf()
        val children = dir.listFiles()?.sortedWith(compareBy({ !it.isDirectory }, { it.name.lowercase() }))
            ?: return mutableListOf()
        val start = offset.coerceAtLeast(0)
        val end = (start + limit.coerceAtLeast(1)).coerceAtMost(children.size)
        val out = mutableListOf<FileEntryParcel>()
        for (i in start until end) {
            out.add(toParcel(children[i]))
        }
        return out
    }

    override fun statPath(path: String): FileEntryParcel? {
        val f = File(path)
        if (!f.exists()) return null
        return toParcel(f)
    }

    override fun openReadPipe(path: String): ParcelFileDescriptor {
        val file = File(path)
        val pipe = ParcelFileDescriptor.createReliablePipe()
        val readEnd = pipe[0]
        val writeEnd = pipe[1]
        ioExec.execute {
            runCatching {
                FileInputStream(file).use { input ->
                    ParcelFileDescriptor.AutoCloseOutputStream(writeEnd).use { output ->
                        val buf = ByteArray(STREAM_CHUNK_BYTES)
                        while (true) {
                            val n = input.read(buf)
                            if (n <= 0) break
                            output.write(buf, 0, n)
                        }
                        output.flush()
                    }
                }
            }.onFailure { e ->
                runCatching { writeEnd.closeWithError(e.message ?: "Erro ao ler save") }
            }
        }
        return readEnd
    }

    override fun openWriteAtomicPipe(
        path: String,
        tmpSuffix: String,
        preserveOwner: Boolean,
    ): ParcelFileDescriptor {
        val target = File(path)
        target.parentFile?.mkdirs()
        val tmpFile = File(target.parentFile, "${target.name}$tmpSuffix")
        val done = CompletableFuture<Throwable?>()
        inflightWrites[tmpFile.absolutePath] = done

        val pipe = ParcelFileDescriptor.createReliablePipe()
        val readEnd = pipe[0]
        val writeEnd = pipe[1]

        ioExec.execute {
            var failure: Throwable? = null
            try {
                ParcelFileDescriptor.AutoCloseInputStream(readEnd).use { input ->
                    FileOutputStream(tmpFile).use { output ->
                        val buf = ByteArray(STREAM_CHUNK_BYTES)
                        while (true) {
                            val n = input.read(buf)
                            if (n <= 0) break
                            output.write(buf, 0, n)
                        }
                        output.fd.sync()
                    }
                }
                if (preserveOwner && Process.myUid() == 0) {
                    applyOwnerAndMode(target, tmpFile)
                }
            } catch (e: Throwable) {
                failure = e
                runCatching { tmpFile.delete() }
                runCatching { readEnd.closeWithError(e.message ?: "Erro ao gravar arquivo temporário") }
            } finally {
                done.complete(failure)
            }
        }
        return writeEnd
    }

    override fun commitAtomicWrite(
        tmpPath: String,
        finalPath: String,
        preserveOwner: Boolean,
    ): Boolean = runCatching {
        val tmp = File(tmpPath)
        val pending = inflightWrites.remove(tmp.absolutePath)
        if (pending != null) {
            val err = runCatching { pending.get(WRITE_COMMIT_TIMEOUT_SECONDS, TimeUnit.SECONDS) }
                .getOrElse { it }
            if (err != null) {
                Log.w(TAG, "Escrita assíncrona falhou antes do commit ($tmpPath): ${err.message}")
                runCatching { tmp.delete() }
                return false
            }
        }
        val dst = File(finalPath)
        if (!tmp.exists()) return false
        if (preserveOwner && Process.myUid() == 0) {
            applyOwnerAndMode(dst, tmp)
        }
        val renamed = tmp.renameTo(dst)
        if (!renamed) {
            tmp.copyTo(dst, overwrite = true)
            tmp.delete()
        }
        if (preserveOwner && Process.myUid() == 0) {
            runCatching {
                Runtime.getRuntime().exec(arrayOf("restorecon", dst.absolutePath)).waitFor()
            }
        }
        true
    }.getOrDefault(false)

    override fun abortAtomicWrite(tmpPath: String): Boolean {
        val tmp = File(tmpPath)
        inflightWrites.remove(tmp.absolutePath)?.cancel(true)
        return runCatching { tmp.delete() }.getOrDefault(false)
    }

    override fun forceStopPackage(packageName: String): Boolean {
        if (!PACKAGE_REGEX.matches(packageName)) return false
        return runCatching {
            val proc = Runtime.getRuntime().exec(arrayOf("am", "force-stop", packageName))
            proc.waitFor() == 0
        }.getOrDefault(false)
    }

    override fun setWatchedUids(uids: IntArray, packageNames: Array<out String>, enabled: Boolean): Boolean {
        watchedUids.clear()
        uidToPackage.clear()
        if (!enabled) {
            UidObserverCompat.unregister()
            return true
        }
        for (i in uids.indices) {
            watchedUids.add(uids[i])
            if (i < packageNames.size) uidToPackage[uids[i]] = packageNames[i]
        }
        return UidObserverCompat.register(
            watchedUids = watchedUids.toSet(),
            uidToPackage = uidToPackage.toMap(),
            onForeground = { uid, pkg -> runCatching { sessionCallback?.onGameForeground(uid, pkg) } },
            onBackgroundOrGone = { uid, pkg -> runCatching { sessionCallback?.onGameBackgroundOrGone(uid, pkg) } },
        )
    }

    override fun registerSessionCallback(callback: IMemCardSessionCallback?) {
        sessionCallback = callback
    }

    override fun unregisterSessionCallback() {
        sessionCallback = null
    }

    override fun destroy() {
        UidObserverCompat.unregister()
        sessionCallback = null
        val myUid = Process.myUid()
        if (myUid == 2000 || myUid == 0) {
            runCatching {
                val lockFile = File(PID_LOCK_PATH)
                if (lockFile.exists() && lockFile.readText().trim() == Process.myPid().toString()) {
                    lockFile.delete()
                }
            }
        }
        ioExec.shutdownNow()
        exitProcess(0)
    }

    private fun toParcel(f: File): FileEntryParcel {
        val st = runCatching { Os.lstat(f.absolutePath) }.getOrNull()
        return FileEntryParcel(
            name = f.name,
            path = f.absolutePath,
            isDirectory = f.isDirectory,
            sizeBytes = if (f.isDirectory) 0L else f.length(),
            lastModifiedMs = f.lastModified(),
            uid = st?.st_uid ?: -1,
            gid = st?.st_gid ?: -1,
            mode = st?.st_mode ?: -1,
        )
    }

    private fun applyOwnerAndMode(target: File, tmp: File) {
        val ref = if (target.exists()) target else target.parentFile ?: return
        val st = runCatching { Os.stat(ref.absolutePath) }.getOrNull() ?: return
        runCatching { Os.chown(tmp.absolutePath, st.st_uid, st.st_gid) }
        val mode = if (target.exists()) (st.st_mode and 0xFFF) else 0b110_000_000 // 0600
        runCatching { Os.chmod(tmp.absolutePath, mode) }
    }

    companion object {
        private const val TAG = "MemCardShizukuSvc"
        private const val STREAM_CHUNK_BYTES = 64 * 1024
        private const val WRITE_COMMIT_TIMEOUT_SECONDS = 60L
        private const val PID_LOCK_PATH = "/data/local/tmp/memcard-shizuku.pid"
        private val PACKAGE_REGEX = Regex("^[a-zA-Z][a-zA-Z0-9_]*(\\.[a-zA-Z0-9_]+)+$")
    }
}
