$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Find-Python {
  $candidates = @(
    @("py", "-3.12"),
    @("py", "-3"),
    @("python")
  )
  foreach ($candidate in $candidates) {
    $exe = $candidate[0]
    $extra = @()
    if ($candidate.Length -gt 1) { $extra = $candidate[1..($candidate.Length - 1)] }
    try {
      & $exe @extra -c "import sys" 2>$null | Out-Null
      if ($LASTEXITCODE -eq 0) { return ,$candidate }
    } catch {
      continue
    }
  }
  return $null
}

$python = Find-Python
if (-not $python) {
  Write-Host "没找到 Python。请先安装 Python 3.11+，安装时勾选 “Add python.exe to PATH”。" -ForegroundColor Red
  exit 1
}

$exe = $python[0]
$extra = @()
if ($python.Length -gt 1) { $extra = $python[1..($python.Length - 1)] }

Write-Host ("使用 {0} {1} 创建虚拟环境..." -f $exe, ($extra -join " "))
& $exe @extra -m venv .venv
if ($LASTEXITCODE -ne 0) { throw "创建虚拟环境失败" }

$venvPython = Join-Path $Root ".venv\Scripts\python.exe"
& $venvPython -m pip install --upgrade pip 2>$null
& $venvPython -m pip install -e ".[dev]"
if ($LASTEXITCODE -ne 0) {
  # 国内网络下直连 PyPI 经常超时；失败后自动换镜像再试一次
  $index = $env:MUSICDOCK_PIP_INDEX
  if (-not $index) { $index = "https://pypi.tuna.tsinghua.edu.cn/simple" }
  Write-Host "直连 PyPI 失败，改用镜像重试：$index" -ForegroundColor Yellow
  & $venvPython -m pip install -e ".[dev]" --index-url $index
  if ($LASTEXITCODE -ne 0) {
    throw "依赖安装失败。可以设置环境变量 MUSICDOCK_PIP_INDEX 指向可用镜像后重试"
  }
}

Write-Host ""
Write-Host "安装完成。启动： scripts\start.bat（或双击根目录的 MusicDock.bat）" -ForegroundColor Green
