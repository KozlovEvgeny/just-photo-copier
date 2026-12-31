# Installation Guide — Just Photo Copier

This guide walks new users through installing **Just Photo Copier** on **Linux**, **macOS**, or **Windows**, setting up required utilities, and integrating the app into your desktop environment.

---

## 1. Requirements

Just Photo Copier relies on system-installed **Python** and **ExifTool** — make sure both are **up-to-date** so modern cameras, RAW formats, and Windows/macOS integrations work properly:

### Required
- **Up-to-date Python 3.11+**
  - **Linux**: `python3` and `python3-venv` from your distribution packages
  - **macOS**: latest `python` via Homebrew (`brew install python python-tk`) or official macOS installer
  - **Windows**: latest Python from <https://www.python.org/> (or `winget`) — make sure **Add Python to PATH**, the `py` launcher, and **`tcl/tk and IDLE`** are enabled during installation
- **Tkinter** (`python3-tk` on Linux, `python-tk` on macOS Homebrew, `tcl/tk and IDLE` in the Windows Python installer)
- **Pillow >= 10.0** (installed automatically into `.venv` by the installer if missing)
- **Up-to-date ExifTool** (`exiftool` CLI from <https://exiftool.org/> or your OS package manager — essential for fast batch EXIF reading, MakerNotes/shutter count tags, and RAW/HEIC thumbnails on recent cameras)
  - On **Windows**, install via `winget` or extract the official Windows package to `C:\Program Files\exiftool` (or any directory in `PATH`; both `exiftool.exe` and `exiftool(-k).exe` are detected automatically)

### Optional (Recommended)
- **Linux**: `udisks2` (`udisksctl` for one-click mounting), `gphoto2` (direct PTP/MTP camera access), `ffmpegthumbnailer` (video thumbnails)
- **macOS / Windows**: `ffmpeg` / `ffmpegthumbnailer` (optional video thumbnails); on macOS, optional `gphoto2` via Homebrew

---

## 2. Clean Web Installation (Single Script — Recommended)

You do **not** need `git` or a manually downloaded source archive. Place only the installer script in the folder where you want Just Photo Copier to live, and run it:

### Linux / macOS
```bash
mkdir -p ~/Apps/just-photo-copier && cd ~/Apps/just-photo-copier
curl -fsSLO https://raw.githubusercontent.com/KozlovEvgeny/just-photo-copier/main/install.sh
chmod +x install.sh
./install.sh        # or ./install.sh --yes
```

### Windows
1. Create your desired folder (for example `C:\Apps\just-photo-copier`).
2. Download [`install.bat`](https://raw.githubusercontent.com/KozlovEvgeny/just-photo-copier/main/install.bat) into that folder and double-click it (works on a fresh Windows PC without Git or Python).

How web installation works on all systems:
1. Confirms that Just Photo Copier will be registered from the current folder (on decline, reminds you to move the file to your preferred location and exits cleanly).
2. Detects that local program files are missing, notifies you, and asks permission to download the latest GitHub release archive.
3. Downloads and safely extracts the latest release into the current folder (with zip-slip checks and automatic cleanup of temporary files), then restarts the freshly extracted installer to configure dependencies and desktop shortcuts.
4. All installer and uninstaller prompts automatically switch between Russian and English based on your OS locale.

---

## 3. Installation from Git Clone or Downloaded Archive

### Linux
```bash
git clone https://github.com/KozlovEvgeny/just-photo-copier.git
cd just-photo-copier
chmod +x install.sh uninstall.sh
./install.sh        # or ./install.sh --yes
```

What `install.sh` does on Linux:
1. Displays the current installation path and asks for confirmation to register the app from this location (on decline, instructs you to move the files first and exits cleanly; messages automatically adapt to Russian or English based on your OS locale; pass `--skip-location-confirm` or `--yes` to skip).
2. When online, checks GitHub Releases for a newer version, notifies you, and asks whether to download and install the latest release before continuing (preserving `.venv`, skipping dirty `.git` checkouts, and automatically restarting the updated installer; pass `--skip-update-check` to skip).
3. Checks `python3`, `tkinter`, `exiftool`, and `python3-venv`; installs missing packages via `apt-get`, `dnf`, `pacman`, or `zypper` (after confirmation or `--yes`).
4. Creates `.venv` and installs `Pillow>=10.0` if not already available.
5. Writes current `Exec=` (`run.sh`) and `Icon=` (`src/just_photo_copier/ui/camera-photo.png`) paths into `just-photo-copier.desktop`, makes files executable, copies the desktop file to `$HOME/.local/share/applications/`, and refreshes `update-desktop-database`.

### macOS
```bash
git clone https://github.com/KozlovEvgeny/just-photo-copier.git
cd just-photo-copier
chmod +x install.sh uninstall.sh
./install.sh        # or ./install.sh --yes
```

What `install.sh` does on macOS:
1. Displays the current installation path and asks for confirmation to register the app from this location (localized in Russian/English; pass `--skip-location-confirm` or `--yes` to skip).
2. When online, checks GitHub Releases for a newer version and offers to download and install the latest release automatically (pass `--skip-update-check` to skip).
3. Checks `python3`, `tkinter`, and `exiftool`; offers to install missing packages via **Homebrew** (`brew install python-tk@... exiftool`).
4. Creates `.venv` and installs `Pillow>=10.0` if needed.
5. Creates **`~/Applications/Just Photo Copier.app`** with native icon and launcher (`run.sh`).

### Windows
```bat
git clone https://github.com/KozlovEvgeny/just-photo-copier.git
cd just-photo-copier
install.bat
```
*(Or from PowerShell: `powershell -ExecutionPolicy Bypass -File install.ps1 -Yes`, or from Git Bash: `./install.sh`.)*

What `install.ps1` / `install.bat` does on Windows:
1. Displays the current directory and asks for confirmation to register Just Photo Copier from this location (localized in Russian/English based on Windows UI language; on decline, instructs you to move the files first, waits for any key, and exits cleanly; pass `-SkipLocationConfirm` or `-Yes` to skip).
2. When online, checks GitHub Releases via native PowerShell (even before Python is installed), notifies you if a newer version exists, and offers to download and install the latest release automatically before restarting the updated installer (preserving `.venv`, skipping dirty `.git` checkouts, and cleaning up temporary files; pass `-SkipUpdateCheck` to skip).
3. Checks for an up-to-date Python 3.11+ (with Tkinter) and `exiftool` (`PATH`, `C:\Program Files\exiftool`, `%LOCALAPPDATA%\Programs\ExifTool`, or `C:\exiftool`); if either is missing, offers to download and install the **latest stable Python** directly from <https://www.python.org/> (per-user, with `tcl/tk`, `pip`, and `PATH` enabled) and the **latest stable ExifTool** directly from <https://exiftool.org/> into `%LOCALAPPDATA%\Programs\ExifTool`, deleting temporary downloaded installer/archive files once setup finishes.
4. Creates `.venv`, installs `Pillow>=10.0`, and writes a `.pth` file pointing to `src\`.
5. Converts `camera-photo.png` into `camera-photo.ico` and creates **Start Menu** and **Desktop** shortcuts (`Just Photo Copier.lnk`) launching windowless via `pythonw.exe`.

> **Tip for manual ExifTool setup on Windows:** If you download ExifTool manually from <https://exiftool.org/> instead of using `winget`, extract the archive into `C:\Program Files\exiftool` (keeping the bundled `exiftool_files` folder next to the executable!) and add `C:\Program Files\exiftool` to your system `PATH`. Both `exiftool.exe` and `exiftool(-k).exe` work automatically.

---

## 4. Manual System Packages (Optional Reference)

- **Ubuntu / Debian / Mint**: `sudo apt install -y git python3 python3-venv python3-tk libimage-exiftool-perl udisks2 gphoto2 ffmpegthumbnailer`
- **Fedora**: `sudo dnf install -y git python3 python3-tkinter perl-Image-ExifTool udisks2 gphoto2 ffmpegthumbnailer`
- **Arch / Manjaro**: `sudo pacman -S --needed git python tk perl-image-exiftool udisks2 gphoto2 ffmpegthumbnailer`
- **macOS (Homebrew)**: `brew install python python-tk exiftool`
- **Windows (`winget`)**: `winget install -e --id Python.Python.3.12 && winget install -e --id OliverBetz.ExifTool`

---

## 5. Launch & Uninstall

### Launch
- **Linux / macOS**: `./run.sh` (or open from your app launcher / `~/Applications/Just Photo Copier.app`)
- **Windows**: double-click `run.bat` or use the Start Menu / Desktop shortcut

### Built-in Updates & Help
- **In-app update notifications & installation**: By default, Just Photo Copier checks GitHub Releases automatically on startup and opens a release changelog window if a newer version is available. Click **Update Now** to download and apply the new GitHub release ZIP archive directly (works even without `git`; preserves `config.json`, `history.db`, thumbnail cache, and `.venv`, protects dirty `.git` checkouts from accidental overwrite, and prompts to restart), or open the Releases page manually. You can also click **Version history** (to review release notes up to the installed version), **Check for updates**, or toggle **Check for updates on startup** under **Settings → About**.
- **Built-in Help**: Click **Help** (or press `F1`) anytime to open the user guide in your active interface language.

### Uninstall Desktop Integration
- **Linux**: `./uninstall.sh` removes `$HOME/.local/share/applications/just-photo-copier.desktop`
- **macOS**: `./uninstall.sh` removes `~/Applications/Just Photo Copier.app`
- **Windows**: `uninstall.bat` (or `./uninstall.sh` in Git Bash) removes Start Menu and Desktop `.lnk` shortcuts

*(Your configuration, SQLite import history, and thumbnail cache remain intact unless deleted manually.)*

---

## 6. Configuration & Data Locations

User config (`config.json`), import history (`history.db`), and cached thumbnails are stored in OS-standard directories:

- **Linux**: `~/.config/just-photo-copier/`, `~/.local/share/just-photo-copier/`, `~/.cache/just-photo-copier/`
- **macOS**: `~/Library/Application Support/just-photo-copier/`, `~/Library/Caches/just-photo-copier/`
- **Windows**: `%APPDATA%\just-photo-copier\`, `%LOCALAPPDATA%\just-photo-copier\Cache\`

New installations default to **English (`en`)**; you can switch between **English**, **Français**, **Deutsch**, **Italiano**, **Español**, and **Русский** in **Settings → About**.

---

## 7. Verify Installation (Optional)

```bash
pip install pytest
pytest -v
```
