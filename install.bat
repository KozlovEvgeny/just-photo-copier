@echo off
setlocal EnableDelayedExpansion
(
if exist "%~dp0install.ps1" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
    set "EC=!ERRORLEVEL!"
) else (
    set "JPC_BAT=%~f0"
    set "JPC_ROOT=%~dp0"
    set "JPC_ARGS=%*"
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$raw=[System.IO.File]::ReadAllText($env:JPC_BAT,[System.Text.Encoding]::UTF8); $m='#===POWERSHELL_BOOTSTRAP==='; $i=$raw.IndexOf($m); if($i -lt 0){throw 'Bootstrap payload missing'}; & ([scriptblock]::Create($raw.Substring($i+$m.Length)))"
    set "EC=!ERRORLEVEL!"
    if "!EC!"=="10" if exist "%~dp0install.ps1" (
        powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -SkipUpdateCheck -SkipLocationConfirm %*
        set "EC=!ERRORLEVEL!"
    )
)
if not "!EC!"=="0" (
    echo.
    echo Installer exited with error code !EC!.
    pause
)
exit /b !EC!
)

#===POWERSHELL_BOOTSTRAP===
$ErrorActionPreference = "Stop"
$AppRoot = ($env:JPC_ROOT).TrimEnd('\')
$OrigArgs = if ($env:JPC_ARGS) { $env:JPC_ARGS -split '\s+' } else { @() }

$Yes = $false
$SkipLocationConfirm = $false
foreach ($a in $OrigArgs) {
    if ($a -match '^(-[Yy]es|--yes|-y)$') { $Yes = $true }
    if ($a -match '^(-SkipLocationConfirm|--skip-location-confirm)$') { $SkipLocationConfirm = $true }
}

function Test-RuLocale {
    try {
        if ([System.Globalization.CultureInfo]::CurrentUICulture.TwoLetterISOLanguageName -ieq "ru") { return $true }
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

function Wait-KeyAndExit([string]$Message) {
    Write-Host ""
    Write-Host $Message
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

function Confirm-YesNo([string]$Prompt) {
    if ($Yes) { return $true }
    if (-not [Environment]::UserInteractive) { return $false }
    try {
        $reply = Read-Host "$Prompt [Y/n]"
        return ([string]::IsNullOrWhiteSpace($reply) -or $reply.Trim() -match '^([Yy]|[Yy][Ee][Ss]|[Дд]|[Дд][Аа])$')
    } catch {
        return $false
    }
}

if (-not $SkipLocationConfirm) {
    Write-Host (Select-Msg "Сейчас будет произведена регистрация Just Photo Copier в системе для запуска из текущего расположения:" "Just Photo Copier will be registered in the system to run from the current location:")
    Write-Host "  $AppRoot"
    Write-Host ""
    if (-not (Confirm-YesNo (Select-Msg "Продолжить установку из этого расположения?" "Continue installation from this location?"))) {
        Wait-KeyAndExit (Select-Msg "Переместите файлы в желаемое расположение и запустите установку оттуда." "Move the files to your desired location and run the installer from there.")
    }
}

Write-Host (Select-Msg "В текущей папке отсутствуют необходимые локальные файлы Just Photo Copier." "Required local Just Photo Copier files were not found in the current directory.")
if (-not (Confirm-YesNo (Select-Msg "Скачать архив последней версии с GitHub, распаковать в текущую папку и продолжить установку?" "Download the latest release archive from GitHub, extract into the current folder, and continue installation?"))) {
    Wait-KeyAndExit (Select-Msg "Веб-установка отменена." "Web installation cancelled.")
}

try {
    $proto = [Net.SecurityProtocolType]::Tls12
    if ([Enum]::IsDefined([Net.SecurityProtocolType], "Tls13")) {
        $proto = $proto -bor [Net.SecurityProtocolType]::Tls13
    }
    [Net.ServicePointManager]::SecurityProtocol = $proto
} catch {}

$repoSlug = "KozlovEvgeny/just-photo-copier"
$apiUrl = if ($env:JPC_UPDATE_API_URL) { $env:JPC_UPDATE_API_URL } else { "https://api.github.com/repos/$repoSlug/releases?per_page=20" }
$tag = $null
$zipUrl = $null

try {
    $resp = Invoke-WebRequest -Uri $apiUrl -Headers @{ "Accept" = "application/vnd.github+json"; "User-Agent" = "Just-Photo-Copier-Installer/1.0" } -UseBasicParsing -TimeoutSec 10
    $items = $resp.Content | ConvertFrom-Json
    if ($items -isnot [System.Array]) { $items = @($items) }
    foreach ($entry in $items) {
        if (-not $entry -or $entry.draft -or $entry.prerelease) { continue }
        $t = [string]$entry.tag_name
        if ($t -match '^[vV]?\d+(?:\.\d+)*') {
            $tag = $t
            if ($entry.zipball_url -and ([string]$entry.zipball_url -match '^http://(127\.0\.0\.1|localhost)')) {
                $zipUrl = [string]$entry.zipball_url
            } else {
                $zipUrl = "https://github.com/$repoSlug/archive/refs/tags/$([Uri]::EscapeDataString($t)).zip"
            }
            break
        }
    }
} catch {}

if (-not $zipUrl -and -not $env:JPC_UPDATE_API_URL) {
    try {
        $atomResp = Invoke-WebRequest -Uri "https://github.com/$repoSlug/releases.atom" -Headers @{ "User-Agent" = "Just-Photo-Copier-Installer/1.0" } -UseBasicParsing -TimeoutSec 10
        [xml]$doc = $atomResp.Content
        $ns = New-Object System.Xml.XmlNamespaceManager($doc.NameTable)
        $ns.AddNamespace("a", "http://www.w3.org/2005/Atom")
        foreach ($ent in $doc.SelectNodes("//a:entry", $ns)) {
            $href = [string]$ent.SelectSingleNode("a:link", $ns).GetAttribute("href")
            if ($href -match '/releases/tag/([^/?#]+)') {
                $tag = [Uri]::UnescapeDataString($Matches[1])
                $zipUrl = "https://github.com/$repoSlug/archive/refs/tags/$([Uri]::EscapeDataString($tag)).zip"
                break
            }
        }
    } catch {}
}

if (-not $zipUrl) {
    if ($env:JPC_UPDATE_API_URL) {
        throw (Select-Msg "Не удалось получить ссылку на архив релиза." "Failed to resolve release archive URL.")
    }
    $tag = "main"
    $zipUrl = "https://github.com/$repoSlug/archive/refs/heads/main.zip"
}

$updWork = Join-Path $env:TEMP ("jpc-webinstall-" + [Guid]::NewGuid().ToString("N"))
$preservedTop = @(".git", ".venv", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".idea", ".vscode", ".DS_Store", "__pycache__")
try {
    New-Item -ItemType Directory -Force -Path $updWork | Out-Null
    $zipPath = Join-Path $updWork "release.zip"
    $extractDir = Join-Path $updWork "extracted"

    Write-Host (Select-Msg "Скачивание Just Photo Copier ($tag)..." "Downloading Just Photo Copier ($tag)...")
    Invoke-WebRequest -Uri $zipUrl -OutFile $zipPath -Headers @{ "User-Agent" = "Just-Photo-Copier-Installer/1.0" } -UseBasicParsing -TimeoutSec 180

    $fs = [System.IO.File]::OpenRead($zipPath)
    try {
        $sig = New-Object byte[] 2
        if ($fs.Read($sig, 0, 2) -lt 2 -or $sig[0] -ne 0x50 -or $sig[1] -ne 0x4B) {
            throw (Select-Msg "Скачанный файл не является корректным ZIP-архивом." "Downloaded file is not a valid ZIP archive.")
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
        throw (Select-Msg "В скачанном архиве не найдена папка src\just_photo_copier." "Downloaded archive does not contain src\just_photo_copier.")
    }

    $rootPrefix = $extractedRoot.TrimEnd('\') + '\'
    foreach ($item in (Get-ChildItem -Path $extractedRoot -Recurse -File)) {
        $rel = $item.FullName.Substring($rootPrefix.Length)
        $topSeg = ($rel -split '[\\/]')[0]
        if ($preservedTop -contains $topSeg) { continue }
        $dst = Join-Path $AppRoot $rel
        $dstDir = Split-Path -Parent $dst
        if ($dstDir) { New-Item -ItemType Directory -Force -Path $dstDir | Out-Null }
        Copy-Item -Path $item.FullName -Destination $dst -Force
    }
} finally {
    if (Test-Path $updWork) {
        Remove-Item -Recurse -Force $updWork -ErrorAction SilentlyContinue
    }
}

Write-Host (Select-Msg "Файлы Just Photo Copier ($tag) распакованы. Запуск установки..." "Extracted Just Photo Copier ($tag). Starting installation...")
exit 10
