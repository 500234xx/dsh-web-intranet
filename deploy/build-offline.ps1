<#
    渝电小信（dsh-web-intranet）内网离线部署镜像包 —— 构建脚本（在有外网的 Windows 构建机上跑）

    支持按 5 节点生产集群的不同用途分包构建（split / control / doc / worker / core），
    同时保留单包全量合包模式（all），关闭 provenance/sbom 以兼容内网旧版 Docker。

    用法：
      pwsh -File deploy\build-offline.ps1 -Role split         # 生产推荐：一次构建镜像，同时产出 control / doc / worker 三套分角色包
      pwsh -File deploy\build-offline.ps1 -Role control       # 仅打节点 1 主控与网关包（10 镜像，不含本地 doc-service）
      pwsh -File deploy\build-offline.ps1 -Role doc           # 仅打节点 2 公共文档引擎包（1 镜像：dsh-web-doc-service）
      pwsh -File deploy\build-offline.ps1 -Role worker        # 仅打节点 3~5 员工隔离容器计算包（1 镜像：dsh-web-instance）
      pwsh -File deploy\build-offline.ps1 -Role core          # 仅打节点 1 控制面轻量热更包（4 镜像：hub + platform + univer-collab + egress-proxy）
      pwsh -File deploy\build-offline.ps1                     # 默认 -Role all：打 11 镜像全量包
      pwsh -File deploy\build-offline.ps1 -Role split -SkipBuild
      pwsh -File deploy\build-offline.ps1 -Role split -ExtraBundlesDir .\dist-bundles -Idp isc -IscMode cas_direct -AccessMode all -PlatformAdmins <管理员域账号>
#>
[CmdletBinding()]
param(
    [ValidateSet("all", "split", "control", "doc", "worker", "core")]
    [string]$Role = "all",
    [string]$Version = "",
    [string]$OutDir = "",
    [string]$ExtraBundlesDir = "",
    [string]$InstanceImage = "",
    [switch]$SkipBuild,
    [string]$Idp = "isc",
    [string]$IscMode = "cas_direct",
    [string]$IscBase = "http://cas.cq.sgcc.com.cn",
    [string]$PortalBase = "http://portalnew.cq.sgcc.com.cn",
    [string]$VerifyService = "http://tbbb.cq.sgcc.com.cn:80/report_main",
    [string]$AccessMode = "all",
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

# 读取默认实例镜像名（与 deploy/.env.example 保持单一事实源，支持 -InstanceImage 覆盖）
if ([string]::IsNullOrWhiteSpace($InstanceImage)) {
    $InstanceImage = "dsh-web-instance:0.3.0-rc.4"
    $envEx = Get-Content -LiteralPath (Join-Path $Deploy '.env.example') -Encoding UTF8
    foreach ($line in $envEx) {
        if ($line -match '^DSH_INSTANCE_IMAGE=(.+)$') {
            $InstanceImage = $Matches[1].Trim()
            break
        }
    }
}

$AllImages = @(
    "postgres:16-alpine",
    "verdaccio/verdaccio:6",
    "dsh-web-pypi:local",
    "dsh-web-model-gateway:local",
    "dsh-web-hub:local",
    "dsh-web-platform:local",
    "dsh-web-univer-collab:local",
    "dsh-web-doc-service:local",
    "dsh-web-egress-proxy:local",
    "dsh-web-mock-isc:local",
    $InstanceImage
)
$ControlImages = @(
    "postgres:16-alpine",
    "verdaccio/verdaccio:6",
    "dsh-web-pypi:local",
    "dsh-web-model-gateway:local",
    "dsh-web-hub:local",
    "dsh-web-platform:local",
    "dsh-web-univer-collab:local",
    "dsh-web-egress-proxy:local",
    "dsh-web-mock-isc:local",
    $InstanceImage
)
$DocImages = @("dsh-web-doc-service:local")
$WorkerImages = @($InstanceImage)
$CoreImages = @(
    "dsh-web-hub:local",
    "dsh-web-platform:local",
    "dsh-web-univer-collab:local",
    "dsh-web-egress-proxy:local"
)

[string[]]$RequiredImages = @(switch ($Role) {
    "all"     { $AllImages }
    "split"   { $AllImages }
    "control" { $ControlImages }
    "doc"     { $DocImages }
    "worker"  { $WorkerImages }
    "core"    { $CoreImages }
})
[string[]]$TargetRoles = @(if ($Role -eq "split") { "control", "doc", "worker" } else { $Role })

$pyBin = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $pyBin) { $pyBin = (Get-Command python3).Source }

