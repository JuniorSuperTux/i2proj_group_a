"""Cross-platform display HDR detection and OS system-HDR control.

- **Windows (Win10/11):** Uses the official Win32 DisplayConfig API (`user32.dll`:
  `QueryDisplayConfig`, `DisplayConfigGetDeviceInfo`, `DisplayConfigSetDeviceInfo`)
  to detect whether the active monitor supports Advanced Color (HDR), read its
  current system HDR state, toggle Windows "Use HDR", and restore the user's
  original system HDR state cleanly when the game exits.
- **Linux:** Checks KDE Plasma 6 (`kscreen-doctor`) for live HDR detection and
  per-output HDR toggling; falls back to reading connected DRM EDID CTA-861 HDR
  Static Metadata blocks (`/sys/class/drm/*/edid`) for read-only HDR capability
  detection on other compositors (GNOME, Hyprland, Sway, X11).
- **Non-HDR / SDR screens:** Never attempts to force unsupported OS modes; reports
  `supported=False` so the game gracefully uses internal SDR/HDR tone-mapping.
"""

from __future__ import annotations

import glob
import logging
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass

log = logging.getLogger("xianqi.hdr")


@dataclass
class HDRStatus:
    supported: bool = False          # True if the display reports HDR capability
    system_enabled: bool = False     # True if OS HDR output is currently enabled
    can_toggle: bool = False         # True if OS exposes a live HDR switch here
    backend: str = "none"            # "win32" | "kscreen-doctor" | "drm-edid" | "none"
    display_name: str = ""
    note: str = "SDR display detected"


# ---------------------------------------------------------------------------
# Linux helpers (KDE Plasma 6 kscreen-doctor + DRM EDID HDR metadata parser)
# ---------------------------------------------------------------------------
def _edid_supports_hdr(edid: bytes) -> bool:
    """Check CTA-861 extension blocks (0x02) for an HDR Static Metadata Data Block."""
    if len(edid) < 256:
        return False
    num_ext = edid[126]
    for blk in range(1, num_ext + 1):
        off = blk * 128
        if off + 128 > len(edid):
            break
        block = edid[off:off + 128]
        if block[0] != 0x02:  # CTA-861 extension tag
            continue
        dtd_start = block[2]
        pos = 4
        while pos < dtd_start and pos < 127:
            hdr = block[pos]
            tag = (hdr >> 5) & 0x07
            length = hdr & 0x1F
            if tag == 7 and length >= 2 and pos + 2 < 128:
                ext_tag = block[pos + 1]
                if ext_tag == 0x06:  # HDR Static Metadata Data Block
                    eotf = block[pos + 2]
                    # Bit 2 = SMPTE ST 2084 (PQ / HDR10), Bit 3 = HLG
                    if eotf & 0x0C:
                        return True
            pos += 1 + length
    return False


def _is_kde_session() -> bool:
    if os.environ.get("KDE_FULL_SESSION"):
        return True
    desktop = (os.environ.get("XDG_CURRENT_DESKTOP", "") + ":" + os.environ.get("DESKTOP_SESSION", "")).lower()
    return ("kde" in desktop) or ("plasma" in desktop)


def _detect_linux_kscreen() -> HDRStatus | None:
    if not _is_kde_session():
        return None
    exe = shutil.which("kscreen-doctor")
    if not exe:
        return None
    try:
        res = subprocess.run([exe, "-o"], capture_output=True, text=True, timeout=0.6, check=False)
        if res.returncode != 0 or not res.stdout:
            return None
        # Strip ANSI escape codes from kscreen-doctor output
        clean = re.sub(r"\x1b\[[0-9;]*m", "", res.stdout)
        blocks = re.split(r"(?=Output:\s+\d+)", clean)
        fallback_name = ""
        for blk in blocks:
            m_out = re.search(r"Output:\s+\d+\s+(\S+)", blk)
            if not m_out:
                continue
            if "enabled" not in blk.lower():
                continue
            out_name = m_out.group(1)
            if not fallback_name:
                fallback_name = out_name
            m_hdr = re.search(r"HDR:\s*([^\n]+)", blk, re.IGNORECASE)
            if m_hdr:
                val = m_hdr.group(1).strip().lower()
                if "incapable" in val or "unsupported" in val:
                    continue
                enabled = "enabled" in val and "disabled" not in val
                return HDRStatus(
                    supported=True,
                    system_enabled=enabled,
                    can_toggle=True,
                    backend="kscreen-doctor",
                    display_name=out_name,
                    note=f"HDR display ({out_name}, KDE Plasma)",
                )
        return HDRStatus(
            supported=False,
            system_enabled=False,
            can_toggle=False,
            backend="kscreen-doctor",
            display_name=fallback_name,
            note="SDR display detected (KDE Plasma)",
        )
    except Exception as exc:
        log.debug("kscreen-doctor probe failed: %s", exc)
        return None


