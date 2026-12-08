<#
    渝电小信（dsh-web-intranet）内网离线部署镜像包 —— 构建脚本（在有外网的构建机上跑）

    构建并导出全部 10 个 linux/amd64 单平台镜像（关闭 provenance/sbom 以兼容内网旧版 Docker），
    搭配离线净化版五子栈编排文件与一键安装/升级脚本 install.sh，打成单个分发包：
      deploy\dist\dsh-web-offline-<版本>-amd64.tar

    用法：
      pwsh -File deploy\build-offline.ps1                     # 构建全部镜像 + 导出压缩 + 打包
      pwsh -File deploy\build-offline.ps1 -SkipBuild          # 复用已构建好的本地镜像，仅重打包
      pwsh -File deploy\build-offline.ps1 -Version 1.0.0      # 指定发行版本号
      pwsh -File deploy\build-offline.ps1 -Idp isc -IscMode cas_direct -AccessMode all -PlatformAdmins <管理员域账号>
#>
[CmdletBinding()]
param(
    [string]$Version = "",
    [string]$OutDir = "",
    [switch]$SkipBuild,
    [string]$Idp = "",
    [string]$IscMode = "cas_direct",
    [string]$IscBase = "http://cas.cq.sgcc.com.cn",
    [string]$PortalBase = "http://portalnew.cq.sgcc.com.cn",
    [string]$VerifyService = "http://tbbb.cq.sgcc.com.cn:80/report_main",
    [string]$AccessMode = "",
    [string]$PlatformAdmins = ""
)
$ErrorActionPreference = 'Stop'

$Root = Split-Path $PSScriptRoot -Parent
if ([string]::IsNullOrWhiteSpace($Version)) {
    $pyproj = Join-Path $Root 'pyproject.toml'
    if (Test-Path $pyproj) {
        $verMatch = Select-String -Path $pyproj -Pattern '^version\s*=\s*"([^"]+)"' | Select-Object -First 1
        if ($verMatch -and $verMatch.Matches.Count -gt 0) {
            $Version = $verMatch.Matches[0].Groups[1].Value.Trim()
        }
    }
    if ([string]::IsNullOrWhiteSpace($Version)) { $Version = "1.0.0" }
}
$Deploy = $PSScriptRoot
$Dist = if ($OutDir) { [IO.Directory]::CreateDirectory($OutDir).FullName } else { [IO.Directory]::CreateDirectory((Join-Path $Deploy 'dist')).FullName }
$Pkg = "dsh-web-offline-$Version-amd64"
$Stage = Join-Path $Dist $Pkg

# 读取默认实例镜像名（与 deploy/.env.example 保持单一事实源）
$InstanceImage = "dsh-web-instance:0.2.2-rc.2"
$envEx = Get-Content -LiteralPath (Join-Path $Deploy '.env.example') -Encoding UTF8
foreach ($line in $envEx) {
    if ($line -match '^DSH_INSTANCE_IMAGE=(.+)$') {
        $InstanceImage = $Matches[1].Trim()
        break
    }
}

$AllImages = @(
    "postgres:16-alpine",
    "verdaccio/verdaccio:6",
    "dsh-web-pypi:local",
    "dsh-web-model-gateway:local",
    "dsh-web-hub:local",
    "dsh-web-platform:local",
    "dsh-web-doc-service:local",
    "dsh-web-egress-proxy:local",
    "dsh-web-mock-isc:local",
    $InstanceImage
)

function Invoke-DockerBuildAmd64 {
    param(
        [string]$Tag,
        [string]$Context,
        [string]$Dockerfile = "",
        [hashtable]$ExtraContexts = @{}
    )
    Write-Host "    -> build $Tag ($Context)" -ForegroundColor DarkCyan
    $args = @(
        "buildx", "build",
        "--platform", "linux/amd64",
        "--provenance=false",
        "--sbom=false",
        "--load",
        "-t", $Tag
    )
    if ($Dockerfile) {
        $args += @("-f", $Dockerfile)
    }
    foreach ($k in $ExtraContexts.Keys) {
        $args += @("--build-context", "$k=$($ExtraContexts[$k])")
    }
    $args += $Context
    & docker @args
    if ($LASTEXITCODE -ne 0) { throw "docker buildx build failed for $Tag" }
}

