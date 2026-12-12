package com.ruic.musicdock

import android.os.Handler
import android.os.Looper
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
        session = MediaSession.Builder(this, exo).build()

        exo.addListener(
            object : Player.Listener {
                override fun onPlaybackStateChanged(playbackState: Int) {
                    if (playbackState == Player.STATE_ENDED) {
                        // 播完要告诉前端，否则迷你播放器会一直停在「播放中」
                        PlaybackBridge.pushState(
                            event = "ended",
                            positionMs = 0,
                            durationMs = exo.duration.coerceAtLeast(0),
                            playing = false,
                        )
                    }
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