if (-not $SkipBuild -and ($RequiredImages -contains $InstanceImage)) {
    Write-Host "==> [0/5] 编译前端青衡组件库与内置工作台插件" -ForegroundColor Cyan
    & node (Join-Path $Deploy 'instance\ui-kit\build.mjs')
    if ($LASTEXITCODE -ne 0) { throw "ui-kit 编译失败" }
    & node (Join-Path $Deploy 'instance\plugins\build.mjs')
    if ($LASTEXITCODE -ne 0) { throw "工作台插件编译失败" }
}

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
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        & docker @args
        if ($LASTEXITCODE -eq 0) { return }
        if ($attempt -lt 3) {
            Write-Warning "$Tag 构建遇到瞬时网络错误（第 $attempt/3 次），4 秒后自动重试..."
            Start-Sleep -Seconds 4
        }
    }
    throw "docker buildx build failed for $Tag"
}

Write-Host "==> [1/5] 准备与构建目标角色 ($Role) 所需的 $($RequiredImages.Count) 个 linux/amd64 单平台镜像" -ForegroundColor Cyan
if ($SkipBuild) {
    foreach ($img in $RequiredImages) {
        & docker image inspect $img *> $null
        if ($LASTEXITCODE -ne 0) {
            throw "镜像 $img 不存在，请去掉 -SkipBuild 重跑。"
        }
    }
    Write-Host "    已跳过构建（本地 $($RequiredImages.Count) 个目标镜像全部存在）"
} else {
    foreach ($baseImg in @("postgres:16-alpine", "verdaccio/verdaccio:6")) {
        if ($RequiredImages -contains $baseImg) {
            Write-Host "    -> pull $baseImg (linux/amd64)" -ForegroundColor DarkCyan
            $pulled = $false
            for ($attempt = 1; $attempt -le 3; $attempt++) {
                & docker pull --platform linux/amd64 $baseImg
                if ($LASTEXITCODE -eq 0) { $pulled = $true; break }
                if ($attempt -lt 3) { Start-Sleep -Seconds 4 }
            }
            if (-not $pulled) { throw "docker pull failed for $baseImg" }
        }
    }

    if ($RequiredImages -contains "dsh-web-pypi:local")          { Invoke-DockerBuildAmd64 -Tag "dsh-web-pypi:local"          -Context (Join-Path $Deploy 'pypi') }
    if ($RequiredImages -contains "dsh-web-model-gateway:local") { Invoke-DockerBuildAmd64 -Tag "dsh-web-model-gateway:local" -Context (Join-Path $Deploy 'model-gateway') }
    if ($RequiredImages -contains "dsh-web-hub:local")           { Invoke-DockerBuildAmd64 -Tag "dsh-web-hub:local"           -Context (Join-Path $Deploy 'hub') }
    if ($RequiredImages -contains "dsh-web-platform:local")      { Invoke-DockerBuildAmd64 -Tag "dsh-web-platform:local"      -Context (Join-Path $Deploy 'platform') }
    if ($RequiredImages -contains "dsh-web-univer-collab:local") { Invoke-DockerBuildAmd64 -Tag "dsh-web-univer-collab:local" -Context (Join-Path $Deploy 'univer-collab') }
    if ($RequiredImages -contains "dsh-web-doc-service:local")   { Invoke-DockerBuildAmd64 -Tag "dsh-web-doc-service:local"   -Context (Join-Path $Deploy 'doc-service') -ExtraContexts @{ deploy_root = $Deploy } }
    if ($RequiredImages -contains "dsh-web-egress-proxy:local")  { Invoke-DockerBuildAmd64 -Tag "dsh-web-egress-proxy:local"  -Context (Join-Path $Deploy 'egress-proxy') }
    if ($RequiredImages -contains "dsh-web-mock-isc:local")      { Invoke-DockerBuildAmd64 -Tag "dsh-web-mock-isc:local"      -Context (Join-Path $Deploy 'mock-isc') -ExtraContexts @{ deploy_root = $Deploy } }
    if ($RequiredImages -contains $InstanceImage)                { Invoke-DockerBuildAmd64 -Tag $InstanceImage                -Context (Join-Path $Deploy 'instance')    -ExtraContexts @{ deploy_root = $Deploy } }
}

