param(
    [switch]$SkipUsernameTools
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $ProjectRoot

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE" }
}

if (-not (Test-Path '.venv/Scripts/python.exe')) {
    Invoke-Checked 'python' @('-m', 'venv', '.venv')
}
$ApiPython = Join-Path $ProjectRoot '.venv/Scripts/python.exe'
Invoke-Checked $ApiPython @('-m', 'pip', 'install', '--upgrade', 'pip')
Invoke-Checked $ApiPython @('-m', 'pip', 'install', '-r', 'backend/requirements-build.txt')

if (-not $SkipUsernameTools) {
    $ToolSpecs = @(
        @{ Name = 'sherlock'; Package = 'sherlock-project'; Executable = 'sherlock.exe' },
        @{ Name = 'maigret'; Package = 'maigret'; Executable = 'maigret.exe' }
    )
    foreach ($Tool in $ToolSpecs) {
        $ToolRoot = Join-Path $ProjectRoot ".tools/$($Tool.Name)"
        $ToolPython = Join-Path $ToolRoot 'Scripts/python.exe'
        if (-not (Test-Path $ToolPython)) {
            Invoke-Checked 'python' @('-m', 'venv', $ToolRoot)
        }
        Invoke-Checked $ToolPython @('-m', 'pip', 'install', '--upgrade', 'pip')
        Invoke-Checked $ToolPython @('-m', 'pip', 'install', $Tool.Package)
    }

    $EnvFile = Join-Path $ProjectRoot '.env'
    $Lines = if (Test-Path $EnvFile) { @(Get-Content $EnvFile) } else { @(Get-Content '.env.example') }
    foreach ($Tool in $ToolSpecs) {
        $Key = "SPECTRA_$($Tool.Name.ToUpper())_PATH"
        $ExecutablePath = (Join-Path $ProjectRoot ".tools/$($Tool.Name)/Scripts/$($Tool.Executable)").Replace('\', '/')
        $Line = "$Key=$ExecutablePath"
        $Lines = @($Lines | Where-Object { $_ -notmatch "^$Key=" }) + $Line
    }
    Set-Content -Path $EnvFile -Value $Lines -Encoding utf8
}

Invoke-Checked 'npm' @('install')
Invoke-Checked 'npm' @('--prefix', 'web', 'install')
Invoke-Checked 'npm' @('run', 'build:api')
Write-Host 'SPECTRA dependencies and local connector settings are ready.'
