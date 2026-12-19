"""Pasarela de inferencia: API compatible OpenAI/Anthropic/Responses + chatbot público.

- Front local: HTTP en 127.0.0.1 (solo este equipo).
- Front LAN: HTTPS en la IP privada, solo para el segmento local /24.
- Toda la API /v1 exige Bearer (o x-api-key) y nunca se publica por el túnel.
- El chatbot público vive en /chat/<token> y no da acceso a la API.
"""
from __future__ import annotations

import contextlib
import hmac
import http.client
import http.server
import ipaddress
import json
import logging
import logging.handlers
import os
import re
import ssl
import threading
import time
import urllib.parse
from pathlib import Path

from i18n import t as tr
from as_core import LOGS, WEB, api_call

LOG = logging.getLogger("AutoServer")


def configure_logging() -> None:
    LOG.setLevel(logging.INFO)
    if any(isinstance(h, logging.handlers.RotatingFileHandler) for h in LOG.handlers):
        return
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        out = logging.handlers.RotatingFileHandler(str(LOGS / "gateway.log"), maxBytes=1_048_576,
                                                   backupCount=3, encoding="utf-8")
        out.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
        LOG.addHandler(out)
    except OSError:
        pass


CHAT_FILES = {
    "chat.js": "application/javascript; charset=utf-8",
    "chat.css": "text/css; charset=utf-8",
    "favicon.svg": "image/svg+xml",
}
CSP_CHAT = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; "
            "img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")

# Parámetros que se reenvían al motor en cada protocolo (lista blanca).
CHAT_KEYS = {"model", "messages", "tools", "tool_choice", "parallel_tool_calls", "reasoning_effort",
             "temperature", "max_tokens", "max_completion_tokens", "top_p", "top_k", "seed", "stream", "stop",
             "response_format", "frequency_penalty", "presence_penalty", "stream_options", "n"}
COMPLETION_KEYS = {"model", "prompt", "suffix", "max_tokens", "temperature", "top_p", "top_k", "n", "stream",
                   "stream_options", "stop", "seed", "presence_penalty", "frequency_penalty", "echo"}
MESSAGES_KEYS = {"model", "messages", "system", "max_tokens", "stop_sequences", "stream", "temperature", "top_p",
                 "top_k", "tools", "tool_choice", "thinking", "metadata"}
RESPONSES_KEYS = {"model", "input", "instructions", "tools", "tool_choice", "parallel_tool_calls",
                  "max_output_tokens", "temperature", "top_p", "stream", "previous_response_id", "reasoning",
                  "text", "truncation", "include", "user", "metadata"}
EMBED_KEYS = {"model", "input", "encoding_format", "dimensions", "user"}


class Stats:
    def __init__(self):
        self.lock = threading.RLock()
        self.reset()

    def reset(self):
        with self.lock:
            self.active = 0
            self.total = 0
            self.errors = 0
            self.rejects = 0
            self.chat_total = 0
            self.unauthorized = 0
            self.last = {}
            self.started = time.time()
            self.ready = False
            self.stopping = False

    def snapshot(self) -> dict:
        with self.lock:
            return {"active": self.active, "total": self.total, "errors": self.errors, "rejects": self.rejects,
                    "chat_total": self.chat_total, "unauthorized": self.unauthorized, "last": dict(self.last),
                    "gateway_uptime": int(time.time() - self.started)}


class GatewayApp:
    """Estado compartido por los fronts (local HTTP y LAN HTTPS)."""

    def __init__(self, *, upstream_port: int, internal_key: str, credential: str, alias: str,
                 context: int, engine: str, model_label: str, lang: str, chat: dict):
        self.upstream_port = int(upstream_port)
        self.internal_key = internal_key
        self.credential = credential
        self.alias = alias
        self.context = int(context)
        self.engine = engine
        self.model_label = model_label
        self.lang = lang
        self.chat = dict(chat or {})
        self.stats = Stats()
        self.gate = threading.BoundedSemaphore(32)
        self.chat_gate = threading.BoundedSemaphore(1)

    # --- autenticación ---
    def api_authorized(self, headers) -> bool:
        if not self.credential:
            return False
        given = []
        for name in ("Authorization", "X-Api-Key"):
            for v in headers.get_all(name, []) or []:
                given.append((name, v))
        # Un cliente puede mandar Authorization y x-api-key con la misma clave;
        # se acepta si al menos una coincide y ninguna es un intento distinto.
        ok = False
        for name, value in given:
            if name == "Authorization":
                cand = value[7:].strip() if value[:7].lower() == "bearer " else None
            else:
                cand = value.strip()
            if cand is None:
                continue
            if hmac.compare_digest(cand.encode("utf-8", "replace"), self.credential.encode("utf-8")):
                ok = True
            else:
                return False
        return ok

    def chat_token_ok(self, token: str) -> bool:
        tok = str(self.chat.get("token") or "")
        if not tok or not token:
            return False
        return hmac.compare_digest(token.encode("utf-8", "replace"), tok.encode("utf-8"))


