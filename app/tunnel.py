"""Túnel de Cloudflare (quick tunnel) para compartir el chatbot por Internet.

El túnel solo apunta a la pasarela local (127.0.0.1). Las peticiones que llegan
con cabeceras de Cloudflare únicamente pueden usar las rutas /chat/<token>;
la API /v1 nunca se expone.
"""
from __future__ import annotations

import contextlib
import os
import re
import subprocess
import threading
import time

from as_core import (CACHE, LOGS, STATE, creation_flags_no_window, kill_pid, pid_alive, read_json,
                     safe_environment, save_json, subprocess_kwargs, utc)

URL_RE = re.compile(r"https://[a-z0-9][a-z0-9-]*\.trycloudflare\.com")
STATE_PATH = STATE / "tunnel.json"


def read_state() -> dict:
    st = read_json(STATE_PATH, {}) or {}
    return st if isinstance(st, dict) else {}


def write_state(**fields) -> dict:
    st = read_state()
    st.update(fields)
    save_json(STATE_PATH, st)
    return st


def chat_url(base: str, token: str) -> str:
    return base.rstrip("/") + "/chat/" + token


class Tunnel:
    """Gestiona un proceso cloudflared hijo."""

    def __init__(self, log_path=None):
        self.log_path = log_path or (LOGS / "tunnel.log")
        self.proc = None
        self.base = None
        self.error = None
        self.started_at = None
        self.lock = threading.RLock()

    # ------------------------------------------------------------------
    def log_tail(self, lines: int = 8) -> str:
        try:
            with open(self.log_path, "r", encoding="utf-8", errors="replace") as f:
                data = f.readlines()
            return " ".join(x.strip() for x in data[-lines:] if x.strip())[:400]
        except OSError:
            return ""

    def alive(self) -> bool:
        with self.lock:
            return self.proc is not None and self.proc.poll() is None

    def start(self, exe: str, port: int) -> None:
        with self.lock:
            self.stop()
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                with open(self.log_path, "w", encoding="utf-8") as f:
                    f.write(f"# {utc()} cloudflared -> http://127.0.0.1:{int(port)}\n")
                logf = open(self.log_path, "ab")
            except OSError:
                logf = subprocess.DEVNULL  # type: ignore[assignment]
            env = safe_environment({
                "HOME": str(CACHE / "home"),
                "USERPROFILE": str(CACHE / "home"),
                "TMPDIR": str(CACHE / "temp"),
            })
            cmd = [str(exe), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{int(port)}"]
            kw = dict(stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=str(CACHE / "home"),
                      env=env, close_fds=True)
            if os.name == "nt":
                kw["creationflags"] = creation_flags_no_window() | 0x00000200  # CREATE_NO_WINDOW | NEW_PROCESS_GROUP
            else:
                kw["start_new_session"] = True
            self.proc = subprocess.Popen(cmd, **kw)
            if logf is not subprocess.DEVNULL:
                logf.close()
            self.base = None
            self.error = None
            self.started_at = time.time()
            write_state(status="starting", base=None, url=None, pid=self.proc.pid, error=None,
                        started=utc(), log=str(self.log_path))

    def poll(self, token: str) -> dict:
        """Revisa el proceso y el registro; devuelve el estado actual."""
        with self.lock:
            st = read_state()
            if self.proc is None:
                return st
            if self.base is None and self.proc.poll() is None:
                try:
                    with open(self.log_path, "r", encoding="utf-8", errors="replace") as f:
                        text = f.read()
                    m = URL_RE.search(text)
                    if m:
                        self.base = m.group(0)
                        self.error = None
                        return write_state(status="running", base=self.base, url=chat_url(self.base, token),
                                           pid=self.proc.pid, error=None)
                except OSError:
                    pass
            code = self.proc.poll()
            if code is not None:
                # El proceso terminó
                tail = self.log_tail()
                if self.base and code == 0:
                    st = write_state(status="stopped", base=None, url=None, pid=None, error=None)
                else:
                    msg = tail or f"cloudflared terminó con código {code}"
                    self.error = msg
                    st = write_state(status="error", base=None, url=None, pid=None, error=msg[:300])
                self.proc = None
                self.base = None
                return st
            return st

    def stop(self) -> None:
        with self.lock:
            proc = self.proc
            self.proc = None
            self.base = None
            if proc is not None:
                with contextlib.suppress(Exception):
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=4)
                        except Exception:
                            proc.kill()
                            with contextlib.suppress(Exception):
                                proc.wait(timeout=2)
            self.error = None
            st = read_state()
            if st.get("status") not in (None, "stopped"):
                write_state(status="stopped", base=None, url=None, pid=None, error=None)

    def kill_orphan(self) -> None:
        """Mata un cloudflared huérfano que quedó de una ejecución anterior."""
        st = read_state()
        pid = st.get("pid")
        if pid and int(pid) != os.getpid() and pid_alive(int(pid)):
            # Solo si el estado era de un túnel en marcha
            if st.get("status") in ("starting", "running"):
                kill_pid(int(pid), tree=True)
        if st.get("status") in ("starting", "running"):
            write_state(status="stopped", base=None, url=None, pid=None, error=None)
