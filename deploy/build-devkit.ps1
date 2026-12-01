<#
    渝电光明（dsh-web-intranet）Windows x64 内网离线开发专用包 —— 构建脚本（在有外网的 Windows x64 构建机执行）

    内置内容：
      1. 完整项目源码（工作区当前最新代码，含 builtin_scripts、vendor-plugins、tests、tools、docs）
      2. 便携版 CPython 3.12 (win-x64) + uv.exe
      3. 便携版 Node.js 22 (win-x64) + npm/npx + 预装 esbuild (win32-x64)
      4. 全量 Windows x64 Python 3.12 离线 wheelhouse（FastAPI/SQLAlchemy/Alembic/pytest/ruff/docx/pptx/openpyxl/pandas 等）
      5. 一键离线初始化与开发脚本：01-setup.cmd / 02-verify.cmd / 03-dev-shell.cmd / 04-build-plugins.cmd / 内网开发.md

    用法：
      pwsh -File deploy\build-devkit.ps1
      pwsh -File deploy\build-devkit.ps1 -PythonHome "C:\path\to\cpython-3.12"
#>
[CmdletBinding()]
param(
    [string]$PythonHome = "",
    [string]$OutDir = ""
)
$ErrorActionPreference = 'Stop'

$root = Split-Path $PSScriptRoot -Parent
$dist = if ($OutDir) { [IO.Directory]::CreateDirectory($OutDir).FullName } else { [IO.Directory]::CreateDirectory((Join-Path $PSScriptRoot 'dist')).FullName }
$stage = [IO.Directory]::CreateDirectory((Join-Path $dist ("devkit-stage-" + [guid]::NewGuid()))).FullName
$template = Join-Path $PSScriptRoot 'devkit'
$bundle = Join-Path $dist ("dsh-web-intranet-dev-win-x64-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.zip')

function Resolve-PortablePython312 {
    param([string]$ExplicitHome)
    if ($ExplicitHome) {
        $exe = Join-Path $ExplicitHome 'python.exe'
        if (-not (Test-Path -LiteralPath $exe)) { throw "Specified -PythonHome missing python.exe: $ExplicitHome" }
        return (Resolve-Path -LiteralPath $ExplicitHome).Path
    }
    $uvRoot = Join-Path $env:APPDATA 'uv\python'
    if (Test-Path -LiteralPath $uvRoot) {
        $cand = Get-ChildItem -LiteralPath $uvRoot -Directory -Filter 'cpython-3.12*-windows-x86_64-*' |
            Sort-Object Name -Descending | Select-Object -First 1
        if ($cand -and (Test-Path -LiteralPath (Join-Path $cand.FullName 'python.exe'))) {
            return $cand.FullName
        }
    }
    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($uvCmd) {
        $found = & $uvCmd.Source python find 3.12 2>$null
        if ($LASTEXITCODE -eq 0 -and $found -and (Test-Path -LiteralPath $found.Trim())) {
            return Split-Path $found.Trim() -Parent
        }
    }
    throw 'Cannot locate a standalone Windows x64 Python 3.12 installation. Install via "uv python install 3.12" or pass -PythonHome.'
}

try {
    Write-Host '==> [1/6] Checking Node 22 & portable Python 3.12 runtimes...' -ForegroundColor Cyan
    $nodeExe = (Get-Command node.exe).Source
    $nodeHome = Split-Path $nodeExe -Parent
    $nodeTag = & $nodeExe -p "process.platform+'-'+process.arch+'-'+process.versions.node.split('.')[0]"
    if ($nodeTag -ne 'win32-x64-22') {
        throw "Use Windows x64 Node.js 22 to build this devkit (found: $nodeTag)."
    }

    $pySrcHome = Resolve-PortablePython312 -ExplicitHome $PythonHome
    $pySrcExe = Join-Path $pySrcHome 'python.exe'
    $pyVer = & $pySrcExe -c "import sys, platform; print(f'{sys.version_info.major}.{sys.version_info.minor}-{platform.machine()}')"
    Write-Host "    Python 3.12: $pySrcHome ($pyVer)"
    Write-Host "    Node 22:     $nodeHome ($nodeTag)"

    $offline = [IO.Directory]::CreateDirectory((Join-Path $stage '_offline')).FullName

    Write-Host '==> [2/6] Staging portable Python 3.12 + Node 22 + uv...' -ForegroundColor Cyan
    $pyDst = Join-Path $offline 'python'
    Copy-Item -LiteralPath $pySrcHome -Destination $pyDst -Recurse
    # Strip heavy stdlib test suites and __pycache__ from portable Python to keep bundle lean.
    foreach ($trim in @('Lib\test', 'Lib\idlelib', 'Lib\tkinter', 'Lib\turtledemo', 'tcl', 'Doc')) {
        $tp = Join-Path $pyDst $trim
        if (Test-Path -LiteralPath $tp) { Remove-Item -LiteralPath $tp -Recurse -Force }
    }
    Get-ChildItem -LiteralPath $pyDst -Directory -Filter '__pycache__' -Recurse | Remove-Item -Recurse -Force

    $nodeDst = [IO.Directory]::CreateDirectory((Join-Path $offline 'node')).FullName
    $nodeTools = [IO.Directory]::CreateDirectory((Join-Path $nodeDst 'node_modules')).FullName
    foreach ($name in 'node.exe', 'LICENSE') {
        $src = Join-Path $nodeHome $name
        if (Test-Path -LiteralPath $src) { Copy-Item -LiteralPath $src -Destination $nodeDst }
    }
    Copy-Item -LiteralPath (Join-Path $nodeHome 'node_modules\npm') -Destination $nodeTools -Recurse
    foreach ($name in 'npm', 'npx') {
        [IO.File]::WriteAllText(
            (Join-Path $nodeDst "$name.cmd"),
            "@echo off`r`n`"%~dp0node.exe`" `"%~dp0node_modules\npm\bin\$name-cli.js`" %*`r`n",
            [Text.Encoding]::ASCII
        )
    }

    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($uvCmd) {
        $toolsDir = [IO.Directory]::CreateDirectory((Join-Path $offline 'tools')).FullName
        Copy-Item -LiteralPath $uvCmd.Source -Destination (Join-Path $toolsDir 'uv.exe')
    }

    Write-Host '==> [3/6] Installing offline esbuild (win32-x64) for frontend plugins...' -ForegroundColor Cyan
    $esbuildDir = [IO.Directory]::CreateDirectory((Join-Path $offline 'esbuild')).FullName
    [IO.File]::WriteAllText(
        (Join-Path $esbuildDir 'package.json'),
        '{"name":"dsh-offline-esbuild","private":true}' + "`n",
        (New-Object Text.UTF8Encoding $false)
    )
    Push-Location $esbuildDir
    try {
        & "$nodeDst\node.exe" "$nodeTools\npm\bin\npm-cli.js" install --no-audit --no-fund esbuild@0.25.5
        if ($LASTEXITCODE -ne 0) { throw 'Failed to install offline esbuild.' }
    } finally { Pop-Location }
    $esbuildBin = Join-Path $esbuildDir 'node_modules\@esbuild\win32-x64\esbuild.exe'
    if (-not (Test-Path -LiteralPath $esbuildBin)) {
        throw "esbuild.exe not found after install: $esbuildBin"
    }

    Write-Host '==> [4/6] Downloading full Windows x64 Python 3.12 offline wheelhouse...' -ForegroundColor Cyan
    $reqFile = Join-Path $offline 'requirements-devkit.txt'
    $wheelDir = [IO.Directory]::CreateDirectory((Join-Path $offline 'wheelhouse')).FullName
    $pyReqGen = @"
import pathlib, tomllib
root = pathlib.Path(r'$root')
# 1. 优先严格锁定 deploy/platform/requirements.txt 的生产精确版本（防新版主版本破坏性变更）
pinned = [
    ln.strip()
    for ln in (root / 'deploy' / 'platform' / 'requirements.txt').read_text(encoding='utf-8').splitlines()
    if ln.strip() and not ln.strip().startswith('#')
]
pyproj = tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))
deps = list(pyproj['project']['optional-dependencies']['dev'])
extra = [
    'pandas>=2.2,<3',
    'pymysql>=1.1.1',
    'packaging>=24.0',
    'pdfplumber>=0.11.0',
    'requests>=2.32.0',
    'pip>=24.0',
    'setuptools>=68',
    'wheel>=0.43',
]
seen = set()
out = []
for item in pinned + extra + deps:
    key = item.split('>=')[0].split('==')[0].split('<')[0].split('[')[0].strip().lower()
    if key not in seen:
        seen.add(key)
        out.append(item)