$pyTransform = @'
import pathlib, sys, yaml

stage = pathlib.Path(sys.argv[1])
cur_role = sys.argv[2]
stacks = stage / 'deploy' / 'stacks'

for yml_path in sorted(stacks.glob('*/compose.yml')):
    data = yaml.safe_load(yml_path.read_text(encoding='utf-8'))
    services = data.get('services') or {}
    services.pop('mock-llm', None)
    services.pop('instance-image', None)
    for svc_name, svc in list(services.items()):
        if not isinstance(svc, dict):
            continue
        svc.pop('build', None)
        svc['pull_policy'] = 'never'
        if svc_name == 'market-sync':
            svc.pop('depends_on', None)
        if svc_name == 'doc-service' and cur_role in ('control', 'core'):
            svc['profiles'] = ['local-doc']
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

for rel in ('deploy/dshctl.sh', 'deploy/migration-tool.py', 'deploy/snapshot-tool.py', 'deploy/preload-tool.py', 'deploy/.env.example', 'deploy/docker-compose.yml'):
    p = stage / rel
    if p.is_file():
        p.write_bytes(p.read_bytes().replace(b'\r\n', b'\n'))
print(f'Offline compose stacks sanitized OK (role={cur_role})')
'@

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

$Utf8NoBom = New-Object System.Text.UTF8Encoding $false
$BuiltBundles = @()

