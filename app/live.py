"""Métricas de hardware y del servidor en tiempo real para el panel.

Reúne, solo de lectura y sin modificar nada del sistema:
- GPU NVIDIA: uso, VRAM, temperatura, watts y reloj (nvidia-smi).
- CPU: porcentaje de uso (GetSystemTimes en Windows, /proc/stat en Linux).
- RAM: uso total y disponible (GlobalMemoryStatusEx / /proc/meminfo).
- Disco: espacio libre de la carpeta portable.
- Velocidad del modelo: tok/s de generación y prefill de la última petición
  (los calcula la pasarela y los deja en state/daemon.json).

Los resultados se cachean ~1,5 s para que el sondeo frecuente del panel no
acumule coste (nvidia-smi tarda ~200 ms).
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import threading
import time
from ctypes import wintypes

from as_core import IS_WIN, ROOT, STATE, read_json, run_capture

_TTL = 1.5          # segundos de caché
_STALE_S = 300.0    # una petición con más de 5 min ya no se muestra como "ahora"
_LOCK = threading.Lock()
_CACHE: dict = {"at": 0.0, "data": None}
_PREV: dict = {"idle": None, "total": None}


# ---------------------------------------------------------------------- GPU
def _nvidia_smi_exe() -> str | None:
    exe = shutil.which("nvidia-smi")
    if IS_WIN:
        cand = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe")
        if os.path.isfile(cand):
            exe = cand
    return exe


def _num(value) -> float | None:
    s = str(value or "").strip()
    if not s or "N/A" in s:
        return None
    try:
        return float(re.sub(r"[^0-9.\-]", "", s))
    except ValueError:
        return None


def _gpu_metrics() -> list[dict]:
    exe = _nvidia_smi_exe()
    if not exe:
        return []
    q = ("utilization.gpu,memory.used,memory.total,temperature.gpu,"
         "power.draw,clocks.current.graphics,power.limit")
    code, out, _ = run_capture([exe, "--query-gpu=" + q, "--format=csv,noheader,nounits"], timeout=6)
    if code != 0 or not (out or "").strip():
        return []
    gpus = []
    for i, line in enumerate(out.strip().splitlines()):
        parts = [x.strip() for x in line.split(",")]
        if len(parts) < 4:
            continue
        gpus.append({
            "index": i,
            "util_pct": _num(parts[0]),
            "mem_used_mb": _num(parts[1]),
            "mem_total_mb": _num(parts[2]),
            "temp_c": _num(parts[3]),
            "power_w": _num(parts[4]) if len(parts) > 4 else None,
            "clock_mhz": _num(parts[5]) if len(parts) > 5 else None,
            "power_limit_w": _num(parts[6]) if len(parts) > 6 else None,
        })
    return gpus


# ---------------------------------------------------------------------- CPU
class _FILETIME(ctypes.Structure):
    _fields_ = [("lo", wintypes.DWORD), ("hi", wintypes.DWORD)]


def _cpu_sample_win():
    idle, kern, user = _FILETIME(), _FILETIME(), _FILETIME()
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
        return None

    def ft(t):
        return (t.hi << 32) | t.lo

    # kernel ya incluye idle
    return ft(idle), ft(kern) + ft(user)


def _cpu_sample_linux():
    try:
        with open("/proc/stat", "r", encoding="utf-8", errors="replace") as f:
            parts = [int(x) for x in f.readline().split()[1:]]
    except Exception:
        return None
    if len(parts) < 4:
        return None
    idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
    return idle, sum(parts)


def _cpu_pct() -> float | None:
    """Uso de CPU entre dos muestras consecutivas (la primera devuelve None)."""
    if IS_WIN:
        s = _cpu_sample_win()
    elif os.path.exists("/proc/stat"):
        s = _cpu_sample_linux()
    else:
        s = None
    if not s:
        return None
    idle, total = s
    prev_idle, prev_total = _PREV["idle"], _PREV["total"]
    _PREV["idle"], _PREV["total"] = idle, total
    if prev_idle is None or total <= prev_total:
        return None
    d_total = total - prev_total
    if d_total <= 0:
        return None
    return max(0.0, min(100.0, (1.0 - (idle - prev_idle) / d_total) * 100.0))


# ---------------------------------------------------------------------- RAM
class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def _mem_metrics() -> dict | None:
    total = avail = None
    if IS_WIN:
        m = _MEMORYSTATUSEX()
        m.dwLength = ctypes.sizeof(m)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            total, avail = m.ullTotalPhys, m.ullAvailPhys
    else:
        try:
            info: dict = {}
            with open("/proc/meminfo", "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    k, _, v = line.partition(":")
                    bits = v.split()
                    if bits:
                        info[k.strip()] = int(bits[0]) * 1024
            total, avail = info.get("MemTotal"), info.get("MemAvailable")
        except Exception:
            return None
    if not total:
        return None
    return {"total_gb": round(total / 2**30, 1), "avail_gb": round((avail or 0) / 2**30, 1),
            "used_pct": round((1.0 - (avail or 0) / total) * 100.0, 1)}


# ------------------------------------------------------------------- disco
def _disk_metrics() -> dict | None:
    try:
        d = shutil.disk_usage(str(ROOT))
    except OSError:
        return None
    if not d.total:
        return None
    return {"free_gb": round(d.free / 2**30, 1), "total_gb": round(d.total / 2**30, 1),
            "used_pct": round((1.0 - d.free / d.total) * 100.0, 1)}


# ------------------------------------------------- velocidad del modelo
def _gen_metrics() -> dict:
    out: dict = {}
    try:
        st = read_json(STATE / "daemon.json", {}) or {}
    except Exception:
        st = {}
    stats = st.get("stats") or {}
    if stats.get("active") is not None:
        out["active"] = stats.get("active")
    last = stats.get("last") or {}
    at = _num(last.get("at")) or 0.0
    if last and at and time.time() - at <= _STALE_S:
        gen = _num(last.get("predicted_per_second"))
        pre = _num(last.get("prompt_per_second"))
        if gen is not None:
            out["gen_tps"] = round(gen, 1)
        if pre is not None:
            out["prefill_tps"] = round(pre, 1)
        out["last_at"] = at
    return out


# ------------------------------------------------------------------- API
def metrics(force: bool = False) -> dict:
    now = time.time()
    with _LOCK:
        if not force and _CACHE["data"] is not None and now - _CACHE["at"] < _TTL:
            return _CACHE["data"]
    data = {"at": now, "gpus": _gpu_metrics(), "cpu_pct": _cpu_pct(),
            "mem": _mem_metrics(), "disk": _disk_metrics()}
    data.update(_gen_metrics())
    with _LOCK:
        _CACHE.update(at=now, data=data)
    return data
