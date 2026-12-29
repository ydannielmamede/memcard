package com.memcard.android.data.update

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.content.FileProvider
import com.memcard.android.data.network.MemCardApiClient
import com.memcard.android.data.network.MobileReleaseInfo
import com.memcard.android.data.security.SecretStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.net.URI

object SemVerComparator {
    fun parse(raw: String): List<Int> {
        val cleaned = raw.trim()
            .removePrefix("v")
            .removePrefix("V")
            .substringBefore('-')
            .substringBefore('+')
        if (cleaned.isEmpty()) return emptyList()
        return cleaned.split('.').map { seg ->
            seg.takeWhile { it.isDigit() }.toIntOrNull() ?: 0
        }
    }

    fun isNewer(remote: String, current: String): Boolean {
        val r = parse(remote)
        val c = parse(current)
        if (r.isEmpty()) return false
        val maxLen = maxOf(r.size, c.size)
        for (i in 0 until maxLen) {
            val rv = r.getOrElse(i) { 0 }
            val cv = c.getOrElse(i) { 0 }
            if (rv != cv) return rv > cv
        }
        return false
    }
}

sealed class UpdateCheckResult {
    data object UpToDate : UpdateCheckResult()
    data class Available(val release: MobileReleaseInfo) : UpdateCheckResult()
    data class Unavailable(val reason: String) : UpdateCheckResult()
    data class Error(val message: String) : UpdateCheckResult()
}

sealed class UpdateDownloadResult {
    data class Verified(val apkFile: File, val sha256: String) : UpdateDownloadResult()
    data class Failed(val reason: String) : UpdateDownloadResult()
}

sealed class InstallLaunchResult {
    data object Launched : InstallLaunchResult()
    data object PermissionRequired : InstallLaunchResult()
    data class Error(val message: String) : InstallLaunchResult()
}

class AppUpdater(
    private val apiClient: MemCardApiClient,
    private val secretStore: SecretStore?,
    private val updatesDir: File,
    private val serverUrlOverride: String? = null,
    private val apiTokenOverride: String? = null,
) {
    private fun resolvedServerUrl(): String? =
        (serverUrlOverride ?: secretStore?.getServerUrl())?.trimEnd('/')

    private fun resolvedApiToken(): String? =
        apiTokenOverride ?: secretStore?.getApiToken()

    suspend fun checkForUpdate(currentVersionName: String): UpdateCheckResult {
        val srv = resolvedServerUrl()
            ?: return UpdateCheckResult.Error("Dispositivo não pareado com servidor.")
        val tok = resolvedApiToken()
            ?: return UpdateCheckResult.Error("Token de API ausente.")
        val release = apiClient.fetchMobileRelease(srv, tok, forceRefresh = true)
            ?: return UpdateCheckResult.Error("Não foi possível consultar atualizações no servidor.")
        if (!release.available || release.downloadUrl.isBlank()) {
            return UpdateCheckResult.Unavailable("Nenhuma release mobile-apk disponível no servidor.")
        }
        return if (SemVerComparator.isNewer(release.version, currentVersionName)) {
            UpdateCheckResult.Available(release)
        } else {
            UpdateCheckResult.UpToDate
        }
    }

    suspend fun downloadAndVerify(
        release: MobileReleaseInfo,
        onProgress: (Long, Long) -> Unit = { _, _ -> },
    ): UpdateDownloadResult = withContext(Dispatchers.IO) {
        val expectedSha = release.sha256.trim().lowercase()
        if (!SHA256_REGEX.matches(expectedSha)) {
            return@withContext UpdateDownloadResult.Failed(
                "SHA-256 ausente ou inválido nos metadados da release — download bloqueado por segurança.",
            )
        }
        val srv = resolvedServerUrl()
            ?: return@withContext UpdateDownloadResult.Failed("Servidor não configurado.")
        val tok = resolvedApiToken()

        val absoluteUrl = if (release.downloadUrl.startsWith("/")) {
            "$srv${release.downloadUrl}"
        } else {
            release.downloadUrl
        }
        val sameOrigin = isSameOrigin(srv, absoluteUrl)
        updatesDir.mkdirs()

        val safeVersion = release.version.replace(Regex("[^a-zA-Z0-9._-]"), "_")
        val partFile = File(updatesDir, "memcard-update-$safeVersion.apk.part")
        val finalFile = File(updatesDir, "memcard-update-$safeVersion.apk")

        try {
            val (_, computedSha) = apiClient.downloadToFileWithSha256(
                url = absoluteUrl,
                apiToken = tok,
                sendAuthHeader = sameOrigin,
                destFile = partFile,
                onProgress = onProgress,
            )
            if (!computedSha.equals(expectedSha, ignoreCase = true)) {
                partFile.delete()
                finalFile.delete()
                return@withContext UpdateDownloadResult.Failed(
                    "Verificação SHA-256 falhou — arquivo descartado.",
                )
            }
            if (finalFile.exists()) finalFile.delete()
            if (!partFile.renameTo(finalFile)) {
                partFile.copyTo(finalFile, overwrite = true)
                partFile.delete()
            }
            updatesDir.listFiles()?.forEach { f ->
                if (f.name != finalFile.name && f.name.endsWith(".apk")) {
                    runCatching { f.delete() }
                }
            }
            UpdateDownloadResult.Verified(finalFile, computedSha)
        } catch (e: Throwable) {
            runCatching { partFile.delete() }
            UpdateDownloadResult.Failed(e.message ?: "Erro ao baixar atualização.")
        }
    }

    fun launchInstaller(context: Context, apkFile: File): InstallLaunchResult {
        if (!apkFile.isFile) {
            return InstallLaunchResult.Error("Arquivo APK não encontrado.")
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O &&
            !context.packageManager.canRequestPackageInstalls()
        ) {
            val permIntent = Intent(
                Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:${context.packageName}"),
            ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(permIntent)
            return InstallLaunchResult.PermissionRequired
        }
        return runCatching {
            val uri = FileProvider.getUriForFile(
                context,
                "${context.packageName}.fileprovider",
                apkFile,
            )
            val installIntent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(installIntent)
            InstallLaunchResult.Launched
        }.getOrElse { e ->
            InstallLaunchResult.Error(e.message ?: "Falha ao abrir instalador.")
        }
    }

    private fun isSameOrigin(serverUrl: String, targetUrl: String): Boolean = runCatching {
        val srv = URI(serverUrl)
        val tgt = URI(targetUrl)
        val srvPort = if (srv.port == -1) defaultPort(srv.scheme) else srv.port
        val tgtPort = if (tgt.port == -1) defaultPort(tgt.scheme) else tgt.port
        srv.scheme.equals(tgt.scheme, ignoreCase = true) &&
            srv.host.equals(tgt.host, ignoreCase = true) &&
            srvPort == tgtPort
    }.getOrDefault(false)

    private fun defaultPort(scheme: String?): Int =
        if (scheme.equals("https", ignoreCase = true)) 443 else 80

    companion object {
        private val SHA256_REGEX = Regex("^[0-9a-f]{64}$")
    }
}
