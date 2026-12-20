"""Operaciones del panel (API local autenticada con state/panel.token)."""
from __future__ import annotations

import contextlib
import logging
import logging.handlers
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path

import catalog
import clients
import gateway
import hardware
import installer
import network
import runners
import tunnel as tunnel_mod
from as_core import (APP, APP_NAME, APP_VERSION, CFG, CLIENT_DIR, IS_MAC, IS_LINUX, IS_WIN, LOGS, ROOT, STATE,
                     client_bin, credential, ensure_dirs, file_lock, is_wsl, language, load_settings,
                     panel_token, pid_alive, platform_tag, python_exe, read_json, save_json, save_settings,
                     subprocess_kwargs, utc)
from i18n import t as _t

LOG = logging.getLogger("AutoServerPanel")
DAEMON_STATE = STATE / "daemon.json"
STOP_FILE = STATE / "stop.json"
JOB_FILE = STATE / "job.json"

_log_ready = {"ok": False}


def _setup_logging() -> None:
    if _log_ready["ok"]:
        return
    _log_ready["ok"] = True
    LOG.setLevel(logging.INFO)
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        h = logging.handlers.RotatingFileHandler(str(LOGS / "panel.log"), maxBytes=524_288, backupCount=2,
                                                  encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
        LOG.addHandler(h)
        LOG.propagate = False
    except OSError:
        pass


class ApiError(Exception):
    def __init__(self, status: int, key: str, **kw):
        self.status = int(status)
        self.key = key
        self.kw = kw
        super().__init__(key)


def _tr(key: str | None, lang: str, **kw) -> str:
    if not key:
        return ""
    try:
        return _t(key, lang, **kw)
    except Exception:
        return key


def _err_text(key: str | None, detail: str | None, lang: str) -> str:
    if not key:
        return detail or ""
    kw = {"detail": detail or "", "port": detail or "", "engine": "", "platform": platform_tag(),
          "client": "", "name": "", "what": "", "need": "", "free": ""}
    text = _tr(key, lang, **kw)
    if detail and key in ("err.start_failed",) and "{detail}" not in text:
        text += f" ({detail})"
    return text


# ---------------------------------------------------------------------------
# Estado del daemon / trabajos
# ---------------------------------------------------------------------------
def _daemon_raw() -> dict:
    st = read_json(DAEMON_STATE, {})
    return st if isinstance(st, dict) else {}


def _daemon_alive() -> bool:
    st = _daemon_raw()
    pid = int(st.get("pid") or 0)
    return bool(pid and pid_alive(pid) and st.get("status") not in ("stopped", "error", None))


def _daemon_any_alive() -> bool:
    """True si el proceso daemon existe (incluido el estado de error en espera)."""
    st = _daemon_raw()
    pid = int(st.get("pid") or 0)
    return bool(pid and pid_alive(pid) and st.get("status") not in ("stopped", None))


def _wait_pid_dead(pid: int, timeout: float) -> bool:
    deadline = time.time() + timeout
    while pid_alive(pid) and time.time() < deadline:
        time.sleep(0.12)
    return not pid_alive(pid)


def _read_lines(path: Path, lines: int) -> list[str]:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            data = f.readlines()
        return [x.rstrip("\n") for x in data[-lines:]]
    except OSError:
        return []


def active_job() -> dict:
    job = read_json(JOB_FILE, {})
    if not isinstance(job, dict):
        return {}
    status = job.get("status")
    pid = int(job.get("pid") or 0)
    if status in ("queued", "running"):
        if pid and pid_alive(pid):
            return job
        if not pid and time.time() - float(job.get("created") or 0) < 20:
            return job
        job.update(status="error", error_key="err.interrupted", error=None, finished=time.time())
        with contextlib.suppress(OSError):
            save_json(JOB_FILE, job)
    return job


def _job_busy() -> bool:
    job = active_job()
    if job.get("status") not in ("queued", "running"):
        return False
    pid = int(job.get("pid") or 0)
    if pid and pid_alive(pid):
        return True
    # recién lanzado y aún sin pid escrito
    return not pid and time.time() - float(job.get("created") or 0) < 20


_JOB_LOCK = threading.Lock()


def _start_job(op: str, args: dict) -> dict:
    ensure_dirs()
    with _JOB_LOCK:
        if _job_busy():
            raise ApiError(409, "err.busy")
        job = {"id": secrets.token_hex(8), "op": op, "args": args, "status": "queued",
               "created": time.time(), "pid": None, "started": None, "finished": None}
        save_json(JOB_FILE, job)
        try:
            installer.set_progress(task="queued", target=op, status="queued", label=None, percent=0,
                                   done=0, total=None, file=None, file_index=0, files=0, message=None, error=None)
        except Exception:
            pass
        logf = open(LOGS / "worker.out", "ab")
        env = os.environ.copy()
        env["AUTOSERVER_ROOT"] = str(ROOT)
        kw = subprocess_kwargs(detached=True)
        kw.update(stdout=logf, stderr=subprocess.STDOUT, cwd=str(ROOT), env=env)
        try:
            subprocess.Popen([python_exe(), "-B", str(APP / "worker.py"), str(JOB_FILE)], **kw)
        except OSError as e:
            job.update(status="error", error=f"{type(e).__name__}: {str(e)[:160]}", finished=time.time())
            save_json(JOB_FILE, job)
            raise ApiError(500, "err.start_failed", detail=str(e)[:120])
        finally:
            with contextlib.suppress(Exception):
                logf.close()
        LOG.info("Trabajo iniciado: %s %s", op, args)
        return {"ok": True, "job": job}


def _job_info(lang: str) -> dict | None:
    job = active_job()
    if not job:
        return None
    out = dict(job)
    if job.get("status") == "error":
        kw = job.get("error_kw") or {}
        text = _tr(job.get("error_key"), lang, **kw) if job.get("error_key") else (job.get("error") or "")
        out["error_text"] = text
    else:
        out["error_text"] = None
    return out


# ---------------------------------------------------------------------------
# Arranque / parada del servidor
# ---------------------------------------------------------------------------
def _start_daemon() -> dict:
    ensure_dirs()
    st = _daemon_raw()
    pid = int(st.get("pid") or 0)
    if pid and pid_alive(pid) and st.get("status") not in ("stopped", None):
        if st.get("status") == "stopping":
            _wait_pid_dead(pid, 15)
        elif st.get("status") == "error":
            _stop_daemon(10)
        else:
            return {"ok": True, "already": True, "text": _tr("err.running", language())}
    cfg = load_settings()
    lang = language(cfg)
    model, pack = runners.active_selection(cfg)
    if not catalog.installed(model, pack):
        raise ApiError(400, "err.model_not_installed")
    engine = runners.engine_of(pack)
    engine_ready = runners.engine_binary_ready(engine)
    if not engine_ready.get("ok"):
        key = engine_ready.get("reason_key") or "err.engine_missing"
        raise ApiError(400, key, engine="Basalt" if engine == "basalt" else "llama.cpp",
                       platform=platform_tag())
    with contextlib.suppress(OSError):
        STOP_FILE.unlink()
    with contextlib.suppress(OSError):
        DAEMON_STATE.unlink()
    logf = open(LOGS / "daemon.out", "ab")
    env = os.environ.copy()
    env["AUTOSERVER_ROOT"] = str(ROOT)
    kw = subprocess_kwargs(detached=True)
    kw.update(stdout=logf, stderr=subprocess.STDOUT, cwd=str(ROOT), env=env)
    try:
        proc = subprocess.Popen([python_exe(), "-B", str(APP / "daemon.py")], **kw)
    except OSError as e:
        raise ApiError(500, "err.start_failed", detail=str(e)[:120])
    finally:
        with contextlib.suppress(Exception):
            logf.close()
    save_json(DAEMON_STATE, {"pid": proc.pid, "status": "starting", "started_at": time.time(),
                             "updated": time.time(), "stats": {}})
    LOG.info("Daemon lanzado (pid %s) con el pack %s", proc.pid, pack["id"])
    return {"ok": True, "started": True, "pid": proc.pid, "text": _tr("ok.started", lang)}


def _stop_daemon(timeout: float = 12.0) -> dict:
    ensure_dirs()
    dst = _daemon_raw()
    pid = int(dst.get("pid") or 0)
    lang = language()
    if pid and pid_alive(pid):
        with contextlib.suppress(OSError):
            save_json(STOP_FILE, {"at": time.time(), "by": "panel"})
        if not _wait_pid_dead(pid, timeout):
            LOG.warning("El daemon no terminó a tiempo; se fuerza la parada")
            kill_ok = False
            try:
                from as_core import kill_pid
                kill_pid(pid, tree=True)
                kill_ok = _wait_pid_dead(pid, 5)
            except Exception:
                kill_ok = False
            _ = kill_ok
    # restos de procesos hijos
    from as_core import kill_pid
    ep = int(dst.get("engine_pid") or 0)
    if ep and ep != pid and pid_alive(ep):
        kill_pid(ep, tree=True)
    tst = tunnel_mod.read_state()
    tp = int(tst.get("pid") or 0)
    if tp and tp != os.getpid() and pid_alive(tp):
        kill_pid(tp, tree=True)
    with contextlib.suppress(OSError):
        STOP_FILE.unlink()
    if tst.get("status") not in (None, "stopped") or tst.get("pid"):
        tunnel_mod.write_state(status="stopped", base=None, url=None, pid=None, error=None, error_key=None)
    base = {"pid": 0, "status": "stopped", "updated": time.time(), "stats": {}, "lan_active": False}
    for k in ("started_at", "ready_at", "model_id", "pack_id", "model_label", "engine", "alias", "context", "output"):
        if dst.get(k) is not None:
            base[k] = dst[k]
    save_json(DAEMON_STATE, base)
    if dst.get("status") not in (None, "stopped") or pid:
        LOG.info("Servidor detenido")
    return {"ok": True, "stopped": True, "text": _tr("ok.stopped", lang)}


# ---------------------------------------------------------------------------
# Estado completo para la SPA
# ---------------------------------------------------------------------------
def _hw_public(hw: dict) -> dict:
    return {"cpu": hw.get("cpu"), "cores": hw.get("cores"), "ram_total_gb": hw.get("ram_total_gb"),
            "ram_available_gb": hw.get("ram_available_gb"), "disk_free_gb": hw.get("disk_free_gb"),
            "gpus": hw.get("gpus") or [], "gpu_vram_gb": hw.get("gpu_vram_gb"),
            "supports": hw.get("supports") or {}, "platform": hw.get("platform")}


def _profile_public(p: dict, lang: str) -> dict:
    return {"key": p.get("key"), "name": catalog.language_pick(p.get("name"), lang),
            "context": p.get("context"), "output": p.get("output")}


def _profiles_public(lang: str) -> list[dict]:
    out = []
    for p in runners.profiles_list():
        out.append({
            "id": p.get("id"), "key": p.get("key"), "name": catalog.language_pick(p.get("name"), lang),
            "names": p.get("name") or {}, "context": p.get("context"), "output": p.get("output"),
            "reasoning": p.get("reasoning"), "kv": p.get("kv"), "drafter": p.get("drafter"),
            "spec": p.get("spec"), "verified_on": p.get("verified_on"), "observed": p.get("observed") or {},
        })
    return out


def _clients_info(lang: str, cfg: dict | None = None) -> dict:
    det = clients.detect_cached()
    items = det.get("items") if isinstance(det.get("items"), dict) else {}
    out = {}
    for name, meta in clients.CLIENTS.items():
        p = clients.portable_info(name)
        try:
            p.update(clients.portable_update_status(name, cfg))
        except Exception:
            pass
        rows = items.get(name) or []
        opts = []
        if p["installed"]:
            ver = p.get("version") or ""
            opts.append({"id": "portable", "mode": "portable", "distro": None, "path": None,
                         "label": f"{meta['name']} portable" + (f" {ver}" if ver else "")})
        bin_norm = os.path.normcase(p["binary"]) if p.get("binary") else ""
        ver_dir = os.path.dirname(bin_norm) if bin_norm else ""
        for i, r in enumerate(rows):
            rpath = r.get("path") or ""
            if r.get("mode") == "system" and ver_dir and os.path.normcase(rpath).startswith(ver_dir):
                continue  # el binario portable aparece como "sistema" por el PATH; no duplicar
            if r.get("mode") == "wsl":
                label = f"WSL · {r.get('distro')} · {r.get('path')}"
            else:
                loc = {"windows": "Windows", "linux": "Linux", "macos": "macOS", "wsl-native": "WSL"}.get(
                    r.get("location"), "Sistema")
                label = f"{loc} · {r.get('path')}"
            opts.append({"id": f"{r.get('mode')}:{r.get('distro') or r.get('location')}:{i}", "mode": r.get("mode"),
                         "distro": r.get("distro"), "path": r.get("path"), "label": label})
        out[name] = {"name": meta["name"], "portable": p, "detected": rows, "options": opts}
    return {"items": out, "at": det.get("at") or 0}


def _cached_hw() -> dict:
    try:
        return hardware.detect()
    except Exception:
        return {"cpu": "", "cores": 0, "ram_total_gb": 0, "ram_available_gb": 0, "disk_free_gb": 0,
                "gpus": [], "gpu_vram_gb": 0, "supports": {"basalt": False, "llamacpp": True, "metal": False},
                "platform": platform_tag()}


def build_state() -> dict:
    _setup_logging()
    cfg = load_settings()
    lang = language(cfg)
    hw = _cached_hw()
    dst = _daemon_raw()
    alive = _daemon_any_alive()
    if alive:
        status = dst.get("status") or "starting"
    else:
        status = "stopped"
    model, pack = runners.active_selection(cfg)
    ctx = clients._context_info(cfg) if pack else {}
    resolved_profile = runners.resolve_profile(cfg, hw)
    token = cfg["chat"].get("token") or ""
    port = int(cfg.get("port", 8080))
    lan_port = int(cfg.get("lan_port", 8443))
    ip = cfg.get("address") if cfg.get("lan") else None
    lan_front = bool(alive and dst.get("lan_active") and dst.get("address"))
    urls = {
        "panel": f"http://127.0.0.1:{int(cfg.get('panel_port', 8765))}/",
        "local": f"http://127.0.0.1:{port}/",
        "local_v1": f"http://127.0.0.1:{port}/v1",
        "lan": f"https://{ip}:{lan_port}/" if ip else None,
        "lan_v1": f"https://{ip}:{lan_port}/v1" if ip else None,
        "chat_local": f"http://127.0.0.1:{port}/chat/{token}" if token else None,
        "chat_lan": f"https://{ip}:{lan_port}/chat/{token}" if ip and token else None,
    }
    tst = tunnel_mod.read_state()
    tunnel_installed = installer.cloudflared_path() is not None
    t_status = tst.get("status") or "stopped"
    t_error_key = tst.get("error_key")
    if cfg["chat"].get("tunnel"):
        if t_status == "stopped" or not tst.get("status"):
            t_status = "starting" if alive and status in ("starting", "ready") else "pending"
    else:
        if t_status in ("starting", "running") and not (cfg["chat"].get("tunnel")):
            # el daemon lo está parando
            t_status = "stopping" if alive else "stopped"
    t_url = tunnel_mod.chat_url(tst["base"], token) if (t_status == "running" and tst.get("base") and token) else None
    urls["chat_tunnel"] = t_url
    tunnel_state = {
        "status": t_status, "url": t_url, "base": tst.get("base") if t_status == "running" else None,
        "error": tst.get("error"), "error_key": t_error_key, "installed": tunnel_installed,
        "error_text": (_tr(t_error_key, lang) if t_error_key and t_error_key != "missing" else
                       (tst.get("error") or ("cloudflared no está instalado" if t_error_key == "missing" else ""))),
    }
    err_key = dst.get("error_key") if alive else None
    err_detail = dst.get("error") if alive else None
    server = {
        "alive": alive, "status": status, "pid": dst.get("pid") if alive else None,
        "error_key": err_key, "error": err_detail,
        "error_text": _err_text(err_key, err_detail, lang) if err_key or err_detail else None,
        "started_at": dst.get("started_at"), "ready_at": dst.get("ready_at"),
        "uptime": int(time.time() - float(dst.get("ready_at") or dst.get("started_at") or time.time())) if alive else 0,
        "pack_id": dst.get("pack_id") if alive else None, "model_id": dst.get("model_id") if alive else None,
        "model_label": dst.get("model_label") if alive else None, "engine": dst.get("engine") if alive else None,
        "alias": dst.get("alias") if alive else cfg.get("alias"),
        "context": dst.get("context") if alive else ctx.get("context"),
        "output": dst.get("output") if alive else ctx.get("output"),
        "lan_active": bool(alive and dst.get("lan_active")), "address": dst.get("address") if alive else None,
        "lan_error_key": dst.get("lan_error") if alive else None,
        "lan_error_text": _err_text(dst.get("lan_error"), None, lang) if alive and dst.get("lan_error") else None,
        "stats": dst.get("stats") if alive else {},
        "ports": {"local": port, "lan": lan_port, "engine": int(cfg.get("engine_port", 18080))},
    }
    installed = bool(pack and catalog.installed(model, pack))
    active_engine = runners.engine_of(pack) if pack else None
    engine_check = runners.engine_binary_ready(active_engine) if active_engine else {}
    active = {
        "pack_id": pack["id"] if pack else None, "model_id": model["id"] if model else None,
        "name": catalog.display_name(model, pack) if model and pack else None,
        "family": model.get("family") if model else None, "label": pack.get("label") if pack else None,
        "engine": active_engine, "engine_ready": bool(engine_check.get("ok")),
        "engine_reason_key": engine_check.get("reason_key"), "installed": installed,
        "requirements": catalog.requirements_text(model, pack, lang) if model and pack else "",
        "requirements_dict": (pack.get("requirements") or {}) if pack else {},
        "download_bytes": pack.get("download_bytes") if pack else None,
        "context": ctx.get("context"), "output": ctx.get("output"),
        "uses_verified_profile": bool((pack.get("basalt") or {}).get("uses_verified_profile")) if pack else False,
        "profile": cfg.get("profile") or "auto",
        "profile_resolved": _profile_public(resolved_profile, lang),
    }
    engines = installer.engines_status()
    upd = _engine_updates_info(cfg)
    for _ename, _erow in (engines or {}).items():
        _einfo = (upd or {}).get(_ename) or {}
        _erow["latest_tag"] = _einfo.get("latest_tag")
        _erow["update_available"] = bool(_einfo.get("update"))
    _maybe_auto_update_engines(upd, cfg)
    cli_state = _clients_info(lang, cfg)
    lan_check = network.check_lan()
    job = _job_info(lang)
    progress = installer.get_progress()
    state = {
        "app": {"name": APP_NAME, "version": APP_VERSION, "platform": platform_tag(), "wsl": is_wsl(),
                "os": "windows" if IS_WIN else ("macos" if IS_MAC else "linux"), "root": str(ROOT)},
        "lang": lang,
        "settings": cfg,
        "server": server,
        "active": active,
        "urls": urls,
        "tunnel": tunnel_state,
        "lan": {"enabled": bool(cfg.get("lan")), "address": ip, "available": lan_check.get("ok"),
                "reason_key": lan_check.get("reason_key"), "ip": lan_check.get("ip"), "port": lan_port,
                "front_active": lan_front, "firewall": network.firewall_state(),
                "ca_file": str(CLIENT_DIR / "AutoServer-CA.pem"),
                "ca_exists": (CLIENT_DIR / "AutoServer-CA.pem").is_file()},
        "hardware": dict(_hw_public(hw), summary=hardware.summary_text(hw, lang)),
        "engines": engines,
        "tools": {"cloudflared": {"installed": tunnel_installed,
                                   "version": (installer.engine_state().get("cloudflared") or {}).get("version")}},
        "clients": cli_state,
        "profiles": _profiles_public(lang),
        "job": job, "progress": progress,
        "chat": dict(cfg["chat"], token=token),
        "projects_dir": str(ROOT / "projects"),
        "logs": ["daemon", "engine", "gateway", "tunnel", "worker", "daemon.out", "worker.out"],
    }
    return state


# ---------------------------------------------------------------------------
# Operaciones
# ---------------------------------------------------------------------------
def op_state(args: dict) -> dict:
    return {"ok": True, "state": build_state()}


def op_logs(args: dict) -> dict:
    names = {"daemon": "daemon.log", "engine": "engine.log", "gateway": "gateway.log", "tunnel": "tunnel.log",
             "worker": "worker.log", "panel": "panel.log", "daemon.out": "daemon.out", "worker.out": "worker.out"}
    name = str(args.get("name") or "daemon")
    if name not in names:
        raise ApiError(400, "err.invalid")
    try:
        lines_n = max(10, min(int(args.get("lines") or 250), 1500))
    except (TypeError, ValueError):
        lines_n = 250
    return {"ok": True, "name": name, "lines": _read_lines(LOGS / names[name], lines_n)}


def op_server_start(args: dict) -> dict:
    return _start_daemon()


def op_server_stop(args: dict) -> dict:
    return _stop_daemon(12.0)


def op_server_restart(args: dict) -> dict:
    _stop_daemon(12.0)
    res = _start_daemon()
    res["text"] = _tr("ok.started", language())
    return res


def op_setup_start(args: dict) -> dict:
    cfg = load_settings()
    model, pack = runners.active_selection(cfg)
    if not catalog.installed(model, pack):
        return _start_job("setup", {})
    engine = runners.engine_of(pack)
    if not runners.engine_binary_ready(engine)["ok"]:
        return _start_job("install_engine", {"engine": engine})
    return _start_daemon()


def op_job_cancel(args: dict) -> dict:
    from as_core import kill_pid
    job = active_job()
    pid = int(job.get("pid") or 0)
    if job.get("status") in ("queued", "running"):
        if pid and pid_alive(pid):
            kill_pid(pid, tree=True)
            _wait_pid_dead(pid, 4)
        job.update(status="error", error_key="err.interrupted", error=None, finished=time.time())
        save_json(JOB_FILE, job)
        with contextlib.suppress(Exception):
            installer.clear_progress()
    lang = language()
    return {"ok": True, "text": _tr("ok.saved", lang)}


# --------------------------------------------------------------------- modelos
def op_models_list(args: dict) -> dict:
    cfg = load_settings()
    lang = language(cfg)
    hw = _cached_hw()
    custom_ids = {m["id"] for m in catalog.custom_models()}
    out = []
    total_packs = 0
    installed_packs = 0
    for m in catalog.all_models():
        packs = []
        for p in m.get("packs", []):
            engine = catalog.pack_engine(p)
            try:
                fit = hardware._fit_pack(p, hw)
            except Exception:
                fit = {"fits": False, "gpu_fit": False, "cpu_fit": False, "reason_key": "other"}
            inst = catalog.installed(m, p)
            total_packs += 1
            installed_packs += 1 if inst else 0
            files = catalog.pack_files(p)
            packs.append({
                "id": p["id"], "label": p.get("label"), "engine": engine, "format": p.get("format"),
                "source": p.get("source"), "download_bytes": p.get("download_bytes"),
                "requirements": p.get("requirements") or {},
                "requirements_text": catalog.requirements_text(m, p, lang),
                "line": catalog.line_with_requirements(m, p, lang),
                "installed": inst, "active": p["id"] == cfg.get("model"),
                "default": bool(p.get("default")), "recommended": bool(p.get("recommended")),
                "fit": fit, "custom": bool(p.get("custom")), "files": len(files),
                "context": (p.get("basalt") or {}).get("context") or p.get("context"),
                "output": (p.get("basalt") or {}).get("output") or p.get("output"),
            })
        packs.sort(key=lambda x: (0 if x["active"] else 1, 0 if x["default"] else 1, 0 if x["engine"] == "basalt" else 1,
                                  int(x["download_bytes"] or 0)))
        out.append({
            "id": m["id"], "family": m.get("family") or m.get("name"), "vendor": m.get("vendor"),
            "license": m.get("license"), "model_type": m.get("model_type"),
            "params_b": m.get("params_b"), "active_b": m.get("active_b"),
            "notes": catalog.language_pick(m.get("notes"), lang), "links": m.get("links") or {},
            "custom": m["id"] in custom_ids, "packs": packs,
            "has_active": any(p["active"] for p in packs), "has_installed": any(p["installed"] for p in packs),
        })
    default_model, default_pack = catalog.default_pack()
    return {"ok": True, "models": out, "total_packs": total_packs, "installed_packs": installed_packs,
            "default_pack_id": default_pack["id"] if default_pack else None,
            "active_pack_id": cfg.get("model"), "hardware": _hw_public(hw)}


def op_model_activate(args: dict) -> dict:
    pack_id = str(args.get("pack_id") or "")
    model, pack = catalog.get_pack(pack_id)
    if not pack:
        raise ApiError(404, "err.model_unknown")
    lang = language()
    if not catalog.installed(model, pack):
        raise ApiError(400, "err.model_not_installed")
    engine = runners.engine_of(pack)
    ready = runners.engine_binary_ready(engine)
    if not ready["ok"]:
        key = ready.get("reason_key") or "err.engine_missing"
        raise ApiError(400, key, engine="Basalt" if engine == "basalt" else "llama.cpp",
                       platform=platform_tag())
    cfg = load_settings()
    changed = cfg.get("model") != pack_id
    cfg["model"] = pack_id
    if changed:
        cfg["context"] = None
    save_settings(cfg)
    restarted = False
    if changed and _daemon_any_alive():
        was_running = _daemon_alive()
        _stop_daemon(12.0)
        if was_running:
            _start_daemon()
            restarted = True
    lang = language()
    return {"ok": True, "restarted": restarted, "text": _tr("ok.model_active", lang, name=catalog.display_name(model, pack))}


def op_model_install(args: dict) -> dict:
    pack_id = str(args.get("pack_id") or "")
    model, pack = catalog.get_pack(pack_id)
    if not pack:
        raise ApiError(404, "err.model_unknown")
    return _start_job("install_pack", {"pack_id": pack_id})


def op_model_remove(args: dict) -> dict:
    pack_id = str(args.get("pack_id") or "")
    model, pack = catalog.get_pack(pack_id)
    if not pack:
        raise ApiError(404, "err.model_unknown")
    if _job_busy():
        raise ApiError(409, "err.busy")
    dst = _daemon_raw()
    if _daemon_any_alive() and (pack_id == dst.get("pack_id") or pack_id == load_settings().get("model")):
        raise ApiError(400, "err.model_in_use")
    if pack_id == load_settings().get("model"):
        raise ApiError(400, "err.model_in_use")
    installer.remove_pack(pack_id)
    catalog.reload_catalog()
    return {"ok": True, "text": _tr("ok.removed", language())}


def op_model_search(args: dict) -> dict:
    q = str(args.get("query") or "").strip()
    if len(q) < 2:
        raise ApiError(400, "err.invalid")
    lang = language()
    sources = args.get("sources")
    if not isinstance(sources, list):
        sources = ["huggingface", "github", "google"]
    sources = [s for s in sources if s in ("huggingface", "github", "google")]
    res = catalog.search_all(q, sources, lang)
    res["ok"] = True
    res["local"] = catalog.catalog_search(q, lang)[:20]
    return res


def op_model_hf_quants(args: dict) -> dict:
    repo = str(args.get("repo") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ApiError(400, "err.invalid")
    lang = language()
    mtype = args.get("model_type") or catalog.hf_model_type(repo)
    if mtype not in ("dense", "moe"):
        mtype = catalog.hf_model_type(repo)
    try:
        info = catalog.hf_repo_quants(repo, mtype, limit=0)
    except Exception as e:
        raise ApiError(502, "err.hf", detail=f"{type(e).__name__}: {str(e)[:120]}")
    custom = {}
    for m in catalog.custom_models():
        for p in m.get("packs", []):
            if p.get("source") == repo:
                custom[p["id"]] = (m, p)
    quants = []
    for q in info["quants"]:
        tmp = {"requirements": q.get("requirements") or {}, "download_bytes": q.get("download_bytes"),
               "files": q.get("files") or []}
        fake_m = {"family": repo.split("/")[-1]}
        pid = "hf-" + q["id"]
        reg = custom.get(pid)
        quants.append({
            "id": q["id"], "label": q["label"], "download_bytes": q.get("download_bytes"),
            "file_count": len(q.get("files") or []), "requirements": q.get("requirements") or {},
            "requirements_text": catalog.requirements_text(fake_m, tmp, lang),
            "registered": bool(reg), "installed": bool(reg and catalog.installed(reg[0], reg[1])),
            "pack_id": pid if reg else None,
        })
    return {"ok": True, "repo": repo, "model_type": mtype, "quants": quants,
            "url": "https://huggingface.co/" + repo}


def op_model_install_hf(args: dict) -> dict:
    repo = str(args.get("repo") or "").strip()
    quant_id = str(args.get("quant_id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or not re.fullmatch(r"[a-z0-9-]{1,60}", quant_id):
        raise ApiError(400, "err.invalid")
    mtype = args.get("model_type") if args.get("model_type") in ("dense", "moe") else None
    name = str(args.get("name") or "").strip()[:80] or None
    return _start_job("install_hf_quant", {"repo": repo, "quant_id": quant_id, "model_type": mtype, "name": name})


def op_advisor_recommend(args: dict) -> dict:
    lang = language()
    hw = hardware.detect(force=bool(args.get("refresh")))
    cfg = load_settings()
    dst = _daemon_raw()
    running_pack = dst.get("pack_id") if _daemon_any_alive() else None
    active_id = running_pack or cfg.get("model")
    # Las variantes del modelo activo se puntúan primero (abliterated al inicio)
    active_model = None
    if active_id:
        m_act0, _p_act0 = catalog.get_pack(str(active_id))
        active_model = m_act0["id"] if m_act0 else None
    rec = hardware.recommend(hw, lang, 15, active_model=active_model)
    # el pack activo siempre debe verse en la lista
    if active_id and not any(it["pack_id"] == active_id for it in rec["items"]):
        m_act, p_act = catalog.get_pack(active_id)
        if p_act:
            try:
                fit = hardware._fit_pack(p_act, hw)
            except Exception:
                fit = {"fits": False, "gpu_fit": False, "cpu_fit": False, "reason_key": "other",
                       "platform_ok": False, "disk_ok": False}
            rec["items"].insert(0, {
                "model_id": m_act["id"] if m_act else None, "pack_id": p_act["id"],
                "name": catalog.display_name(m_act, p_act) if m_act else p_act.get("label"),
                "engine": runners.engine_of(p_act), "requirements": catalog.requirements_text(m_act, p_act, lang) if m_act else "",
                "fit": fit["fits"], "gpu_fit": fit["gpu_fit"], "cpu_fit": fit["cpu_fit"],
                "reason_key": fit["reason_key"], "platform_ok": fit.get("platform_ok"), "disk_ok": fit.get("disk_ok"),
                "quality": None, "score": -1.0, "default": bool(p_act.get("default")),
                "source": p_act.get("source"), "installed": False, "active": True, "recommended": False,
            })
    for it in rec["items"]:
        m, p = catalog.get_pack(it["pack_id"])
        it["installed"] = bool(m and p and catalog.installed(m, p))
        it["active"] = it["pack_id"] == (running_pack or cfg.get("model"))
        it.pop("baseline", None)
    rec["ok"] = True
    rec["hardware"] = _hw_public(hw)
    return rec


# --------------------------------------------------------------------- motores
def _running_engine() -> str | None:
    """Motor que usa el modelo activo cuando el servidor está en marcha (None si no)."""
    if not _daemon_any_alive():
        return None
    pid = (_daemon_raw() or {}).get("pack_id")
    if not pid:
        return None
    m, p = catalog.get_pack(str(pid))
    if not p:
        return None
    try:
        return runners.engine_of(p)
    except Exception:
        return None


def op_engines_install(args: dict) -> dict:
    engine = str(args.get("engine") or "").lower()
    if engine not in ("basalt", "llamacpp"):
        raise ApiError(400, "err.engine_unknown", engine=engine)
    return _start_job("install_engine", {"engine": engine})


def op_engines_updates(args: dict) -> dict:
    """Comprueba versiones nuevas de los motores en GitHub.
    Cache ~6 h; force=True obliga a consultar de nuevo."""
    force = bool(args.get("force"))
    return {"ok": True, "updates": installer.engine_updates(force=force)}


def op_engines_update(args: dict) -> dict:
    engine = str(args.get("engine") or "").lower()
    if engine not in ("basalt", "llamacpp"):
        raise ApiError(400, "err.engine_unknown", engine=engine)
    if engine == _running_engine():
        raise ApiError(409, "err.engine_in_use", engine=engine)
    return _start_job("update_engine", {"engine": engine})


def _engine_updates_info(cfg: dict) -> dict:
    """Info de actualizaciones de motores. Con auto_update activo hace una comprobación
    perezosa (cache ~6 h, sin red si la cache está fresca); si no, solo lee la cache local."""
    auto = bool((cfg.get("engines") or {}).get("auto_update"))
    if auto:
        try:
            return installer.engine_updates()
        except Exception:
            pass
    try:
        out = {}
        cache = read_json(STATE / "engine_updates.json", None) or {}
        for name in ("basalt", "llamacpp"):
            cur = installer._installed_engine_tag(name)
            latest = (cache.get(name) or {}).get("tag")
            row = {"installed_tag": cur, "latest_tag": latest, "update": False}
            if cur and latest:
                try:
                    row["update"] = installer._version_key(latest) > installer._version_key(cur)
                except Exception:
                    pass
            out[name] = row
        return out
    except Exception:
        return {}


def _maybe_auto_update_engines(upd: dict, cfg: dict) -> None:
    """Con la actualización automática activa, instala actualizaciones de motores cuando
    es seguro (motor no en uso y sin trabajo en curso). No repite el mismo intento en
    6 h. Nunca lanza excepción."""
    try:
        if not bool((cfg.get("engines") or {}).get("auto_update")):
            return
        if _job_busy():
            return
        running = _running_engine()
        path = STATE / "engine_updates.json"
        cache = read_json(path, None) or {}
        changed = False
        for name, row in (upd or {}).items():
            if not row.get("update") or name == running:
                continue
            entry = cache.get(name) or {}
            tried = entry.get("tried") or {}
            if tried.get("tag") == row.get("latest_tag") and time.time() - float(tried.get("at") or 0) < 6 * 3600:
                continue
            entry["tried"] = {"tag": row.get("latest_tag"), "at": time.time()}
            cache[name] = entry
            changed = True
            try:
                _start_job("update_engine", {"engine": name})
                LOG.info("Autoactualización de motor: %s -> %s", name, row.get("latest_tag"))
            except Exception:
                pass
        if changed:
            save_json(path, cache)
    except Exception:
        pass


def op_tool_install(args: dict) -> dict:
    tool = str(args.get("tool") or "").lower()
    if tool != "cloudflared":
        raise ApiError(400, "err.invalid")
    return _start_job("install_tool", {"tool": "cloudflared"})


# --------------------------------------------------------------------- clientes
def op_clients_detect(args: dict) -> dict:
    # forzar siempre un refresco real cuando el panel lo pide
    clients.detect_all(force=True)
    lang = language()
    return {"ok": True, "clients": _clients_info(lang, load_settings())}


def op_clients_install(args: dict) -> dict:
    client = clients.norm_client(str(args.get("client") or ""))
    return _start_job("install_client", {"client": client})


def op_clients_update(args: dict) -> dict:
    client = clients.norm_client(str(args.get("client") or ""))
    if not clients.portable_info(client)["installed"]:
        raise ApiError(400, "err.client_missing", client=clients.CLIENTS[client]["name"])
    return _start_job("update_client", {"client": client})


def op_clients_launch(args: dict) -> dict:
    cfg = load_settings()
    lang = language(cfg)
    _setup_logging()
    try:
        res = clients.launch(
            client=str(args.get("client") or ""),
            mode=str(args.get("mode") or "portable"),
            distro=args.get("distro"),
            project=args.get("project"),
            create_name=args.get("create_name"),
            cfg=cfg, lang=lang,
            perm=args.get("perm"), effort=args.get("effort"),
        )
    except Exception as e:
        # todo intento de apertura queda registrado, también los que fallan
        LOG.info("clientes.launch FALLO client=%s mode=%s: %s: %s",
                 args.get("client"), args.get("mode"), type(e).__name__,
                 getattr(e, "key", None) or str(e)[:200])
        raise
    LOG.info("clientes.launch ok client=%s mode=%s project=%s pid=%s",
             args.get("client"), args.get("mode"), res.get("project"), res.get("pid"))
    text = _tr("ok.client_launched", lang, project=res.get("project"))
    if res.get("updated"):
        text += f" ({_tr('ok.updated', lang)}: {res['updated']})"
    return dict(res, ok=True, text=text)


def op_clients_pick_folder(args: dict) -> dict:
    lang = language()
    _setup_logging()
    try:
        path = clients.pick_folder(title="AutoServer AI · " + ("Carpeta del proyecto" if lang == "es" else "Project folder"),
                                   initial=args.get("initial") or str(ROOT / "projects"))
    except Exception as e:
        LOG.info("clientes.pick_folder FALLO: %s: %s", type(e).__name__,
                 (getattr(e, "kw", {}) or {}).get("detail") or str(e)[:200])
        raise
    LOG.info("clientes.pick_folder -> %s", path or "(cancelado)")
    return {"ok": True, "path": path}


def op_metrics_live(args: dict) -> dict:
    """Métricas en vivo (GPU, CPU, RAM, disco, tok/s) para la barra superior del panel."""
    import live
    return {"ok": True, "metrics": live.metrics()}


# --------------------------------------------------------------------- red / chat
def op_lan_set(args: dict) -> dict:
    enabled = bool(args.get("enabled"))
    cfg = load_settings()
    lang = language(cfg)
    if enabled:
        check = network.check_lan()
        if not check.get("ok"):
            raise ApiError(400, check.get("reason_key") or "err.lan_private")
        ip = check["ip"]
        fw = {"ok": True, "needed": False}
        if IS_WIN:
            fw = network.ensure_windows_firewall(int(cfg.get("lan_port", 8443)), ip, lang)
            if not fw.get("ok"):
                raise ApiError(400, "err.lan_elevation", detail=str(fw.get("detail") or "")[:200])
        try:
            network.ensure_certificate(ip)
        except Exception as e:
            raise ApiError(500, "err.start_failed", detail=f"TLS: {type(e).__name__}")
        cfg["lan"] = True
        cfg["address"] = ip
        save_settings(cfg)
        return {"ok": True, "address": ip, "text": _tr("ok.saved", lang)}
    cfg["lan"] = False
    cfg["address"] = None
    save_settings(cfg)
    if IS_WIN:
        with contextlib.suppress(Exception):
            network.remove_windows_firewall()
    return {"ok": True, "text": _tr("ok.saved", lang)}


def op_firewall_remove(args: dict) -> dict:
    if not IS_WIN:
        return {"ok": True, "text": _tr("ok.firewall_removed", language())}
    res = network.remove_windows_firewall()
    lang = language()
    if not res.get("ok"):
        raise ApiError(400, "err.lan_elevation", detail=str(res.get("detail") or "")[:200])
    return {"ok": True, "text": _tr("ok.firewall_removed", lang)}


def _set_tunnel(enabled: bool) -> None:
    cfg = load_settings()
    lang = language(cfg)
    chat = cfg["chat"]
    alive = _daemon_alive()
    if enabled:
        if not installer.cloudflared_path():
            raise ApiError(400, "err.tunnel_missing", detail="cloudflared")
        tst = tunnel_mod.read_state()
        reset = tst.get("status") == "error" or (tst.get("status") in (None, "stopped") and not chat.get("tunnel"))
        if reset:
            tunnel_mod.write_state(status="stopped", base=None, url=None, pid=None, error=None, error_key=None)
        if not chat.get("tunnel"):
            chat["tunnel"] = True
            save_settings(cfg)
        elif reset:
            save_settings(cfg)  # refrescar mtime para que el daemon lo relea
        return
    if chat.get("tunnel"):
        chat["tunnel"] = False
        save_settings(cfg)
    if not alive:
        tunnel_mod.write_state(status="stopped", base=None, url=None, pid=None, error=None, error_key=None)


def op_tunnel_set(args: dict) -> dict:
    enabled = bool(args.get("enabled"))
    _set_tunnel(enabled)
    lang = language()
    if enabled:
        key = "ok.tunnel_starting" if _daemon_alive() else "ok.tunnel_deferred"
    else:
        key = "ok.tunnel_stopped"
    return {"ok": True, "text": _tr(key, lang)}


def op_chat_rotate(args: dict) -> dict:
    cfg = load_settings()
    cfg["chat"]["token"] = secrets.token_urlsafe(18)
    save_settings(cfg)
    return {"ok": True, "text": _tr("ok.token", language())}


def op_key_get(args: dict) -> dict:
    key = credential(create=True)
    return {"ok": True, "key": key}


def op_key_rotate(args: dict) -> dict:
    credential(rotate=True)
    cfg = load_settings()
    save_settings(cfg)  # despertar al daemon para que recargue la clave
    return {"ok": True, "text": _tr("ok.rotated", language())}


def op_settings_set(args: dict) -> dict:
    changes = args.get("changes") if isinstance(args.get("changes"), dict) else {
        k: v for k, v in args.items() if k != "changes"}
    cfg = load_settings()
    saved = False
    needs_restart = False
    pending_tunnel = None
    for k, v in changes.items():
        if k == "language":
            if v not in ("es", "en", None):
                raise ApiError(400, "err.settings", detail="language")
            cfg["language"] = v
            saved = True
        elif k == "profile":
            keys = ["auto"]
            for p in runners.profiles_list():
                keys += [p.get("key"), p.get("id")]
            if v not in keys:
                raise ApiError(400, "err.profile")
            if cfg.get("profile") != v:
                cfg["profile"] = v
                needs_restart = True
                saved = True
        elif k == "reasoning":
            if v not in ("high", "low"):
                raise ApiError(400, "err.settings", detail="reasoning")
            if cfg.get("reasoning") != v:
                cfg["reasoning"] = v
                needs_restart = True
                saved = True
        elif k == "vision":
            if v in ("off", "dynamic", "cpu"):
                nv = v
            elif isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 15:
                nv = v  # número de GPU para el sidecar de visión (avanzado)
            else:
                raise ApiError(400, "err.settings", detail="vision")
            if cfg.get("vision") != nv:
                cfg["vision"] = nv
                needs_restart = True
                saved = True
        elif k == "alias":
            if not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", v):
                raise ApiError(400, "err.settings", detail="alias")
            if cfg.get("alias") != v:
                cfg["alias"] = v
                needs_restart = True
                saved = True
        elif k == "context":
            if v is None:
                nv = None
            elif isinstance(v, int) and not isinstance(v, bool) and 4096 <= v <= 1048576:
                nv = v
            else:
                raise ApiError(400, "err.settings", detail="context")
            if cfg.get("context") != nv:
                cfg["context"] = nv
                needs_restart = True
                saved = True
        elif k == "port":
            if not isinstance(v, int) or isinstance(v, bool) or not (1024 <= v <= 65535):
                raise ApiError(400, "err.settings", detail="port")
            if cfg.get("port") != v:
                cfg["port"] = v
                needs_restart = True
                saved = True
        elif k == "chat":
            if not isinstance(v, dict):
                raise ApiError(400, "err.settings", detail="chat")
            chat = cfg["chat"]
            if "enabled" in v:
                if not isinstance(v["enabled"], bool):
                    raise ApiError(400, "err.settings", detail="enabled")
                chat["enabled"] = v["enabled"]
                saved = True
            if "system_prompt" in v:
                sp = v["system_prompt"]
                if not isinstance(sp, str) or len(sp) > 8000:
                    raise ApiError(400, "err.settings", detail="system_prompt")
                chat["system_prompt"] = sp.strip()
                saved = True
            if "max_tokens" in v:
                mt = v["max_tokens"]
                if not isinstance(mt, int) or isinstance(mt, bool) or not (64 <= mt <= 4096):
                    raise ApiError(400, "err.settings", detail="max_tokens")
                chat["max_tokens"] = mt
                saved = True
            if "tunnel" in v:
                if not isinstance(v["tunnel"], bool):
                    raise ApiError(400, "err.settings", detail="tunnel")
                pending_tunnel = v["tunnel"]
            for bad in ("token",):
                if bad in v:
                    raise ApiError(400, "err.settings", detail=bad)
        elif k == "clients":
            if not isinstance(v, dict):
                raise ApiError(400, "err.settings", detail="clients")
            if "auto_update" in v:
                if not isinstance(v["auto_update"], bool):
                    raise ApiError(400, "err.settings", detail="auto_update")
                cfg["clients"]["auto_update"] = v["auto_update"]
                saved = True
        elif k == "engines":
            if not isinstance(v, dict):
                raise ApiError(400, "err.settings", detail="engines")
            if "auto_update" in v:
                if not isinstance(v["auto_update"], bool):
                    raise ApiError(400, "err.settings", detail="auto_update")
                cfg.setdefault("engines", {})["auto_update"] = bool(v["auto_update"])
                saved = True
        else:
            raise ApiError(400, "err.settings", detail=str(k)[:40])
    if saved:
        save_settings(cfg)
    if pending_tunnel is not None:
        _set_tunnel(pending_tunnel)
    restarted = False
    if needs_restart and _daemon_alive():
        _stop_daemon(12.0)
        _start_daemon()
        restarted = True
    lang = language()
    return {"ok": True, "restarted": restarted, "text": _tr("ok.saved", lang)}


def op_panel_quit(args: dict) -> dict:
    with contextlib.suppress(Exception):
        _stop_daemon(10.0)
    lang = language()
    return {"ok": True, "quit": True, "text": _tr("ok.quit", lang)}


OPERATIONS = {
    "state": op_state,
    "logs": op_logs,
    "server.start": op_server_start,
    "server.stop": op_server_stop,
    "server.restart": op_server_restart,
    "setup.start": op_setup_start,
    "job.cancel": op_job_cancel,
    "models.list": op_models_list,
    "model.activate": op_model_activate,
    "model.install": op_model_install,
    "model.remove": op_model_remove,
    "model.search": op_model_search,
    "model.hf_quants": op_model_hf_quants,
    "model.install_hf": op_model_install_hf,
    "advisor.recommend": op_advisor_recommend,
    "engines.install": op_engines_install,
    "engines.updates": op_engines_updates,
    "engines.update": op_engines_update,
    "tool.install": op_tool_install,
    "clients.detect": op_clients_detect,
    "clients.install": op_clients_install,
    "clients.update": op_clients_update,
    "clients.launch": op_clients_launch,
    "clients.pick_folder": op_clients_pick_folder,
    "metrics.live": op_metrics_live,
    "lan.set": op_lan_set,
    "firewall.remove": op_firewall_remove,
    "tunnel.set": op_tunnel_set,
    "chat.rotate": op_chat_rotate,
    "key.get": op_key_get,
    "key.rotate": op_key_rotate,
    "settings.set": op_settings_set,
    "panel.quit": op_panel_quit,
}


def dispatch(op: str, args: dict | None) -> dict:
    fn = OPERATIONS.get(op)
    if fn is None:
        raise ApiError(404, "err.unknown")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise ApiError(400, "err.invalid")
    try:
        return fn(args)
    except ApiError:
        raise
    except installer.InstallError as e:
        raise ApiError(400, e.key, **(e.kw or {})) from None


def error_payload(status: int, key: str, kw: dict, lang: str) -> tuple[int, dict]:
    return status, {"ok": False, "error_key": key, "error_kw": kw or {}, "error": _tr(key, lang, **(kw or {}))}
