# Just Photo Copier

Lightweight GUI photo, RAW, and video importer inspired by **Rapid Photo Downloader**, built on **Python + Tkinter + Pillow + ExifTool**.

## Features

- **Cross-Platform (Linux, Windows & macOS)**: Automatically adapts device discovery, filesystem path sanitization (including Windows reserved device names and read-only card attributes), native file manager opening (`xdg-open` / Explorer / Finder), and platform config/data/cache locations.
- **Devices & Cameras**:
  - **Linux**: SD cards and USB drives (`lsblk` / `/proc/mounts` + one-click mounting via `udisksctl`), MTP/PTP/AFC phones & cameras via GVFS (`/run/user/$UID/gvfs` + one-click mounting via `gio mount`, synced with desktop file managers) and `gphoto2` CLI (automatically hiding duplicate `gphoto2` entries for USB devices managed by GVFS).
  - **Windows**: Removable SD cards / USB readers, non-system DCIM drives, and MTP/PTP phones & cameras via Windows Portable Devices (`WPD` / `Shell.Application`).
  - **macOS**: Mounted memory cards and camera volumes under `/Volumes` (plus optional `gphoto2` CLI).
  - If a connected phone's storage is locked or not switched to USB **File transfer (MTP)** mode, the app notifies you and shows a clear reminder in the empty state.
  - Plus browsing any local folder on all platforms (with right-click context menu on recent folders in the left sidebar to remove individual entries or clear folder history). Under **Settings → Import Rules**, you can toggle **Include subfolders (for local folders)** (off by default; rescans open local folders immediately without affecting cards/cameras). By default, memory cards and cameras scan camera directories (`DCIM`, `PRIVATE/M4ROOT`, `PRIVATE/AVCHD`, `MP_ROOT`) while ignoring OS/hidden folders (`.Trash`, `$RECYCLE.BIN`, `System Volume Information`, `__MACOSX`, `.Spotlight-V100`, etc.).
