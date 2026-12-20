"""Detección de hardware y asesor de modelos adecuados.

Plataformas: Windows, Linux (incluido WSL) y macOS; GPU NVIDIA, Apple, AMD/Intel
o solo CPU. No modifica nada del sistema: solo consulta.
"""
from __future__ import annotations

import contextlib
import ctypes
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time

from as_core import (IS_LINUX, IS_MAC, IS_WIN, ROOT, creation_flags_no_window, load_settings,
                     platform_tag, run_capture)

_CACHE = {"at": 0.0, "data": None}
_LOCK = threading.Lock()
CACHE_SECONDS = 20

# Calidad orientativa (0-100) por familia, usada solo para ordenar recomendaciones.
QUALITY = {
    "qwen4-35b-a3b": 95, "qwen3.8-flash-next": 100, "deepseek-v4.1-flash": 98, "hy4-flash": 97,
    "mistral-5-nano": 90, "ernie-5.5-flash": 88, "qwen3.8-27b": 88, "inkling-2-mini": 86,
    "qwen3.6-35b-a3b": 84, "gemma-4-31b": 82, "gemma-4-26b-a4b": 80, "gemma-4-12b": 72,
    "qwen3.5-9b": 62, "qwen3.5-4b": 52, "gemma-4-e4b": 46, "ornith-1.5-9b": 56,
}


def _ram_bytes() -> int:
    try:
        if IS_WIN:
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            st = MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(st)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return int(st.ullTotalPhys)
        if IS_MAC:
            code, out, _ = run_capture(["sysctl", "-n", "hw.memsize"], timeout=5)
            return int(out.strip()) if code == 0 and out.strip().isdigit() else 0
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) * 1024
    except Exception:
        pass
    return 0


def _cpu_name() -> str:
    try:
        if IS_WIN:
            return os.environ.get("PROCESSOR_IDENTIFIER") or platform.processor() or "CPU"
        if IS_MAC:
            code, out, _ = run_capture(["sysctl", "-n", "machdep.cpu.brand_string"], timeout=5)
            if code == 0 and out.strip():
                return out.strip()
        else:
            with open("/proc/cpuinfo", "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    if line.lower().startswith("model name"):
                        return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return platform.processor() or platform.machine() or "CPU"


def nvidia_gpus() -> list[dict]:
    exe = shutil.which("nvidia-smi")
    if IS_WIN:
        cand = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe")
        if os.path.exists(cand):
            exe = cand
    if not exe:
        return []
    queries = [
        "name,memory.total,driver_version,compute_cap",
        "name,memory.total,driver_version",
    ]
    for q in queries:
        code, out, _ = run_capture([exe, "--query-gpu=" + q, "--format=csv,noheader,nounits"], timeout=8)
        if code != 0 or not out.strip():
            continue
        gpus = []
        for line in out.strip().splitlines():
            parts = [x.strip() for x in line.split(",")]
            if len(parts) < 3:
                continue
            name = parts[0]
            try:
                vram_mb = float(re.sub(r"[^0-9.]", "", parts[1]) or 0)
            except ValueError:
                vram_mb = 0
            driver = parts[2]
            cap = parts[3] if len(parts) > 3 else ""
            if not cap:
                code2, out2, _ = run_capture([exe, "--query-gpu=compute_cap", "--format=csv,noheader,nounits"], timeout=6)
                if code2 == 0 and out2.strip():
                    cap = out2.strip().splitlines()[0].strip()
            gpus.append({
                "vendor": "nvidia", "name": name,
                # Redondeo a GB nominales (12227 MiB -> 12 GB, 16376 MiB -> 16 GB)
                "vram_gb": int(round(vram_mb / 1024.0)),
                "driver": driver, "compute_cap": cap,
            })
        if gpus:
            return gpus
    return []


def _other_gpus() -> list[dict]:
    gpus: list[dict] = []
    if IS_MAC:
        code, out, _ = run_capture(["system_profiler", "SPDisplaysDataType", "-json"], timeout=12)
        if code == 0:
            try:
                data = json.loads(out)
                for item in data.get("SPDisplaysDataType", []) or []:
                    name = item.get("sppci_model") or item.get("_name") or "Apple GPU"
                    vram = 0.0
                    raw = str(item.get("spdisplays_vram") or item.get("_spdisplays_vram") or "")
                    m = re.search(r"([\d.]+)\s*(GB|MB)", raw, re.I)
                    if m:
                        vram = float(m.group(1)) / (1024.0 if m.group(2).upper() == "MB" else 1.0)
                    vendor = "apple" if ("apple" in name.lower() or platform.machine().lower() in ("arm64", "aarch64")) else "other"
                    gpus.append({"vendor": vendor, "name": name, "vram_gb": round(vram, 1),
                                 "driver": "", "compute_cap": "", "unified_memory": vendor == "apple"})
            except Exception:
                pass
        if not gpus and platform.machine().lower() in ("arm64", "aarch64"):
            gpus.append({"vendor": "apple", "name": "Apple Silicon (Metal)", "vram_gb": 0.0,
                         "driver": "", "compute_cap": "", "unified_memory": True})
        return gpus
    if IS_WIN:
        script = ("Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,DriverVersion | ConvertTo-Json -Compress")
        code, out, _ = run_capture(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], timeout=15)
        if code == 0 and out.strip():
            try:
                data = json.loads(out)
                if isinstance(data, dict):
                    data = [data]
                for d in data:
                    name = str(d.get("Name") or "GPU")
                    if "microsoft basic" in name.lower():
                        continue
                    vram = float(d.get("AdapterRAM") or 0) / (1024.0 ** 3)
                    if vram > 200:  # AdapterRAM suele desbordarse a 4 GB en tarjetas grandes
                        vram = 4.0
                    low = name.lower()
                    vendor = "amd" if ("amd" in low or "radeon" in low) else ("intel" if "intel" in low else "other")
                    gpus.append({"vendor": vendor, "name": name, "vram_gb": round(vram, 1),
                                 "driver": str(d.get("DriverVersion") or ""), "compute_cap": ""})
            except Exception:
                pass
        return gpus
    # Linux: lspci si está disponible
    if shutil.which("lspci"):
        code, out, _ = run_capture(["lspci"], timeout=5)
        if code == 0:
            for line in out.splitlines():
                if re.search(r"VGA compatible controller|3D controller|Display controller", line, re.I):
                    name = line.split(":", 2)[-1].strip()
                    low = name.lower()
                    vendor = "amd" if ("amd" in low or "radeon" in low or "ati" in low) else ("intel" if "intel" in low else "other")
                    gpus.append({"vendor": vendor, "name": name, "vram_gb": 0.0, "driver": "", "compute_cap": ""})
    return gpus


