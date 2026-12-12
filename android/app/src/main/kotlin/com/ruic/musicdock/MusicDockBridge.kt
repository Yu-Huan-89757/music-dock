package com.ruic.musicdock

import android.content.ContentUris
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.MediaStore
import android.webkit.JavascriptInterface
import android.webkit.WebView
import java.io.File

/**
 * Python 与 JS 共用的桥。
 *
 * - Python（Chaquopy）通过 `jclass("com.ruic.musicdock.MusicDockBridge")`
 *   调 [object] 上的 `@JvmStatic` 方法；
 * - JS 通过 `addJavascriptInterface(..., "MusicDockNative")` 调 [JsBridge]
 *   上带 `@JavascriptInterface` 的实例方法。
 *
 * 两者最终落到同一份实现，行为不会分叉。
 *
 * 安全边界：这里只做「写系统曲库 / 控制播放 / 打开目录」三件事。
 * 不要加「执行任意命令」「读任意路径」这类能力——WebView 一旦被注入脚本，
 * 这些就是提权入口。
 */
object MusicDockBridge {

    private const val RELATIVE_DIR = "Music/MusicDock"

    @Volatile
    private var appContext: Context? = null

    @Volatile
    private var webView: WebView? = null

    fun attach(context: Context) {
        appContext = context.applicationContext
        PlaybackBridge.attach(context.applicationContext)
    }

    fun attachWebView(view: WebView?) {
        webView = view
    }

    // ---------- 系统曲库 ----------

    /**
     * 把文件写进 MediaStore 的音频集合，返回 content:// URI。
     *
     * 三个必须守住的细节：
     * 1. `IS_PENDING=1 → 拷贝 → IS_PENDING=0`，否则扫描器可能在半截文件上跑，
     *    系统曲库里会出现 0 秒的坏条目；
     * 2. 先按 `RELATIVE_PATH + DISPLAY_NAME` 查重，命中就更新而不是再插一条，
     *    所以重复导出是安全的；
     * 3. 全程不申请存储权限——Android 10 起，应用往 MediaStore 写自己创建的
     *    文件不需要权限，卸载时系统会一起清掉。
     */
    @JvmStatic
    fun exportAudio(
        path: String,
        title: String,
        artist: String,
        album: String,
        mime: String,
    ): String {
        val context = appContext ?: throw IllegalStateException("桥还没有初始化")
        val source = File(path)
        if (!source.isFile) throw IllegalArgumentException("音频文件不存在：$path")

        val resolver = context.contentResolver
        val collection = MediaStore.Audio.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        val displayName = source.name

        val existing = resolver.query(
            collection,
            arrayOf(MediaStore.Audio.Media._ID),
            "${MediaStore.Audio.Media.RELATIVE_PATH} LIKE ? AND ${MediaStore.Audio.Media.DISPLAY_NAME} = ?",
            arrayOf("%$RELATIVE_DIR%", displayName),
            null,
        )?.use { cursor -> if (cursor.moveToFirst()) cursor.getLong(0) else null }

        val values = ContentValues().apply {
            put(MediaStore.Audio.Media.DISPLAY_NAME, displayName)
            put(MediaStore.Audio.Media.TITLE, title)
            put(MediaStore.Audio.Media.ARTIST, artist)
            if (album.isNotBlank()) put(MediaStore.Audio.Media.ALBUM, album)
            put(MediaStore.Audio.Media.MIME_TYPE, mime)
            put(MediaStore.Audio.Media.RELATIVE_PATH, RELATIVE_DIR)
            // 部分 ROM 靠这个标记把文件归到「音乐」分类里
            put(MediaStore.Audio.Media.IS_MUSIC, 1)
        }

        if (existing != null) {
            val target = ContentUris.withAppendedId(collection, existing)
            resolver.update(target, values, null, null)
            return target.toString()
        }

        values.put(MediaStore.Audio.Media.IS_PENDING, 1)
        val created = resolver.insert(collection, values)
            ?: throw IllegalStateException("系统曲库拒绝了写入")
        try {
            resolver.openOutputStream(created)?.use { output ->
                source.inputStream().use { input -> input.copyTo(output) }
            } ?: throw IllegalStateException("无法打开系统曲库输出流")
        } catch (error: Exception) {
            resolver.delete(created, null, null)
            throw error
        }
        val done = ContentValues().apply { put(MediaStore.Audio.Media.IS_PENDING, 0) }
        resolver.update(created, done, null, null)
        return created.toString()
    }

    /** 删除导出的副本；删不掉返回 false，不影响本地文件。 */
    @JvmStatic
    fun deleteAudio(uri: String): Boolean {
        val context = appContext ?: return false
        return try {
            context.contentResolver.delete(Uri.parse(uri), null, null) > 0
        } catch (error: Exception) {
            false
        }
    }

    // ---------- 播放控制 ----------

    @JvmStatic
    fun load(url: String) = PlaybackBridge.load(absolute(url))

    @JvmStatic
    fun play() = PlaybackBridge.play()

    @JvmStatic
    fun pause() = PlaybackBridge.pause()

    @JvmStatic
    fun seek(positionMs: Long) = PlaybackBridge.seek(positionMs)

    @JvmStatic
    fun stop() = PlaybackBridge.stop()

    // ---------- 文件位置 ----------

    /**
     * Android 没有「在文件夹中选中」这回事，只能打开目录。
     * 打开失败返回 false，让 Python 侧给出明确提示，而不是假装成功。
     */
    @JvmStatic
    fun reveal(path: String): Boolean {
        val folder = File(path).let { if (it.isDirectory) it else it.parentFile } ?: return false
        return openFolder(folder.absolutePath)
    }

    @JvmStatic
    fun openFolder(path: String): Boolean {
        val context = appContext ?: return false
        return try {
            val intent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(Uri.parse("content://com.android.externalstorage.documents"), "*/*")
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
            true
        } catch (error: Exception) {
            false
        }
    }

    /** 原生播放器需要一个完整的 http URL；相对路径补成本机服务地址。 */
    private fun absolute(url: String): String =
        if (url.startsWith("http://") || url.startsWith("https://")) url
        else "http://127.0.0.1:${ServerService.PORT}$url"

    /** 把播放状态推回 WebView，JS 侧由 window.__musicdockAudioPush 接住。 */
    fun pushToWeb(payloadJson: String) {
        webView?.post {
            webView?.evaluateJavascript(
                "window.__musicdockAudioPush && window.__musicdockAudioPush($payloadJson)",
                null,
            )
        }
    }

    /**
     * 暴露给 JS 的实例接口。
     *
     * 只放前端真正需要的窄方法；`available` 让 app.js 判断该用原生引擎
     * 还是回落到 `<audio>`。
     */
    class JsBridge {
        @JavascriptInterface
        fun available(): Boolean = true

        @JavascriptInterface
        fun load(url: String) = MusicDockBridge.load(url)

        @JavascriptInterface
        fun play() = MusicDockBridge.play()

        @JavascriptInterface
        fun pause() = MusicDockBridge.pause()

        @JavascriptInterface
        fun seek(positionMs: Long) = MusicDockBridge.seek(positionMs)

        @JavascriptInterface
        fun stop() = MusicDockBridge.stop()

        @JavascriptInterface
        fun exportAudio(path: String, title: String, artist: String, album: String, mime: String): String =
            MusicDockBridge.exportAudio(path, title, artist, album, mime)
    }
}
