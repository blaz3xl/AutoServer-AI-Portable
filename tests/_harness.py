"""Ayuda para las pruebas aisladas del producto portable.

Cada prueba crea una copia temporal del producto (AUTOSERVER_ROOT apuntando a ella)
para no tocar una instalación real. Nada de las pruebas usa el red local real,
el firewall ni el almacén TLS del sistema.
"""
from __future__ import annotations

import contextlib
import http.client
import http.server
import json
import os
import shutil
import socket
import socketserver
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
# Carpetas pesadas que las pruebas no necesitan (el motor se simula con un
# servidor falso y ensure_dirs() recrea las carpetas vacías que faltan).
SKIP = {".git", "__pycache__", ".pytest_cache",
        "model", "runtime", "engine", "cache", "tools", "*.lock"}


def free_port(host: str = "127.0.0.1") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return s.getsockname()[1]


def make_root() -> Path:
    """Copia el producto a una carpeta temporal y devuelve su ruta."""
    dst = Path(tempfile.mkdtemp(prefix="autoserver-test-", dir="/tmp"))
    shutil.copytree(REPO, dst, ignore=shutil.ignore_patterns(*SKIP), dirs_exist_ok=True)
    (dst / "app" / "__pycache__").mkdir(parents=True, exist_ok=True)
    # La copia no debe heredar secretos ni estado de procesos de una
    # instalación real: el root de pruebas arranca como instalación nueva.
    # config/ (server.json con token de chat, credential.dpapi, tls/) no se
    # versiona: en una instalación nueva no existe y se recrea con valores por defecto.
    shutil.rmtree(dst / "config", ignore_errors=True)
    for name in ("panel.token", "internal.key", "daemon.json", "job.json",
                 "progress.json", "panel.json", "engines.json", "basalt.json"):
        with contextlib.suppress(OSError):
            (dst / "state" / name).unlink()
    for lock in (dst / "state").glob("*.lock"):
        with contextlib.suppress(OSError):
            lock.unlink()
    return dst


def import_app(root: Path):
    """Importa los módulos de app/ del producto con AUTOSERVER_ROOT=root."""
    os.environ["AUTOSERVER_ROOT"] = str(root)
    app_dir = str(root / "app")
    if app_dir not in sys.path:
        sys.path.insert(0, app_dir)
    # limpia módulos ya cargados de otra raíz
    for name in list(sys.modules):
        if name in ("as_core", "catalog", "clients", "daemon", "gateway", "hardware", "installer",
                    "i18n", "network", "panel_api", "panel_server", "runners", "tlsgen", "tunnel", "worker",
                    "cli", "test_harness"):
            sys.modules.pop(name, None)
    import importlib
    mods = ("as_core", "catalog", "clients", "daemon", "gateway", "hardware", "installer",
            "i18n", "network", "panel_api", "panel_server", "runners", "tlsgen", "tunnel", "worker", "cli")
    return {name: importlib.import_module(name) for name in mods}


def req(port: int, method: str, path: str, headers=None, body=None, timeout: float = 30):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    h = dict(headers or {})
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    data = r.read()
    hs = {k.lower(): v for k, v in r.getheaders()}
    status = r.status
    c.close()
    return status, hs, data


class UpstreamEngine(http.server.BaseHTTPRequestHandler):
    """Motor simulado: valida la clave interna y responde en SSE/JSON como llama.cpp."""

    protocol_version = "HTTP/1.1"
    last: dict = {}
    internal_key = "internal-key-test"

    def log_message(self, *args):
        pass

    def _authed(self) -> bool:
        return self.headers.get("Authorization") == "Bearer " + type(self).internal_key

    def do_GET(self):
        if not self._authed():
            body = b'{"error":"no auth"}'
            self.send_response(401)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/health":
            body = json.dumps({"loaded": True, "data": [{"id": "qwen-local"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        auth = self.headers.get("Authorization")
        try:
            payload = json.loads(raw) if raw else None
        except ValueError:
            payload = None
        type(self).last = {"path": self.path, "auth": auth, "payload": payload}
        if not self._authed():
            body = b'{"error":{"message":"bad internal key"}}'
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        stream = isinstance(payload, dict) and payload.get("stream")
        if self.path == "/v1/chat/completions" and stream:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            for chunk in ("Hola", " mundo", "!"):
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": chunk}}]}).encode() + b"\n\n")
                self.wfile.flush()
                time.sleep(0.12)
            self.wfile.write(b"data: " + json.dumps({"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 3}}).encode() + b"\n\n")
            self.wfile.write(b"data: " + json.dumps({"choices": [], "timings": {"predicted_per_second": 42.0, "predicted_n": 3, "prompt_n": 5}}).encode() + b"\n\n")
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            self.close_connection = True
            return
        if self.path == "/v1/messages" and stream:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"event: message_start\ndata: {\"type\":\"message_start\"}\n\n")
            self.wfile.write(b"event: content_block_delta\ndata: {\"type\":\"content_block_delta\",\"delta\":{\"type\":\"text_delta\",\"text\":\"hola\"}}\n\n")
            self.wfile.write(b"event: message_stop\ndata: {\"type\":\"message_stop\"}\n\n")
            self.wfile.flush()
            self.close_connection = True
            return
        if self.path == "/v1/chat/completions":
            body = json.dumps({"id": "x", "choices": [{"message": {"role": "assistant", "content": "respuesta ok"}}],
                               "usage": {"prompt_tokens": 4, "completion_tokens": 2}}).encode()
        else:
            body = json.dumps({"ok": True, "echo": payload}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _ReuseTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class EngineServer:
    def __init__(self, port: int):
        self.port = port
        self.srv = _ReuseTCPServer(("127.0.0.1", port), UpstreamEngine)
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.srv.shutdown()
        self.srv.server_close()


class Runner:
    """Pequeño framework de aserciones con recuento de fallos."""

    def __init__(self, name: str):
        self.name = name
        self.fails: list[str] = []
        self.passed = 0

    def check(self, label: str, cond, extra=""):
        if cond:
            self.passed += 1
            print(f"  PASS {label}")
        else:
            self.fails.append(label)
            print(f"  FAIL {label} {extra if not cond else ''}")

    def finish(self) -> bool:
        print(f"\n[{self.name}] {self.passed} OK, {len(self.fails)} fallos")
        if self.fails:
            print("FALLOS:", ", ".join(self.fails))
        return not self.fails


def wait_port(port: int, timeout: float = 25.0, host: str = "127.0.0.1") -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.3):
                return True
        except OSError:
            time.sleep(0.1)
    return False