Write-Host "==> [1/5] 准备与构建全部 $($AllImages.Count) 个 linux/amd64 单平台镜像" -ForegroundColor Cyan
if ($SkipBuild) {
    foreach ($img in $AllImages) {
        & docker image inspect $img *> $null
        if ($LASTEXITCODE -ne 0) {
            throw "镜像 $img 不存在，请去掉 -SkipBuild 重跑。"
        }
    }
    Write-Host "    已跳过构建（本地 $($AllImages.Count) 个镜像全部存在）"
} else {
    foreach ($baseImg in @("postgres:16-alpine", "verdaccio/verdaccio:6")) {
        Write-Host "    -> pull $baseImg (linux/amd64)" -ForegroundColor DarkCyan
        & docker pull --platform linux/amd64 $baseImg
        if ($LASTEXITCODE -ne 0) { throw "docker pull failed for $baseImg" }
    }

    Invoke-DockerBuildAmd64 -Tag "dsh-web-pypi:local"          -Context (Join-Path $Deploy 'pypi')
    Invoke-DockerBuildAmd64 -Tag "dsh-web-model-gateway:local" -Context (Join-Path $Deploy 'model-gateway')
    Invoke-DockerBuildAmd64 -Tag "dsh-web-hub:local"           -Context (Join-Path $Deploy 'hub')
    Invoke-DockerBuildAmd64 -Tag "dsh-web-platform:local"      -Context (Join-Path $Deploy 'platform')
    Invoke-DockerBuildAmd64 -Tag "dsh-web-doc-service:local"   -Context (Join-Path $Deploy 'doc-service') -ExtraContexts @{ deploy_root = $Deploy }
    Invoke-DockerBuildAmd64 -Tag "dsh-web-egress-proxy:local"  -Context (Join-Path $Deploy 'egress-proxy')
    Invoke-DockerBuildAmd64 -Tag "dsh-web-mock-isc:local"      -Context (Join-Path $Deploy 'mock-isc')
    Invoke-DockerBuildAmd64 -Tag $InstanceImage                -Context (Join-Path $Deploy 'instance') -ExtraContexts @{ deploy_root = $Deploy }
}

Write-Host "==> [2/5] 导出并校验镜像清单" -ForegroundColor Cyan
if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force }
New-Item -ItemType Directory -Path $Stage -Force | Out-Null

$RawTar = Join-Path $Dist "$Pkg-images-raw.tar"
if (Test-Path -LiteralPath $RawTar) { Remove-Item -LiteralPath $RawTar -Force }
& docker save -o $RawTar @AllImages
if ($LASTEXITCODE -ne 0) { throw "docker save 失败" }
$rawMB = [math]::Round((Get-Item -LiteralPath $RawTar).Length / 1MB, 1)
Write-Host "    原始镜像包体积: $rawMB MB"

Write-Host "==> [3/5] 压缩镜像为 dsh-web-images.tar.gz" -ForegroundColor Cyan
$GzPath = Join-Path $Stage "dsh-web-images.tar.gz"
$inStream = [System.IO.File]::OpenRead($RawTar)
$outStream = [System.IO.File]::Create($GzPath)
$gzStream = New-Object System.IO.Compression.GZipStream($outStream, [System.IO.Compression.CompressionLevel]::Fastest)
try {
    $inStream.CopyTo($gzStream)
} finally {
    $gzStream.Dispose()
    $outStream.Dispose()
    $inStream.Dispose()
}
Remove-Item -LiteralPath $RawTar -Force
$gzMB = [math]::Round((Get-Item -LiteralPath $GzPath).Length / 1MB, 1)
Write-Host "    压缩后体积: $gzMB MB"

Write-Host "==> [4/5] 组装离线净化版 deploy/ 配置、install.sh 与说明文档" -ForegroundColor Cyan
$StageDeploy = [IO.Directory]::CreateDirectory((Join-Path $Stage 'deploy')).FullName
$StageVerdaccio = [IO.Directory]::CreateDirectory((Join-Path $StageDeploy 'verdaccio')).FullName

