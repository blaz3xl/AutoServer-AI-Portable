"""Núcleo portable de AutoServer AI.

Todo lo que escribe la aplicación vive dentro de la carpeta del producto:
config/, state/, logs/, cache/, client/, data/, engine/, model/, tools/, runtime/.
Nada se instala en servicios, registro ni directorios del sistema.

Funciona en Windows, Linux y macOS con la biblioteca estándar (psutil es opcional).
"""
from __future__ import annotations

import contextlib
import ctypes
import datetime
import hashlib
import http.client
import json
import os
import platform
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Rutas
# ---------------------------------------------------------------------------
ROOT = Path(os.environ.get("AUTOSERVER_ROOT") or Path(__file__).resolve().parent.parent).resolve()
APP = ROOT / "app"
WEB = ROOT / "web"
CATALOG_DIR = ROOT / "catalog"
STATE = ROOT / "state"
CFG = ROOT / "config"
LOGS = ROOT / "logs"
CACHE = ROOT / "cache"
CLIENT_DIR = ROOT / "client"
TOOLS = ROOT / "tools"
DATA = ROOT / "data"
ENGINE_DIR = ROOT / "engine"
MODEL_DIR = ROOT / "model"

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
IS_LINUX = (not IS_WIN) and (not IS_MAC)

DEFAULT_ALIAS = "qwen-local"
DEFAULT_PORT = 8080
APP_NAME = "AutoServer AI"
APP_VERSION = "1.0.0"
USER_AGENT = "AutoServer-AI/" + APP_VERSION


# ---------------------------------------------------------------------------
# Utilidades generales
# ---------------------------------------------------------------------------
def utc() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def ensure_dirs() -> None:
    for d in (STATE, CFG, LOGS, CACHE, CLIENT_DIR, TOOLS, DATA):
        d.mkdir(parents=True, exist_ok=True)
    for sub in ("temp", "cuda", "pycache", "hf", "downloads", "home"):
        (CACHE / sub).mkdir(parents=True, exist_ok=True)
    for sub in ("backups", "launchers", "clients"):
        (DATA / sub).mkdir(parents=True, exist_ok=True)


def _chmod_private(path: Path) -> None:
    if IS_WIN:
        return
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (ValueError, OSError):
        return default


def safe_path(p, root: Path = ROOT) -> Path:
    """Devuelve una ruta absoluta dentro de root, sin enlaces ni '..'."""
    root = Path(root).absolute()
    path = Path(p)
    if not path.is_absolute():
        path = root / path
    path = Path(os.path.abspath(str(path)))
    try:
        path.relative_to(root)
    except ValueError:
        raise ValueError("Ruta fuera del producto")
    if ".." in path.parts:
        raise ValueError("Ruta fuera del producto")
    cur = path
    while True:
        if cur.is_symlink():
            raise ValueError("Ruta redirigida")
        if cur == root or cur.parent == cur:
            break
        cur = cur.parent
    return path


def atomic_write(path, data: bytes, private: bool = False) -> None:
    path = Path(path)
    if not path.is_absolute():
        path = safe_path(path)
    elif path.exists() or path.parent.exists():
        # Permitir rutas dentro de ROOT; las externas solo si el llamador las controla.
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + "." + secrets.token_hex(6) + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600 if private else 0o644)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            with contextlib.suppress(OSError):
                os.fsync(f.fileno())
        if private:
            _chmod_private(tmp)
        for attempt in range(12):
            try:
                os.replace(str(tmp), str(path))
                break
            except PermissionError:
                if attempt == 11:
                    raise
                time.sleep(0.06)
        if private:
            _chmod_private(path)
    finally:
        with contextlib.suppress(OSError):
            if tmp.exists():
                tmp.unlink()


def save_json(path, obj, private: bool = False) -> None:
    raw = json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    atomic_write(path, raw, private=private)


