param(
    [switch]$Yes,
    [switch]$SkipDeps,
    [switch]$SkipUpdateCheck,
    [switch]$SkipLocationConfirm,
    [switch]$Help
)

$ErrorActionPreference = "Stop"

if ($Help) {
    @"
Usage: .\install.ps1 [-Yes] [-SkipDeps] [-SkipUpdateCheck] [-SkipLocationConfirm] [-Help]

Windows installer for Just Photo Copier:
  - Confirms registering the app to run from its current directory
  - Checks GitHub Releases when online and offers to download & install the latest version
  - Checks/installs minimum required components (latest stable Python 3 with Tkinter from python.org, latest stable ExifTool from exiftool.org, Pillow>=10.0)
  - Deletes temporary downloaded installers and archives after installation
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

function Test-RuLocale {
    try {
        $lang = [System.Globalization.CultureInfo]::CurrentUICulture.TwoLetterISOLanguageName
        if ($lang -ieq "ru") { return $true }
    } catch {}
    foreach ($v in @($env:LC_ALL, $env:LC_MESSAGES, $env:LANG)) {
        if ($v -and $v -match '^[Rr][Uu]') { return $true }
    }
    return $false
}

function Select-Msg([string]$Ru, [string]$En) {
    if (Test-RuLocale) { return $Ru }
    return $En
}

function Enable-ModernTls {
    try {
        $proto = [Net.SecurityProtocolType]::Tls12
        if ([Enum]::IsDefined([Net.SecurityProtocolType], "Tls13")) {
            $proto = $proto -bor [Net.SecurityProtocolType]::Tls13
        }
        [Net.ServicePointManager]::SecurityProtocol = $proto
    } catch {}
}

function Add-UserPathEntry([string]$Directory) {
    if (-not $Directory) { return }
    $norm = $Directory.TrimEnd('\')
    $currentUserPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $entries = @()
    if ($currentUserPath) {
        $entries = @($currentUserPath -split ";" | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
    }
    $already = $false
    foreach ($entry in $entries) {
        if ($entry.TrimEnd('\').Equals($norm, [System.StringComparison]::OrdinalIgnoreCase)) {
            $already = $true
            break
        }
    }
    if (-not $already) {
        $newPath = (@($entries + $norm) -join ";")
        [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
    }
    Refresh-EnvPath
}

function Get-HostCpuArch {
    if ($env:PROCESSOR_ARCHITEW6432) {
        return $env:PROCESSOR_ARCHITEW6432.ToUpperInvariant()
    }
    if ($env:PROCESSOR_ARCHITECTURE) {
        return $env:PROCESSOR_ARCHITECTURE.ToUpperInvariant()
    }
    return "AMD64"
}

function Get-LatestPythonInstaller {
    Enable-ModernTls
    $arch = Get-HostCpuArch
    $suffix = switch ($arch) {
        "ARM64" { "-arm64" }
        "X86"   { "" }
        default { "-amd64" }
    }
    $headers = @{ "User-Agent" = "JustPhotoCopier-Installer/1.0" }
    $ver = $null
    $url = $null

    try {
        $winResp = Invoke-WebRequest -Uri "https://www.python.org/downloads/windows/" -Headers $headers -UseBasicParsing -TimeoutSec 20
        $html = $winResp.Content
        $verMatch = [regex]::Match($html, 'Latest Python 3 Release - Python ([0-9]+\.[0-9]+\.[0-9]+)')
        if ($verMatch.Success) {
            $ver = $verMatch.Groups[1].Value
            $escapedVer = [regex]::Escape($ver)
            $escapedSuffix = [regex]::Escape($suffix)
            $urlMatch = [regex]::Match($html, "https://www\.python\.org/ftp/python/$escapedVer/python-$escapedVer$escapedSuffix\.exe")
            if ($urlMatch.Success) {
                $url = $urlMatch.Value
            } elseif ($suffix -ne "") {
                $url = "https://www.python.org/ftp/python/$ver/python-$ver$suffix.exe"
            } else {
                $url = "https://www.python.org/ftp/python/$ver/python-$ver.exe"
            }
        }
    } catch {}

    if (-not $url) {
        $dlResp = Invoke-WebRequest -Uri "https://www.python.org/downloads/" -Headers $headers -UseBasicParsing -TimeoutSec 20
        $dlMatch = [regex]::Match($dlResp.Content, 'https://www\.python\.org/ftp/python/([0-9]+\.[0-9]+\.[0-9]+)/python-\1(?:-amd64|-arm64)?\.exe')
        if ($dlMatch.Success) {
            $ver = $dlMatch.Groups[1].Value
            $url = if ($suffix -eq "-arm64") {
                "https://www.python.org/ftp/python/$ver/python-$ver-arm64.exe"
            } elseif ($suffix -eq "") {
                "https://www.python.org/ftp/python/$ver/python-$ver.exe"
            } else {
                $dlMatch.Value
            }
        }
    }

    if (-not $url) {
        throw "Could not determine the latest stable Python installer URL from python.org."
    }
    return @{ Version = $ver; Url = $url }
}

function Get-LatestExifToolArchive {
    Enable-ModernTls
    $arch = Get-HostCpuArch
    $bits = if ($arch -eq "X86") { "32" } else { "64" }
    $headers = @{ "User-Agent" = "JustPhotoCopier-Installer/1.0" }
    $ver = $null
    $url = $null

    try {
        $homeResp = Invoke-WebRequest -Uri "https://exiftool.org/" -Headers $headers -UseBasicParsing -TimeoutSec 20
        $m = [regex]::Match($homeResp.Content, "href=[`"']([^`"']*exiftool-([0-9]+(?:\.[0-9]+)+)_$bits\.zip[^`"']*)[`"']", [System.Text.RegularExpressions.RegexOptions]::IgnoreCase)
        if ($m.Success) {
            $rawHref = $m.Groups[1].Value
            $ver = $m.Groups[2].Value
            if ($rawHref -match '^https?://') {
                $url = $rawHref
            } else {
                $url = "https://exiftool.org/" + $rawHref.TrimStart('/')
            }
        }
    } catch {}

    if (-not $url) {
        $verResp = Invoke-WebRequest -Uri "https://exiftool.org/ver.txt" -Headers $headers -UseBasicParsing -TimeoutSec 20
        $verText = ($verResp.Content | Out-String).Trim()
        if ($verText -match '^([0-9]+(?:\.[0-9]+)+)$') {
            $ver = $Matches[1]
            $url = "https://sourceforge.net/projects/exiftool/files/exiftool-${ver}_${bits}.zip/download"
        }
    }

    if (-not $url) {
        throw "Could not determine the latest stable ExifTool download URL from exiftool.org."
    }
    return @{ Version = $ver; Url = $url; Bits = $bits }
}

function Download-InstallerFile([string]$Url, [string]$OutFile, [string]$UserAgent = "curl/8.0") {
    Enable-ModernTls
    $headers = @{ "User-Agent" = $UserAgent }
    Invoke-WebRequest -Uri $Url -OutFile $OutFile -Headers $headers -UseBasicParsing -TimeoutSec 180
    if (-not (Test-Path $OutFile) -or ((Get-Item $OutFile).Length -lt 65536)) {
        throw "Downloaded file appears incomplete or invalid: $OutFile"
    }
}

function Install-LatestPython([string]$WorkDir) {
    $info = Get-LatestPythonInstaller
    $verLabel = if ($info.Version) { $info.Version } else { "latest stable" }
    $fileName = [System.IO.Path]::GetFileName(([Uri]$info.Url).AbsolutePath)
    if (-not $fileName) { $fileName = "python-installer.exe" }
    $installerPath = Join-Path $WorkDir $fileName

    Write-Host (Select-Msg "Скачивание Python $verLabel ($($info.Url))..." "Downloading Python $verLabel ($($info.Url))...")
    Download-InstallerFile -Url $info.Url -OutFile $installerPath

    $modeFlag = if ([Environment]::UserInteractive -and -not $Yes) { "/passive" } else { "/quiet" }
    $args = @(
        $modeFlag,
        "InstallAllUsers=0",
        "InstallLauncherAllUsers=0",
        "PrependPath=1",
        "Include_tcltk=1",
        "Include_pip=1",
        "Include_test=0"
    )
    Write-Host (Select-Msg "Установка Python $verLabel (с Tkinter и добавлением в PATH)..." "Installing Python $verLabel (with Tkinter and PATH enabled)...")
    $proc = Start-Process -FilePath $installerPath -ArgumentList $args -Wait -PassThru
    if ($proc.ExitCode -ne 0) {
        throw "Python installer exited with code $($proc.ExitCode)."
    }
    Refresh-EnvPath
}

function Install-LatestExifTool([string]$WorkDir) {
    $info = Get-LatestExifToolArchive
    $verLabel = if ($info.Version) { $info.Version } else { "latest stable" }
    $zipPath = Join-Path $WorkDir "exiftool-download.zip"
    $extractDir = Join-Path $WorkDir "exiftool-extract"

    Write-Host (Select-Msg "Скачивание ExifTool $verLabel ($($info.Url))..." "Downloading ExifTool $verLabel ($($info.Url))...")
    # Use a non-browser User-Agent so SourceForge /download redirects straight to the ZIP stream.
    Download-InstallerFile -Url $info.Url -OutFile $zipPath -UserAgent "curl/8.0"

    $fs = [System.IO.File]::OpenRead($zipPath)
    try {
        $sig = New-Object byte[] 2
        $read = $fs.Read($sig, 0, 2)
        if ($read -lt 2 -or $sig[0] -ne 0x50 -or $sig[1] -ne 0x4B) {
            throw "Downloaded ExifTool archive is not a valid ZIP file."
        }
    } finally {
        $fs.Dispose()
    }

    if (Test-Path $extractDir) {
        Remove-Item -Recurse -Force $extractDir -ErrorAction SilentlyContinue
    }
    New-Item -ItemType Directory -Force -Path $extractDir | Out-Null
    Expand-Archive -Path $zipPath -DestinationPath $extractDir -Force

    $exeItem = Get-ChildItem -Path $extractDir -Recurse -File | Where-Object {
        $_.Name -in @("exiftool.exe", "exiftool(-k).exe")
    } | Select-Object -First 1
    if (-not $exeItem) {
        throw "Could not find exiftool executable inside extracted archive."
    }

    $sourceDir = $exeItem.DirectoryName
    $targetDir = Join-Path $env:LOCALAPPDATA "Programs\ExifTool"
    New-Item -ItemType Directory -Force -Path $targetDir | Out-Null

    $targetFiles = Join-Path $targetDir "exiftool_files"
    $sourceFiles = Join-Path $sourceDir "exiftool_files"
    if (Test-Path $sourceFiles) {
        if (Test-Path $targetFiles) {
            Remove-Item -Recurse -Force $targetFiles
        }
        Copy-Item -Path $sourceFiles -Destination $targetFiles -Recurse -Force
    }
    Copy-Item -Path $exeItem.FullName -Destination (Join-Path $targetDir "exiftool.exe") -Force

    Add-UserPathEntry $targetDir
    Write-Host (Select-Msg "ExifTool $verLabel установлен в $targetDir" "Installed ExifTool $verLabel to $targetDir")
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

function Test-PythonWorks([string]$PyCmd, [bool]$RequireTk = $false) {
    $snippet = if ($RequireTk) {
        "import sys, tkinter; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
    } else {
        "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
    }
    $code = Invoke-NativeQuiet {
        if ($PyCmd -eq "py -3") {
            & py -3 -c $snippet
        } else {
            & $PyCmd -c $snippet
        }
    }
    return ($code -eq 0)
}

function Resolve-Python([bool]$RequireTk = $false) {
    foreach ($cand in @("python", "python3")) {
        $cmds = Get-Command $cand -All -ErrorAction SilentlyContinue
        foreach ($cmd in $cmds) {
            if ($cmd.Source -and (Test-PythonWorks $cmd.Source $RequireTk)) {
                return $cmd.Source
            }
        }
    }
    $pyCmd = Get-Command "py" -ErrorAction SilentlyContinue
    if ($pyCmd -and (Test-PythonWorks "py -3" $RequireTk)) {
        return "py -3"
    }
    foreach ($baseRoot in @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python"),
        $env:ProgramFiles,
        $env:LOCALAPPDATA
    )) {
        if (-not $baseRoot -or -not (Test-Path $baseRoot)) { continue }
        $dirs = Get-ChildItem -Path $baseRoot -Directory -Filter "Python3*" -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending
        foreach ($dir in $dirs) {
            $exe = Join-Path $dir.FullName "python.exe"
            if ((Test-Path $exe) -and (Test-PythonWorks $exe $RequireTk)) {
                return $exe
            }
        }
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
        return ([string]::IsNullOrWhiteSpace($reply) -or $reply -match '^[YyДд]')
    }
    Write-Error (Select-Msg "Запустите с параметром -Yes для автоматической установки или установите вручную: $Hint" "Run with -Yes to install automatically, or run manually: $Hint")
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

function Confirm-InstallLocation([string]$AppRoot) {
    if ($SkipLocationConfirm) { return }

    if (Test-RuLocale) {
        $noticeMsg = "Сейчас будет произведена регистрация Just Photo Copier в системе для запуска из текущего расположения:"
        $promptMsg = "Продолжить установку из этого расположения? [Y/n]"
        $moveMsg   = "Переместите файлы в желаемое расположение и запустите установку оттуда."
        $pressMsg  = "Нажмите любую клавишу для завершения..."
    } else {
        $noticeMsg = "Just Photo Copier will be registered in the system to run from the current location:"
        $promptMsg = "Continue installation from this location? [Y/n]"
        $moveMsg   = "Move the files to your desired location and run the installer from there."
        $pressMsg  = "Press any key to exit..."
    }

    Write-Host $noticeMsg
    Write-Host "  $AppRoot"
    Write-Host ""

    if ($Yes -or -not [Environment]::UserInteractive) {
        return
    }

    $reply = ""
    try {
        $reply = Read-Host $promptMsg
    } catch {
        $reply = "n"
    }
    if ([string]::IsNullOrWhiteSpace($reply) -or $reply.Trim() -match '^([Yy]|[Yy][Ee][Ss]|[Дд]|[Дд][Аа])$') {
        return
    }

    Write-Host ""
    Write-Host $moveMsg
    Write-Host $pressMsg -NoNewline
    try {
        $null = [System.Console]::ReadKey($true)
        Write-Host ""
    } catch {
        try { $null = Read-Host } catch {}
    }
    exit 0
}

function Confirm-OptionalAction([string]$Prompt) {
    if ($Yes) { return $true }
    if ([Environment]::UserInteractive) {
        try {
            $reply = Read-Host "$Prompt [Y/n]"
            return ([string]::IsNullOrWhiteSpace($reply) -or $reply -match '^[YyДд]')
        } catch {
            return $false
        }
    }
    return $false
}

function Get-LocalAppVersion([string]$AppRoot) {
    $initFile = Join-Path $AppRoot "src\just_photo_copier\__init__.py"
    if (-not (Test-Path $initFile)) { return $null }
    try {
        $content = Get-Content -Path $initFile -Raw -Encoding UTF8
        $m = [regex]::Match($content, '(?m)^__version__\s*=\s*"([^"]+)"')
        if ($m.Success) { return $m.Groups[1].Value.Trim() }
    } catch {}
    return $null
}

function Parse-VersionParts([string]$Raw) {
    if ([string]::IsNullOrWhiteSpace($Raw)) { return $null }
    $m = [regex]::Match($Raw.Trim(), '^[vV]?(\d+(?:\.\d+)*)')
    if (-not $m.Success) { return $null }
    return @($m.Groups[1].Value.Split('.') | ForEach-Object { [int]$_ })
}

function Compare-SemVer([string]$Candidate, [string]$Current) {
    $cParts = Parse-VersionParts $Candidate
    $curParts = Parse-VersionParts $Current
    if (-not $cParts -or -not $curParts) { return $false }
    $width = [Math]::Max($cParts.Count, $curParts.Count)
    for ($i = 0; $i -lt $width; $i++) {
        $cv = if ($i -lt $cParts.Count) { $cParts[$i] } else { 0 }
        $lv = if ($i -lt $curParts.Count) { $curParts[$i] } else { 0 }
        if ($cv -gt $lv) { return $true }
        if ($cv -lt $lv) { return $false }
    }
    return $false
}

function Test-DirtyGitRepo([string]$AppRoot) {
    if (-not (Test-Path (Join-Path $AppRoot ".git"))) { return $false }
    $gitCmd = Get-Command "git" -ErrorAction SilentlyContinue
    if (-not $gitCmd) { return $false }
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $out = & git -C $AppRoot status --porcelain 2>$null
        if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace(($out | Out-String))) {
            return $true
        }
    } catch {} finally {
        $ErrorActionPreference = $prevPref
    }
    return $false
}

function Get-LatestAppRelease([string]$CurrentVersion) {
    Enable-ModernTls
    $repoSlug = "KozlovEvgeny/just-photo-copier"
    $apiUrl = if ($env:JPC_UPDATE_API_URL) { $env:JPC_UPDATE_API_URL } else { "https://api.github.com/repos/$repoSlug/releases?per_page=20" }
    $headers = @{
        "Accept"     = "application/vnd.github+json"
        "User-Agent" = "Just-Photo-Copier/$CurrentVersion"
    }

    try {
        $resp = Invoke-WebRequest -Uri $apiUrl -Headers $headers -UseBasicParsing -TimeoutSec 6
        $items = $resp.Content | ConvertFrom-Json
        if ($items -isnot [System.Array]) { $items = @($items) }
        $best = $null
        foreach ($entry in $items) {
            if (-not $entry) { continue }
            if ($entry.draft -or $entry.prerelease) { continue }
            $tag = [string]$entry.tag_name
            $parts = Parse-VersionParts $tag
            if (-not $parts) { continue }
            $normVer = ($parts -join ".")
            if (-not $best -or (Compare-SemVer $normVer $best.Version)) {
                $zipUrl = if ($entry.zipball_url -and ([string]$entry.zipball_url -match '^http://(127\.0\.0\.1|localhost)')) {
                    [string]$entry.zipball_url
                } else {
                    "https://github.com/$repoSlug/archive/refs/tags/$([Uri]::EscapeDataString($tag)).zip"
                }
                $htmlUrl = if ($entry.html_url) { [string]$entry.html_url } else { "https://github.com/$repoSlug/releases/tag/$tag" }
                $best = @{
                    Tag     = $tag
                    Version = $normVer
                    HtmlUrl = $htmlUrl
                    ZipUrl  = $zipUrl
                }
            }
        }
        if ($best) { return $best }
    } catch {}

    if ($env:JPC_UPDATE_API_URL) {
        return $null
    }

    try {
        $atomUrl = "https://github.com/$repoSlug/releases.atom"
        $atomResp = Invoke-WebRequest -Uri $atomUrl -Headers @{ "User-Agent" = "Just-Photo-Copier/$CurrentVersion" } -UseBasicParsing -TimeoutSec 6
        [xml]$doc = $atomResp.Content
        $ns = New-Object System.Xml.XmlNamespaceManager($doc.NameTable)
        $ns.AddNamespace("a", "http://www.w3.org/2005/Atom")
        $entries = $doc.SelectNodes("//a:entry", $ns)
        $best = $null
        foreach ($ent in $entries) {
            $linkNode = $ent.SelectSingleNode("a:link", $ns)
            $href = if ($linkNode) { [string]$linkNode.GetAttribute("href") } else { "" }
            $tag = ""
            if ($href -match '/releases/tag/([^/?#]+)') {
                $tag = [Uri]::UnescapeDataString($Matches[1])
            }
            $parts = Parse-VersionParts $tag
            if (-not $parts) { continue }
            $normVer = ($parts -join ".")
            if (-not $best -or (Compare-SemVer $normVer $best.Version)) {
                $best = @{
                    Tag     = $tag
                    Version = $normVer
                    HtmlUrl = if ($href) { $href } else { "https://github.com/$repoSlug/releases/tag/$tag" }
                    ZipUrl  = "https://github.com/$repoSlug/archive/refs/tags/$([Uri]::EscapeDataString($tag)).zip"
                }
            }
        }
        return $best
    } catch {}

    return $null
}

function Install-AppReleaseUpdate([hashtable]$Release, [string]$AppRoot) {
    $preservedTop = @(".git", ".venv", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".idea", ".vscode", ".DS_Store", "__pycache__")
    $updWork = Join-Path $env:TEMP ("jpc-update-" + [Guid]::NewGuid().ToString("N"))
    try {
        New-Item -ItemType Directory -Force -Path $updWork | Out-Null
        $zipPath = Join-Path $updWork "release.zip"
        $extractDir = Join-Path $updWork "extracted"

        Write-Host (Select-Msg "Скачивание Just Photo Copier $($Release.Tag)..." "Downloading Just Photo Copier $($Release.Tag)...")
        Download-InstallerFile -Url $Release.ZipUrl -OutFile $zipPath -UserAgent "Just-Photo-Copier-Installer/1.0"

        $fs = [System.IO.File]::OpenRead($zipPath)
        try {
            $sig = New-Object byte[] 2
            $read = $fs.Read($sig, 0, 2)
            if ($read -lt 2 -or $sig[0] -ne 0x50 -or $sig[1] -ne 0x4B) {
                throw "Downloaded release archive is not a valid ZIP file."
            }
        } finally {
            $fs.Dispose()
        }

        Add-Type -AssemblyName System.IO.Compression.FileSystem
        New-Item -ItemType Directory -Force -Path $extractDir | Out-Null
        $extractFull = [System.IO.Path]::GetFullPath($extractDir)
        if (-not $extractFull.EndsWith([System.IO.Path]::DirectorySeparatorChar)) {
            $extractFull += [System.IO.Path]::DirectorySeparatorChar
        }

        $zipArchive = [System.IO.Compression.ZipFile]::OpenRead($zipPath)
        try {
            foreach ($entry in $zipArchive.Entries) {
                $normName = $entry.FullName.Replace('/', [System.IO.Path]::DirectorySeparatorChar)
                if ([string]::IsNullOrWhiteSpace($normName)) { continue }
                $destPath = [System.IO.Path]::GetFullPath((Join-Path $extractDir $normName))
                if (-not $destPath.StartsWith($extractFull, [System.StringComparison]::OrdinalIgnoreCase)) {
                    throw "Unsafe archive entry path: $($entry.FullName)"
                }
                if ($entry.FullName.EndsWith('/')) {
                    New-Item -ItemType Directory -Force -Path $destPath | Out-Null
                } else {
                    $parentDir = Split-Path -Parent $destPath
                    if ($parentDir) { New-Item -ItemType Directory -Force -Path $parentDir | Out-Null }
                    [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $destPath, $true)
                }
            }
        } finally {
            $zipArchive.Dispose()
        }

        $extractedRoot = $null
        if (Test-Path (Join-Path $extractDir "src\just_photo_copier\__init__.py")) {
            $extractedRoot = $extractDir
        } else {
            foreach ($sub in (Get-ChildItem -Path $extractDir -Directory)) {
                if (Test-Path (Join-Path $sub.FullName "src\just_photo_copier\__init__.py")) {
                    $extractedRoot = $sub.FullName
                    break
                }
            }
        }
        if (-not $extractedRoot) {
            throw "Downloaded archive does not contain src\just_photo_copier."
        }

        $rootPrefix = $extractedRoot.TrimEnd('\') + '\'
        $copiedPkgPy = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)

        foreach ($item in (Get-ChildItem -Path $extractedRoot -Recurse -File)) {
            $rel = $item.FullName.Substring($rootPrefix.Length)
            $topSeg = ($rel -split '[\\/]')[0]
            if ($preservedTop -contains $topSeg) { continue }
            $dst = Join-Path $AppRoot $rel
            $dstDir = Split-Path -Parent $dst
            if ($dstDir) { New-Item -ItemType Directory -Force -Path $dstDir | Out-Null }
            Copy-Item -Path $item.FullName -Destination $dst -Force
            if ($rel -like "src\just_photo_copier\*.py") {
                [void]$copiedPkgPy.Add($rel)
            }
        }

        $dstPkgDir = Join-Path $AppRoot "src\just_photo_copier"
        if (Test-Path $dstPkgDir) {
            $appPrefix = $AppRoot.TrimEnd('\') + '\'
            foreach ($oldPy in (Get-ChildItem -Path $dstPkgDir -Recurse -File -Filter "*.py")) {
                $oldRel = $oldPy.FullName.Substring($appPrefix.Length)
                if (-not $copiedPkgPy.Contains($oldRel)) {
                    Remove-Item -Path $oldPy.FullName -Force -ErrorAction SilentlyContinue
                }
            }
        }
    } finally {
        if (Test-Path $updWork) {
            Remove-Item -Recurse -Force $updWork -ErrorAction SilentlyContinue
        }
    }
}

function Test-MissingAppFiles([string]$AppRoot) {
    $required = @(
        (Join-Path $AppRoot "src\just_photo_copier\__init__.py"),
        (Join-Path $AppRoot "src\just_photo_copier\ui\camera-photo.png"),
        (Join-Path $AppRoot "run.bat")
    )
    foreach ($p in $required) {
        if (-not (Test-Path $p)) { return $true }
    }
    return $false
}

function Invoke-WebBootstrapIfMissing([string]$AppRoot) {
    if (-not (Test-MissingAppFiles $AppRoot)) { return }

    Write-Host (Select-Msg "В текущей папке отсутствуют необходимые локальные файлы Just Photo Copier." "Required local Just Photo Copier files were not found in the current directory.")
    if (-not (Confirm-OptionalAction (Select-Msg "Скачать архив последней версии с GitHub, распаковать в текущую папку и продолжить установку?" "Download the latest release archive from GitHub, extract into the current folder, and continue installation?"))) {
        Write-Host ""
        Write-Host (Select-Msg "Веб-установка отменена." "Web installation cancelled.")
        if ([Environment]::UserInteractive) {
            Write-Host (Select-Msg "Нажмите любую клавишу для завершения..." "Press any key to exit...") -NoNewline
            try {
                $null = [System.Console]::ReadKey($true)
                Write-Host ""
            } catch {
                try { $null = Read-Host } catch {}
            }
        }
        exit 0
    }

    $latest = Get-LatestAppRelease "0.0.0"
    if (-not $latest) {
        if ($env:JPC_UPDATE_API_URL) {
            throw (Select-Msg "Не удалось получить информацию о последнем релизе." "Failed to fetch latest release metadata.")
        }
        $latest = @{
            Tag     = "main"
            Version = "0.0.0"
            HtmlUrl = "https://github.com/KozlovEvgeny/just-photo-copier/releases"
            ZipUrl  = "https://github.com/KozlovEvgeny/just-photo-copier/archive/refs/heads/main.zip"
        }
    }

    Install-AppReleaseUpdate -Release $latest -AppRoot $AppRoot
    Write-Host (Select-Msg "Файлы Just Photo Copier ($($latest.Tag)) загружены и распакованы. Перезапуск установщика..." "Downloaded and extracted Just Photo Copier ($($latest.Tag)). Restarting installer...")
    $relaunchArgs = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $AppRoot "install.ps1"), "-SkipUpdateCheck", "-SkipLocationConfirm")
    if ($Yes) { $relaunchArgs += "-Yes" }
    if ($SkipDeps) { $relaunchArgs += "-SkipDeps" }
    & powershell.exe @relaunchArgs
    exit $LASTEXITCODE
}

function Invoke-InstallerUpdateCheck([string]$AppRoot) {
    if ($SkipUpdateCheck -or $env:JPC_SKIP_UPDATE_CHECK -eq "1") { return }
    $localVer = Get-LocalAppVersion $AppRoot
    if (-not $localVer) { return }

    $latest = Get-LatestAppRelease $localVer
    if (-not $latest) { return }
    if (-not (Compare-SemVer $latest.Version $localVer)) { return }

    if (Test-DirtyGitRepo $AppRoot) {
        Write-Warning (Select-Msg "Доступна новая версия ($($latest.Tag), текущая: $localVer), но в этой папке есть незакоммиченные изменения Git. Автообновление пропущено." "A newer version ($($latest.Tag)) is available (current: $localVer), but this folder is a Git repository with uncommitted changes. Skipping automatic update.")
        return
    }

    Write-Host (Select-Msg "Доступна новая версия Just Photo Copier: $($latest.Tag) (текущая: $localVer)" "A newer version of Just Photo Copier is available: $($latest.Tag) (current: $localVer)")
    if ($latest.HtmlUrl) {
        Write-Host (Select-Msg "Страница релиза: $($latest.HtmlUrl)" "Release page: $($latest.HtmlUrl)")
    }

    if (-not (Confirm-OptionalAction (Select-Msg "Скачать и установить последнюю версию ($($latest.Tag)) сейчас?" "Download and install the latest version ($($latest.Tag)) now?"))) {
        Write-Host (Select-Msg "Продолжается установка текущей версии ($localVer)..." "Continuing installation of current version ($localVer)...")
        return
    }

    try {
        Install-AppReleaseUpdate -Release $latest -AppRoot $AppRoot
    } catch {
        Write-Warning (Select-Msg "Не удалось автоматически обновиться до $($latest.Tag) ($($_.Exception.Message)). Продолжается установка текущей версии." "Automatic update to $($latest.Tag) failed ($($_.Exception.Message)). Continuing with current version.")
        return
    }

    Write-Host (Select-Msg "Just Photo Copier обновлён до $($latest.Tag). Перезапуск установщика..." "Updated Just Photo Copier to $($latest.Tag). Restarting installer...")
    $relaunchArgs = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $AppRoot "install.ps1"), "-SkipUpdateCheck", "-SkipLocationConfirm")
    if ($Yes) { $relaunchArgs += "-Yes" }
    if ($SkipDeps) { $relaunchArgs += "-SkipDeps" }
    & powershell.exe @relaunchArgs
    exit $LASTEXITCODE
}

Confirm-InstallLocation -AppRoot $RootDir
Refresh-EnvPath
Invoke-WebBootstrapIfMissing -AppRoot $RootDir
Invoke-InstallerUpdateCheck -AppRoot $RootDir

if (-not $SkipDeps) {
    $tempWorkDir = Join-Path $env:TEMP ("jpc-setup-" + [Guid]::NewGuid().ToString("N"))
    $downloadedTemp = $false
    try {
        $py = Resolve-Python
        $winget = Get-Command "winget" -ErrorAction SilentlyContinue

        if (-not $py) {
            Write-Host (Select-Msg "Отсутствует обязательный компонент: Python 3.11+ (с Tkinter)." "Missing required component: Python 3.11+ (with Tkinter).")
            if (Confirm-Action (Select-Msg "Скачать и установить последнюю стабильную версию Python с python.org?" "Download and install the latest stable Python from python.org?") "https://www.python.org/downloads/windows/") {
                New-Item -ItemType Directory -Force -Path $tempWorkDir | Out-Null
                $downloadedTemp = $true
                try {
                    Install-LatestPython -WorkDir $tempWorkDir
                    $py = Resolve-Python
                } catch {
                    if ($winget) {
                        Write-Warning (Select-Msg "Прямая загрузка/установка Python не удалась ($($_.Exception.Message)). Пробуем winget..." "Direct Python download/install failed ($($_.Exception.Message)). Trying winget...")
                        Invoke-Native { & winget install -e --id Python.Python.3.13 --accept-source-agreements --accept-package-agreements } | Out-Null
                        Refresh-EnvPath
                        $py = Resolve-Python
                    } else {
                        throw
                    }
                }
            }
            if (-not $py) { throw (Select-Msg "Требуется Python 3.11+. Установите Python с https://www.python.org/downloads/windows/ (отметьте tcl/tk и PATH) и запустите install.bat снова." "Python 3.11+ is required. Install Python from https://www.python.org/downloads/windows/ (check tcl/tk and PATH) and re-run install.bat.") }
        }

        $tkCode = Invoke-NativeQuiet {
            if ($py -eq "py -3") { & py -3 -c "import tkinter" } else { & $py -c "import tkinter" }
        }
        if ($tkCode -ne 0) {
            Write-Host (Select-Msg "В текущей установке Python отсутствует Tkinter." "Tkinter is missing in your current Python installation.")
            if (Confirm-Action (Select-Msg "Скачать и установить последнюю стабильную версию Python (с tcl/tk)?" "Download and install the latest stable Python (with tcl/tk)?") "https://www.python.org/downloads/windows/") {
                New-Item -ItemType Directory -Force -Path $tempWorkDir | Out-Null
                $downloadedTemp = $true
                Install-LatestPython -WorkDir $tempWorkDir
                $py = Resolve-Python $true
                if ($py) {
                    $tkCode = 0
                }
            }
            if ($tkCode -ne 0) {
                throw (Select-Msg "В вашей установке Python отсутствует Tkinter. Переустановите Python с отмеченным пунктом 'tcl/tk and IDLE'." "Tkinter is missing in your Python installation. Reinstall Python with 'tcl/tk and IDLE' selected.")
            }
        }

        $exiftool = Find-ExifTool
        if (-not $exiftool) {
            Write-Host (Select-Msg "Отсутствует обязательный/рекомендуемый компонент: ExifTool." "Missing recommended/required component: ExifTool.")
            if (Confirm-Action (Select-Msg "Скачать и установить последнюю стабильную версию ExifTool с exiftool.org?" "Download and install the latest stable ExifTool from exiftool.org?") "https://exiftool.org/") {
                New-Item -ItemType Directory -Force -Path $tempWorkDir | Out-Null
                $downloadedTemp = $true
                try {
                    Install-LatestExifTool -WorkDir $tempWorkDir
                    $exiftool = Find-ExifTool
                } catch {
                    if ($winget) {
                        Write-Warning (Select-Msg "Прямая загрузка/установка ExifTool не удалась ($($_.Exception.Message)). Пробуем winget..." "Direct ExifTool download/install failed ($($_.Exception.Message)). Trying winget...")
                        Invoke-Native { & winget install -e --id OliverBetz.ExifTool --accept-source-agreements --accept-package-agreements } | Out-Null
                        Refresh-EnvPath
                        $exiftool = Find-ExifTool
                    } else {
                        throw
                    }
                }
            } else {
                Write-Warning (Select-Msg "Установка ExifTool пропущена. Установите ExifTool с https://exiftool.org/ и добавьте в PATH." "ExifTool installation skipped. Install ExifTool from https://exiftool.org/ and add it to PATH.")
            }
        } else {
            Write-Host (Select-Msg "Найден ExifTool: $exiftool" "Found ExifTool: $exiftool")
        }

        $venvPy = Join-Path $VenvDir "Scripts\python.exe"

        $needVenv = $true
        if ((Test-Path $venvPy) -and (Test-Pillow $venvPy)) {
            $needVenv = $false
        }

        if ($needVenv) {
            if (-not (Test-Path $venvPy)) {
                Write-Host (Select-Msg "Создание виртуального окружения Python (.venv)..." "Creating Python virtual environment (.venv)...")
                $venvCode = Invoke-Py $py @("-m", "venv", $VenvDir)
                if ($venvCode -ne 0) { throw (Select-Msg "Не удалось создать .venv" "Failed to create .venv") }
            }
            Write-Host (Select-Msg "Установка Pillow>=10.0 в .venv..." "Installing Pillow>=10.0 into .venv...")
            Invoke-NativeQuiet { & $venvPy -m pip install --upgrade pip } | Out-Null
            $pipCode = Invoke-Native { & $venvPy -m pip install "Pillow>=10.0" }
            if ($pipCode -ne 0) { throw (Select-Msg "Не удалось установить Pillow в .venv" "Failed to install Pillow in .venv") }
        }

        $sitePackages = Join-Path $VenvDir "Lib\site-packages"
        if (Test-Path $sitePackages) {
            $pthFile = Join-Path $sitePackages "just-photo-copier.pth"
            $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
            [System.IO.File]::WriteAllText($pthFile, $SrcDir + [Environment]::NewLine, $utf8NoBom)
        }
    } finally {
        if (Test-Path $tempWorkDir) {
            Remove-Item -Recurse -Force $tempWorkDir -ErrorAction SilentlyContinue
            if ($downloadedTemp) {
                Write-Host (Select-Msg "Временные файлы установщика удалены." "Cleaned up temporary downloaded installer files.")
            }
        }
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
    $convScript = "from PIL import Image; Image.open(r'$IconPng').convert('RGBA').save(r'$IconIco', format='ICO', bitmap_format='bmp', sizes=[(64,64),(48,48),(32,32),(16,16)])"
    $icoCode = Invoke-NativeQuiet {
        if ($targetPy -eq "py -3") { & py -3 -c $convScript } else { & $targetPy -c $convScript }
    }
    if ($icoCode -ne 0) {
        Write-Warning (Select-Msg "Не удалось создать значок .ico (возможно, не установлен Pillow)." "Could not generate .ico icon (Pillow may be missing).")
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
    Write-Host (Select-Msg "Создан ярлык: $shortcutPath" "Created shortcut: $shortcutPath")
}

try {
    Add-Type -Namespace Win32 -Name ShellNotify -MemberDefinition @'
        [System.Runtime.InteropServices.DllImport("shell32.dll")]
        public static extern void SHChangeNotify(int wEventId, uint uFlags, System.IntPtr dwItem1, System.IntPtr dwItem2);
'@ -ErrorAction SilentlyContinue
    [Win32.ShellNotify]::SHChangeNotify(0x08000000, 0x0000, [IntPtr]::Zero, [IntPtr]::Zero)
} catch {}

Write-Host (Select-Msg "Установка завершена!" "Installation complete!")
