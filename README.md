<p align="center">
  <img src="assets/logo.svg" width="112" height="112" alt="RuiC-MusicDock logo">
</p>

<h1 align="center">RuiC-MusicDock</h1>

<p align="center">
  本地优先的多音源音乐搜索与下载工作台<br>
  九个公开音源 · 默认八个一起搜 · 无损优先 · 封面歌词自动归档
</p>

![音乐坞首页](docs/screenshots/home.png)

音乐坞是一个跑在本机的 Web 应用：在浏览器里并发搜索九个公开音源，试听、批量下载，音频、封面和歌词一起落到自己的硬盘，曲库和设置存在本地 SQLite。没有账号体系，没有云端同步，也没有把请求转发到任何自建服务器；macOS、Windows、Linux 都能跑，Android 上还有独立 App。

## 功能

- **多音源聚合搜索**：网易云、酷我、5sing、Audius、ccMixter、维基共享资源、Jamendo、自由音乐档案（FMA），另外可手动开启互联网档案馆（默认关闭）。
- **逐源流式返回**：哪个音源先返回就先显示，不用等最慢的那个；单源超时 12 秒，不影响其它源。
- **无损优先**：网易云通过公开聚合镜像取 FLAC（无需登录），失败自动回落官方 320K；酷我直连最高 320K；ccMixter、维基支持 FLAC/OGG 原文件。
- **真正的完整文件**：下载前校验文件头，下载后读真实时长与码率，10 秒试听片段不会被当成整首收进曲库。
- **自动归档**：文件名统一为「歌手 - 歌名」，写入标题/艺术家/专辑/封面/歌词，同时落一份 `.lrc` 和一张同名封面图（音源没封面时，按歌手 + 歌名去 iTunes 补一张）。
- **下载队列**：2 并发、实时进度、速度、取消；SSE 推送，刷新页面不丢正在跑的任务视图；搜索页可「一键下载全部」。
- **播放队列**：搜索结果支持单首或「全部加入队列」；播放器/迷你条可随时查看当前队列、点击切歌、移除或清空；上一曲/下一曲与顺序、列表循环、单曲循环、随机四种模式在迷你条和「正在播放」页都能切换（手机端由 Media3 接管，锁屏与通知栏同步）。
- **本地曲库**：SQLite 记录，支持筛选、Range 播放、Finder 定位、下载封面、删除文件。
- **歌单导入**：网易云、酷我、QQ 音乐公开歌单，解析后批量入队。
- **跨源歌词**：优先用歌曲所在音源，缺失时按标题与时长去网易云匹配；桌面端顶部单行歌词条可拖动并记住位置，手机「正在播放」页可切到居中滚动歌词，当前行放大高亮、上下渐隐。
- **分享式链接**：`?q=关键词` 直接打开搜索结果。
- **响应式界面**：桌面与手机都能用；手机端保留音质标记。
- **手机端 App**：Android 10+ 独立运行，Python 服务、曲库、下载全在手机本地，不需要连电脑；原生播放器支持熄屏与锁屏控制，一键导出到系统音乐库。

## 界面

| 搜索结果 | 曲库与设置 |
| --- | --- |
| ![搜索结果](docs/screenshots/search.png) | ![设置](docs/screenshots/settings.png) |

| 歌单导入 | 手机端 |
| --- | --- |
| ![歌单导入](docs/screenshots/playlist.png) | ![手机端](docs/screenshots/mobile.png) |

## 赞赏支持

<p align="center">
  <img src="assets/wechat-donate.png" width="300" alt="微信赞赏码" />
</p>

<p align="center">微信扫码赞赏</p>

## 支持音源

