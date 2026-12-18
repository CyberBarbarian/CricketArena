# Install only missing Windows clients under this project, without modifying PATH.
$ErrorActionPreference = 'Stop'
$dir = Join-Path (Split-Path $PSScriptRoot) '.cache/clients'
$claudeDir = Join-Path (Split-Path $PSScriptRoot) '.cache/edh-claude-2.1.345'
if (!(Test-Path -LiteralPath (Join-Path $claudeDir 'node_modules/@anthropic-ai/claude-code/bin/claude.exe') -PathType Leaf)) {
    npm.cmd install --prefix $claudeDir --save-exact --no-audit --no-fund --fetch-retries=1 '@anthropic-ai/claude-code@2.1.345'
    if ($LASTEXITCODE) {throw 'Local Claude Code installation failed'}
}
New-Item -Path $dir -ItemType Directory -Force | Out-Null
$agy = Join-Path $dir 'agy.exe'
if (!(Test-Path $agy) -and !(Get-Command agy.exe -ErrorAction SilentlyContinue)) {
    $release = Invoke-RestMethod 'https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/windows_amd64.json'
    $payload = "$agy.download"
    Invoke-WebRequest -UseBasicParsing -Uri $release.url -OutFile $payload
    if ((Get-FileHash $payload -Algorithm SHA512).Hash -ne $release.sha512) {throw 'agy checksum mismatch'}
    Move-Item -LiteralPath $payload -Destination $agy
}
$packages = @()
if (!(Test-Path -LiteralPath (Join-Path $dir 'node_modules/node-win-x64/bin/node.exe') -PathType Leaf)) {
    $packages += 'node-win-x64@24.22.3'
}
if (!(Test-Path -LiteralPath (Join-Path $dir 'node_modules/@deepseek-ai/dsh/lib/bin.js') -PathType Leaf) -and
    !(Get-Command dsh.cmd -ErrorAction SilentlyContinue)) {
    $packages += '@deepseek-ai/dsh@0.3.0-rc.2'
}
if (!(Test-Path -LiteralPath (Join-Path $dir 'node_modules/@google/gemini-cli/bundle/gemini.js') -PathType Leaf)) {
    $packages += '@google/gemini-cli@0.74.0'
}
if ($packages.Count) {
    npm.cmd install --prefix $dir --save-exact --no-audit --no-fund --ignore-scripts --fetch-retries=1 @packages
    if ($LASTEXITCODE) {throw 'Local client installation failed'}
}
