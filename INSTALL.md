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

## 3. Download the Repository

```bash
git clone https://github.com/KozlovEvgeny/just-photo-copier.git
cd just-photo-copier
```

---

## 4. Install Python Dependencies

You can either use a Python virtual environment (recommended) or install system/user packages directly.

### Option A: Virtual Environment (Recommended)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .
```

After this, you can run the application via:
```bash
just-photo-copier
# or:
just-photo-copier /path/to/DCIM
```

### Option B: Run Without Installing (`./run.sh`)
If `Pillow` is already available in your Python environment (for example via `python3-pil` / `python3-pillow` from your Linux distro packages):
```bash
chmod +x run.sh
./run.sh
```

> If you install Pillow into `.venv` instead of the system Python, launch via `.venv/bin/just-photo-copier` (or activate `.venv` first) so Tkinter and Pillow come from the same Python environment.

---

## 5. Desktop Menu & Memory Card Integration

To add **Just Photo Copier** to your application launcher and enable automatic detection for `DCIM` memory cards (`x-content/image-dcf`):

1. If you cloned the repository somewhere other than `/home/<you>/...` shown in the template or want to use `.venv`, edit `just-photo-copier.desktop` and set `Exec=` to the full path of your launcher:
   - Using `./run.sh`: `Exec=/full/path/to/just-photo-copier/run.sh %f`
   - Using `.venv`: `Exec=/full/path/to/just-photo-copier/.venv/bin/just-photo-copier %f`
2. Copy the `.desktop` file to your user applications folder and refresh the database:
```bash
mkdir -p ~/.local/share/applications
cp just-photo-copier.desktop ~/.local/share/applications/
update-desktop-database ~/.local/share/applications
```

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
