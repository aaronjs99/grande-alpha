package io.github.aaronjs99.grandealpha

import android.annotation.SuppressLint
import android.app.ActivityManager
import android.app.AlarmManager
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
import android.database.sqlite.SQLiteException
import android.os.Build
import android.os.ConditionVariable
import android.os.IBinder
import android.os.PowerManager
import android.os.SystemClock
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import java.io.File
import kotlin.concurrent.thread

private const val STOP = "STOP"
private const val SESSION = 1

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
            workers == 0 -> { // The process ended, and Android started this service again.
                tellIfInterrupted(this)
                stopSelf(startId)
            }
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
                val saved = runCatching { Engine.answer(this, "app_stop_fallback", "{}") }.isSuccess
                if (saved) alert(this, "STOP is saved", "GRANDE's engine did not confirm it. Check your orders in the Robinhood app.")
                else alert(this, "STOP failed", "GRANDE may still trade. Use the Robinhood app now.")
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

        /** Returns once the service is in the foreground. Fails if Android does not allow it now. */
        @Synchronized
        fun serve(context: Context) {
            if (workers == 0) line = Line("Starting")
            foreground.close()
            workers += 1
            try {
                ContextCompat.startForegroundService(context, Intent(context, EngineService::class.java))
            } catch (refusal: Exception) {
                workers -= 1
                throw refusal
            }
            foreground.block()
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
            if (workers > 0) context.startService(Intent(context, EngineService::class.java))
        }

        /** Android may end the process without a word, as at an update of its WebView. An alarm that outlives it asks after the session. */
        private fun watch(context: Context) {
            val ask = PendingIntent.getBroadcast(context, 0, Intent(context, AfterRestart::class.java), PendingIntent.FLAG_IMMUTABLE)
            val alarms = context.getSystemService(AlarmManager::class.java)
            if (workers == 0) return alarms.cancel(ask)
            alarms.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, SystemClock.elapsedRealtime() + 15 * 60_000, ask)
        }

        /** Only the owner continues a session, so this just calls him. It reads the record itself, because starting Python takes long. */
        fun tellIfInterrupted(context: Context) {
            watch(context)
            if (workers > 0 || MainActivity.visible != null) return // The page tells him itself.
            val records = File(context.filesDir, "GRANDEAlpha/grande_alpha.db").path
            val running = try {
                SQLiteDatabase.openDatabase(records, null, SQLiteDatabase.OPEN_READONLY) { /* The default would delete a damaged file. */ }
                    .use { DatabaseUtils.longForQuery(it, "SELECT running FROM worker_control WHERE id=1", null) == 1L }
            } catch (_: SQLiteException) { // No session was ever started here.
                false
            }
            if (running) alert(context, "Live session interrupted",
                "Nothing is checked, bought or sold until you open GRANDE and continue. Check your orders in the Robinhood app.")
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
            context.notifications.notify(SESSION, session(context))
        }

        /** A separate notification that makes itself heard, unless it is `quiet`: then it only waits to be read. */
        fun alert(context: Context, title: String, text: String, quiet: Boolean = false) {
            val alert = notification(context, Channel.Alerts)
                .setContentTitle(title)
                .setContentText(text)
                .setPublicVersion(notification(context, Channel.Alerts).setContentTitle(title).build()) // No symbol, no amount.
                .setStyle(NotificationCompat.BigTextStyle().bigText(text))
                .setAutoCancel(true)
                .setSilent(quiet)
                .build()
            // Android silently drops new ones when too many wait unread.
            context.notifications.activeNotifications.filter { it.id != SESSION }.sortedBy { it.postTime }.dropLast(20)
                .forEach { context.notifications.cancel(it.id) }
            // Not counted from one: alerts of an earlier process may still be unread.
            context.notifications.notify(System.currentTimeMillis().toInt(), alert)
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
    override fun onReceive(context: Context, intent: Intent) = EngineService.tellIfInterrupted(context)
}
