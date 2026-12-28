package com.memcard.android.data.security

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Armazena segredos (ApiToken e credenciais WebDAV) cifrados com AES-256-GCM
 * respaldados exclusivamente pelo Android Keystore. Nunca grava segredos em SQLite ou logs.
 */
class SecretStore(context: Context) {
    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    fun saveApiToken(token: String) = putEncrypted(KEY_API_TOKEN, token)
    fun getApiToken(): String? = getDecrypted(KEY_API_TOKEN)

    fun saveWebDavCredentials(baseUrl: String, username: String, password: String) {
        putEncrypted(KEY_WEBDAV_URL, baseUrl)
        putEncrypted(KEY_WEBDAV_USER, username)
        putEncrypted(KEY_WEBDAV_PASS, password)
    }

    fun getWebDavBaseUrl(): String? = getDecrypted(KEY_WEBDAV_URL)
    fun getWebDavUsername(): String? = getDecrypted(KEY_WEBDAV_USER)
    fun getWebDavPassword(): String? = getDecrypted(KEY_WEBDAV_PASS)

    fun saveServerUrl(url: String) = prefs.edit().putString(KEY_SERVER_URL, url.trimEnd('/')).apply()
    fun getServerUrl(): String? = prefs.getString(KEY_SERVER_URL, null)

    fun saveDeviceName(name: String) = prefs.edit().putString(KEY_DEVICE_NAME, name).apply()
    fun getDeviceName(): String = prefs.getString(KEY_DEVICE_NAME, android.os.Build.MODEL) ?: "Android"

    fun saveDeviceSlug(slug: String) = prefs.edit().putString(KEY_DEVICE_SLUG, slug).apply()
    fun getDeviceSlug(): String = prefs.getString(KEY_DEVICE_SLUG, "android") ?: "android"

    fun isPaired(): Boolean = !getServerUrl().isNullOrBlank() && !getApiToken().isNullOrBlank()

    fun clearAll() {
        prefs.edit().clear().apply()
    }

    private fun getOrCreateKey(): SecretKey {
        val ks = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
        val existing = ks.getKey(KEY_ALIAS, null) as? SecretKey
        if (existing != null) return existing
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, ANDROID_KEYSTORE)
        gen.init(
            KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build(),
        )
        return gen.generateKey()
    }

    private fun putEncrypted(key: String, value: String) {
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
        val iv = cipher.iv
        val ct = cipher.doFinal(value.toByteArray(Charsets.UTF_8))
        val combined = ByteArray(iv.size + ct.size)
        System.arraycopy(iv, 0, combined, 0, iv.size)
        System.arraycopy(ct, 0, combined, iv.size, ct.size)
        prefs.edit().putString(key, Base64.encodeToString(combined, Base64.NO_WRAP)).apply()
    }

    private fun getDecrypted(key: String): String? {
        val encoded = prefs.getString(key, null) ?: return null
        return runCatching {
            val combined = Base64.decode(encoded, Base64.NO_WRAP)
            if (combined.size <= GCM_IV_LENGTH) return null
            val iv = combined.copyOfRange(0, GCM_IV_LENGTH)
            val ct = combined.copyOfRange(GCM_IV_LENGTH, combined.size)
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.DECRYPT_MODE, getOrCreateKey(), GCMParameterSpec(128, iv))
            String(cipher.doFinal(ct), Charsets.UTF_8)
        }.getOrNull()
    }

    companion object {
        private const val PREFS_NAME = "memcard_secrets_encrypted"
        private const val ANDROID_KEYSTORE = "AndroidKeyStore"
        private const val KEY_ALIAS = "memcard_keystore_v1"
        private const val TRANSFORMATION = "AES/GCM/NoPadding"
        private const val GCM_IV_LENGTH = 12
        private const val KEY_API_TOKEN = "enc_api_token"
        private const val KEY_WEBDAV_URL = "enc_webdav_url"
        private const val KEY_WEBDAV_USER = "enc_webdav_user"
        private const val KEY_WEBDAV_PASS = "enc_webdav_pass"
        private const val KEY_SERVER_URL = "server_url"
        private const val KEY_DEVICE_NAME = "device_name"
        private const val KEY_DEVICE_SLUG = "device_slug"
    }
}