foreach ($f in @('.env.example', 'dshctl.sh', 'docker-compose.yml', 'plugins-manifest.json', 'migration-tool.py')) {
    Copy-Item -LiteralPath (Join-Path $Deploy $f) -Destination (Join-Path $StageDeploy $f)
}
Copy-Item -LiteralPath (Join-Path $Deploy 'verdaccio\config.yaml') -Destination (Join-Path $StageVerdaccio 'config.yaml')
Copy-Item -LiteralPath (Join-Path $Deploy 'fonts') -Destination $StageDeploy -Recurse
Copy-Item -LiteralPath (Join-Path $Deploy 'stacks') -Destination $StageDeploy -Recurse
if (Test-Path -LiteralPath (Join-Path $Deploy 'tls')) {
    $StageTls = [IO.Directory]::CreateDirectory((Join-Path $StageDeploy 'tls')).FullName
    Get-ChildItem -LiteralPath (Join-Path $Deploy 'tls') -File | Where-Object {
        $_.Extension -notin @('.key', '.pem', '.crt', '.p12', '.pfx')
    } | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $StageTls $_.Name)
    }
}

# 使用 Python 净化打包期 deploy/stacks/*/compose.yml：
# - 去除所有 build: 字段并强制 pull_policy: never，杜绝内网断网触发重新构建或公网拉取；
# - 移除 dev-mock profile 的 mock-llm 服务与 05-worker 中已预导入的 instance-image 占位构建服务；
# - 内部/出站网络名支持环境变量覆盖，便于独立验收与多实例隔离；
# - 统一转为纯 LF 行尾。
$pyTransform = @'
import pathlib, sys, yaml

stage = pathlib.Path(sys.argv[1])
stacks = stage / 'deploy' / 'stacks'

for yml_path in sorted(stacks.glob('*/compose.yml')):
    data = yaml.safe_load(yml_path.read_text(encoding='utf-8'))
    services = data.get('services') or {}
    # 移除仅用于本地构建/测试的服务
    services.pop('mock-llm', None)
    services.pop('instance-image', None)
    for svc_name, svc in list(services.items()):
        if not isinstance(svc, dict):
            continue
        svc.pop('build', None)
        svc['pull_policy'] = 'never'
        if svc_name == 'market-sync':
            svc.pop('depends_on', None)
        env = svc.get('environment')
        if isinstance(env, dict):
            env.setdefault('TZ', 'Asia/Shanghai')
        elif env is None:
            svc['environment'] = {'TZ': 'Asia/Shanghai'}
    nets = data.get('networks') or {}
    if 'internal' in nets and isinstance(nets['internal'], dict):
        nets['internal']['name'] = '${DSH_INTERNAL_NETWORK:-dsh-web-internal}'
    if 'egress' in nets and isinstance(nets['egress'], dict):
        nets['egress']['name'] = '${DSH_EGRESS_NETWORK:-dsh-web-egress}'
    yml_path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding='utf-8',
        newline='\n',
    )

# 确保脚本与配置文件为纯 LF
for rel in ('deploy/dshctl.sh', 'deploy/migration-tool.py', 'deploy/.env.example', 'deploy/docker-compose.yml'):
    p = stage / rel
    if p.is_file():
        p.write_bytes(p.read_bytes().replace(b'\r\n', b'\n'))
print('Offline compose stacks sanitized OK')
'@
$pyBin = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $pyBin) { $pyBin = (Get-Command python3).Source }
& $pyBin -c $pyTransform $Stage
if ($LASTEXITCODE -ne 0) { throw "离线 compose 净化失败（确认本机 Python 已装 PyYAML）" }

