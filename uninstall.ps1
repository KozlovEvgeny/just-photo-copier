$ErrorActionPreference = "Stop"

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

$startMenuShortcut = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Just Photo Copier.lnk"
$desktopShortcut = Join-Path ([Environment]::GetFolderPath("Desktop")) "Just Photo Copier.lnk"

foreach ($path in @($startMenuShortcut, $desktopShortcut)) {
    if (Test-Path $path) {
        Remove-Item -Force $path
        Write-Host (Select-Msg "Удалён ярлык: $path" "Removed shortcut: $path")
    } else {
        Write-Host (Select-Msg "Ярлык не найден (уже удалён): $path" "Shortcut not found (already uninstalled): $path")
    }
}

Write-Host (Select-Msg "Удаление ярлыков завершено. Ваши настройки и история импорта сохранены." "Uninstall complete. Your settings and import history were preserved.")
