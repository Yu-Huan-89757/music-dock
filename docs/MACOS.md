# macOS 打包与安装

## 产物

`./packaging/build_macos.sh` 会在 `dist/` 下生成三样东西：

| 文件 | 说明 |
| --- | --- |
| `MusicDock.app` | 可直接双击的 App Bundle（内含 Python 运行时、依赖和前端静态文件） |
| `MusicDock-<版本>-macOS-<架构>.dmg` | 安装镜像：打开后把 `MusicDock` 拖进 `Applications` |
| `MusicDock-<版本>-macOS-<架构>.zip` | 绿色版：解压后双击 `MusicDock.app` |

当前只构建 Apple Silicon（arm64）。Intel Mac 可以用源码方式运行，或自行在 Intel 机器上执行同一脚本。

## 构建

```bash
cd RuiC-MusicDock
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]" pyinstaller
./packaging/build_macos.sh
```

脚本会做四件事：

1. 把 `assets/logo.svg` 渲染成 `packaging/musicdock.icns`（`qlmanage` + `sips` + `iconutil`）
2. 用 `packaging/MusicDock.spec` 跑 PyInstaller，入口是 `packaging/musicdock_app.py`
3. `codesign --force --deep --sign -` 做 ad-hoc 签名，并 `codesign --verify`
4. 用 `hdiutil` 生成 DMG（含 `Applications` 软链）、用 `ditto` 生成 ZIP

依赖系统自带的 `codesign`、`iconutil`、`hdiutil`、`sips`、`qlmanage`，不需要完整 Xcode。

## 打包后为什么能跑

- 启动器 `packaging/musicdock_app.py`：服务已在跑就只开浏览器，否则调用 `musicdock serve --log-file ~/.musicdock/musicdock.log`
- 前端静态文件以 `datas` 打进 `_MEIPASS/web`，`musicdock/api.py` 的 `_resolve_web_dir()` 会优先用打包后的路径
- PyInstaller 用 `collect_submodules("musicdock")` 收齐音源、封面、歌词等动态引用；uvicorn 的 loop/protocol 模块单独列了 hiddenimports
- App 以窗口程序打包（`console=False`），没有 Dock 之外的窗口；退出 App 即停止服务

## 安装

```bash
open dist/MusicDock-1.0.0-macOS-arm64.dmg   # 拖进 Applications
```

首次打开会被 Gatekeeper 拦下（没有 Apple 公证，只有 ad-hoc 签名）：

- 方法一：在 `/Applications` 里右键点 `MusicDock` → 打开
- 方法二：`xattr -dr com.apple.quarantine /Applications/MusicDock.app`

之后双击会启动服务并自动打开 <http://127.0.0.1:8765>。

## 调试

直接跑 Bundle 里的可执行文件，可以在终端看到日志：

```bash
./dist/MusicDock.app/Contents/MacOS/MusicDock
```

如果已经有常驻服务（比如 launchd 那份）在 8765 上，App 只会开浏览器、不会起第二份。

## 卸载

```bash
rm -rf /Applications/MusicDock.app
```

用户数据不在 App 里：曲库/设置/日志在 `~/.musicdock`，下载目录默认 `~/Music/MusicDock`，需要的话一并删除。

## 已知边界

- 未做 Apple 公证，首次打开必须右键「打开」或清 quarantine 属性
- 只出 arm64；Intel Mac 需要自行构建或源码运行
- 端口固定 8765（可用 `MUSICDOCK_PORT` 覆盖，但 App 里的健康检查也会读同一个变量）
- App 退出即停服务；想常驻请用 `scripts/install_launchd.sh`
