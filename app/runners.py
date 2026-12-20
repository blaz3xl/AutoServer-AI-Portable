"""Configuración y arranque de los motores de inferencia (Basalt y llama.cpp)."""
from __future__ import annotations

import contextlib
import http.client
import json
import os
import shutil
from pathlib import Path

import catalog
import hardware
import installer
from as_core import (CACHE, ENGINE_DIR, IS_WIN, ROOT, STATE, client_bin, find_llamacpp_dir, python_exe,
                     read_json, safe_environment, save_json)


def profiles_list() -> list[dict]:
    data = read_json(ROOT / "profiles" / "verified.json", [])
    return data if isinstance(data, list) else []


def _builtin_profile() -> dict:
    return {"id": "default", "key": "balanced", "name": {"es": "Equilibrado", "en": "Balanced"},
            "context": 32768, "output": 8192, "reasoning": "high"}


def profile_by_key(key: str | None) -> dict:
    profs = profiles_list()
    if not profs:
        return _builtin_profile()
    for p in profs:
        if p.get("key") == key or p.get("id") == key:
            return p
    for p in profs:
        if p.get("key") == "balanced":
            return p
    return profs[0]


def profile_auto(hw: dict | None = None) -> dict:
    """Autodetección: el perfil verificado con mayor contexto que cabe en el hardware
    (comparado con los picos de memoria observados en el equipo de verificación).
    Si ninguno cabe, se usa el de menor contexto como mejor esfuerzo."""
    profs = profiles_list()
    if not profs:
        return _builtin_profile()
    if hw is None:
        try:
            hw = hardware.detect()
        except Exception:
            hw = {}
    vram = float(hw.get("gpu_vram_gb") or 0)
    ram = float(hw.get("ram_total_gb") or 0)

    def need(p: dict) -> tuple[float, float]:
        obs = p.get("observed") or {}
        return (float(obs.get("peakVRAMMiB") or 0) / 1024.0,
                float(obs.get("peakSystemRAM") or 0) / (1024.0 ** 3))

    fits = [p for p in profs if vram >= need(p)[0] and ram >= need(p)[1]]
    if fits:
        return max(fits, key=lambda p: int(p.get("context") or 0))
    return min(profs, key=lambda p: int(p.get("context") or 0))


def resolve_profile(cfg: dict, hw: dict | None = None) -> dict:
    """El perfil a usar: el elegido en ajustes o, con 'auto' (valor por defecto), el autodetectado."""
    key = cfg.get("profile")
    if key not in (None, "", "auto"):
        for p in profiles_list():
            if key in (p.get("key"), p.get("id")):
                return p
    return profile_auto(hw)


def active_selection(cfg: dict):
    """Devuelve (model, pack) activos según la configuración."""
    pack_id = cfg.get("model")
    model, pack = catalog.get_pack(pack_id)
    if not pack:
        model, pack = catalog.default_pack()
    if not pack:
        raise RuntimeError("Catálogo de modelos vacío")
    return model, pack


def engine_of(pack: dict) -> str:
    return (pack.get("engine") or "basalt").lower()


def engine_binary_ready(engine: str) -> dict:
    if engine == "basalt":
        d = installer.basalt_launch_dir()
        exe = d / "bin" / client_bin("basalt")
        ok = exe.is_file() and (d / "serve").is_dir()
        py_ok = IS_WIN or os.sys.version_info >= (3, 12)
        return {"ok": bool(ok and py_ok), "exe": str(exe), "reason_key": None if (ok and py_ok) else ("err.python312" if ok else "err.engine_missing")}
    d = find_llamacpp_dir()
    if not d:
        return {"ok": False, "exe": None, "reason_key": "err.engine_missing"}
    return {"ok": (d / client_bin("llama-server")).is_file(), "exe": str(d / client_bin("llama-server")), "reason_key": None}


