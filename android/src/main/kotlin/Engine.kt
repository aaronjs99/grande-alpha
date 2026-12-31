package io.github.aaronjs99.grandealpha

import android.content.Context
import androidx.annotation.WorkerThread
import androidx.core.content.edit
import com.chaquo.python.PyException
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject

private const val STOP_AT = "stop"
private const val TRIES = "tries"
private const val HELD = "held" // The owner ended GRANDE in Android's list; only he lets the session go on again.
private const val BEGAN = "began"
private val ENDING = setOf("stop", "app_stop_fallback", "shutdown", "revoke", "app_sign_out")

/** GRANDE's Python code, which lives as long as this process. */
object Engine {
    @Volatile private var app: PyObject? = null

    /** Nothing of GRANDE can trade before this. */
    val running get() = app != null

    /** Answers one request of the page, JSON in and out. The first one starts Python, which takes seconds. */
    @WorkerThread
    fun answer(context: Context, operation: String, payload: String): String {
        // The process may end before Python has saved a STOP. So it is noted here first, until it is done or the owner starts anew.
        val notes = context.notes
        val earlier = notes.getLong(STOP_AT, 0)
        if (operation in ENDING) notes.edit(commit = true) { putLong(STOP_AT, System.currentTimeMillis()) }
        val python = started(context.applicationContext)
        if (TRIES in notes) notes.edit { remove(TRIES) }
        val answer = python.callAttr("answer", operation, payload).toString()
        if (operation in ENDING || operation in setOf("start", "app_resume") && notes.getLong(STOP_AT, 0) == earlier)
            notes.edit(commit = true) { remove(STOP_AT); remove(HELD) }
        return answer
    }

    /** Whether the owner has pressed STOP, but nothing says that it was saved. */
    fun stopPending(context: Context) = STOP_AT in context.notes

    /** Kept until the owner resumes, starts or stops. */
    fun hold(context: Context) = context.notes.edit(commit = true) { putBoolean(HELD, true) }

    /** A new run of the service begins; only an end after this one is its end. */
    fun noteRun(context: Context) = context.notes.edit { putLong(BEGAN, System.currentTimeMillis()) }

    fun began(context: Context) = context.notes.getLong(BEGAN, 0)

    /** Goes on with the saved session, and returns what to tell the owner where it does not. Python counts how often; what ends
        the process before Python runs is counted here. */
    @WorkerThread
    fun goOn(context: Context): JSONObject? {
        val tries = context.notes.getInt(TRIES, 0)
        check(tries < 3) { "GRANDE ended while it was starting" }
        context.notes.edit(commit = true) { putInt(TRIES, tries + 1) }
        started(context.applicationContext)
        if (stopPending(context)) return null // STOP may have come while Python started.
        return JSONObject(answer(context, "app_continue", JSONObject().put("ended_by_owner", HELD in context.notes).toString()))
            .optJSONObject("call")
    }

    private val Context.notes get() = getSharedPreferences("engine", Context.MODE_PRIVATE)

    @Synchronized
    private fun started(context: Context): PyObject = app ?: run {
        if (!Python.isStarted()) Python.start(AndroidPlatform(context))
        val python = Python.getInstance()
        // On Android this is GRANDEAlpha in the app's private files; asked for, so that all parts use one folder.
        val folder = python.getModule("grande_alpha.configuration.config").callAttr("data_dir")
        python.getModule("grande_alpha.interfaces.phone").callAttr("PhoneApp", folder, Shell(context)).also {
            it.callAttr("prepare")
            app = it
        }
    }
}

/** What the owner should read. Python's message begins with the name of the exception's class. */
val Throwable.reason: String
    get() {
        val text = message ?: toString()
        return (if (this is PyException) text.substringAfter(": ") else text).ifBlank { text }
    }
