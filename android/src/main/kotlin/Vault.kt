package io.github.aaronjs99.grandealpha

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import android.util.Log
import androidx.core.content.edit
import java.security.GeneralSecurityException
import java.security.Key
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.spec.GCMParameterSpec

private const val KEYSTORE = "AndroidKeyStore"
private const val KEY = "vault"
private const val IV_BYTES = 12
private const val TAG_BITS = 128

/** The sign-in in a private file, encrypted with a key that never leaves Android's keystore. */
class Vault(context: Context) {
    private val values = context.getSharedPreferences("vault", Context.MODE_PRIVATE)
    private val keys = KeyStore.getInstance(KEYSTORE).apply { load(null) }

    /** Null also when Android lost the key: the owner then signs in again. */
    @Synchronized
    fun read(name: String): String? = try {
        val key = keys.getKey(KEY, null)
        val sealed = values.getString(name, null)?.let { Base64.decode(it, Base64.NO_WRAP) }
        if (key == null || sealed == null) null else {
            val cipher = cipher(name) { init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(TAG_BITS, sealed, 0, IV_BYTES)) }
            String(cipher.doFinal(sealed, IV_BYTES, sealed.size - IV_BYTES))
        }
    } catch (error: Exception) {
        Log.w("GRANDE", "The stored sign-in cannot be read", error)
        null
    }

    @Synchronized
    fun write(name: String, value: String) {
        fun sealing(key: Key) = cipher(name) { init(Cipher.ENCRYPT_MODE, key) }
        val cipher = try {
            sealing(keys.getKey(KEY, null) ?: newKey())
        } catch (_: GeneralSecurityException) {
            sealing(newKey())
        }
        val sealed = Base64.encodeToString(cipher.iv + cipher.doFinal(value.toByteArray()), Base64.NO_WRAP)
        // On disk before the worker goes on: Robinhood has already replaced the previous sign-in.
        check(values.edit().putString(name, sealed).commit()) { "The sign-in could not be saved on this phone" }
    }

    @Synchronized
    fun remove(name: String): Boolean = values.contains(name) && values.edit().remove(name).commit()

    /** The name is sealed with its value, so that no record can stand in for another. */
    private fun cipher(name: String, init: Cipher.() -> Unit): Cipher =
        Cipher.getInstance("AES/GCM/NoPadding").apply { init(); updateAAD(name.toByteArray()) }

    /** Replaces a lost key; what was encrypted with it cannot be read any more. */
    private fun newKey(): Key {
        val use = KeyGenParameterSpec.Builder(KEY, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .build()
        val key = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE).run { init(use); generateKey() }
        values.edit { clear() }
        return key
    }
}