def _is_blackwell(gpu: dict) -> bool:
    cap = str(gpu.get("compute_cap") or "").strip()
    if cap:
        try:
            major = int(float(cap.split(".")[0]))
            if major == 12:
                return True
        except ValueError:
            pass
    low = (gpu.get("name") or "").lower()
    return any(k in low for k in ("rtx 50", "blackwell", "b200", "gb200", "b100", "rtx pro 6000", "rtx pro 5000"))


def _driver_major(gpu: dict) -> int:
    m = re.match(r"(\d+)", str(gpu.get("driver") or ""))
    return int(m.group(1)) if m else 0


def _llamacpp_variant(tag: str, hw_gpu: list[dict], is_mac: bool) -> str | None:
    if is_mac:
        return "macos-arm64"
    if not tag.startswith(("windows-", "linux-")):
        return None
    if tag.startswith("windows-arm64"):
        return "windows-arm64"
    if tag.startswith("windows-x64"):
        return "windows-x64"
    if tag.startswith("linux-arm64"):
        return "linux-arm64"
    if tag.startswith("linux-x64"):
        return "linux-x64"
    return None


def detect(force: bool = False) -> dict:
    with _LOCK:
        if not force and _CACHE["data"] is not None and time.time() - _CACHE["at"] < CACHE_SECONDS:
            return _CACHE["data"]
    tag = platform_tag()
    ram = _ram_bytes()
    cpu = _cpu_name()
    nv = nvidia_gpus()
    gpus = nv + (_other_gpus() if not nv else [])
    if IS_MAC:
        for g in gpus:
            if g.get("vendor") == "apple" and not g.get("vram_gb"):
                g["vram_gb"] = round(ram / (1024.0 ** 3), 1)
    max_vram = max([g.get("vram_gb", 0.0) for g in gpus] or [0.0])
    if IS_MAC and any(g.get("vendor") == "apple" for g in gpus):
        # Memoria unificada: el modelo puede usar hasta ~70 % de la RAM en GPU.
        max_vram = max(max_vram, round(ram * 0.7 / (1024.0 ** 3), 1))
    try:
        du = shutil.disk_usage(str(ROOT))
        disk_total, disk_free = du.total, du.free
    except OSError:
        disk_total, disk_free = 0, 0
    blackwell = any(_is_blackwell(g) for g in nv)
    cuda13 = any(_driver_major(g) >= 580 for g in nv) if nv else False
    # En Linux dentro de WSL no hay GPU visible normalmente; se informa tal cual.
    linux = IS_LINUX
    basalt_platform = tag in ("windows-x64", "windows-arm64", "linux-x64", "linux-arm64")
    supports_basalt = bool(nv and blackwell and cuda13 and basalt_platform and not (linux and "microsoft" in platform.release().lower()))
    llamacpp_tag = _llamacpp_variant(tag, nv, IS_MAC)
    nvidia_cuda_tag = None
    if nv and llamacpp_tag:
        nvidia_cuda_tag = "cuda13" if (IS_MAC or tag.startswith(("windows-", "linux-"))) else "cuda"
    info = {
        "os": "windows" if IS_WIN else ("macos" if IS_MAC else "linux"),
        "platform": tag,
        "arch": platform.machine(),
        "hostname": platform.node(),
        "cpu": cpu,
        "cores": os.cpu_count() or 1,
        "ram_total_gb": round(ram / (1024.0 ** 3), 1),
        "ram_available_gb": round(_available_ram() / (1024.0 ** 3), 1),
        "disk_free_gb": round(disk_free / (1024.0 ** 3), 1),
        "disk_total_gb": round(disk_total / (1024.0 ** 3), 1),
        "gpus": gpus,
        "gpu_vram_gb": round(max_vram, 1),
        "nvidia": bool(nv),
        "blackwell": bool(blackwell),
        "cuda13_driver": bool(cuda13),
        "metal": bool(IS_MAC and any(g.get("vendor") == "apple" for g in gpus)),
        "supports": {
            "basalt": supports_basalt,
            "llamacpp": bool(llamacpp_tag),
            "metal": bool(IS_MAC and platform.machine().lower() in ("arm64", "aarch64")),
        },
        "llamacpp_platform": llamacpp_tag,
        "llamacpp_variant_hint": ("metal" if IS_MAC else ("cuda" if nv else "cpu")),
        "detected": round(time.time(), 1),
    }
    if IS_MAC and platform.machine().lower() not in ("arm64", "aarch64"):
        info["supports"]["llamacpp"] = False
    _CACHE.update({"at": time.time(), "data": info})
    return info


