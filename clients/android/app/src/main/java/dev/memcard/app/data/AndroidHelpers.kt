package dev.memcard.app.data

import org.json.JSONObject

object LogRedactor {
    private val TOKEN_REGEX = Regex("""(mc_(?:pair_)?[A-Za-z0-9_-]{8,})""")
    private val AUTH_HEADER_REGEX = Regex("""(?i)(Authorization:\s*(?:Bearer|Basic)\s+)[^\s"']+""")
    private val PASSWORD_JSON_REGEX = Regex("""(?i)("password"\s*:\s*")[^"]*(")""")

    fun redact(raw: String): String {
        var out = TOKEN_REGEX.replace(raw, "<redacted-token>")
        out = AUTH_HEADER_REGEX.replace(out, "$1<redacted>")
        out = PASSWORD_JSON_REGEX.replace(out, "$1<redacted>$2")
        return out
    }
}

data class ParsedQrPairing(
    val panelUrl: String,
    val code: String,
    val webdavUrls: List<String>,
)

object QrPairingParser {
    /**
     * Aceita o JSON gerado pelo modal do painel (`{"v":1,"code":"mc_pair_...","panel_urls":[...]}`)
     * ou uma string simples de código `mc_pair_...`.
     */
    fun parse(rawInput: String, fallbackPanelUrl: String = ""): ParsedQrPairing? {
        val trimmed = rawInput.trim()
        if (trimmed.isEmpty()) return null

        if (trimmed.startsWith("{")) {
            return try {
                val obj = JSONObject(trimmed)
                val code = obj.optString("code", "").trim()
                if (!code.startsWith("mc_pair_")) return null
                val panelArr = obj.optJSONArray("panel_urls")
                val panelUrl = if (panelArr != null && panelArr.length() > 0) {
                    panelArr.getString(0).trim().trimEnd('/')
                } else {
                    fallbackPanelUrl.trim().trimEnd('/')
                }
                val davArr = obj.optJSONArray("webdav_urls")
                val davUrls = buildList {
                    if (davArr != null) {
                        for (i in 0 until davArr.length()) {
                            val u = davArr.optString(i, "").trim().trimEnd('/')
                            if (u.isNotEmpty()) add(u)
                        }
                    }
                }
                if (panelUrl.isEmpty()) return null
                ParsedQrPairing(panelUrl = panelUrl, code = code, webdavUrls = davUrls)
            } catch (_: Exception) {
                null
            }
        }

        if (trimmed.startsWith("mc_pair_") && fallbackPanelUrl.isNotBlank()) {
            return ParsedQrPairing(
                panelUrl = fallbackPanelUrl.trim().trimEnd('/'),
                code = trimmed,
                webdavUrls = emptyList(),
            )
        }
        return null
    }
}

data class SafResolvedPath(
    val filesystemPath: String?,
    val isRestrictedAndroidData: Boolean,
    val warning: String?,
)

object SafPathHelper {
    /**
     * Converte URI SAF (`content://com.android.externalstorage.documents/tree/primary%3AGames%2FOdyssey`)
     * em caminho `/storage/emulated/0/...` e alerta se apontar para `Android/data` ou `Android/obb`.
     */
    fun resolveTreeUri(uriString: String): SafResolvedPath {
        val decoded = java.net.URLDecoder.decode(uriString, "UTF-8")
        val marker = "/tree/primary:"
        val idx = decoded.indexOf(marker)
        if (idx < 0) {
            return SafResolvedPath(
                filesystemPath = null,
                isRestrictedAndroidData = false,
                warning = "Pasta fora do armazenamento interno principal — selecione uma pasta em /storage/emulated/0/.",
            )
        }
        val rel = decoded.substring(idx + marker.length).trim('/')
        val full = if (rel.isEmpty()) "/storage/emulated/0" else "/storage/emulated/0/$rel"
        val low = rel.lowercase()
        val restricted = low == "android/data" || low.startsWith("android/data/") ||
            low == "android/obb" || low.startsWith("android/obb/")
        return if (restricted) {
            SafResolvedPath(
                filesystemPath = full,
                isRestrictedAndroidData = true,
                warning = "No Android 11+ sem root, a pasta Android/data é bloqueada pelo sistema. Configure o recomp/emulador para salvar fora de Android/data (ex.: /storage/emulated/0/Games).",
            )
        } else {
            SafResolvedPath(filesystemPath = full, isRestrictedAndroidData = false, warning = null)
        }
    }
}
