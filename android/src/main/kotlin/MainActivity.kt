package io.github.aaronjs99.grandealpha

import android.Manifest.permission.POST_NOTIFICATIONS
import android.annotation.SuppressLint
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.util.Log
import android.view.View
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.SystemBarStyle
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.core.graphics.Insets
import androidx.core.net.toUri
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.lifecycle.Lifecycle
import androidx.webkit.WebViewAssetLoader
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import org.json.JSONObject
import org.json.JSONTokener
import java.lang.ref.WeakReference
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger

private const val ORIGIN = "https://${WebViewAssetLoader.DEFAULT_DOMAIN}"
private const val PAGE = "$ORIGIN/assets/index.html"

/** GRANDE's page, and the answers that only Android knows. */
class MainActivity : ComponentActivity() {
    private var web: WebView? = null
    private var covered = Insets.NONE
    @Volatile private var signingIn = false

    private val back = object : OnBackPressedCallback(false) {
        override fun handleOnBackPressed() {
            web?.goBack()
        }
    }

    private val notificationQuestion = registerForActivityResult(RequestPermission()) { allowed ->
        // Android shows its question twice at most; after that only its settings help.
        if (!allowed && !shouldShowRequestPermissionRationale(POST_NOTIFICATIONS)) openNotificationSettings()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Light icons and no strip behind them, whatever the theme: the page begins with the night sky.
        enableEdgeToEdge(SystemBarStyle.dark(Color.TRANSPARENT), SystemBarStyle.dark(Color.TRANSPARENT))
        current = WeakReference(this)
        if (WebViewCompat.getCurrentWebViewPackage(this) != null && WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
            val frame = FrameLayout(this)
            ViewCompat.setOnApplyWindowInsetsListener(frame, ::fit)
            web = pageView().also(frame::addView)
            setContentView(frame)
            onBackPressedDispatcher.addCallback(this, back)
        } else {
            setContentView(TextView(this).apply {
                setText(R.string.no_webview)
                setTextColor(Color.WHITE)
                setBackgroundResource(R.color.night)
                setPadding(60, 300, 60, 60)
            })
        }
    }

    override fun onResume() {
        super.onResume()
        signingIn = false
        EngineService.renew(this)
        tellDevice()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        tellDevice()
    }

    override fun onDestroy() {
        web?.destroy()
        super.onDestroy()
    }

    // ---- The page ----

    // GRANDE's own page is the only one that loads, and onCreate has asked for the feature.
    @SuppressLint("SetJavaScriptEnabled", "RequiresFeature")
    private fun pageView() = WebView(this).apply {
        setBackgroundColor(Color.TRANSPARENT)
        settings.javaScriptEnabled = true
        settings.allowFileAccess = false
        settings.allowContentAccess = false
        settings.textZoom = 100 // The page sizes its text itself, from font_scale.
        webViewClient = Client()
        WebViewCompat.addWebMessageListener(this, "GrandeHost", setOf(ORIGIN)) { _, message, _, isMainFrame, reply ->
            if (isMainFrame) requests.execute {
                val request = JSONObject(message.data!!)
                val signIn = request.opt("operation") == "connect"
                if (signIn) signIns.incrementAndGet()
                val answer = answer(request)
                runOnUiThread {
                    if (signIn && signIns.decrementAndGet() == 0) returnFromBrowser() // Else a newer one stands in the browser.
                    reply.postMessage(answer)
                }
            }
        }
        loadUrl(PAGE)
    }

    private inner class Client : WebViewClient() {
        private val files = WebViewAssetLoader.Builder()
            .addPathHandler("/assets/", WebViewAssetLoader.AssetsPathHandler(this@MainActivity)).build()

        /** Nothing for the page comes from the network. */
        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? =
            files.shouldInterceptRequest(request.url) ?: when (request.url.scheme) {
                "http", "https" -> WebResourceResponse("text/plain", "utf-8", 403, "Forbidden", emptyMap(), "".byteInputStream())
                else -> null
            }

        /** Links to other sites open outside the app. */
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            if (request.url.toString() == PAGE) return false
            if (request.url.scheme == "https") open(Intent(Intent.ACTION_VIEW, request.url))
            return true
        }

        override fun onPageCommitVisible(view: WebView, url: String) = tellInsets()

        override fun doUpdateVisitedHistory(view: WebView, url: String, isReload: Boolean) {
            back.isEnabled = view.canGoBack()
        }