def sha256_file(path, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# Plataforma
# ---------------------------------------------------------------------------
def platform_tag() -> str:
    machine = platform.machine().lower()
    if machine in ("amd64", "x86_64"):
        arch = "x64"
    elif machine in ("arm64", "aarch64"):
        arch = "arm64"
    else:
        arch = machine or "unknown"
    if IS_WIN:
        return "windows-" + arch
    if IS_MAC:
        return "macos-" + arch
    return "linux-" + arch


def is_wsl() -> bool:
    if not IS_LINUX:
        return False
    if os.environ.get("WSL_DISTRO_NAME"):
        return True
    try:
        with open("/proc/version", "r", encoding="utf-8", errors="replace") as f:
            txt = f.read().lower()
        return "microsoft" in txt or "wsl" in txt
    except OSError:
        return False


def python_exe() -> str:
    """Intérprete con el que se ejecutan los procesos hijos."""
    if os.environ.get("AUTOSERVER_PYTHON"):
        return os.environ["AUTOSERVER_PYTHON"]
    if IS_WIN:
        cand = ROOT / "runtime" / "python.exe"
        if cand.exists():
            return str(cand)
    else:
        cand = ROOT / "runtime" / "venv" / "bin" / "python3"
        if cand.exists():
            return str(cand)
        cand = ROOT / "runtime" / "venv" / "bin" / "python"
        if cand.exists():
            return str(cand)
    return sys.executable


def pythonw_exe() -> str:
    if IS_WIN:
        cand = ROOT / "runtime" / "pythonw.exe"
        if cand.exists():
            return str(cand)
    return python_exe()


def creation_flags_no_window() -> int:
    return 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW


def creation_flags_detached() -> int:
    if IS_WIN:
        return 0x00000008 | 0x00000200 | 0x08000000  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    return 0


def subprocess_kwargs(detached: bool = False) -> dict:
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    if IS_WIN:
        kw["creationflags"] = creation_flags_detached() if detached else creation_flags_no_window()
    else:
        kw["start_new_session"] = bool(detached)
    return kw


def which(name: str):
    return shutil.which(name)


def run_capture(cmd, timeout: int = 20, env: dict = None, cwd=None):
    """Ejecuta un comando y devuelve (código, stdout, stderr) como texto."""
    try:
        p = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            env=env,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            creationflags=creation_flags_no_window() if IS_WIN else 0,
        )
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
    except FileNotFoundError as e:
        return 127, "", str(e)
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except OSError as e:
        return 126, "", str(e)


# ---------------------------------------------------------------------------
# Bloqueos entre procesos (archivo de bloqueo dentro de state/)
# ---------------------------------------------------------------------------
class _FileLock:
    def __init__(self, name: str):
        ensure_dirs()
        self.path = STATE / (re.sub(r"[^a-zA-Z0-9_.-]", "_", name) + ".lock")
        self.fd = None

    def acquire(self, blocking: bool = False) -> bool:
        fd = os.open(str(self.path), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            if IS_WIN:
                import msvcrt
                mode = 0 if blocking else 1  # LK_LOCK / LK_NBLCK
                try:
                    msvcrt.locking(fd, mode, 1)
                except OSError:
                    os.close(fd)
                    return False
            else:
                import fcntl
                flags = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
                try:
                    fcntl.flock(fd, flags)
                except OSError:
                    os.close(fd)
                    return False
            self.fd = fd
            with contextlib.suppress(OSError):
                os.ftruncate(fd, 0)
                os.write(fd, str(os.getpid()).encode())
            return True
        except OSError:
            with contextlib.suppress(OSError):
                os.close(fd)
            return False

    def release(self) -> None:
        if self.fd is None:
            return
        with contextlib.suppress(OSError):
            if IS_WIN:
                import msvcrt
                msvcrt.locking(self.fd, 2, 1)  # LK_UNLCK
            else:
                import fcntl
                fcntl.flock(self.fd, fcntl.LOCK_UN)
        with contextlib.suppress(OSError):
            os.close(self.fd)
        self.fd = None

    def __enter__(self):
        if not self.acquire(blocking=False):
            raise RuntimeError("Ya se está ejecutando esta operación.")
        return self

    def __exit__(self, *exc):
        self.release()
        return False


def file_lock(name: str) -> _FileLock:
    return _FileLock(name)


# ---------------------------------------------------------------------------
# Secretos: DPAPI en Windows (sin residuos al borrar la carpeta),
# archivo 0600 en Linux/macOS.
# ---------------------------------------------------------------------------
def _win_kernel32():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    return k32


def dpapi(data: bytes, protect: bool) -> bytes:
    if not IS_WIN:
        raise RuntimeError("DPAPI solo existe en Windows")
    from ctypes import wintypes as W

    class Blob(ctypes.Structure):
        _fields_ = [("size", W.DWORD), ("data", ctypes.c_void_p)]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kern = ctypes.WinDLL("kernel32", use_last_error=True)
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = Blob(len(data), ctypes.addressof(buf))
    blob_out = Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.restype = W.BOOL
    fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, W.DWORD, ctypes.c_void_p]
    if not fn(ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out)):  # UI_FORBIDDEN
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(blob_out.data, blob_out.size)
    finally:
        # ctypes usa c_int por defecto; sin argtypes el puntero de 64 bits se
        # trunca y LocalFree falla al liberar el blob de DPAPI.
        local_free = kern.LocalFree
        local_free.argtypes = [ctypes.c_void_p]
        local_free.restype = ctypes.c_void_p
        local_free(blob_out.data)


