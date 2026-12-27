"""Windows Portable Devices (MTP/PTP phones & cameras) support via Shell.Application COM."""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

from .platform_utils import subprocess_no_window_kwargs

_PS_DISCOVER_SCRIPT = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$shell = New-Object -ComObject Shell.Application
$pc = $shell.NameSpace(17)
$out = @()
if ($null -ne $pc) {
    foreach ($it in $pc.Items()) {
        try {
            if (-not $it.IsFileSystem -and $it.IsFolder) {
                $p = [string]$it.Path
                if ($p -match '\\\\\?\\|usb#|wpdbusenum|umb#') {
                    $out += [PSCustomObject]@{
                        id = $p
                        name = [string]$it.Name
                        type = [string]$it.Type
                    }
                }
            }
        } catch {}
    }
}
ConvertTo-Json -InputObject @($out) -Depth 3 -Compress
"""

_PS_SCAN_SCRIPT = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$camOnly = ($CameraOnly -eq '1')
$skipHidden = ($IgnoreHidden -eq '1')

$sysDirs = @('$recycle.bin','recycler','system volume information','lost+found','android','@eadir','#recycle','__macosx','thmbnl','canonmsc','misc','recovery')
$camRoots = @('dcim','mp_root','avchd')

function Test-SkipName([string]$n) {
    if (-not $skipHidden) { return $false }
    if ([string]::IsNullOrEmpty($n)) { return $true }
    if ($n.StartsWith('.')) { return $true }
    return ($sysDirs -contains $n.ToLowerInvariant())
}

function Get-ChildFolder($shellApp, $folderItem) {
    $fld = $null
    try { $fld = $folderItem.GetFolder } catch {}
    if ($null -eq $fld) {
        try { $fld = $shellApp.NameSpace($folderItem.Path) } catch {}
    }
    if ($null -eq $fld) {
        try { $fld = $shellApp.NameSpace($folderItem) } catch {}
    }
    return $fld
}

function ConvertTo-Iso($val) {
    if ($null -eq $val) { return '' }
    try {
        if ($val -is [datetime]) {
            if ($val.Year -lt 1980) { return '' }
            return $val.ToString('o')
        }
        $s = [string]$val
        if ([string]::IsNullOrWhiteSpace($s)) { return '' }
        $dt = [datetime]::Parse($s)
        if ($dt.Year -lt 1980) { return '' }
        return $dt.ToString('o')
    } catch { return '' }
}

$shell = New-Object -ComObject Shell.Application
$pc = $shell.NameSpace(17)
$devItem = $null
if ($null -ne $pc) {
    foreach ($it in $pc.Items()) {
        if ([string]$it.Path -eq $DevicePath) { $devItem = $it; break }
    }
    if ($null -eq $devItem -and -not [string]::IsNullOrEmpty($DeviceName)) {
        foreach ($it in $pc.Items()) {
            if ([string]$it.Name -eq $DeviceName) { $devItem = $it; break }
        }
    }
}
$rootFolder = $null
if ($null -ne $devItem) {
    $rootFolder = Get-ChildFolder $shell $devItem
}
$hasStorage = $false
if ($null -ne $rootFolder) {
    try {
        foreach ($rootSub in $rootFolder.Items()) {
            $hasStorage = $true
            break
        }
    } catch {}
}
[Console]::Out.WriteLine((ConvertTo-Json -InputObject ([PSCustomObject]@{ _meta = 'root_status'; has_storage = $hasStorage }) -Compress))
if (-not $hasStorage) { exit 0 }

$queue = New-Object System.Collections.Queue
if ($camOnly) {
    $findStack = New-Object System.Collections.Stack
    $findStack.Push([PSCustomObject]@{ folder = $rootFolder; parts = @(); depth = 0 })
    while ($findStack.Count -gt 0) {
        $node = $findStack.Pop()
        $fld = $node.folder
        $parts = $node.parts
        $depth = $node.depth
        foreach ($sub in $fld.Items()) {
            try {
                $sfld = $null
                if ($sub.IsFolder) { $sfld = Get-ChildFolder $shell $sub }
                if ($null -eq $sfld) { continue }
                $sname = [string]$sub.Name
                if (Test-SkipName $sname) { continue }
                $low = $sname.ToLowerInvariant()
                $newParts = @($parts + $sname)
                if ($camRoots -contains $low) {
                    $queue.Enqueue([PSCustomObject]@{ folder = $sfld; parts = $newParts })
                } elseif ($low -eq 'private') {
                    foreach ($psub in $sfld.Items()) {
                        try {
                            if (-not $psub.IsFolder) { continue }
                            $pname = [string]$psub.Name
                            if (Test-SkipName $pname) { continue }
                            $plow = $pname.ToLowerInvariant()
                            if ($plow -eq 'm4root' -or $plow -eq 'avchd') {
                                $pfld = Get-ChildFolder $shell $psub
                                if ($null -ne $pfld) {
                                    $queue.Enqueue([PSCustomObject]@{ folder = $pfld; parts = @($newParts + $pname) })
                                }
                            }
                        } catch {}
                    }
                } elseif ($depth -lt 2) {
                    $findStack.Push([PSCustomObject]@{ folder = $sfld; parts = $newParts; depth = ($depth + 1) })
                }
            } catch {}
        }
    }
} else {
    $queue.Enqueue([PSCustomObject]@{ folder = $rootFolder; parts = @() })
}

while ($queue.Count -gt 0) {
    $node = $queue.Dequeue()
    $fld = $node.folder
    $parts = $node.parts
    foreach ($sub in $fld.Items()) {
        try {
            $sname = [string]$sub.Name
            if (Test-SkipName $sname) { continue }
            if ($sub.IsFolder) {
                $sfld = Get-ChildFolder $shell $sub
                if ($null -ne $sfld) {
                    $queue.Enqueue([PSCustomObject]@{ folder = $sfld; parts = @($parts + $sname) })
                }
                continue
            }
            $fname = ''
            foreach ($fnProp in @('System.FileName', 'System.ItemNameDisplay', 'System.ParsingName')) {
                try {
                    $candName = [string]$sub.ExtendedProperty($fnProp)
                    if (-not [string]::IsNullOrWhiteSpace($candName)) {
                        $fname = $candName
                        if ($fname -match '\.[A-Za-z0-9]{2,5}$') { break }
                    }
                } catch {}
            }
            if ([string]::IsNullOrWhiteSpace($fname)) { $fname = $sname }
            if ($skipHidden -and $fname.StartsWith('.')) { continue }

            $mime = ''
            try { $mime = [string]$sub.ExtendedProperty('System.MIMEType') } catch {}
            $itemType = [string]$sub.Type

            [int64]$sz = 0
            try {
                $psz = $sub.ExtendedProperty('System.Size')
                if ($null -ne $psz) { $sz = [int64]$psz } else { $sz = [int64]$sub.Size }
            } catch {
                try { $sz = [int64]$sub.Size } catch { $sz = 0 }
            }

            $takenIso = ''
            foreach ($prop in @('System.Photo.DateTaken', 'System.Media.DateEncoded', 'System.DateModified')) {
                try {
                    $takenIso = ConvertTo-Iso ($sub.ExtendedProperty($prop))
                    if (-not [string]::IsNullOrEmpty($takenIso)) { break }
                } catch {}
            }
            if ([string]::IsNullOrEmpty($takenIso)) {
                try { $takenIso = ConvertTo-Iso $sub.ModifyDate } catch {}
            }

            $make = ''
            $model = ''
            try { $make = [string]$sub.ExtendedProperty('System.Photo.CameraManufacturer') } catch {}
            try { $model = [string]$sub.ExtendedProperty('System.Photo.CameraModel') } catch {}

            $obj = [PSCustomObject]@{
                filename = $fname
                shell_name = $sname
                mime_type = $mime
                item_type = $itemType
                item_path = [string]$sub.Path
                folder_parts = @($parts)
                size = $sz
                taken_at = $takenIso
                make = $make
                model = $model
            }
            [Console]::Out.WriteLine((ConvertTo-Json -InputObject $obj -Depth 4 -Compress))
        } catch {}
    }
}
"""

