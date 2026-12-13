package com.ruic.musicdock

import android.Manifest
import android.annotation.SuppressLint
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.text.TextUtils
import android.util.Log
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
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
 *
 * 启动体验：主题是纯黑底，以前 Python 服务没起来时用户看到的只有黑屏。
 * 现在先显示一个内联的加载页，就绪后再加载真正的前端；失败则给出可读的
 * 错误页和重试入口，任何时候都不会只剩一块黑屏。
 */
class MainActivity : ComponentActivity() {

    private lateinit var webView: WebView

    /** 是否已经加载过真正的应用页面。用来避免从通知/图标返回时把页面冲回首页。 */
    private var appLoaded = false

    private val notificationPermission =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    /** 读取公共音频集合的权限：卸载重装后，之前放进系统曲库的歌会失去属主关联，没有它播不出来。 */
    private val audioReadPermission =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    private fun ensureAudioReadPermission() {
        val permission = if (Build.VERSION.SDK_INT >= 33) {
            "android.permission.READ_MEDIA_AUDIO"
        } else {
            "android.permission.READ_EXTERNAL_STORAGE"
        }
        if (checkSelfPermission(permission) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            audioReadPermission.launch(permission)
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // targetSdk 35 强制 edge-to-edge，必须显式开启
        enableEdgeToEdge()

        ensureAudioReadPermission()

        // 调试包开 WebView 远程调试（chrome://inspect），发布包保持关闭
        if (applicationInfo.packageName.endsWith(".debug")) {
            WebView.setWebContentsDebuggingEnabled(true)
        }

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
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(
                    view: WebView,
                    request: WebResourceRequest,
                ): Boolean {
                    // 错误页里的「重试」链接走这个自定义 scheme，不依赖 JS 桥
                    if (request.url.scheme == "musicdock" && request.url.host == "retry") {
                        appLoaded = false
                        showLoading()
                        loadWhenReady(MAX_ATTEMPTS)
                        return true
                    }
                    return false
                }

                override fun onReceivedError(
                    view: WebView,
                    request: WebResourceRequest,
                    error: WebResourceError,
                ) {
                    if (request.isForMainFrame) {
                        showFailure("页面加载失败：${error.description}")
                    }
                }

                override fun onPageFinished(view: WebView, url: String) {
                    // 应用页加载完成后清掉历史栈里的 loading 页，避免返回键误退回去。
                    // 只在真正的应用 URL 上清，别动 loading/failure 页自身。
                    if (url.startsWith(baseUrl())) {
                        view.clearHistory()
                        // 界面（重新）加载完成后补一份原生播放状态。后台 Media3 服务
                        // 可能还在播，而 WebView 的 state 是全新的，不补就会出现
                        // 「通知栏/锁屏在播、界面却没有正在播放控件」。
                        // 立刻推一次 + 延迟再推一次，覆盖 app.js 异步初始化尚未就绪的情况。
                        PlaybackBridge.requestStateSync()
                        view.postDelayed({ PlaybackBridge.requestStateSync() }, 1200)
                    }
                }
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

        // 先给一屏加载提示，再轮询健康检查，避免黑屏
        showLoading()
        loadWhenReady(MAX_ATTEMPTS)

        // Android 13+ 的预测性返回不再回调 onBackPressed，必须用回调对象接管
        onBackPressedDispatcher.addCallback(
            this,
            object : OnBackPressedCallback(true) {
                override fun handleOnBackPressed() {
                    // 先问前端有没有打开的抽屉/弹窗/全屏播放器；有的话让前端关掉，
                    // 不要透传给 WebView.goBack()——否则会退回历史里的 loading 页。
                    webView.evaluateJavascript(
                        """
                        (function(){
                          try {
                            if (typeof window.__musicdockBack === "function")
                              return window.__musicdockBack() ? "handled" : "idle";
                          } catch (e) {}
                          return "idle";
                        })()
                        """.trimIndent(),
                    ) { result ->
                        if (result == "\"handled\"") return@evaluateJavascript
                        if (webView.canGoBack()) webView.goBack() else finish()
                    }
                }
            },
        )
    }

    private fun showLoading() {
        webView.loadDataWithBaseURL(
            baseUrl(),
            STATUS_PAGE
                .replace("__TITLE__", "正在启动本地服务")
                .replace("__BODY__", "首次启动需要解压运行环境，通常需要几秒到十几秒。")
                .replace("__ACTION__", ""),
            "text/html",
            "utf-8",
            null,
        )
    }

    private fun showFailure(message: String) {
        val safe = TextUtils.htmlEncode(message)
        val html = STATUS_PAGE
            .replace("__TITLE__", "本地服务启动失败")
            .replace(
                "__BODY__",
                "$safe<br><br>请查看通知栏的错误提示，或到 设置 → 应用 → 音乐坞 → 存储 清除数据后重试。",
            )
            .replace("__ACTION__", "<a href=\"musicdock://retry\">重试</a>")
        webView.loadDataWithBaseURL(baseUrl(), html, "text/html", "utf-8", null)
    }

    private fun loadWhenReady(attempts: Int) {
        if (attempts <= 0) {
            Log.e(TAG, "等待 Python 服务就绪超时")
            showFailure("本地服务在 ${MAX_ATTEMPTS / 2} 秒内没有就绪。")
            return
        }
        webView.postDelayed({
            Thread {
                val ready = probeHealth()
                runOnUiThread {
                    if (ready) {
                        appLoaded = true
                        // loadUrl 会把应用页压到 loading 页之上。加载完成后清掉历史，
                        // 否则抽屉/弹窗打开时按返回键，goBack() 会退回启动时的
                        // loading 页，表现为莫名显示「正在启动本地服务」（服务其实没断）。
                        webView.loadUrl(baseUrl())
                        webView.clearHistory()
                    } else {
                        loadWhenReady(attempts - 1)
                    }
                }
            }.start()
        }, 500)
    }

    private fun probeHealth(): Boolean {
        var connection: HttpURLConnection? = null
        try {
            connection = URL("${baseUrl()}/api/health").openConnection() as HttpURLConnection
            connection.connectTimeout = 800
            connection.readTimeout = 800
            return connection.responseCode == 200
        } catch (error: Exception) {
            return false
        } finally {
            connection?.disconnect()
        }
    }

    private fun baseUrl(): String = "http://127.0.0.1:${ServerService.PORT}"

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        // singleTask：从通知/图标返回时把已有界面带回前台即可。
        // 已经加载过应用就不再 loadUrl，否则会把用户当前页面（曲库/播放位置）
        // 冲回首页。只有还没加载成功时才重新走就绪探测。
        if (!appLoaded) loadWhenReady(MAX_ATTEMPTS)
    }

