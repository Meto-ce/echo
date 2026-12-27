"""CPU, memory, battery and the graphics card. Windows-only, degrades to None elsewhere."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import shutil
import subprocess
import sys
from pathlib import Path
import time

from .win import (NO_WINDOW, VK_VOLUME_DOWN, VK_VOLUME_MUTE, VK_VOLUME_UP, press_key,
                  run_background)

_IS_WINDOWS = sys.platform.startswith("win")

# What nvidia-smi is asked for, in this order.
GPU_QUERY = "name,utilization.gpu,temperature.gpu"
GPU_EVERY = 3.0          # seconds between samples: it costs a process to ask
DISK_EVERY = 30.0        # the free space on C: moves slowly

# nvidia-smi is often not on PATH even when the driver is installed.
GPU_PATHS = (
    r"C:\Windows\System32\nvidia-smi.exe",
    r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe",
    r"C:\Program Files\NVIDIA Corporation\NVIDIA App\nvidia-smi.exe",
)


def _number(text: str):
    """'41' -> 41, '[N/A]' -> None, ' 7 ' -> 7."""
    clean = str(text or "").strip()
    if not clean or clean.startswith("["):
        return None
    try:
        return int(float(clean))
    except ValueError:
        return None


def parse_gpu(text: str):
    """One line of nvidia-smi output -> (name, load, temperature).

    The line looks like ``NVIDIA RTX A2000, 7, 41``. Anything else, including
    the empty string, gives (None, None, None).
    """
    line = str(text or "").strip().splitlines()[0] if str(text or "").strip() else ""
    if not line:
        return None, None, None
    parts = [part.strip() for part in line.split(",")]
    if len(parts) < 3:
        return None, None, None
    name = parts[0] or None
    return name, _number(parts[1]), _number(parts[2])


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
        self.gpu_error = ""
        self.disk_free = None       # GB free on the system drive
        self.disk_percent = None    # 0..100 used
        self.disk_name = ""
        self._last_idle = 0
        self._last_kernel = 0
        self._last_user = 0
        self._last_gpu = 0.0
        self._last_disk = 0.0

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

    def _gpu_command(self) -> str:
        """nvidia-smi from PATH, or from where the driver puts it."""
        found = shutil.which("nvidia-smi")
        if found:
            return found
        for candidate in GPU_PATHS:
            if Path(candidate).is_file():
                return candidate
        return "nvidia-smi"

    def _sample_disk(self) -> None:
        """How full the drive Windows lives on is."""
        if not _IS_WINDOWS:
            return
        now = time.monotonic()
        if now - self._last_disk < DISK_EVERY:
            return
        self._last_disk = now
        drive = os.environ.get("SystemDrive", "C:") + "\\"
        try:
            usage = shutil.disk_usage(drive)
        except (OSError, ValueError):
            self.disk_free = self.disk_percent = None
            return
        if not usage.total:
            return
        self.disk_free = usage.free / (1024 ** 3)
        self.disk_percent = 100.0 * usage.used / usage.total
        self.disk_name = drive.rstrip("\\")

    def _sample_gpu(self) -> None:
        """Load and temperature from nvidia-smi, if this machine has one."""
        if not _IS_WINDOWS:
            return
        now = time.monotonic()
        if now - self._last_gpu < GPU_EVERY:
            return
        self._last_gpu = now
        try:
            done = subprocess.run(
                [self._gpu_command(), f"--query-gpu={GPU_QUERY}",
                 "--format=csv,noheader,nounits"],
                capture_output=True, timeout=4, creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError) as exc:
            self.gpu_name = self.gpu_load = self.gpu_temp = None
            self.gpu_error = type(exc).__name__
            return
        if done.returncode != 0:
            self.gpu_name = self.gpu_load = self.gpu_temp = None
            self.gpu_error = f"nvidia-smi exit {done.returncode}"
            return
        self.gpu_error = ""
        text = done.stdout.decode("utf-8", "replace")
        name, load, temp = parse_gpu(text)
        self.gpu_name, self.gpu_load, self.gpu_temp = name, load, temp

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
