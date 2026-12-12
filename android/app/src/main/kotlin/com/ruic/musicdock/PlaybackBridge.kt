package com.ruic.musicdock

import android.content.ComponentName
import android.content.Context
import android.os.Handler
import android.os.Looper
import androidx.media3.common.MediaItem
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import com.google.common.util.concurrent.MoreExecutors

/**
 * 播放控制的唯一入口：Python 和 JS 都调这里，内部转发给 Media3。
 *
 * Media3 的会话绑定必须在有 Looper 的主线程上完成，而 Python 跑在 Chaquopy
 * 的独立线程里，所以这里统一把操作 post 到主线程，调用方同步返回、不等回调。
 *
 * 连接是异步的：第一次 `load` 时控制器可能还没连上，此时先记下待办，
 * 连上之后立刻补发，避免「第一首歌点了没反应」。
 */
object PlaybackBridge {

    private val handler = Handler(Looper.getMainLooper())

    @Volatile
    private var controller: MediaController? = null

    @Volatile
    private var context: Context? = null

    /** 控制器就绪前收到的操作，按顺序补发。 */
    private val pending = ArrayDeque<(MediaController) -> Unit>()

    fun attach(appContext: Context) {
        context = appContext.applicationContext
        connect()
    }

    private fun connect() {
        val app = context ?: return
        if (controller != null) return
        handler.post {
            if (controller != null) return@post
            val token = SessionToken(app, ComponentName(app, PlaybackService::class.java))
            val future = MediaController.Builder(app, token).buildAsync()
            future.addListener(
                {
                    val ready = runCatching { future.get() }.getOrNull() ?: return@addListener
                    controller = ready
                    while (pending.isNotEmpty()) {
                        runCatching { pending.removeFirst()(ready) }
                    }
                },
                MoreExecutors.directExecutor(),
            )
        }
    }

    private fun withController(action: (MediaController) -> Unit) {
        handler.post {
            val ready = controller
            if (ready != null) action(ready) else pending.addLast(action)
        }
    }

    fun load(url: String) = withController { controller ->
        controller.setMediaItem(MediaItem.Builder().setUri(url).build())
        controller.prepare()
    }

    fun play() = withController { it.play() }

    fun pause() = withController { it.pause() }

    fun seek(positionMs: Long) = withController { it.seekTo(positionMs) }

    fun stop() = withController { controller ->
        controller.stop()
        controller.clearMediaItems()
    }

    /** 控制器就绪后回调；给 MainActivity 判断能不能开始加载页面用。 */
    fun whenReady(action: () -> Unit) {
        withController { action() }
    }

    /** 由 PlaybackService 的监听器调用，把进度推回 WebView。 */
    fun pushState(event: String, positionMs: Long, durationMs: Long, playing: Boolean) {
        val payload = buildString {
            append("{\"event\":\"").append(event).append("\",")
            append("\"position\":").append(positionMs / 1000.0).append(",")
            append("\"duration\":").append(durationMs / 1000.0).append(",")
            append("\"playing\":").append(playing).append("}")
        }
        MusicDockBridge.pushToWeb(payload)
    }
}