def _secret_path(kind: str) -> Path:
    if kind == "credential":
        return CFG / ("credential.dpapi" if IS_WIN else "credential.key")
    if kind == "tls":
        return CFG / ("tls.dpapi" if IS_WIN else "tls.key")
    raise ValueError(kind)


def store_secret(kind: str, data: bytes, private: bool = True) -> None:
    ensure_dirs()
    path = _secret_path(kind)
    if IS_WIN:
        blob = dpapi(data, True)
    else:
        blob = data
    atomic_write(path, blob, private=True)


def load_secret(kind: str) -> bytes | None:
    path = _secret_path(kind)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    if IS_WIN:
        return dpapi(raw, False)
    return raw


def credential(create: bool = False, rotate: bool = False) -> str | None:
    """Clave de la API (Bearer). Solo se guarda cifrada (DPAPI) o con permisos 0600."""
    if rotate:
        store_secret("credential", ("as-" + secrets.token_urlsafe(36)).encode("ascii"))
    data = load_secret("credential")
    if data is None:
        if not create:
            return None
        store_secret("credential", ("as-" + secrets.token_urlsafe(36)).encode("ascii"))
        data = load_secret("credential")
    return data.decode("ascii").strip()


# ---------------------------------------------------------------------------
# Configuración del servidor
# ---------------------------------------------------------------------------
def default_settings() -> dict:
    return {
        "schema": 1,
        "profile": "auto",              # "auto" = autodetectado según el hardware; o la clave de un perfil
        "reasoning": "high",            # nivel de razonamiento del motor: "high" (máximo) o "low"
        "vision": "off",                # entrada de imágenes (Basalt): "off" | "dynamic" | "cpu" | número de GPU
        "port": DEFAULT_PORT,          # pasarela local (HTTP, solo 127.0.0.1)
        "lan_port": 8443,              # pasarela LAN (HTTPS, solo red privada)
        "panel_port": 8765,            # panel local (HTTP, solo 127.0.0.1)
        "engine_port": 18080,          # motor interno (HTTP, solo 127.0.0.1)
        "lan": False,
        "address": None,
        "model": "nvfp4-basalt",       # id del pack activo
        "alias": DEFAULT_ALIAS,
        "language": None,  # None = automático según el sistema
        "context": None,   # None = el del perfil/pack
        "chat": {
            "enabled": True,
            "token": None,
            "system_prompt": "",
            "tunnel": False,
            "max_tokens": 1024,
        },
        "clients": {"auto_update": True},
        "engines": {"auto_update": False},  # actualización automática de motores (opt-in)
        "created": None,
        "install_id": None,
    }


