"""Clientes de IA (OpenCode, Claude Code y Codex): detección, configuración y lanzamiento.

Todo lo que generan vive dentro de la carpeta portable (data/clients, data/launchers).
Las claves nunca se escriben en archivos de configuración: se pasan por variables de
entorno del proceso hijo (o mediante WSLENV en WSL, sin aparecer en la línea de comandos).
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import catalog
import installer
import runners
from as_core import (CLIENT_DIR, DATA, DEFAULT_ALIAS, IS_MAC, IS_WIN, ROOT, STATE, client_bin, credential,
                     ensure_dirs, is_wsl, load_settings, pid_alive, python_exe, read_json, run_capture,
                     safe_environment, save_json, which)

CLIENTS = {
    "opencode": {"name": "OpenCode", "bin": "opencode"},
    "claude": {"name": "Claude Code", "bin": "claude"},
    "codex": {"name": "Codex", "bin": "codex"},
}
DETECT_TTL = 60
_DETECT_CACHE: dict = {"at": 0.0, "items": None}
_WSL_CACHE: dict = {"at": 0.0, "distros": None}
_WSL_NOTE: dict = {"reason": None}


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------
def norm_client(name: str) -> str:
    n = (name or "").strip().lower()
    if n in ("claude-code", "claudecode", "claude_code"):
        n = "claude"
    if n not in CLIENTS:
        raise installer.InstallError("err.no_client")
    return n


def _state_path() -> Path:
    return STATE / "detections.json"


def _portable_dir_files(name: str) -> list[Path]:
    root = CLIENT_DIR / name
    if not root.is_dir():
        return []
    return sorted([p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")], reverse=True)


def portable_info(name: str) -> dict:
    name = norm_client(name)
    binary = installer.find_client_binary(name)
    st = (installer.engine_state().get("client_" + name) or {})
    version = st.get("version")
    if not version:
        dirs = _portable_dir_files(name)
        version = dirs[0].name if dirs else None
    return {"installed": bool(binary), "binary": str(binary) if binary else None, "version": version}


def _candidates(name: str) -> list[str]:
    exe = CLIENTS[name]["bin"] + (".exe" if IS_WIN else "")
    out: list[str] = []
    found = which(CLIENTS[name]["bin"])
    if found and os.path.isfile(found):
        out.append(found)
    home = Path.home()
    if IS_WIN:
        appdata = os.environ.get("APPDATA") or ""
        local = os.environ.get("LOCALAPPDATA") or ""
        roots = [home / ".local" / "bin", home / ".opencode" / "bin", home / ".claude" / "local",
                 home / ".bun" / "bin", home / ".npm-global", home / "scoop" / "shims",
                 home / "AppData" / "Roaming" / "npm", home / "AppData" / "Local" / "Programs" / "opencode"]
        if appdata:
            roots.append(Path(appdata) / "npm")
        if local:
            roots.append(Path(local) / "Programs" / "opencode")
    else:
        roots = [home / ".local" / "bin", home / ".opencode" / "bin", home / ".claude" / "local",
                 home / ".bun" / "bin", home / ".npm-global" / "bin", home / ".cargo" / "bin",
                 Path("/usr/local/bin"), Path("/opt/homebrew/bin"), Path("/usr/bin")]
    names = [exe]
    if IS_WIN:
        names += [CLIENTS[name]["bin"] + ".cmd", CLIENTS[name]["bin"] + ".bat", CLIENTS[name]["bin"] + ".exe"]
    for r in roots:
        for n in dict.fromkeys(names):
            p = Path(r) / n
            if p.is_file():
                out.append(str(p))
    # eliminar duplicados conservando el orden
    seen = set()
    uniq = []
    for p in out:
        k = os.path.normcase(os.path.abspath(p))
        if k not in seen:
            seen.add(k)
            uniq.append(os.path.abspath(p))
    return uniq


def wsl_distros(force: bool = False) -> list[str]:
    """Distribuciones WSL disponibles (solo Windows)."""
    if not IS_WIN:
        return []
    now = time.time()
    if not force and _WSL_CACHE["distros"] is not None and now - _WSL_CACHE["at"] < DETECT_TTL:
        return list(_WSL_CACHE["distros"])
    exe = shutil.which("wsl.exe") or str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "wsl.exe")
    if not Path(exe).is_file():
        _WSL_CACHE.update(at=now, distros=[])
        return []
    try:
        p = subprocess.run([exe, "-l", "-q"], capture_output=True, timeout=12, stdin=subprocess.DEVNULL,
                           creationflags=0x08000000)
        raw = p.stdout
        text = raw.decode("utf-16-le", "ignore") if b"\x00" in raw[:80] else raw.decode("utf-8", "replace")
        distros = []
        for line in text.replace("\ufeff", "").splitlines():
            d = line.replace("\x00", "").strip()
            if not d or d.lower().startswith(("docker-desktop", "wsl ")):
                continue
            distros.append(d)
        _WSL_CACHE.update(at=now, distros=distros)
        return distros
    except (OSError, subprocess.SubprocessError):
        _WSL_CACHE.update(at=now, distros=[])
        return []


def _wsl_exe(distros: list[str] | None = None) -> str:
    exe = shutil.which("wsl.exe")
    if exe:
        return exe
    return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "wsl.exe")


def wsl_which(distro: str, bin_name: str) -> str | None:
    if not IS_WIN:
        return None
    cmd = [_wsl_exe(), "-d", distro, "--", "bash", "-lc", f"command -v {bin_name} 2>/dev/null || true"]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=12, stdin=subprocess.DEVNULL,
                           creationflags=0x08000000)
        out = p.stdout.decode("utf-8", "replace").strip().splitlines()
        for line in out:
            line = line.strip()
            if line.startswith("/") and " " not in line:
                return line
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def wsl_path(distro: str, win_path: str) -> str | None:
    """Convierte una ruta de Windows en ruta visible dentro de WSL."""
    if not IS_WIN:
        return None
    cmd = [_wsl_exe(), "-d", distro, "--", "wslpath", "-a", "-u", win_path]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=10, stdin=subprocess.DEVNULL,
                           creationflags=0x08000000)
        out = p.stdout.decode("utf-8", "replace").strip().splitlines()
        if out and out[0].startswith("/"):
            return out[0]
    except (OSError, subprocess.SubprocessError):
        pass
    # Respaldo manual: C:\a\b -> /mnt/c/a/b
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", win_path)
    if m:
        rest = m.group(2).replace("\\", "/")
        return f"/mnt/{m.group(1).lower()}/{rest}"
    return None


def detect_cached() -> dict:
    """Último resultado de detección guardado (sin lanzar procesos)."""
    stored = read_json(_state_path(), None)
    if isinstance(stored, dict) and isinstance(stored.get("items"), dict):
        return stored
    return {"at": 0, "items": {}}


def detect_system(name: str, force: bool = False) -> list[dict]:
    """Busca el cliente fuera de la carpeta portable (sistema local y WSL en Windows)."""
    name = norm_client(name)
    now = time.time()
    cache = _DETECT_CACHE["items"]
    if not force and cache is not None and now - _DETECT_CACHE["at"] < DETECT_TTL:
        return list(cache.get(name, []))
    items = detect_all(force=force)
    return list(items.get(name, []))


def detect_all(force: bool = False) -> dict:
    ensure_dirs()
    now = time.time()
    stored = read_json(_state_path(), None) or {}
    if not force and isinstance(stored, dict) and isinstance(stored.get("items"), dict) \
            and now - float(stored.get("at") or 0) < DETECT_TTL:
        _DETECT_CACHE.update(at=float(stored.get("at") or now), items=stored["items"])
        return stored["items"]
    out: dict[str, list[dict]] = {}
    local_kind = "wsl-native" if is_wsl() else ("windows" if IS_WIN else ("macos" if IS_MAC else "linux"))
    for name in CLIENTS:
        rows: list[dict] = []
        for p in _candidates(name)[:4]:
            rows.append({"mode": "system", "location": local_kind, "distro": None, "path": p})
        if IS_WIN:
            for distro in wsl_distros(force=force):
                exe = wsl_which(distro, CLIENTS[name]["bin"])
                if exe:
                    rows.append({"mode": "wsl", "location": "wsl", "distro": distro, "path": exe})
        out[name] = rows
    save_json(_state_path(), {"at": now, "items": out})
    _DETECT_CACHE.update(at=now, items=out)
    return out


# ---------------------------------------------------------------------------
# Autoactualización de clientes portables
# ---------------------------------------------------------------------------
def latest_portable_version(name: str) -> str | None:
    eng = installer.engines_config()["clients"][name]
    if name == "claude":
        cache = read_json(STATE / "claude_version.json", None) or {}
        if cache.get("version") and time.time() - float(cache.get("at") or 0) < 6 * 3600:
            return cache["version"]
        v = installer.claude_version()
        save_json(STATE / "claude_version.json", {"at": time.time(), "version": v})
        return v
    return eng.get("version")


def maybe_update_portable(name: str, lang: str = "es", force: bool = False) -> dict:
    """Actualiza el cliente portable si hay una versión más nueva. Nunca lanza excepción."""
    name = norm_client(name)
    info = portable_info(name)
    if not info["installed"]:
        return {"updated": False, "version": info.get("version")}
    try:
        latest = latest_portable_version(name)
    except Exception:
        return {"updated": False, "version": info.get("version")}
    if not latest or (not force and latest == info.get("version")):
        return {"updated": False, "version": info.get("version")}
    try:
        res = installer.install_client(name, lang)
        # limpiar versiones antiguas del cliente portable dentro de la carpeta
        root = CLIENT_DIR / name
        keep = Path(res["dir"]).name
        for d in list(root.iterdir()) if root.is_dir() else []:
            if d.is_dir() and d.name != keep and not d.name.startswith("."):
                shutil.rmtree(d, ignore_errors=True)
        return {"updated": True, "version": res.get("version")}
    except Exception as e:
        return {"updated": False, "version": info.get("version"), "detail": str(e)[:160]}


def portable_update_status(name: str, cfg: dict | None = None) -> dict:
    """¿Hay una versión nueva del cliente portable? El panel usa esto para mostrar el
    botón de actualizar solo cuando procede. Sin llamadas de red salvo la comprobación
    perezosa de Claude (cache 6 h, reintentos como máximo cada 10 min); OpenCode y
    Codex comparan contra la versión fijada en el catálogo local."""
    name = norm_client(name)
    info = portable_info(name)
    out: dict = {"latest": None, "update_available": False}
    if not info["installed"]:
        return out
    cur = info.get("version")
    latest = None
    try:
        if name == "claude":
            cache = read_json(STATE / "claude_version.json", None) or {}
            if cache.get("version") and time.time() - float(cache.get("at") or 0) < 6 * 3600:
                latest = cache["version"]
            elif cfg is not None and (cfg.get("clients") or {}).get("auto_update", True) \
                    and time.time() - float(cache.get("tried") or 0) > 600:
                # comprobación perezosa (una vez cada 10 min como muy pronto)
                try:
                    save_json(STATE / "claude_version.json", dict(cache, tried=time.time()))
                except Exception:
                    pass
                try:
                    latest_portable_version(name)
                    cache = read_json(STATE / "claude_version.json", None) or {}
                except Exception:
                    cache = {}
                latest = cache.get("version")
        else:
            latest = latest_portable_version(name)
    except Exception:
        latest = None
    if latest and cur and latest != cur:
        out["latest"] = str(latest)
        out["update_available"] = True
    return out


# ---------------------------------------------------------------------------
# Configuración aislada por cliente
# ---------------------------------------------------------------------------
def _context_info(cfg: dict) -> dict:
    model, pack = runners.active_selection(cfg)
    engine = runners.engine_of(pack)
    profile = runners.resolve_profile(cfg)
    if engine == "basalt":
        conf, meta = runners.basalt_config(model, pack, cfg, int(cfg.get("engine_port", 18080)))
        context = int(meta["context"])
        output = int(meta["output"])
        reasoning = bool(meta.get("reasoning"))
    else:
        context = int(cfg.get("context") or pack.get("context") or 32768)
        output = int(pack.get("output") or profile.get("output") or 8192)
        reasoning = False
    vision = engine == "basalt" and str(cfg.get("vision") or "off").strip().lower() not in ("", "off")
    return {"model": model, "pack": pack, "engine": engine, "context": context, "output": output,
            "reasoning": reasoning, "vision": vision, "family": model.get("family") or model.get("id")}


def _client_root(name: str) -> Path:
    d = DATA / "clients" / name
    for sub in ("config", "data", "cache", "state"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    return d


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)


def _norm_effort(effort: str | None) -> str | None:
    """Nivel de esfuerzo válido pedido en el desplegable (None si no aplica)."""
    e = (effort or "").strip().lower()
    return e if e in ("low", "medium", "high") else None


def _opencode_config(cfg: dict, base_root: str, perm: str | None = None,
                     effort: str | None = None) -> tuple[Path, dict]:
    ctx = _context_info(cfg)
    alias = cfg.get("alias") or DEFAULT_ALIAS
    model = ctx["model"]
    caps: dict = {"tools": True, "input": ["text"], "output": ["text"]}
    if ctx.get("vision"):
        caps["input"] = ["text", "image"]
    body: dict = {}
    if ctx["reasoning"]:
        # La plantilla del modelo solo distingue low del resto (high = medium = xhigh = su
        # nivel por defecto), así que se ofrecen los dos niveles realmente distintos.
        caps["reasoning"] = {"supported": True, "effort": ["low", "high"]}
        e = _norm_effort(effort)
        if e is None:
            e = "low" if cfg.get("reasoning") == "low" else "high"
        body["reasoning_effort"] = "low" if e == "low" else "high"
    doc = {
        "$schema": "https://opencode.ai/config.json",
        "providers": {
            "autoserver": {
                "name": "AutoServer AI",
                "env": ["AUTOSERVER_API_KEY"],
                "package": "@opencode/ai/providers/openai-compatible",
                "settings": {
                    "baseURL": base_root.rstrip("/") + "/v1",
                    "apiKey": "{env:AUTOSERVER_API_KEY}",
                    "encoding": "none",
                    "headerTimeout": 360000,
                },
                "models": {
                    alias: {
                        "name": f"{model.get('family') or 'Local'} · AutoServer AI",
                        "limit": {"context": ctx["context"], "input": max(1024, ctx["context"] - ctx["output"]),
                                  "output": ctx["output"]},
                        "capabilities": caps,
                        "body": body,
                    }
                },
            }
        },
    }
    if perm == "auto":
        # El "YOLO" de OpenCode: auto-aprobar edición de archivos, comandos y webfetch.
        doc["permission"] = {"edit": "allow", "bash": "allow", "webfetch": "allow"}
    root = _client_root("opencode")
    path = root / "config" / "opencode.json"
    _write_private(path, json.dumps(doc, ensure_ascii=False, indent=2))
    env = {
        "OPENCODE_CONFIG": str(path),
        "AUTOSERVER_API_KEY": credential(create=False) or "",
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_STATE_HOME": str(root / "state"),
    }
    return path, env


def _claude_config(cfg: dict, base_root: str, perm: str | None = None) -> tuple[Path, dict]:
    alias = cfg.get("alias") or DEFAULT_ALIAS
    ctx = _context_info(cfg)
    root = _client_root("claude")
    cfgdir = root / "config"
    cfgdir.mkdir(parents=True, exist_ok=True)
    seed = cfgdir / ".claude.json"
    if not seed.exists():
        _write_private(seed, json.dumps({"hasCompletedOnboarding": True, "theme": "dark"}, indent=2))
    # "Bypass permissions" del desplegable: equivale a --dangerously-skip-permissions.
    # Se escribe en el settings.json aislado (no persiste fuera de esta carpeta) y se
    # borra en cualquier otro modo para que la elección anterior no arrastre.
    settings_path = cfgdir / "settings.json"
    if perm == "bypass":
        _write_private(settings_path, json.dumps({"permissions": {"defaultMode": "bypassPermissions"}}, indent=2))
    else:
        with contextlib.suppress(OSError):
            settings_path.unlink()
    env = {
        "CLAUDE_CONFIG_DIR": str(cfgdir),
        "ANTHROPIC_BASE_URL": base_root.rstrip("/"),
        "ANTHROPIC_AUTH_TOKEN": credential(create=False) or "",
        "ANTHROPIC_MODEL": alias,
        "ANTHROPIC_SMALL_FAST_MODEL": alias,
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": alias,
        "ANTHROPIC_DEFAULT_SONNET_MODEL": alias,
        "ANTHROPIC_DEFAULT_OPUS_MODEL": alias,
        # El alias local no es un id conocido por Claude Code: sin este aviso asume
        # 1M de contexto y la sesión crece más allá del límite real del motor.
        "CLAUDE_CODE_MAX_CONTEXT_TOKENS": str(ctx["context"]),
        "DISABLE_AUTOUPDATER": "1",
        "DISABLE_TELEMETRY": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }
    return seed, env


def _toml_str(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=True)


def _codex_config(cfg: dict, base_root: str, project: str | None = None, perm: str | None = None,
                  effort: str | None = None) -> tuple[Path, dict]:
    alias = cfg.get("alias") or DEFAULT_ALIAS
    root = _client_root("codex")
    cfgdir = root / "config"
    cfgdir.mkdir(parents=True, exist_ok=True)
    e = _norm_effort(effort)
    effort_val = e or ("low" if cfg.get("reasoning") == "low" else "high")
    lines = [
        "# Generado por AutoServer AI (portable). No contiene claves.",
        f"model = {_toml_str(alias)}",
        'model_provider = "autoserver"',
        "# Nivel de razonamiento: minimal, low, medium o high.",
        f"model_reasoning_effort = {_toml_str(effort_val)}",
    ]
    if perm == "yolo":
        # El "YOLO" de Codex: sin confirmaciones de aprobación y sin sandbox.
        lines += ['# Modo YOLO elegido al abrir desde el panel.',
                  'approval_policy = "never"',
                  'sandbox_mode = "danger-full-access"']
    lines += [
        "",
        "[model_providers.autoserver]",
        'name = "AutoServer AI"',
        f"base_url = {_toml_str(base_root.rstrip('/') + '/v1')}",
        'env_key = "AUTOSERVER_API_KEY"',
        'wire_api = "responses"',
        "",
    ]
    if project:
        lines += [f"[projects.{_toml_str(project)}]", 'trust_level = "trusted"', ""]
    path = cfgdir / "config.toml"
    _write_private(path, "\n".join(lines))
    env = {
        "CODEX_HOME": str(cfgdir),
        "AUTOSERVER_API_KEY": credential(create=False) or "",
    }
    return path, env


def prepare_config(client: str, cfg: dict, base_root: str, project: str | None = None,
                   perm: str | None = None, effort: str | None = None) -> dict:
    """Escribe la configuración aislada del cliente y devuelve las variables de entorno."""
    client = norm_client(client)
    if client == "opencode":
        _, env = _opencode_config(cfg, base_root, perm=perm, effort=effort)
    elif client == "claude":
        _, env = _claude_config(cfg, base_root, perm=perm)
    else:
        _, env = _codex_config(cfg, base_root, project, perm=perm, effort=effort)
    env = {k: v for k, v in env.items() if v != ""}
    # Certificado local para HTTPS en LAN (Node, curl, Python...)
    ca = CLIENT_DIR / "AutoServer-CA.pem"
    if ca.is_file():
        env["NODE_EXTRA_CA_CERTS"] = str(ca)
        env["SSL_CERT_FILE"] = str(ca)
        env["CURL_CA_BUNDLE"] = str(ca)
    return env


# ---------------------------------------------------------------------------
# Lanzamiento
# ---------------------------------------------------------------------------
def daemon_state() -> dict:
    st = read_json(STATE / "daemon.json", {}) or {}
    pid = int(st.get("pid") or 0)
    if not pid or not pid_alive(pid):
        return {}
    return st


def _safe_project_name(name: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name or "").strip(" .")
    s = re.sub(r"\s+", " ", s)
    return s[:80] or "proyecto"


def resolve_project(project: str | None, create_name: str | None) -> Path:
    if create_name:
        base = ROOT / "projects"
        base.mkdir(parents=True, exist_ok=True)
        path = base / _safe_project_name(create_name)
        path.mkdir(parents=True, exist_ok=True)
        return path.resolve()
    raw = (project or "").strip().strip('"')
    if not raw or "\x00" in raw:
        raise installer.InstallError("err.project")
    p = Path(os.path.expanduser(raw))
    if not p.is_absolute():
        p = ROOT / p
    try:
        p = p.resolve()
    except OSError as e:
        raise installer.InstallError("err.project_create", detail=str(e)[:120])
    if p.exists() and not p.is_dir():
        raise installer.InstallError("err.project")
    if not p.exists():
        raise installer.InstallError("err.project")
    return p


def _shq(s: str) -> str:
    return "'" + str(s).replace("'", "'\"'\"'") + "'"


def _which_terminal() -> tuple[str, str] | None:
    if IS_MAC:
        if shutil.which("osascript"):
            return ("osascript", "")
        return None
    cands = [
        ("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("konsole", "-e"),
        ("xfce4-terminal", "-e"), ("mate-terminal", "-e"), ("kitty", "-e"),
        ("alacritty", "-e"), ("wezterm", "start --"), ("xterm", "-e"),
    ]
    for exe, flag in cands:
        p = which(exe)
        if p:
            return (p, flag)
    return None


def _write_native_launcher(client: str, exe: str, project: str, cfg: dict, base_root: str,
                           perm: str | None = None, effort: str | None = None) -> Path:
    spec_dir = DATA / "launchers"
    spec_dir.mkdir(parents=True, exist_ok=True)
    spec = {"client": client, "exe": exe, "project": project, "root": base_root,
            "profile": cfg.get("profile"), "model": cfg.get("model"),
            "perm": perm, "effort": effort}
    spec_path = spec_dir / f"launch-{client}.json"
    _write_private(spec_path, json.dumps(spec, ensure_ascii=False, indent=2))
    script = spec_dir / f"launch-{client}.py"
    code = (
        "import sys, os\n"
        f"sys.path.insert(0, {str(ROOT / 'app')!r})\n"
        "os.environ.setdefault('AUTOSERVER_ROOT', " + repr(str(ROOT)) + ")\n"
        "import clients\n"
        f"clients.exec_spec({str(spec_path)!r})\n"
    )
    _write_private(script, code)
    with contextlib.suppress(OSError):
        os.chmod(script, 0o700)
    return script


def exec_spec(spec_path: str) -> None:
    """Punto de entrada del lanzador nativo (se ejecuta dentro de la terminal)."""
    spec = read_json(spec_path, {}) or {}
    client = norm_client(spec.get("client"))
    exe = spec.get("exe")
    project = spec.get("project")
    cfg = load_settings()
    env_extra = prepare_config(client, cfg, spec.get("root") or f"http://127.0.0.1:{cfg.get('port', 8080)}",
                               project if client == "codex" else None,
                               perm=spec.get("perm"), effort=spec.get("effort"))
    env = safe_environment(env_extra)
    if not IS_WIN:
        env["PATH"] = os.path.dirname(exe) + os.pathsep + env.get("PATH", "")
    os.chdir(project)
    os.execvpe(exe, [exe], env)


def _launch_posix(client: str, exe: str, project: str, cfg: dict, base_root: str,
                  perm: str | None = None, effort: str | None = None) -> dict:
    script = _write_native_launcher(client, exe, project, cfg, base_root, perm, effort)
    py = python_exe()
    term = _which_terminal()
    if IS_MAC and term:
        ascript = (f'tell application "Terminal"\n activate\n do script "exec {_shq(py)} {_shq(str(script))}"\nend tell')
        code, out, err = run_capture(["osascript", "-e", ascript], timeout=15)
        if code != 0:
            raise installer.InstallError("err.runner", detail=(err or out).strip()[:160])
        return {"ok": True, "pid": None, "launcher": str(script)}
    if term and not term[1]:
        # macOS con osascript ya tratado arriba; sin terminal disponible
        raise installer.InstallError("err.runner", detail="no terminal emulator found / no hay emulador de terminal")
    if term:
        t_exe, flag = term
        args = [t_exe] + (flag.split() if " " in flag else [flag]) + [py, str(script)]
        try:
            subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             close_fds=True, start_new_session=True, cwd=project)
            return {"ok": True, "pid": None, "launcher": str(script)}
        except OSError as e:
            # probar el siguiente emulador disponible
            raise installer.InstallError("err.runner", detail=str(e)[:160])
    if sys.stdin.isatty() and sys.stdout.isatty():
        os.execv(py, [py, str(script)])
    raise installer.InstallError("err.runner", detail="no terminal emulator found / no hay emulador de terminal")


def _died_instantly(proc: subprocess.Popen, timeout: float = 2.0) -> bool:
    """True si el proceso terminó en los `timeout` segundos posteriores al abrirse.

    Algunos clientes (p. ej. OpenCode) son de instancia única: si ya hay una
    instancia activa, la nueva sale en silencio en pocos milisegundos y al
    usuario le parece que "no pasa nada" al pulsar el botón de abrir.
    """
    try:
        proc.wait(timeout=timeout)
        return True
    except subprocess.TimeoutExpired:
        return False


def launch(client: str, mode: str = "portable", distro: str | None = None, project: str | None = None,
           create_name: str | None = None, cfg: dict | None = None, lang: str = "es",
           perm: str | None = None, effort: str | None = None) -> dict:
    client = norm_client(client)
    cfg = cfg or load_settings()
    lang = lang or "es"
    perm = (perm or "ask").strip().lower()
    if perm not in ("ask", "bypass", "yolo", "auto"):
        perm = "ask"
    proj = resolve_project(project, create_name)
    proj_s = str(proj)
    dst = daemon_state()
    if not dst:
        raise installer.InstallError("err.stopped")
    if dst.get("status") != "ready":
        raise installer.InstallError("err.not_ready")

    mode = (mode or "portable").lower()
    display = CLIENTS[client]["name"]
    local_root = f"http://127.0.0.1:{int(cfg.get('port', 8080))}"
    updated = None
    if mode == "portable":
        if cfg.get("clients", {}).get("auto_update", True):
            upd = maybe_update_portable(client, lang)
            if upd.get("updated"):
                updated = upd.get("version")
        binary = installer.find_client_binary(client)
        if not binary:
            raise installer.InstallError("err.client_missing", client=display)
        base_root = local_root
        exe = str(binary)
        wsl_distro = None
    elif mode == "system":
        rows = [r for r in detect_system(client) if r.get("mode") == "system"]
        if not rows:
            rows = [r for r in detect_system(client, force=True) if r.get("mode") == "system"]
        if not rows:
            raise installer.InstallError("err.client_missing", client=display)
        exe = rows[0]["path"]
        base_root = local_root
        wsl_distro = None
    elif mode == "wsl":
        if not IS_WIN:
            raise installer.InstallError("err.client_missing", client=display)
        if not cfg.get("lan") or not dst.get("lan_active"):
            raise installer.InstallError("err.wsl_lan")
        ip = cfg.get("address") or dst.get("address")
        if not ip:
            raise installer.InstallError("err.wsl_lan")
        rows = detect_system(client)
        if not any(r.get("mode") == "wsl" and r.get("distro") == distro for r in rows):
            rows = detect_system(client, force=True)
        match = next((r for r in rows if r.get("mode") == "wsl" and r.get("distro") == distro), None)
        if not match:
            raise installer.InstallError("err.client_missing", client=display)
        exe = match["path"]
        wsl_distro = distro
        base_root = f"https://{ip}:{int(cfg.get('lan_port', 8443))}"
    else:
        raise installer.InstallError("err.no_client")

    extra = prepare_config(client, cfg, base_root, proj_s if client == "codex" else None,
                           perm=perm, effort=effort)
    if updated:
        extra["AUTOSERVER_UPDATED_BY"] = "autoserver"

    if wsl_distro:
        if not IS_WIN:
            raise installer.InstallError("err.client_missing", client=display)
        env = safe_environment(extra)
        env["WSLENV"] = ":".join([
            "AUTOSERVER_API_KEY",
            "OPENCODE_CONFIG/p", "CODEX_HOME/p", "CLAUDE_CONFIG_DIR/p", "XDG_CONFIG_HOME/p",
            "XDG_DATA_HOME/p", "XDG_CACHE_HOME/p", "XDG_STATE_HOME/p",
            "NODE_EXTRA_CA_CERTS/p", "SSL_CERT_FILE/p", "CURL_CA_BUNDLE/p",
        ])
        proj_wsl = wsl_path(wsl_distro, proj_s)
        if not proj_wsl:
            raise installer.InstallError("err.project")
        inner = f"cd -- {_shq(proj_wsl)} && exec {_shq(exe)}"
        cmd = [_wsl_exe(), "-d", wsl_distro, "--", "bash", "-lc", inner]
        try:
            proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, creationflags=0x00000010, close_fds=True, cwd=proj_s)
        except OSError as e:
            raise installer.InstallError("err.runner", detail=str(e)[:160])
        return {"ok": True, "pid": proc.pid, "mode": "wsl", "distro": wsl_distro, "project": proj_s,
                "updated": updated}

    if IS_WIN:
        env = safe_environment(extra)
        exe_dir = str(Path(exe).parent)
        env["PATH"] = exe_dir + os.pathsep + env.get("PATH", "")
        try:
            low = exe.lower()
            if low.endswith((".cmd", ".bat")):
                shell_cmd = f'"{exe}"'
                proc = subprocess.Popen(["cmd.exe", "/c", shell_cmd], cwd=proj_s, env=env,
                                        creationflags=0x00000010, close_fds=True)
            else:
                proc = subprocess.Popen([exe], cwd=proj_s, env=env, creationflags=0x00000010, close_fds=True)
        except OSError as e:
            raise installer.InstallError("err.runner", detail=str(e)[:160])
        if _died_instantly(proc):
            # Murió al instante: casi seguro ya hay otra instancia de este cliente
            # en ejecución. Antes esto parecía un botón que no hacía nada.
            raise installer.InstallError("err.client_exited", client=display)
        return {"ok": True, "pid": proc.pid, "mode": "system", "project": proj_s, "updated": updated}

    res = _launch_posix(client, exe, proj_s, cfg, base_root, perm, effort)
    res.update({"mode": "system", "project": proj_s, "updated": updated})
    return res


# ---------------------------------------------------------------------------
# Selector de carpeta (Windows)
# ---------------------------------------------------------------------------
def _powershell_exe() -> str:
    """Ruta de powershell.exe sin depender del PATH del proceso del panel."""
    found = shutil.which("powershell.exe")
    if found:
        return found
    cand = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if cand.is_file():
        return str(cand)
    return "powershell.exe"


def pick_folder(title: str = "AutoServer AI", initial: str | None = None) -> str | None:
    if not IS_WIN:
        raise installer.InstallError("err.not_windows")
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
        f"$d.Description = {json.dumps(title)};"
        + (f"$d.SelectedPath = {json.dumps(initial)};" if initial else "")
        + "$d.ShowNewFolderButton = $true;"
        "$owner = New-Object System.Windows.Forms.Form; $owner.TopMost = $true;"
        "$r = $d.ShowDialog($owner);"
        "if ($r -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Out.Write($d.SelectedPath) }"
    )
    code, out, err = run_capture([_powershell_exe(), "-NoProfile", "-STA", "-Command", ps], timeout=300)
    if code != 0:
        detail = (err or out or "").strip()
        raise installer.InstallError("err.dialog", detail=(detail or f"powershell exit {code}")[:200])
    path = (out or "").strip()
    return path or None
