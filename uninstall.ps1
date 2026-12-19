$ErrorActionPreference = "Stop"

$startMenuShortcut = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Just Photo Copier.lnk"
$desktopShortcut = Join-Path ([Environment]::GetFolderPath("Desktop")) "Just Photo Copier.lnk"

foreach ($path in @($startMenuShortcut, $desktopShortcut)) {
    if (Test-Path $path) {
        Remove-Item -Force $path
        Write-Host "Removed shortcut: $path"
    } else {
        Write-Host "Shortcut not found (already uninstalled): $path"
    }
}