def engine_env(engine: str, extra: dict | None = None) -> dict:
    env = safe_environment(extra)
    if engine == "basalt":
        d = installer.basalt_launch_dir()
        bins = [str(d / "bin")]
        if not IS_WIN:
            pylibs = ROOT / "runtime" / "pylibs"
            paths = [str(pylibs)] if pylibs.is_dir() else []
            paths += [str(d)]
            if env.get("PYTHONPATH"):
                paths.append(env["PYTHONPATH"])
            env["PYTHONPATH"] = os.pathsep.join(paths)
            old = env.get("LD_LIBRARY_PATH", "")
            env["LD_LIBRARY_PATH"] = os.pathsep.join(bins + ([old] if old else []))
            old = env.get("DYLD_LIBRARY_PATH", "")
            env["DYLD_LIBRARY_PATH"] = os.pathsep.join(bins + ([old] if old else []))
            env["PYTHONNOUSERSITE"] = "1"
    elif engine == "llamacpp":
        d = find_llamacpp_dir()
        if d:
            bins = [str(d)]
            if not IS_WIN:
                old = env.get("LD_LIBRARY_PATH", "")
                env["LD_LIBRARY_PATH"] = os.pathsep.join(bins + ([old] if old else []))
                old = env.get("DYLD_LIBRARY_PATH", "")
                env["DYLD_LIBRARY_PATH"] = os.pathsep.join(bins + ([old] if old else []))
    env["PATH"] = os.pathsep.join([str(ENGINE_DIR / "bin")] + [env.get("PATH", "")])
    return env


def _llamacpp_lib_dirs(env: dict) -> None:
    d = find_llamacpp_dir()
    if not d:
        return
    if IS_WIN:
        with contextlib.suppress(Exception):
            os.add_dll_directory(str(d))
        env["PATH"] = str(d) + os.pathsep + env.get("PATH", "")
    else:
        env["LD_LIBRARY_PATH"] = str(d) + os.pathsep + env.get("LD_LIBRARY_PATH", "")
        env["DYLD_LIBRARY_PATH"] = str(d) + os.pathsep + env.get("DYLD_LIBRARY_PATH", "")


def basalt_config(model: dict, pack: dict, cfg: dict, engine_port: int) -> tuple[dict, dict]:
    """Devuelve (config_json, meta) para Basalt v0.8.0 (config version 2)."""
    b = pack.get("basalt") or {}
    primary = catalog.primary_file(model, pack)
    profile = resolve_profile(cfg)
    base_engine = dict(b.get("engine") or {})
    reasoning = base_engine.pop("reasoning-effort", None) or profile.get("reasoning") or "high"
    if b.get("uses_verified_profile"):
        context = int(cfg.get("context") or profile.get("context") or 32768)
        output = int(profile.get("output") or 8192)
        if profile.get("kv"):
            base_engine["kv"] = profile["kv"]
        if profile.get("drafter"):
            base_engine["drafter"] = profile["drafter"]
        if profile.get("spec") is not None:
            base_engine["spec"] = profile["spec"]
        if profile.get("vram_reserve_mib") is not None:
            base_engine["vram-reserve-mib"] = profile["vram_reserve_mib"]
        reasoning = profile.get("reasoning") or reasoning
        profile_id = profile.get("id")
    else:
        context = int(cfg.get("context") or b.get("context") or base_engine.get("max-context") or 32768)
        output = int(b.get("output") or 4096)
        profile_id = "custom"
    # La elección explícita del usuario manda sobre el valor verificado del perfil.
    if cfg.get("reasoning") in ("low", "high"):
        reasoning = cfg["reasoning"]
    engine_opts = {
        "max-context": context,
        "ple-io": "direct",
        "vram-reserve-mib": 1024,
        "ram-reserve-mib": 3072,
    }
    engine_opts.update(base_engine)
    engine_opts["max-context"] = context
    entry = {
        "model": str(primary),
        "alias": cfg.get("alias") or "qwen-local",
        "gpu": 0,
        "max-running": 1,
        "vision": "off",
        "reasoning-effort": reasoning,
    }
    entry.update(b.get("model_options") or {})
    # La elección explícita del usuario (ajustes) manda sobre el valor del pack: control de visión.
    v = cfg.get("vision")
    if v in ("off", "dynamic", "cpu") or (isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 15):
        entry["vision"] = v
    server = {
        "host": "127.0.0.1",
        "port": int(engine_port),
        "image-remote-only": True,
        "max-payload-mib": 12,
        "totals-file": "off",
    }
    conf = {"version": 2, "models": [entry], "engine": engine_opts, "server": server}
    meta = {"context": context, "output": output, "profile_id": profile_id,
            "profile_key": profile.get("key"), "reasoning": reasoning}
    return conf, meta


