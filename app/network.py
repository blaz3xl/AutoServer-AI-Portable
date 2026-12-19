"""Red local privada, certificados TLS y URLs de acceso."""
from __future__ import annotations

import contextlib
import datetime
import ipaddress
import json
import os
import platform
import re
import shutil
import socket
import ssl
import subprocess
import time

from as_core import (APP, CFG, CLIENT_DIR, IS_LINUX, IS_MAC, IS_WIN, ROOT, STATE, atomic_write,
                     ensure_dirs, load_settings, read_json, run_capture, safe_environment, save_json,
                     _chmod_private)

TLS_DIR = CFG / "tls"
CA_CERT = CLIENT_DIR / "AutoServer-CA.pem"
_FIREWALL_STATE = STATE / "firewall.json"

# ---------------------------------------------------------------------------
# Detección de IP local
# ---------------------------------------------------------------------------
def _udp_ip(target: str):
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.settimeout(0.4)
            s.connect((target, 53))
            ip = s.getsockname()[0]
        finally:
            s.close()
        return ip
    except OSError:
        return None


def is_private_ipv4(ip: str) -> bool:
    try:
        addr = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    return bool(addr.is_private and not addr.is_loopback and not addr.is_link_local and not addr.is_unspecified
                and not addr.is_multicast)


def lan_candidates() -> list[str]:
    seen = []

    def add(ip):
        if ip and is_private_ipv4(ip) and ip not in seen:
            seen.append(ip)

    for target in ("192.168.0.1", "10.255.255.255", "172.16.0.1", "1.1.1.1", "8.8.8.8"):
        add(_udp_ip(target))
    with contextlib.suppress(OSError):
        add(socket.gethostbyname(socket.gethostname()))
    if IS_LINUX:
        code, out, _ = run_capture(["ip", "-4", "route", "show", "default"], timeout=4)
        if code == 0:
            for line in out.splitlines():
                m = re.search(r"\bsrc\s+(\d+\.\d+\.\d+\.\d+)", line)
                if m:
                    add(m.group(1))
    if seen:
        def pref(ip):
            if ip.startswith("192.168."):
                return 0
            if ip.startswith("10."):
                return 1
            return 2
        seen.sort(key=pref)
    return seen


def lan_ip():
    c = lan_candidates()
    return c[0] if c else None


def windows_profile_is_public() -> str | None:
    """True si la red activa es Pública, False si es Privada, None si no se sabe."""
    if not IS_WIN:
        return None
    ps = ("Get-NetConnectionProfile -ErrorAction Stop | Select-Object -ExpandProperty NetworkCategory")
    code, out, _ = run_capture(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=10)
    if code != 0 or not out.strip():
        return None
    cats = [x.strip().lower() for x in out.splitlines() if x.strip()]
    if not cats:
        return None
    return all(c.startswith("public") for c in cats)


def check_lan() -> dict:
    ip = lan_ip()
    if not ip:
        return {"ok": False, "reason_key": "err.lan_private", "ip": None, "url": None}
    pub = windows_profile_is_public()
    if pub is True:
        return {"ok": False, "reason_key": "err.lan_private", "ip": ip, "url": None, "public_profile": True}
    return {"ok": True, "reason_key": None, "ip": ip, "url": f"https://{ip}:{load_settings().get('lan_port', 8443)}"}


def hostname_san() -> str:
    name = (socket.gethostname() or "").strip()
    # Solo nombres DNS razonables
    return name if re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", name or "") else "autoserver-local"


# ---------------------------------------------------------------------------
# Certificados
# ---------------------------------------------------------------------------
def _now_utc() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _write_private(path, text: str) -> None:
    atomic_write(path, text.encode("utf-8"), private=True)
    _chmod_private(path)


