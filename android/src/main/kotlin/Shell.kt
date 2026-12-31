package io.github.aaronjs99.grandealpha

import android.content.Context

/** What Android offers to GRANDE's Python code, which calls this from threads of its own. */
class Shell(private val context: Context) {
    private val vault = Vault(context)

    fun serve() = EngineService.serve(context)
    fun show(title: String, text: String, live: Boolean) = EngineService.show(context, EngineService.Line(title, text, live))
    fun rest() = EngineService.rest(context)
    fun alert(title: String, text: String, quiet: Boolean) = EngineService.alert(context, title, text, quiet)
    fun notice(title: String, text: String) = EngineService.notice(context, title, text)
    /** The setting of Android that no live session may run under, told to the owner; empty without one. */
    fun hindrance(): String = when {
        EngineService.restricted(context) -> "Android's battery setting for GRANDE Alpha is Restricted. That stops its checks. Choose another one."
        !EngineService.heard(context) -> "GRANDE's notifications are off or its alerts are silent. You would miss its alarms. Change that in Android's settings."
        else -> ""
    }

    fun read(name: String): String? = vault.read(name)
    fun write(name: String, value: String) = vault.write(name, value)
    fun remove(name: String): Boolean = vault.remove(name)
}
