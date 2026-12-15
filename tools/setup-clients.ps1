# Install only missing Windows clients under this project, without modifying PATH.
$ErrorActionPreference = 'Stop'
$dir = Join-Path (Split-Path $PSScriptRoot) '.cache/clients'
New-Item -Path $dir -ItemType Directory -Force | Out-Null
$agy = Join-Path $dir 'agy.exe'
if (!(Test-Path $agy) -and !(Get-Command agy.exe -ErrorAction SilentlyContinue)) {
    $release = Invoke-RestMethod 'https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/windows_amd64.json'
    $payload = "$agy.download"
    Invoke-WebRequest -UseBasicParsing -Uri $release.url -OutFile $payload
    if ((Get-FileHash $payload -Algorithm SHA512).Hash -ne $release.sha512) {throw 'agy checksum mismatch'}
    Move-Item -LiteralPath $payload -Destination $agy
}
if (!(Get-Command dsh.cmd -ErrorAction SilentlyContinue)) {
    npm.cmd install --prefix $dir --no-audit --no-fund --ignore-scripts --fetch-retries=1 node-win-x64@24.22.3 '@deepseek-ai/dsh@0.3.0-rc.2'
    if ($LASTEXITCODE) {throw 'DSH installation failed'}
}
