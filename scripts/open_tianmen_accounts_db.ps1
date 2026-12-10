[CmdletBinding()]
param(
    [ValidateNotNullOrEmpty()]
    [string]$DataDir = 'local/tianmen-accounts',
    [string]$DbBrowserPath
)

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if (-not [System.IO.Path]::IsPathRooted($DataDir)) {
    $DataDir = Join-Path $repoRoot $DataDir
}
$database = Join-Path $DataDir 'accounts.sqlite3'
if (-not (Test-Path -LiteralPath $database -PathType Leaf)) {
    throw "No account database found at $database. Start start_tianmen_accounts.ps1 with the same -DataDir first."
}
$database = (Get-Item -LiteralPath $database).FullName

if ($DbBrowserPath) {
    if (-not (Test-Path -LiteralPath $DbBrowserPath -PathType Leaf)) {
        throw "DB Browser executable not found at $DbBrowserPath."
    }
    $DbBrowserPath = (Get-Item -LiteralPath $DbBrowserPath).FullName
} else {
    $browserName = 'DB Browser for SQLite.exe'
    $browser = Get-Command -Name $browserName, 'sqlitebrowser.exe' -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($browser) {
        $DbBrowserPath = $browser.Source
    } else {
        $uninstallKeys = @(
            'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
        )
        $registeredLocations = Get-ItemProperty -Path $uninstallKeys -ErrorAction SilentlyContinue |
            Where-Object { $_.DisplayName -like 'DB Browser for SQLite*' -and $_.InstallLocation } |
            Select-Object -ExpandProperty InstallLocation
        $commonLocations = @($env:ProgramFiles, ${env:ProgramFiles(x86)}) |
            Where-Object { $_ } |
            ForEach-Object { Join-Path $_ 'DB Browser for SQLite' }
        foreach ($location in @($registeredLocations) + @($commonLocations)) {
            if (-not $location) {
                continue
            }
            $candidate = Join-Path $location $browserName
            if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                $DbBrowserPath = (Get-Item -LiteralPath $candidate).FullName
                break
            }
        }
        if (-not $DbBrowserPath) {
            throw 'DB Browser for SQLite was not found. Install it or pass -DbBrowserPath with the executable path.'
        }
    }
}

$arguments = '--read-only "{0}"' -f $database
Start-Process -FilePath $DbBrowserPath -ArgumentList $arguments
