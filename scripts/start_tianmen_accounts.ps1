[CmdletBinding()]
param(
    [ValidateNotNullOrEmpty()]
    [string]$DataDir = 'local/tianmen-accounts',
    [ValidateNotNullOrEmpty()]
    [string]$BindAddress = '127.0.0.1',
    [ValidateRange(1, 65535)]
    [int]$Port = 19476,
    [string]$PythonExe
)

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if (-not [System.IO.Path]::IsPathRooted($DataDir)) {
    $DataDir = Join-Path $repoRoot $DataDir
}
$DataDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DataDir)

if (-not $PythonExe) {
    $venvPython = Join-Path $repoRoot '.venv/Scripts/python.exe'
    if (Test-Path -LiteralPath $venvPython -PathType Leaf) {
        $PythonExe = $venvPython
    } else {
        $PythonExe = 'python.exe'
    }
}
if (Test-Path -LiteralPath $PythonExe -PathType Leaf) {
    $pythonPath = (Get-Item -LiteralPath $PythonExe).FullName
} else {
    $python = Get-Command -Name $PythonExe -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $python) {
        throw "Python executable not found: $PythonExe. Install Python 3.12 or pass -PythonExe with its full path."
    }
    $pythonPath = $python.Source
}

$originalPythonPath = $env:PYTHONPATH
try {
    $env:PYTHONPATH = Join-Path $repoRoot 'src'
    & $pythonPath -P -X utf8 -m rover.vehicle.tianmen_accounts --bind $BindAddress --port $Port --data-dir $DataDir
    if ($LASTEXITCODE -ne 0) {
        throw "The Tianmen account service exited with code $LASTEXITCODE."
    }
} finally {
    $env:PYTHONPATH = $originalPythonPath
}
