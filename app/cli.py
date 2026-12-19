"""Interfaz de línea de comandos y punto de entrada de los lanzadores.

Uso:
    python app/cli.py open-panel [--no-browser]   inicia el panel (si hace falta) y abre el navegador
    python app/cli.py panel-url                   imprime la URL del panel con su token de sesión
    python app/cli.py stop                        detiene servidor y panel
    python app/cli.py status                      estado en JSON
    python app/cli.py run-panel                   ejecuta el servidor del panel en primer plano
    python app/cli.py shortcut                    crea el acceso directo del escritorio (Windows)
"""
from __future__ import annotations

import contextlib
import json
import os
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from as_core import (APP, IS_MAC, IS_WIN, LOGS, ROOT, STATE, api_call, ensure_dirs, is_wsl,  # noqa: E402
                     kill_pid, load_settings, panel_token, pid_alive, port_free, python_exe,
                     read_json, save_json, subprocess_kwargs)


def panel_port() -> int:
    st = read_json(STATE / "panel.json", {}) or {}
    try:
        if int(st.get("port") or 0):
            return int(st["port"])
    except (TypeError, ValueError):
        pass
    return int(load_settings().get("panel_port", 8765))


def panel_alive() -> bool:
    st = read_json(STATE / "panel.json", {}) or {}
    pid = int(st.get("pid") or 0)
    if pid and pid_alive(pid) and _tcp_ok("127.0.0.1", panel_port()):
        return True
    return _tcp_ok("127.0.0.1", panel_port())


def _tcp_ok(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=0.4):
            return True
    except OSError:
        return False


def ensure_panel(timeout: float = 25.0) -> int:
    """Arranca el servidor del panel en segundo plano si no está activo. Devuelve el puerto."""
    ensure_dirs()
    if panel_alive():
        return panel_port()
    env = os.environ.copy()
    env["AUTOSERVER_ROOT"] = str(ROOT)
    logf = open(LOGS / "panel.out", "ab")
    kw = subprocess_kwargs(detached=True)
    kw.update(stdout=logf, stderr=subprocess.STDOUT, cwd=str(ROOT), env=env)
    try:
        subprocess.Popen([python_exe(), "-B", str(APP / "panel_server.py")], **kw)
    finally:
        with contextlib.suppress(Exception):
            logf.close()
    deadline = time.time() + timeout
    while time.time() < deadline:
        if panel_alive():
            return panel_port()
        time.sleep(0.15)
    raise SystemExit("No se pudo iniciar el panel. Revisa logs/panel.log / Could not start the panel. See logs/panel.log")


def panel_url(with_token: bool = True) -> str:
    port = panel_port()
    url = f"http://127.0.0.1:{port}/"
    if with_token:
        tok = panel_token(create=False)
        if tok:
            url += "#t=" + tok
    return url


