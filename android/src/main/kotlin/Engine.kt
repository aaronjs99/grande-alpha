package io.github.aaronjs99.grandealpha

import android.content.Context
import androidx.annotation.WorkerThread
import com.chaquo.python.PyException
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform

/** GRANDE's Python code, which lives as long as this process. */
object Engine {
    @Volatile private var app: PyObject? = null

    /** Nothing of GRANDE can trade before this. */
    val running get() = app != null

    /** Answers one request of the page, JSON in and out. The first one starts Python, which takes seconds. */
    @WorkerThread
    fun answer(context: Context, operation: String, payload: String): String =
        started(context.applicationContext).callAttr("answer", operation, payload).toString()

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
