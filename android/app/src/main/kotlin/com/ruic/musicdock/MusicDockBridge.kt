package com.ruic.musicdock

import android.content.ContentUris
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import android.provider.MediaStore
import android.util.Base64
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
    /**
     * 导出后返回「content:// URI\n真实文件路径」两行。
     *
     * 真实路径（DATA 列）给 Python 侧用：App 是这个 MediaStore 条目的属主，
     * Android 10 起可以直接按路径读写自己贡献的媒体文件，播放/打标签都不用绕流。
     */
    @JvmStatic
    fun exportAudioDetailed(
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

        val target: Uri
        if (existing != null) {
            target = ContentUris.withAppendedId(collection, existing)
            resolver.update(target, values, null, null)
        } else {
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
            target = created
        }

        val dataPath = resolver.query(
            target,
            arrayOf(MediaStore.Audio.Media.DATA),
            null,
            null,
            null,
        )?.use { cursor -> if (cursor.moveToFirst()) cursor.getString(0) else null } ?: ""

        return "${target}\n$dataPath"
    }

    @JvmStatic
    fun exportAudio(
        path: String,
        title: String,
        artist: String,
        album: String,
        mime: String,
    ): String = exportAudioDetailed(path, title, artist, album, mime).lineSequence().first().orEmpty()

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

    /**
     * 保存图片到 Download/MusicDock。
     *
     * WebView 不会处理 blob URL 的 `<a download>`，前端取到封面字节后经桥送进来。
     * 和音频导出一样走 MediaStore：不需要存储权限，同名文件覆盖写入而不是堆副本。
     */
    @JvmStatic
    fun saveImage(base64: String, filename: String, mime: String): String {
        val context = appContext ?: throw IllegalStateException("桥还没有初始化")
        val bytes = Base64.decode(base64, Base64.DEFAULT)
        if (bytes.isEmpty()) throw IllegalArgumentException("图片内容为空")

        val displayName = filename
            .replace(Regex("""[\\/:*?"<>|]"""), "_")
            .trim()
            .ifBlank { "cover.jpg" }
            .take(120)
        val relativeDir = "Download/MusicDock"
        val resolver = context.contentResolver
        val collection = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)

        val values = ContentValues().apply {
            put(MediaStore.Downloads.DISPLAY_NAME, displayName)
            put(MediaStore.Downloads.MIME_TYPE, mime.ifBlank { "image/jpeg" })
            put(MediaStore.Downloads.RELATIVE_PATH, relativeDir)
        }

        val existing = resolver.query(
            collection,
            arrayOf(MediaStore.Downloads._ID),
            "${MediaStore.Downloads.RELATIVE_PATH} LIKE ? AND ${MediaStore.Downloads.DISPLAY_NAME} = ?",
            arrayOf("%$relativeDir%", displayName),
            null,
        )?.use { cursor -> if (cursor.moveToFirst()) cursor.getLong(0) else null }

        if (existing != null) {
            val target = ContentUris.withAppendedId(collection, existing)
            resolver.openOutputStream(target)?.use { it.write(bytes) }
                ?: throw IllegalStateException("无法打开图片输出流")
            return target.toString()
        }

        values.put(MediaStore.Downloads.IS_PENDING, 1)
        val created = resolver.insert(collection, values)
            ?: throw IllegalStateException("系统下载目录拒绝了写入")
        try {
            resolver.openOutputStream(created)?.use { it.write(bytes) }
                ?: throw IllegalStateException("无法打开图片输出流")
        } catch (error: Exception) {
            resolver.delete(created, null, null)
            throw error
        }
        resolver.update(created, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
        return created.toString()
    }

    // ---------- 播放控制 ----------

    @JvmStatic
    fun load(url: String) = PlaybackBridge.load(absolute(url))

    /**
     * 加载播放队列。itemsJson 是一个 JSON 数组字符串，每项含 url/title/artist/
     * album/cover；startIndex 指定起始曲目。相对 url 会补成本机服务地址。
     */
    @JvmStatic
    fun loadQueue(itemsJson: String, startIndex: Int) {
        val items = org.json.JSONArray(itemsJson)
        for (i in 0 until items.length()) {
            val obj = items.optJSONObject(i) ?: continue
            val raw = obj.optString("url")
            if (raw.isNotBlank()) obj.put("url", absolute(raw))
            val cover = obj.optString("cover")
            if (cover.startsWith("/")) obj.put("cover", absolute(cover))
        }
        PlaybackBridge.loadQueue(items, startIndex)
    }

    /** 播放模式：order / loop / one / shuffle。 */
    @JvmStatic
    fun setPlayMode(mode: String) = PlaybackBridge.setPlayMode(mode)

    @JvmStatic
    fun play() = PlaybackBridge.play()

    @JvmStatic
    fun pause() = PlaybackBridge.pause()

    @JvmStatic
    fun seek(positionMs: Long) = PlaybackBridge.seek(positionMs)

    @JvmStatic
    fun skipNext() = PlaybackBridge.skipNext()

    @JvmStatic
    fun skipPrevious() = PlaybackBridge.skipPrevious()

    @JvmStatic
    fun stop() = PlaybackBridge.stop()

    /** JS 在页面（重新）加载后主动要一次原生播放状态，避免界面与后台播放脱节。 */
    @JvmStatic
    fun syncPlayback() = PlaybackBridge.requestStateSync()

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

    /**
     * 用系统文件管理器打开目录。
     *
     * 旧实现硬编码 `content://com.android.externalstorage.documents` 当 data，
     * 那不是任何合法 document URI：startActivity 不报错，但也打不开任何界面，
     * 用户点了「打开目录」完全没反应。这里按真实路径构造 document id
     * （/storage/emulated/0/A/B → primary:A/B），并给三级兜底。
     *
     * Android 11+ 的 DocumentsUI 默认不让第三方浏览 Android/data，所以最后
     * 一级退回公共存储根；前端还会把路径显示出来供复制，功能不会静默失败。
     */
    @JvmStatic
    fun openFolder(path: String): Boolean {
        val context = appContext ?: return false
        val authority = "com.android.externalstorage.documents"
        val relative = path
            .removePrefix("/storage/emulated/0/")
            .removePrefix("/sdcard/")
            .trim('/')
        val docId = if (relative.isBlank()) "primary" else "primary:$relative"
        val docUri = DocumentsContract.buildDocumentUri(authority, docId)
        // 文件选择器落点用公共 Music：Android 11+ 不让第三方浏览 Android/data，
        // 指到私有目录会弹「无法使用此文件夹」。这里正好也能看到导出的 MusicDock。
        val browseUri = DocumentsContract.buildDocumentUri(authority, "primary:Music")
        val flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_GRANT_READ_URI_PERMISSION

        val candidates = listOf(
            Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(docUri, DocumentsContract.Document.MIME_TYPE_DIR)
                addFlags(flags)
            },
            Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).apply {
                putExtra(DocumentsContract.EXTRA_INITIAL_URI, browseUri)
                addFlags(flags)
            },
            Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(DocumentsContract.buildRootUri(authority, "primary"), "*/*")
                addFlags(flags)
            },
        )
        for (intent in candidates) {
            try {
                if (intent.resolveActivity(context.packageManager) == null) continue
                context.startActivity(intent)
                return true
            } catch (error: Exception) {
                // 换下一种打开方式
            }
        }
        return false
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
        fun loadQueue(itemsJson: String, startIndex: Int) =
            MusicDockBridge.loadQueue(itemsJson, startIndex)

        @JavascriptInterface
        fun setPlayMode(mode: String) = MusicDockBridge.setPlayMode(mode)

        @JavascriptInterface
        fun play() = MusicDockBridge.play()

        @JavascriptInterface
        fun pause() = MusicDockBridge.pause()

        @JavascriptInterface
        fun seek(positionMs: Long) = MusicDockBridge.seek(positionMs)

        @JavascriptInterface
        fun skipNext() = MusicDockBridge.skipNext()

        @JavascriptInterface
        fun skipPrevious() = MusicDockBridge.skipPrevious()

        @JavascriptInterface
        fun stop() = MusicDockBridge.stop()

        /** 页面刚加载完时向原生要一份完整播放状态（队列/曲目/进度/模式）。 */
        @JavascriptInterface
        fun syncPlayback() = MusicDockBridge.syncPlayback()

        @JavascriptInterface
        fun exportAudio(path: String, title: String, artist: String, album: String, mime: String): String =
            MusicDockBridge.exportAudio(path, title, artist, album, mime)

        @JavascriptInterface
        fun saveImage(base64: String, filename: String, mime: String): String =
            MusicDockBridge.saveImage(base64, filename, mime)
    }
}
