"""Device, SD card, and USB camera discovery without GTK/PyGObject dependencies."""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import string
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

from .i18n import tr
from .models import MediaSource, SourceType
from .platform_utils import subprocess_no_window_kwargs
from .wpd import discover_wpd_devices

_SYSTEM_PREFIXES = (
    "/boot",
    "/efi",
    "/etc",
    "/home",
    "/proc",
    "/root",
    "/snap",
    "/sys",
    "/tmp",
    "/usr",
    "/var",
)

_GPHOTO_LINE_RE = re.compile(r"^(.+?)\s{2,}(usb:\S+)\s*$")
_GVFS_USB_PORT_RE = re.compile(r"usb:(\d+),(\d+)", re.IGNORECASE)
_GIO_USB_DEV_RE = re.compile(r"unix-device:\s*'?/dev/bus/usb/(\d+)/(\d+)'?")
_GIO_CAM_MOUNT_RE = re.compile(r"Mount\(\d+\):.*->\s*(?:mtp|gphoto2|afc)://", re.IGNORECASE)


def _is_relevant_mount_path(path_str: str) -> bool:
    if not path_str or path_str == "/":
        return False
    for prefix in _SYSTEM_PREFIXES:
        if path_str == prefix or path_str.startswith(prefix + "/"):
            return False
    return True


def _detect_dcim(path: Path | None) -> bool:
    if path is None:
        return False
    try:
        return (path / "DCIM").is_dir() or (path / "dcim").is_dir()
    except OSError:
        return False


def _build_mounted_source(label: str, mount_path: Path) -> MediaSource:
    mnt_str = str(mount_path)
    has_dcim = _detect_dcim(mount_path)
    subtitle = tr("device.memory_card_dcim", mount=mnt_str) if has_dcim else mnt_str
    return MediaSource(
        id=f"mount:{mnt_str}",
        name=label or mount_path.name or mnt_str,
        subtitle=subtitle,
        source_type=SourceType.MOUNT,
        path=mount_path,
        is_mounted=True,
        has_dcim=has_dcim,
    )


