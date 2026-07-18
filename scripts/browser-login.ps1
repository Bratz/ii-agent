# Thin PowerShell wrapper for scripts/browser_login.py.
#
# Usage:
#     .\scripts\browser-login.ps1 <profile> [start-url]
#
# Example:
#     .\scripts\browser-login.ps1 bancs-demo https://demoapps.tcsbancs.com/branchportal

param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$Profile,

    [Parameter(Mandatory = $false, Position = 1)]
    [string]$Url
)

$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repoRoot '.venv\Scripts\python.exe'
$script = Join-Path $repoRoot 'scripts\browser_login.py'

if (-not (Test-Path $python)) {
    Write-Error "Python venv not found at $python. Run 'python -m venv .venv' and install deps first."
    exit 1
}

if (-not (Test-Path $script)) {
    Write-Error "browser_login.py not found at $script."
    exit 1
}

$pyArgs = @($script, $Profile)
if ($PSBoundParameters.ContainsKey('Url') -and $Url) {
    $pyArgs += @('--url', $Url)
}

& $python @pyArgs
exit $LASTEXITCODE
