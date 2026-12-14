package com.ruic.musicdock

import android.app.PendingIntent
import android.content.Intent
import android.os.Handler
import android.os.Looper
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService

/**
 * Media3 的播放服务。
 *
 * 它把播放器挂到系统媒体会话上，锁屏、通知栏、蓝牙耳机按键、车机都通过
 * 这个会话控制播放——这是 WebView 里的 `<audio>` 做不到的部分。
 *
 * 播放进度每 500ms 通过 [PlaybackBridge.pushState] 回推给 JS，
 * 前端只维护一份播放器 UI，桌面和手机共用。
 */
class PlaybackService : MediaSessionService() {

    private var player: ExoPlayer? = null
    private var session: MediaSession? = null
    private val handler = Handler(Looper.getMainLooper())

    /** 连续加载失败计数：自动跳歌的上限，防止整队坏歌时无限打转。 */
    private var errorStreak = 0

    private val ticker = object : Runnable {
        override fun run() {
            val current = player
            if (current != null) {
                PlaybackBridge.pushState(
                    event = "timeupdate",
                    positionMs = current.currentPosition.coerceAtLeast(0),
                    durationMs = current.duration.coerceAtLeast(0),
                    playing = current.isPlaying,
                )
            }
            handler.postDelayed(this, 500)
        }
    }

    override fun onCreate() {
        super.onCreate()
        val exo = ExoPlayer.Builder(this).build()
        player = exo
        // 点通知栏的媒体卡片时把应用带回前台。MainActivity 是 singleTask，
        // onNewIntent 里会走就绪检测，不会重复启动服务或打断当前播放。
        val openApp = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP
            },
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        session = MediaSession.Builder(this, exo)
            .setSessionActivity(openApp)
            .setCallback(
                object : MediaSession.Callback {
                    // Android 13+ 的锁屏/系统媒体面板按连接时声明的命令决定按钮是否可用。
                    // AcceptedResultBuilder 会把播放器当前可用的全部命令显式写进连接结果，
                    // 避免个别 ROM 因默认声明缺失让锁屏按钮看起来「点了没反应」。
                    override fun onConnect(
                        session: MediaSession,
                        controller: MediaSession.ControllerInfo,
                    ): MediaSession.ConnectionResult =
                        MediaSession.ConnectionResult.AcceptedResultBuilder(session)
                            .setAvailablePlayerCommands(
                                Player.Commands.Builder()
                                    .addAllCommands()
                                    .build()
                            )
                            .build()
                },
            )
            .build()

        exo.addListener(
            object : Player.Listener {
                override fun onPlaybackStateChanged(playbackState: Int) {
                    // 装载成功意味着这条音源是好的，重置连续失败计数
                    if (playbackState == Player.STATE_READY) errorStreak = 0
                    // 队列播到最后一首结束时才通知前端收起播放器；
                    // 中间曲目结束会由 onMediaItemTransition 自动切到下一首。
                    if (
                        playbackState == Player.STATE_ENDED &&
                        exo.repeatMode != Player.REPEAT_MODE_ONE &&
                        !exo.hasNextMediaItem()
                    ) {
                        PlaybackBridge.pushState(
                            event = "ended",
                            positionMs = 0,
                            durationMs = exo.duration.coerceAtLeast(0),
                            playing = false,
                        )
                    }
                }

                override fun onPlayerError(error: PlaybackException) {
                    // 单条音源失效（502/防盗链/地区限制）不卡住整个队列：
                    // 自动跳到下一首继续；连跳次数到达队列长度就停，
                    // 避免整队都是坏歌时无限打转。
                    // 同时推 error 事件给前端——否则用户点播放后界面
                    // 一片寂静，看起来像「点了没反应」。
                    PlaybackBridge.pushState(
                        event = "error",
                        positionMs = 0,
                        durationMs = 0,
                        playing = false,
                    )
                    val current = player ?: return
                    if (errorStreak >= current.mediaItemCount) {
                        errorStreak = 0
                        return
                    }
                    errorStreak += 1
                    if (current.hasNextMediaItem()) {
                        current.seekToNextMediaItem()
                        current.prepare()
                        current.play()
                    }
                }

                override fun onMediaItemTransition(mediaItem: MediaItem?, reason: Int) {
                    // 用户手动切歌视为重新开始，清掉失败连击
                    errorStreak = 0
                    // 通知栏/锁屏点了上一曲/下一曲，或自动续播切歌时，
                    // 把新曲目同步回前端迷你播放器。
                    val index = exo.currentMediaItemIndex
                    val meta = mediaItem?.mediaMetadata
                    PlaybackBridge.pushTrackChange(
                        index = index,
                        title = meta?.title?.toString().orEmpty(),
                        artist = meta?.artist?.toString().orEmpty(),
                        cover = meta?.artworkUri?.toString().orEmpty(),
                    )
                }
            },
        )
        handler.post(ticker)
    }

    override fun onGetSession(
        controllerInfo: MediaSession.ControllerInfo
    ): MediaSession? = session

    override fun onDestroy() {
        handler.removeCallbacks(ticker)
        session?.release()
        session = null
        player?.release()
        player = null
        super.onDestroy()
    }
}
