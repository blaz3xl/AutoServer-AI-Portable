"""Proceso servidor de AutoServer AI: motor + pasarela + LAN + túnel.

Se lanza en segundo plano desde el panel. Relee config/server.json para aplicar
cambios de LAN, chat, túnel, idioma y clave sin reiniciar el motor. Se detiene
cuando aparece state/stop.json o al recibir SIGTERM/SIGINT.
"""
from __future__ import annotations

import contextlib
import logging
import logging.handlers
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import catalog  # noqa: E402
import gateway  # noqa: E402
import installer  # noqa: E402
import network  # noqa: E402
import runners  # noqa: E402
import tunnel as tunnel_mod  # noqa: E402
from as_core import (CFG, LOGS, STATE, creation_flags_no_window, credential, ensure_dirs,  # noqa: E402
                     internal_key, kill_pid, language, load_settings, log_tail, pid_alive, port_free,
                     save_json, utc)

LOG = logging.getLogger("AutoServerDaemon")
DAEMON_STATE = STATE / "daemon.json"
STOP_FILE = STATE / "stop.json"
SETTINGS_FILE = CFG / "server.json"


def _setup_logging() -> None:
    LOG.setLevel(logging.INFO)
    if any(isinstance(h, logging.handlers.RotatingFileHandler) for h in LOG.handlers):
        return
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        h = logging.handlers.RotatingFileHandler(str(LOGS / "daemon.log"), maxBytes=524_288, backupCount=2,
                                                  encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
        LOG.addHandler(h)
        LOG.propagate = False
    except OSError:
        pass


def _file_sig(path: Path):
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


class Daemon:
    def __init__(self) -> None:
        ensure_dirs()
        self.stop_event = threading.Event()
        self.cfg = load_settings()
        self.lang = language(self.cfg)
        self.settings_sig = _file_sig(SETTINGS_FILE)
        self.status = "starting"
        self.error = None
        self.error_key = None
        self.started_at = time.time()
        self.ready_at = None
        self.model = None
        self.pack = None
        self.launch = None
        self.engine = None
        self.engine_pid = None
        self.front_local = None
        self.front_lan = None
        self.lan_active = False
        self.lan_address = None
        self.lan_error = None
        self.tunnel = tunnel_mod.Tunnel(LOGS / "tunnel.log")
        self.tunnel_wanted = False
        self.app = None
        self.last_write = 0.0
        self.meta = {}

    # ------------------------------------------------------------------ estado
    def write_state(self, force: bool = False) -> None:
        now = time.time()
        if not force and now - self.last_write < 0.9:
            return
        self.last_write = now
        stats = self.app.stats.snapshot() if self.app is not None else {}
        tst = tunnel_mod.read_state()
        token = (self.cfg.get("chat") or {}).get("token") or ""
        tunnel_url = None
        if tst.get("status") == "running" and tst.get("base"):
            tunnel_url = tunnel_mod.chat_url(tst["base"], token)
        model, pack = self.model, self.pack
        state = {
            "pid": os.getpid(), "status": self.status, "error": self.error, "error_key": self.error_key,
            "started_at": self.started_at, "ready_at": self.ready_at, "updated": now, "utc": utc(),
            "engine": runners.engine_of(pack) if pack else None,
            "model_id": model["id"] if model else None,
            "pack_id": pack["id"] if pack else None,
            "model_label": catalog.display_name(model, pack) if model and pack else None,
            "alias": self.cfg.get("alias"),
            "context": self.meta.get("context"), "output": self.meta.get("output"),
            "ports": {"local": int(self.cfg.get("port", 8080)), "lan": int(self.cfg.get("lan_port", 8443)),
                      "engine": int(self.cfg.get("engine_port", 18080)),
                      "panel": int(self.cfg.get("panel_port", 8765))},
            "lan_active": self.lan_active, "address": self.lan_address, "lan_error": self.lan_error,
            "tunnel_status": tst.get("status"), "tunnel_url": tunnel_url, "tunnel_error": tst.get("error"),
            "stats": stats, "engine_pid": self.engine_pid,
        }
        with contextlib.suppress(OSError):
            save_json(DAEMON_STATE, state)

    def stopping(self) -> bool:
        return STOP_FILE.exists() or self.stop_event.is_set()

    # ------------------------------------------------------------------ motores
    def _open_engine_log(self):
        path = LOGS / "engine.log"
        try:
            LOGS.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"\n# {utc()} inicio de motor ({self.cfg.get('model')})\n")
            return open(path, "ab")
        except OSError:
            return subprocess.DEVNULL  # type: ignore[return-value]

    def start_engine(self) -> bool:
        cfg = self.cfg
        try:
            model, pack = runners.active_selection(cfg)
        except Exception as e:
            self._enter_error("err.model_unknown", str(e)[:160])
            return False
        self.model, self.pack = model, pack
        engine = runners.engine_of(pack)
        key_path = STATE / "internal.key"
        internal_key(create=True)
        try:
            launch = runners.build_launch(pack["id"], cfg, int(cfg.get("engine_port", 18080)), key_path)
        except FileNotFoundError:
            self._enter_error("err.no_model")
            return False
        except installer.InstallError as e:
            self._enter_error(e.key, None if not e.kw else "; ".join(f"{k}={v}" for k, v in e.kw.items()))
            return False
        except RuntimeError as e:
            msg = str(e)
            if msg.startswith("engine:"):
                self._enter_error(msg.split(":", 1)[1] or "err.engine_missing")
            elif msg == "Modelo desconocido":
                self._enter_error("err.model_unknown")
            else:
                self._enter_error("err.start_failed", msg[:160])
            return False
        except Exception as e:
            self._enter_error("err.start_failed", f"{type(e).__name__}: {str(e)[:140]}")
            return False
        self.launch = launch
        self.meta = launch.get("meta") or {}
        LOG.info("Lanzando motor %s para %s", engine, catalog.display_name(model, pack))
        logf = self._open_engine_log()
        kw = dict(stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=launch["cwd"],
                  env=launch["env"], close_fds=True)
        if os.name == "nt":
            kw["creationflags"] = creation_flags_no_window() | 0x00000200  # NEW_PROCESS_GROUP
        else:
            kw["start_new_session"] = True
        try:
            self.engine = subprocess.Popen(launch["cmd"], **kw)
        except OSError as e:
            self._enter_error("err.start_failed", str(e)[:160])
            return False
        finally:
            if logf is not subprocess.DEVNULL:
                with contextlib.suppress(Exception):
                    logf.close()
        self.engine_pid = self.engine.pid
        return True

    def stop_engine(self) -> None:
        proc = self.engine
        pid = self.engine_pid
        self.engine = None
        if proc is not None and proc.poll() is None:
            with contextlib.suppress(Exception):
                proc.terminate()
            try:
                proc.wait(timeout=6)
            except Exception:
                pass
        if pid:
            if pid_alive(pid):
                kill_pid(pid, tree=True)
                for _ in range(20):
                    if not pid_alive(pid):
                        break
                    time.sleep(0.1)
            if os.name != "nt":
                # el motor va en su propia sesión: matar también a sus hijos
                with contextlib.suppress(Exception):
                    os.killpg(pid, signal.SIGKILL)
        self.engine_pid = None

    def engine_alive(self) -> bool:
        return self.engine is not None and self.engine.poll() is None

    # ------------------------------------------------------------------ pasarela
    def make_app(self) -> None:
        cfg = self.cfg
        cred = credential(create=True)
        self.app = gateway.GatewayApp(
            upstream_port=int(cfg.get("engine_port", 18080)),
            internal_key=internal_key(create=True) or "",
            credential=cred or "",
            alias=cfg.get("alias") or "qwen-local",
            context=int(self.meta.get("context") or 32768),
            engine=runners.engine_of(self.pack),
            model_label=catalog.display_name(self.model, self.pack),
            lang=self.lang,
            chat=dict(cfg.get("chat") or {}),
        )

    def start_local_front(self) -> bool:
        port = int(self.cfg.get("port", 8080))
        try:
            self.front_local = gateway.Front(self.app, "127.0.0.1", port, lan=False).run()
            return True
        except OSError:
            self._enter_error("err.port", str(port))
            return False

    def _close_lan(self) -> None:
        front = self.front_lan
        self.front_lan = None
        if front is not None:
            LOG.info("Desactivando front LAN")
            with contextlib.suppress(Exception):
                front.shutdown()
            with contextlib.suppress(Exception):
                front.server_close()
        self.lan_active = False
        self.lan_address = None

    def reconcile_lan(self) -> None:
        cfg = self.cfg
        if not cfg.get("lan"):
            self._close_lan()
            self.lan_error = None
            return
        ip = cfg.get("address") or network.lan_ip()
        if not ip or not network.is_private_ipv4(ip):
            self._close_lan()
            self.lan_error = "err.lan_private"
            return
        if self.front_lan is not None and self.lan_address == ip:
            return
        self._close_lan()
        try:
            check = network.check_lan()
            if not check["ok"]:
                self.lan_error = check.get("reason_key") or "err.lan_private"
                return
            ctx = network.ssl_context(ip)
            port = int(cfg.get("lan_port", 8443))
            front = gateway.Front(self.app, "0.0.0.0", port, tls=ctx, lan=True, subnet=f"{ip}/24")
            self.front_lan = front.run()
            self.lan_active = True
            self.lan_address = ip
            self.lan_error = None
            LOG.info("Front LAN activo en https://%s:%s", ip, port)
        except OSError as e:
            self.lan_error = "err.port" if getattr(e, "errno", None) in (48, 98, 10048) else "err.lan_private"
            LOG.warning("No se pudo abrir el front LAN: %s", type(e).__name__)
        except Exception as e:
            self.lan_error = "err.lan_private"
            self.lan_active = False
            LOG.warning("Error preparando TLS/LAN: %s", type(e).__name__)

    def reconcile_tunnel(self) -> None:
        want = bool((self.cfg.get("chat") or {}).get("tunnel")) and self.status in ("starting", "ready")
        if not want:
            if self.tunnel_wanted or self.tunnel.alive() or tunnel_mod.read_state().get("status") in ("starting", "running"):
                self.tunnel.stop()
            self.tunnel_wanted = False
            return
        st = tunnel_mod.read_state()
        # arranque inicial o reinicio pedido por el panel (estado "stopped" tras un error)
        restart = self.tunnel_wanted and not self.tunnel.alive() and st.get("status") == "stopped"
        if not self.tunnel_wanted or restart:
            self.tunnel_wanted = True
            exe = installer.cloudflared_path()
            if not exe:
                tunnel_mod.write_state(status="error", base=None, url=None, pid=None, error=None, error_key="missing")
            else:
                try:
                    self.tunnel.start(str(exe), int(self.cfg.get("port", 8080)))
                    LOG.info("Túnel de Cloudflare iniciado")
                except OSError as e:
                    tunnel_mod.write_state(status="error", base=None, url=None, pid=None,
                                           error=str(e)[:200], error_key="start")
        if self.tunnel_wanted and self.tunnel.alive():
            self.tunnel.poll((self.cfg.get("chat") or {}).get("token") or "")

    def reconcile_settings(self) -> None:
        sig = _file_sig(SETTINGS_FILE)
        if sig == self.settings_sig:
            return
        self.settings_sig = sig
        try:
            cfg = load_settings()
        except Exception:
            return
        old = self.cfg
        self.cfg = cfg
        self.lang = language(cfg)
        if self.app is not None:
            self.app.chat = dict(cfg.get("chat") or {})
            self.app.lang = self.lang
            newcred = credential(create=False)
            if newcred:
                self.app.credential = newcred
        if old.get("lan") != cfg.get("lan") or old.get("address") != cfg.get("address"):
            self.reconcile_lan()
        if not (cfg.get("chat") or {}).get("tunnel"):
            self.tunnel.stop()
            self.tunnel_wanted = False
        self.write_state(force=True)

    # ------------------------------------------------------------------ errores y parada
    def _enter_error(self, key: str, detail: str | None = None) -> None:
        self.status = "error"
        self.error_key = key
        self.error = detail
        if self.app is not None:
            with contextlib.suppress(Exception):
                self.app.stats.stopping = True
                self.app.stats.ready = False
        with contextlib.suppress(Exception):
            self.tunnel.stop()
        self.tunnel_wanted = False
        self._close_lan()
        front = self.front_local
        self.front_local = None
        if front is not None:
            with contextlib.suppress(Exception):
                front.shutdown()
            with contextlib.suppress(Exception):
                front.server_close()
        self.stop_engine()
        self.write_state(force=True)
        LOG.warning("Estado de error: %s %s", key, detail or "")

    def _wait_error(self) -> None:
        """Permanece en estado de error hasta que el panel pida detener."""
        while not self.stopping():
            self.write_state()
            self.stop_event.wait(0.25)

    def shutdown(self) -> None:
        if self.status not in ("stopped",):
            self.status = "stopping"
            if self.app is not None:
                with contextlib.suppress(Exception):
                    self.app.stats.stopping = True
                    self.app.stats.ready = False
            self.write_state(force=True)
        with contextlib.suppress(Exception):
            self.tunnel.stop()
        for attr in ("front_lan", "front_local"):
            front = getattr(self, attr)
            if front is not None:
                with contextlib.suppress(Exception):
                    front.shutdown()
                with contextlib.suppress(Exception):
                    front.server_close()
                setattr(self, attr, None)
        self.stop_engine()
        self.lan_active = False
        self.status = "stopped"
        with contextlib.suppress(Exception):
            self.write_state(force=True)
        with contextlib.suppress(OSError):
            STOP_FILE.unlink()
        LOG.info("Servidor detenido")

    # ------------------------------------------------------------------ bucle
    def run(self) -> int:
        _setup_logging()
        gateway.configure_logging()
        with contextlib.suppress(OSError):
            STOP_FILE.unlink()
        self.tunnel.kill_orphan()
        self.write_state(force=True)
        LOG.info("Daemon iniciado (pid %s, modelo %s)", os.getpid(), self.cfg.get("model"))
        if not self.start_engine():
            self._wait_error()
            self.shutdown()
            return 2
        self.make_app()
        if not port_free(int(self.cfg.get("port", 8080)), "127.0.0.1"):
            self._enter_error("err.port", str(int(self.cfg.get("port", 8080))))
            self._wait_error()
            self.shutdown()
            return 2
        if not self.start_local_front():
            self._wait_error()
            self.shutdown()
            return 2
        self.reconcile_lan()
        self.reconcile_tunnel()
        self.write_state(force=True)

        key = internal_key(create=True) or ""
        deadline = time.monotonic() + 900.0
        next_probe = 0.0
        last_warn = 0.0
        while not self.stopping():
            now = time.monotonic()
            self.reconcile_settings()
            if not self.engine_alive():
                tail = [x for x in log_tail("engine.log", 40) if x.strip()]
                self.engine = None
                self._enter_error("err.engine_crash", tail[-1][:240] if tail else None)
                self._wait_error()
                break
            if self.status == "starting":
                if now >= next_probe:
                    next_probe = now + 0.5
                    probe = runners.probe_engine(runners.engine_of(self.pack),
                                                 int(self.cfg.get("engine_port", 18080)), key, timeout=1.5)
                    if probe["health"] and probe["ready"]:
                        if probe["auth_ok"]:
                            self.app.stats.ready = True
                            self.app.stats.stopping = False
                            self.status = "ready"
                            self.ready_at = time.time()
                            self.error = None
                            self.error_key = None
                            LOG.info("Motor listo; pasarela operativa")
                            self.write_state(force=True)
                        elif time.monotonic() - last_warn > 10:
                            last_warn = time.monotonic()
                            LOG.warning("El motor no exige clave en /v1/models; se sigue esperando")
                if now > deadline:
                    self._enter_error("err.start_timeout")
                    self._wait_error()
                    break
            elif self.status == "ready":
                self.reconcile_tunnel()
            self.write_state()
            self.stop_event.wait(0.3)
        self.shutdown()
        return 0


def main() -> int:
    d = Daemon()

    def _sig(signum, frame):
        d.stop_event.set()

    for s in ("SIGINT", "SIGTERM"):
        if hasattr(signal, s):
            with contextlib.suppress(Exception):
                signal.signal(getattr(signal, s), _sig)
    try:
        return d.run()
    except KeyboardInterrupt:
        d.shutdown()
        return 0
    except Exception as e:
        LOG.exception("Fallo del daemon")
        with contextlib.suppress(Exception):
            d.shutdown()
        with contextlib.suppress(Exception):
            save_json(DAEMON_STATE, {"pid": 0, "status": "error", "error_key": "err.start_failed",
                                     "error": f"{type(e).__name__}: {str(e)[:160]}", "updated": time.time()})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