def load_settings() -> dict:
    ensure_dirs()
    cfg = default_settings()
    stored = read_json(CFG / "server.json", None)
    if isinstance(stored, dict):
        for k, v in stored.items():
            if k == "chat" and isinstance(v, dict):
                cfg["chat"].update(v)
            elif k == "clients" and isinstance(v, dict):
                cfg["clients"].update(v)
            elif k == "engines" and isinstance(v, dict):
                cfg["engines"].update(v)
            else:
                cfg[k] = v
    changed = False
    if not cfg.get("install_id"):
        cfg["install_id"] = secrets.token_hex(16)
        changed = True
    if not cfg.get("created"):
        cfg["created"] = utc()
        changed = True
    if not cfg.get("alias"):
        cfg["alias"] = DEFAULT_ALIAS
        changed = True
    if not cfg["chat"].get("token"):
        cfg["chat"]["token"] = secrets.token_urlsafe(18)
        changed = True
    if changed:
        save_json(CFG / "server.json", cfg)
    return cfg


def save_settings(cfg: dict) -> None:
    ensure_dirs()
    save_json(CFG / "server.json", cfg)


def language(cfg: dict = None) -> str:
    cfg = cfg or load_settings()
    lang = cfg.get("language")
    if lang in ("es", "en"):
        return lang
    loc = (os.environ.get("LANG") or os.environ.get("LC_ALL") or os.environ.get("LANGUAGE") or "").lower()
    if loc.startswith("es"):
        return "es"
    if loc:
        return "en"
    if IS_WIN:
        try:
            import locale
            loc = (locale.getlocale()[0] or "").lower()
            if loc.startswith("es"):
                return "es"
        except Exception:
            pass
    return "es"


# ---------------------------------------------------------------------------
# API local (cliente HTTP mínimo)
# ---------------------------------------------------------------------------
def api_call(port: int, token: str | None, method: str, route: str, body=None,
             timeout: float = 30, headers: dict | None = None, raw: bool = False):
    conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=timeout)
    try:
        h = {"Content-Type": "application/json", "Connection": "close"}
        if token:
            h["Authorization"] = "Bearer " + token
        if headers:
            h.update(headers)
        data = None if body is None else json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        conn.request(method, route, data, h)
        res = conn.getresponse()
        payload = res.read(64 * 1024 * 1024)
        if raw:
            return res.status, payload
        if payload:
            try:
                return res.status, json.loads(payload)
            except ValueError:
                return res.status, {"raw": payload.decode("utf-8", "replace")[:2000]}
        return res.status, {}
    finally:
        with contextlib.suppress(Exception):
            conn.close()


