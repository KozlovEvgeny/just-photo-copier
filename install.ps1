param(
    [switch]$Yes,
    [switch]$SkipDeps,
    [switch]$Help
)

$ErrorActionPreference = "Stop"

if ($Help) {
    @"
Usage: .\install.ps1 [-Yes] [-SkipDeps] [-Help]

Windows installer for Just Photo Copier:
  - Checks/installs minimum required components (Python 3.11+, Tkinter, ExifTool, Pillow>=10.0)
  - Configures .venv automatically and registers src\ via a .pth file
  - Generates Windows .ico application icon from camera-photo.png
  - Creates Start Menu shortcut and Desktop shortcut (replacing existing ones)
"@
    exit 0
}

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$SrcDir = Join-Path $RootDir "src"
$VenvDir = Join-Path $RootDir ".venv"
$IconPng = Join-Path $RootDir "src\just_photo_copier\ui\camera-photo.png"
$IconIco = Join-Path $RootDir "src\just_photo_copier\ui\camera-photo.ico"

function Refresh-EnvPath {
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $parts = @($machinePath, $userPath) | Where-Object { $_ }
    if ($parts.Count -gt 0) {
        $env:Path = ($parts -join ";")
    }
}

function Invoke-NativeQuiet([scriptblock]$Block) {
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $null = & $Block 2>&1
        return [int]$LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevPref
    }
}

function Invoke-Native([scriptblock]$Block) {
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Block | Out-Host
        return [int]$LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevPref
    }
}

function Invoke-Py([string]$PyCmd, [string[]]$PyArgs) {
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        if ($PyCmd -eq "py -3") {
            & py -3 @PyArgs | Out-Host
        } else {
            & $PyCmd @PyArgs | Out-Host
        }
        return [int]$LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevPref
    }
}

function Test-PythonWorks([string]$PyCmd) {
    $code = Invoke-NativeQuiet {
        if ($PyCmd -eq "py -3") {
            & py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
        } else {
            & $PyCmd -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
        }
    }
    return ($code -eq 0)
}

function Resolve-Python {
    foreach ($cand in @("python", "python3")) {
        $cmds = Get-Command $cand -All -ErrorAction SilentlyContinue
        foreach ($cmd in $cmds) {
            if ($cmd.Source -and (Test-PythonWorks $cmd.Source)) {
                return $cmd.Source
            }
        }
    }
    $pyCmd = Get-Command "py" -ErrorAction SilentlyContinue
    if ($pyCmd -and (Test-PythonWorks "py -3")) {
        return "py -3"
    }
    return $null
}

function Find-ExifTool {
    foreach ($name in @("exiftool", "exiftool(-k)")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
    }
    foreach ($dir in @(
        (Join-Path $env:ProgramFiles "exiftool"),
        (Join-Path ${env:ProgramFiles(x86)} "exiftool"),
        (Join-Path $env:LOCALAPPDATA "Programs\ExifTool"),
        "C:\exiftool"
    )) {
        if (-not $dir) { continue }
        foreach ($exe in @("exiftool.exe", "exiftool(-k).exe")) {
            $cand = Join-Path $dir $exe
            if (Test-Path $cand) { return $cand }
        }
    }
    return $null
}

function Confirm-Action([string]$Prompt, [string]$Hint) {
    if ($Yes) { return $true }
    if ([Environment]::UserInteractive) {
        $reply = Read-Host "$Prompt [Y/n]"
        return ([string]::IsNullOrWhiteSpace($reply) -or $reply -match '^[Yy]')
    }
    Write-Error "Run with -Yes to install automatically, or run manually: $Hint"
    return $false
}

function Test-Pillow([string]$PyCmd) {
    $code = Invoke-NativeQuiet {
        if ($PyCmd -eq "py -3") {
            & py -3 -c "import PIL; assert int(str(PIL.__version__).split('.', 1)[0]) >= 10"
        } else {
            & $PyCmd -c "import PIL; assert int(str(PIL.__version__).split('.', 1)[0]) >= 10"
        }
    }
    return ($code -eq 0)
}

Refresh-EnvPath