def _detect_linux_drm_edid() -> HDRStatus:
    any_connected = False
    for status_path in sorted(glob.glob("/sys/class/drm/card*-*/status")):
        try:
            with open(status_path, "r", encoding="utf-8", errors="ignore") as f:
                if f.read().strip().lower() != "connected":
                    continue
            any_connected = True
            edid_path = os.path.join(os.path.dirname(status_path), "edid")
            if os.path.exists(edid_path):
                with open(edid_path, "rb") as ef:
                    if _edid_supports_hdr(ef.read()):
                        cname = os.path.basename(os.path.dirname(status_path))
                        return HDRStatus(
                            supported=True,
                            system_enabled=False,
                            can_toggle=False,
                            backend="drm-edid",
                            display_name=cname,
                            note=f"HDR-capable display ({cname}; toggle HDR in compositor settings)",
                        )
        except OSError:
            continue
    return HDRStatus(
        supported=False,
        system_enabled=False,
        can_toggle=False,
        backend="drm-edid" if any_connected else "none",
        display_name="",
        note="SDR display detected",
    )


def _set_linux_kscreen_hdr(display_name: str, enable: bool) -> bool:
    exe = shutil.which("kscreen-doctor")
    if not exe or not display_name:
        return False
    action = "enable" if enable else "disable"
    try:
        res = subprocess.run([exe, f"output.{display_name}.hdr.{action}"],
                             capture_output=True, text=True, timeout=3.0, check=False)
        return res.returncode == 0
    except Exception as exc:
        log.warning("kscreen-doctor HDR toggle failed: %s", exc)
        return False


# ---------------------------------------------------------------------------
# Windows helpers (Win32 DisplayConfig Advanced Color API via ctypes)
# ---------------------------------------------------------------------------
def _win32_structures():
    import ctypes
    from ctypes import wintypes

    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

    class DISPLAYCONFIG_RATIONAL(ctypes.Structure):
        _fields_ = [("Numerator", wintypes.UINT), ("Denominator", wintypes.UINT)]

    class DISPLAYCONFIG_PATH_SOURCE_INFO(ctypes.Structure):
        _fields_ = [
            ("adapterId", LUID),
            ("id", wintypes.UINT),
            ("modeInfoIdx", wintypes.UINT),
            ("statusFlags", wintypes.UINT),
        ]

    class DISPLAYCONFIG_PATH_TARGET_INFO(ctypes.Structure):
        _fields_ = [
            ("adapterId", LUID),
            ("id", wintypes.UINT),
            ("modeInfoIdx", wintypes.UINT),
            ("outputTechnology", wintypes.UINT),
            ("rotation", wintypes.UINT),
            ("scaling", wintypes.UINT),
            ("refreshRate", DISPLAYCONFIG_RATIONAL),
            ("scanLineOrdering", wintypes.UINT),
            ("targetAvailable", wintypes.BOOL),
            ("statusFlags", wintypes.UINT),
        ]

    class DISPLAYCONFIG_PATH_INFO(ctypes.Structure):
        _fields_ = [
            ("sourceInfo", DISPLAYCONFIG_PATH_SOURCE_INFO),
            ("targetInfo", DISPLAYCONFIG_PATH_TARGET_INFO),
            ("flags", wintypes.UINT),
        ]

    class DISPLAYCONFIG_MODE_INFO(ctypes.Structure):
        _fields_ = [
            ("infoType", wintypes.UINT),
            ("id", wintypes.UINT),
            ("adapterId", LUID),
            ("padding", ctypes.c_byte * 48),
        ]

    class DISPLAYCONFIG_DEVICE_INFO_HEADER(ctypes.Structure):
        _fields_ = [
            ("type", wintypes.UINT),
            ("size", wintypes.UINT),
            ("adapterId", LUID),
            ("id", wintypes.UINT),
        ]

    class DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO(ctypes.Structure):
        _fields_ = [
            ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
            ("value", wintypes.UINT),
            ("colorEncoding", wintypes.UINT),
            ("bitsPerColorChannel", wintypes.UINT),
        ]

    class DISPLAYCONFIG_SET_ADVANCED_COLOR_STATE(ctypes.Structure):
        _fields_ = [
            ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
            ("enableAdvancedColor", wintypes.UINT),
        ]

    class DISPLAYCONFIG_SOURCE_DEVICE_NAME(ctypes.Structure):
        _fields_ = [
            ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
            ("viewGdiDeviceName", ctypes.c_wchar * 32),
        ]

    return {
        "ctypes": ctypes,
        "wintypes": wintypes,
        "PATH_INFO": DISPLAYCONFIG_PATH_INFO,
        "MODE_INFO": DISPLAYCONFIG_MODE_INFO,
        "HEADER": DISPLAYCONFIG_DEVICE_INFO_HEADER,
        "GET_AC": DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO,
        "SET_AC": DISPLAYCONFIG_SET_ADVANCED_COLOR_STATE,
        "SRC_NAME": DISPLAYCONFIG_SOURCE_DEVICE_NAME,
    }


