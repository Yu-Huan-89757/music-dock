# 一键构建 Windows 安装包
#
# 用法（在仓库根目录执行）：
#   powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build_windows.ps1
#
# 前置：仓库根目录有 .venv（scripts\setup.bat 会建好）、装了 Inno Setup 6（ISCC.exe）。
# 产物：dist\MusicDock\（免安装目录版）、dist\installer\MusicDock-Setup-<版本>.exe

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
  throw "没找到 .venv，先跑 scripts\setup.bat 装依赖"
}

function Find-Iscc {
  $candidates = @(
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe",
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
  )
  foreach ($candidate in $candidates) {
    if (Test-Path $candidate) { return $candidate }
  }
  $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
  if ($cmd) { return $cmd.Source }
  return $null
}

Write-Host "== 1/3 安装打包依赖 ==" -ForegroundColor Cyan
& $Python -m pip install --quiet --upgrade pyinstaller
if ($LASTEXITCODE -ne 0) {
  & $Python -m pip install --quiet --upgrade pyinstaller --index-url https://pypi.tuna.tsinghua.edu.cn/simple
}

Write-Host "== 2/3 打包桌面程序 ==" -ForegroundColor Cyan
& $Python -m PyInstaller (Join-Path $PSScriptRoot "MusicDock.spec") --noconfirm --clean --distpath dist --workpath build
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败" }

$iscc = Find-Iscc
if (-not $iscc) {
  Write-Warning "没找到 ISCC.exe（Inno Setup 6），跳过安装包，只产出 dist\MusicDock 免安装版。"
  Write-Warning "安装 Inno Setup 后重跑本脚本即可生成 Setup.exe。"
  exit 0
}

Write-Host "== 3/3 生成安装包 ==" -ForegroundColor Cyan
& $iscc (Join-Path $PSScriptRoot "MusicDock.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup 编译失败" }

Write-Host ""
Get-ChildItem (Join-Path $Root "dist\installer") | ForEach-Object {
  Write-Host ("安装包：{0}（{1:N1} MB）" -f $_.FullName, ($_.Length / 1MB)) -ForegroundColor Green
}
