package io.github.aaronjs99.grandealpha

import android.content.Context

/** What Android offers to GRANDE's Python code, which calls this from threads of its own. */
class Shell(private val context: Context) {
    private val vault = Vault(context)

    fun serve() = EngineService.serve(context)
    fun show(text: String) = EngineService.show(context, text)
    fun rest() = EngineService.rest(context)
    fun alert(title: String, text: String) = EngineService.alert(context, title, text)
    /** The setting of Android that no live session may run under, told to the owner; empty without one. */
    fun hindrance(): String = when {
        EngineService.restricted(context) -> "Android's battery setting for GRANDE Alpha is Restricted, so Android would stop its checks. Choose another one first."
        !EngineService.heard(context) -> "GRANDE's notifications are off or its alerts are silent, so you would not hear its alarms. Change that in Android's settings first."
        else -> ""
    }

    fun browse(url: String): Boolean = MainActivity.browse(url)

    fun read(name: String): String? = vault.read(name)
    fun write(name: String, value: String) = vault.write(name, value)
    fun remove(name: String): Boolean = vault.remove(name)
}
