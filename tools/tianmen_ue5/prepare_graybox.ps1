[CmdletBinding()]
param(
    [string]$EngineRoot = 'F:\Epic Games\UE_5.8',
    [string]$OutputRoot = 'F:\RoverUE5\TianmenGraybox',
    [string]$Python = 'python',
    [ValidateRange(1, 8)]
    [int]$CompileJobs = 2,
    [string]$RenderingConfig,
    [string]$DashboardInput,
    [switch]$RequireTwinTruck,
    [switch]$PrepareOnly,
    [ValidateSet('5.8', '5.9')]
    [string]$TargetVersion
)

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$outputPath = [IO.Path]::GetFullPath($OutputRoot).TrimEnd('\', '/')
if ($outputPath.StartsWith($repoRoot + '\', [StringComparison]::OrdinalIgnoreCase) -or $outputPath -eq $repoRoot) {
    throw 'Choose an output directory outside the source worktree.'
}

if ($TargetVersion) {
    if (-not $PrepareOnly -or $PSBoundParameters.ContainsKey('EngineRoot')) {
        throw 'Use -TargetVersion only with -PrepareOnly and without -EngineRoot.'
    }
    $association = $TargetVersion
} else {
    $engine = (Resolve-Path -LiteralPath $EngineRoot).Path
    $version = Get-Content -LiteralPath (Join-Path $engine 'Engine/Build/Build.version') -Raw | ConvertFrom-Json
    $association = '{0}.{1}' -f $version.MajorVersion, $version.MinorVersion
}
if (-not $PrepareOnly) {
    $editorCmd = Join-Path $engine 'Engine/Binaries/Win64/UnrealEditor-Cmd.exe'
    $build = Join-Path $engine 'Engine/Build/BatchFiles/Build.bat'
    $uat = Join-Path $engine 'Engine/Build/BatchFiles/RunUAT.bat'
    foreach ($engineFile in @($editorCmd, $build, $uat)) {
        if (-not (Test-Path -LiteralPath $engineFile -PathType Leaf)) { throw "Missing Unreal tool: $engineFile" }
    }
}

$projectRoot = Join-Path $outputPath 'Project'
$importRoot = Join-Path $outputPath 'Import'
$logRoot = Join-Path $outputPath 'Logs'
$cacheRoot = Join-Path $outputPath 'Cache'
$tempRoot = Join-Path $outputPath 'Temp'
$authoringRoot = Join-Path $outputPath 'Authoring'
$stageRoot = Join-Path $projectRoot 'Saved/StagedBuilds/Windows'
$buildRoot = Join-Path $outputPath 'Build'
$project = Join-Path $projectRoot 'TianmenGraybox.uproject'
$authoringProject = Join-Path $authoringRoot 'TianmenGraybox.uproject'
if ($association -notin @('5.8', '5.9')) { throw "Unsupported Unreal version: $association" }
if ($association -ne '5.8' -and $outputPath -eq 'F:\RoverUE5\TianmenGraybox') {
    throw 'Use a separate -OutputRoot for a new engine version.'
}
# Reject cross-version reuse before creating files or importing any content.
foreach ($descriptor in @($project, $authoringProject)) {
    if (Test-Path -LiteralPath $descriptor) {
        $existing = Get-Content -LiteralPath $descriptor -Raw | ConvertFrom-Json
        if ($existing.EngineAssociation -ne $association) {
            throw "Engine mismatch for $descriptor. Use a fresh -OutputRoot for UE $association."
        }
    }
}
$builder = Join-Path $PSScriptRoot 'editor/build_graybox.py'
$dashboardBuilder = Join-Path $PSScriptRoot 'editor/build_runtime_dashboard.py'
$map = '/Game/Tianmen/Maps/Lvl_TianmenGraybox'
$truckDir = 'Tianmen/VehicleComparison/TwinTruck'
$truckPackage = "$truckDir/BP_TwinmotionTruck_Local.uasset"
$hasTwinTruck = Test-Path -LiteralPath (Join-Path $authoringRoot "Content/$truckPackage") -PathType Leaf
$localLenses = 'Source/TianmenGraybox/Private/TianmenTwinMirrorLensData.inl'
if (-not $hasTwinTruck -and (Test-Path -LiteralPath (Join-Path $projectRoot $localLenses))) {
    throw 'This output contains a previous Twin build. Use a separate output directory for the asset-free graybox.'
}
if ($hasTwinTruck -and -not (Test-Path -LiteralPath (Join-Path $PSScriptRoot $localLenses) -PathType Leaf)) {
    throw 'Local Twin truck found but the matching mirror data is missing. Restore the local .inl or use a clean output directory for a public graybox.'
}
if ($RequireTwinTruck -and -not $hasTwinTruck) {
    throw 'Migrate the local Twinmotion truck assets into Authoring/Content before building.'
}
if ($DashboardInput) {
    $DashboardInput = (Resolve-Path -LiteralPath $DashboardInput).Path
    if (-not $hasTwinTruck) { throw 'The runtime dashboard requires the Twinmotion truck in Authoring/Content.' }
    foreach ($inputFile in @('RuntimeDashboardPanels.glb', 'RuntimeDashboardDisplays.glb', 'RuntimeBodyWithoutDash.glb',
        'RuntimeMaterials/TwinDashboardPlastic_BC.png', 'RuntimeMaterials/TwinDashboardPlastic_N.png',
        'RuntimeMaterials/TwinDashboardPlastic_R.png')) {
        if (-not (Test-Path -LiteralPath (Join-Path $DashboardInput $inputFile) -PathType Leaf)) {
            throw "Missing dashboard input: $inputFile"
        }
    }
}

function Invoke-Step {
    param([string]$Name, [string]$Program, [string[]]$Arguments)
    Write-Host "`n$Name"
    & $Program @Arguments | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$Name failed with exit code $LASTEXITCODE. See $logRoot." }
}

New-Item -ItemType Directory -Force -Path $projectRoot, $importRoot, $logRoot, $cacheRoot, $tempRoot, $authoringRoot | Out-Null
foreach ($entry in @('Config', 'Source')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $entry) -Destination $projectRoot -Recurse -Force -Exclude (Split-Path $localLenses -Leaf)
}
if ($hasTwinTruck) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $localLenses) -Destination (Join-Path $projectRoot $localLenses) -Force
} elseif (Test-Path -LiteralPath (Join-Path $projectRoot $localLenses)) {
    throw 'Unexpected local mirror data copied into the graybox. Stop before compilation.'
}
if ($RenderingConfig) {
    Copy-Item -LiteralPath $RenderingConfig -Destination (Join-Path $projectRoot 'Config/DefaultEngine.ini') -Force
}
if ($hasTwinTruck) {
    Add-Content -LiteralPath (Join-Path $projectRoot 'Config/DefaultGame.ini') -Encoding ASCII -Value @(
        '', '[/Script/UnrealEd.ProjectPackagingSettings]', "+DirectoriesToAlwaysCook=(Path=`"/Game/$truckDir`")")
}
# Authoring and cooking use the installed editor without loading the native game
# module. Both projects share the name and package paths expected by the build.
$authoringDescriptor = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'TianmenGraybox.uproject') -Raw | ConvertFrom-Json
$authoringDescriptor.EngineAssociation = $association
$authoringDescriptor | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $project -Encoding ASCII
$authoringDescriptor.PSObject.Properties.Remove('Modules')
$authoringDescriptor | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $authoringProject -Encoding ASCII
Copy-Item -LiteralPath (Join-Path $projectRoot 'Config') -Destination $authoringRoot -Recurse -Force
$authoringConfig = Join-Path $authoringRoot 'Config/DefaultEngine.ini'
Get-Content -LiteralPath $authoringConfig |
    Where-Object { $_ -notmatch '^GlobalDefaultGameMode=' } |
    Set-Content -LiteralPath "$authoringConfig.tmp" -Encoding ASCII
Move-Item -LiteralPath "$authoringConfig.tmp" -Destination $authoringConfig -Force
if ($PrepareOnly) {
    Write-Host "Prepared project files for UE $association in $outputPath. No editor or compiler was run."
    return
}

$processSettings = @{
    'PYTHONPATH' = Join-Path $repoRoot 'src'
    'ROVER_TIANMEN_GRAYBOX_IMPORT' = $importRoot
    'UE-LocalDataCachePath' = $cacheRoot
    'UE-SharedDataCachePath' = 'None'
    'UBA_ROOT' = Join-Path $cacheRoot 'UBA'
    'uebp_LogFolder' = Join-Path $logRoot 'UAT'
    'uebp_FinalLogFolder' = Join-Path $logRoot 'UAT'
    'TEMP' = $tempRoot
    'TMP' = $tempRoot
}
$previousSettings = @{}
if ($DashboardInput) { $processSettings['ROVER_TIANMEN_CAB_DASHBOARD_INPUT'] = $DashboardInput }
foreach ($name in $processSettings.Keys) {
    $previousSettings[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    [Environment]::SetEnvironmentVariable($name, $processSettings[$name], 'Process')
}

$buildLog = Join-Path $logRoot 'compile.log'
$importLog = Join-Path $logRoot 'import.log'
$cookLog = Join-Path $logRoot 'cook.log'
$smokeLog = Join-Path $logRoot 'smoke.log'
$commonArgs = @('-Unattended', '-NoSplash', '-NoSound', '-NoPause', '-stdout', '-FullStdOutLogOutput',
    "-LocalDataCachePath=$cacheRoot")
# 5.9 uses its installed Zen graph with data under the isolated cache root.
if ($association -eq '5.8') { $commonArgs += '-DDC=InstalledNoZenLocalFallback' }
$headless = $commonArgs + '-NullRHI'
# Both the dashboard importer and the level builder recompile cab materials.
# UE 5.9 needs a renderer for these commandlets, even on the asset-free path.
$materialArgs = $headless
if ($association -eq '5.9') {
    $materialArgs = $commonArgs + @('-AllowCommandletRendering', '-RenderOffscreen')
}

Push-Location -LiteralPath $repoRoot
try {
    Invoke-Step 'Exporting the full route' $Python @('-X', 'utf8', '-B', '-m', 'examples.export_tianmen_ue_graybox', $importRoot)
    $routeData = Join-Path $projectRoot 'Content/Tianmen/Data'
    New-Item -ItemType Directory -Path $routeData -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $importRoot 'Tianmen_FullGraybox.json') -Destination (Join-Path $routeData 'TianmenRoadDisplay.json') -Force
    if ($DashboardInput) {
        if (Test-Path -LiteralPath (Join-Path $DashboardInput 'RuntimeMaterials/DashboardChinese-OFL.txt')) {
            Copy-Item -LiteralPath (Join-Path $DashboardInput 'RuntimeMaterials/DashboardChinese-OFL.txt') -Destination $routeData -Force
        }
        Invoke-Step 'Importing the finished runtime dashboard' $editorCmd (@($authoringProject, '-run=pythonscript',
            "-script=$dashboardBuilder", "-ABSLOG=$logRoot/runtime-dashboard-import.log") + $materialArgs)
        if (-not (Select-String -LiteralPath "$logRoot/runtime-dashboard-import.log" -SimpleMatch -Quiet 'TIANMEN_RUNTIME_DASHBOARD_ASSETS_OK')) {
            throw 'The dashboard importer did not confirm the saved meshes and materials.'
        }
        if (Test-Path -LiteralPath (Join-Path $DashboardInput 'RuntimeMaterials/DashboardChinese.ttf')) {
            $fontBuilder = Join-Path $PSScriptRoot 'editor/import_dashboard_font.py'
            # The font factory requires the editor's Slate application, even with NullRHI.
            Invoke-Step 'Refreshing the dashboard font' $editorCmd (@($authoringProject,
                "-ExecutePythonScript=$fontBuilder", '-NoCrashDialog', "-ABSLOG=$logRoot/dashboard-font.log") + $headless)
            if (-not (Select-String -LiteralPath "$logRoot/dashboard-font.log" -SimpleMatch -Quiet 'Tianmen dashboard Chinese font ready')) {
                throw 'The dashboard font could not be updated. Check dashboard-font.log.'
            }
        }
    }
    Invoke-Step 'Compiling the Win64 game' $build @('TianmenGraybox', 'Win64', 'Development',
        "-Project=$project", "-MaxParallelActions=$CompileJobs", '-NoUBA', '-NoHotReloadFromIDE', "-Log=$buildLog")
    Invoke-Step 'Building the UE level' $editorCmd (@($authoringProject, '-run=pythonscript', "-script=$builder", "-ABSLOG=$importLog") + $materialArgs)
    $mapFile = Join-Path $authoringRoot 'Content/Tianmen/Maps/Lvl_TianmenGraybox.umap'
    if (-not (Test-Path -LiteralPath $mapFile -PathType Leaf) -or
        -not (Select-String -LiteralPath $importLog -SimpleMatch -Quiet 'TIANMEN_GRAYBOX_BUILD_OK')) {
        throw "The UE level builder did not confirm a saved level. See $importLog."
    }

    $cookedDir = Join-Path $projectRoot 'Saved/Cooked/Windows'
    # Clear editor-only import-pipeline references only for the game cook.
    $interchangeSection = '[/Script/InterchangeEngine.InterchangeProjectSettings]'
    $cookOverride = "-ini:Engine:${interchangeSection}:ContentImportSettings=(),${interchangeSection}:SceneImportSettings=(),${interchangeSection}:ConverterDefaultPipeline=None"
    Invoke-Step 'Cooking the map for Win64' $editorCmd (@($authoringProject, '-run=Cook', '-TargetPlatform=Windows',
        "-Map=$map", "-OutputDir=$cookedDir", $cookOverride, '-SkipZenStore', '-CookProcessCount=1', "-ABSLOG=$cookLog") + $headless)
    $cookedMap = Join-Path $cookedDir 'TianmenGraybox/Content/Tianmen/Maps/Lvl_TianmenGraybox.umap'
    if (-not (Test-Path -LiteralPath $cookedMap -PathType Leaf)) { throw "Cooked map is missing. See $cookLog." }
    if ($hasTwinTruck -and -not (Test-Path -LiteralPath (Join-Path $cookedDir "TianmenGraybox/Content/$truckPackage") -PathType Leaf)) {
        throw "Cooked Twinmotion truck is missing. See $cookLog."
    }

    $packageArgs = @('BuildCookRun', "-project=$project", '-target=TianmenGraybox', '-platform=Win64',
        '-clientconfig=Development', '-skipbuild', '-skipcook', '-pak', '-nodebuginfo', '-nop4', '-unattended', '-utf8output')
    Invoke-Step 'Staging the Win64 build' $uat ($packageArgs + '-stage')

    $game = Join-Path $stageRoot 'TianmenGraybox/Binaries/Win64/TianmenGraybox.exe'
    if (-not (Test-Path -LiteralPath $game -PathType Leaf)) { throw "Staged game is missing: $game" }
    $smokeArgs = @($map, '-TianmenGrayboxSmoke', "-ABSLOG=$smokeLog", '-NullRHI', '-Unattended',
        '-NoSound', '-NoPause', '-stdout', '-FullStdOutLogOutput')
    if ($hasTwinTruck) { $smokeArgs += '-TianmenRequireTwinTruck' }
    if ($DashboardInput) { $smokeArgs += '-TianmenRequireDashboard' }
    if ($DashboardInput -and (Test-Path -LiteralPath (Join-Path $DashboardInput 'RuntimeBodyWithAdjustedMirrors.glb'))) {
        $smokeArgs += '-TianmenRequireAdjustedMirrors'
    }
    Invoke-Step 'Checking the packaged level and vehicle collision' $game $smokeArgs
    if (-not (Select-String -LiteralPath $smokeLog -SimpleMatch -Quiet 'TIANMEN_GRAYBOX_SMOKE_OK')) {
        throw "The UE game did not confirm the graybox smoke test. See $smokeLog."
    }

    Invoke-Step 'Archiving the verified build' $uat ($packageArgs + @('-skipstage', '-archive', "-archivedirectory=$buildRoot"))
    if (-not (Test-Path -LiteralPath (Join-Path $buildRoot 'Windows/TianmenGraybox.exe') -PathType Leaf)) {
        throw "The archived launcher is missing from $buildRoot."
    }

    $launcher = Join-Path $outputPath 'Start-Tianmen-Graybox.cmd'
    @"
@echo off
setlocal
set "TEMP=%~dp0Temp"
set "TMP=%~dp0Temp"
set "CARGO="
if /I "%~1"=="empty" set "CARGO=-TianmenTwinTruckEmpty"
start "" "%~dp0Build\Windows\TianmenGraybox.exe" -fullscreen -ResX=2560 -ResY=1600 -NoSplash %CARGO% "-ABSLOG=%~dp0Logs\drive.log"
"@ | Set-Content -LiteralPath $launcher -Encoding ASCII
    Write-Host "`nReady: $launcher"
}
finally {
    Pop-Location
    foreach ($name in $previousSettings.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previousSettings[$name], 'Process')
    }
}
