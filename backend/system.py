"""Raspberry Pi telemetry helpers (all degrade gracefully off-device)."""
import re
import shutil
import subprocess


def cpu_temp_c():
    exe = shutil.which("vcgencmd")
    if exe:
        try:
            out = subprocess.run([exe, "measure_temp"], capture_output=True, text=True, timeout=2).stdout
            m = re.search(r"temp=([\d.]+)", out)
            if m:
                return float(m.group(1))
        except Exception:  # noqa: BLE001
            pass
    try:  # generic Linux fallback
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            return int(f.read().strip()) / 1000.0
    except Exception:  # noqa: BLE001
        return None


def memory_mb():
    try:
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k] = int(v.split()[0]) // 1024
        total, avail = info["MemTotal"], info.get("MemAvailable", info.get("MemFree", 0))
        return {"total": total, "available": avail, "used": total - avail}
    except Exception:  # noqa: BLE001
        return None
