"""Servidor local del panel (127.0.0.1:8765): SPA + API con token de sesión.

Solo acepta conexiones desde 127.0.0.1, valida Host y Origin y exige la cabecera
X-Panel-Token (valor en state/panel.token, permisos 0600) en todas las rutas /api/.
"""
from __future__ import annotations

import contextlib
import hmac
import http.server
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.parse
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import clients  # noqa: E402
import installer  # noqa: E402
import panel_api  # noqa: E402
from as_core import (APP_NAME, APP_VERSION, IS_WIN, LOGS, ROOT, STATE, WEB, ensure_dirs, file_lock,  # noqa: E402
                     free_port, language, load_settings, panel_token, pid_alive, port_free, save_json,
                     save_settings)

PANEL_DIR = WEB / "panel"
PANEL_STATE = STATE / "panel.json"
PANEL_LOG = LOGS / "panel.log"

STATIC = {
    "index.html": "text/html; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
    "i18n.js": "application/javascript; charset=utf-8",
    "app.css": "text/css; charset=utf-8",
    "favicon.svg": "image/svg+xml",
}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; font-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
MAX_BODY = 512 * 1024


def panel_url(port: int | None = None, with_token: bool = False) -> str:
    st = panel_api.read_json(PANEL_STATE, {}) or {}
    p = int(port or st.get("port") or load_settings().get("panel_port", 8765))
    url = f"http://127.0.0.1:{p}/"
    if with_token:
        tok = panel_token(create=False)
        if tok:
            url += "#t=" + tok
    return url


class PanelServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, host: str, port: int):
        self.port_try = int(port)
        super().__init__((host, self.port_try), PanelHandler, bind_and_activate=False)
        try:
            if IS_WIN and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            elif os.name != "nt":
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.server_bind()
            self.server_activate()
        except BaseException:
            self.server_close()
            raise

    def verify_request(self, request, client_address):
        try:
            return client_address[0] == "127.0.0.1"
        except Exception:
            return False

    def handle_error(self, request, client_address):
        pass