def build_launch(pack_id: str | None, cfg: dict, engine_port: int, key_path: str | Path) -> dict:
    """Prepara el comando del motor. Lanza RuntimeError/InstallError si falta algo."""
    if pack_id:
        model, pack = catalog.get_pack(pack_id)
        if not pack:
            raise RuntimeError("Modelo desconocido")
    else:
        model, pack = active_selection(cfg)
    engine = engine_of(pack)
    alias = cfg.get("alias") or "qwen-local"
    primary = catalog.primary_file(model, pack)
    if not primary.is_file():
        raise FileNotFoundError("model")
    ready = engine_binary_ready(engine)
    if not ready["ok"]:
        raise RuntimeError("engine:" + (ready.get("reason_key") or "err.engine_missing"))
    key_path = str(key_path)
    if engine == "basalt":
        d = installer.basalt_launch_dir()
        installer.ensure_runtime_pth()  # auto-reparación: ._pth sin rutas del motor rompe serve/doctor.py
        exe = d / "bin" / client_bin("basalt")
        conf, meta = basalt_config(model, pack, cfg, engine_port)
        conf_path = STATE / "basalt.json"
        save_json(conf_path, conf)
        cmd = [str(exe), "serve", "--python", python_exe(), "--config", str(conf_path), "--api-key-file", key_path]
        env = engine_env("basalt")
        return {"engine": "basalt", "cmd": cmd, "cwd": str(d), "env": env, "meta": meta,
                "model_id": model["id"], "pack_id": pack["id"], "alias": alias,
                "primary": str(primary), "config_path": str(conf_path)}
    # llama.cpp
    d = find_llamacpp_dir()
    exe = d / client_bin("llama-server")
    profile = resolve_profile(cfg)
    base_ctx = int(pack.get("context") or 32768)
    context = int(cfg.get("context") or base_ctx)
    output = int(pack.get("output") or profile.get("output") or 8192)
    st = (installer.engine_state().get("llamacpp") or {})
    variant = st.get("variant") or "cpu"
    gpu_offload = variant != "cpu"
    cmd = [str(exe), "-m", str(primary), "--host", "127.0.0.1", "--port", str(engine_port),
           "--alias", alias, "--api-key-file", key_path, "-c", str(context), "--jinja", "--no-webui",
           "--parallel", "1", "--timeout", "900"]
    if gpu_offload:
        cmd += ["-ngl", "99", "-fa", "auto"]
    else:
        cmd += ["-ngl", "0"]
    env = engine_env("llamacpp")
    _llamacpp_lib_dirs(env)
    meta = {"context": context, "output": output, "profile_id": "llamacpp", "reasoning": "medium", "variant": variant}
    return {"engine": "llamacpp", "cmd": cmd, "cwd": str(d), "env": env, "meta": meta,
            "model_id": model["id"], "pack_id": pack["id"], "alias": alias, "primary": str(primary)}


def probe_engine(engine: str, port: int, key: str, timeout: float = 2.0) -> dict:
    """Comprueba salud y autenticación del motor interno."""
    out = {"health": False, "ready": False, "auth_ok": False, "detail": None}
    try:
        conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=timeout)
        try:
            conn.request("GET", "/health", headers={"Authorization": "Bearer " + key})
            res = conn.getresponse()
            raw = res.read(65536)
            if res.status == 200:
                out["health"] = True
                try:
                    body = json.loads(raw.decode("utf-8", "replace") or "{}")
                except ValueError:
                    body = {}
                if not isinstance(body, dict):
                    body = {}
                if engine == "basalt":
                    out["ready"] = bool(body.get("loaded", True))
                else:
                    out["ready"] = True
        finally:
            conn.close()
    except Exception as e:
        out["detail"] = str(e)[:120]
    if out["health"]:
        try:
            conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=timeout)
            try:
                conn.request("GET", "/v1/models")
                res = conn.getresponse()
                res.read(4096)
                out["auth_ok"] = res.status in (401, 403)
                if res.status == 200:
                    # El motor no exige clave: no lo aceptamos.
                    out["auth_ok"] = False
            finally:
                conn.close()
        except Exception:
            out["auth_ok"] = False
    return out