def _win32_active_paths():
    st = _win32_structures()
    ct = st["ctypes"]
    u32 = ct.windll.user32
    QDC_ONLY_ACTIVE_PATHS = 2
    num_paths = ct.c_uint32(0)
    num_modes = ct.c_uint32(0)
    if u32.GetDisplayConfigBufferSizes(QDC_ONLY_ACTIVE_PATHS, ct.byref(num_paths), ct.byref(num_modes)) != 0:
        return st, u32, []
    paths = (st["PATH_INFO"] * num_paths.value)()
    modes = (st["MODE_INFO"] * num_modes.value)()
    if u32.QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS, ct.byref(num_paths), paths, ct.byref(num_modes), modes, None) != 0:
        return st, u32, []
    return st, u32, list(paths[:num_paths.value])


def _win32_target_gdi_name(hwnd) -> str:
    if not hwnd:
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFOEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
                ("szDevice", ctypes.c_wchar * 32),
            ]

        u32 = ctypes.windll.user32
        hmon = u32.MonitorFromWindow(ctypes.c_void_p(hwnd), 2)  # MONITOR_DEFAULTTONEAREST
        if not hmon:
            return ""
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if u32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            return mi.szDevice
    except Exception:
        pass
    return ""


def _win32_pick_path(hwnd=None):
    st, u32, paths = _win32_active_paths()
    if not paths:
        return st, u32, None, ""
    ct = st["ctypes"]
    want_gdi = _win32_target_gdi_name(hwnd)
    chosen = paths[0]
    chosen_name = ""
    for p in paths:
        sn = st["SRC_NAME"]()
        sn.header.type = 1  # DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME
        sn.header.size = ct.sizeof(sn)
        sn.header.adapterId = p.sourceInfo.adapterId
        sn.header.id = p.sourceInfo.id
        gdi = sn.viewGdiDeviceName if u32.DisplayConfigGetDeviceInfo(ct.byref(sn)) == 0 else ""
        if not chosen_name:
            chosen_name = gdi
        if want_gdi and gdi == want_gdi:
            chosen = p
            chosen_name = gdi
            break
    return st, u32, chosen, chosen_name


