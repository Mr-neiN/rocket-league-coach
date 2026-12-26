# Builds FlipCoach.dll. Uses a temporary drive letter because this folder's path is too
# long for the compiler, and removes it again afterwards.
$ErrorActionPreference = 'Stop'
$vcvars = Get-ChildItem "${env:ProgramFiles(x86)}\Microsoft Visual Studio\*\*\VC\Auxiliary\Build\vcvars64.bat",
                        "$env:ProgramFiles\Microsoft Visual Studio\*\*\VC\Auxiliary\Build\vcvars64.bat" -ErrorAction SilentlyContinue |
          Select-Object -First 1
if (-not $vcvars) { throw 'Microsoft C++ build tools not found' }
# Prefer the SDK that came with the installed BakkesMod: it matches the running version.
$sdk = "$env:APPDATA\bakkesmod\bakkesmod\bakkesmodsdk"
if (-not (Test-Path "$sdk\lib\pluginsdk.lib")) { $sdk = 'BakkesModSDK' }
"SDK: $sdk"
$used = [IO.DriveInfo]::GetDrives() | ForEach-Object { $_.Name[0] }
$letter = 'R','S','T','U','V','W' | Where-Object { $_ -notin $used } | Select-Object -First 1
& subst.exe "${letter}:" $PSScriptRoot
try {
    $bat = Join-Path $env:TEMP 'flipcoach_build.bat'
    @"
@echo off
call "$($vcvars.FullName)" >nul || exit /b 1
cd /d ${letter}:\
if not exist build mkdir build
cl /nologo /D_CRT_SECURE_NO_WARNINGS /std:c++20 /EHsc /O2 /MD /W3 /Fobuild\ test_detector.cpp /Febuild\test_detector.exe || exit /b 1
build\test_detector.exe || exit /b 1
cl /nologo /D_CRT_SECURE_NO_WARNINGS /std:c++20 /EHsc /O2 /MD /W3 /LD /I "$sdk\include" /Fobuild\ FlipCoach.cpp /Febuild\FlipCoach.dll /link /LIBPATH:"$sdk\lib" pluginsdk.lib ws2_32.lib || exit /b 1
"@ | Set-Content -Encoding ascii $bat
    & cmd.exe /c $bat
    if ($LASTEXITCODE) { throw "Build failed ($LASTEXITCODE)" }
} finally { & subst.exe "${letter}:" /D }
Get-Item (Join-Path $PSScriptRoot 'build\FlipCoach.dll') | Select-Object Name, Length, LastWriteTime
