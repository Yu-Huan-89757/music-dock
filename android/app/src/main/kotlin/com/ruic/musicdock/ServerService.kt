package com.ruic.musicdock

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 托管 Python 服务的前台服务。
 *
 * 为什么必须是前台服务：普通后台进程在息屏几分钟后就会被系统回收，
 * 下载队列和 WebView 都会断。前台服务带常驻通知，系统不会随便杀。
 *
 * 注意 Android 15 起 `dataSync` 类型有 6 小时/24 小时的累计上限。
 * 单次下载 20 首无损大约 15 分钟，够用；批量几百首要在界面上提示分批。
 */
class ServerService : Service() {

    companion object {
        const val PORT = 8765
        private const val TAG = "MusicDock-Server"
        private const val CHANNEL_ID = "musicdock-server"
        // Media3 默认也用 1001 发播放通知，两边同 id 会互相覆盖（服务通知被媒体通知顶掉）。
        // 服务通知固定用 2001，失败通知紧接着 2002。
        private const val NOTIFICATION_ID = 2001

        @Volatile
        var running: Boolean = false
            private set

        fun start(context: Context) {
            val intent = Intent(context, ServerService::class.java)
            context.startForegroundService(intent)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        createChannel()
        // API 34 起必须显式声明前台服务类型，否则 startForeground 会抛异常
        ServiceCompat.startForeground(
            this,
            NOTIFICATION_ID,
            buildNotification(),
            ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC,
        )
        MusicDockBridge.attach(this)
        initPython()
        launchPython()
    }

    /**
     * Chaquopy 必须在跑任何 Python 代码之前用 AndroidPlatform 初始化。
     *
     * 直接调 `Python.getInstance()` 会走 Chaquopy 的兜底逻辑，用 GenericPlatform
     * 启动解释器；GenericPlatform 是给桌面 JVM 用的，在 Android 上会直接抛
     * "Cannot use GenericPlatform on Android" —— Python 服务永远起不来，
     * WebView 健康检查一直失败，用户看到的就是黑屏。
     *
     * 这里放在 onCreate（主线程）里同步做：AndroidPlatform 构造时要读 assets、
     * 解压 bootstrap 模块，从后台裸线程调还可能触发 Looper 相关异常。
     */
    private fun initPython() {
        if (Python.isStarted()) return
        try {
            Python.start(AndroidPlatform(this))
            Log.i(TAG, "Python 解释器已启动")
        } catch (error: Throwable) {
            Log.e(TAG, "Python 解释器初始化失败", error)
            notifyFailure(error)
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    override fun onDestroy() {
        running = false
        super.onDestroy()
    }

    private fun launchPython() {
        if (running) return
        running = true

        // assets 里的前端拷到私有目录，Python 侧靠 MUSICDOCK_WEB_DIR 找
        val webDir = File(filesDir, "web")
        if (!webDir.exists()) webDir.mkdirs()
        runCatching { copyAssets("web", webDir) }

        Thread({
            try {
                val module = Python.getInstance().getModule("musicdock.android_boot")
                // 直接调函数比 runpy 更可控：异常能带回 Kotlin，也能拿到返回值
                module.callAttr(
                    "start_server",
                    webDir.absolutePath,
                    PORT,
                    filesDir.absolutePath,
                    getExternalFilesDir(null)?.absolutePath ?: filesDir.absolutePath,
                )
            } catch (error: Throwable) {
                Log.e(TAG, "Python 服务线程异常退出", error)
                appendLog("Python 服务线程异常退出: ${error.javaClass.simpleName}: ${error.message}")
                notifyFailure(error)
            }
        }, "musicdock-python").start()
    }

    /** 递归把 assets 下的目录树拷出来；已存在就覆盖，保证升级后拿到新前端。 */
    private fun copyAssets(assetPath: String, target: File) {
        val children = assets.list(assetPath) ?: emptyArray()
        if (children.isEmpty()) {
            // list() 返回空有两种情况：是文件，或者根本不存在。
            // 用 open() 探测，探测失败说明没有这个资源，直接跳过。
            val stream = runCatching { assets.open(assetPath) }.getOrNull() ?: return
            target.parentFile?.mkdirs()
            stream.use { input ->
                target.outputStream().use { output -> input.copyTo(output) }
            }
            return
        }
        target.mkdirs()
        for (child in children) {
            copyAssets("$assetPath/$child", File(target, child))
        }
    }

    private fun createChannel() {
        val manager = getSystemService(NotificationManager::class.java)
        val channel = NotificationChannel(CHANNEL_ID, "本地服务", NotificationManager.IMPORTANCE_LOW)
        channel.setShowBadge(false)
        manager.createNotificationChannel(channel)
    }

    private fun buildNotification(): Notification {
        val openApp = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP
            },
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("音乐坞")
            .setContentText("本地服务运行中，可以息屏下载")
            // framework 里没有 stat_sys_download 这个公开资源名，
            // 用系统自带的「下载完成」图标更稳，且各 ROM 都保证存在。
            .setSmallIcon(android.R.drawable.stat_sys_download_done)
            .setContentIntent(openApp)
            .setOngoing(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .build()
    }

    /** 把启动失败写进 filesDir/musicdock.log，文档里承诺过这个排错入口。 */
    private fun appendLog(message: String) {
        runCatching {
            val time = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.CHINA).format(Date())
            File(filesDir, "musicdock.log").appendText("$time $message\n")
        }
    }

    private fun notifyFailure(error: Throwable) {
        val detail = "${error.javaClass.simpleName}: ${error.message ?: ""}"
        Log.e(TAG, "本地服务启动失败: $detail", error)
        appendLog("本地服务启动失败: $detail")
        val manager = getSystemService(NotificationManager::class.java)
        manager.notify(
            NOTIFICATION_ID + 1,
            NotificationCompat.Builder(this, CHANNEL_ID)
                .setContentTitle("本地服务启动失败")
                .setContentText(detail)
                .setSmallIcon(android.R.drawable.stat_notify_error)
                .build(),
        )
    }
}