# 如构建参数指定了内网 ISC 认证与准入预置，直接激活打包产物中的 deploy/.env.example（不污染仓库源模板）
if ($Idp -or $AccessMode -or $PlatformAdmins) {
    $stageEnvPath = Join-Path $StageDeploy '.env.example'
    $envLines = [System.Collections.Generic.List[string]]::new()
    $envLines.Add("")
    $envLines.Add("# ---- 离线交付包预置认证与准入配置（首次 install.sh 自动生效，可按需编辑 deploy/.env） ----")
    if ($Idp) {
        $envLines.Add("DSH_IDP=$Idp")
        if ($Idp.Trim().ToLower() -eq 'isc') {
            $envLines.Add("DSH_ISC_MODE=$IscMode")
            $envLines.Add("DSH_ISC_BASE=$IscBase")
            $envLines.Add("DSH_ISC_PUBLIC_BASE=$IscBase")
            $envLines.Add("DSH_PORTAL_BASE=$PortalBase")
            $envLines.Add("DSH_ISC_VERIFY_SERVICE=$VerifyService")
            $envLines.Add("DSH_ISC_JIT_PROVISION=1")
            $envLines.Add("DSH_ISC_LOGOUT_PARAM=service")
        }
    }
    if ($AccessMode) {
        $envLines.Add("DSH_DEFAULT_ACCESS_MODE=$AccessMode")
    }
    if ($PlatformAdmins) {
        $envLines.Add("DSH_PLATFORM_ADMINS=$PlatformAdmins")
    }
    $existingTxt = [IO.File]::ReadAllText($stageEnvPath, [Text.Encoding]::UTF8) -replace "`r`n", "`n"
    $mergedTxt = $existingTxt.TrimEnd("`n") + "`n" + ($envLines -join "`n") + "`n"
    [IO.File]::WriteAllText($stageEnvPath, $mergedTxt, (New-Object System.Text.UTF8Encoding $false))
    Write-Host "    已预置离线包认证模板: DSH_IDP=$Idp DSH_ISC_MODE=$IscMode DSH_DEFAULT_ACCESS_MODE=$AccessMode DSH_PLATFORM_ADMINS=$PlatformAdmins" -ForegroundColor DarkCyan
}

# 写入 images.txt、install.sh（纯 LF）、部署说明.md（替换版本号）与 SHA256SUMS.txt
[IO.File]::WriteAllText(
    (Join-Path $Stage 'images.txt'),
    (($AllImages -join "`n") + "`n"),
    (New-Object System.Text.UTF8Encoding $false)
)
foreach ($f in @('install.sh', '部署说明.md')) {
    $src = Join-Path $Deploy "offline\$f"
    $txt = [IO.File]::ReadAllText($src, [Text.Encoding]::UTF8)
    $txt = $txt -replace "dsh-web-offline-1\.0\.0-amd64", $Pkg
    $txt = $txt -replace "`r`n", "`n"
    [IO.File]::WriteAllText((Join-Path $Stage $f), $txt, (New-Object System.Text.UTF8Encoding $false))
}

$sums = @()
foreach ($rel in @('dsh-web-images.tar.gz', 'images.txt', 'install.sh', 'deploy/plugins-manifest.json')) {
    $h = (Get-FileHash -LiteralPath (Join-Path $Stage $rel) -Algorithm SHA256).Hash.ToLower()
    $sums += "$h  $rel"
}
[IO.File]::WriteAllText(
    (Join-Path $Stage 'SHA256SUMS.txt'),
    (($sums -join "`n") + "`n"),
    (New-Object System.Text.UTF8Encoding $false)
)

Write-Host "==> [5/5] 封装最终分发包 $Pkg.tar（PAX UTF-8 + 标准 Unix 权限）" -ForegroundColor Cyan
$Bundle = Join-Path $Dist "$Pkg.tar"
if (Test-Path -LiteralPath $Bundle) { Remove-Item -LiteralPath $Bundle -Force }
# 外层使用 Python tarfile (PAX_FORMAT) 不二次压缩：确保中文文件名在 Linux 恒为 UTF-8，且 .sh 自带 0755 权限
$pyPack = @'
import pathlib, sys, tarfile

stage = pathlib.Path(sys.argv[1])
bundle = pathlib.Path(sys.argv[2])

def _filter(ti: tarfile.TarInfo) -> tarfile.TarInfo:
    ti.uid = 0
    ti.gid = 0
    ti.uname = 'root'
    ti.gname = 'root'
    if ti.isdir():
        ti.mode = 0o755
    elif ti.name.endswith('.sh'):
        ti.mode = 0o755
    else:
        ti.mode = 0o644
    return ti

with tarfile.open(bundle, 'w', format=tarfile.PAX_FORMAT) as tf:
    tf.add(stage, arcname=stage.name, filter=_filter)
'@
& $pyBin -c $pyPack $Stage $Bundle
if ($LASTEXITCODE -ne 0) { throw "tar 打包失败" }

# 清理中间 stage 目录，只留最终 .tar
Remove-Item -LiteralPath $Stage -Recurse -Force

$finalMB = [math]::Round((Get-Item -LiteralPath $Bundle).Length / 1MB, 1)
Write-Host ""
Write-Host "完成: $Bundle ($finalMB MB)" -ForegroundColor Green
Write-Host "内网部署: tar -xf $Pkg.tar && cd $Pkg && bash install.sh"
