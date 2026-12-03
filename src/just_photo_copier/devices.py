"""Device, SD card, and USB camera discovery without GTK/PyGObject dependencies."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from .i18n import tr
from .models import MediaSource, SourceType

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


def _discover_gvfs_sources() -> list[MediaSource]:
    """Detect mounted MTP/PTP/AFC cameras exposed via GVFS FUSE."""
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


def mount_block_device(device_path: str) -> Path:
    """Mount an unmounted removable block partition using udisksctl."""
    udisks = shutil.which("udisksctl")
    if not udisks:
        raise RuntimeError(tr("err.udisksctl_missing"))
    res = subprocess.run(
        [udisks, "mount", "-b", device_path, "--no-user-interaction"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip() or tr("err.mount_failed"))
    # Typical output: "Mounted /dev/sdb1 at /media/user/EOS_DIGITAL"
    match = re.search(r"\sat\s+(/[^\r\n]+)", res.stdout)
    if match:
        return Path(match.group(1).rstrip(". "))
    raise RuntimeError(tr("err.mount_point_unknown"))


def discover_gphoto2_sources(already_mounted_gvfs: bool = False) -> list[MediaSource]:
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
        )
    except (OSError, subprocess.TimeoutExpired):
        return []

    if res.returncode != 0:
        return []

    sources: list[MediaSource] = []
    for line in res.stdout.splitlines():
        match = _GPHOTO_LINE_RE.match(line.strip())
        if not match:
            continue
        model, port = match.group(1).strip(), match.group(2).strip()
        if model.lower().startswith("model"):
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
    """Return all currently detected removable drives, GVFS mounts, and gphoto2 cameras."""
    gvfs_sources = _discover_gvfs_sources()
    block_sources = _discover_block_sources()
    has_gvfs_cam = bool(gvfs_sources)
    gphoto_sources = discover_gphoto2_sources(already_mounted_gvfs=has_gvfs_cam)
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