| 音源 | 搜索 | 下载 | 无损 | 歌词 | 歌单 | 说明 |
| --- | --- | --- | --- | --- | --- | --- |
| 网易云音乐 | ✅ | ✅ | ✅ FLAC（公开镜像） | ✅ | ✅ | 默认启用；部分版权曲目会搜索到翻唱/替代版本 |
| 酷我音乐 | ✅ | ✅ | 视曲库，最高 320K | ✅ | ✅ | 默认启用；移动端公开接口 |
| 5sing | ✅ | ✅ | 上传者音质 | — | — | 原创/翻唱/伴奏，无需登录 |
| Audius | ✅ | ✅ | — | — | — | 免费独立音乐，公开 API |
| ccMixter | ✅ | ✅ | ✅ FLAC | — | — | CC 授权，注意每首曲目的许可 |
| 维基共享资源 | ✅ | ✅ | ✅ FLAC/OGG | — | — | 公有领域 / CC 音频 |
| Jamendo | ✅ | ✅ | — | — | — | 默认启用；CC 授权独立音乐，免费流约 128–160kbps VBR |
| 自由音乐档案（FMA） | ✅ | ✅ | ✅ 部分 | — | — | 默认启用；CC 授权，多为 320K，少量无损，许可逐首不同 |
| 互联网档案馆 | ✅ | ✅ | ✅ 常有 FLAC | — | — | 默认关闭；公共版权 / 独立厂牌 / 现场录音，需能访问 archive.org |


### 海外音源