class PanelHandler(http.server.BaseHTTPRequestHandler):
    server_version = "AutoServerPanel"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    # ------------------------------------------------------------------ utils
    def _lang(self) -> str:
        try:
            return language()
        except Exception:
            return "es"

    def _send(self, status: int, data: bytes, mime: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            with contextlib.suppress(BrokenPipeError, ConnectionResetError, OSError):
                self.wfile.write(data)
        self.close_connection = True

    def _json(self, status: int, obj: dict, extra: dict | None = None) -> None:
        raw = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send(status, raw, "application/json; charset=utf-8", extra)

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        if not host:
            return False
        name = host.rsplit(":", 1)[0] if not host.startswith("[") else host
        return name in ("127.0.0.1", "localhost")

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        port = self.server.server_address[1]
        allowed = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
        return origin.strip().lower() in allowed

    def _token_ok(self) -> bool:
        expected = panel_token(create=False)
        if not expected:
            return False
        given = self.headers.get("X-Panel-Token") or ""
        if not given:
            auth = self.headers.get("Authorization") or ""
            if auth.lower().startswith("bearer "):
                given = auth[7:].strip()
        return bool(given) and hmac.compare_digest(given.encode("utf-8", "replace"), expected.encode("utf-8"))

    # ------------------------------------------------------------------ rutas
    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def _dispatch(self, method: str):
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            if not self._host_ok():
                return self._json(403, {"ok": False, "error": "Forbidden host"})
            if method == "GET":
                return self._get(path)
            if path.startswith("/api/"):
                return self._api(path)
            return self._json(404, {"ok": False, "error": "Not found"})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            self.close_connection = True
        except Exception as e:
            with contextlib.suppress(Exception):
                with open(PANEL_LOG, "a", encoding="utf-8") as f:
                    f.write(f"error interno {type(e).__name__}: {str(e)[:200]}\n")
            with contextlib.suppress(Exception):
                self._json(500, {"ok": False, "error_key": "err.unknown", "error": "Error interno"})

    def _get(self, path: str):
        if path in ("/", "/index.html"):
            name = "index.html"
        elif path.startswith("/static/"):
            name = path[len("/static/"):]
        elif path == "/favicon.ico":
            name = "favicon.svg"
        else:
            return self._json(404, {"ok": False, "error": "Not found"})
        if name not in STATIC:
            return self._json(404, {"ok": False, "error": "Not found"})
        try:
            data = (PANEL_DIR / name).read_bytes()
        except OSError:
            return self._json(404, {"ok": False, "error": "Not found"})
        extra = {"Content-Security-Policy": CSP}
        if name == "favicon.svg":
            extra["Cache-Control"] = "public, max-age=86400"
        return self._send(200, data, STATIC[name], extra)

    def _api(self, path: str):
        lang = self._lang()
        if not self._origin_ok():
            return self._json(403, {"ok": False, "error_key": "err.origin", "error": panel_api._tr("err.origin", lang)})
        if not self._token_ok():
            return self._json(401, {"ok": False, "error_key": "err.auth", "error": panel_api._tr("err.auth", lang)})
        op = path[len("/api/"):].strip("/")
        if not re.fullmatch(r"[a-z0-9_.-]{1,40}", op):
            return self._json(404, {"ok": False, "error_key": "err.unknown", "error": panel_api._tr("err.unknown", lang)})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            return self._json(413, {"ok": False, "error_key": "err.too_large", "error": panel_api._tr("err.too_large", lang)})
        raw = self.rfile.read(length) if length else b""
        args = {}
        if raw:
            try:
                args = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return self._json(400, {"ok": False, "error_key": "err.invalid", "error": panel_api._tr("err.invalid", lang)})
            if not isinstance(args, dict):
                return self._json(400, {"ok": False, "error_key": "err.invalid", "error": panel_api._tr("err.invalid", lang)})
        t0 = time.monotonic()
        try:
            result = panel_api.dispatch(op, args)
            status = 200
        except panel_api.ApiError as e:
            status, result = panel_api.error_payload(e.status, e.key, e.kw, lang)
            if e.kw.get("detail"):
                result["detail"] = str(e.kw["detail"])[:300]
        except installer.InstallError as e:
            status, result = panel_api.error_payload(400, e.key, e.kw, lang)
            if e.kw.get("detail"):
                result["detail"] = str(e.kw["detail"])[:300]
        except Exception as e:
            with contextlib.suppress(Exception):
                with open(PANEL_LOG, "a", encoding="utf-8") as f:
                    f.write(f"op {op}: {type(e).__name__}: {str(e)[:300]}\n")
            status, result = panel_api.error_payload(500, "err.unknown", {}, lang)
            result["detail"] = f"{type(e).__name__}"
        extra = {"Content-Security-Policy": CSP}
        if op == "key.get":
            extra["Cache-Control"] = "no-store"
        self._json(status, result, extra)
        if op == "panel.quit" and result.get("ok"):
            def _bye():
                time.sleep(0.3)
                with contextlib.suppress(Exception):
                    self.server.shutdown()
            threading.Thread(target=_bye, daemon=True).start()
        elif status >= 500:
            pass
        _ = t0


def main() -> int:
    ensure_dirs()
    lock = file_lock("panel")
    if not lock.acquire(blocking=False):
        # ya hay un panel en marcha
        return 0
    server = None
    try:
        panel_api._setup_logging()
        cfg = load_settings()
        port = int(cfg.get("panel_port", 8765))
        try:
            server = PanelServer("127.0.0.1", port)
        except OSError:
            if not port_free(port, "127.0.0.1"):
                new_port = free_port()
                cfg["panel_port"] = new_port
                save_settings(cfg)
                port = new_port
            server = PanelServer("127.0.0.1", port)
        panel_token(create=True)
        save_json(PANEL_STATE, {"pid": os.getpid(), "port": port, "started": time.time(), "version": APP_VERSION})
        with contextlib.suppress(Exception):
            with open(PANEL_LOG, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} | panel iniciado en 127.0.0.1:{port} (pid {os.getpid()})\n")
        # detección de clientes en segundo plano
        threading.Thread(target=lambda: _warm_clients(), daemon=True, name="detect").start()
        try:
            server.serve_forever(poll_interval=0.3)
        except KeyboardInterrupt:
            pass
        return 0
    finally:
        if server is not None:
            with contextlib.suppress(Exception):
                server.server_close()
        st = panel_api.read_json(PANEL_STATE, {}) or {}
        if int(st.get("pid") or 0) == os.getpid():
            with contextlib.suppress(OSError):
                PANEL_STATE.unlink()
        lock.release()


def _warm_clients() -> None:
    with contextlib.suppress(Exception):
        clients.detect_all(force=False)


if __name__ == "__main__":
    raise SystemExit(main())
