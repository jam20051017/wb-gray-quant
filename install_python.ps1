# Download and silently install Python 3.12 (per-user) when none is found.
# ASCII only on purpose: Windows PowerShell 5.1 reads .ps1 as ANSI without a BOM.
param([switch]$DryRun, [string]$Version = "3.12.8")

$ErrorActionPreference = "Stop"
$url = "https://www.python.org/ftp/python/$Version/python-$Version-amd64.exe"
$out = Join-Path $env:TEMP "python-$Version-amd64.exe"

try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls11
} catch { }

function Find-Python {
    $cands = @()
    $cands += Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue
    $cands += Get-ChildItem "C:\Python3*\python.exe" -ErrorAction SilentlyContinue
    foreach ($c in $cands) {
        try {
            $v = & $c.FullName -c "import sys;print(sys.version_info[1])" 2>$null
            if ([int]$v -ge 10) { return $c.FullName }
        } catch { }
    }
    return $null
}

Write-Host "Checking for an existing Python 3.10+ ..."
$existing = Find-Python
if ($existing) {
    Write-Host "Found: $existing"
    Write-Host "PYTHON=$existing"
    exit 0
}

Write-Host "Not found. Downloading Python $Version from python.org ..."
Write-Host "  $url"

if ($DryRun) {
    try {
        $r = Invoke-WebRequest -Uri $url -Method Head -UseBasicParsing -TimeoutSec 20
        Write-Host "DRYRUN-OK size=$($r.Headers['Content-Length'])"
    } catch {
        Write-Host "DRYRUN-FAIL $($_.Exception.Message)"
        exit 2
    }
    exit 0
}

try {
    if ((Test-Path $out) -and ((Get-Item $out).Length -gt 15MB)) {
        Write-Host "Using cached installer: $out"
    } else {
        Invoke-WebRequest -Uri $url -OutFile $out -UseBasicParsing -TimeoutSec 600
        Write-Host ("Downloaded {0:N1} MB" -f ((Get-Item $out).Length / 1MB))
    }
} catch {
    Write-Host ""
    Write-Host "Download failed: $($_.Exception.Message)"
    Write-Host "Please install Python manually: https://www.python.org/downloads/windows/"
    Write-Host "Remember to tick 'Add python.exe to PATH' during setup."
    exit 3
}

Write-Host "Installing (per-user, no admin needed) ..."
$installArgs = @("/quiet", "InstallAllUsers=0", "PrependPath=1", "Include_launcher=1",
                 "Include_pip=1", "Include_test=0", "Include_doc=0", "Include_tcltk=1")
Start-Process -FilePath $out -ArgumentList $installArgs -Wait

Start-Sleep -Seconds 2
$p = Find-Python
if ($p) {
    Write-Host "Installed: $p"
    Write-Host "PYTHON=$p"
    exit 0
}

Write-Host "Installer finished but python.exe was not found. Please reboot or install manually."
exit 4