def _available_ram() -> int:
    try:
        if IS_LINUX:
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        return int(line.split()[1]) * 1024
        if IS_WIN:
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            st = MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(st)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return int(st.ullAvailPhys)
    except Exception:
        pass
    return 0


def _close(actual: float, need: float) -> bool:
    """True si 'actual' satisface 'need' con una pequeña tolerancia. El hardware real
    reporta menos de lo nominal (32 GB físicos -> ~31.2 GB visibles; 12 GB de VRAM ->
    12288 MiB redondeados), así que comparar de forma estricta marca "no cabe" packs
    que sí funcionan."""
    if need <= 0:
        return True
    return actual >= need - max(0.5, need * 0.03)


def _fit_pack(pack: dict, hw: dict) -> dict:
    r = pack.get("requirements") or {}
    engine = (pack.get("engine") or "basalt").lower()
    vram = float(r.get("min_vram_gb") or 0)
    ram = float(r.get("min_ram_gb") or 0)
    disk = float(r.get("disk_gb") or 0)
    cpu_ram = float(r.get("cpu_only_ram_gb") or 0)
    disk_ok = hw["disk_free_gb"] >= disk + 3
    gpu = hw.get("gpu_vram_gb") or 0
    ram_total = hw.get("ram_total_gb") or 0
    gpu_fit = bool(hw.get("gpus")) and _close(gpu, vram) and _close(ram_total, ram)
    cpu_fit = engine == "llamacpp" and cpu_ram > 0 and _close(ram_total, cpu_ram)
    platform_ok = False
    if engine == "basalt":
        platform_ok = bool(hw["supports"]["basalt"])
        cpu_fit = False
    elif engine == "llamacpp":
        platform_ok = bool(hw["supports"]["llamacpp"])
    if engine == "basalt":
        fits = bool(platform_ok and gpu_fit and disk_ok)
    else:
        fits = bool(platform_ok and disk_ok and (gpu_fit or cpu_fit))
    reason_key = "ok"
    if not fits:
        if not platform_ok:
            reason_key = "platform"
        elif not disk_ok:
            reason_key = "disk"
        elif not gpu_fit and not cpu_fit:
            if not _close(ram_total, ram):
                reason_key = "ram"
            else:
                reason_key = "vram"
        else:
            reason_key = "other"
    return {"fits": fits, "gpu_fit": gpu_fit, "cpu_fit": cpu_fit, "reason_key": reason_key, "platform_ok": platform_ok, "disk_ok": disk_ok}


