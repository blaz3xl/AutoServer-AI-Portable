"""Descargas e instalación portable: motores, modelos, herramientas y clientes.

Todo se descarga con verificación SHA-256 cuando está disponible y se guarda
dentro de la carpeta del producto (engine/, tools/, model/, runtime/, client/).
Los archivos temporales viven en cache/downloads.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import stat
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import catalog
import hardware
import network
from as_core import (APP, CACHE, CATALOG_DIR, CLIENT_DIR, ENGINE_DIR, IS_MAC, IS_WIN, LOGS, MODEL_DIR,
                     ROOT, STATE, TOOLS, USER_AGENT, atomic_write, client_bin, ensure_dirs, load_settings,
                     platform_tag, read_json, save_json, sha256_file, utc)

DOWNLOAD_TIMEOUT = 60
CHUNK = 1024 * 512


class InstallError(Exception):
    """Error de instalación con clave de traducción (err.*)."""

    def __init__(self, key: str, **kw):
        self.key = key
        self.kw = kw
        super().__init__(key)


# ---------------------------------------------------------------------------
# Progreso de tareas (legible por el panel)
# ---------------------------------------------------------------------------
def progress_path() -> Path:
    ensure_dirs()
    return STATE / "progress.json"


def set_progress(**fields) -> None:
    cur = read_json(progress_path(), {}) or {}
    cur.update(fields)
    cur["updated"] = time.time()
    save_json(progress_path(), cur)


def get_progress() -> dict:
    return read_json(progress_path(), {}) or {}


def clear_progress() -> None:
    save_json(progress_path(), {"task": None, "status": "idle", "updated": time.time()})


# ---------------------------------------------------------------------------
# JSON remoto y descargas
# ---------------------------------------------------------------------------
def http_json(url: str, timeout: int = 25):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def engines_config() -> dict:
    data = read_json(CATALOG_DIR / "engines.json", None)
    if not isinstance(data, dict):
        raise InstallError("err.catalog")
    return data


def _fmt_bytes(n) -> str:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024.0 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n:.0f} B"
        n /= 1024.0
    return "?"


def download(url: str, dest, sha256: str | None = None, size: int | None = None,
             label: str | None = None, task: str = "download", timeout: int = DOWNLOAD_TIMEOUT) -> Path:
    """Descarga url a dest verificando tamaño y SHA-256. Reanuda si existe .part válido."""
    if not url:
        raise InstallError("err.download", what=label or "?", detail="sin URL")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file():
        ok = True
        if size and dest.stat().st_size != int(size):
            ok = False
        if ok and sha256:
            ok = sha256_file(dest) == sha256.lower()
        if ok:
            return dest
        dest.unlink(missing_ok=True)
    if size:
        need = int(size) - (dest.stat().st_size if dest.exists() else 0)
        with contextlib.suppress(OSError):
            if shutil.disk_usage(str(dest.parent)).free < need + 256 * 1024 * 1024:
                raise InstallError("err.disk", need=_fmt_bytes(need), free=_fmt_bytes(shutil.disk_usage(str(dest.parent)).free))
    part = dest.with_name(dest.name + ".part")
    last_err = None
    for attempt in range(3):
        try:
            existing = part.stat().st_size if part.is_file() else 0
            headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
            if existing and size and existing < int(size):
                headers["Range"] = f"bytes={existing}-"
            else:
                existing = 0
                if part.exists():
                    part.unlink()
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as res:
                status = getattr(res, "status", 200)
                if existing and status != 206:
                    existing = 0
                total = size
                if not total:
                    cl = res.headers.get("Content-Length")
                    total = (int(cl) + existing) if cl and cl.isdigit() else None
                mode = "ab" if existing else "wb"
                done = existing
                started = time.time()
                last_update = 0.0
                set_progress(task=task, status="running", label=label or dest.name, file=dest.name,
                             done=done, total=total, percent=round(100.0 * done / total, 1) if total else None,
                             speed_bps=0, message=None, error=None)
                with open(part, mode) as f:
                    while True:
                        buf = res.read(CHUNK)
                        if not buf:
                            break
                        f.write(buf)
                        done += len(buf)
                        now = time.time()
                        if now - last_update >= 0.4:
                            last_update = now
                            elapsed = max(now - started, 0.001)
                            speed = (done - existing) / elapsed
                            eta = int((total - done) / speed) if total and speed > 0 else None
                            set_progress(task=task, status="running", label=label or dest.name, file=dest.name,
                                         done=done, total=total,
                                         percent=round(100.0 * done / total, 1) if total else None,
                                         speed_bps=int(speed), eta_s=eta, message=None, error=None)
            if size and part.stat().st_size != int(size):
                raise IOError(f"tamaño inesperado ({part.stat().st_size} != {size})")
            if sha256:
                got = sha256_file(part)
                if got != sha256.lower():
                    part.unlink(missing_ok=True)
                    raise InstallError("err.hash", what=label or dest.name)
            os.replace(str(part), str(dest))
            return dest
        except InstallError:
            raise
        except Exception as e:  # red, HTTP, timeout…
            last_err = e
            time.sleep(1.0 + attempt)
    raise InstallError("err.download", what=label or dest.name, detail=str(last_err)[:200])


# ---------------------------------------------------------------------------
# Extracción segura de archivos
# ---------------------------------------------------------------------------
def _inside(base: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def _member_ok(base: Path, name: str) -> bool:
    if not name or name.startswith("/") or name.startswith("\\") or "\x00" in name:
        return False
    norm = name.replace("\\", "/")
    parts = norm.split("/")
    if any(p == ".." for p in parts):
        return False
    if re.match(r"^[A-Za-z]:", norm):
        return False
    return _inside(base, base / norm)


def safe_extract(archive, dest, kind: str | None = None) -> Path:
    """Extrae zip/tar.gz en dest sin permitir rutas fuera de dest ni symlinks externos."""
    archive = Path(archive)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    name = archive.name.lower()
    if kind is None:
        kind = "zip" if name.endswith(".zip") else "tar"
    if kind == "zip":
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                if not _member_ok(dest, info.filename):
                    continue
                mode = (info.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    continue  # no se aceptan enlaces simbólicos desde zip
                out = dest / info.filename.replace("\\", "/")
                out.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
                perm = (info.external_attr >> 16) & 0o777
                if perm & 0o111:
                    with contextlib.suppress(OSError):
                        os.chmod(out, os.stat(out).st_mode | 0o755)
        return dest
    # tar (posiblemente comprimido)
    with tarfile.open(archive, "r:*") as t:
        for m in t.getmembers():
            if not _member_ok(dest, m.name):
                continue
            out = dest / m.name
            if m.isdir():
                out.mkdir(parents=True, exist_ok=True)
            elif m.issym():
                link = m.linkname
                if os.path.isabs(link):
                    continue
                if not _inside(dest, (out.parent / link)):
                    continue
                out.parent.mkdir(parents=True, exist_ok=True)
                if out.exists() or out.is_symlink():
                    out.unlink()
                os.symlink(link, out)
            elif m.isfile():
                out.parent.mkdir(parents=True, exist_ok=True)
                src = t.extractfile(m)
                if src is None:
                    continue
                with src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
                mode_bits = (m.mode & 0o777) | 0o600
                with contextlib.suppress(OSError):
                    os.chmod(out, mode_bits)
            # hardlinks y dispositivos se ignoran
    return dest


def _flatten_single_dir(directory: Path) -> None:
    """Si directory contiene una única carpeta, mueve su contenido a directory."""
    entries = [p for p in directory.iterdir() if p.name not in (".gitattributes",)]
    if len(entries) == 1 and entries[0].is_dir():
        inner = entries[0]
        for child in list(inner.iterdir()):
            shutil.move(str(child), str(directory / child.name))
        inner.rmdir()


def _replace_dir(src_new: Path, target: Path) -> None:
    """Sustituye target por src_new de forma razonablemente atómica."""
    target.parent.mkdir(parents=True, exist_ok=True)
    old = target.with_name(target.name + ".old-" + str(int(time.time())))
    if target.exists():
        os.replace(str(target), str(old))
    try:
        os.replace(str(src_new), str(target))
    except Exception:
        if old.exists() and not target.exists():
            os.replace(str(old), str(target))
        raise
    shutil.rmtree(old, ignore_errors=True)


def _is_exec(path: Path) -> bool:
    if IS_WIN:
        return True
    try:
        os.chmod(path, os.stat(path).st_mode | 0o755)
    except OSError:
        pass
    return True


# ---------------------------------------------------------------------------
# Dependencias Python (ruedas de PyPI extraídas sin pip)
# ---------------------------------------------------------------------------
def deps_dir() -> Path:
    if IS_WIN:
        return ROOT / "runtime" / "Lib" / "site-packages"
    return ROOT / "runtime" / "pylibs"


def _wheel_score(filename: str, py_ver: tuple[int, int], tag: str, machine: str) -> int | None:
    if not filename.endswith(".whl"):
        return None
    stem = filename[:-4]
    parts = stem.split("-")
    if len(parts) < 5:
        return None
    py_tags, abi_tags, plat_tags = parts[-3].split("."), parts[-2].split("."), parts[-1].split(".")
    major, minor = py_ver
    # Plataforma
    plat_ok = False
    plat_score = 0
    for p in plat_tags:
        if p == "any":
            plat_ok, plat_score = True, 0
        elif IS_WIN:
            if tag == "windows-x64" and p == "win_amd64":
                plat_ok, plat_score = True, 5
            elif tag == "windows-arm64" and p == "win_arm64":
                plat_ok, plat_score = True, 5
        elif IS_MAC:
            if machine == "arm64" and p.endswith("arm64") and p.startswith("macosx"):
                plat_ok, plat_score = True, 5
            elif machine == "x86_64" and (p.endswith("x86_64") or p.endswith("intel")) and p.startswith("macosx"):
                plat_ok, plat_score = True, 5
        else:
            if tag == "linux-x64" and ("x86_64" in p) and p.startswith("manylinux"):
                plat_ok, plat_score = True, 5
            elif tag == "linux-arm64" and ("aarch64" in p) and p.startswith("manylinux"):
                plat_ok, plat_score = True, 5
    if not plat_ok:
        return None
    # ABI / Python
    best = None
    for a in abi_tags:
        for p in py_tags:
            score = None
            if a == "none" and p in ("py3", f"py{major}", f"py{major}{minor}"):
                score = 1
            elif a == "abi3" and p.startswith("cp3"):
                try:
                    v = int(p[3:])
                    if v <= major * 10 + minor:
                        score = 3
                except ValueError:
                    pass
            elif a == f"cp{major}{minor}" and p == f"cp{major}{minor}":
                score = 6
            if score is not None and (best is None or score > best):
                best = score
    if best is None:
        return None
    return best + plat_score


def resolve_wheel(pkg: str, version: str) -> dict:
    data = http_json(f"https://pypi.org/pypi/{urllib.parse.quote(pkg)}/{urllib.parse.quote(version)}/json", timeout=25)
    py_ver = (sys.version_info[0], sys.version_info[1])
    tag = platform_tag()
    machine = os.uname().machine if hasattr(os, "uname") else os.environ.get("PROCESSOR_ARCHITECTURE", "")
    machine = (machine or "").lower()
    best = None
    for f in data.get("urls", []):
        fn = f.get("filename") or ""
        score = _wheel_score(fn, py_ver, tag, machine)
        if score is None:
            continue
        if best is None or score > best[0]:
            best = (score, f)
    if not best:
        raise InstallError("err.download", what=f"{pkg}=={version}", detail="sin rueda compatible")
    f = best[1]
    return {"url": f["url"], "filename": f["filename"], "sha256": (f.get("digests") or {}).get("sha256"),
            "size": f.get("size")}


def install_python_deps(force: bool = False) -> dict:
    """Descarga e instala las dependencias de Basalt en runtime/ (sin pip)."""
    eng = engines_config()
    target = deps_dir()
    target.mkdir(parents=True, exist_ok=True)
    marker_p = target / ".asdeps.json"
    marker = read_json(marker_p, {}) or {}
    added = []
    for pkg, version in eng["python"]["deps"]:
        key = f"{pkg}=={version}"
        if not force and marker.get(pkg) == version:
            continue
        w = resolve_wheel(pkg, version)
        cache_file = CACHE / "downloads" / "wheels" / w["filename"]
        download(w["url"], cache_file, sha256=w["sha256"], size=w.get("size"), label=w["filename"], task="deps")
        with zipfile.ZipFile(cache_file) as z:
            for info in z.infolist():
                if info.is_dir() or not _member_ok(target, info.filename):
                    continue
                out = target / info.filename
                out.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst)
        marker[pkg] = version
        added.append(key)
        save_json(marker_p, marker)
    return {"installed": added, "dir": str(target)}


# ---------------------------------------------------------------------------
# Motores
# ---------------------------------------------------------------------------
def engine_state() -> dict:
    return read_json(STATE / "engines.json", {}) or {}


def _save_engine_state(key: str, value: dict) -> None:
    st = engine_state()
    st[key] = value
    save_json(STATE / "engines.json", st)


def basalt_binary() -> Path:
    return ENGINE_DIR / "bin" / client_bin("basalt")


def basalt_installed() -> bool:
    return basalt_binary().is_file()


def basalt_launch_dir() -> Path:
    """Carpeta que contiene bin/, serve/, data/ (por si el archivo se extrajo con carpeta raíz)."""
    if (ENGINE_DIR / "bin").is_dir() and (ENGINE_DIR / "serve").is_dir():
        return ENGINE_DIR
    for d in sorted(ENGINE_DIR.glob("basalt-*")):
        if (d / "bin").is_dir() and (d / "serve").is_dir():
            return d
    return ENGINE_DIR


def install_basalt(lang: str = "es", new_tag: str | None = None) -> dict:
    eng = engines_config()["basalt"]
    tag = platform_tag()
    asset = eng["assets"].get(tag)
    if not asset:
        raise InstallError("err.engine_platform", engine="Basalt", platform=tag)
    if not IS_WIN and sys.version_info < (3, 12):
        raise InstallError("err.python312")
    version = eng["version"]
    if new_tag:
        # actualización a una release concreta: el catálogo no trae su sha256/tamaño
        old_tag = str(eng.get("tag") or ("v" + str(eng.get("version") or "")))
        na = _release_asset("basalt", str(new_tag), old_tag, asset["url"])
        if not na or not na.get("url"):
            raise InstallError("err.download", what="Basalt " + str(new_tag),
                               detail="asset no encontrado para " + tag)
        asset = {"url": na["url"], "size": na.get("size"), "sha256": None}
        version = str(new_tag).lstrip("v") or str(new_tag)
    set_progress(task="engine", target="basalt", status="running", label=f"Basalt {version} ({tag})",
                 percent=0, done=0, total=asset.get("size"), message=None, error=None)
    ext = ".zip" if asset["url"].endswith(".zip") else ".tar.gz"
    archive = download(asset["url"], CACHE / "downloads" / f"basalt-{version}-{tag}{ext}",
                       sha256=asset.get("sha256"), size=asset.get("size"),
                       label=f"Basalt {version}", task="engine")
    tmp = ENGINE_DIR.with_name("engine.new")
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    safe_extract(archive, tmp)
    _flatten_single_dir(tmp)
    # cuBLAS (NVIDIA) junto al binario
    cb = (eng.get("cublas") or {}).get(tag)
    if cb and cb.get("url"):
        set_progress(task="engine", target="basalt", status="running", label="cuBLAS (NVIDIA)",
                     percent=0, done=0, total=cb.get("size"), message=None, error=None)
        cext = ".zip" if cb["url"].endswith(".zip") else ".tar.xz"
        cfile = download(cb["url"], CACHE / "downloads" / f"cublas-{tag}{cext}", sha256=cb.get("sha256"),
                         size=cb.get("size"), label="cuBLAS", task="engine")
        _extract_libs(cfile, tmp / "bin")
    if IS_WIN:
        # Asegurar runtime de Python embebido y dependencias dentro de runtime/
        if not (ROOT / "runtime" / "python.exe").is_file():
            we = engines_config()["python"]["windows_embed"].get("windows-x64")
            if we:
                zipf = download(we["url"], CACHE / "downloads" / os.path.basename(we["url"]),
                                sha256=we["sha256"], size=we.get("size"), label="Python embebido", task="engine")
                setup_windows_embed(zipf)
    install_python_deps()
    _replace_dir(tmp, ENGINE_DIR)
    ensure_runtime_pth()  # repara ._pth de instalaciones anteriores sin las rutas del motor
    d = basalt_launch_dir()
    _is_exec(d / "bin" / client_bin("basalt"))
    _is_exec(d / "bin" / client_bin("basalt-bench"))
    _save_engine_state("basalt", {"version": version, "tag": ("v" + version) if not str(version).startswith("v") else version,
                                  "platform": tag, "dir": str(d), "installed_at": utc()})
    set_progress(task="engine", target="basalt", status="done", percent=100, message=None, error=None)
    return {"engine": "basalt", "version": version, "dir": str(d)}


def _extract_libs(archive: Path, dest: Path) -> list[str]:
    """Extrae solo bibliotecas (cublas/cublasLt) de un archivo tar.xz o zip a dest."""
    dest.mkdir(parents=True, exist_ok=True)
    out = []

    def wanted(name: str) -> bool:
        base = os.path.basename(name).lower()
        if not base or base.startswith("."):
            return False
        if base.endswith((".dll", ".so")) or ".so." in base:
            return ("cublas" in base) and not base.endswith(".a")
        return False

    tmp = dest.parent / (".libs-" + str(int(time.time())))
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        safe_extract(archive, tmp)
        for root, _, files in os.walk(tmp):
            for fn in files:
                if wanted(fn):
                    target = dest / fn
                    shutil.copy2(os.path.join(root, fn), target)
                    _is_exec(target)
                    out.append(fn)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def _pth_engine_lines() -> list[str]:
    """Rutas de engine/ que el Python embebible necesita en sys.path. Con un ._pth presente
    Windows ignora PYTHONPATH y el cwd, así que sin estas líneas `basalt serve` no puede
    importar el paquete serve (falla serve/doctor.py con ModuleNotFoundError)."""
    return ["../engine", "../engine/serve", "../engine/tools"]


def ensure_runtime_pth() -> list[str]:
    """Garantiza que todo runtime/python*._pth tenga site-packages, import site y las rutas
    del motor. Idempotente: devuelve los nombres de los archivos que modificó."""
    rt = ROOT / "runtime"
    changed: list[str] = []
    for pth in sorted(rt.glob("python*._pth")):
        try:
            lines = pth.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        out = list(lines)
        if "Lib\\site-packages" not in out and "Lib/site-packages" not in out:
            out.append("Lib\\site-packages")
        if not any(x.strip() == "import site" for x in out):
            out = [("import site" if x.strip() == "#import site" else x) for x in out]
            if not any(x.strip() == "import site" for x in out):
                out.append("import site")
        for extra in _pth_engine_lines():
            if extra not in out:
                out.append(extra)
        if out != lines:
            # write_text traduce \n a \r\n en Windows; unir con "\r\n" produciría \r\r\n.
            pth.write_text("\n".join(out) + "\n", encoding="utf-8")
            changed.append(pth.name)
    return changed


def setup_windows_embed(zip_path: Path) -> Path:
    """Descomprime Python embebible en runtime/ y habilita Lib\\site-packages y las rutas del motor."""
    rt = ROOT / "runtime"
    rt.mkdir(parents=True, exist_ok=True)
    safe_extract(zip_path, rt)
    ensure_runtime_pth()
    (rt / "Lib" / "site-packages").mkdir(parents=True, exist_ok=True)
    return rt / "python.exe"


def llamacpp_variant(hw: dict | None = None) -> str:
    hw = hw or hardware.detect(force=True)
    plat = hw.get("llamacpp_platform")
    eng = engines_config()["llamacpp"]["assets"].get(plat or "", {})
    if not eng:
        raise InstallError("err.engine_platform", engine="llama.cpp", platform=plat or platform_tag())
    if IS_MAC:
        return "metal" if "metal" in eng else next(iter(eng))
    if hw.get("nvidia"):
        drv = max([hardware._driver_major(g) for g in hw.get("gpus", []) if g.get("vendor") == "nvidia"] or [0])
        if drv >= 580 and "cuda" in eng:
            return "cuda"
        if drv >= 520 and "cuda12" in eng:
            return "cuda12"
        if "cuda" in eng:
            return "cuda"
    return "cpu" if "cpu" in eng else next(iter(eng))


def llamacpp_installed() -> bool:
    d = llamacpp_dir()
    return bool(d and (d / client_bin("llama-server")).is_file())


def llamacpp_dir() -> Path | None:
    st = engine_state().get("llamacpp") or {}
    d = st.get("dir")
    if d:
        p = Path(d)
        if (p / client_bin("llama-server")).is_file():
            return p
    return None


def llamacpp_status() -> dict:
    d = llamacpp_dir()
    st = engine_state().get("llamacpp") or {}
    return {"installed": bool(d), "dir": str(d) if d else None, "variant": st.get("variant"),
            "tag": st.get("tag"), "platform": st.get("platform")}


def install_llamacpp(lang: str = "es", new_tag: str | None = None) -> dict:
    eng = engines_config()["llamacpp"]
    hw = hardware.detect(force=True)
    plat = hw.get("llamacpp_platform")
    group = eng["assets"].get(plat or "")
    if not group:
        raise InstallError("err.engine_platform", engine="llama.cpp", platform=plat or platform_tag())
    variant = llamacpp_variant(hw)
    asset = group.get(variant) or group[next(iter(group))]
    if not asset:
        raise InstallError("err.engine_platform", engine="llama.cpp", platform=plat or "?")
    tag = eng["tag"]
    if new_tag:
        # actualización a una release concreta: el catálogo no trae su sha256/tamaño
        na = _release_asset("llamacpp", str(new_tag), str(tag), asset["url"])
        if not na or not na.get("url"):
            raise InstallError("err.download", what="llama.cpp " + str(new_tag),
                               detail="asset no encontrado para " + str(plat) + "/" + variant)
        asset = {"url": na["url"], "size": na.get("size"), "sha256": None}
        tag = str(new_tag)
    label = f"llama.cpp {tag} ({variant})"
    set_progress(task="engine", target="llamacpp", status="running", label=label, percent=0, done=0,
                 total=asset.get("size"), message=None, error=None)
    ext = ".zip" if asset["url"].endswith(".zip") else ".tar.gz"
    archive = download(asset["url"], CACHE / "downloads" / f"llama-{tag}-{plat}-{variant}{ext}",
                       sha256=asset.get("sha256"), size=asset.get("size"), label=label, task="engine")
    target = TOOLS / "llamacpp" / f"{tag}-{plat}-{variant}"
    tmp = target.with_name(target.name + ".new")
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    set_progress(task="engine", target="llamacpp", status="running", label=label + " · extrayendo",
                 percent=100, message=None, error=None)
    safe_extract(archive, tmp)
    _flatten_single_dir(tmp)
    binf = None
    for cand in (tmp / client_bin("llama-server"), tmp / "bin" / client_bin("llama-server"),
                 tmp / "build" / "bin" / client_bin("llama-server")):
        if cand.is_file():
            binf = cand
            break
    if binf is None:
        shutil.rmtree(tmp, ignore_errors=True)
        raise InstallError("err.download", what=label, detail="no se encontró llama-server")
    # En Linux/macOS los ejecutables y librerías deben tener permiso de ejecución
    for sub in (tmp, binf.parent):
        for p in sub.glob("*"):
            if p.is_file() and not p.is_symlink():
                low = p.name.lower()
                if low.startswith(("llama", "lib", "ggml")) or low.endswith((".dylib", ".so")):
                    _is_exec(p)
                    for q in sub.glob(p.name + ".*"):
                        _is_exec(q)
    name = target.name
    final = TOOLS / "llamacpp" / name
    _replace_dir(tmp, final)
    if new_tag:
        # limpieza de carpetas de versiones anteriores de la misma plataforma/variante
        root = TOOLS / "llamacpp"
        suffix = f"-{plat}-{variant}"
        for old in (list(root.iterdir()) if root.is_dir() else []):
            if old.is_dir() and old.name != name and old.name.endswith(suffix):
                shutil.rmtree(old, ignore_errors=True)
    d = final
    if not (d / client_bin("llama-server")).is_file() and (d / "bin" / client_bin("llama-server")).is_file():
        d = d / "bin"
    _save_engine_state("llamacpp", {"tag": tag, "variant": variant, "platform": plat, "dir": str(d),
                                    "installed_at": utc()})
    set_progress(task="engine", target="llamacpp", status="done", percent=100, message=None, error=None)
    return {"engine": "llamacpp", "tag": tag, "variant": variant, "dir": str(d)}


def install_engine(name: str, lang: str = "es") -> dict:
    name = (name or "").lower()
    if name == "basalt":
        return install_basalt(lang)
    if name in ("llamacpp", "llama.cpp", "llama"):
        return install_llamacpp(lang)
    raise InstallError("err.engine_unknown", engine=name)


def engines_status() -> dict:
    bst = engine_state().get("basalt") or {}
    installed = basalt_installed()
    # la versión realmente instalada manda sobre la del catálogo (tras actualizar)
    ver = str(bst.get("version") or "") or engines_config()["basalt"]["version"]
    return {
        "basalt": {"installed": installed, "version": ver,
                   "dir": str(basalt_launch_dir()) if installed else None,
                   "state": bst or None},
        "llamacpp": llamacpp_status(),
    }


# ---------------------------------------------------------------------------
# Actualizaciones de motores (GitHub)
# ---------------------------------------------------------------------------
def _version_key(tag: str) -> tuple:
    """Clave comparable de un tag: 'v0.8.0' -> (0, 8, 0); 'b13504' -> (13504,)."""
    nums = tuple(int(x) for x in re.findall(r"\d+", str(tag or "")))
    return nums or (0,)


def _tag_scheme(tag: str) -> str:
    t = str(tag or "")
    if re.match(r"^b\d+$", t):
        return "build"
    if re.match(r"^v?\d+(\.\d+)+", t):
        return "semver"
    return "other"


def _release_date(name: str, tag: str, fetch: bool = True) -> str | None:
    """Fecha de publicación de una release de GitHub, cacheada por tag en
    state/engine_updates.json. fetch=False solo lee la caché (sin red)."""
    if not tag:
        return None
    cache = read_json(STATE / "engine_updates.json", None) or {}
    entry = cache.get(name) or {}
    dates = entry.get("dates") or {}
    if dates.get(tag):
        return str(dates[tag])
    repo = engine_repo(name)
    if not repo or not fetch:
        return None
    try:
        data = http_json("https://api.github.com/repos/" + repo + "/releases/tags/" + urllib.parse.quote(str(tag)),
                         timeout=15)
        published = str(data.get("published_at") or "").strip() or None
    except Exception:
        return None
    if published:
        entry = dict(entry)
        dates = dict(dates)
        dates[tag] = published
        entry["dates"] = dict(list(dates.items())[-4:])  # evita crecer sin límite
        cache[name] = entry
        save_json(STATE / "engine_updates.json", cache)
    return published


def _is_newer(latest: str, cur: str, name: str, fetch: bool = True) -> bool:
    """True si 'latest' es más reciente que 'cur'.
    Con el mismo esquema de tags se comparan los números; con esquemas distintos
    (p. ej. llama.cpp publica builds diarios 'bNNNNN' y estables 'vX.Y.Z' en paralelo)
    se comparan las fechas de publicación de las releases."""
    if not latest or not cur:
        return False
    if _tag_scheme(latest) == _tag_scheme(cur):
        try:
            return _version_key(latest) > _version_key(cur)
        except Exception:
            return False
    try:
        d_latest = _release_date(name, latest, fetch=fetch)
        d_cur = _release_date(name, cur, fetch=fetch)
        if d_latest and d_cur:
            return str(d_latest) > str(d_cur)
    except Exception:
        pass
    return False


def engine_repo(name: str) -> str | None:
    """Repositorio GitHub del motor: campo 'repo' o derivado de 'release_url'."""
    eng = engines_config().get(name) or {}
    repo = eng.get("repo")
    if repo:
        return str(repo)
    m = re.match(r"https://github\.com/([^/]+/[^/]+)/releases", str(eng.get("release_url") or ""))
    return m.group(1) if m else None


def _release_asset(name: str, new_tag: str, old_tag: str, url: str) -> dict | None:
    """{url, size} del asset de esta plataforma en una release de GitHub.
    Coincidencia exacta por nombre (sustituyendo la tag); si no existe, coincidencia
    aproximada por SO/arquitectura/variante (llama.cpp cambia la versión de CUDA en el
    nombre entre builds, p. ej. cuda-13.5 -> cuda-14.1)."""
    repo = engine_repo(name)
    if not repo:
        return None
    base = os.path.basename(urllib.parse.urlparse(str(url)).path)
    want = base.replace(old_tag, new_tag) if old_tag and old_tag in base else base
    try:
        data = http_json("https://api.github.com/repos/" + repo + "/releases/tags/" + urllib.parse.quote(str(new_tag)),
                         timeout=20)
    except Exception:
        return None
    assets = data.get("assets") or []

    def pick(cands: list) -> dict | None:
        for a in cands:
            an = str(a.get("name") or "")
            if an == want:
                return {"url": a.get("browser_download_url"), "size": a.get("size")}
        return None

    got = pick(assets)
    if got or not (old_tag and old_tag in base):
        return got
    pre, rest = base.split(old_tag, 1)
    toks = [t for t in rest.split("-") if t]
    os_tok = next((t for t in toks if t in ("win", "ubuntu", "macos")), None)
    arch = toks[-1].rsplit(".", 1)[0] if toks and "." in toks[-1] else (toks[-1] if toks else "")
    vtok = next((t for t in toks if t in ("cpu", "cuda", "metal")), None)
    pat = re.compile(r"^" + re.escape(pre) + r"-" + re.escape(str(new_tag)) + r"-bin-([A-Za-z0-9.-]+)\.(zip|tar\.gz)$")
    fam, other = [], []
    for a in assets:
        mm = pat.match(str(a.get("name") or ""))
        if not mm:
            continue
        parts = mm.group(1).split("-")
        if os_tok and os_tok not in parts:
            continue
        if arch and parts[-1] != arch:
            continue
        (fam if (vtok and vtok in parts) else other).append(a)
    return pick(fam) or pick(other)


def latest_engine_tag(name: str, force: bool = False) -> str | None:
    """Última tag de release en GitHub. Cache ~6 h en state/engine_updates.json."""
    cache = read_json(STATE / "engine_updates.json", None) or {}
    entry = cache.get(name) or {}
    now = time.time()
    if not force and entry.get("tag") and now - float(entry.get("at") or 0) < 6 * 3600:
        return entry.get("tag")
    repo = engine_repo(name)
    if not repo:
        return entry.get("tag")
    try:
        data = http_json("https://api.github.com/repos/" + repo + "/releases/latest", timeout=15)
        tag = str(data.get("tag_name") or "").strip() or None
    except Exception:
        return entry.get("tag")  # sin red: usar lo último cacheado
    entry = dict(entry)
    entry.update(at=now, tag=tag)
    cache[name] = entry
    save_json(STATE / "engine_updates.json", cache)
    return tag


def _installed_engine_tag(name: str) -> str | None:
    """Tag de la versión instalada según state/engines.json (con fallback al catálogo)."""
    st = engine_state().get(name) or {}
    eng = engines_config().get(name) or {}
    if name == "basalt":
        v = str(st.get("version") or "").strip()
        if not v:
            return None
        return v if v.startswith("v") else "v" + v
    tag = str(st.get("tag") or "").strip()
    return tag or (str(eng.get("tag") or "").strip() or None)


def engine_updates(force: bool = False) -> dict:
    """Compara la versión instalada de cada motor con la última release de GitHub.
    Nunca lanza excepción (sin red devuelve lo cacheado)."""
    out = {}
    for name in ("basalt", "llamacpp"):
        cur = _installed_engine_tag(name)
        row = {"installed_tag": cur, "latest_tag": None, "update": False}
        if cur:
            try:
                latest = latest_engine_tag(name, force=force)
            except Exception:
                latest = None
            row["latest_tag"] = latest
            try:
                row["update"] = bool(latest) and _is_newer(latest, cur, name)
            except Exception:
                row["update"] = False
        out[name] = row
    return out


def update_engine(name: str, lang: str = "es") -> dict:
    """Actualiza un motor instalado a la última release de GitHub."""
    name = (name or "").lower()
    if name == "basalt":
        cur, latest = _installed_engine_tag("basalt"), latest_engine_tag("basalt", force=True)
        if not cur:
            raise InstallError("err.engine_missing", engine="Basalt")
        if not latest or not _is_newer(latest, cur, "basalt"):
            raise InstallError("err.engine_uptodate", engine="Basalt")
        return install_basalt(lang, new_tag=latest)
    if name in ("llamacpp", "llama.cpp", "llama"):
        cur, latest = _installed_engine_tag("llamacpp"), latest_engine_tag("llamacpp", force=True)
        if not cur:
            raise InstallError("err.engine_missing", engine="llama.cpp")
        if not latest or not _is_newer(latest, cur, "llamacpp"):
            raise InstallError("err.engine_uptodate", engine="llama.cpp")
        return install_llamacpp(lang, new_tag=latest)
    raise InstallError("err.engine_unknown", engine=name)


# ---------------------------------------------------------------------------
# Cloudflared
# ---------------------------------------------------------------------------
def cloudflared_path() -> Path | None:
    p = TOOLS / "cloudflared" / client_bin("cloudflared")
    return p if p.is_file() else None


def install_cloudflared(lang: str = "es") -> dict:
    eng = engines_config()["cloudflared"]
    tag = platform_tag()
    asset = eng["assets"].get(tag)
    if not asset or not asset.get("url"):
        raise InstallError("err.engine_platform", engine="cloudflared", platform=tag)
    dest_dir = TOOLS / "cloudflared"
    dest_dir.mkdir(parents=True, exist_ok=True)
    final = dest_dir / client_bin("cloudflared")
    archive = asset.get("archive", "bin")
    set_progress(task="tool", target="cloudflared", status="running", label=f"cloudflared {eng['version']}",
                 percent=0, done=0, total=asset.get("size"), message=None, error=None)
    if archive == "tgz":
        f = download(asset["url"], CACHE / "downloads" / os.path.basename(asset["url"]), sha256=asset.get("sha256"),
                     size=asset.get("size"), label="cloudflared", task="tool")
        tmp = dest_dir / ".new"
        shutil.rmtree(tmp, ignore_errors=True)
        safe_extract(f, tmp)
        found = next((p for p in tmp.rglob("cloudflared") if p.is_file()), None)
        if not found:
            raise InstallError("err.download", what="cloudflared", detail="binario no encontrado")
        shutil.move(str(found), str(final))
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        f = download(asset["url"], CACHE / "downloads" / os.path.basename(urllib.parse.urlparse(asset["url"]).path),
                     sha256=asset.get("sha256"), size=asset.get("size"), label="cloudflared", task="tool")
        shutil.copy2(f, final)
    if not IS_WIN:
        _is_exec(final)
    _save_engine_state("cloudflared", {"version": eng["version"], "path": str(final), "installed_at": utc()})
    set_progress(task="tool", target="cloudflared", status="done", percent=100, message=None, error=None)
    return {"cloudflared": str(final), "version": eng["version"]}


# ---------------------------------------------------------------------------
# Modelos (packs del catálogo y packs GGUF personalizados de Hugging Face)
# ---------------------------------------------------------------------------
def _existing_ok(dest: Path, size, sha256) -> bool:
    if not dest.is_file():
        return False
    if size and dest.stat().st_size != int(size):
        return False
    return True


def install_pack(pack_id: str, lang: str = "es") -> dict:
    model, pack = catalog.get_pack(pack_id)
    if not model or not pack:
        raise InstallError("err.model_unknown")
    files = catalog.pack_files(pack)
    base = catalog.pack_dir(model, pack)
    total = sum(int(f.get("size") or 0) for f in files)
    remaining = sum(int(f.get("size") or 0) for f in files if not _existing_ok(base / f["path"], f.get("size"), f.get("sha256")))
    with contextlib.suppress(OSError):
        free = shutil.disk_usage(str(MODEL_DIR if MODEL_DIR.exists() else ROOT)).free
        if remaining and free < remaining + 1024 * 1024 * 1024:
            raise InstallError("err.disk", need=_fmt_bytes(remaining), free=_fmt_bytes(free))
    label = catalog.display_name(model, pack)
    set_progress(task="model", target=pack_id, status="running", label=label, percent=0, done=0,
                 total=total, file_index=0, files=len(files), message=None, error=None)
    for i, f in enumerate(files):
        dest = catalog.safe_path(base / f["path"], MODEL_DIR)
        if _existing_ok(dest, f.get("size"), f.get("sha256")):
            set_progress(task="model", target=pack_id, status="running", label=label, file_index=i + 1,
                         files=len(files), file=f["path"])
            continue
        set_progress(task="model", target=pack_id, status="running", label=label, file_index=i + 1,
                     files=len(files), file=f["path"])
        download(f["url"], dest, sha256=f.get("sha256"), size=f.get("size"),
                 label=f"{label} · {os.path.basename(f['path'])}", task="model")
    if not catalog.installed(model, pack):
        raise InstallError("err.download", what=label, detail="faltan archivos tras la descarga")
    set_progress(task="model", target=pack_id, status="done", percent=100, done=total, total=total,
                 message=None, error=None)
    return {"pack_id": pack_id, "dir": str(base), "files": len(files), "bytes": total}


def remove_pack(pack_id: str) -> dict:
    model, pack = catalog.get_pack(pack_id)
    if not model or not pack:
        raise InstallError("err.model_unknown")
    cfg = load_settings()
    if cfg.get("model") == pack_id:
        raise InstallError("err.model_in_use")
    base = catalog.pack_dir(model, pack)
    if base.exists() and str(base.resolve()).startswith(str(MODEL_DIR.resolve())):
        shutil.rmtree(base, ignore_errors=True)
    if pack.get("custom"):
        catalog.unregister_custom_pack(pack_id)
    return {"pack_id": pack_id, "removed": True}


def install_hf_quant(repo: str, quant_id: str, model_type: str | None = None, name: str | None = None,
                     lang: str = "es") -> dict:
    """Instala una cuantización GGUF descubierta en Hugging Face y la registra como pack."""
    info = catalog.hf_repo_quants(repo, model_type=model_type, limit=0)
    quant = next((q for q in info["quants"] if q["id"] == quant_id), None)
    if not quant:
        raise InstallError("err.model_unknown")
    model_meta = catalog.register_custom_pack(repo, quant, name=name)
    pack = next(p for p in model_meta["packs"] if p["id"] == "hf-" + quant["id"])
    result = install_pack(pack["id"], lang=lang)
    result["model_id"] = model_meta["id"]
    return result


# ---------------------------------------------------------------------------
# Clientes de IA portables (OpenCode, Claude Code, Codex)
# ---------------------------------------------------------------------------
def client_install_dir(name: str, version: str) -> Path:
    return CLIENT_DIR / name / re.sub(r"[^A-Za-z0-9._-]", "_", version)


def find_client_binary(name: str) -> Path | None:
    root = CLIENT_DIR / name
    if not root.is_dir():
        return None
    exe = client_bin(name if name != "claude" else "claude")
    cands = sorted([p for p in root.rglob(exe) if p.is_file()], key=lambda p: p.stat().st_mtime, reverse=True)
    if cands:
        return cands[0]
    if name == "claude":
        cands = sorted([p for p in root.rglob("claude.exe") if p.is_file()], key=lambda p: p.stat().st_mtime, reverse=True)
        if cands:
            return cands[0]
    if name == "opencode":
        cands = sorted([p for p in root.rglob("opencode.exe") if p.is_file()], key=lambda p: p.stat().st_mtime, reverse=True)
        if cands:
            return cands[0]
    if name == "codex":
        cands = sorted([p for p in root.rglob("codex.exe") if p.is_file()], key=lambda p: p.stat().st_mtime, reverse=True)
        if cands:
            return cands[0]
    return None


def install_opencode(lang: str = "es") -> dict:
    eng = engines_config()["clients"]["opencode"]
    tag = platform_tag()
    asset = eng["assets"].get(tag)
    if not asset:
        raise InstallError("err.engine_platform", engine="OpenCode", platform=tag)
    version = eng["version"]
    set_progress(task="client", target="opencode", status="running", label=f"OpenCode {version}", percent=0,
                 done=0, total=asset.get("size"), message=None, error=None)
    ext = ".zip" if asset["url"].endswith(".zip") else ".tar.gz"
    archive = download(asset["url"], CACHE / "downloads" / f"opencode-{version}-{tag}{ext}",
                       sha256=asset.get("sha256"), size=asset.get("size"), label=f"OpenCode {version}", task="client")
    target = client_install_dir("opencode", version)
    tmp = CLIENT_DIR / "opencode" / (".new-" + version)
    shutil.rmtree(tmp, ignore_errors=True)
    safe_extract(archive, tmp, "zip" if ext == ".zip" else "tar")
    _flatten_single_dir(tmp)
    for p in tmp.rglob("*"):
        if p.is_file() and p.name.lower().startswith("opencode"):
            _is_exec(p)
    _replace_dir(tmp, target)
    _save_engine_state("client_opencode", {"version": version, "installed_at": utc()})
    set_progress(task="client", target="opencode", status="done", percent=100, message=None, error=None)
    return {"client": "opencode", "version": version, "dir": str(target)}


def install_codex(lang: str = "es") -> dict:
    eng = engines_config()["clients"]["codex"]
    tag = platform_tag()
    asset = eng["assets"].get(tag)
    if not asset:
        raise InstallError("err.engine_platform", engine="Codex", platform=tag)
    version = eng["version"]
    label = f"Codex {version}"
    set_progress(task="client", target="codex", status="running", label=label, percent=0, done=0,
                 total=asset.get("size"), message=None, error=None)
    ext = ".zip" if asset["url"].endswith(".zip") else ".tar.gz"
    archive = download(asset["url"], CACHE / "downloads" / f"codex-{version}-{tag}{ext}",
                       sha256=asset.get("sha256"), size=asset.get("size"), label=label, task="client")
    target = client_install_dir("codex", version)
    tmp = CLIENT_DIR / "codex" / (".new-" + version)
    shutil.rmtree(tmp, ignore_errors=True)
    safe_extract(archive, tmp, "zip" if ext == ".zip" else "tar")
    _flatten_single_dir(tmp)
    for p in tmp.rglob("*"):
        if p.is_file() and (p.name.lower().startswith("codex") and (p.suffix.lower() in (".exe", "") or IS_WIN)):
            _is_exec(p)
    _replace_dir(tmp, target)
    _save_engine_state("client_codex", {"version": version, "installed_at": utc()})
    set_progress(task="client", target="codex", status="done", percent=100, message=None, error=None)
    return {"client": "codex", "version": version, "dir": str(target)}


def claude_version() -> str:
    req = urllib.request.Request(engines_config()["clients"]["claude"]["channel_url"],
                                 headers={"User-Agent": USER_AGENT, "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=20) as r:
        v = r.read(64).decode("ascii", "replace").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", v):
        raise InstallError("err.download", what="Claude Code", detail="versión no reconocida")
    return v


def claude_manifest(version: str) -> dict:
    base = engines_config()["clients"]["claude"]["download_base"]
    return http_json(f"{base}/{version}/manifest.json", timeout=25)


def install_claude(lang: str = "es") -> dict:
    eng = engines_config()["clients"]["claude"]
    tag = platform_tag()
    plat = eng["platforms"].get(tag)
    if not plat:
        raise InstallError("err.engine_platform", engine="Claude Code", platform=tag)
    version = claude_version()
    manifest = claude_manifest(version)
    pinfo = (manifest.get("platforms") or {}).get(plat)
    if not pinfo:
        raise InstallError("err.engine_platform", engine="Claude Code", platform=plat)
    binary = pinfo.get("binary") or "claude"
    size = pinfo.get("size")
    checksum = pinfo.get("checksum")
    url = f"{eng['download_base']}/{version}/{plat}/{binary}"
    label = f"Claude Code {version}"
    set_progress(task="client", target="claude", status="running", label=label, percent=0, done=0,
                 total=size, message=None, error=None)
    target = client_install_dir("claude", version)
    target.mkdir(parents=True, exist_ok=True)
    dest = target / (binary if not IS_WIN else "claude.exe")
    f = download(url, dest, sha256=checksum, size=size, label=label, task="client")
    if not IS_WIN:
        _is_exec(f)
    _save_engine_state("client_claude", {"version": version, "platform": plat, "installed_at": utc()})
    set_progress(task="client", target="claude", status="done", percent=100, message=None, error=None)
    return {"client": "claude", "version": version, "dir": str(target)}


def install_client(name: str, lang: str = "es") -> dict:
    name = (name or "").lower()
    if name == "opencode":
        return install_opencode(lang)
    if name == "codex":
        return install_codex(lang)
    if name in ("claude", "claude-code"):
        return install_claude(lang)
    raise InstallError("err.no_client")