def _detect_win32(hwnd=None) -> HDRStatus:
    try:
        st, u32, path, gdi_name = _win32_pick_path(hwnd)
        if path is None:
            return HDRStatus(False, False, False, "win32", "", "No active display found")
        ct = st["ctypes"]
        info = st["GET_AC"]()
        info.header.type = 9  # DISPLAYCONFIG_DEVICE_INFO_GET_ADVANCED_COLOR_INFO
        info.header.size = ct.sizeof(info)
        info.header.adapterId = path.targetInfo.adapterId
        info.header.id = path.targetInfo.id
        if u32.DisplayConfigGetDeviceInfo(ct.byref(info)) != 0:
            return HDRStatus(False, False, False, "win32", gdi_name, "SDR display detected (Windows)")
        supported = bool(info.value & 0x1) and not bool(info.value & 0x8)
        enabled = bool(info.value & 0x2)
        return HDRStatus(
            supported=supported,
            system_enabled=enabled,
            can_toggle=supported,
            backend="win32",
            display_name=gdi_name,
            note=f"Windows HDR {'supported' if supported else 'not supported'} ({gdi_name or 'Primary'})",
        )
    except Exception as exc:
        log.debug("Win32 HDR detection failed: %s", exc)
        return HDRStatus(False, False, False, "win32", "", "SDR display detected")


def _set_win32_hdr(enable: bool, hwnd=None) -> bool:
    try:
        st, u32, path, _gdi = _win32_pick_path(hwnd)
        if path is None:
            return False
        ct = st["ctypes"]
        req = st["SET_AC"]()
        req.header.type = 10  # DISPLAYCONFIG_DEVICE_INFO_SET_ADVANCED_COLOR_STATE
        req.header.size = ct.sizeof(req)
        req.header.adapterId = path.targetInfo.adapterId
        req.header.id = path.targetInfo.id
        req.enableAdvancedColor = 1 if enable else 0
        rc = u32.DisplayConfigSetDeviceInfo(ct.byref(req))
        if rc != 0:
            log.warning("DisplayConfigSetDeviceInfo(HDR=%s) returned %d", enable, rc)
            return False
        return True
    except Exception as exc:
        log.warning("Win32 HDR toggle failed: %s", exc)
        return False


# ---------------------------------------------------------------------------
# Public Controller
# ---------------------------------------------------------------------------
class SystemHDRController:
    """Probes monitor HDR support, optionally syncs OS HDR state, and restores it on exit."""

    def __init__(self) -> None:
        self.status: HDRStatus = HDRStatus()
        self._original_sys_hdr: bool | None = None
        self._changed_sys_hdr: bool = False
        self.refresh()

    def refresh(self, hwnd=None) -> HDRStatus:
        if sys.platform == "win32":
            self.status = _detect_win32(hwnd)
        elif sys.platform.startswith("linux"):
            ks = _detect_linux_kscreen()
            self.status = ks if ks is not None else _detect_linux_drm_edid()
        else:
            self.status = HDRStatus(False, False, False, "none", "", "SDR display detected")
        return self.status

    def apply(self, enable: bool, hwnd=None) -> bool:
        """Sync OS system HDR if supported by this monitor/OS; always safe on SDR screens."""
        self.refresh(hwnd)
        if not self.status.supported or not self.status.can_toggle:
            return False
        if self._original_sys_hdr is None:
            self._original_sys_hdr = self.status.system_enabled
        if self.status.system_enabled == bool(enable):
            return True
        ok = False
        if self.status.backend == "win32":
            ok = _set_win32_hdr(bool(enable), hwnd)
        elif self.status.backend == "kscreen-doctor":
            ok = _set_linux_kscreen_hdr(self.status.display_name, bool(enable))
        if ok:
            self._changed_sys_hdr = True
            self.status.system_enabled = bool(enable)
            log.info("System HDR set to %s via %s (%s)", enable, self.status.backend, self.status.display_name)
        return ok

    def restore(self, hwnd=None) -> None:
        """Restore the OS HDR setting to whatever the user had before the game changed it."""
        if not self._changed_sys_hdr or self._original_sys_hdr is None:
            return
        if self.status.backend == "win32":
            _set_win32_hdr(self._original_sys_hdr, hwnd)
        elif self.status.backend == "kscreen-doctor":
            _set_linux_kscreen_hdr(self.status.display_name, self._original_sys_hdr)
        self._changed_sys_hdr = False
        self.status.system_enabled = self._original_sys_hdr
        log.info("Restored system HDR to %s", self._original_sys_hdr)
