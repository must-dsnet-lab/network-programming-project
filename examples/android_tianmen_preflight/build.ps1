param(
    [string] $BuildRoot = 'D:/Code/.codex-local/rover-android-preflight',
    [string] $AndroidSdk = 'D:/Code/Android_Development/sdk',
    [string] $JavaHome = 'D:/Code/Android_Development/Android Studio/jbr',
    [string] $Python = 'D:/Code/Python/python3.12/python.exe',
    [string] $Gradle,
    [switch] $Guest,
    [switch] $Emulator,
    [switch] $TouchCheck,
    [switch] $UnsignedRelease,
    [switch] $ConfigureOnly
)

$ErrorActionPreference = 'Stop'
if ($TouchCheck -and (!$Guest -or !$Emulator -or $ConfigureOnly)) {
    throw 'TouchCheck requires a dedicated -Guest -Emulator build.'
}
$BuildRoot = [IO.Path]::GetFullPath($BuildRoot)
$sourceRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path.TrimEnd('\')
if ($BuildRoot.TrimEnd('\') -eq $sourceRoot -or $BuildRoot.StartsWith($sourceRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Use a separate output directory outside the source tree.'
}
if ($UnsignedRelease -and (!$Guest -or $Emulator -or $ConfigureOnly -or $TouchCheck)) {
    throw 'UnsignedRelease only supports the ARM64 -Guest player.'
}
if (!$Gradle) {
    $Gradle = Join-Path $BuildRoot 'gradle-9.5.0/bin/gradle.bat'
}
$keytool = Join-Path $JavaHome 'bin/keytool.exe'
$platform = Join-Path $AndroidSdk 'platforms/android-37.0/android.jar'
foreach ($required in @($Gradle, $keytool, $platform, $Python)) {
    if (!(Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Build prerequisite not found at $required"
    }
}

$cache = Join-Path $BuildRoot 'gradle-cache'
$suffix = if ($Guest) { '-guest' } else { '' }
if ($Emulator) { $suffix += '-emulator' }
$projectCache = Join-Path $BuildRoot "project-cache$suffix"
$appBuild = Join-Path $BuildRoot "app-build$suffix"
$androidHome = Join-Path $BuildRoot 'android-home'
$scratch = Join-Path $BuildRoot 'tmp'
$gradleProject = Join-Path $BuildRoot "gradle-project$suffix"
$gradleApp = Join-Path $gradleProject 'app'
New-Item -ItemType Directory -Force -Path $cache,$projectCache,$appBuild,$androidHome,$scratch,$gradleApp | Out-Null
$keystore = Join-Path $androidHome 'debug.keystore'

# Chaquopy also writes under the Gradle project directory, outside Gradle's buildDirectory.
foreach ($name in @('settings.gradle', 'build.gradle', 'gradle.properties')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $gradleProject -Force
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'app/build.gradle') -Destination $gradleApp -Force
$appSources = Join-Path $PSScriptRoot 'app/src/main'
$sharedPython = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../src')).ProviderPath

$env:JAVA_HOME = $JavaHome
$env:ANDROID_HOME = $AndroidSdk
$env:ANDROID_SDK_ROOT = $AndroidSdk
$env:ANDROID_USER_HOME = $androidHome
$env:GRADLE_USER_HOME = $cache
$env:TMP = $scratch
$env:TEMP = $scratch
$env:JAVA_TOOL_OPTIONS = ('-Djava.io.tmpdir="{0}"' -f $scratch)

if (!(Test-Path -LiteralPath $keystore -PathType Leaf)) {
    & $keytool -genkeypair -keystore $keystore -alias androiddebugkey -keyalg RSA -keysize 2048 `
        -validity 10000 -storepass android -keypass android -dname 'CN=Rover Tianmen Debug'
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the local Android debug signing key.' }
}

$task = if ($ConfigureOnly) { ':app:tasks' } else { ':app:assembleDebug' }
if ($UnsignedRelease) { $task = ':app:assembleRelease' }
if ($TouchCheck) { $task = @(':app:assembleDebug', ':app:assembleDebugAndroidTest') }
& $Gradle --no-daemon --console=plain --project-dir $gradleProject --project-cache-dir $projectCache `
    "-ProverRootBuildDir=$(Join-Path $BuildRoot "root-build$suffix")" "-ProverAppBuildDir=$appBuild" `
    "-ProverAppSources=$appSources" "-ProverSharedPython=$sharedPython" `
    "-ProverDebugKeystore=$keystore" "-ProverPython=$Python" "-ProverGuest=$($Guest.IsPresent)" `
    "-ProverEmulator=$($Emulator.IsPresent)" $task
if ($LASTEXITCODE -ne 0) { throw "Android Gradle task $task exited with code $LASTEXITCODE." }

if (!$ConfigureOnly) {
    $source = Join-Path $appBuild 'outputs/apk/debug/app-debug.apk'
    $apkName = if ($Guest) { 'RoverTianmenDelivery-Android.apk' } else { 'RoverTianmenPreflight.apk' }
    if ($Emulator) { $apkName = $apkName.Replace('.apk', '-emulator-x86_64.apk') }
    if ($UnsignedRelease) {
        $source = Join-Path $appBuild 'outputs/apk/release/app-release-unsigned.apk'
        $apkName = 'RoverTianmenDelivery-Android-unsigned.apk'
    }
    $output = Join-Path $BuildRoot $apkName
    Copy-Item -LiteralPath $source -Destination $output -Force
    if ($TouchCheck) {
        $testApk = Join-Path $appBuild 'outputs/apk/androidTest/debug/app-debug-androidTest.apk'
        Copy-Item -LiteralPath $testApk -Destination (Join-Path $BuildRoot 'RoverDualTouchCheck-emulator.apk') -Force
    }
    Get-Item -LiteralPath $output | Select-Object FullName,Length
    Get-FileHash -LiteralPath $output -Algorithm SHA256
}