- **Supported Formats**: JPEG, PNG, HEIC, TIFF, WebP, RAW (`CR2`, `CR3`, `NEF`, `ARW`, `RAF`, `DNG`, `ORF`, `RW2`, etc.), and videos (`MP4`, `MOV`, `MTS`, `MKV`, `AVI`, etc.).
- **RAW + JPEG Pairing**: Groups `IMG_1234.CR3` + `IMG_1234.JPG` into a single `RAW+JPG` card and renames both files consistently on import.
- **EXIF Sorting, Custom Presets, Labels & Burst Numbers**: Reads metadata via persistent `exiftool -stay_open`, supports flexible subfolder & filename templates (date, camera make/model, short camera name `{cam}`, lens, ISO, aperture, shutter speed, original shot & burst number `{num}`, EXIF shutter count `{shutter_count}`, custom promptable `{label}` with autocomplete history), multiple user-defined custom subfolder & filename presets (create, rename *Custom* or saved presets, and delete directly in **Settings → Naming & Templates**, persisted in config & JSON backups), an interactive `{…}` EXIF tag picker, and live path previews.
- **Modern UI, HiDPI & Smart Tooltips**: Custom anti-aliased Pillow-rendered controls (accent icon buttons, pill toggle switches, filter chips with counters, modern search bar with live debounced filtering and clear button) using native OS fonts with automatic `tk.PhotoImage` PNG fallback when `PIL.ImageTk` is absent; full-bleed unobstructed thumbnail cards (zero inner margins around previews, no overlay checkbox, border/fill selection highlight, and a crisp vector icon strip below each thumbnail for media type — Photo, RAW, RAW+JPG pair, Video — and status icons for Downloaded, Missing, and Copy error with hover tooltips); top-bar **Mark downloaded** / **Unmark** / **Import** buttons and **Help (`?`)** icon alongside the source path pill; vertically aligned **Sort** (`↑↓` + Settings gear icon) and **Select** (`All files` / `New files` / `Missing files` / `Failed files` / `Clear selection`, auto-selecting new files and resetting stale filters on new sources) dropdowns plus collapsible **Filters** drawer (media type, status, format, camera model, date range with quick presets, min size); viewport-virtualized lazy thumbnail grid (handles thousands of files without freezing or hitting Windows widget limits), asynchronous thumbnail decoding with disk cache (`~/.cache/just-photo-copier/thumbs`) and cache stats/clearing in Settings, Windows DPI-awareness, native BMP/DIB taskbar icon support, and Linux X11 HiDPI UI scaling (`125%`–`300%`); cross-platform layout-independent selection shortcuts (`Ctrl`/`Shift` click, `Space`, `Ctrl+A` / `Ctrl+Shift+A` and `Cmd` on macOS); six themes (**Light Blue**, neutral **Light Gray**, warm **Light Orange**, **Dark Blue**, neutral **Dark Gray**, and warm **Dark Orange**) switchable via a 3×2 preview-card grid in Settings; unified global bottom status bar split at the sidebar divider (app version on the left, `Selected` count aligned to the divider, right-aligned shortcut hints / focused file summary & destination preview, swapping to a two-row full-width progress bar + Cancel during scanning/importing); screen-clamped smart hover tooltips (`840 ms` delay, single-active-tooltip tracking) across all interactive controls; persistent window/folder-chooser/divider geometry; and a left-sidebar **Destination Folder** card with uniform-sized `Photos` / `Videos` badges and aligned paths that expand dynamically as the sidebar widens, with quick open, copy, and editable/pasteable destination fields in Settings.
- **Fast Parallel Import, Duplicate Protection & Integrity Verification**: Parallel local/SD-card copying (`ThreadPoolExecutor` with up to 4 workers, cached directory creation, 1 MiB I/O buffers, fast timestamp preservation, and batched SQLite writes) plus sequential MTP/PTP camera transfer, fast hashing (`BLAKE2b`) + SQLite import history (`~/.local/share/just-photo-copier/history.db`, automatically replacing stale entries on re-import/re-mark), crossed-checkbox *Missing* warning icon with *Missing* filter chip & selection mode when a downloaded file is absent at its recorded destination path, atomic copy via temporary `.part` files with post-copy integrity verification (configurable in **Settings → Import Rules**), red alert error icons and *Failed* filter/selection for one-click retry, compact accent icon buttons (`Import` + checked/empty checkbox) alongside **Import** and thumbnail right-click *Mark downloaded* / *Unmark* actions, and direct confirmation prompts whenever an import selection includes already-downloaded files.
- **Built-in Self-Update, Version History & User Guide**: Automatic startup check for newer GitHub Releases (enabled by default, toggleable in **Settings → About**), **Version history** button to inspect changelogs up to the installed version, plus a **Check for updates** button showing GitHub-formatted multi-release changelogs, an **Update Now** button to download and install the latest release ZIP archive in-place (works without `git`, preserves settings, import history, thumbnail cache, and `.venv`, refuses to overwrite uncommitted `.git` edits, and restarts cleanly) alongside a Releases link and built-in **Help (`F1`)** in all supported languages.
- **Multilingual Interface & Settings Backup**: Built-in translations for **English** (default for new installations), **French**, **German**, **Italian**, **Spanish**, and **Russian**, plus JSON settings export, import, and reset.

## Supported Languages & Switching Locale

Just Photo Copier starts in **English (`en`)** on fresh installations and includes full translations for:

- **English** (`en`) — *default*
- **Français** (`fr`)
- **Deutsch** (`de`)
- **Italiano** (`it`)
- **Español** (`es`)
- **Русский** (`ru`)

To change the interface language:

1. Open **Settings** → **Appearance**.
2. Choose your preferred language in the **Language** dropdown.
3. Restart Just Photo Copier when prompted so the new language takes effect across the entire UI.

## Requirements & Installation

Just Photo Copier requires an **up-to-date installation** of:

