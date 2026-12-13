# 手机端（Android）

手机端不是「遥控电脑的客户端」，而是**独立 App**：Python 服务、前端界面、曲库数据库全在手机本地，
不连电脑也能搜索、试听、下载、播放。

```
┌─ MusicDock.apk ─────────────────────────┐
│  WebView  ←→  127.0.0.1:8765 (Python)   │
│      │              │                    │
│      │              └─ SQLite / 音频文件  │
│      └─ JS 桥 → Media3 播放器 + MediaStore│
└──────────────────────────────────────────┘
```

关键点：**Python 代码零改动**。`musicdock/` 和 `web/` 原样打进 APK，桌面端和手机端跑同一份代码。

---

## 一、为什么这样选

| 方案 | 音源适配器 | 打标签/下载/曲库 | 维护 |
|---|---|---|---|
| Kotlin 原生重写 | 11 个全重写 | 全重写 | 双份实现，永久同步 |
| React Native / Flutter | 11 个全重写 | 全重写 | 同上 |
| **Chaquopy 内嵌 CPython** | **零改动** | **零改动** | **一套代码** |

`musicdock/sources/` 下的 11 个适配器是抓公开接口的爬虫，接口随时会变。重写一份意味着以后
每次变动要修两遍、发两个版本。所以选 Chaquopy，代价是 APK 约 35MB（只打 `arm64-v8a`）。

---

## 二、环境要求

| 项 | 版本 | 说明 |
|---|---|---|
| Android | **10（API 29）及以上** | `MediaStore` 的 `IS_PENDING` / `RELATIVE_PATH` 和无权限写入都是 29 起 |
| 架构 | arm64-v8a | 只打 64 位，省一半体积 |
| JDK | 17 | AGP 8.7 要求 |
| Android SDK | compileSdk 35 | targetSdk 35 |
| Python（构建机） | 不需要 | CPython 由 Chaquopy 下载 |

### 为什么不是 minSdk 35

29 已经覆盖约 97% 的设备，且**恰好是存储 API 的分界线**。再往下就要退回
`WRITE_EXTERNAL_STORAGE` 运行时权限和路径直写，那才是真正的复杂度。

而 targetSdk 仍然打到 35，因为要处理四件事（这些与 minSdk 无关）：

1. **强制 edge-to-edge** → 已用 `enableEdgeToEdge()` + CSS `env(safe-area-inset-*)`；
2. **预测性返回** → 已用 `OnBackPressedCallback` 接管，不再依赖 `onBackPressed`；
3. **16KB page size** → `packaging.jniLibs.useLegacyPackaging = false`；
4. **Android 15 的 `dataSync` 前台服务 6 小时/24 小时上限** → 单次下载量控制在几十首。

---

## 三、构建

```bash
cd android
# 首次：配置 SDK 路径
echo "sdk.dir=$HOME/Android/Sdk" > local.properties   # Windows: C:\\Users\\<你>\\AppData\\Local\\Android\\Sdk

./gradlew assembleDebug      # 调试包
./gradlew assembleRelease    # 发布包（需要 keystore.properties）
```

构建时 `syncPython` / `syncWeb` 两个任务会把仓库根目录的 `musicdock/` 和 `web/`
同步到 `app/src/main/python` 与 `app/src/main/assets/web`，**不会在仓库里产生第二份副本**
（这两条路径已加进 `.gitignore`）。

### 签名（可选）

`android/keystore.properties`：

```properties
storeFile=musicdock.jks
storePassword=****
keyAlias=musicdock
keyPassword=****
```

没有这个文件时 `assembleRelease` 产出未签名包，`assembleDebug` 不受影响。

---

## 四、M0 验证清单（动手前先做）

这一步没跑通，后面全是白干：

| # | 验证项 | 不通过怎么办 |
|---|---|---|
| 1 | `pydantic 2` 能装进 Chaquopy | **退到 Starlette**：`api.py` 只用 `Request`/`StreamingResponse`/`StaticFiles`/`FileResponse`，Starlette 全有；业务层零改动 |
| 2 | FastAPI + uvicorn 能在手机上起服务 | 同上 |
| 3 | `httpx` 在 4G 下能访问网易云/酷我 | 走音源开关降级，不改架构 |
| 4 | Chaquopy 的 `.so` 是 16KB 对齐 | 换 Chaquopy 版本或降 targetSdk |
| 5 | mutagen 写的标签能被 MediaStore 读出 | Kotlin 侧补写 `TITLE`/`ARTIST`/`ALBUM` 字段（已实现） |

### pydantic 装不上怎么办

`pydantic-core` 是 Rust 编译的，Chaquopy 的包仓库里不一定有 Android wheel。
真装不上就换成 Starlette：

```python
# api.py 顶部改动，业务代码不动
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, StreamingResponse
from starlette.staticfiles import StaticFiles
```

需要自己补的只有：`HTTPException` → `JSONResponse`、`Query(...)` → 手工读
`request.query_params`、丢掉自动生成的 `/docs`。约 150–200 行，`sources/`、
`download.py`、`tagging.py`、`library.py` 一行不动。

---

## 五、和桌面端的差异