def _discover_gvfs_sources() -> list[MediaSource]:
    """Detect mounted MTP/PTP/AFC cameras exposed via GVFS FUSE (Linux)."""
    if not hasattr(os, "getuid"):
        return []
    gvfs_dir = Path(f"/run/user/{os.getuid()}/gvfs")
    if not gvfs_dir.is_dir():
        return []

    sources: list[MediaSource] = []
    try:
        entries = sorted(gvfs_dir.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []

    for entry in entries:
        if not entry.is_dir():
            continue
        name = entry.name
        is_cam = name.startswith(("gphoto2:", "mtp:", "afc:"))
        has_dcim = _detect_dcim(entry)
        if not (is_cam or has_dcim):
            continue
        display_name = name.split("=", 1)[-1].replace(",", " ").replace("_", " ") if "=" in name else name
        sources.append(
            MediaSource(
                id=f"gvfs:{entry}",
                name=display_name or name,
                subtitle=tr("device.mtp_ptp") if is_cam else tr("device.gvfs", entry=entry),
                source_type=SourceType.GVFS,
                path=entry,
                is_mounted=True,
                has_dcim=has_dcim,
            )
        )
    return sources


def _flatten_lsblk(devices: list[dict], parent_rm: bool = False, parent_hotplug: bool = False) -> list[dict]:
    flat: list[dict] = []
    for dev in devices:
        is_rm = bool(dev.get("rm")) or parent_rm
        is_hp = bool(dev.get("hotplug")) or parent_hotplug
        copy = {**dev, "_rm": is_rm, "_hotplug": is_hp}
        flat.append(copy)
        children = dev.get("children") or []
        if children:
            flat.extend(_flatten_lsblk(children, is_rm, is_hp))
    return flat


def _discover_block_sources() -> list[MediaSource]:
    """Discover mounted and unmounted removable drives / SD cards via lsblk or /proc/mounts."""
    sources: list[MediaSource] = []
    seen_paths: set[str] = set()

    lsblk_bin = shutil.which("lsblk")
    if lsblk_bin:
        try:
            res = subprocess.run(
                [lsblk_bin, "-b", "-J", "-o", "NAME,LABEL,MOUNTPOINT,RM,HOTPLUG,TYPE,PATH,SIZE"],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                data = json.loads(res.stdout)
                for dev in _flatten_lsblk(data.get("blockdevices", [])):
                    dev_type = dev.get("type")
                    if dev_type in {"loop", "rom", "zram"}:
                        continue
                    mnt = dev.get("mountpoint")
                    is_removable = bool(dev.get("_rm") or dev.get("_hotplug"))
                    is_media_path = bool(mnt and mnt.startswith(("/media/", "/run/media/", "/mnt/")))
                    has_children = bool(dev.get("children"))
                    try:
                        dev_size = int(dev.get("size") or 0)
                    except (TypeError, ValueError):
                        dev_size = 0

                    if mnt:
                        if not (is_removable or is_media_path) or not _is_relevant_mount_path(mnt):
                            continue
                        if mnt in seen_paths:
                            continue
                        seen_paths.add(mnt)
                        p = Path(mnt)
                        has_dcim = _detect_dcim(p)
                        label = dev.get("label") or p.name or dev.get("name") or mnt
                        subtitle = tr("device.memory_card_dcim", mount=mnt) if has_dcim else mnt
                        sources.append(
                            MediaSource(
                                id=f"mount:{mnt}",
                                name=str(label),
                                subtitle=subtitle,
                                source_type=SourceType.MOUNT,
                                path=p,
                                is_mounted=True,
                                has_dcim=has_dcim,
                            )
                        )
                    elif (
                        is_removable
                        and dev.get("path")
                        and dev_size > 0
                        and (dev_type == "part" or (dev_type == "disk" and not has_children))
                    ):
                        dev_path = str(dev["path"])
                        label = dev.get("label") or dev.get("name") or dev_path
                        sources.append(
                            MediaSource(
                                id=f"block:{dev_path}",
                                name=str(label),
                                subtitle=tr("device.unmounted", dev=dev_path),
                                source_type=SourceType.MOUNT,
                                uri=dev_path,
                                is_mounted=False,
                            )
                        )
                return sources
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            pass

    # Fallback: parse /proc/mounts
    proc_mounts = Path("/proc/mounts")
    if proc_mounts.is_file():
        try:
            for line in proc_mounts.read_text(encoding="utf-8", errors="replace").splitlines():
                parts = line.split()
                if len(parts) < 2:
                    continue
                mnt = parts[1].replace("\\040", " ")
                if not mnt.startswith(("/media/", "/run/media/", "/mnt/")):
                    continue
                if not _is_relevant_mount_path(mnt) or mnt in seen_paths:
                    continue
                seen_paths.add(mnt)
                p = Path(mnt)
                has_dcim = _detect_dcim(p)
                sources.append(
                    MediaSource(
                        id=f"mount:{mnt}",
                        name=p.name or mnt,
                        subtitle=tr("device.memory_card_dcim", mount=mnt) if has_dcim else mnt,
                        source_type=SourceType.MOUNT,
                        path=p,
                        is_mounted=True,
                        has_dcim=has_dcim,
                    )
                )
        except OSError:
            pass

    return sources


def _discover_macos_sources(volumes_dir: Path | None = None) -> list[MediaSource]:
    """Detect mounted SD cards, USB drives, and camera volumes under /Volumes on macOS."""
    root = volumes_dir or Path("/Volumes")
    if not root.is_dir():
        return []
    sources: list[MediaSource] = []
    try:
        entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []

    for entry in entries:
        if entry.name.startswith("."):
            continue
        try:
            if not entry.is_dir():
                continue
            # Skip root volume symlink (e.g. Macintosh HD -> /)
            if entry.resolve() == Path("/"):
                continue
        except OSError:
            continue
        sources.append(_build_mounted_source(entry.name, entry))
    return sources


def _win_volume_label(kernel32: object, root: str) -> str:
    buf = ctypes.create_unicode_buffer(261)
    try:
        ok = kernel32.GetVolumeInformationW(root, buf, len(buf), None, None, None, None, 0)  # type: ignore[attr-defined]
        if ok and buf.value.strip():
            return buf.value.strip()
    except OSError:
        pass
    return root.rstrip("\\")


def _discover_windows_sources() -> list[MediaSource]:
    """Detect removable drives and non-system DCIM volumes on Windows."""
    if sys.platform != "win32":
        return []
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return []
    kernel32 = windll.kernel32
    drive_mask = int(kernel32.GetLogicalDrives())
    system_drive = os.environ.get("SystemDrive", "C:").rstrip("\\").upper()

    sources: list[MediaSource] = []
    for idx, letter in enumerate(string.ascii_uppercase):
        if not (drive_mask & (1 << idx)):
            continue
        root_str = f"{letter}:\\"
        drive_type = int(kernel32.GetDriveTypeW(root_str))
        root_path = Path(root_str)
        # 2 = DRIVE_REMOVABLE (SD cards, USB sticks, card readers), 3 = DRIVE_FIXED
        if drive_type == 2:
            if not root_path.exists():
                continue
            label = _win_volume_label(kernel32, root_str)
            sources.append(_build_mounted_source(f"{label} ({letter}:)", root_path))
        elif drive_type == 3 and f"{letter}:".upper() != system_drive:
            if _detect_dcim(root_path):
                label = _win_volume_label(kernel32, root_str)
                sources.append(_build_mounted_source(f"{label} ({letter}:)", root_path))

    for dev in discover_wpd_devices():
        dev_type = dev.get("type") or tr("device.mtp_ptp")
        sources.append(
            MediaSource(
                id=f"wpd:{dev['id']}",
                name=dev["name"],
                subtitle=dev_type,
                source_type=SourceType.WPD,
                wpd_device_path=dev["id"],
                is_mounted=True,
                has_dcim=True,
            )
        )
    return sources


def mount_block_device(device_path: str) -> Path:
    """Mount an unmounted removable block partition using udisksctl (Linux)."""
    udisks = shutil.which("udisksctl")
    if not udisks:
        raise RuntimeError(tr("err.udisksctl_missing"))
    res = subprocess.run(
        [udisks, "mount", "-b", device_path, "--no-user-interaction"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
        **subprocess_no_window_kwargs(),
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip() or tr("err.mount_failed"))
    # Typical output: "Mounted /dev/sdb1 at /media/user/EOS_DIGITAL"
    match = re.search(r"\sat\s+(/[^\r\n]+)", res.stdout)
    if match:
        return Path(match.group(1).rstrip(". "))
    raise RuntimeError(tr("err.mount_point_unknown"))


def _normalize_usb_token(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _gvfs_mounted_usb_ports(
    gvfs_sources: list[MediaSource],
    *,
    sysfs_usb_dir: Path | None = None,
) -> set[str]:
    """Resolve USB port IDs (e.g. 'usb:003,006') already claimed by active GVFS camera/MTP mounts."""
    ports: set[str] = set()
    if not gvfs_sources:
        return ports

    host_entries: list[str] = []
    unmatched_count = 0
    for src in gvfs_sources:
        raw_name = src.path.name if src.path is not None else src.name
        decoded = unquote(raw_name)
        m = _GVFS_USB_PORT_RE.search(decoded)
        if m:
            ports.add(f"usb:{int(m.group(1)):03d},{int(m.group(2)):03d}")
            continue
        unmatched_count += 1
        host_part = decoded.split("=", 1)[-1] if "=" in decoded else decoded
        host_entries.append(_normalize_usb_token(host_part))

    # Fast sysfs match: map GVFS host=<manuf>_<product>_<serial> to /sys/bus/usb/devices/*/busnum,devnum
    usb_root = sysfs_usb_dir or Path("/sys/bus/usb/devices")
    if host_entries and usb_root.is_dir():
        try:
            for dev_dir in usb_root.iterdir():
                bn = dev_dir / "busnum"
                dn = dev_dir / "devnum"
                if not (bn.is_file() and dn.is_file()):
                    continue
                try:
                    bus = int(bn.read_text(encoding="utf-8", errors="ignore").strip())
                    dev = int(dn.read_text(encoding="utf-8", errors="ignore").strip())
                except (OSError, ValueError):
                    continue

                def _read_attr(fname: str) -> str:
                    p = dev_dir / fname
                    if not p.is_file():
                        return ""
                    try:
                        return p.read_text(encoding="utf-8", errors="ignore").strip()
                    except OSError:
                        return ""

                serial_norm = _normalize_usb_token(_read_attr("serial"))
                manuf_norm = _normalize_usb_token(_read_attr("manufacturer"))
                prod_norm = _normalize_usb_token(_read_attr("product"))
                combo_norm = manuf_norm + prod_norm

                matched = False
                for host_norm in host_entries:
                    if len(serial_norm) >= 4 and serial_norm in host_norm:
                        matched = True
                        break
                    if len(combo_norm) >= 6 and (combo_norm in host_norm or host_norm in combo_norm):
                        matched = True
                        break
                if matched:
                    ports.add(f"usb:{bus:03d},{dev:03d}")
        except OSError:
            pass

    # Fallback via `gio mount -li` if any GVFS camera mount still has no resolved USB port
    if len(ports) < len(gvfs_sources) and unmatched_count > 0:
        gio_bin = shutil.which("gio")
        if gio_bin:
            try:
                res = subprocess.run(
                    [gio_bin, "mount", "-li"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                    **subprocess_no_window_kwargs(),
                )
                if res.returncode == 0:
                    cur_port: str | None = None
                    for line in res.stdout.splitlines():
                        stripped = line.strip()
                        if stripped.startswith(("Drive(", "Volume(")):
                            cur_port = None
                        m_dev = _GIO_USB_DEV_RE.search(stripped)
                        if m_dev:
                            cur_port = f"usb:{int(m_dev.group(1)):03d},{int(m_dev.group(2)):03d}"
                        elif cur_port and _GIO_CAM_MOUNT_RE.search(stripped):
                            ports.add(cur_port)
            except (OSError, subprocess.TimeoutExpired):
                pass

    return ports


def discover_gphoto2_sources(
    already_mounted_gvfs: bool = False,
    *,
    skip_usb_ports: set[str] | None = None,
) -> list[MediaSource]:
    """Detect PTP/MTP cameras via gphoto2 CLI if installed."""
    gphoto_bin = shutil.which("gphoto2")
    if not gphoto_bin:
        return []
    try:
        res = subprocess.run(
            [gphoto_bin, "--auto-detect"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
            **subprocess_no_window_kwargs(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return []

    if res.returncode != 0:
        return []

    skip_set = {p.lower() for p in skip_usb_ports} if skip_usb_ports else set()
    sources: list[MediaSource] = []
    for line in res.stdout.splitlines():
        match = _GPHOTO_LINE_RE.match(line.strip())
        if not match:
            continue
        model, port = match.group(1).strip(), match.group(2).strip()
        if model.lower().startswith("model"):
            continue
        if port.lower() in skip_set:
            continue
        subtitle = tr("device.usb_ptp", port=port) + (
            tr("device.usb_ptp_gvfs_busy") if already_mounted_gvfs else ""
        )
        sources.append(
            MediaSource(
                id=f"gphoto2:{port}",
                name=model,
                subtitle=subtitle,
                source_type=SourceType.GPHOTO2,
                gphoto_port=port,
                is_mounted=True,
                has_dcim=True,
            )
        )
    return sources


def discover_all_sources() -> list[MediaSource]:
    """Return all currently detected removable drives, volumes, mounts, and gphoto2 cameras."""
    if sys.platform == "win32":
        combined = _discover_windows_sources()
    elif sys.platform == "darwin":
        combined = _discover_macos_sources() + discover_gphoto2_sources(already_mounted_gvfs=False)
    else:
        gvfs_sources = _discover_gvfs_sources()
        block_sources = _discover_block_sources()
        gvfs_usb_ports = _gvfs_mounted_usb_ports(gvfs_sources)
        has_unmatched_gvfs = len(gvfs_sources) > len(gvfs_usb_ports)
        gphoto_sources = discover_gphoto2_sources(
            already_mounted_gvfs=has_unmatched_gvfs,
            skip_usb_ports=gvfs_usb_ports,
        )
        combined = gvfs_sources + block_sources + gphoto_sources
    combined.sort(key=lambda s: (not s.has_dcim, not s.is_mounted, s.name.lower()))
    return combined


def format_bytes(num_bytes: int) -> str:
    """Human-readable file size."""
    value = float(num_bytes)
    unit_keys = ("unit.b", "unit.kb", "unit.mb", "unit.gb", "unit.tb")
    for unit_key in unit_keys:
        unit = tr(unit_key)
        if value < 1024.0 or unit_key == "unit.tb":
            if unit_key in ("unit.b", "unit.kb"):
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{num_bytes} {tr('unit.b')}"


def format_eta(seconds: float | None) -> str:
    """Format remaining seconds into a concise localized ETA string."""
    if seconds is None:
        return tr("eta.calculating")
    sec = max(0, int(round(seconds)))
    if sec < 60:
        return tr("eta.sec", sec=sec)
    mins, secs = divmod(sec, 60)
    if mins < 60:
        return tr("eta.min_sec", mins=mins, secs=secs)
    hrs, mins = divmod(mins, 60)
    return tr("eta.hr_min", hrs=hrs, mins=mins)