- **Python 3.11+** with **Tkinter** (`python3-tk` on Linux, `python-tk` on macOS Homebrew; on Windows, check **Add Python to PATH** and **tcl/tk and IDLE** in the Python installer)
- **ExifTool** (keep it updated for accurate EXIF, RAW, and HEIC metadata from modern cameras; on Windows, install via `winget` or download from <https://exiftool.org/> and place it in `C:\Program Files\exiftool` or on `PATH` — both `exiftool.exe` and `exiftool(-k).exe` are detected automatically)
- **Pillow >= 10.0** (installed automatically into `.venv` by the installer script)

See [INSTALL.md](INSTALL.md) for step-by-step installation instructions, optional packages (`udisks2`, `gphoto2`, `ffmpegthumbnailer` / `ffmpeg`), virtual environment setup, and desktop integration.

## Quick Start

Linux / macOS:

```bash
./run.sh
# or open a specific folder immediately:
./run.sh /path/to/DCIM
```

Windows:

```bat
run.bat
```

## Automated Setup & Desktop Integration

### Clean Web Installation (Single Script)

You can install Just Photo Copier without manually downloading or cloning the repository — just download the single installer script into your desired target folder and run it:

- **Linux / macOS**:
  ```bash
  mkdir -p ~/Apps/just-photo-copier && cd ~/Apps/just-photo-copier
  curl -fsSLO https://raw.githubusercontent.com/KozlovEvgeny/just-photo-copier/main/install.sh
  chmod +x install.sh && ./install.sh
  ```
- **Windows**: Download [`install.bat`](https://raw.githubusercontent.com/KozlovEvgeny/just-photo-copier/main/install.bat) into your desired folder and double-click it (no Git or Python required beforehand).

The installer confirms the target folder, notifies you that local program files are missing, asks permission to download the latest GitHub release archive, extracts it into the current folder, and automatically restarts the updated installer to finish setup.

### Local / Full Archive Setup

Run the installer script for your OS to verify/install the minimum required dependencies (`Python 3.11+`, `Tkinter`, `ExifTool`, and `Pillow>=10.0` via `.venv` if needed) and register desktop integration. At startup, the installer confirms registering the app to run from its current directory (showing the exact path and exiting cleanly on decline so you can move the folder first, automatically localized in Russian/English based on OS locale), then when online checks GitHub Releases, notifies you if a newer version exists, and asks whether to download and install the latest release right away (preserving `.venv`, blocking overwrite of dirty `.git` checkouts, and automatically restarting the updated installer):

- **Linux**: `./install.sh` (updates `Exec=`/`Icon=` in `just-photo-copier.desktop` and registers it in `$HOME/.local/share/applications/` with `MimeType=x-content/image-dcf`).
- **macOS**: `./install.sh` (installs missing dependencies via Homebrew if available and creates `~/Applications/Just Photo Copier.app`).
- **Windows**: `install.bat` or `powershell -ExecutionPolicy Bypass -File install.ps1` (confirms the current install path, checks for newer app releases via native PowerShell even before Python is installed, offers to download and install the latest stable Python from python.org and ExifTool from exiftool.org when missing, cleans up temporary downloaded files automatically, configures `.venv`, generates `.ico`, and creates Start Menu & Desktop shortcuts; also works from Git Bash via `./install.sh`).

Pass `--yes` (`-Yes` on PowerShell) for unattended installation, `--skip-update-check` (`-SkipUpdateCheck`) to skip the online release check, or `--skip-location-confirm` (`-SkipLocationConfirm`) to skip the initial path confirmation prompt.

To unregister the desktop launcher/shortcuts cleanly:

```bash
# Linux / macOS:
./uninstall.sh

# Windows:
uninstall.bat
```

## Running Tests

```bash
pytest -v
```

## Authors & Contributors

- **Author:** Evgeny Kozlov (<evgeny.kozlov.mailbox@gmail.com>)
- **Co-author:** Anton Kozlov ([@Steklish](https://github.com/Steklish), <anton.kozlov.mailbox@gmail.com>) — modern UI redesign, custom anti-aliased controls, search/filter drawer, and Windows testing

## License

Copyright (C) 2026 Evgeny Kozlov

This project is licensed under the **GNU General Public License v3.0 or later (GPL-3.0-or-later)** — see the [LICENSE](LICENSE) file for details.