if (-not $SkipDeps) {
    $py = Resolve-Python
    $winget = Get-Command "winget" -ErrorAction SilentlyContinue

    if (-not $py) {
        Write-Host "Missing required component: Python 3.11+ (with Tkinter)."
        if (-not $winget) {
            throw "Python 3.11+ and winget were not found. Install Python from https://www.python.org/downloads/windows/ (check tcl/tk and PATH)."
        }
        if (Confirm-Action "Install Python 3 via winget?" "winget install -e --id Python.Python.3.12") {
            Invoke-Native { & winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements } | Out-Null
            Refresh-EnvPath
            $py = Resolve-Python
        }
        if (-not $py) { throw "Python is still unavailable. Please restart the terminal and re-run install.ps1." }
    }

    $tkCode = Invoke-NativeQuiet {
        if ($py -eq "py -3") { & py -3 -c "import tkinter" } else { & $py -c "import tkinter" }
    }
    if ($tkCode -ne 0) {
        throw "Tkinter is missing in your Python installation. Reinstall Python with 'tcl/tk and IDLE' selected."
    }

    $exiftool = Find-ExifTool
    if (-not $exiftool) {
        Write-Host "Missing recommended/required component: exiftool."
        if ($winget) {
            if (Confirm-Action "Install ExifTool via winget?" "winget install -e --id OliverBetz.ExifTool") {
                Invoke-Native { & winget install -e --id OliverBetz.ExifTool --accept-source-agreements --accept-package-agreements } | Out-Null
                Refresh-EnvPath
            }
        } else {
            Write-Warning "exiftool not found. Install ExifTool from https://exiftool.org/ and add it to PATH."
        }
    } else {
        Write-Host "Found ExifTool: $exiftool"
    }

    $venvPy = Join-Path $VenvDir "Scripts\python.exe"

    $needVenv = $true
    if ((Test-Path $venvPy) -and (Test-Pillow $venvPy)) {
        $needVenv = $false
    }

    if ($needVenv) {
        if (-not (Test-Path $venvPy)) {
            Write-Host "Creating Python virtual environment (.venv)..."
            $venvCode = Invoke-Py $py @("-m", "venv", $VenvDir)
            if ($venvCode -ne 0) { throw "Failed to create .venv" }
        }
        Write-Host "Installing Pillow>=10.0 into .venv..."
        Invoke-NativeQuiet { & $venvPy -m pip install --upgrade pip } | Out-Null
        $pipCode = Invoke-Native { & $venvPy -m pip install "Pillow>=10.0" }
        if ($pipCode -ne 0) { throw "Failed to install Pillow in .venv" }
    }

    $sitePackages = Join-Path $VenvDir "Lib\site-packages"
    if (Test-Path $sitePackages) {
        $pthFile = Join-Path $sitePackages "just-photo-copier.pth"
        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllText($pthFile, $SrcDir + [Environment]::NewLine, $utf8NoBom)
    }
}

$targetPyW = Join-Path $VenvDir "Scripts\pythonw.exe"
$targetPy = Join-Path $VenvDir "Scripts\python.exe"
if (-not (Test-Path $targetPyW)) {
    $cmdPyW = Get-Command "pythonw" -ErrorAction SilentlyContinue
    $targetPyW = if ($cmdPyW) { $cmdPyW.Source } else { Join-Path $RootDir "run.bat" }
}
if (-not (Test-Path $targetPy)) {
    $targetPy = Resolve-Python
}

if ($targetPy -and (Test-Path $IconPng)) {
    $convScript = "from PIL import Image; Image.open(r'$IconPng').save(r'$IconIco', format='ICO', sizes=[(256,256),(64,64),(48,48),(32,32),(16,16)])"
    $icoCode = Invoke-NativeQuiet {
        if ($targetPy -eq "py -3") { & py -3 -c $convScript } else { & $targetPy -c $convScript }
    }
    if ($icoCode -ne 0) {
        Write-Warning "Could not generate .ico icon (Pillow may be missing)."
    }
}

$startMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$desktopDir = [Environment]::GetFolderPath("Desktop")
New-Item -ItemType Directory -Force -Path $startMenuDir | Out-Null
if ($desktopDir) {
    New-Item -ItemType Directory -Force -Path $desktopDir | Out-Null
}

$shortcutTargets = @(Join-Path $startMenuDir "Just Photo Copier.lnk")
if ($desktopDir) {
    $shortcutTargets += (Join-Path $desktopDir "Just Photo Copier.lnk")
}

$wsh = New-Object -ComObject WScript.Shell
foreach ($shortcutPath in $shortcutTargets) {
    if (Test-Path $shortcutPath) {
        Remove-Item -Force $shortcutPath -ErrorAction SilentlyContinue
    }
    $sc = $wsh.CreateShortcut($shortcutPath)
    if ($targetPyW -like "*.bat") {
        $sc.TargetPath = $targetPyW
        $sc.Arguments = ""
    } else {
        $sc.TargetPath = $targetPyW
        $sc.Arguments = "-m just_photo_copier.main"
    }
    $sc.WorkingDirectory = $RootDir
    $sc.Description = "Lightweight photo, RAW, and video importer"
    if (Test-Path $IconIco) {
        $sc.IconLocation = "$IconIco,0"
    }
    $sc.Save()
    Write-Host "Created shortcut: $shortcutPath"
}

try {
    Add-Type -Namespace Win32 -Name ShellNotify -MemberDefinition @'
        [System.Runtime.InteropServices.DllImport("shell32.dll")]
        public static extern void SHChangeNotify(int wEventId, uint uFlags, System.IntPtr dwItem1, System.IntPtr dwItem2);
'@ -ErrorAction SilentlyContinue
    [Win32.ShellNotify]::SHChangeNotify(0x08000000, 0x0000, [IntPtr]::Zero, [IntPtr]::Zero)
} catch {}

Write-Host "Installation complete!"