        /** Without an answer Android would end the whole process, and a running session with it. */
        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            recreate()
            return true
        }
    }

    private fun answer(request: JSONObject): String {
        val answer = JSONObject().put("id", request.opt("id"))
        try {
            val result = result(request.getString("operation"), request.getJSONObject("payload"))
            answer.put("ok", true).put("result", result)
        } catch (error: Exception) {
            Log.w("GRANDE", "${request.opt("operation")} failed", error)
            answer.put("ok", false).put("error", error.reason)
        }
        return answer.toString()
    }

    private fun result(operation: String, payload: JSONObject): Any = when (operation) {
        "app_device" -> device()
        "app_battery_settings" -> JSONObject().also { openBatterySettings() }
        "app_bars" -> JSONObject().also { runOnUiThread { darkenIcons(payload.getString("icons") == "dark") } }
        "app_notification_settings" -> JSONObject().also { runOnUiThread(::askForNotifications) }
        "app_licences" -> JSONObject().put("text", assets.open("licences.txt").reader().use { it.readText() })
        else -> JSONTokener(Engine.answer(this, operation, payload.toString())).nextValue()
    }

    /** The page draws behind the bars and a camera, and is told how much they cover. Only the keyboard makes it smaller. */
    private fun fit(frame: View, insets: WindowInsetsCompat): WindowInsetsCompat {
        val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
        val keyboard = insets.getInsets(WindowInsetsCompat.Type.ime()).bottom
        frame.setPadding(0, 0, 0, keyboard)
        covered = Insets.of(bars.left, bars.top, bars.right, if (keyboard > 0) 0 else bars.bottom)
        tellInsets()
        return WindowInsetsCompat.CONSUMED
    }

    private fun tellInsets() {
        val sizes = with(covered) { mapOf("--top" to top, "--right" to right, "--bot" to bottom, "--left" to left) }
            .mapValues { (_, pixels) -> "${pixels / resources.displayMetrics.density}px" }
        run("for (const [name, size] of Object.entries(${JSONObject(sizes)})) document.documentElement?.style.setProperty(name, size)")
    }

    /** The clock and the gesture bar have to be readable on what the page has painted: light on the sky, dark on paper. */
    private fun darkenIcons(dark: Boolean) = WindowCompat.getInsetsController(window, window.decorView).run {
        isAppearanceLightStatusBars = dark
        isAppearanceLightNavigationBars = dark
    }

    /** Something that app_device tells may have changed. */
    private fun tellDevice() = run("dispatchEvent(new Event('grandedevice'))")

    private fun run(script: String) {
        web?.evaluateJavascript(script, null)
    }

    /** False if no app shows this page. An exception on the main thread would end the app, and a running session with it. */
    private fun open(page: Intent): Boolean = try {
        startActivity(page)
        true
    } catch (error: ActivityNotFoundException) {
        Log.w("GRANDE", "Nothing opens this page", error)
        false
    }

    // ---- Android's settings ----

    private val unrestricted get() = getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)

    private fun device() = JSONObject()
        .put("starting", !Engine.running)
        .put("version", packageManager.getPackageInfo(packageName, 0).versionName)
        .put("battery_unrestricted", unrestricted)
        .put("battery_restricted", EngineService.restricted(this))
        .put("notifications_allowed", EngineService.heard(this))
        .put("font_scale", resources.configuration.fontScale.toString().toDouble())
        .put("dark", resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES)

    @SuppressLint("BatteryLife") // While the phone lies still, Android cuts restricted apps off the network: a session could not sell.
    private fun openBatterySettings() = check(open(when {
        EngineService.restricted(this) -> Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, "package:$packageName".toUri())
        unrestricted -> Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)
        else -> Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, "package:$packageName".toUri())
    })) { "This phone does not open that page. Look for GRANDE Alpha's battery use in Android's settings" }

    private fun askForNotifications() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && checkSelfPermission(POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            notificationQuestion.launch(POST_NOTIFICATIONS)
        } else {
            openNotificationSettings()
        }
    }

    private fun openNotificationSettings() =
        open(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName))

    // ---- The sign-in in the browser ----

    /** A browser tab on top of the page, so that closing it leads back here. The browser is named, because another app may claim the link. */
    private fun openSignIn(url: String): Boolean {
        val anyPage = Intent(Intent.ACTION_VIEW, "https://".toUri()).addCategory(Intent.CATEGORY_BROWSABLE)
        val browser = packageManager.resolveActivity(anyPage, PackageManager.MATCH_DEFAULT_ONLY)?.activityInfo?.packageName
        val tab = Intent(Intent.ACTION_VIEW, url.toUri())
            .putExtras(Bundle().apply { putBinder("android.support.customtabs.extra.SESSION", null) })
        signingIn = open(tab.setPackage(browser)) || open(tab.setPackage(null)) // Several browsers and no default: Android asks which one.
        return signingIn
    }

    /** The page shows how the sign-in ended. Where Android does not allow the return, a notification offers it. */
    private fun returnFromBrowser() {
        if (!signingIn) return
        startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
        window.decorView.postDelayed({
            if (signingIn) EngineService.alert(this, "Sign-in finished", "Tap to return.")
        }, 2000)
    }

    companion object {
        private val requests = Executors.newCachedThreadPool()
        private val signIns = AtomicInteger()
        private var current = WeakReference<MainActivity>(null)

        /** The page, if it is on the screen. */
        val visible get() = current.get()?.takeIf { it.lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED) }

        /** Android opens nothing for an app in the background. */
        fun browse(url: String): Boolean = visible?.openSignIn(url) ?: false
    }
}