    companion object {
        private const val TAG = "MusicDock-Main"
        // 每次探测 500ms，80 次 = 40 秒；首装解压 Python 环境可能比较慢
        private const val MAX_ATTEMPTS = 80

        /** 加载/失败页：内联样式，不依赖静态资源，服务没起来也能显示。 */
        private val STATUS_PAGE = """
            <!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
            <style>
              * { box-sizing: border-box; }
              html, body { margin: 0; min-height: 100%; background: #070908; color: #f6f1e7;
                font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; }
              body { display: flex; align-items: center; justify-content: center;
                padding: calc(28px + env(safe-area-inset-top)) 28px calc(28px + env(safe-area-inset-bottom)); }
              .box { width: 100%; max-width: 420px; text-align: center; }
              .mark { display: inline-flex; align-items: flex-end; gap: 3px; height: 34px; margin-bottom: 22px; }
              .mark i { width: 4px; border-radius: 2px; background: #d89a63; animation: wave 1s ease-in-out infinite alternate; }
              .mark i:nth-child(1) { height: 45%; animation-delay: -.3s; }
              .mark i:nth-child(2) { height: 85%; animation-delay: -.6s; }
              .mark i:nth-child(3) { height: 60%; animation-delay: -.9s; }
              .mark i:nth-child(4) { height: 95%; }
              @keyframes wave { from { height: 25%; opacity: .5; } to { height: 100%; opacity: 1; } }
              h1 { font-size: 19px; font-weight: 600; margin: 0 0 12px; }
              p { font-size: 13px; line-height: 1.7; color: #a0a499; margin: 0; }
              a { display: inline-block; margin-top: 26px; padding: 10px 26px; border-radius: 10px;
                background: #d89a63; color: #1a1108; font-size: 14px; font-weight: 600; text-decoration: none; }
            </style></head><body><div class="box">
              <div class="mark"><i></i><i></i><i></i><i></i></div>
              <h1>__TITLE__</h1><p>__BODY__</p>__ACTION__
            </div></body></html>
        """.trimIndent()
    }
}
