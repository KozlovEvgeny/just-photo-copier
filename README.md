# Just Photo Copier

Lightweight GUI photo, RAW, and video importer inspired by **Rapid Photo Downloader**, built on **Python + Tkinter + Pillow + ExifTool**.

## Features

- **Devices & Cameras**: Automatic detection of SD cards and USB drives (`lsblk` / `/proc/mounts` + mounting via `udisksctl`), MTP/PTP cameras via GVFS (`/run/user/$UID/gvfs`) and `gphoto2` CLI (if installed), plus browsing any local folder. By default, memory cards and cameras scan camera directories (`DCIM`, `PRIVATE/M4ROOT`, `PRIVATE/AVCHD`, `MP_ROOT`) while ignoring system/hidden folders (configurable).
- **Supported Formats**: JPEG, PNG, HEIC, TIFF, WebP, RAW (`CR2`, `CR3`, `NEF`, `ARW`, `RAF`, `DNG`, `ORF`, `RW2`, etc.), and videos (`MP4`, `MOV`, `MTS`, `MKV`, `AVI`, etc.).
- **RAW + JPEG Pairing**: Groups `IMG_1234.CR3` + `IMG_1234.JPG` into a single `RAW+JPG` card and renames both files consistently on import.
- **EXIF Sorting, Custom Labels & Burst Numbers**: Reads metadata via persistent `exiftool -stay_open`, supports flexible subfolder & filename templates (date, camera make/model, short camera name `{cam}`, lens, ISO, aperture, shutter speed, original shot & burst number `{num}`, EXIF shutter count `{shutter_count}`, custom promptable `{label}` with autocomplete history), an interactive `{…}` EXIF tag picker, and live path previews.
- **Thumbnail Grid & Progress**: Asynchronous lazy thumbnail decoding with disk cache (`~/.cache/just-photo-copier/thumbs`), category filters, instant search, light/dark themes, and live status bar progress (progress bar, copied/total counter, transfer speed, and ETA).
- **Duplicate Protection**: Fast hashing (`BLAKE2b`) + SQLite import history (`~/.local/share/just-photo-copier/history.db`), atomic copy via temporary files, manual *Mark downloaded* action, and optional *Re-import* override.
- **Multilingual Interface**: Built-in translations for **English** (default for new installations), **French**, **German**, **Italian**, **Spanish**, and **Russian**.

## Supported Languages & Switching Locale

Just Photo Copier starts in **English (`en`)** on fresh installations and includes full translations for:

- **English** (`en`) — *default*
- **Français** (`fr`)
- **Deutsch** (`de`)
- **Italiano** (`it`)
- **Español** (`es`)
- **Русский** (`ru`)

To change the interface language:

1. Open **Settings** → **About**.
2. Under **Appearance & Language**, choose your preferred language in the **Language** dropdown.
3. Restart Just Photo Copier when prompted so the new language takes effect across the entire UI.

## Installation

See [INSTALL.md](INSTALL.md) for step-by-step installation instructions, system dependencies, virtual environment setup, and Linux desktop integration.

## Quick Start

```bash
./run.sh
# or open a specific folder immediately:
./run.sh /path/to/DCIM
```

## Desktop Integration & Quick Setup

Run the installer script to verify/install the minimum required dependencies (`python3`, `tkinter`, `exiftool`, and `Pillow>=10.0` in `.venv` if needed), automatically write the current launcher (`run.sh`) and icon paths into `just-photo-copier.desktop`, mark it executable, and register it in `$HOME/.local/share/applications/` (replacing any existing entry):

```bash
./install.sh
# or non-interactive (for apt/dnf/pacman/zypper):
./install.sh --yes
```

Once installed, opening a camera memory card (`DCIM`) in your file manager will offer **Just Photo Copier** (`MimeType=x-content/image-dcf`).

To unregister the application from your desktop menu and file manager:

```bash
./uninstall.sh
```

## Running Tests

```bash
pytest -v
```

## License

Copyright (C) 2026 Evgeny Kozlov

This project is licensed under the **GNU General Public License v3.0 or later (GPL-3.0-or-later)** — see the [LICENSE](LICENSE) file for details.