pathlib.Path(r'$reqFile').write_text('\n'.join(out) + '\n', encoding='utf-8')
print(f'Generated {len(out)} pinned devkit requirements')
"@
    & $pySrcExe -c $pyReqGen
    if ($LASTEXITCODE -ne 0) { throw 'Failed to extract requirements from pyproject.toml.' }

    # Ensure pip exists in a temporary downloader venv (standalone uv python may omit pip).
    $dlVenv = Join-Path $stage '_dl_venv'
    if ($uvCmd) {
        & $uvCmd.Source venv --python $pySrcExe --seed $dlVenv
    } else {
        & $pySrcExe -m venv $dlVenv
    }
    if ($LASTEXITCODE -ne 0) { throw 'Failed to create temporary wheel downloader venv.' }
    $dlPy = Join-Path $dlVenv 'Scripts\python.exe'
    & $dlPy -m pip download --only-binary=:all: --python-version 3.12 --platform win_amd64 --dest $wheelDir -r $reqFile
    if ($LASTEXITCODE -ne 0) {
        Write-Host '    Retrying wheel download allowing pure-Python sdist fallback...' -ForegroundColor Yellow
        & $dlPy -m pip download --dest $wheelDir -r $reqFile
        if ($LASTEXITCODE -ne 0) { throw 'pip download failed for devkit wheelhouse.' }
    }
    Remove-Item -LiteralPath $dlVenv -Recurse -Force
    $wheelCount = (Get-ChildItem -LiteralPath $wheelDir -File).Count
    Write-Host "    Downloaded $wheelCount wheel/archive files into _offline/wheelhouse"

    Copy-Item -LiteralPath (Join-Path $template 'env.cmd') -Destination $offline

    Write-Host '==> [5/6] Enumerating live project source files...' -ForegroundColor Cyan
    $paths = git -c "safe.directory=$($root.Replace('\','/'))" -c core.quotepath=false -C $root ls-files --cached --others --exclude-standard
    if ($LASTEXITCODE -or -not $paths) { throw 'Cannot enumerate project source via git ls-files.' }
    $paths = $paths | Where-Object {
        $rel = $_.Replace('\', '/')
        (Test-Path -LiteralPath (Join-Path $root $rel) -PathType Leaf) `
            -and $rel -notlike 'deploy/dist/*' `
            -and $rel -notlike 'deploy/offline-dist/*' `
            -and $rel -notlike 'deploy/backups/*' `
            -and $rel -ne 'deploy/.env' `
            -and $rel -notlike '.venv/*' `
            -and $rel -notlike '*.pyc'
    }

    Write-Host '==> [6/6] Packing Windows x64 offline devkit ZIP...' -ForegroundColor Cyan
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $tmpZip = Join-Path $stage 'bundle.zip'
    $zip = [IO.Compression.ZipFile]::Open($tmpZip, 'Create', [Text.Encoding]::UTF8)
    function Add-ZipFile([string]$fullPath, [string]$entryName) {
        $null = [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $fullPath, $entryName, 'Fastest')
    }
    try {
        foreach ($p in $paths) {
            Add-ZipFile (Join-Path $root $p) ($p.Replace('\', '/'))
        }
        foreach ($launcher in '01-setup.cmd', '02-verify.cmd', '03-dev-shell.cmd', '04-build-plugins.cmd', '内网开发.md') {
            Add-ZipFile (Join-Path $template $launcher) $launcher
        }
        Get-ChildItem -LiteralPath $offline -File -Recurse -Force | ForEach-Object {
            $relEntry = [IO.Path]::GetRelativePath($stage, $_.FullName).Replace('\', '/')
            Add-ZipFile $_.FullName $relEntry
        }
    } finally {
        $zip.Dispose()
    }
    Move-Item -LiteralPath $tmpZip -Destination $bundle -Force
    $sizeMB = [math]::Round((Get-Item -LiteralPath $bundle).Length / 1MB, 1)
    Write-Host ""
    Write-Host "Ready: $bundle ($sizeMB MB)" -ForegroundColor Green
    Write-Host "Intranet Windows usage: unzip -> double-click 01-setup.cmd -> double-click 02-verify.cmd"
} finally {
    if ((Test-Path -LiteralPath $stage) -and ((Split-Path (Resolve-Path -LiteralPath $stage).Path -Parent) -eq $dist)) {
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
}