这批海外音源是对着 [musicdl](https://github.com/CharlesPikachu/musicdl) 的音源清单核对的，只接入**不需要账号、不碰 DRM、能拿到完整音频文件**的平台：

| 平台 | 接入方式 |
| --- | --- |
| Jamendo | 站内公开接口，带一个按路径现算的签名头即可，不用 client_id；有整首下载流 |
| Free Music Archive | 搜索页与曲目页都内嵌 JSON，`fileUrl` 是直链 |
| Internet Archive | 公开文件，常有 FLAC；条目检索要能访问 archive.org（默认关闭） |
| Audius / ccMixter / 维基共享资源 | 早已接入，公开 API 或直链 |

HTTP 请求统一走 `httpx`，默认读取系统代理：本机能连外网时，互联网档案馆、FMA 这些海外源会自动可用；连不上时只影响它自己，不拖累别的音源。

## 下载安装（Windows）

不想碰命令行就直接下安装包（[最新版本](https://github.com/HRuiCcc/RuiC-MusicDock/releases/latest)）：

| 文件 | 说明 |
| --- | --- |
| `MusicDock-Setup-1.0.0.exe` | **安装版**：装到 `%LOCALAPPDATA%\Programs\MusicDock`，带开始菜单/桌面快捷方式与卸载项，可选开机自启；单用户安装，不需要管理员权限 |
| `MusicDock-1.0.0-portable-win64.zip` | **绿色版**：解压后双击 `MusicDock.exe` 直接用，不写注册表 |

双击后会在本机起服务并自动打开 <http://127.0.0.1:8765>；程序已经在跑时再次双击，只会把界面叫到前面，不会重复起进程。
自己打包的方法见 [docs/WINDOWS.md](docs/WINDOWS.md#五自己打安装包)。

## 下载安装包

不想装 Python？直接下打包好的桌面版（[最新 Release](https://github.com/HRuiCcc/RuiC-MusicDock/releases/latest)）：

| 平台 | 文件 | 说明 |
| --- | --- | --- |
| macOS（Apple Silicon） | `MusicDock-1.0.0-macOS-arm64.dmg` | 打开后把 `MusicDock` 拖进 `Applications` |
| macOS 绿色版 | `MusicDock-1.0.0-macOS-arm64.zip` | 解压后双击 `MusicDock.app` |
| Windows | `MusicDock-Setup-1.0.0.exe` | 安装版，带开始菜单 / 桌面快捷方式 |
| Windows 绿色版 | `MusicDock-1.0.0-portable-win64.zip` | 解压即用，不写注册表 |

macOS 版没有做 Apple 公证：首次打开会被 Gatekeeper 拦下，右键点 `MusicDock` → 打开即可；也可以在终端执行 `xattr -dr com.apple.quarantine /Applications/MusicDock.app`。

自己打包 macOS 版：`./packaging/build_macos.sh`（需要命令行工具里的 `codesign` / `hdiutil`），细节见 [docs/MACOS.md](docs/MACOS.md)。

## 手机端（Android）

Android 10 及以上是**独立 App**：Python 服务、曲库数据库、下载目录全在手机本地，
不用连电脑，出门在外也能搜、能下、能听。

| 能力 | 说明 |
| --- | --- |
| 完全离线运行 | 服务只监听手机本机 `127.0.0.1`，不依赖任何桌面端 |
| 熄屏与后台播放 | 原生播放器（Media3）由前台服务托管，锁屏、通知栏、耳机按键都能控制 |
| 息屏下载 | 下载队列跑在前台服务里，切后台不中断 |
| 自动放入系统曲库 | 下载完成后文件移入系统音乐库（共用一份），其它音乐 App 直接扫描得到 |
| 不需要重写音源 | 11 个音源适配器原样打包，桌面端和手机端是同一份 Python 代码 |

构建方式与 M0 验证清单见 [docs/MOBILE.md](docs/MOBILE.md)。

> 下载完成后歌曲会自动**移入**系统音乐库（`Music/MusicDock`，设置里可关）：磁盘只保留一份，
> App 自己的播放、歌词、封面都直接走这份文件，其它音乐 App 立刻能扫描到。手动「导出」也是移动语义。

## 快速开始

环境要求：Windows 10/11、macOS、Linux，Python 3.11+。不需要 ffmpeg，也不需要 Node.js。

### 一键安装

macOS / Linux：

```bash
cd RuiC-MusicDock
./scripts/setup.sh
./scripts/start.sh
```

Windows（双击或在终端执行都行）：

```bat
cd RuiC-MusicDock
scripts\setup.bat
scripts\start.bat
```

也可以直接双击仓库根目录的 `MusicDock.bat`：没装依赖会先装，装完就起服务并打开浏览器。
Windows 上的适配细节、实测记录与排错，见 [docs/WINDOWS.md](docs/WINDOWS.md)。

打开 <http://127.0.0.1:8765>。

### 手动安装

macOS / Linux：

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
musicdock serve
```

Windows（PowerShell）：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
musicdock serve
```

`musicdock serve` 会自动打开浏览器；不想自动打开就加 `--no-open`。

### 登录自启

macOS：

```bash
./scripts/install_launchd.sh
```

会写入 `~/Library/LaunchAgents/com.ruic.musicdock.plist`，以后登录即启动，崩溃自动拉起。取消：

```bash
./scripts/uninstall_launchd.sh
```

Windows（计划任务，登录即启动，失败自动重试）：

```bat
scripts\install_windows.bat
```

取消：

```bat
scripts\uninstall_windows.bat
```

日志在 `%USERPROFILE%\.musicdock\musicdock.log`。

默认只监听 `127.0.0.1`，不要直接暴露到公网。这是一个单用户本地工具，没有鉴权。

## 命令行

```bash
# 终端搜索（默认只搜 8 个默认音源）
musicdock search "晴天 周杰伦"

# 搜索并下载第一条结果
musicdock download "晴天 周杰伦"

# 指定音源、序号、音质
musicdock search "lofi" --sources audius,ccmixter
musicdock download "eyewall" --sources ccmixter --index 1 --quality lossless

# 启动服务
musicdock serve --port 8765
```

`download` 的质量参数：`lossless`（默认，无损优先）、`best`（同前）、`standard`（标准音质）。

## 无损是怎么拿到的

网易云的 FLAC 走公开聚合镜像 `GD 音乐台` 的无登录接口；这条链路拿不到时，自动回落到网易云官方播放地址的 320K，再不行才用官方外链的 128K。三条链路都失败才会报错。

```text
公开镜像 FLAC → 官方播放地址 320K → 官方外链 128K
```

- 镜像对并发敏感，代码里做了串行化、短缓存（6 分钟）和 503 退避。
- 设置页可以一键关闭镜像；关闭后只走官方公开接口，最高 320K。
- 不登录、不携带账号 Cookie、不破解 DRM、不绕过付费墙。没有公开音源的曲目会明确失败。
- 下载完成前用 `mutagen` 读真实时长，并检查码率与文件头；试听片段会被丢弃。

## ⚙️ 工作原理

```mermaid
flowchart LR
    U["浏览器 / CLI"] --> API["FastAPI<br/>搜索 · 下载 · 曲库 · SSE"]
    API --> S["聚合搜索<br/>asyncio 并发 + 单源超时"]
    S --> N["网易云<br/>官方搜索 + 播放地址"]
    S --> K["酷我<br/>r.s 搜索 + mobi 接口"]
    S --> F["5sing / Audius / ccMixter<br/>维基 / Jamendo / FMA"]
    S --> I["互联网档案馆<br/>条目检索 + 文件清单"]
    S --> Q["QQ / 酷狗<br/>搜索可用，直链受限"]
    N --> D{"需要无损?"}
    D -- "是" --> M["公开聚合镜像<br/>FLAC 直链"]
    D -- "否 / 镜像失败" --> O["官方公开接口<br/>320K / 128K"]
    M --> DL["下载管理器<br/>并发 · 进度 · 取消"]
    O --> DL
    K --> DL
    F --> DL
    I --> DL
    Q --> DL
    DL --> V["完整文件校验<br/>时长 / 码率 / 文件头"]
    V --> T["写标签 + 封面 + 歌词<br/>SQLite 曲库"]
    T --> L["本地文件<br/>Web 曲库播放"]
```

### 核心链路

1. **并发搜索**：每个音源一个协程，`asyncio.wait_for` 限制 12 秒，结果用 SSE 逐源推送；前端先渲染快的源，再逐步补齐。
2. **统一模型**：所有音源都归一成 `Track`（音源、ID、标题、歌手、专辑、时长、封面、可用音质），音质只保留 `flac / 320k / 192k / 128k` 四档。
3. **解析直链**：下载时才解析真实地址，客户端只回传 `uid`；各站内部参数（hash、vkey 等）留在服务端缓存里。
4. **完整性校验**：下载到临时文件后检查首字节容器格式、实际时长和码率，再决定是否入库；不完整或试听片段直接丢弃。
5. **归档**：写 ID3/FLAC/MP4/Vorbis 标签，嵌入封面和歌词，生成同名 `.lrc` 与封面图，最后写入 SQLite 并通知前端刷新曲库。

## 项目结构

```text
RuiC-MusicDock/
├── musicdock/
│   ├── api.py            # FastAPI 路由与 SSE
│   ├── search.py         # 聚合搜索、缓存、逐源流式返回
│   ├── download.py       # 下载队列、进度、校验、归档
│   ├── playlist.py       # 网易云 / 酷我 / QQ 歌单解析
│   ├── cover.py          # 封面取图、补齐与落盘
│   ├── lyrics.py         # 歌词与跨源兜底匹配
│   ├── tagging.py        # 标签、封面、歌词写入
│   ├── library.py        # SQLite 曲库与设置
│   ├── models.py         # Track / AudioTarget
│   ├── quality.py        # 音质归一化
│   └── sources/          # 十一个音源适配器 + 公开镜像
├── web/                  # 无构建步骤的原生前端
├── tests/                # 42 个单元/API 测试
├── scripts/              # 安装、启动、launchd / Windows 计划任务
├── docs/screenshots/
└── assets/
```

## API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/search?q=&sources=&limit=` | 一次性聚合搜索 |
| GET | `/api/search/stream?...` | SSE 逐源返回 |
| GET | `/api/lyrics/{uid}` | 歌词（含跨源兜底） |
| GET | `/api/preview/{uid}` | 试听代理，透传 Range |
| POST | `/api/downloads` | 入队，body `{items:[{uid}], quality}` |
| GET | `/api/downloads` | 活动任务 + 最近完成 |
| DELETE | `/api/downloads/{job_id}` | 取消任务 |
| GET | `/api/events` | SSE 下载/曲库事件 |
| GET | `/api/library?q=&limit=` | 本地曲库 |
| GET | `/api/library/{id}/stream` | 本地播放，支持 Range |
| GET | `/api/library/{id}/cover` | 下载专辑封面（优先读内嵌，其次远程） |
| GET | `/api/library/{id}/lyrics` | 本地歌词（同名 .lrc → 内嵌标签 → 在线兜底） |
| POST | `/api/library/{id}/reveal` | 在文件管理器中显示（Android 退化为打开目录） |
| GET | `/api/library/{id}/download` | 带 `attachment` 的附件下载，手机存离线副本用 |
| POST | `/api/library/{id}/export` | 导出单首到系统音乐库（仅 Android） |
| POST | `/api/library/export-all` | 批量导出，返回成功数与失败清单 |
| DELETE | `/api/library/{id}?delete_file=true` | 删除记录与文件（导出过的连系统曲库副本一起删） |
| POST | `/api/playlist` | 解析歌单，body `{url}` |
| GET/PUT | `/api/settings` | 设置读写 |
| GET | `/api/net` | 运行环境：平台、监听范围、局域网地址、已导出数 |
| GET | `/api/health` | 健康检查（含平台标识） |

交互式文档：`http://127.0.0.1:8765/docs`。

## 配置

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `MUSICDOCK_HOME` | `~/.musicdock`（Windows：`%USERPROFILE%\.musicdock`） | 数据库、缓存、日志目录；Android 上是 App 私有目录 |
| `MUSICDOCK_MUSIC_DIR` | `~/Music/MusicDock` | 默认下载目录（设置页可改）；Android 上是 `Android/data/<包名>/files/Music` |
| `MUSICDOCK_WEB_DIR` | 仓库里的 `web/` | 前端静态文件目录；Android 上由 App 从 assets 解压后指定 |
| `MUSICDOCK_HOST` | `127.0.0.1` | 监听地址 |
| `MUSICDOCK_PORT` | `8765` | 监听端口 |
| `MUSICDOCK_MIRRORS` | `1` | 设为 `0` 关闭公开无损镜像 |

运行期设置：保存目录、并发数（1–4，重启生效）、默认音质、无损镜像开关。

## 测试

```bash
source .venv/bin/activate
pytest -q
```

当前 46 项测试覆盖音质归一、文件名清洗（含 Windows 保留名）、歌单识别、设置读写、Range 播放、删除文件、下载参数校验、封面格式识别与落盘、歌词文件读取、跨平台文件管理器命令，以及三个海外音源的解析逻辑（Jamendo 取流顺序、FMA 行内 JSON 与封面、互联网档案馆文件筛选与码率估算）。

## 已知边界

- 网易云、QQ 音乐的版权曲目并不总是能搜到原版；没有公开音源的曲目会明确失败，不会伪造成功。
- 网易云无损依赖公开聚合镜像，第三方接口可能临时 503 或失效；已做重试与回落，但无法保证长期稳定。
- QQ 音乐、酷狗仍内置但默认关闭：未登录时大部分曲目没有公开直链，失败率明显偏高，所以没有列进上面的音源表。
- Jamendo 只给约 128–160kbps 的免费 VBR 流，没有无损；FMA、Jamendo 的曲目许可逐首不同（部分禁止商用或改编），下载前请核对该曲目页。
- 互联网档案馆默认关闭：检索要访问 archive.org，国内网络通常需要代理；MP3 码率随条目不同，界面按文件大小与时长估算。
- 歌单解析上限 300 首（网易云）。
- 单用户本地应用，没有登录鉴权；不要暴露到公网。
- 「在文件管理器中显示」按平台走：macOS 用 Finder、Windows 调 Shell 接口
  `SHOpenFolderAndSelectItems` 在资源管理器里选中文件、Linux 用 xdg-open；
  都没有时提示不支持。（Windows 上不拼 `explorer /select,` 命令行：路径带空格时窗口都
  开不出来，不带空格时只开目录不选中，见 [docs/WINDOWS.md](docs/WINDOWS.md)。）
- Windows 默认受 260 字符路径限制：下载目录太深 + 歌名太长时可能写入失败，建议把下载目录放在 `D:\Music\MusicDock` 这类短路径。

## 致谢

- 感谢 GD 音乐台提供的公开聚合接口，以及网易云、酷我、5sing、Audius、ccMixter、维基共享资源、Jamendo、Free Music Archive、Internet Archive 等平台。
- 界面图标为项目内自绘 SVG，无外部图标依赖。

## 许可

[MIT](LICENSE)。音乐版权归各权利方所有；本项目只聚合公开可访问的接口，不存储、不分发任何音频内容。