_PS_TRANSFER_WORKER = r"""
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$shell = New-Object -ComObject Shell.Application
$pc = $shell.NameSpace(17)
$folderCache = @{}

try {
    Add-Type -ReferencedAssemblies 'System.Drawing' -TypeDefinition @'
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;

public static class JpcWpdThumb {
    [StructLayout(LayoutKind.Sequential)]
    public struct SIZE {
        public int cx;
        public int cy;
        public SIZE(int x, int y) { cx = x; cy = y; }
    }

    [ComImport]
    [Guid("bcc18b79-ba16-442f-80c4-8a59c30c463b")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IShellItemImageFactory {
        [PreserveSig]
        int GetImage(SIZE size, int flags, out IntPtr phbm);
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = true)]
    private static extern int SHCreateItemFromParsingName(
        string pszPath, IntPtr pbc, ref Guid riid, out IShellItemImageFactory ppv);

    [DllImport("gdi32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool DeleteObject(IntPtr hObject);

    public static string TryGetJpegBase64(string parsingPath, int maxSize) {
        if (string.IsNullOrEmpty(parsingPath)) return null;
        IShellItemImageFactory factory = null;
        IntPtr hbm = IntPtr.Zero;
        try {
            Guid iid = new Guid("bcc18b79-ba16-442f-80c4-8a59c30c463b");
            int hr = SHCreateItemFromParsingName(parsingPath, IntPtr.Zero, ref iid, out factory);
            if (hr != 0 || factory == null) return null;
            // SIIGBF_THUMBNAILONLY (0x08) avoids returning generic file icons
            hr = factory.GetImage(new SIZE(maxSize, maxSize), 0x08, out hbm);
            if (hr != 0 || hbm == IntPtr.Zero) return null;
            using (var bmp = Image.FromHbitmap(hbm))
            using (var ms = new MemoryStream()) {
                bmp.Save(ms, ImageFormat.Jpeg);
                return Convert.ToBase64String(ms.ToArray());
            }
        } catch {
            return null;
        } finally {
            if (hbm != IntPtr.Zero) DeleteObject(hbm);
            if (factory != null) Marshal.ReleaseComObject(factory);
        }
    }
}
'@ -ErrorAction SilentlyContinue
} catch {}

function Get-DeviceFolder([string]$devPath, [object[]]$parts) {
    $cacheKey = $devPath + "`0" + ($parts -join "`0")
    if ($folderCache.ContainsKey($cacheKey)) {
        return $folderCache[$cacheKey]
    }
    $devItem = $null
    foreach ($it in $pc.Items()) {
        if ([string]$it.Path -eq $devPath) { $devItem = $it; break }
    }
    if ($null -eq $devItem) { return $null }
    $cur = $devItem.GetFolder
    if ($null -eq $cur) {
        try { $cur = $shell.NameSpace($devItem.Path) } catch {}
    }
    if ($null -eq $cur) { return $null }
    foreach ($p in $parts) {
        $next = $null
        foreach ($sub in $cur.Items()) {
            if ($sub.IsFolder -and ([string]$sub.Name -eq [string]$p)) {
                $next = $sub.GetFolder
                if ($null -eq $next) {
                    try { $next = $shell.NameSpace($sub.Path) } catch {}
                }
                break
            }
        }
        if ($null -eq $next) { return $null }
        $cur = $next
    }
    $folderCache[$cacheKey] = $cur
    return $cur
}

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $trimmed = $line.Trim()
    if ([string]::IsNullOrEmpty($trimmed)) { continue }
    if ($trimmed -eq '__QUIT__') { break }
    try {
        $req = $trimmed | ConvertFrom-Json
        $action = [string]$req.action
        if ($action -eq 'thumb') {
            $reqPath = [string]$req.item_path
            if ([string]::IsNullOrEmpty($reqPath) -and -not [string]::IsNullOrEmpty([string]$req.device_path)) {
                $fld = Get-DeviceFolder ([string]$req.device_path) @($req.folder_parts)
                if ($null -ne $fld) {
                    $reqShell = [string]$req.shell_name
                    $reqFile = [string]$req.filename
                    foreach ($sub in $fld.Items()) {
                        if (-not $sub.IsFolder -and (([string]$sub.Name -eq $reqShell) -or ([string]$sub.Name -eq $reqFile))) {
                            $reqPath = [string]$sub.Path
                            break
                        }
                    }
                }
            }
            $b64 = $null
            if (-not [string]::IsNullOrEmpty($reqPath)) {
                try { $b64 = [JpcWpdThumb]::TryGetJpegBase64($reqPath, 320) } catch { $b64 = $null }
            }
            if ([string]::IsNullOrEmpty($b64)) {
                [Console]::Out.WriteLine((ConvertTo-Json -InputObject ([PSCustomObject]@{ ok = $false; error = 'No shell thumbnail' }) -Compress))
            } else {
                [Console]::Out.WriteLine((ConvertTo-Json -InputObject ([PSCustomObject]@{ ok = $true; b64 = $b64 }) -Compress))
            }
            continue
        }
        $fld = Get-DeviceFolder ([string]$req.device_path) @($req.folder_parts)
        if ($null -eq $fld) {
            [Console]::Out.WriteLine((ConvertTo-Json -InputObject ([PSCustomObject]@{ ok = $false; error = 'Device folder not found' }) -Compress))
            continue
        }
        $targetItem = $null
        $reqPath = [string]$req.item_path
        $reqShell = [string]$req.shell_name
        $reqFile = [string]$req.filename
        foreach ($sub in $fld.Items()) {
            if (-not $sub.IsFolder) {
                if (($reqPath -and ([string]$sub.Path -eq $reqPath)) -or ([string]$sub.Name -eq $reqShell) -or ([string]$sub.Name -eq $reqFile)) {
                    $targetItem = $sub
                    break
                }
            }
        }
        if ($null -eq $targetItem) {
            [Console]::Out.WriteLine((ConvertTo-Json -InputObject ([PSCustomObject]@{ ok = $false; error = 'File not found on device' }) -Compress))
            continue
        }
        $destDir = [string]$req.dest_dir
        $destNs = $shell.NameSpace($destDir)
        if ($null -eq $destNs) {
            [Console]::Out.WriteLine((ConvertTo-Json -InputObject ([PSCustomObject]@{ ok = $false; error = 'Failed to open temp destination' }) -Compress))
            continue
        }
        # 4 (FOF_SILENT) | 16 (FOF_NOCONFIRMATION) | 1024 (FOF_NOERRORUI)
        $destNs.CopyHere($targetItem, 1044)
        $targetItem = $null
        $destNs = $null
        $copiedPath = $null
        $deadline = [DateTime]::UtcNow.AddSeconds(90)
        while ([DateTime]::UtcNow -lt $deadline) {
            $files = @(Get-ChildItem -LiteralPath $destDir -File -ErrorAction SilentlyContinue)
            if ($files.Count -gt 0) {
                $cand = $files[0]
                try {
                    $fs = [System.IO.File]::Open($cand.FullName, 'Open', 'Read', 'None')
                    $fs.Close()
                    $copiedPath = $cand.FullName
                    break
                } catch {}
            }
            Start-Sleep -Milliseconds 100
        }
        if ([string]::IsNullOrEmpty($copiedPath)) {
            [Console]::Out.WriteLine((ConvertTo-Json -InputObject ([PSCustomObject]@{ ok = $false; error = 'Timed out copying from MTP device' }) -Compress))
        } else {
            [Console]::Out.WriteLine((ConvertTo-Json -InputObject ([PSCustomObject]@{ ok = $true; file = $copiedPath }) -Compress))
        }
    } catch {
        $msg = $_.Exception.Message
        [Console]::Out.WriteLine((ConvertTo-Json -InputObject ([PSCustomObject]@{ ok = $false; error = $msg }) -Compress))
    }
}
"""