class Front(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, app: GatewayApp, host: str, port: int, tls: ssl.SSLContext | None = None,
                 lan: bool = False, subnet: str | None = None):
        self.app = app
        self.tls = tls
        self.lan = lan
        self.subnet = ipaddress.IPv4Network(subnet, strict=False) if subnet else None
        super().__init__((host, int(port)), Handler, bind_and_activate=False)
        try:
            if hasattr(os, "name") and os.name == "nt" and hasattr(__import__("socket"), "SO_EXCLUSIVEADDRUSE"):
                import socket as _s
                self.socket.setsockopt(_s.SOL_SOCKET, _s.SO_EXCLUSIVEADDRUSE, 1)
            elif os.name != "nt":
                # permite rebind tras un crash mientras queden conexiones en TIME_WAIT
                import socket as _s
                self.socket.setsockopt(_s.SOL_SOCKET, _s.SO_REUSEADDR, 1)
            self.server_bind()
            self.server_activate()
        except BaseException:
            self.server_close()
            raise

    def verify_request(self, request, client_address):
        try:
            ip = ipaddress.IPv4Address(client_address[0])
        except ValueError:
            return False
        if not self.lan:
            return client_address[0] == "127.0.0.1"
        if self.tls is None:
            return False
        if self.subnet is not None:
            return ip in self.subnet and not ip.is_loopback
        return ip.is_private and not ip.is_loopback

    def process_request(self, request, client_address):
        if not self.app.gate.acquire(False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(20)
            if self.tls is not None:
                request = self.tls.wrap_socket(request, server_side=True)
            request.settimeout(900)
            super().process_request_thread(request, client_address)
        except (OSError, ssl.SSLError):
            with contextlib.suppress(OSError):
                request.close()
        finally:
            self.app.gate.release()

    def handle_error(self, request, client_address):
        LOG.debug("Conexión interrumpida")

    def run(self):
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.3}, daemon=True,
                         name=("lan" if self.lan else "local")).start()
        return self


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "AutoServerAI"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------------ utils
    def log_message(self, fmt, *args):
        pass

    @property
    def app(self) -> GatewayApp:
        return self.server.app

    def _lang(self) -> str:
        return self.app.lang or "es"

    def _tunnel(self) -> bool:
        return any(h in self.headers for h in ("cf-connecting-ip", "cf-ray", "cdn-loop"))

    def _send(self, status: int, body: bytes, mime: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Connection", "close")
        if status == 401:
            self.send_header("WWW-Authenticate", "Bearer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        self.close_connection = True

    def _json(self, status: int, obj, extra: dict | None = None) -> None:
        raw = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send(status, raw, "application/json; charset=utf-8", extra)

    def _error(self, status: int, key: str, as_openai: bool = True, **kw) -> None:
        msg = tr(key, self._lang(), **kw)
        if as_openai:
            self._json(status, {"error": {"message": msg, "type": "autoserver_error", "code": key}})
        else:
            self._json(status, {"type": "error", "error": {"type": "autoserver_error", "message": msg}})

    def _read_body(self, limit: int):
        lens = self.headers.get_all("Content-Length", []) or []
        if len(lens) != 1 or not lens[0].strip().isdigit():
            return None, ("err.invalid", 411)
        n = int(lens[0])
        if n <= 0:
            return None, ("err.invalid", 400)
        if n > limit:
            return None, ("err.too_large", 413)
        try:
            data = self.rfile.read(n)
        except OSError:
            return None, ("err.invalid", 400)
        if len(data) != n:
            return None, ("err.invalid", 400)
        return data, None

    def _read_json(self, limit: int):
        ctype = (self.headers.get_content_type() or "").lower()
        if ctype != "application/json":
            return None, ("err.invalid", 415)
        raw, err = self._read_body(limit)
        if err:
            return None, err
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, RecursionError):
            return None, ("err.invalid", 400)
        if not isinstance(obj, dict):
            return None, ("err.invalid", 400)
        return obj, None

    # ------------------------------------------------------------------ dispatch
    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_HEAD(self):
        self._dispatch("GET")

    def _dispatch(self, method: str):
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            if method == "GET":
                self._get(path)
            else:
                if path.startswith("/chat/") and path.endswith("/api"):
                    self._chat_api(path)
                elif path.startswith("/v1/"):
                    self._api(path)
                else:
                    self._json(404, {"error": {"message": "Ruta no encontrada", "type": "not_found"}})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            self.close_connection = True
        except Exception as e:  # nunca filtrar trazas ni secretos al cliente
            LOG.warning("Error interno en %s: %s", type(e).__name__, str(e)[:200])
            with contextlib.suppress(Exception):
                self._json(500, {"error": {"message": "Error interno", "type": "server_error"}})

    # ------------------------------------------------------------------ GET
    def _get(self, path: str):
        if path == "/health":
            return self._json(200, {"status": "ok", "service": "AutoServer AI", "engine": self.app.engine,
                                    "model": self.app.alias, "ready": bool(self.app.stats.ready)})
        if path == "/v1/models":
            if self._tunnel():
                return self._json(404, {"error": {"message": "No disponible", "type": "not_found"}})
            if not self.app.api_authorized(self.headers):
                with self.app.stats.lock:
                    self.app.stats.unauthorized += 1
                return self._error(401, "err.auth")
            if not self.app.stats.ready:
                return self._error(503, "err.not_ready")
            return self._json(200, {"object": "list", "data": [{
                "id": self.app.alias, "object": "model", "owned_by": "local", "created": 0,
                "context_length": self.app.context, "name": self.app.model_label}]})
        if path.startswith("/chat/static/"):
            name = path[len("/chat/static/"):]
            if name not in CHAT_FILES:
                return self._json(404, {"error": {"message": "No encontrado", "type": "not_found"}})
            fp = WEB / "chat" / name
            try:
                data = fp.read_bytes()
            except OSError:
                return self._json(404, {"error": {"message": "No encontrado", "type": "not_found"}})
            return self._send(200, data, CHAT_FILES[name], {"Content-Security-Policy": CSP_CHAT})
        if path.startswith("/chat/") or path.startswith("/c/"):
            token = path.split("/", 2)[2].strip("/")
            if not self.app.chat_token_ok(token):
                return self._send(404, b"Not found", "text/plain; charset=utf-8")
            try:
                html = (WEB / "chat" / "index.html").read_bytes()
            except OSError:
                return self._send(500, b"chat no disponible", "text/plain; charset=utf-8")
            return self._send(200, html, "text/html; charset=utf-8", {
                "Content-Security-Policy": CSP_CHAT, "X-Robots-Tag": "noindex, nofollow"})
        return self._json(404, {"error": {"message": "Ruta no encontrada", "type": "not_found"}})

    # ------------------------------------------------------------------ /v1 API
    def _api(self, path: str):
        app = self.app
        if self._tunnel():
            return self._json(404, {"error": {"message": "No disponible", "type": "not_found"}})
        if not app.api_authorized(self.headers):
            with app.stats.lock:
                app.stats.unauthorized += 1
                app.stats.rejects += 1
            return self._error(401, "err.auth", as_openai=not path.startswith("/v1/messages"))
        if self.headers.get("Origin"):
            return self._error(400, "err.origin")
        if self.headers.get("Transfer-Encoding") or (self.headers.get("Content-Encoding", "identity") or "identity").lower() != "identity":
            return self._error(400, "err.invalid")
        if not app.stats.ready or app.stats.stopping:
            return self._error(503, "err.not_ready")
        routes = {
            "/v1/chat/completions": ("chat", CHAT_KEYS, 16 * 1024 * 1024),
            "/v1/completions": ("completions", COMPLETION_KEYS, 8 * 1024 * 1024),
            "/v1/responses": ("responses", RESPONSES_KEYS, 32 * 1024 * 1024),
            "/v1/messages": ("messages", MESSAGES_KEYS, 32 * 1024 * 1024),
            "/v1/messages/count_tokens": ("messages", MESSAGES_KEYS, 32 * 1024 * 1024),
            "/v1/embeddings": ("embeddings", EMBED_KEYS, 8 * 1024 * 1024),
        }
        spec = routes.get(path)
        if not spec:
            return self._error(404, "err.route")
        kind, allowed, limit = spec
        payload, err = self._read_json(limit)
        if err:
            return self._error(err[1], err[0])
        out = {}
        for k in allowed:
            if k in payload:
                out[k] = payload[k]
        out["model"] = app.alias
        try:
            if kind == "chat":
                if not isinstance(out.get("messages"), list) or not out["messages"]:
                    raise ValueError("messages")
                if out.get("n", 1) != 1 or not isinstance(out.get("n", 1), int):
                    raise ValueError("n")
                if "stream" in out and not isinstance(out["stream"], bool):
                    raise ValueError("stream")
                maxn = out.pop("max_completion_tokens", out.get("max_tokens"))
                if maxn is not None:
                    if not isinstance(maxn, int) or isinstance(maxn, bool) or maxn < 1:
                        raise ValueError("max_tokens")
                    out["max_tokens"] = min(int(maxn), 131072)
                if "stream" not in out:
                    out["stream"] = False
            elif kind == "completions":
                if "prompt" not in out:
                    raise ValueError("prompt")
                out["stream"] = bool(out.get("stream", False))
                mt = out.get("max_tokens")
                if mt is not None and (not isinstance(mt, int) or isinstance(mt, bool) or mt < 1):
                    raise ValueError("max_tokens")
            elif kind == "messages":
                if path == "/v1/messages":
                    if not isinstance(out.get("messages"), list) or not out["messages"]:
                        raise ValueError("messages")
                    mt = out.get("max_tokens")
                    if mt is not None:
                        if not isinstance(mt, int) or isinstance(mt, bool) or mt < 1:
                            raise ValueError("max_tokens")
                        out["max_tokens"] = min(int(mt), 131072)
                else:
                    if not isinstance(out.get("messages"), list):
                        raise ValueError("messages")
                if "stream" in out and not isinstance(out["stream"], bool):
                    raise ValueError("stream")
            elif kind == "responses":
                if "input" not in out:
                    raise ValueError("input")
                if "max_output_tokens" in out:
                    mot = out["max_output_tokens"]
                    if not isinstance(mot, int) or isinstance(mot, bool) or mot < 1:
                        raise ValueError("max_output_tokens")
                if "stream" in out and not isinstance(out["stream"], bool):
                    raise ValueError("stream")
            elif kind == "embeddings":
                if "input" not in out:
                    raise ValueError("input")
        except (ValueError, TypeError, RecursionError):
            return self._error(400, "err.invalid", as_openai=not path.startswith("/v1/messages"))

        # Campos de sesión para la caché del motor (si el cliente los manda)
        sid = self.headers.get("x-opencode-session-id") or self.headers.get("x-session-id") or self.headers.get("session_id")
        if sid and re.fullmatch(r"[\w.:-]{1,128}", sid):
            out["session_id"] = sid
        if kind == "chat" and out.get("stream"):
            out["stream_options"] = {"include_usage": True}
        self._proxy(path, out, stream=bool(out.get("stream")), engine_kind=kind)

    def _proxy(self, path: str, payload: dict, stream: bool, engine_kind: str):
        app = self.app
        with app.stats.lock:
            if app.stats.stopping:
                return self._error(503, "err.stopping")
            app.stats.active += 1
        start = time.monotonic()
        ok = False
        sent = False
        ttft = None
        usage = {}
        timings = {}
        conn = None
        try:
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
            conn = http.client.HTTPConnection("127.0.0.1", app.upstream_port, timeout=880)
            hdrs = {"Authorization": "Bearer " + app.internal_key, "Content-Type": "application/json",
                    "Connection": "close"}
            if self.headers.get("anthropic-version"):
                hdrs["anthropic-version"] = self.headers.get("anthropic-version")
            if self.headers.get("anthropic-beta"):
                hdrs["anthropic-beta"] = self.headers.get("anthropic-beta")
            conn.request("POST", path, raw, hdrs)
            res = conn.getresponse()
            is_sse = (res.getheader("Content-Type") or "").lower().startswith("text/event-stream")
            if res.status != 200:
                body = res.read(262144)
                detail = None
                with contextlib.suppress(Exception):
                    detail = json.loads(body.decode("utf-8", "replace"))
                sent = True
                status = res.status if 400 <= res.status < 600 else 502
                if isinstance(detail, dict) and detail.get("error"):
                    return self._json(status, detail)
                return self._error(status, "err.engine", as_openai=not path.startswith("/v1/messages"))
            if stream or is_sse:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                sent = True
                while True:
                    line = res.readline(4 * 1024 * 1024)
                    if not line:
                        break
                    if line.startswith(b"data:"):
                        part = line[5:].strip()
                        if part == b"[DONE]":
                            ok = True
                        elif part:
                            try:
                                item = json.loads(part)
                            except ValueError:
                                item = None
                            if isinstance(item, dict):
                                if item.get("usage"):
                                    usage = item["usage"]
                                if item.get("timings"):
                                    timings = item["timings"]
                                # El SSE de Anthropic termina en message_stop, nunca manda [DONE]
                                if item.get("type") == "message_stop":
                                    ok = True
                                for c in item.get("choices", []) or []:
                                    d = c.get("delta") or {}
                                    if ttft is None and (d.get("content") or d.get("reasoning_content") or d.get("tool_calls")):
                                        ttft = round(time.monotonic() - start, 4)
                                if item.get("type") == "content_block_delta" and ttft is None:
                                    ttft = round(time.monotonic() - start, 4)
                    self.wfile.write(line)
                    self.wfile.flush()
                    if ok and line.startswith(b"data:"):
                        self.wfile.write(b"\n")
                        break
                if not ok and engine_kind not in ("messages",):
                    ok = True
            else:
                body = res.read(256 * 1024 * 1024)
                sent = True
                try:
                    obj = json.loads(body)
                except ValueError:
                    return self._json(502, {"error": {"message": "Respuesta del motor ilegible", "type": "server_error"}})
                if isinstance(obj, dict):
                    usage = obj.get("usage") or {}
                    timings = obj.get("timings") or {}
                self._send(200, body, res.getheader("Content-Type") or "application/json; charset=utf-8")
                ok = True
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            LOG.info("Cliente desconectado durante la inferencia")
        except (OSError, ValueError, http.client.HTTPException) as e:
            if not sent:
                with contextlib.suppress(Exception):
                    self._error(502, "err.interrupted")
            LOG.warning("Fallo de inferencia: %s", type(e).__name__)
        finally:
            if conn is not None:
                with contextlib.suppress(Exception):
                    conn.close()
            if app is not None:
                with app.stats.lock:
                    app.stats.active = max(0, app.stats.active - 1)
                    if ok:
                        app.stats.total += 1
                    else:
                        app.stats.errors += 1
                    app.stats.last = {
                        "seconds": round(time.monotonic() - start, 3), "ttft": ttft,
                        "prompt": usage.get("prompt_tokens") or usage.get("input_tokens"),
                        "output": usage.get("completion_tokens") or usage.get("output_tokens"),
                        "at": time.time(),
                    }
                    for k in ("prompt_n", "predicted_n", "prompt_per_second", "predicted_per_second"):
                        if isinstance(timings.get(k), (int, float)):
                            app.stats.last[k] = timings[k]

    # ------------------------------------------------------------------ chatbot público
    def _chat_api(self, path: str):
        app = self.app
        # /chat/<token>/api
        token = path[len("/chat/"):-len("/api")].strip("/")
        if not app.chat_token_ok(token):
            return self._json(404, {"error": {"message": "No encontrado", "type": "not_found"}})
        if not app.chat.get("enabled", True):
            return self._json(403, {"error": {"message": tr("err.chat_disabled", self._lang()), "type": "autoserver_error"}})
        if not app.stats.ready or app.stats.stopping:
            return self._json(503, {"error": {"message": tr("err.not_ready", self._lang()), "type": "autoserver_error"}})
        body, err = self._read_json(2 * 1024 * 1024)
        if err:
            return self._json(err[1], {"error": {"message": tr(err[0], self._lang()), "type": "autoserver_error"}})
        msgs = body.get("messages")
        if not isinstance(msgs, list) or not msgs or len(msgs) > 40:
            return self._json(400, {"error": {"message": tr("err.invalid", self._lang()), "type": "autoserver_error"}})
        clean = []
        total_chars = 0
        for m in msgs:
            if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
                return self._json(400, {"error": {"message": tr("err.invalid", self._lang()), "type": "autoserver_error"}})
            c = m.get("content")
            if isinstance(c, list):
                parts = []
                for part in c:
                    if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                        parts.append(part["text"])
                c = "\n".join(parts)
            if not isinstance(c, str):
                return self._json(400, {"error": {"message": tr("err.invalid", self._lang()), "type": "autoserver_error"}})
            c = c.strip()
            if not c or len(c) > 12000:
                return self._json(400, {"error": {"message": tr("err.chat_limit", self._lang()), "type": "autoserver_error"}})
            total_chars += len(c)
            clean.append({"role": m["role"], "content": c})
        if clean[-1]["role"] != "user" or total_chars > 60000:
            return self._json(400, {"error": {"message": tr("err.chat_limit", self._lang()), "type": "autoserver_error"}})
        if not app.chat_gate.acquire(False):
            with app.stats.lock:
                app.stats.rejects += 1
            return self._json(429, {"error": {"message": tr("err.share_busy", self._lang()), "type": "autoserver_error"}})
        try:
            sys_prompt = str(app.chat.get("system_prompt") or "").strip()
            messages = ([{"role": "system", "content": sys_prompt}] if sys_prompt else []) + clean
            try:
                max_tokens = int(app.chat.get("max_tokens") or 1024)
            except (TypeError, ValueError):
                max_tokens = 1024
            max_tokens = max(64, min(max_tokens, 4096))
            payload = {"model": app.alias, "messages": messages, "max_tokens": max_tokens, "temperature": 0.7,
                       "top_p": 0.95, "stream": True, "stream_options": {"include_usage": True}}
            self._chat_proxy(body.get("stream", True) is not False, payload)
        finally:
            app.chat_gate.release()

    def _chat_proxy(self, client_stream: bool, payload: dict):
        app = self.app
        start = time.monotonic()
        usage = {}
        conn = None
        with app.stats.lock:
            app.stats.active += 1
        ok = False
        try:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            conn = http.client.HTTPConnection("127.0.0.1", app.upstream_port, timeout=880)
            conn.request("POST", "/v1/chat/completions", raw,
                         {"Authorization": "Bearer " + app.internal_key, "Content-Type": "application/json",
                          "Connection": "close"})
            res = conn.getresponse()
            if res.status != 200:
                res.read(65536)
                return self._json(res.status if 400 <= res.status < 600 else 502,
                                  {"error": {"message": tr("err.engine", self._lang()), "type": "autoserver_error"}})
            if client_stream:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                self.wfile.flush()
                while True:
                    line = res.readline(2 * 1024 * 1024)
                    if not line:
                        break
                    if not line.startswith(b"data:"):
                        continue
                    part = line[5:].strip()
                    if part == b"[DONE]":
                        break
                    try:
                        item = json.loads(part)
                    except ValueError:
                        continue
                    if not isinstance(item, dict):
                        continue
                    if item.get("usage"):
                        usage = item["usage"]
                    for c in item.get("choices", []) or []:
                        delta = (c.get("delta") or {}).get("content")
                        if isinstance(delta, str) and delta:
                            out = json.dumps({"delta": delta}, ensure_ascii=False).encode("utf-8")
                            self.wfile.write(b"data: " + out + b"\n\n")
                            self.wfile.flush()
                    if item.get("error"):
                        err = json.dumps({"error": tr("err.engine", self._lang())}, ensure_ascii=False).encode("utf-8")
                        self.wfile.write(b"data: " + err + b"\n\n")
                        self.wfile.flush()
                done = json.dumps({"done": True, "usage": {"prompt_tokens": usage.get("prompt_tokens"),
                                                           "completion_tokens": usage.get("completion_tokens")}},
                                  ensure_ascii=False).encode("utf-8")
                self.wfile.write(b"data: " + done + b"\n\ndata: [DONE]\n\n")
                self.wfile.flush()
                ok = True
            else:
                raw_body = res.read(64 * 1024 * 1024)
                try:
                    obj = json.loads(raw_body)
                    text = ((obj.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
                    usage = obj.get("usage") or {}
                except (ValueError, IndexError, AttributeError):
                    text = ""
                self._json(200, {"content": text, "usage": {"prompt_tokens": usage.get("prompt_tokens"),
                                                             "completion_tokens": usage.get("completion_tokens")}})
                ok = True
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            LOG.info("Visitante del chat desconectado")
        except (OSError, ValueError, http.client.HTTPException) as e:
            LOG.warning("Fallo del chat público: %s", type(e).__name__)
            with contextlib.suppress(Exception):
                if not self.wfile.closed:
                    self.close_connection = True
        finally:
            if conn is not None:
                with contextlib.suppress(Exception):
                    conn.close()
            with app.stats.lock:
                app.stats.active = max(0, app.stats.active - 1)
                app.stats.chat_total += 1
                if ok:
                    app.stats.total += 1
                else:
                    app.stats.errors += 1
                app.stats.last = {"seconds": round(time.monotonic() - start, 3),
                                  "prompt": usage.get("prompt_tokens"), "output": usage.get("completion_tokens"),
                                  "at": time.time(), "chat": True}
