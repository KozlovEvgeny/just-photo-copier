# Installation Guide — Just Photo Copier

This guide walks new users through installing **Just Photo Copier** on Linux from source, setting up required system utilities, and integrating the app into your desktop environment.

---

## 1. Requirements

### Required
- **Python 3.11+**
- **Tkinter** (`python3-tk` system package — often packaged separately from Python on Linux)
- **Pillow >= 10.0** (Python image library)
- **ExifTool** (`exiftool` CLI — used for fast batch EXIF reading and embedded thumbnail extraction)

### Optional (Recommended)
- **`udisksctl`** (from `udisks2`) — allows one-click mounting of unmounted SD cards directly from the sidebar
- **`gphoto2`** — enables direct PTP/MTP camera access when the camera is not mounted via GVFS
- **`ffmpegthumbnailer`** — generates preview thumbnails for video files

---

## 2. Install System Packages

### Ubuntu / Debian / Linux Mint
```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-tk libimage-exiftool-perl
# Optional utilities:
sudo apt install -y udisks2 gphoto2 ffmpegthumbnailer
```

### Fedora
```bash
sudo dnf install -y git python3 python3-tkinter perl-Image-ExifTool
# Optional utilities:
sudo dnf install -y udisks2 gphoto2 ffmpegthumbnailer
```

### Arch Linux / Manjaro
```bash
sudo pacman -S --needed git python tk perl-image-exiftool
# Optional utilities:
sudo pacman -S --needed udisks2 gphoto2 ffmpegthumbnailer
```

---

## 3. Download & Run Automated Installer (Recommended)

```bash
git clone https://github.com/KozlovEvgeny/just-photo-copier.git
cd just-photo-copier
chmod +x install.sh uninstall.sh
./install.sh
```

`install.sh` automatically:
1. Checks that minimum required components are available (`python3`, `tkinter`, `exiftool`), offering to install missing system packages via `apt-get`, `dnf`, `pacman`, or `zypper` (pass `./install.sh --yes` for unattended install).
2. Creates `.venv` and installs `Pillow>=10.0` automatically if `Pillow>=10.0` is not already available in the system Python environment. (`./run.sh` automatically uses `.venv` when present.)
3. Writes or updates the `Exec=` (`run.sh`) and `Icon=` (`src/just_photo_copier/ui/camera-photo.png`) paths in `just-photo-copier.desktop` to match the current repository location.
4. Marks `run.sh` and `just-photo-copier.desktop` as executable, copies `just-photo-copier.desktop` into `$HOME/.local/share/applications/` (replacing any existing file with the same name), and refreshes the desktop database.

---

## 4. Manual Python Setup (Alternative)

If you prefer setting up Python manually instead of letting `install.sh` create `.venv`:

### Option A: Virtual Environment
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .
```

After this, you can run the application via `./run.sh` (which detects `.venv` automatically) or:
```bash
just-photo-copier
# or:
just-photo-copier /path/to/DCIM
```

### Option B: System Python (`./run.sh`)
If `Pillow>=10.0` is already available in your system Python environment (for example via `python3-pil` / `python3-pillow` from your Linux distro packages):
```bash
chmod +x run.sh
./run.sh
```

---

## 5. Desktop Menu & Memory Card Integration

If you ran `./install.sh`, the `.desktop` entry is already configured and registered in `$HOME/.local/share/applications/`. Opening a `DCIM` memory card in your file manager will offer **Just Photo Copier** (`x-content/image-dcf`).

You can re-run `./install.sh` at any time if you move the project directory — it will update the paths in `just-photo-copier.desktop` and replace the registered launcher.

### Unregister / Uninstall

To remove the `.desktop` launcher registration from `$HOME/.local/share/applications/`:

```bash
./uninstall.sh
```

*(Your configuration, SQLite import history, and cached thumbnails in XDG directories remain untouched unless you delete them manually.)*

---

## 6. First Launch & Language Selection

- New installations start in **English (`en`)** by default.
- To switch the interface to **Français**, **Deutsch**, **Italiano**, **Español**, or **Русский**:
  1. Click **Settings** in the top toolbar.
  2. Open the **About** tab.
  3. Select your language under **Appearance & Language → Language**.
  4. Restart the application when prompted.

User configuration, history, and cached thumbnails are stored in standard XDG user directories:
- Config: `~/.config/just-photo-copier/config.json`
- Import history (SQLite): `~/.local/share/just-photo-copier/history.db`
- Thumbnail cache: `~/.cache/just-photo-copier/thumbs/`

---

## 7. Verify Installation (Optional)

Run the test suite to verify everything works on your system:
```bash
pip install pytest
pytest -v
```