def open_browser(url: str) -> None:
    try:
        if IS_WIN:
            os.startfile(url)  # type: ignore[attr-defined]
            return
        if is_wsl():
            if subprocess.run(["which", "wslview"], capture_output=True).returncode == 0:
                subprocess.Popen(["wslview", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            subprocess.Popen(["cmd.exe", "/c", "start", "", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        if IS_MAC:
            subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        for opener in ("xdg-open", "gio"):
            if subprocess.run(["which", opener], capture_output=True).returncode == 0:
                args = [opener, "open", url] if opener == "gio" else [opener, url]
                subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
    except Exception:
        pass
    with contextlib.suppress(Exception):
        webbrowser.open(url)


def _linux_desktop_dir() -> Path | None:
    home = Path.home()
    cfg = home / ".config" / "user-dirs.dirs"
    try:
        if cfg.is_file():
            for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if line.startswith("XDG_DESKTOP_DIR="):
                    val = line.split("=", 1)[1].strip().strip('"').replace("$HOME", str(home))
                    p = Path(val)
                    if p.is_dir():
                        return p
    except OSError:
        pass
    for name in ("Desktop", "Escritorio", "Área de trabajo", "Bureau"):
        p = home / name
        if p.is_dir():
            return p
    return None


def ensure_desktop_shortcut() -> None:
    """Crea (una vez, sin sobrescribir si ya está) el acceso directo del escritorio en Linux/macOS."""
    if IS_WIN or is_wsl():
        return
    home = Path.home()
    if IS_MAC:
        desk = home / "Desktop"
        if not desk.is_dir():
            return
        link = desk / "AutoServer AI.command"
        target = ROOT / "AutoServer-AI.command"
        try:
            if link.is_symlink():
                if os.path.realpath(link) == os.path.realpath(target):
                    return
                link.unlink()
            elif link.exists():
                return
            os.symlink(str(target), str(link))
        except OSError:
            pass
        return
    desk = _linux_desktop_dir()
    if desk is not None:
        entry = desk / "AutoServer AI.desktop"
        in_desktop = True
    else:
        # Sin carpeta de escritorio: entrada en el menú de aplicaciones (el desinstalador la borra)
        entry = home / ".local" / "share" / "applications" / "autoserver-ai.desktop"
        in_desktop = False
    content = _desktop_entry()
    try:
        if entry.exists() and entry.read_text(encoding="utf-8", errors="replace") == content:
            return
    except OSError:
        pass
    try:
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text(content, encoding="utf-8")
        with contextlib.suppress(OSError):
            os.chmod(entry, 0o755)
        if in_desktop:
            with contextlib.suppress(Exception):
                subprocess.run(["gio", "set", str(entry), "metadata::trusted", "true"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4)
    except OSError:
        pass


def _desktop_entry() -> str:
    script = ROOT / "AutoServer-AI.sh"
    icon = ROOT / "assets" / "autoserver.svg"
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        "Name=AutoServer AI\n"
        "Comment=Servidor, panel y chat de IA local / Local AI server, panel and chat\n"
        f'Exec=/bin/sh "{script}"\n'
        f'Path={ROOT}\n'
        "Icon=" + (str(icon) if icon.is_file() else "utilities-terminal") + "\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
        "StartupNotify=false\n"
    )


def cmd_open_panel(no_browser: bool) -> int:
    port = ensure_panel()
    with contextlib.suppress(Exception):
        ensure_desktop_shortcut()
    url = panel_url(with_token=True)
    print(f"AutoServer AI: {url.split('#')[0]}")
    if not no_browser:
        open_browser(url)
    return 0


def cmd_stop() -> int:
    cfg = load_settings()
    port = panel_port()
    tok = panel_token(create=False)
    st = read_json(STATE / "daemon.json", {}) or {}
    alive = int(st.get("pid") or 0) and pid_alive(int(st["pid"]))
    if alive:
        # pedir al panel que detenga el servidor limpiamente
        try:
            if panel_alive() and tok:
                api_call(port, tok, "POST", "/api/server.stop", {}, timeout=25)
        except Exception:
            pass
        save_json(STATE / "stop.json", {"at": time.time(), "by": "cli"})
        deadline = time.time() + 12
        while time.time() < deadline and pid_alive(int(st.get("pid") or 0)):
            time.sleep(0.15)
        dp = int(st.get("pid") or 0)
        if dp and pid_alive(dp):
            kill_pid(dp, tree=True)
        ep = int(st.get("engine_pid") or 0)
        if ep and ep != dp and pid_alive(ep):
            kill_pid(ep, tree=True)
    with contextlib.suppress(OSError):
        (STATE / "stop.json").unlink()
    # cerrar el panel
    if panel_alive() and tok:
        with contextlib.suppress(Exception):
            api_call(port, tok, "POST", "/api/panel.quit", {}, timeout=15)
        deadline = time.time() + 6
        while time.time() < deadline and panel_alive():
            time.sleep(0.15)
    pst = read_json(STATE / "panel.json", {}) or {}
    pp = int(pst.get("pid") or 0)
    if pp and pid_alive(pp):
        kill_pid(pp, tree=True)
    print("AutoServer AI detenido / stopped")
    return 0


def cmd_status() -> int:
    st = {
        "root": str(ROOT),
        "panel": {"alive": panel_alive(), "port": panel_port()},
        "daemon": read_json(STATE / "daemon.json", {}) or {},
    }
    print(json.dumps(st, ensure_ascii=False, indent=2))
    return 0


def cmd_shortcut() -> int:
    if not IS_WIN:
        print("Solo Windows")
        return 1
    ps1 = ROOT / "scripts" / "Desktop.ps1"
    code, out, err = 0, "", ""
    try:
        p = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1),
                            "-Action", "Create", "-Root", str(ROOT)], capture_output=True, timeout=60)
        code = p.returncode
        out = p.stdout.decode("utf-8", "replace")
        err = p.stderr.decode("utf-8", "replace")
    except OSError as e:
        err = str(e)
    if code == 0:
        print(out.strip() or "Acceso directo creado")
        return 0
    print((err or out or "No se pudo crear el acceso directo").strip()[:300])
    return 1


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "open-panel"
    flags = set(argv[2:])
    if cmd == "open-panel":
        return cmd_open_panel("--no-browser" in flags)
    if cmd == "ensure-panel":
        print(ensure_panel())
        return 0
    if cmd == "panel-url":
        ensure_panel()
        print(panel_url(with_token="--with-token" in flags))
        return 0
    if cmd == "stop":
        return cmd_stop()
    if cmd == "status":
        return cmd_status()
    if cmd == "run-panel":
        import panel_server
        return panel_server.main()
    if cmd == "shortcut":
        return cmd_shortcut()
    if cmd == "export-ca":
        # Imprime la ruta del certificado CA público (para instalarlo en otros equipos)
        ca = ROOT / "client" / "AutoServer-CA.pem"
        print(str(ca) if ca.is_file() else "")
        return 0 if ca.is_file() else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
