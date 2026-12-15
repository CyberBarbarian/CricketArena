# The surface and test use Microsoft.Web.WebView2 1.0.2903.40 from NuGet.
param([switch]$WebViewTest,[switch]$Surface)
$ErrorActionPreference = 'Stop'
$vc = 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat'
New-Item -ItemType Directory -Force .cache/solo | Out-Null
$options = ''
$name = 'solo_capture'
$src = 'solo_capture'
$libs = 'windowsapp.lib d3d11.lib user32.lib gdi32.lib'
if ($WebViewTest -or $Surface) {
    $name = 'webtest'
    $options = '/DTEST_WEBVIEW /I.cache\solo\webview2\build\native\include'
    $libs += ' ole32.lib shell32.lib shlwapi.lib version.lib .cache\solo\webview2\build\native\x64\WebView2LoaderStatic.lib'
    if ($Surface) {
        $options = '/I.cache\solo\webview2\build\native\include'
        $name = 'surface'
        $src = 'solo_surface'
    }
}
$line = 'call "' + $vc + '" >nul && cl /nologo /EHsc /std:c++17 /O1 /utf-8 ' + $options +
    ' tools\' + $src + '.cpp /Fo.cache\solo\' + $name + '.obj /Fe.cache\solo\' + $name + '.exe /link ' + $libs
& cmd.exe /d /c $line
if ($LASTEXITCODE) { throw "Capture build failed ($LASTEXITCODE)" }