def _powershell_bin() -> str | None:
    if sys.platform != "win32":
        return None
    return shutil.which("powershell") or shutil.which("pwsh")


def parse_wpd_devices_json(raw_stdout: str) -> list[dict[str, str]]:
    """Parse JSON returned by the Windows WPD discovery PowerShell script."""
    text = raw_stdout.strip().lstrip("\ufeff")
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return []
    entries = [parsed] if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
    result: list[dict[str, str]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        dev_id = str(entry.get("id") or "").strip()
        name = str(entry.get("name") or "").strip()
        if dev_id and name:
            result.append({
                "id": dev_id,
                "name": name,
                "type": str(entry.get("type") or "").strip(),
            })
    return result


def _write_temp_ps1(script_text: str) -> Path:
    """Write a PowerShell script with UTF-8 BOM so Windows PowerShell 5.1 decodes Unicode properly."""
    fd, raw_path = tempfile.mkstemp(prefix="jpc_wpd_", suffix=".ps1")
    with os.fdopen(fd, "w", encoding="utf-8-sig", newline="\r\n") as fh:
        fh.write(script_text)
    return Path(raw_path)


def discover_wpd_devices() -> list[dict[str, str]]:
    """Return connected Windows Portable Devices (MTP phones & PTP cameras)."""
    ps = _powershell_bin()
    if not ps:
        return []
    script_path: Path | None = None
    try:
        script_path = _write_temp_ps1(_PS_DISCOVER_SCRIPT)
        res = subprocess.run(
            [ps, "-NoProfile", "-Sta", "-ExecutionPolicy", "Bypass", "-File", str(script_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=8,
            check=False,
            **subprocess_no_window_kwargs(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    finally:
        if script_path is not None:
            script_path.unlink(missing_ok=True)
    if res.returncode != 0:
        return []
    return parse_wpd_devices_json(res.stdout)


def _ps_single_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _build_scan_script(
    device_path: str,
    *,
    device_name: str = "",
    camera_folders_only: bool,
    ignore_system_hidden: bool,
) -> str:
    return (
        f"$DevicePath = {_ps_single_quote(device_path)}\n"
        f"$DeviceName = {_ps_single_quote(device_name)}\n"
        f"$CameraOnly = {'1' if camera_folders_only else '0'}\n"
        f"$IgnoreHidden = {'1' if ignore_system_hidden else '0'}\n"
        + _PS_SCAN_SCRIPT
    )


def scan_wpd_device(
    device_path: str,
    *,
    device_name: str = "",
    camera_folders_only: bool = True,
    ignore_system_hidden: bool = True,
    cancel: threading.Event | None = None,
    on_item_count: Callable[[int], None] | None = None,
    scan_info: dict[str, object] | None = None,
) -> list[dict]:
    """Stream and return media file records from a Windows WPD/MTP device."""
    ps = _powershell_bin()
    if not ps or not device_path:
        return []
    stop = cancel or threading.Event()
    script = _build_scan_script(
        device_path,
        device_name=device_name,
        camera_folders_only=camera_folders_only,
        ignore_system_hidden=ignore_system_hidden,
    )
    script_path: Path | None = None
    proc: subprocess.Popen[bytes] | None = None
    records: list[dict] = []
    try:
        script_path = _write_temp_ps1(script)
        proc = subprocess.Popen(
            [ps, "-NoProfile", "-Sta", "-ExecutionPolicy", "Bypass", "-File", str(script_path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **subprocess_no_window_kwargs(),
        )
        assert proc.stdout and proc.stderr
        while True:
            if stop.is_set():
                proc.kill()
                break
            raw_line = proc.stdout.readline()
            if not raw_line:
                break
            text = raw_line.decode("utf-8", errors="replace").strip().lstrip("\ufeff")
            if not text:
                continue
            try:
                rec = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict) and rec.get("_meta") == "root_status":
                if scan_info is not None:
                    scan_info["has_storage"] = bool(rec.get("has_storage"))
                continue
            if isinstance(rec, dict) and rec.get("filename"):
                records.append(rec)
                if scan_info is not None:
                    scan_info["has_storage"] = True
                if on_item_count and len(records) % 25 == 0:
                    on_item_count(len(records))
        err_bytes = proc.stderr.read()
        proc.wait(timeout=3)
        if proc.returncode != 0 and not stop.is_set() and not records:
            err_msg = err_bytes.decode("utf-8", errors="replace").strip()
            if err_msg:
                raise RuntimeError(err_msg)
    except subprocess.TimeoutExpired:
        if proc is not None:
            proc.kill()
            proc.wait()
    except OSError:
        if proc is not None:
            proc.kill()
            proc.wait()
    finally:
        if script_path is not None:
            script_path.unlink(missing_ok=True)
    return records


class WpdTransferSession:
    """Persistent PowerShell STA session for copying files off Windows WPD/MTP devices."""

    def __init__(self, ps_bin: str | None = None) -> None:
        self._bin = ps_bin if ps_bin is not None else _powershell_bin()
        self._proc: subprocess.Popen[bytes] | None = None
        self._script_path: Path | None = None
        self._lock = threading.Lock()

    def _ensure_started(self) -> bool:
        if not self._bin:
            return False
        if self._proc is not None and self._proc.poll() is None:
            return True
        try:
            self._script_path = _write_temp_ps1(_PS_TRANSFER_WORKER)
            self._proc = subprocess.Popen(
                [self._bin, "-NoProfile", "-Sta", "-ExecutionPolicy", "Bypass", "-File", str(self._script_path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                **subprocess_no_window_kwargs(),
            )
            return True
        except OSError:
            self._proc = None
            if self._script_path is not None:
                self._script_path.unlink(missing_ok=True)
                self._script_path = None
            return False

    def _send_request(self, request: dict, *, label: str) -> dict:
        with self._lock:
            if not self._ensure_started():
                raise RuntimeError("PowerShell is unavailable for MTP/WPD file transfer")
            assert self._proc is not None and self._proc.stdin and self._proc.stdout
            payload = json.dumps(request, ensure_ascii=False) + "\n"
            try:
                self._proc.stdin.write(payload.encode("utf-8"))
                self._proc.stdin.flush()
                raw_resp = self._proc.stdout.readline()
            except OSError as exc:
                self.close()
                raise RuntimeError(str(exc)) from exc

            text = raw_resp.decode("utf-8", errors="replace").strip().lstrip("\ufeff")
            if not text:
                self.close()
                raise RuntimeError(f"Empty transfer response for {label}")
            return json.loads(text)

    def extract_thumbnail_bytes(
        self,
        *,
        device_path: str,
        folder_parts: tuple[str, ...],
        item_path: str | None,
        shell_name: str | None,
        filename: str,
    ) -> bytes | None:
        """Ask Windows Shell IShellItemImageFactory for an item's embedded MTP thumbnail."""
        try:
            resp = self._send_request(
                {
                    "action": "thumb",
                    "device_path": device_path,
                    "folder_parts": list(folder_parts),
                    "item_path": item_path or "",
                    "shell_name": shell_name or filename,
                    "filename": filename,
                },
                label=filename,
            )
        except Exception:
            return None
        b64 = resp.get("b64") if resp.get("ok") else None
        if not b64:
            return None
        try:
            return base64.b64decode(str(b64))
        except Exception:
            return None

    def copy_file(
        self,
        *,
        device_path: str,
        folder_parts: tuple[str, ...],
        item_path: str | None,
        shell_name: str | None,
        filename: str,
        dest_dir: Path,
    ) -> Path:
        """Copy one WPD item into ``dest_dir`` and return the resulting local file path."""
        req = {
            "action": "copy",
            "device_path": device_path,
            "folder_parts": list(folder_parts),
            "item_path": item_path or "",
            "shell_name": shell_name or filename,
            "filename": filename,
            "dest_dir": str(dest_dir),
        }
        max_attempts = 3
        resp: dict = {}
        for attempt in range(max_attempts):
            resp = self._send_request(req, label=filename)
            if resp.get("ok"):
                break
            err = str(resp.get("error") or "")
            low = err.lower()
            is_busy = any(tok in low for tok in ("in use", "busy", "0x800700aa", "используется"))
            if is_busy and attempt + 1 < max_attempts:
                time.sleep(0.35 * (attempt + 1))
                continue
            break
        if not resp.get("ok"):
            raise RuntimeError(str(resp.get("error") or f"Failed to copy {filename} from device"))
        copied = Path(str(resp["file"]))
        # Brief poll if Shell.Application is still releasing handle
        deadline = time.monotonic() + 2.0
        while not copied.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        if not copied.is_file():
            raise RuntimeError(f"Copied file missing in staging dir: {copied}")
        return copied

    def close(self) -> None:
        if self._proc is not None:
            proc = self._proc
            self._proc = None
            try:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.write(b"__QUIT__\n")
                    proc.stdin.flush()
                    proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if self._script_path is not None:
            self._script_path.unlink(missing_ok=True)
            self._script_path = None


if __name__ == "__main__":
    devs = discover_wpd_devices()
    print("WPD devices:", json.dumps(devs, ensure_ascii=False, indent=2))
    for d in devs:
        print(f"\nScanning {d['name']} (cam_only=True)...")
        cam_recs = scan_wpd_device(d["id"], device_name=d["name"], camera_folders_only=True)
        print(f"Found {len(cam_recs)} camera items; sample:", cam_recs[:3])
        if not cam_recs:
            print(f"Retrying {d['name']} (cam_only=False)...")
            all_recs = scan_wpd_device(d["id"], device_name=d["name"], camera_folders_only=False)
            print(f"Found {len(all_recs)} total items; sample:", all_recs[:5])
