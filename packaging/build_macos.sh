#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
VERSION="$("$PY" -c 'import musicdock; print(musicdock.__version__)')"
ARCH="$(uname -m)"
APP="$ROOT/dist/MusicDock.app"
DMG="$ROOT/dist/MusicDock-${VERSION}-macOS-${ARCH}.dmg"
ZIP="$ROOT/dist/MusicDock-${VERSION}-macOS-${ARCH}.zip"

echo "==> 生成图标"
mkdir -p "$ROOT/build/icon"
if [ ! -f "$ROOT/build/icon/logo.svg.png" ]; then
  qlmanage -t -s 1024 -o "$ROOT/build/icon" "$ROOT/assets/logo.svg" >/dev/null 2>&1
fi
ICONSET="$ROOT/build/MusicDock.iconset"
rm -rf "$ICONSET"
mkdir -p "$ICONSET"
resize() { sips -z "$1" "$1" "$ROOT/build/icon/logo.svg.png" --out "$2" >/dev/null; }
resize 16 "$ICONSET/icon_16x16.png"
resize 32 "$ICONSET/icon_16x16@2x.png"
resize 32 "$ICONSET/icon_32x32.png"
resize 64 "$ICONSET/icon_32x32@2x.png"
resize 128 "$ICONSET/icon_128x128.png"
resize 256 "$ICONSET/icon_128x128@2x.png"
resize 256 "$ICONSET/icon_256x256.png"
resize 512 "$ICONSET/icon_256x256@2x.png"
resize 512 "$ICONSET/icon_512x512.png"
resize 1024 "$ICONSET/icon_512x512@2x.png"
iconutil -c icns "$ICONSET" -o "$ROOT/packaging/musicdock.icns"

echo "==> PyInstaller 打包"
cd "$ROOT"
"$PY" -m PyInstaller --noconfirm --clean \
  --distpath "$ROOT/dist" --workpath "$ROOT/build/pyinstaller" \
  "$ROOT/packaging/MusicDock.spec"

echo "==> ad-hoc 签名"
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"

echo "==> 生成 DMG"
STAGE="$(mktemp -d)"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
rm -f "$DMG"
hdiutil create -volname "MusicDock ${VERSION}" -srcfolder "$STAGE" \
  -ov -format UDZO "$DMG" >/dev/null
rm -rf "$STAGE"

echo "==> 生成 ZIP"
rm -f "$ZIP"
ditto -c -k --keepParent "$APP" "$ZIP"

echo
echo "完成："
du -sh "$APP" "$DMG" "$ZIP"
