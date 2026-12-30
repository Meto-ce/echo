"""CPU, memory and battery. Windows-only, degrades to None elsewhere."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .win import (NO_WINDOW, VK_VOLUME_DOWN, VK_VOLUME_MUTE, VK_VOLUME_UP, press_key,
                  run_background)

_IS_WINDOWS = sys.platform.startswith("win")

GPU_QUERY = "name,utilization.gpu,temperature.gpu"
GPU_EVERY = 5.0          # nvidia-smi is a process; five seconds is plenty


def _number(text):
    """A reading as a number, or None when the card says [N/A]."""
    try:
        return int(round(float(str(text).strip())))
    except (TypeError, ValueError):
        return None


def parse_gpu(text: str):
    """One line of nvidia-smi output -> (name, load, temperature).

    The line looks like ``NVIDIA RTX A2000, 7, 41``. Anything else, including
    the empty string, gives (None, None, None).
    """
    raw = str(text or "").strip()
    line = raw.splitlines()[0].strip() if raw else ""
    if not line:
        return None, None, None
    parts = [part.strip() for part in line.split(",")]
    if len(parts) < 3:
        return None, None, None
    return (parts[0] or None), _number(parts[1]), _number(parts[2])


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", wt.DWORD),
        ("dwMemoryLoad", wt.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _PowerStatus(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", wt.BYTE),
        ("BatteryFlag", wt.BYTE),
        ("BatteryLifePercent", wt.BYTE),
        ("SystemStatusFlag", wt.BYTE),
        ("BatteryLifeTime", wt.DWORD),
        ("BatteryFullLifeTime", wt.DWORD),
    ]


class SystemProbe:
    """Samples CPU/memory/battery. Call `sample()` on a timer, not every frame."""

    def __init__(self) -> None:
        self.cpu = None
        self.memory = None
        self.battery = None
        self.charging = False
        self.on_battery = False
        self.gpu_name = None
        self.gpu_load = None
        self.gpu_temp = None
        self.disk_percent = None
        self.disk_free = None
        self.disk_name = None
        self._last_idle = 0
        self._last_kernel = 0
        self._last_user = 0
        self._last_gpu = 0.0

    def sample(self) -> None:
        if not _IS_WINDOWS:
            return
        self._sample_cpu()
        self._sample_memory()
        self._sample_power()
        self._sample_gpu()
        self._sample_disk()

    def _sample_cpu(self) -> None:
        idle, kernel, user = wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
        try:
            ok = ctypes.windll.kernel32.GetSystemTimes(
                ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
            )
        except (AttributeError, OSError):
            return
        if not ok:
            return
        to_int = lambda ft: (ft.dwHighDateTime << 32) | ft.dwLowDateTime
        i, k, u = to_int(idle), to_int(kernel), to_int(user)
        total = (k - self._last_kernel) + (u - self._last_user)
        if self._last_kernel and total > 0:
            busy = total - (i - self._last_idle)
            self.cpu = max(0, min(100, int(round(100.0 * busy / total))))
        self._last_idle, self._last_kernel, self._last_user = i, k, u

    def _sample_memory(self) -> None:
        status = _MemoryStatusEx()
        status.dwLength = ctypes.sizeof(_MemoryStatusEx)
        try:
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                self.memory = int(status.dwMemoryLoad)
        except (AttributeError, OSError):
            pass

    def _sample_power(self) -> None:
        power = _PowerStatus()
        try:
            if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(power)):
                return
        except (AttributeError, OSError):
            return
        present = not (power.BatteryFlag & 128) and power.BatteryLifePercent <= 100
        self.battery = int(power.BatteryLifePercent) if present else None
        self.charging = bool(present and power.ACLineStatus == 1)
        self.on_battery = power.ACLineStatus == 0

    # -- the graphics card -------------------------------------------------
    @staticmethod
    def _gpu_command() -> str:
        """nvidia-smi on PATH, the NVIDIA install folder, or the bare name."""
        found = shutil.which("nvidia-smi")
        if found:
            return found
        program_files = os.environ.get("ProgramFiles") or r"C:\Program Files"
        candidate = Path(program_files + r"\NVIDIA Corporation\NVSMI\nvidia-smi.exe")
        if candidate.is_file():
            return str(candidate)
        return "nvidia-smi"

    def _sample_gpu(self) -> None:
        """A card's load and temperature, when the machine has an NVIDIA one."""
        now = time.monotonic()
        if now - self._last_gpu < GPU_EVERY:
            return
        self._last_gpu = now
        command = [self._gpu_command(), f"--query-gpu={GPU_QUERY}", "--format=csv,noheader,nounits"]
        try:
            done = subprocess.run(command, capture_output=True, text=True, timeout=6,
                                  errors="replace", creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            self.gpu_name = self.gpu_load = self.gpu_temp = None
            return
        if done.returncode != 0:
            self.gpu_name = self.gpu_load = self.gpu_temp = None
            return
        name, load, temp = parse_gpu(done.stdout)
        self.gpu_name, self.gpu_load, self.gpu_temp = name, load, temp

    def _sample_disk(self) -> None:
        """How full the system drive is, and what is left in GB."""
        name = os.environ.get("SystemDrive", "C:") if _IS_WINDOWS else "/"
        root = (name + "\\") if _IS_WINDOWS else "/"
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            self.disk_percent = self.disk_free = self.disk_name = None
            return
        self.disk_percent = (usage.used / usage.total * 100.0) if usage.total else None
        self.disk_free = usage.free / (1024 ** 3)
        self.disk_name = name

    # -- controls ----------------------------------------------------------
    # Media keys change the volume exactly once; broadcasting WM_APPCOMMAND to
    # every window could apply it several times or hang on a frozen program.
    def volume_step(self, direction: int) -> None:
        press_key(VK_VOLUME_UP if direction > 0 else VK_VOLUME_DOWN)

    def toggle_mute(self) -> None:
        press_key(VK_VOLUME_MUTE)

    def brightness_step(self, direction: int) -> bool:
        """dxva2 answers instantly; PowerShell is only the fallback for displays it cannot read."""
        if not _IS_WINDOWS:
            return False
        try:
            from echo import brightness as brightness_api
            if brightness_api.step(direction) is not None:
                return True
        except Exception:                              # noqa: BLE001 - fall through to WMI
            pass
        offset = "+10" if direction > 0 else "-10"
        script = (
            "$m=Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods;"
            "$b=Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness;"
            "if($m -and $b){"
            "$v=[Math]::Max(5,[Math]::Min(100,$b.CurrentBrightness" + offset + "));"
            "Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness "
            "-Arguments @{Timeout=1;Brightness=[byte]$v}"
            "}"
        )
        run_background(self._run_powershell, script)
        return True

    def wifi_toggle(self) -> bool:
        if not _IS_WINDOWS:
            return False
        run_background(self._wifi_worker)
        return True

    def _wifi_worker(self) -> None:
        """Changing an adapter needs admin rights; without them, open Settings."""
        def netsh(*args):
            return subprocess.run(["netsh", "interface", *args], capture_output=True, text=True,
                                  timeout=8, errors="replace", creationflags=NO_WINDOW)
        try:
            for line in netsh("show", "interface").stdout.splitlines():
                parts = line.split(None, 3)
                if len(parts) == 4 and ("Wi-Fi" in parts[3] or "Wireless" in parts[3]):
                    action = "disable" if parts[0] == "Enabled" else "enable"
                    done = netsh("set", "interface", f"name={parts[3].strip()}",
                                 f"admin={action}d")
                    if done.returncode == 0:
                        return
                    break
        except (OSError, subprocess.SubprocessError):
            pass
        self.open_network_settings()

    def open_bluetooth_settings(self) -> bool:
        return self._open_settings("ms-settings:bluetooth")

    def open_network_settings(self) -> bool:
        return self._open_settings("ms-settings:network-wifi")

    @staticmethod
    def _open_settings(uri: str) -> bool:
        if not _IS_WINDOWS:
            return False
        try:
            os.startfile(uri)
            return True
        except (AttributeError, OSError):
            return False

    @staticmethod
    def _run_powershell(script: str) -> bool:
        powershell = [
            r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
            "-NoProfile", "-NonInteractive", "-Command", script,
        ]
        try:
            return subprocess.run(powershell, capture_output=True, timeout=12,
                                  creationflags=NO_WINDOW).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