def recommend(hw: dict, lang: str = "es", limit: int = 24, active_model: str | None = None) -> dict:
    from catalog import all_packs, display_name, requirements_text, pack_engine

    rows = []
    best = None
    for model, pack in all_packs():
        fit = _fit_pack(pack, hw)
        mid = model["id"]
        quality = QUALITY.get(mid, 60)
        engine = pack_engine(pack)
        score = quality
        # Variantes del modelo activo primero; entre ellas, las abliterated (sin censura) al inicio
        if active_model and mid == active_model:
            score += 40
            hay = ((pack.get("id") or "") + " " + (pack.get("source") or "") + " " + (pack.get("label") or "")).lower()
            if "abliterated" in hay:
                score += 25
        if fit["fits"]:
            score += 60
            if engine == "basalt":
                score += 8
            if pack.get("default"):
                score += 10
            if fit["gpu_fit"]:
                score += 6
            else:
                score -= 12  # solo CPU: funciona pero lento
            margin_vram = (hw.get("gpu_vram_gb") or 0) - float((pack.get("requirements") or {}).get("min_vram_gb") or 0)
            if fit["gpu_fit"] and margin_vram < 2:
                score -= 2
        else:
            score -= 100 if fit["reason_key"] != "platform" else 80
        row = {
            "model_id": mid, "pack_id": pack["id"], "name": display_name(model, pack),
            "engine": engine, "requirements": requirements_text(model, pack, lang),
            "fit": fit["fits"], "gpu_fit": fit["gpu_fit"], "cpu_fit": fit["cpu_fit"],
            "reason_key": fit["reason_key"], "platform_ok": fit["platform_ok"], "disk_ok": fit["disk_ok"],
            "quality": quality, "score": round(score, 1), "default": bool(pack.get("default")),
            "source": pack.get("source"), "baseline": (model, pack),
        }
        rows.append(row)
        if fit["fits"] and (best is None or row["score"] > best["score"]):
            best = row
    rows.sort(key=lambda r: (-r["score"], r["pack_id"]))
    top = rows[:limit]
    recommended_pack = None
    if best is not None:
        recommended_pack = best["pack_id"]
        for r in rows:
            r["recommended"] = (r["pack_id"] == recommended_pack)
    for r in rows:
        r.pop("baseline", None)
    # Explicación breve
    gpu_txt = ", ".join(f"{g['name']} ({g['vram_gb']:g} GB)" for g in hw.get("gpus", [])) or ("CPU" if lang == "es" else "CPU")
    if lang == "es":
        summary = (f"{hw['cpu']} · {hw['ram_total_gb']:g} GB RAM · {gpu_txt} · {hw['disk_free_gb']:g} GB libres · "
                   f"motor recomendado: {'Basalt' if hw['supports']['basalt'] else 'llama.cpp' if hw['supports']['llamacpp'] else 'ninguno'}")
    else:
        summary = (f"{hw['cpu']} · {hw['ram_total_gb']:g} GB RAM · {gpu_txt} · {hw['disk_free_gb']:g} GB free · "
                   f"recommended engine: {'Basalt' if hw['supports']['basalt'] else 'llama.cpp' if hw['supports']['llamacpp'] else 'none'}")
    return {"hardware_summary": summary, "recommended_pack": recommended_pack, "items": top}


def summary_text(hw: dict, lang: str = "es") -> str:
    return recommend(hw, lang, limit=0)["hardware_summary"]