def port_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            with contextlib.suppress(OSError):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        elif hasattr(socket, "SO_REUSEADDR"):
            # en POSIX un puerto con conexiones TIME_WAIT sigue considerando libre
            with contextlib.suppress(OSError):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, int(port)))
            return True
        except OSError:
            return False


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# ---------------------------------------------------------------------------
# Entorno de procesos hijos (sin heredar secretos del entorno del usuario)
# ---------------------------------------------------------------------------
def safe_environment(extra: dict | None = None) -> dict:
    ensure_dirs()
    env = os.environ.copy()
    for k in list(env):
        ku = k.upper()
        if ku.endswith(("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")):
            env.pop(k, None)
        elif ku.startswith(("BASALT_", "PYTHON", "CUDA_VISIBLE_DEVICES", "ANTHROPIC_", "OPENAI_API_KEY", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")):
            env.pop(k, None)
    temp = str(CACHE / "temp")
    env.update(
        TEMP=temp, TMP=temp, TMPDIR=temp,
        CUDA_CACHE_PATH=str(CACHE / "cuda"),
        PYTHONPYCACHEPREFIX=str(CACHE / "pycache"),
        PYTHONDONTWRITEBYTECODE="1",
        HF_HOME=str(CACHE / "hf"),
        HF_HUB_OFFLINE="1",
        XDG_CACHE_HOME=str(CACHE / "home"),
        NO_PROXY="127.0.0.1,localhost,::1",
        no_proxy="127.0.0.1,localhost,::1",
    )
    # PATH sin directorios de otros productos
    parts = [str(Path(python_exe()).parent)]
    if IS_WIN:
        sysroot = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        parts += [str(sysroot / "System32"), str(sysroot), str(sysroot / "System32" / "Wbem")]
    else:
        parts += ["/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    env["PATH"] = os.pathsep.join(parts)
    engine_bin = ENGINE_DIR / "bin"
    if engine_bin.exists():
        env["PATH"] = str(engine_bin) + os.pathsep + env["PATH"]
        env["LD_LIBRARY_PATH"] = str(engine_bin)
        env["DYLD_LIBRARY_PATH"] = str(engine_bin)
    # configurar proxy de red solo si el usuario lo pidió explícitamente para descargas
    if extra:
        env.update({k: str(v) for k, v in extra.items() if v is not None})
    return env


def client_bin(name: str) -> str:
    return name + (".exe" if IS_WIN else "")


def engine_basalt_path() -> Path:
    return ENGINE_DIR / "bin" / client_bin("basalt")


def find_llamacpp_dir() -> Path | None:
    st = read_json(STATE / "engines.json", {}) or {}
    d = (st.get("llamacpp") or {}).get("dir")
    if d:
        p = Path(d)
        if (p / client_bin("llama-server")).is_file():
            return p
    base = TOOLS / "llamacpp"
    if not base.is_dir():
        return None
    for d in sorted([p for p in base.iterdir() if p.is_dir() and not p.name.endswith(".new")], reverse=True):
        for cand in (d / client_bin("llama-server"), d / "build" / "bin" / client_bin("llama-server"), d / "bin" / client_bin("llama-server")):
            if cand.is_file():
                return cand.parent
    return None


def internal_key(create: bool = True) -> str | None:
    """Clave compartida entre la pasarela y el motor (solo 127.0.0.1)."""
    path = STATE / "internal.key"
    try:
        val = path.read_text(encoding="utf-8").strip()
        if val:
            return val
    except OSError:
        pass
    if not create:
        return None
    ensure_dirs()
    val = secrets.token_urlsafe(48)
    atomic_write(path, val.encode("ascii"), private=True)
    _chmod_private(path)
    if IS_WIN:
        with contextlib.suppress(Exception):
            user = os.environ.get("USERNAME") or ""
            if user:
                subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
                               capture_output=True, timeout=15, creationflags=creation_flags_no_window())
    return val


def panel_token(create: bool = True) -> str | None:
    path = STATE / "panel.token"
    try:
        val = path.read_text(encoding="utf-8").strip()
        if val:
            return val
    except OSError:
        pass
    if not create:
        return None
    ensure_dirs()
    val = secrets.token_urlsafe(32)
    atomic_write(path, val.encode("ascii"), private=True)
    _chmod_private(path)
    return val


def pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        if IS_WIN:
            import ctypes
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            code = ctypes.c_ulong()
            ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
            k32.CloseHandle(h)
            return bool(ok and code.value == 259)  # STILL_ACTIVE
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError):
        return False


def kill_pid(pid: int, tree: bool = False) -> None:
    if not pid or pid <= 0:
        return
    try:
        if IS_WIN:
            cmd = ["taskkill", "/PID", str(int(pid)), "/F"] + (["/T"] if tree else [])
            subprocess.run(cmd, capture_output=True, timeout=15, creationflags=creation_flags_no_window())
        else:
            sig = __import__("signal").SIGKILL
            if tree:
                with contextlib.suppress(OSError):
                    os.killpg(os.getpgid(int(pid)), sig)
                    return
            os.kill(int(pid), sig)
    except (OSError, ProcessLookupError, ValueError):
        pass


def log_tail(name: str, lines: int = 200) -> list[str]:
    path = LOGS / name
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            data = f.readlines()
        return [x.rstrip("\n") for x in data[-lines:]]
    except OSError:
        return []
