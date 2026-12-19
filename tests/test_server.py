"""Pruebas del servidor aislado: pasarela gateway, servidor del panel y daemon
con un motor simulado (sin GPU, sin red real, sin tocar C:\\AutoServer)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _harness as H  # noqa: E402

R = H.Runner("servidor")
root = H.make_root()
app = H.import_app(root)

as_core = app["as_core"]
gateway = app["gateway"]
panel_server = app["panel_server"]
daemon = app["daemon"]
runners = app["runners"]

as_core.ensure_dirs()

FAKE_ENGINE = r'''
import sys
port = int(sys.argv[1])
tests_dir = sys.argv[2]
keyfile = sys.argv[3]
sys.path.insert(0, tests_dir)
import _harness as H
H.UpstreamEngine.internal_key = open(keyfile).read().strip()
srv = H.EngineServer(port)
srv.thread.start()
srv.srv.serve_forever()
'''


def wait_state(path: Path, want: str, timeout: float = 40.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = as_core.read_json(path, None)
        if isinstance(st, dict) and st.get("status") == want:
            return st
        time.sleep(0.2)
    return as_core.read_json(path, {}) or {}


try:
    # ==================================================================
    # A) Pasarela gateway con motor simulado
    # ==================================================================
    print("== A) gateway ==")
    eng_port = H.free_port()
    gw_port = H.free_port()
    CRED = "cred-test-1234567890"
    TOK = "tok-de-test"
    with H.EngineServer(eng_port):
        gapp = gateway.GatewayApp(upstream_port=eng_port, internal_key=H.UpstreamEngine.internal_key,
                                  credential=CRED, alias="qwen-local", context=32768,
                                  engine="llamacpp", model_label="Qwen de prueba", lang="es",
                                  chat={"token": TOK, "enabled": True, "max_tokens": 256})
        gapp.stats.ready = True
        front = gateway.Front(gapp, "127.0.0.1", gw_port, lan=False).run()
        time.sleep(0.2)

        st, hs, body = H.req(gw_port, "GET", "/health")
        R.check("/health 200", st == 200 and json.loads(body)["status"] == "ok", body)

        st, hs, body = H.req(gw_port, "GET", "/v1/models")
        R.check("/v1/models sin auth 401", st == 401 and hs.get("www-authenticate") == "Bearer", st)
        st, hs, body = H.req(gw_port, "GET", "/v1/models", headers={"Authorization": "Bearer mal"})
        R.check("/v1/models auth mala 401", st == 401, st)
        st, hs, body = H.req(gw_port, "GET", "/v1/models", headers={"Authorization": "Bearer " + CRED})
        j = json.loads(body)
        R.check("/v1/models con auth 200", st == 200 and j["data"][0]["id"] == "qwen-local", body)
        st, hs, body = H.req(gw_port, "GET", "/v1/models", headers={"x-api-key": CRED})
        R.check("/v1/models con x-api-key", st == 200, st)
        st, hs, body = H.req(gw_port, "GET", "/v1/models", headers={"Authorization": "Bearer " + CRED,
                                                                    "x-api-key": "otra"})
        R.check("/v1/models dos claves distintas 401", st == 401, st)

        # cabeceras de túnel solo permiten /chat/*
        st, hs, body = H.req(gw_port, "GET", "/v1/models", headers={"Authorization": "Bearer " + CRED,
                                                                    "cf-ray": "abc"})
        R.check("/v1/models vía túnel 404", st == 404, st)

        msgs = [{"role": "user", "content": "hola"}]
        st, hs, body = H.req(gw_port, "POST", "/v1/chat/completions", body={"messages": msgs})
        R.check("chat sin auth 401", st == 401, st)
        st, hs, body = H.req(gw_port, "POST", "/v1/chat/completions",
                             headers={"Authorization": "Bearer " + CRED, "Origin": "http://evil.com"},
                             body={"messages": msgs})
        R.check("chat con Origin 400", st == 400 and json.loads(body)["error"]["code"] == "err.origin", body)

        # content-type incorrecto
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", gw_port, timeout=10)
        c.request("POST", "/v1/chat/completions", body=b'{"messages":[]}',
                  headers={"Authorization": "Bearer " + CRED, "Content-Type": "text/plain"})
        r = c.getresponse(); r.read(); R.check("content-type wrong 415", r.status == 415, r.status); c.close()
        st, hs, body = H.req(gw_port, "POST", "/v1/chat/completions",
                             headers={"Authorization": "Bearer " + CRED, "Content-Type": "application/json"},
                             body="{no json")
        R.check("json inválido 400", st == 400, st)

        st, hs, body = H.req(gw_port, "POST", "/v1/chat/completions",
                             headers={"Authorization": "Bearer " + CRED},
                             body={"messages": msgs, "n": 2})
        R.check("n=2 rechazado 400", st == 400, body)
        st, hs, body = H.req(gw_port, "POST", "/v1/chat/completions",
                             headers={"Authorization": "Bearer " + CRED},
                             body={"messages": msgs, "n": 1})
        R.check("n=1 aceptado", st == 200, body)
        st, hs, body = H.req(gw_port, "POST", "/v1/chat/completions",
                             headers={"Authorization": "Bearer " + CRED},
                             body={"messages": msgs, "param_desconocido": 1})
        R.check("param fuera de whitelist ignorado", st == 200, body)
        last = H.UpstreamEngine.last
        R.check("modelo reescrito al alias", (last.get("payload") or {}).get("model") == "qwen-local", last)
        R.check("clave interna al motor", last.get("auth") == "Bearer " + H.UpstreamEngine.internal_key, last.get("auth"))
        R.check("param desconocido no llega", "param_desconocido" not in (last.get("payload") or {}), last)
        R.check("stream forzado False en no-stream", (last.get("payload") or {}).get("stream") is False, last)

        st, hs, body = H.req(gw_port, "POST", "/v1/chat/completions",
                             headers={"Authorization": "Bearer " + CRED},
                             body={"messages": msgs, "stream": True})
        txt = body.decode("utf-8", "replace")
        R.check("SSE chat passthrough", '"content": "Hola"' in txt and "[DONE]" in txt, txt[:200])
        R.check("SSE content-type", "text/event-stream" in hs.get("content-type", ""), hs.get("content-type"))

        st, hs, body = H.req(gw_port, "POST", "/v1/messages",
                             headers={"Authorization": "Bearer " + CRED, "anthropic-version": "2023-06-01"},
                             body={"model": "x", "messages": msgs, "stream": True})
        txt = body.decode("utf-8", "replace")
        R.check("SSE messages (Anthropic)", "content_block_delta" in txt and "message_stop" in txt, txt[:200])

        st, hs, body = H.req(gw_port, "POST", "/v1/completions",
                             headers={"Authorization": "Bearer " + CRED}, body={"model": "x"})
        R.check("completions sin prompt 400", st == 400, st)
        st, hs, body = H.req(gw_port, "POST", "/v1/completions",
                             headers={"Authorization": "Bearer " + CRED}, body={"prompt": "hola"})
        R.check("completions ok", st == 200, body)
        st, hs, body = H.req(gw_port, "POST", "/v1/embeddings",
                             headers={"Authorization": "Bearer " + CRED}, body={"input": "hola"})
        R.check("embeddings ok", st == 200, body)
        st, hs, body = H.req(gw_port, "POST", "/v1/responses",
                             headers={"Authorization": "Bearer " + CRED}, body={"input": "hola"})
        R.check("responses ok", st == 200, body)
        st, hs, body = H.req(gw_port, "POST", "/v1/ruta_rara",
                             headers={"Authorization": "Bearer " + CRED}, body={})
        R.check("ruta /v1 desconocida 404", st == 404, st)

        # --- chatbot público
        st, hs, body = H.req(gw_port, "GET", "/chat/" + TOK)
        R.check("página chat 200", st == 200 and b"<html" in body.lower() and "text/html" in hs.get("content-type", ""), st)
        R.check("página chat CSP", "content-security-policy" in hs, hs.keys())
        st, hs, body = H.req(gw_port, "GET", "/chat/mal-token")
        R.check("chat token malo 404", st == 404, st)
        st, hs, body = H.req(gw_port, "GET", "/c/" + TOK)
        R.check("página /c/ 200", st == 200, st)
        st, hs, body = H.req(gw_port, "GET", "/chat/static/chat.js")
        R.check("chat.js 200", st == 200 and len(body) > 100, st)
        st, hs, body = H.req(gw_port, "GET", "/chat/static/../../etc/passwd")
        R.check("traversal chat 404", st == 404, st)

        st, hs, body = H.req(gw_port, "POST", "/chat/" + TOK + "/api", body={"messages": msgs})
        txt = body.decode("utf-8", "replace")
        R.check("chat api SSE", '{"delta": "Hola"}' in txt and "[DONE]" in txt, txt[:200])
        st, hs, body = H.req(gw_port, "POST", "/chat/mal/api", body={"messages": msgs})
        R.check("chat api token malo 404", st == 404, st)
        st, hs, body = H.req(gw_port, "POST", "/chat/" + TOK + "/api", body={"messages": [{"role": "system", "content": "x"}]})
        R.check("chat api rol inválido 400", st == 400, st)
        st, hs, body = H.req(gw_port, "POST", "/chat/" + TOK + "/api",
                             body={"messages": [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]})
        R.check("chat api último no user 400", st == 400, st)
        st, hs, body = H.req(gw_port, "POST", "/chat/" + TOK + "/api",
                             body={"messages": [{"role": "user", "content": "x" * 12001}]})
        R.check("chat api mensaje largo 400", st == 400, st)
        st, hs, body = H.req(gw_port, "POST", "/chat/" + TOK + "/api",
                             body={"messages": [{"role": "user", "content": "x" * 12000},
                                                {"role": "user", "content": "y" * 12000},
                                                {"role": "user", "content": "z" * 12000},
                                                {"role": "user", "content": "w" * 12000},
                                                {"role": "user", "content": "v" * 12000},
                                                {"role": "user", "content": "u"}]})
        R.check("chat api total > 60000 400", st == 400, st)
        st, hs, body = H.req(gw_port, "POST", "/chat/" + TOK + "/api",
                             body={"messages": [{"role": "user", "content": "x"}] * 41})
        R.check("chat api >40 mensajes 400", st == 400, st)
        # concurrencia 1
        gapp.chat_gate.acquire()
        try:
            st, hs, body = H.req(gw_port, "POST", "/chat/" + TOK + "/api", body={"messages": msgs}, timeout=8)
            R.check("chat api ocupado 429", st == 429, st)
        finally:
            gapp.chat_gate.release()

        snap = gapp.stats.snapshot()
        R.check("stats tras peticiones", snap["total"] >= 5 and snap["unauthorized"] >= 2 and snap["rejects"] >= 1
                and snap["chat_total"] >= 1, snap)

        front.shutdown()
        front.server_close()

    # ==================================================================
    # B) Servidor del panel
    # ==================================================================
    print("== B) panel server ==")
    tok = as_core.panel_token(create=True)
    p_port = H.free_port()
    srv = panel_server.PanelServer("127.0.0.1", p_port)
    p_thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
    p_thread.start()
    time.sleep(0.2)

    st, hs, body = H.req(p_port, "GET", "/")
    R.check("panel index 200", st == 200 and b"<html" in body.lower(), st)
    st, hs, body = H.req(p_port, "GET", "/static/app.js")
    R.check("panel app.js 200", st == 200 and len(body) > 1000, st)
    st, hs, body = H.req(p_port, "GET", "/static/i18n.js")
    R.check("panel i18n.js 200", st == 200, st)
    st, hs, body = H.req(p_port, "GET", "/favicon.ico")
    R.check("favicon 200", st == 200 and "svg" in hs.get("content-type", ""), hs.get("content-type"))
    st, hs, body = H.req(p_port, "GET", "/static/../app/as_core.py")
    R.check("panel traversal 404", st == 404, st)
    st, hs, body = H.req(p_port, "GET", "/no-existe")
    R.check("panel ruta 404", st == 404, st)

    st, hs, body = H.req(p_port, "POST", "/api/state", body={})
    R.check("api sin token 401", st == 401 and json.loads(body)["error_key"] == "err.auth", body)
    st, hs, body = H.req(p_port, "POST", "/api/state", headers={"X-Panel-Token": "mal"}, body={})
    R.check("api token malo 401", st == 401, st)
    st, hs, body = H.req(p_port, "POST", "/api/state", headers={"X-Panel-Token": tok}, body={})
    j = json.loads(body)
    R.check("api state con token", st == 200 and j.get("ok") and "server" in j.get("state", {}), body[:200])
    st, hs, body = H.req(p_port, "POST", "/api/state", headers={"Host": "evil.com", "X-Panel-Token": tok}, body={})
    R.check("api host malo 403", st == 403, st)
    st, hs, body = H.req(p_port, "POST", "/api/state", headers={"Origin": "http://evil.com", "X-Panel-Token": tok}, body={})
    R.check("api origin malo 403", st == 403, st)
    st, hs, body = H.req(p_port, "POST", "/api/no.existe", headers={"X-Panel-Token": tok}, body={})
    R.check("api op desconocida 404", st == 404 and json.loads(body)["error_key"] == "err.unknown", body)
    st, hs, body = H.req(p_port, "POST", "/api/settings.set", headers={"X-Panel-Token": tok},
                         body={"language": "en"})
    R.check("api settings.set", st == 200 and json.loads(body).get("ok"), body)
    st, hs, body = H.req(p_port, "POST", "/api/key.get", headers={"X-Panel-Token": tok}, body={})
    R.check("api key.get", st == 200 and len(json.loads(body).get("key", "")) > 20, body[:120])
    # token por Authorization Bearer también vale
    st, hs, body = H.req(p_port, "POST", "/api/state", headers={"Authorization": "Bearer " + tok}, body={})
    R.check("api bearer token", st == 200, st)

    st, hs, body = H.req(p_port, "POST", "/api/panel.quit", headers={"X-Panel-Token": tok}, body={})
    R.check("panel.quit ok", st == 200 and json.loads(body).get("ok"), body)
    p_thread.join(timeout=5)
    srv.server_close()
    R.check("panel cerrado", not p_thread.is_alive() and not H.wait_port(p_port, timeout=2.0), "sigue abierto")

    # ==================================================================
    # C) Daemon con motor simulado
    # ==================================================================
    print("== C) daemon ==")
    (root / "fake_engine.py").write_text(FAKE_ENGINE, encoding="utf-8")
    gw2 = H.free_port()
    eng2 = H.free_port()
    cfg = as_core.load_settings()
    cfg.update({"port": gw2, "engine_port": eng2, "lan": False,
                "chat": dict(cfg.get("chat") or {}, token="tok-daemon", enabled=True)})
    as_core.save_settings(cfg)
    cred = as_core.credential(create=True)
    key = as_core.internal_key(create=True)

    orig_build = runners.build_launch

    def fake_build(pack_id, cfg_, engine_port, key_path):
        return {"cmd": [sys.executable, str(root / "fake_engine.py"), str(engine_port),
                        str(root / "tests"), str(key_path)],
                "cwd": str(root), "env": dict(os.environ), "meta": {"context": 32768, "output": 8192}}

    runners.build_launch = fake_build
    try:
        d = daemon.Daemon()
        th = threading.Thread(target=d.run, daemon=True)
        th.start()
        dst = root / "state" / "daemon.json"
        stt = wait_state(dst, "ready", timeout=40)
        R.check("daemon ready", stt.get("status") == "ready", stt.get("status"))
        R.check("daemon estado completo", {"pid", "engine", "model_id", "pack_id", "ports", "stats"} <= set(stt), sorted(stt))
        R.check("engine_pid vivo", as_core.pid_alive(int(stt.get("engine_pid") or 0)), stt.get("engine_pid"))

        st, hs, body = H.req(gw2, "GET", "/health")
        R.check("daemon /health", st == 200 and json.loads(body)["ready"] is True, body)
        st, hs, body = H.req(gw2, "POST", "/v1/chat/completions",
                             headers={"Authorization": "Bearer " + cred},
                             body={"messages": [{"role": "user", "content": "hola"}], "stream": True})
        R.check("daemon inferencia SSE", st == 200 and '"content": "Hola"' in body.decode("utf-8", "replace"), st)
        st, hs, body = H.req(gw2, "POST", "/chat/tok-daemon/api", body={"messages": [{"role": "user", "content": "hola"}]})
        R.check("daemon chat público", st == 200 and "[DONE]" in body.decode("utf-8", "replace"), st)

        # reconciliación: rotar clave y cambiar token de chat en caliente
        cred2 = as_core.credential(rotate=True)
        cfg2 = as_core.load_settings()
        cfg2["chat"]["token"] = "tok-nuevo"
        as_core.save_settings(cfg2)
        time.sleep(1.5)
        st, hs, body = H.req(gw2, "POST", "/v1/chat/completions", headers={"Authorization": "Bearer " + cred},
                             body={"messages": [{"role": "user", "content": "hola"}]})
        R.check("clave vieja rechazada tras rotar", st == 401, st)
        st, hs, body = H.req(gw2, "POST", "/v1/chat/completions", headers={"Authorization": "Bearer " + cred2},
                             body={"messages": [{"role": "user", "content": "hola"}]})
        R.check("clave nueva aceptada", st == 200, st)
        st, hs, body = H.req(gw2, "POST", "/chat/tok-daemon/api", body={"messages": [{"role": "user", "content": "hola"}]})
        R.check("token chat viejo 404", st == 404, st)
        st, hs, body = H.req(gw2, "POST", "/chat/tok-nuevo/api", body={"messages": [{"role": "user", "content": "hola"}]})
        R.check("token chat nuevo ok", st == 200, st)

        # parada limpia
        as_core.save_json(root / "state" / "stop.json", {"at": time.time()})
        th.join(timeout=20)
        R.check("daemon termina tras stop", not th.is_alive())
        stt = as_core.read_json(dst, {}) or {}
        R.check("daemon parado", stt.get("status") == "stopped", stt.get("status"))
        R.check("motor muerto tras parada", not as_core.pid_alive(int(stt.get("engine_pid") or -1)) if stt.get("engine_pid") else True)
        R.check("stop.json borrado", not (root / "state" / "stop.json").exists())
        R.check("puerto gateway libre", not H.wait_port(gw2, timeout=2.0))

        # crash del motor -> estado error, y parada limpia
        d2 = daemon.Daemon()
        th2 = threading.Thread(target=d2.run, daemon=True)
        th2.start()
        stt = wait_state(dst, "ready", timeout=40)
        R.check("daemon 2 ready", stt.get("status") == "ready", stt.get("status"))
        pid = int(stt.get("engine_pid") or 0)
        if pid:
            as_core.kill_pid(pid, tree=True)
        stt = wait_state(dst, "error", timeout=30)
        R.check("daemon en error tras crash", stt.get("status") == "error" and stt.get("error_key") == "err.engine_crash",
                 stt.get("error_key"))
        R.check("gateway cerrado en error", not H.wait_port(gw2, timeout=3.0))
        as_core.save_json(root / "state" / "stop.json", {"at": time.time()})
        th2.join(timeout=20)
        R.check("daemon 2 parado", not th2.is_alive())

        # --- "Apagar todo" (panel.quit): mata daemon + motor + túnel, cero huérfanos
        panel_api = app["panel_api"]
        tunnel_mod = app["tunnel"]

        def spawn_sleeper():
            # como el producto: cada proceso gestionado tiene su propio grupo
            # (daemon detached, engine y túnel con start_new_session), para que
            # kill_pid(tree=True) por grupo no toque a quien lo lanza.
            return subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(600)"],
                                    start_new_session=True)

        fake_daemon = spawn_sleeper()
        fake_engine = spawn_sleeper()
        fake_tunnel = spawn_sleeper()
        try:
            as_core.save_json(dst, {"pid": fake_daemon.pid, "engine_pid": fake_engine.pid,
                                    "status": "ready", "model_id": "m", "pack_id": "p"})
            tunnel_mod.write_state(status="starting", pid=fake_tunnel.pid,
                                   base="https://ejemplo.trycloudflare.com", url=None)
            res = panel_api._stop_daemon(timeout=8.0)
            R.check("panel.quit detuvo", bool(res.get("stopped")), res)
            dead = True
            for p in (fake_daemon, fake_engine, fake_tunnel):
                try:
                    p.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    dead = False
            R.check("apagar todo sin huérfanos", dead and not as_core.pid_alive(fake_daemon.pid))
            tst2 = tunnel_mod.read_state()
            R.check("túnel marcado detenido", tst2.get("status") == "stopped" and not tst2.get("pid"), tst2)
            dst2 = as_core.read_json(dst, {}) or {}
            R.check("daemon.json reiniciado", dst2.get("status") == "stopped" and not dst2.get("pid"), dst2)
        finally:
            for p in (fake_daemon, fake_engine, fake_tunnel):
                if p.poll() is None:
                    try:
                        p.kill()
                        p.wait(timeout=5)
                    except Exception:
                        pass
    finally:
        runners.build_launch = orig_build
        with __import__("contextlib").suppress(Exception):
            as_core.save_json(root / "state" / "stop.json", {"at": time.time()})
finally:
    shutil.rmtree(root, ignore_errors=True)

ok = R.finish()
sys.exit(0 if ok else 1)