| 能力 | 桌面 | 手机 |
|---|---|---|
| 监听地址 | `127.0.0.1:8765` | `127.0.0.1:8765`（相同） |
| 状态目录 | `~/.musicdock` | App 私有 `filesDir` |
| 下载目录 | `~/Music/MusicDock` | `Android/data/<包名>/files/Music` |
| 静态文件 | 仓库 `web/` | assets 解压后经 `MUSICDOCK_WEB_DIR` 传入 |
| 播放器 | `<audio>` | Media3 ExoPlayer（前台服务托管） |
| 系统曲库 | 无 | MediaStore 导出 |
| 打开文件夹 | Finder / 资源管理器 | 系统文件管理器（无「选中」） |
| 并发下载 | 2（可调 1–4） | 相同 |

### 存储：为什么不用公共音乐目录

Android 10+ 的分区存储下，往公共目录写要 MediaStore 或 SAF。**App 私有目录不需要任何权限**，
`Path` 语义完全不变，`download.py` / `library.py` / `tagging.py` 一行不用改。

代价是别的播放器看不到这些文件——所以才有「导出到系统曲库」这个功能。

---

## 六、导出到系统曲库

导出发生在**下载并打标完成之后**：mutagen 已经把标题/歌手/专辑/封面写进文件，
MediaStore 的扫描器会自己读出来，Kotlin 侧不需要重复写一遍标签。

```
Python 下载完成 → mutagen 写标签 → 入 SQLite
                                      ↓
                    POST /api/library/{id}/export
                                      ↓
            MusicDockBridge.exportAudio() → MediaStore
                                      ↓
                    content://media/.../audio/1234
                                      ↓
                    UPDATE downloads SET exported=1
```

### 三个必须守住的细节

1. **`IS_PENDING=1 → 拷贝 → IS_PENDING=0`**：否则扫描器可能在半截文件上跑，
   系统曲库出现 0 秒的坏条目。
2. **查重**：按 `RELATIVE_PATH + DISPLAY_NAME` 查，命中就更新而不是再插一条。
   所以重复导出是安全的。
3. **不需要任何存储权限**：Android 10 起，应用往 MediaStore 写自己创建的文件不需要权限。

### 必须让用户知道的事

文件是**移入**系统曲库的（`Music/MusicDock`），App 和其它音乐 App 共用同一份，不占双倍空间。
歌词在移入时写进数据库（`.lrc` 伴生文件留在原目录兜底）。**卸载 App 歌曲不会丢**：
公共音乐目录里的文件是普通媒体文件（真机实测），卸载只会清掉 App 私有数据；
重装后靠 `READ_MEDIA_AUDIO` 读权限继续访问这些文件。
设置里 `auto_export` 开关可以退回「只存 App 私有目录」的老行为。

---

## 七、已知限制

| 限制 | 说明 |
|---|---|
| **下载队列不跨进程存活** | 队列在内存里，App 被系统杀死后丢失。桌面端也一样。 |
| **部分国产 ROM 会杀后台** | MIUI / EMUI / ColorOS 需要手动加电池优化白名单。**这一步要写进首次启动引导**，不能只写文档。 |
| **没有「在文件夹中选中」** | Android 没有这个概念，只能打开目录。 |
| **打开目录不落在私有目录** | Android 11+ 的系统「文件」不允许第三方浏览 `Android/data`。点击后改为打开文件选择器并定位到公共 `Music`（能看到导出的 MusicDock），App 内弹窗同时给出可复制的曲库路径。 |
| **APK 约 35MB** | Chaquopy 内嵌 CPython 的必然代价。 |
| **只支持 arm64-v8a** | 省一半体积；32 位设备（多为 2017 年前）装不上。 |
| **导出后占双倍空间** | 无损一首 30–40MB，100 首就是 4GB。设置页有提示。 |

---

## 八、排错

| 现象 | 原因 | 处理 |
|---|---|---|
| 打开 App 黑屏/卡在加载页 | Python 服务没起来 | 启动时会先显示加载页，最长等 40 秒，超时后显示错误页和「重试」按钮；看通知栏的「本地服务启动失败」；日志在 `filesDir/musicdock.log`，logcat 里搜 `MusicDock-Server` |
| 通知栏报 `Cannot use GenericPlatform on Android` | Chaquopy 没有用 `AndroidPlatform` 初始化 | `ServerService.initPython()` 必须在任何 `Python.getInstance()` 之前调用 `Python.start(AndroidPlatform(context))`；这条是硬性要求，不是优化项 |
| 搜索没结果 | 手机网络访问不到音源 | 换 Wi-Fi 试；某些源在国内移动网络下会被限流 |
| 导出后系统播放器看不到 | 媒体库还没扫描完 | 等几秒，或在系统音乐 App 里下拉刷新 |
| 删歌失败 | 文件被播放器占用 | 先停止播放再删；手机端会自动切到迷你播放器 |
| 后台播放被中断 | 系统省电策略 | 设置 → 电池 → 音乐坞 → 不受限制 |

---

## 九、不做的事

- **不上 Google Play**：聚合音源类应用大概率因版权政策被拒。分发走 GitHub Releases 侧载。
- **不做局域网遥控**：手机是独立 App，不需要连电脑。
- **不做云端同步**：曲库、设置、歌单都在本地，没有账号体系。
- **不申请存储权限**：私有目录 + MediaStore 自己创建的条目，都不需要。
