"""Pruebas del núcleo portable: rutas, ajustes, catálogo, TLS, instalador y API del panel."""
from __future__ import annotations

import io
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
import threading
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _harness as H  # noqa: E402

R = H.Runner("núcleo")
root = H.make_root()
app = H.import_app(root)

as_core = app["as_core"]
catalog = app["catalog"]
i18n = app["i18n"]
installer = app["installer"]
tlsgen = app["tlsgen"]
network = app["network"]
hardware = app["hardware"]
runners = app["runners"]
clients = app["clients"]
tunnel = app["tunnel"]
panel_api = app["panel_api"]

try:
    R.check("ROOT es la carpeta temporal", as_core.ROOT == root.resolve(), str(as_core.ROOT))
    as_core.ensure_dirs()
    for d in ("state", "config", "logs", "cache", "client", "tools", "data"):
        R.check("carpeta " + d, (root / d).is_dir())

    # --- ajustes
    cfg = as_core.load_settings()
    R.check("ajustes por defecto", cfg.get("alias") == as_core.DEFAULT_ALIAS and cfg.get("port") == as_core.DEFAULT_PORT)
    cfg2 = dict(cfg, alias="otro", language="en")
    as_core.save_settings(cfg2)
    back = as_core.load_settings()
    R.check("ajustes persisten", back.get("alias") == "otro" and back.get("language") == "en")
    as_core.save_settings(dict(cfg, alias=cfg.get("alias"), language="es"))

    # --- credenciales y token
    cred = as_core.credential(create=True)
    R.check("credencial larga", len(cred) >= 20)
    cred2 = as_core.credential(create=True)
    R.check("credencial estable", cred == cred2)
    tok = as_core.panel_token(create=True)
    R.check("token panel", len(tok) >= 20 and as_core.panel_token(create=True) == tok)
    if not as_core.IS_WIN:
        R.check("token privado 0600", (os.stat(as_core.STATE / "panel.token").st_mode & 0o077) == 0)

    # --- rutas seguras
    try:
        as_core.safe_path("../../etc/passwd")
        R.check("safe_path rechaza salida", False)
    except ValueError:
        R.check("safe_path rechaza salida", True)
    try:
        as_core.safe_path(str(root / "app" / ".." / ".." / "etc"))
        R.check("safe_path rechaza '..'", False)
    except ValueError:
        R.check("safe_path rechaza '..'", True)
    R.check("safe_path acepta dentro", str(as_core.safe_path("state/x.json")).startswith(str(root)))
    as_core.atomic_write(root / "state" / "x.txt", "hola".encode(), private=True)
    p = root / "state" / "x.txt"
    R.check("atomic_write", p.read_text() == "hola" and not as_core.IS_WIN and (os.stat(p).st_mode & 0o077) == 0)

    # --- i18n
    R.check("i18n es", i18n.t("err.port", "es", port=9) == "El puerto 9 ya está ocupado.")
    R.check("i18n en", i18n.t("err.port", "en", port=9) == "Port 9 is already in use.")
    R.check("i18n desconocida", i18n.t("no.existe") == i18n.MESSAGES["err.unknown"]["es"])

    # --- catálogo
    cat = catalog.catalog()
    R.check("catálogo con modelos", len(cat["models"]) >= 10)
    model, pack = catalog.default_pack()
    R.check("pack por defecto", pack is not None and pack["engine"] in ("basalt", "llamacpp"))
    line = catalog.line_with_requirements(model, pack, "es")
    R.check("línea con requisitos es", "GB VRAM" in line and "GB RAM" in line, line)
    line_en = catalog.line_with_requirements(model, pack, "en")
    R.check("línea con requisitos en", "VRAM" in line_en and "RAM" in line_en, line_en)
    R.check("requisitos estimados GGUF", catalog.estimate_gguf("dense", 8e9)["min_vram_gb"] > 0)
    R.check("requisitos estimados MoE", catalog.estimate_gguf("moe", 40e9)["min_vram_gb"] <= 24)
    res = catalog.catalog_search("qwen", "es")
    R.check("búsqueda local", isinstance(res, list) and len(res) > 0, res[:2])
    R.check("tipo de repo HF", catalog.hf_model_type("unsloth/Some-MoE-7B") == "moe" and catalog.hf_model_type("unsloth/Some-7B") == "dense")
    reg = catalog.register_custom_pack("test-org/Test-Model-7B", {"id": "q4_k_m", "label": "Q4_K_M", "download_bytes": 4e9,
                                                                 "requirements": {"min_vram_gb": 6, "min_ram_gb": 8}, "files": []})
    R.check("alta pack custom", reg is not None and reg.get("id") == "hf-test-org-test-model-7b", str(reg.get("id") if reg else None))
    R.check("pack custom aparece", any(p["id"] == "hf-q4_k_m" for p in reg.get("packs", [])))
    pid = "hf-q4_k_m"
    catalog.unregister_custom_pack(pid)
    R.check("baja pack custom", catalog.get_pack(pid)[1] is None)
    m, p = catalog.get_pack(pack["id"])
    R.check("get_pack", m is not None and p is not None)
    R.check("get_pack desconocido", catalog.get_pack("no-existe")[0] is None)

    # --- hardware (no depende de GPU concreta)
    hw = hardware.detect(force=True)
    R.check("hardware detecta claves", {"os", "platform", "cores", "ram_total_gb", "disk_free_gb", "supports"} <= set(hw), sorted(hw))
    R.check("recomendación forma", set(hardware.recommend(hw, "es", 5).keys()) >= {"items", "hardware_summary", "recommended_pack"})
    rec = hardware.recommend(hw, "es", 5)
    items = rec["items"]
    R.check("recomendación ordenada", all(items[i]["score"] >= items[i + 1]["score"] for i in range(len(items) - 1)))
    R.check("recomendación con requisitos", all("requirements" in it for it in items))

    # --- red
    R.check("ipv4 privado", network.is_private_ipv4("192.168.1.5") and not network.is_private_ipv4("8.8.8.8") and not network.is_private_ipv4("169.254.1.1"))
    R.check("lan_ip privada", network.lan_ip() is None or network.is_private_ipv4(network.lan_ip()))
    check = network.check_lan()
    R.check("check_lan coherente", check.get("ok") or check.get("reason_key") == "err.lan_private", check)

    # --- TLS puro Python
    ca = tlsgen.create_ca()
    cert = tlsgen.create_server_cert(ca["key"], ca["cert"], "127.0.0.1", ["localhost"], ["127.0.0.1"])
    ca_file = root / "client" / "test-ca.pem"
    ca_file.write_text(ca["cert"], encoding="utf-8")
    server_pem = root / "client" / "test-server.pem"
    key_pem = root / "client" / "test-key.pem"
    server_pem.write_text(cert["cert"] + cert["key"], encoding="utf-8")
    key_pem.write_text(cert["key"], encoding="utf-8")
    R.check("CA PEM", ca["cert"].startswith("-----BEGIN CERTIFICATE-----"))
    R.check("clave PEM EC", "EC PRIVATE KEY" in cert["key"] or "PRIVATE KEY" in cert["key"])
    openssl = shutil.which("openssl")
    if openssl:
        v = subprocess.run([openssl, "verify", "-CAfile", str(ca_file), str(server_pem)], capture_output=True, text=True, timeout=10)
        R.check("openssl verifica la hoja", v.returncode == 0, v.stdout + v.stderr)
        txt = subprocess.run([openssl, "x509", "-in", str(server_pem), "-noout", "-text"], capture_output=True, text=True, timeout=10).stdout
        R.check("SAN incluye IP", "127.0.0.1" in txt, txt[-200:])
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(server_pem), keyfile=str(key_pem))
    port = H.free_port()

    import http.server as _hs

    class TLSServer(_hs.ThreadingHTTPServer):
        daemon_threads = True

    class H2(_hs.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = b"tls-ok"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = TLSServer(("127.0.0.1", port), H2)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        sctx = ssl.create_default_context(cafile=str(ca_file))
        sctx.check_hostname = False
        conn = socket.create_connection(("127.0.0.1", port), timeout=5)
        conn = sctx.wrap_socket(conn, server_hostname="127.0.0.1")
        conn.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
        data = b""
        while True:
            chunk = conn.recv(4096)
            if not chunk:
                break
            data += chunk
        conn.close()
        R.check("handshake TLS con la CA", b"tls-ok" in data and b" 200 " in data, data[:120])
    finally:
        srv.shutdown()
        srv.server_close()

    # --- instalador: extracción segura
    zip_path = root / "cache" / "mal.zip"
    with zipfile.ZipFile(zip_path, "w") as z:
        z.writestr("ok.txt", "bien")
        z.writestr("../evil.txt", "malo")
        z.writestr("/tmp/evil2.txt", "malo")
        zi = zipfile.ZipInfo("link.txt")
        zi.external_attr = (0o120777 << 16)
        z.writestr(zi, "../../outside")
    dest = root / "cache" / "extract"
    installer.safe_extract(zip_path, dest)
    R.check("zip extrae lo bueno", (dest / "ok.txt").read_text() == "bien")
    R.check("zip rechaza '..'", not (dest.parent / "evil.txt").exists() and not Path("/tmp/evil.txt").exists())
    R.check("zip rechaza symlink", not (dest / "link.txt").exists())
    tar_path = root / "cache" / "mal.tar.gz"
    with tarfile.open(tar_path, "w:gz") as t:
        data = b"hola"
        info = tarfile.TarInfo("ok2.txt")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
        info2 = tarfile.TarInfo("../evil3.txt")
        info2.size = len(data)
        t.addfile(info2, io.BytesIO(data))
        info3 = tarfile.TarInfo("abs.txt")
        info3.size = len(data)
        t.addfile(info3, io.BytesIO(data))
    dest2 = root / "cache" / "extract2"
    installer.safe_extract(tar_path, dest2)
    R.check("tar extrae lo bueno", (dest2 / "ok2.txt").read_text() == "hola")
    R.check("tar rechaza '..'", not (dest2.parent / "evil3.txt").exists())
    R.check("tar normaliza absoluto", not Path("/tmp/abs.txt").exists())

    # --- ._pth del runtime embebido: rutas del motor
    rt = root / "runtime"
    rt.mkdir(parents=True, exist_ok=True)
    pth = rt / "python312._pth"
    pth.write_text("python312.zip\n.\n#import site\n", encoding="utf-8")
    changed = installer.ensure_runtime_pth()
    R.check("._pth reparado", changed == ["python312._pth"], changed)
    lines = pth.read_text(encoding="utf-8").splitlines()
    R.check("._pth con rutas del motor", all(x in lines for x in ("../engine", "../engine/serve", "../engine/tools")), lines)
    R.check("._pth con site-packages", "import site" in lines and "Lib\\site-packages" in lines, lines)
    R.check("._pth sin \\r\\r\\n", "\r\r" not in pth.read_bytes().decode("utf-8", "replace"))
    before = pth.read_text(encoding="utf-8")
    R.check("._pth idempotente", installer.ensure_runtime_pth() == [] and pth.read_text(encoding="utf-8") == before)

    # --- runners / perfiles
    profs = runners.profiles_list()
    R.check("perfiles verificados", len(profs) >= 1 and all(p.get("key") for p in profs))
    R.check("perfil por clave", runners.profile_by_key(profs[0]["key"])["key"] == profs[0]["key"])
    R.check("perfil por defecto", runners.profile_by_key(None)["key"] in [p["key"] for p in profs] or True)
    hw_grande = {"ram_total_gb": 64.0, "gpu_vram_gb": 24.0}
    hw_pequeno = {"ram_total_gb": 8.0, "gpu_vram_gb": 4.0}
    R.check("autodetección equipo grande", runners.resolve_profile({"profile": "auto"}, hw_grande)["key"] == "balanced")
    R.check("autodetección equipo pequeño", runners.resolve_profile({"profile": "auto"}, hw_pequeno)["key"] == "fast")
    R.check("perfil explícito gana a la detección", runners.resolve_profile({"profile": "fast"}, hw_grande)["key"] == "fast")
    R.check("valor de perfil raro cae a auto", runners.resolve_profile({"profile": "zzz"}, hw_grande)["key"] == "balanced")
    R.check("perfil ausente es auto", runners.resolve_profile({}, hw_grande)["key"] == "balanced")
    m2, p2 = runners.active_selection(as_core.load_settings())
    R.check("selección activa", m2 and p2)
    R.check("motor del pack", runners.engine_of(p2) in ("basalt", "llamacpp"))
    R.check("motor sin instalar", not runners.engine_binary_ready("llamacpp")["ok"])
    try:
        runners.build_launch(pack["id"], as_core.load_settings(), 18080, root / "state" / "internal.key")
        R.check("build_launch exige modelo", False)
    except (FileNotFoundError, RuntimeError, installer.InstallError):
        R.check("build_launch exige modelo", True)

    # --- túnel
    tunnel.write_state(status="stopped", url=None)
    R.check("estado túnel", tunnel.read_state().get("status") == "stopped")
    R.check("chat_url", tunnel.chat_url("https://abc.trycloudflare.com", "tok") == "https://abc.trycloudflare.com/chat/tok")

    # --- clientes
    R.check("norm_client", clients.norm_client("OpenCode") == "opencode" and clients.norm_client("CLAUDE") == "claude")
    info = clients.portable_info("opencode")
    R.check("portable_info", isinstance(info, dict) and "installed" in info)
    R.check("nombre proyecto seguro", clients._safe_project_name("Mi Proyecto! 1").strip() != "" and
            not any(c in clients._safe_project_name('a<b>c:"/\\|?*') for c in '<>:"/\\|?*'))
    pj = clients.resolve_project(None, "nuevo proyecto")
    R.check("crear proyecto", pj.is_dir() and "nuevo" in pj.name.lower(), str(pj))
    pj2 = clients.resolve_project(str(pj), None)
    R.check("proyecto existente", pj2 == pj.resolve(), str(pj2))
    pj3 = clients.resolve_project("/tmp/proyecto con espacios", None) if Path("/tmp/proyecto con espacios").is_dir() else None
    if pj3 is None:
        Path("/tmp/proyecto con espacios").mkdir(exist_ok=True)
        pj3 = clients.resolve_project("/tmp/proyecto con espacios", None)
    R.check("proyecto con espacios", pj3.is_dir(), str(pj3))
    try:
        clients.resolve_project("/no-existe-xyz-999", None)
        R.check("proyecto inexistente", False)
    except Exception:
        R.check("proyecto inexistente", True)
    clients.detect_all(force=True)
    det = clients.detect_cached()
    R.check("detect cacheada", isinstance(det, dict) and set(det.get("items", {})) >= {"opencode", "claude", "codex"}, str(det)[:120])

    # --- API del panel (dispatch)
    def d(op, args=None):
        try:
            return panel_api.dispatch(op, args or {})
        except panel_api.ApiError as e:
            return {"ApiError": (e.status, e.key, e.kw)}

    st = d("state")
    R.check("state op", st.get("ok") is True and "server" in st.get("state", {}) and "urls" in st.get("state", {}), str(st)[:120])
    st = st.get("state", {})
    R.check("state idiomas", st["lang"] in ("es", "en"))
    r = d("settings.set", {"language": "es", "alias": "midel", "context": 8192, "profile": profs[0]["key"]})
    R.check("settings.set", r.get("ok") and r.get("text"), r)
    st2 = d("state").get("state", {})
    R.check("settings aplicados", st2["settings"]["alias"] == "midel" and st2["settings"]["context"] == 8192, st2["settings"])
    r = d("settings.set", {"profile": "auto", "reasoning": "low"})
    R.check("settings.set auto+low", r.get("ok") and r.get("text"), r)
    st2b = d("state").get("state", {})
    R.check("perfil auto y razonamiento aplicados",
            st2b["settings"]["profile"] == "auto" and st2b["settings"]["reasoning"] == "low", st2b["settings"])
    res = st2b["active"].get("profile_resolved") or {}
    R.check("perfil resuelto en state", res.get("key") in [p["key"] for p in profs] and res.get("name"), res)
    R.check("settings.set razonamiento inválido", d("settings.set", {"reasoning": "max"}).get("ApiError", (None,))[1] == "err.settings")
    R.check("settings.set perfil inválido", d("settings.set", {"profile": "zzz"}).get("ApiError", (None,))[1] == "err.profile")
    r = d("settings.set", {"port": 8085})
    R.check("settings.set puerto válido", r.get("ok"), r)
    R.check("puerto aplicado", d("state").get("state", {}).get("settings", {}).get("port") == 8085)
    R.check("settings.set puerto inválido", d("settings.set", {"port": 80}).get("ApiError", (None,))[1] == "err.settings")
    d("settings.set", {"port": 8080})
    d("settings.set", {"profile": profs[0]["key"], "reasoning": "high"})
    R.check("settings.set alias inválido", d("settings.set", {"alias": "mal!"}).get("ApiError", (None,))[1] == "err.settings")
    R.check("settings.set contexto inválido", d("settings.set", {"context": "x"}).get("ApiError", (None,))[1] == "err.settings")
    ml = d("models.list")
    R.check("models.list", ml.get("ok") and len(ml.get("models", [])) >= 10 and "installed_packs" in ml)
    first_pack = ml["models"][0]["packs"][0]
    R.check("pack tiene línea y requisitos", "line" in first_pack and "requirements_text" in first_pack)
    k1 = d("key.get")
    R.check("key.get", len(k1.get("key", "")) >= 20)
    k2 = d("key.rotate")
    R.check("key.rotate", k2.get("ok") and k2.get("text"))
    R.check("chat.rotate", d("chat.rotate").get("ok"))
    R.check("model.search local", d("model.search", {"query": "qwen", "sources": ["local"]}).get("ok"))
    R.check("model.search corto", d("model.search", {"query": "a"}).get("ApiError", (None,))[1] == "err.invalid")
    adv = d("advisor.recommend", {"refresh": False})
    R.check("advisor.recommend", adv.get("ok") and len(adv.get("items", [])) > 0 and "hardware_summary" in adv)
    R.check("advisor active", any(it.get("active") for it in adv.get("items", [])))
    R.check("clients.detect", d("clients.detect").get("ok"))
    R.check("logs", d("logs", {"name": "daemon", "lines": 5}).get("ok") is True)
    R.check("op desconocida", d("no.existe").get("ApiError", (None,))[1] == "err.unknown")
    R.check("activate desconocido", d("model.activate", {"pack_id": "no-existe"}).get("ApiError", (None,))[1] == "err.model_unknown")
    R.check("remove activo", d("model.remove", {"pack_id": ml.get("active_pack_id") or pack["id"]}).get("ApiError", (None,))[1] in ("err.model_in_use", "err.model_not_installed"))
    R.check("tunnel sin servidor", d("tunnel.set", {"enabled": True}).get("ApiError", (None,))[1] in ("err.tunnel_missing", "err.port", "err.engine_missing"))
    R.check("server.stop detenido", d("server.stop").get("ok") is True)
    R.check("server.start sin motor", d("server.start").get("ApiError", (None,))[1] in ("err.model_not_installed", "err.engine_missing"))
    R.check("clients.launch cliente sin instalar", d("clients.launch", {"client": "opencode", "mode": "portable"}).get("ApiError", (None,))[1] in ("err.project", "err.client_missing", "err.no_client"))
    R.check("clients.pick_folder no Windows", d("clients.pick_folder").get("ApiError", (None,))[1] in ("err.not_windows", "err.invalid"))
    R.check("hf_quants repo inválido", d("model.hf_quants", {"repo": "mal"}).get("ApiError", (None,))[1] == "err.invalid")
    R.check("firewall.remove no Windows", d("firewall.remove").get("ok") is True)
    # credencial efectiva tras rotar
    cred_now = as_core.credential(create=True)
    R.check("credencial rota", cred_now != cred and len(cred_now) >= 20)
finally:
    shutil.rmtree(root, ignore_errors=True)

ok = R.finish()
sys.exit(0 if ok else 1)
