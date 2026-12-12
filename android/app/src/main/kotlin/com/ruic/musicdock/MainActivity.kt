package com.ruic.musicdock

import android.Manifest
import android.annotation.SuppressLint
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.webkit.WebView
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import java.net.HttpURLConnection
import java.net.URL

/**
 * 唯一界面：一个铺满的 WebView，加载本机服务。
 *
 * 前端就是仓库里的 `web/`，和桌面浏览器打开的是同一份，没有第二套 UI。
 * 原生侧只补 WebView 做不到的三件事：后台播放、系统曲库导出、前台服务保活。
 *
 * 安全区处理：`enableEdgeToEdge()` 之后内容会画到状态栏/导航栏底下，
 * 这里把 insets 作为 padding 交给 WebView，CSS 里的
 * `env(safe-area-inset-*)` 才能真正生效。
 */
class MainActivity : ComponentActivity() {

    private lateinit var webView: WebView

    private val notificationPermission =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // targetSdk 35 强制 edge-to-edge，必须显式开启
        enableEdgeToEdge()

        ServerService.start(this)

        webView = WebView(this).apply {
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                // 页面全部来自本机 127.0.0.1，不需要放开本地文件与 content 访问
                allowFileAccess = false
                allowContentAccess = false
                mediaPlaybackRequiresUserGesture = false
            }
            addJavascriptInterface(MusicDockBridge.JsBridge(), "MusicDockNative")
        }
        MusicDockBridge.attachWebView(webView)
        setContentView(webView)

        ViewCompat.setOnApplyWindowInsetsListener(webView) { view, insets ->
            val bars = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout()
            )
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            insets
        }

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            notificationPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
        }

        // Python 起服务要几秒，轮询健康检查再加载，避免白屏
        loadWhenReady(attempts = 40)

        // Android 13+ 的预测性返回不再回调 onBackPressed，必须用回调对象接管
        onBackPressedDispatcher.addCallback(
            this,
            object : OnBackPressedCallback(true) {
                override fun handleOnBackPressed() {
                    if (webView.canGoBack()) webView.goBack() else finish()
                }
            },
        )
    }

    private fun loadWhenReady(attempts: Int) {
        if (attempts <= 0) {
            webView.loadData(
                "<h1>本地服务启动失败</h1><p>请重新打开应用；详细原因见通知栏。</p>",
                "text/html",
                "utf-8",
            )
            return
        }
        webView.postDelayed({
            Thread {
                val ready = probeHealth()
                runOnUiThread {
                    if (ready) webView.loadUrl(baseUrl())
                    else loadWhenReady(attempts - 1)
                }
            }.start()
        }, 500)
    }

    private fun probeHealth(): Boolean = try {
        val connection = URL("${baseUrl()}/api/health").openConnection() as HttpURLConnection
        connection.connectTimeout = 800
        connection.readTimeout = 800
        connection.responseCode == 200
    } catch (error: Exception) {
        false
    }

    private fun baseUrl(): String = "http://127.0.0.1:${ServerService.PORT}"

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        // singleTask：再次点图标时把已有的界面带回前台，不重开服务
        webView.loadUrl(baseUrl())
    }
}
