package com.ruic.musicdock

import android.content.ComponentName
import android.content.Context
import android.net.Uri
import android.os.Handler
import android.os.Looper
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.Player
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import com.google.common.util.concurrent.MoreExecutors
import org.json.JSONArray
import org.json.JSONObject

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

    /**
     * 加载一整个播放队列。items 是 JSON 数组，每项形如
     * {url, title, artist, album, cover}。带 metadata 的 MediaItem 会让
     * Media3 在通知栏/锁屏自动生成上一曲/下一曲按钮和正确的曲目信息。
     * startIndex 指定从哪一首开始播。
     */
    fun loadQueue(items: JSONArray, startIndex: Int) = withController { controller ->
        val mediaItems = mutableListOf<MediaItem>()
        for (i in 0 until items.length()) {
            val obj = items.optJSONObject(i) ?: continue
            val metadata = MediaMetadata.Builder()
                .setTitle(obj.optString("title").ifBlank { "未知曲目" })
                .setArtist(obj.optString("artist").ifBlank { "未知艺术家" })
                .setAlbumTitle(obj.optString("album"))
                .setArtworkUri(obj.optString("cover").takeIf { it.isNotBlank() }?.let { Uri.parse(it) })
                .build()
            mediaItems += MediaItem.Builder()
                .setUri(obj.optString("url"))
                .setMediaMetadata(metadata)
                .build()
        }
        if (mediaItems.isEmpty()) return@withController
        val start = startIndex.coerceIn(0, mediaItems.size - 1)
        controller.setMediaItems(mediaItems, start, 0)
        controller.prepare()
    }

    /**
     * 播放模式，和前端 PLAY_MODES 对齐：
     * order=顺序播完停止，loop=列表循环，one=单曲循环，shuffle=随机（循环随机）。
     * 交给 Media3 处理，通知栏/锁屏的上一曲下一曲也会跟着模式走。
     */
    fun setPlayMode(mode: String) = withController { controller ->
        when (mode) {
            "shuffle" -> {
                controller.shuffleModeEnabled = true
                controller.repeatMode = Player.REPEAT_MODE_ALL
            }
            "one" -> {
                controller.shuffleModeEnabled = false
                controller.repeatMode = Player.REPEAT_MODE_ONE
            }
            "loop" -> {
                controller.shuffleModeEnabled = false
                controller.repeatMode = Player.REPEAT_MODE_ALL
            }
            else -> {
                controller.shuffleModeEnabled = false
                controller.repeatMode = Player.REPEAT_MODE_OFF
            }
        }
    }

    fun play() = withController { it.play() }

    fun pause() = withController { it.pause() }

    fun seek(positionMs: Long) = withController { it.seekTo(positionMs) }

    /**
     * 上一曲/下一曲交给 Media3：这样通知栏、锁屏、蓝牙按键和前端看到的是
     * 同一份队列状态，随机/循环模式也由播放器自己处理，不需要重推队列。
     *
     * 切完必须 prepare + play：上一条加载失败后播放器停在 IDLE，
     * 只 seek 不会装载新曲目，表现为「点了下一首没反应」。
     */
    fun skipNext() = withController { controller ->
        if (controller.hasNextMediaItem()) {
            controller.seekToNextMediaItem()
            if (controller.playbackState == Player.STATE_IDLE) controller.prepare()
            controller.play()
        }
    }

    fun skipPrevious() = withController { controller ->
        if (controller.hasPreviousMediaItem()) {
            controller.seekToPreviousMediaItem()
            if (controller.playbackState == Player.STATE_IDLE) controller.prepare()
            controller.play()
        }
    }

    fun stop() = withController { controller ->
        controller.stop()
        controller.clearMediaItems()
    }

    /**
     * 把原生播放器的完整状态推回 WebView（event="state"）。
     *
     * 为什么必须有这个：Media3 的 PlaybackService 是独立的前台服务，App 界面
     * （Activity/WebView）被系统回收后，通知栏和锁屏还在播，但前端 state 已经
     * 清空；而 ticker 只推 timeupdate（没有曲目信息），trackchange 又只在切歌时
     * 才来。结果就是「后台在播、界面没有正在播放控件」。
     * 页面加载完成 / JS 主动请求时调这里，把队列、当前曲目、进度、模式一次补齐。
     */
    fun requestStateSync() = withController { controller ->
        val items = JSONArray()
        for (i in 0 until controller.mediaItemCount) {
            val mediaItem = controller.getMediaItemAt(i)
            val meta = mediaItem.mediaMetadata
            items.put(
                JSONObject()
                    .put("url", mediaItem.localConfiguration?.uri?.toString().orEmpty())
                    .put("title", meta.title?.toString().orEmpty())
                    .put("artist", meta.artist?.toString().orEmpty())
                    .put("album", meta.albumTitle?.toString().orEmpty())
                    .put("cover", meta.artworkUri?.toString().orEmpty())
            )
        }
        val payload = JSONObject()
            .put("event", "state")
            .put("items", items)
            .put("index", controller.currentMediaItemIndex)
            .put("position", controller.currentPosition.coerceAtLeast(0) / 1000.0)
            .put("duration", controller.duration.coerceAtLeast(0) / 1000.0)
            .put("playing", controller.isPlaying)
            .put("shuffle", controller.shuffleModeEnabled)
            .put("repeat", controller.repeatMode)
        MusicDockBridge.pushToWeb(payload.toString())
    }

    /** 控制器就绪后回调；给 MainActivity 判断能不能开始加载页面用。 */
    fun whenReady(action: () -> Unit) {
        withController { action() }
    }

    /** 由 PlaybackService 的监听器调用，把进度推回 WebView。 */
    fun pushState(event: String, positionMs: Long, durationMs: Long, playing: Boolean) {
        val payload = JSONObject()
            .put("event", event)
            .put("position", positionMs / 1000.0)
            .put("duration", durationMs / 1000.0)
            .put("playing", playing)
        MusicDockBridge.pushToWeb(payload.toString())
    }

    /**
     * 切歌时把新曲目的索引和 metadata 推回 WebView，让前端迷你播放器
     * 跟着通知栏/锁屏的上一曲/下一曲同步更新。
     */
    fun pushTrackChange(index: Int, title: String, artist: String, cover: String = "") {
        val payload = JSONObject()
            .put("event", "trackchange")
            .put("index", index)
            .put("title", title)
            .put("artist", artist)
            .put("cover", cover)
        MusicDockBridge.pushToWeb(payload.toString())
    }
}