def _cert_expires(pem_text: str):
    """Lee notAfter con ssl si es posible usando un archivo temporal."""
    import tempfile
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False, encoding="utf-8") as f:
            f.write(pem_text)
            tmp = f.name
        try:
            out = ssl._ssl._test_decode_cert(tmp)  # type: ignore[attr-defined]
            return datetime.datetime.strptime(out["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=datetime.timezone.utc)
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
    except Exception:
        return None


def ensure_certificate(address: str | None = None) -> dict:
    """Crea la CA local (si falta) y el certificado del servidor con los SAN necesarios."""
    import tlsgen
    ensure_dirs()
    CLIENT_DIR.mkdir(parents=True, exist_ok=True)
    TLS_DIR.mkdir(parents=True, exist_ok=True)
    ca_key_p = TLS_DIR / "ca.key"
    ca_pem_p = TLS_DIR / "ca.pem"
    meta_p = TLS_DIR / "meta.json"
    srv_key_p = TLS_DIR / "server.key"
    srv_pem_p = TLS_DIR / "server.pem"
    if not ca_key_p.is_file() or not ca_pem_p.is_file():
        ca = tlsgen.create_ca()
        _write_private(ca_key_p, ca["key"])
        atomic_write(ca_pem_p, ca["cert"].encode("ascii"))
        meta_p.unlink(missing_ok=True)
        srv_key_p.unlink(missing_ok=True)
        srv_pem_p.unlink(missing_ok=True)
    ca_key = ca_key_p.read_text(encoding="utf-8")
    ca_pem = ca_pem_p.read_text(encoding="ascii")
    atomic_write(CA_CERT, ca_pem.encode("ascii"))
    dns = ["localhost", hostname_san()]
    ips = ["127.0.0.1"]
    if address and is_private_ipv4(address):
        ips.append(address)
    # Añadir la IP LAN actual aunque no se haya pedido, para que el certificado
    # siga siendo válido si se activa la LAN más tarde.
    cur = lan_ip()
    if cur and cur not in ips:
        ips.append(cur)
    need = True
    meta = read_json(meta_p, None) or {}
    if srv_key_p.is_file() and srv_pem_p.is_file() and isinstance(meta, dict):
        pem_text = srv_pem_p.read_text(encoding="ascii", errors="replace")
        exp = _cert_expires(pem_text)
        fresh = exp is not None and (exp - _now_utc()).days > 20
        same = set(meta.get("ips", [])) == set(ips) and set(meta.get("dns", [])) == set(dns)
        if fresh and same:
            need = False
    if need:
        leaf = tlsgen.create_server_cert(ca_key, ca_pem, "AutoServer AI", dns, ips)
        _write_private(srv_key_p, leaf["key"])
        atomic_write(srv_pem_p, leaf["cert"].encode("ascii"))
        save_json(meta_p, {"ips": ips, "dns": dns, "created": _now_utc().isoformat(),
                            "sans": ips + dns})
    return {"cert": str(srv_pem_p), "key": str(srv_key_p), "ca": str(CA_CERT)}


def ssl_context(address: str | None = None) -> ssl.SSLContext:
    files = ensure_certificate(address)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(files["cert"], files["key"])
    return ctx


# ---------------------------------------------------------------------------
# Firewall de Windows (opcional; regla con nombre propio y limpieza fácil)
# ---------------------------------------------------------------------------
def rule_name(port: int) -> str:
    return f"AutoServerAI-Portable-{int(port)}"


def firewall_state() -> dict:
    return read_json(_FIREWALL_STATE, {}) or {}


def _powershell_file(script: str, *args: str, timeout: int = 90) -> tuple[int, str, str]:
    cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts" / script)]
    cmd += list(args)
    return run_capture(cmd, timeout=timeout)


def ensure_windows_firewall(port: int, ip: str, lang: str = "es") -> dict:
    """Abre el puerto HTTPS solo para el segmento local /24, en perfil Privado.

    Usa scripts/Firewall.ps1 (elevación UAC). Si el usuario no acepta, devuelve
    ok=False con un aviso; la LAN puede seguir funcionando si ya estaba permitida.
    """
    if not IS_WIN:
        return {"ok": True, "needed": False}
    subnet = str(ipaddress.IPv4Network(f"{ip}/24", strict=False))
    code, out, err = _powershell_file("Firewall.ps1", "-Action", "Add", "-Port", str(port),
                                      "-Subnet", subnet, "-Root", str(ROOT), timeout=120)
    ok = code == 0
    if ok:
        save_json(_FIREWALL_STATE, {"rule": rule_name(port), "port": port, "subnet": subnet,
                                    "at": time.time()})
    return {"ok": ok, "needed": True, "rule": rule_name(port), "detail": (err or out).strip()[:300]}


def remove_windows_firewall() -> dict:
    if not IS_WIN:
        return {"ok": True}
    st = firewall_state()
    port = st.get("port") or load_settings().get("lan_port", 8443)
    code, out, err = _powershell_file("Firewall.ps1", "-Action", "Remove", "-Port", str(port),
                                      "-Root", str(ROOT), timeout=120)
    if code == 0:
        with contextlib.suppress(OSError):
            _FIREWALL_STATE.unlink()
    return {"ok": code == 0, "detail": (err or out).strip()[:300]}


# ---------------------------------------------------------------------------
# URLs
# ---------------------------------------------------------------------------
def gateway_urls(cfg: dict | None = None) -> dict:
    cfg = cfg or load_settings()
    host_ip = cfg.get("address") if cfg.get("lan") else None
    local = f"http://127.0.0.1:{int(cfg.get('port', 8080))}"
    lan = f"https://{host_ip}:{int(cfg.get('lan_port', 8443))}" if host_ip else None
    return {"local": local, "lan": lan, "local_v1": local + "/v1", "lan_v1": (lan + "/v1") if lan else None}
