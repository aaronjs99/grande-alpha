package io.github.aaronjs99.grandealpha

import android.annotation.SuppressLint
import android.app.ActivityManager
import android.app.AlarmManager
import android.app.ApplicationExitInfo
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.database.DatabaseUtils
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteDatabaseCorruptException
import android.database.sqlite.SQLiteException
import android.os.Build
import android.os.ConditionVariable
import android.os.IBinder
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import java.io.File
import kotlin.concurrent.thread

private const val STOP = "STOP"
private const val SESSION = 1
private const val INTERRUPTED = 2

/** Keeps the process and the processor awake while a worker lives, and shows the owner that it does. */
class EngineService : Service() {
    private val awake by lazy {
        getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "GRANDEAlpha:session")
            .apply { setReferenceCounted(false) }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    // A session may last all day; the lock ends with the service. ServiceCompat knows which types an Android version has.
    @SuppressLint("WakelockTimeout", "InlinedApi")
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when {
            intent?.action == STOP -> stop(startId)
            workers == 0 -> if (!goOn(this)) stopSelf(startId) // The process ended, and Android started this service again.
            else -> {
                ServiceCompat.startForeground(this, SESSION, session(this), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
                awake.acquire()
                foreground.open()
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        awake.release()
        super.onDestroy()
    }

    private fun stop(startId: Int) {
        show(this, line.copy(title = "Stopping", text = if (line.live) "Orders can still fill" else ""))
        stopping = true
        thread(name = "stop") {
            try {
                Engine.answer(this, "stop", "{}")
            } catch (_: Exception) {
                saveStop(this)
            } finally {
                stopping = false
            }
            if (workers == 0) stopSelf(startId)
        }
    }

    /** What the standing notification tells; `live` when real money is at work. */
    data class Line(val title: String, val text: String = "", val live: Boolean = false)

    companion object {
        private val foreground = ConditionVariable()
        @Volatile private var workers = 0 // Two for a moment, if a new one starts before the last one's watch has ended.
        @Volatile private var line = Line("")
        @Volatile private var stopping = false // Until the engine has answered, its last state is not shown again.

        /** Whether a session that Android interrupted is just being continued. */
        @Volatile var continuing = false
            private set

        /** Returns once the service is in the foreground, so never call it on the main thread. Fails if Android does not allow it now. */
        fun serve(context: Context) {
            begin(context)
            foreground.block()
        }

        @Synchronized
        private fun begin(context: Context) {
            if (workers == 0) {
                line = Line("Starting")
                Engine.noteRun(context)
            }
            foreground.close()
            workers += 1
            try {
                ContextCompat.startForegroundService(context, Intent(context, EngineService::class.java))
            } catch (refusal: Exception) {
                workers -= 1
                throw refusal
            }
            watch(context)
        }

        @Synchronized
        fun rest(context: Context) {
            workers -= 1
            if (workers > 0) return
            context.stopService(Intent(context, EngineService::class.java))
            watch(context)
        }

        /** After the battery setting "Restricted" is lifted, only this brings a running service back to the foreground. */
        fun renew(context: Context) {
            if (workers > 0) context.startService(Intent(context, EngineService::class.java)) else goOn(context)
        }

        /** Android may end the process without a word, as at an update of its WebView. An alarm that outlives it asks after the session. */
        private fun watch(context: Context) {
            if (workers == 0) context.alarms.cancel(asking(context)) else ask(context, 15 * 60)
        }

        /** The alarm, so many seconds from now. It asks once. */
        private fun ask(context: Context, seconds: Long) =
            context.alarms.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, SystemClock.elapsedRealtime() + seconds * 1000, asking(context))

        private fun asking(context: Context) =
            PendingIntent.getBroadcast(context, 0, Intent(context, AfterRestart::class.java), PendingIntent.FLAG_IMMUTABLE)

        private val Context.alarms get() = getSystemService(AlarmManager::class.java)

        /** Goes on with a live session that Android has interrupted, within what the owner approved, or looks after a night order
            that was left resting. He is called only if that fails. True while it is under way; `then` runs once Android lets the
            service work, or when there is nothing to do. */
        fun goOn(context: Context, then: () -> Unit = {}): Boolean {
            watch(context)
            if (workers > 0 || !interrupted(context)) return false.also { then() }
            if (endedByOwner(context)) Engine.hold(context) // Asked before begin() notes a new run.
            try {
                begin(context) // At once: Android allows it only for a moment after a restart.
            } catch (refusal: Exception) {
                Log.w("GRANDE", "The session does not go on", refusal)
                call(context, "Android did not let GRANDE start again")
                return false.also { then() }
            }
            continuing = true
            thread(name = "continue") {
                foreground.block()
                then()
                var again = 0L
                try {
                    if (Engine.stopPending(context)) saveStop(context)
                    Engine.goOn(context)?.let {
                        call(context, it.getString("title"), it.getString("text"), it.getBoolean("quiet"))
                        again = it.getLong("again")
                    }
                } catch (failure: Exception) {
                    call(context, failure.reason)
                } finally {
                    continuing = false
                    rest(context)
                    // It was told without a sound, so it is told again when it can be acted on. A run that lives has its own alarm.
                    if (again > 0 && workers == 0) ask(context, again)
                }
            }
            return true
        }

        /** Android's own Stop leaves the alarm but tells the app nothing. An end of an earlier run is not this one's, and before
            Android 14 an update looked the same. */
        private fun endedByOwner(context: Context): Boolean {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return false
            val end = context.getSystemService(ActivityManager::class.java).getHistoricalProcessExitReasons(null, 0, 0)
                .firstOrNull { it.processName == context.packageName } ?: return false
            val updated = context.packageManager.getPackageInfo(context.packageName, 0).lastUpdateTime
            return end.reason == ApplicationExitInfo.REASON_USER_REQUESTED && end.timestamp > Engine.began(context) &&
                (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE || end.timestamp !in updated - 60_000..updated + 60_000)
        }

        /** A session that is still wanted, or a night order whose end nobody knows. Reads the records themselves, because
            starting Python takes long. */
        private fun interrupted(context: Context): Boolean = wanted(context) || resting(context)

        private fun wanted(context: Context) = recorded(context, "SELECT running FROM worker_control WHERE id=1")

        private fun resting(context: Context) = recorded(context,
            "SELECT COUNT(*) FROM equity_v1_night_orders n JOIN equity_v1_intents i ON i.ref=n.ref JOIN equity_v1_dispatch d ON d.ref=n.ref " +
                // Robinhood ends it within a day, so an older one is over whatever the records say.
                "WHERE i.state IN ('submitting','unknown','open') AND d.submitted_at>=strftime('%Y-%m-%dT%H:%M:%S','now','-1 day')")

        private fun recorded(context: Context, question: String): Boolean = try {
            SQLiteDatabase.openDatabase(File(context.filesDir, "GRANDEAlpha/grande_alpha.db").path, null, SQLiteDatabase.OPEN_READONLY) {
                /* The default would delete a damaged file. */
            }.use { DatabaseUtils.longForQuery(it, question, null) > 0 }
        } catch (_: SQLiteDatabaseCorruptException) { // Python says what is wrong with it.
            true
        } catch (_: SQLiteException) { // No session was ever started here.
            false
        }

        /** What Python could not word itself: nobody watches a session that is still wanted, or a night order that may rest. */
        private fun call(context: Context, reason: String) {
            val night = if (resting(context)) "A night order may still be open: cancel it in the Robinhood app." else ""
            if (wanted(context)) call(context, "Live session interrupted", "${reason.trimEnd('.')}. Nothing is checked, bought or sold " +
                "until you open GRANDE and resume. ${night.ifEmpty { "Check your orders in the Robinhood app." }}")
            else if (night.isNotEmpty()) call(context, "Night order may be open", night)
        }

        /** On the screen, the page says so itself. */
        private fun call(context: Context, title: String, text: String, quiet: Boolean = false) {
            if (MainActivity.visible == null) tell(context, Channel.Alerts, title, text, quiet, INTERRUPTED)
        }

        private fun saveStop(context: Context) {
            if (runCatching { Engine.answer(context, "app_stop_fallback", "{}") }.isSuccess)
                alert(context, "STOP is saved", "GRANDE's engine did not confirm it. Check your orders in the Robinhood app.")
            else alert(context, "STOP failed", "GRANDE may still trade. Use the Robinhood app now.")
        }

        /** Android's battery setting "Restricted" takes the service out of the foreground and cuts it off the network. */
        fun restricted(context: Context): Boolean =
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.P && context.getSystemService(ActivityManager::class.java).isBackgroundRestricted

        /** Whether the owner sees the session and hears its alarms. Android lets him block or silence each channel on its own,
            and choose no sound for the alerts at any importance. An alert that only vibrates is not heard on a table. */
        fun heard(context: Context): Boolean = NotificationManagerCompat.from(context).areNotificationsEnabled() &&
            Channel.entries.all { context.channel(it).importance >= it.least } &&
            !context.channel(Channel.Alerts).sound?.toString().isNullOrEmpty()

        fun show(context: Context, line: Line) {
            if (workers == 0 || stopping || line == this.line) return
            this.line = line
            if (line.live) context.notifications.cancel(INTERRUPTED) // It is watched again.
            context.notifications.notify(SESSION, session(context))
        }

        /** A separate notification that makes itself heard, unless it is `quiet`: then it only waits to be read. */
        fun alert(context: Context, title: String, text: String, quiet: Boolean = false) = tell(context, Channel.Alerts, title, text, quiet)

        /** One without a sound, for what needs nothing from the owner. */
        fun notice(context: Context, title: String, text: String) = tell(context, Channel.Session, title, text)

        /** Without an `id` of its own it is never replaced. Not counted from one: alerts of an earlier process may still be unread. */
        private fun tell(context: Context, channel: Channel, title: String, text: String, quiet: Boolean = false,
                         id: Int = System.currentTimeMillis().toInt()) {
            val told = notification(context, channel)
                .setContentTitle(title)
                .setContentText(text)
                .setPublicVersion(notification(context, channel).setContentTitle(title).build()) // No symbol, no amount.
                .setStyle(NotificationCompat.BigTextStyle().bigText(text))
                .setAutoCancel(true)
                .setSilent(quiet)
                .build()
            // Android silently drops new ones when too many wait unread.
            context.notifications.activeNotifications.filter { it.id != SESSION }.sortedBy { it.postTime }.dropLast(20)
                .forEach { context.notifications.cancel(it.id) }
            context.notifications.notify(id, told)
        }

        private fun session(context: Context): Notification {
            val stop = PendingIntent.getService(context, 0, Intent(context, EngineService::class.java).setAction(STOP), PendingIntent.FLAG_IMMUTABLE)
            return notification(context, Channel.Session)
                .setContentTitle(line.title)
                .setContentText(line.text)
                .setOngoing(true)
                .setShowWhen(false)
                .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
                .setContentIntent(opening(context, home = true))
                .addAction(0, STOP, stop)
                // As on the page: real money is the sky, play money is paper.
                .apply { if (line.live) setColorized(true).setColor(context.getColor(R.color.live)) }
                .build()
        }

        /** `least` is what the owner must leave to it: the session has to be shown, the alerts have to sound. */
        private enum class Channel(val importance: Int, val least: Int) {
            Session(NotificationManager.IMPORTANCE_LOW, NotificationManager.IMPORTANCE_MIN),
            Alerts(NotificationManager.IMPORTANCE_HIGH, NotificationManager.IMPORTANCE_DEFAULT)
        }

        /** Made when first asked for; what the owner has set for it stays. */
        private fun Context.channel(channel: Channel): NotificationChannel {
            val id = channel.name.lowercase()
            notifications.createNotificationChannel(NotificationChannel(id, channel.name, channel.importance))
            return notifications.getNotificationChannel(id)
        }

        private fun notification(context: Context, channel: Channel) = NotificationCompat.Builder(context, context.channel(channel).id)
            .setSmallIcon(R.drawable.mark)
            .setColor(context.getColor(R.color.sky))
            .setContentIntent(opening(context, home = false))

        /** The icon's own intent: it brings the app back as the owner left it, also with a mail on top of it. With `home` the page
            then goes Home. Android tells two such intents apart by the number, not by what they carry. */
        private fun opening(context: Context, home: Boolean): PendingIntent {
            val open = context.packageManager.getLaunchIntentForPackage(context.packageName)!!.putExtra(HOME, home)
            return PendingIntent.getActivity(context, if (home) 1 else 0, open, PendingIntent.FLAG_IMMUTABLE)
        }

        private val Context.notifications get() = getSystemService(NotificationManager::class.java)
    }
}

/** Asked after what ends a session without starting the service again: an update of the app, a restart of the phone, and by the alarm of `watch`. */
@SuppressLint("UnsafeProtectedBroadcastReceiver") // Not exported, so only Android can call it.
class AfterRestart : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED && reopened(context)) return
        val awake = goAsync() // Else the phone may fall asleep again before the service holds it awake.
        EngineService.goOn(context, awake::finish)
    }

    /** Since Android 15 the news of a restart also comes when the owner opens the app after Force stop. Then the app itself goes on. */
    private fun reopened(context: Context) = Build.VERSION.SDK_INT >= Build.VERSION_CODES.VANILLA_ICE_CREAM &&
        context.getSystemService(ActivityManager::class.java).getHistoricalProcessStartReasons(1).firstOrNull()?.wasForceStopped() == true
}