foreach ($curRole in $TargetRoles) {
    $Pkg = if ($curRole -eq "all") { "dsh-web-offline-$Version-amd64" } else { "dsh-web-offline-$curRole-$Version-amd64" }
    [string[]]$RoleImages = @(switch ($curRole) {
        "all"     { $AllImages }
        "control" { $ControlImages }
        "doc"     { $DocImages }
        "worker"  { $WorkerImages }
        "core"    { $CoreImages }
    })
    $Stage = Join-Path $Dist $Pkg

    Write-Host ""
    Write-Host "==> [2/5] ($curRole) 导出并校验 $($RoleImages.Count) 个镜像清单 -> $Pkg" -ForegroundColor Cyan
    if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force }
    New-Item -ItemType Directory -Path $Stage -Force | Out-Null

    $RawTar = Join-Path $Dist "$Pkg-images-raw.tar"
    if (Test-Path -LiteralPath $RawTar) { Remove-Item -LiteralPath $RawTar -Force }
    & docker save -o $RawTar @RoleImages
    if ($LASTEXITCODE -ne 0) { throw "docker save 失败 ($curRole)" }
    $rawMB = [math]::Round((Get-Item -LiteralPath $RawTar).Length / 1MB, 1)
    Write-Host "    原始镜像包体积: $rawMB MB"

    Write-Host "==> [3/5] ($curRole) 压缩镜像为 dsh-web-images.tar.gz" -ForegroundColor Cyan
    $GzPath = Join-Path $Stage "dsh-web-images.tar.gz"
    $inStream = [System.IO.File]::OpenRead($RawTar)
    $outStream = [System.IO.File]::Create($GzPath)
    $gzStream = New-Object System.IO.Compression.GZipStream($outStream, [System.IO.Compression.CompressionLevel]::Optimal)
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

    Write-Host "==> [4/5] ($curRole) 组装角色专属配置、安装脚本与 SHA256SUMS.txt" -ForegroundColor Cyan
    [IO.File]::WriteAllText((Join-Path $Stage 'ROLE.txt'), "$curRole`n", $Utf8NoBom)
    [IO.File]::WriteAllText((Join-Path $Stage 'images.txt'), (($RoleImages -join "`n") + "`n"), $Utf8NoBom)

    $readmeSrc = Join-Path $Deploy 'offline\部署说明.md'
    $readmeTxt = ([IO.File]::ReadAllText($readmeSrc, [Text.Encoding]::UTF8) -replace "-1\.0\.0-amd64", "-$Version-amd64") -replace "`r`n", "`n"
    [IO.File]::WriteAllText((Join-Path $Stage '部署说明.md'), $readmeTxt, $Utf8NoBom)

    if ($curRole -in @("all", "control", "core")) {
        $StageDeploy = [IO.Directory]::CreateDirectory((Join-Path $Stage 'deploy')).FullName
        $StageVerdaccio = [IO.Directory]::CreateDirectory((Join-Path $StageDeploy 'verdaccio')).FullName
        $StageBundles = [IO.Directory]::CreateDirectory((Join-Path $Stage 'bundles')).FullName
        $StagePreload = [IO.Directory]::CreateDirectory((Join-Path $Stage 'preload')).FullName
        if (Test-Path -LiteralPath (Join-Path $Deploy 'offline\preload\README.md')) {
            Copy-Item -LiteralPath (Join-Path $Deploy 'offline\preload\README.md') -Destination (Join-Path $StagePreload 'README.md')
        }

        foreach ($f in @('.env.example', 'dshctl.sh', 'docker-compose.yml', 'plugins-manifest.json', 'migration-tool.py', 'snapshot-tool.py', 'preload-tool.py')) {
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

        & $pyBin -c $pyTransform $Stage $curRole
        if ($LASTEXITCODE -ne 0) { throw "离线 compose 净化失败（确认本机 Python 已装 PyYAML）" }

        $stageEnvPath = Join-Path $StageDeploy '.env.example'
        $curEnvTxt = [IO.File]::ReadAllText($stageEnvPath, [Text.Encoding]::UTF8) -replace "`r`n", "`n"
        if ($curEnvTxt -match '(?m)^DSH_INSTANCE_IMAGE=') {
            $curEnvTxt = [regex]::Replace($curEnvTxt, '(?m)^DSH_INSTANCE_IMAGE=.*$', "DSH_INSTANCE_IMAGE=$InstanceImage")
            [IO.File]::WriteAllText($stageEnvPath, $curEnvTxt, $Utf8NoBom)
        }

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
            if ($AccessMode) { $envLines.Add("DSH_DEFAULT_ACCESS_MODE=$AccessMode") }
            if ($PlatformAdmins) { $envLines.Add("DSH_PLATFORM_ADMINS=$PlatformAdmins") }
            $existingTxt = [IO.File]::ReadAllText($stageEnvPath, [Text.Encoding]::UTF8) -replace "`r`n", "`n"
            $mergedTxt = $existingTxt.TrimEnd("`n") + "`n" + ($envLines -join "`n") + "`n"
            [IO.File]::WriteAllText($stageEnvPath, $mergedTxt, $Utf8NoBom)
        }

        if ($ExtraBundlesDir -and (Test-Path -LiteralPath $ExtraBundlesDir)) {
            Get-ChildItem -LiteralPath $ExtraBundlesDir -Filter '*.tgz' -File | ForEach-Object {
                Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $StageBundles $_.Name)
                Write-Host "    已随包附带扩展一体包: $($_.Name)" -ForegroundColor DarkCyan
            }
        }

        $instTxt = ([IO.File]::ReadAllText((Join-Path $Deploy 'offline\install.sh'), [Text.Encoding]::UTF8) -replace "-1\.0\.0-amd64", "-$Version-amd64") -replace "`r`n", "`n"
        [IO.File]::WriteAllText((Join-Path $Stage 'install.sh'), $instTxt, $Utf8NoBom)
        $baseRels = @('dsh-web-images.tar.gz', 'images.txt', 'install.sh', 'deploy/plugins-manifest.json')
    } elseif ($curRole -eq "doc") {
        $docComp = [IO.File]::ReadAllText((Join-Path $Deploy 'offline\doc-compose.yml'), [Text.Encoding]::UTF8) -replace "`r`n", "`n"
        $docEnv = [IO.File]::ReadAllText((Join-Path $Deploy 'offline\doc.env.example'), [Text.Encoding]::UTF8) -replace "`r`n", "`n"
        $instTxt = ([IO.File]::ReadAllText((Join-Path $Deploy 'offline\install-doc.sh'), [Text.Encoding]::UTF8) -replace "-1\.0\.0-amd64", "-$Version-amd64") -replace "`r`n", "`n"
        [IO.File]::WriteAllText((Join-Path $Stage 'docker-compose.yml'), $docComp, $Utf8NoBom)
        [IO.File]::WriteAllText((Join-Path $Stage '.env.example'), $docEnv, $Utf8NoBom)
        [IO.File]::WriteAllText((Join-Path $Stage 'install.sh'), $instTxt, $Utf8NoBom)
        $baseRels = @('dsh-web-images.tar.gz', 'images.txt', 'install.sh', 'docker-compose.yml', '.env.example')
    } else {
        $instTxt = ([IO.File]::ReadAllText((Join-Path $Deploy 'offline\install-worker.sh'), [Text.Encoding]::UTF8) -replace "-1\.0\.0-amd64", "-$Version-amd64") -replace "`r`n", "`n"
        [IO.File]::WriteAllText((Join-Path $Stage 'install.sh'), $instTxt, $Utf8NoBom)
        $baseRels = @('dsh-web-images.tar.gz', 'images.txt', 'install.sh')
    }

    $sums = @()
    foreach ($rel in $baseRels) {
        $h = (Get-FileHash -LiteralPath (Join-Path $Stage ($rel -replace '/', '\')) -Algorithm SHA256).Hash.ToLower()
        $sums += "$h  $rel"
    }
    if (Test-Path -LiteralPath (Join-Path $Stage 'bundles')) {
        Get-ChildItem -LiteralPath (Join-Path $Stage 'bundles') -Filter '*.tgz' -File | Sort-Object Name | ForEach-Object {
            $bh = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLower()
            $sums += "$bh  bundles/$($_.Name)"
        }
    }
    [IO.File]::WriteAllText((Join-Path $Stage 'SHA256SUMS.txt'), (($sums -join "`n") + "`n"), $Utf8NoBom)

    Write-Host "==> [5/5] ($curRole) 封装最终分发包 $Pkg.tar（PAX UTF-8 + 标准 Unix 权限）" -ForegroundColor Cyan
    $Bundle = Join-Path $Dist "$Pkg.tar"
    if (Test-Path -LiteralPath $Bundle) { Remove-Item -LiteralPath $Bundle -Force }
    & $pyBin -c $pyPack $Stage $Bundle
    if ($LASTEXITCODE -ne 0) { throw "tar 打包失败 ($curRole)" }
    Remove-Item -LiteralPath $Stage -Recurse -Force

    $finalMB = [math]::Round((Get-Item -LiteralPath $Bundle).Length / 1MB, 1)
    $BuiltBundles += [PSCustomObject]@{ Role = $curRole; Path = $Bundle; SizeMB = $finalMB; Pkg = $Pkg }
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor Green
Write-Host " 离线部署包构建完成 (模式: $Role, 版本: $Version)" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
foreach ($b in $BuiltBundles) {
    Write-Host " [$($b.Role)] $($b.Path) ($($b.SizeMB) MB)" -ForegroundColor Green
}
