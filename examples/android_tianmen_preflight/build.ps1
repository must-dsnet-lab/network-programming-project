param(
    [string] $BuildRoot = 'D:/Code/.codex-local/rover-android-preflight',
    [string] $AndroidSdk = 'D:/Code/Android_Development/sdk',
    [string] $JavaHome = 'D:/Code/Android_Development/Android Studio/jbr',
    [string] $Python = 'D:/Code/Python/python3.12/python.exe',
    [string] $Gradle,
    [switch] $Guest,
    [switch] $ConfigureOnly
)

$ErrorActionPreference = 'Stop'
$BuildRoot = [IO.Path]::GetFullPath($BuildRoot)
if ([IO.Path]::GetPathRoot($BuildRoot) -ne 'D:\') {
    throw 'Choose a D: build directory for the APK, cache and temporary files.'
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
& $Gradle --no-daemon --console=plain --project-dir $gradleProject --project-cache-dir $projectCache `
    "-ProverRootBuildDir=$(Join-Path $BuildRoot "root-build$suffix")" "-ProverAppBuildDir=$appBuild" `
    "-ProverAppSources=$appSources" "-ProverSharedPython=$sharedPython" `
    "-ProverDebugKeystore=$keystore" "-ProverPython=$Python" "-ProverGuest=$($Guest.IsPresent)" $task
if ($LASTEXITCODE -ne 0) { throw "Android Gradle task $task exited with code $LASTEXITCODE." }

if (!$ConfigureOnly) {
    $source = Join-Path $appBuild 'outputs/apk/debug/app-debug.apk'
    $apkName = if ($Guest) { 'RoverTianmenDelivery-Android.apk' } else { 'RoverTianmenPreflight.apk' }
    $output = Join-Path $BuildRoot $apkName
    Copy-Item -LiteralPath $source -Destination $output -Force
    Get-Item -LiteralPath $output | Select-Object FullName,Length
    Get-FileHash -LiteralPath $output -Algorithm SHA256
}
