package dev.memcard.app.sync

import android.content.Context
import android.os.Build
import dev.memcard.app.data.LinkedGameMapping
import dev.memcard.app.data.PairedAccount
import java.io.File

data class BridgeSyncResult(
    val ok: Boolean,
    val activeOrigin: String,
    val summary: String,
    val conflictsOpened: Int = 0,
)

/**
 * Ponte segura entre Kotlin e `memcard-core` (UniFFI `uniffi.memcard_core.*`).
 * Quando `libmemcard_core.so` e os bindings Kotlin estiverem presentes (gerados no build/CI),
 * invoca `coreSyncAllGames` diretamente sem duplicar nenhuma lógica de sync em Kotlin.
 */
object MemCardCoreBridge {
    fun syncAll(
        context: Context,
        account: PairedAccount,
        games: List<LinkedGameMapping>,
    ): BridgeSyncResult {
        val stateDir = File(context.filesDir, "memcard-state").apply { mkdirs() }
        return try {
            val coreKt = Class.forName("uniffi.memcard_core.Memcard_coreKt")
            val mappingCls = Class.forName("uniffi.memcard_core.FfiGameMapping")
            val configCls = Class.forName("uniffi.memcard_core.FfiSyncConfig")

            val mappingCtor = mappingCls.getConstructor(
                String::class.java,
                String::class.java,
                String::class.java,
                String::class.java,
                Boolean::class.javaPrimitiveType,
            )
            val ffiGames = games.map { g ->
                mappingCtor.newInstance(g.name, g.jksvFolder, g.localDir, g.jksvProfile, g.enabled)
            }

            val configCtor = configCls.getConstructor(
                List::class.java,
                String::class.java,
                String::class.java,
                String::class.java,
                String::class.java,
                String::class.java,
                String::class.java,
                String::class.java,
                String::class.java,
                String::class.java,
                List::class.java,
            )
            val ffiCfg = configCtor.newInstance(
                account.webdavUrls,
                account.webdavUser,
                account.webdavPass,
                account.deviceId,
                Build.MODEL ?: "Android",
                "android",
                "Android - ",
                stateDir.absolutePath,
                account.jksvProfile,
                "newest",
                ffiGames,
            )

            val syncMethod = coreKt.getMethod("coreSyncAllGames", configCls)
            val res = syncMethod.invoke(null, ffiCfg)!!
            val ok = res.javaClass.getMethod("getOk").invoke(res) as Boolean
            val origin = res.javaClass.getMethod("getActiveOrigin").invoke(res) as String
            val errMsg = res.javaClass.getMethod("getErrorMessage").invoke(res) as String
            val conflicts = (res.javaClass.getMethod("getConflictsOpened").invoke(res) as Number).toInt()
            val outcomes = res.javaClass.getMethod("getOutcomes").invoke(res) as List<*>

            val summary = if (ok) {
                "${outcomes.size} jogo(s) verificado(s)" +
                    if (conflicts > 0) " · $conflicts conflito(s)" else ""
            } else {
                "Erro: $errMsg"
            }
            BridgeSyncResult(
                ok = ok,
                activeOrigin = origin,
                summary = summary,
                conflictsOpened = conflicts,
            )
        } catch (_: ClassNotFoundException) {
            BridgeSyncResult(
                ok = false,
                activeOrigin = account.webdavUrls.firstOrNull().orEmpty(),
                summary = "Biblioteca nativa memcard-core ainda não empacotada neste build.",
            )
        } catch (e: Exception) {
            BridgeSyncResult(
                ok = false,
                activeOrigin = account.webdavUrls.firstOrNull().orEmpty(),
                summary = "Falha no sync: ${e.cause?.message ?: e.message}",
            )
        }
    }
}
