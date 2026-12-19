"""Certificados TLS autofirmados sin dependencias externas.

Genera una CA local (ECDSA P-256) y un certificado de servidor firmado por ella
con los nombres/IPs indicados. Funciona igual en Windows, Linux y macOS porque
solo usa la biblioteca estándar de Python (no necesita openssl).
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import ipaddress
import secrets

# ---------------------------------------------------------------------------
# Curva P-256 (prime256v1 / secp256r1)
# ---------------------------------------------------------------------------
P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
A = P - 3
B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
GX = 0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296
GY = 0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5


def _inv(x: int, m: int) -> int:
    return pow(x, -1, m)


def _add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and (y1 + y2) % P == 0:
        return None
    if p1 == p2:
        lam = (3 * x1 * x1 + A) * _inv(2 * y1, P) % P
    else:
        lam = (y2 - y1) * _inv((x2 - x1) % P, P) % P
    x3 = (lam * lam - x1 - x2) % P
    y3 = (lam * (x1 - x3) - y1) % P
    return (x3, y3)


def _mul(k: int, point):
    result = None
    addend = point
    while k:
        if k & 1:
            result = _add(result, addend)
        addend = _add(addend, addend)
        k >>= 1
    return result


def _keygen() -> tuple[int, tuple[int, int]]:
    d = secrets.randbelow(N - 1) + 1
    return d, _mul(d, (GX, GY))


def _sign(d: int, msg: bytes) -> tuple[int, int]:
    z = int.from_bytes(hashlib.sha256(msg).digest(), "big")
    while True:
        k = secrets.randbelow(N - 1) + 1
        r = _mul(k, (GX, GY))[0] % N
        if r == 0:
            continue
        s = (_inv(k, N) * (z + r * d)) % N
        if s != 0:
            return r, s


# ---------------------------------------------------------------------------
# DER
# ---------------------------------------------------------------------------
def _len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(raw)]) + raw


def _tlv(tag: int, content: bytes) -> bytes:
    return bytes([tag]) + _len(len(content)) + content


def der_seq(*items: bytes) -> bytes:
    return _tlv(0x30, b"".join(items))


def _der_int(n: int) -> bytes:
    if n == 0:
        raw = b"\x00"
    else:
        raw = n.to_bytes((n.bit_length() + 8) // 8, "big")
        if raw[0] & 0x80:
            raw = b"\x00" + raw
    return _tlv(0x02, raw)


def _der_oid(dotted: str) -> bytes:
    parts = [int(x) for x in dotted.split(".")]
    out = bytearray([parts[0] * 40 + parts[1]])
    for v in parts[2:]:
        chunk = [v & 0x7F]
        v >>= 7
        while v:
            chunk.append((v & 0x7F) | 0x80)
            v >>= 7
        out.extend(reversed(chunk))
    return _tlv(0x06, bytes(out))


def _der_null() -> bytes:
    return b"\x05\x00"


def _der_bool(v: bool) -> bytes:
    return _tlv(0x01, b"\xff" if v else b"\x00")


def _der_octets(data: bytes) -> bytes:
    return _tlv(0x04, data)


def _der_bitstring(data: bytes, unused: int = 0) -> bytes:
    return _tlv(0x03, bytes([unused]) + data)


def _der_utf8(text: str) -> bytes:
    return _tlv(0x0C, text.encode("utf-8"))


def _der_time(dt: datetime.datetime) -> bytes:
    if dt.year < 2050:
        return _tlv(0x17, dt.strftime("%y%m%d%H%M%SZ").encode("ascii"))
    return _tlv(0x18, dt.strftime("%Y%m%d%H%M%SZ").encode("ascii"))


def _der_name(common_name: str) -> bytes:
    # RDNSequence: CN + O
    o = _tlv(0x31, der_seq(_der_oid("2.5.4.10"), _der_utf8("AutoServer AI Portable")))
    cn = _tlv(0x31, der_seq(_der_oid("2.5.4.3"), _der_utf8(common_name)))
    return der_seq(o, cn)


def _ext(oid: str, critical: bool, value: bytes) -> bytes:
    items = [_der_oid(oid)]
    if critical:
        items.append(_der_bool(True))
    items.append(_der_octets(value))
    return der_seq(*items)


_ALG_ECDSA_SHA256 = der_seq(_der_oid("1.2.840.10045.4.3.2"))
_SPKI_ALG = der_seq(_der_oid("1.2.840.10045.2.1"), _der_oid("1.2.840.10045.3.1.7"))


def _spki(pub) -> bytes:
    point = b"\x04" + pub[0].to_bytes(32, "big") + pub[1].to_bytes(32, "big")
    return der_seq(_SPKI_ALG, _der_bitstring(point))


def _san_extension(dns_names, ips) -> bytes:
    names = []
    for name in dns_names:
        names.append(_tlv(0x82, name.encode("ascii")))
    for ip in ips:
        addr = ipaddress.ip_address(str(ip).split("%")[0])
        names.append(_tlv(0x87, addr.packed))
    return der_seq(*names)


def _ski(pub) -> bytes:
    point = b"\x04" + pub[0].to_bytes(32, "big") + pub[1].to_bytes(32, "big")
    return _der_octets(hashlib.sha1(point).digest())


def _certificate(*, subject_cn: str, issuer_cn: str, subject_key, issuer_key,
                 issuer_pub, is_ca: bool, dns_names=(), ips=(), days: int = 397) -> bytes:
    now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
    # Un día de margen hacia atrás por desfases de reloj.
    not_before = now - datetime.timedelta(days=1)
    not_after = now + datetime.timedelta(days=days)
    extensions = []
    if is_ca:
        extensions.append(_ext("2.5.29.19", True, der_seq(_der_bool(True))))
        extensions.append(_ext("2.5.29.15", True, _der_bitstring(b"\x86", 1)))
    else:
        extensions.append(_ext("2.5.29.19", True, der_seq()))
        extensions.append(_ext("2.5.29.15", True, _der_bitstring(b"\x80", 7)))
        extensions.append(_ext("2.5.29.37", False, der_seq(
            _der_oid("1.3.6.1.5.5.7.3.1"), _der_oid("1.3.6.1.5.5.7.3.2"))))
    if dns_names or ips:
        extensions.append(_ext("2.5.29.17", False, _san_extension(dns_names, ips)))
    extensions.append(_ext("2.5.29.14", False, _ski(subject_key[1])))
    extensions.append(_ext("2.5.29.35", False, der_seq(_tlv(0x80, _ski(issuer_pub)[2:]))))
    serial = secrets.randbits(127) | 1
    tbs = der_seq(
        _tlv(0xA0, _der_int(2)),
        _der_int(serial),
        _ALG_ECDSA_SHA256,
        _der_name(issuer_cn),
        der_seq(_der_time(not_before), _der_time(not_after)),
        _der_name(subject_cn),
        _spki(subject_key[1]),
        _tlv(0xA3, der_seq(*extensions)),
    )
    r, s = _sign(issuer_key[0], tbs)
    sig = der_seq(_der_int(r), _der_int(s))
    return der_seq(tbs, _ALG_ECDSA_SHA256, _der_bitstring(sig))


_PEM_WRAP = 64


def pem(label: str, der: bytes) -> str:
    b64 = base64.b64encode(der).decode("ascii")
    lines = [b64[i:i + _PEM_WRAP] for i in range(0, len(b64), _PEM_WRAP)]
    return "-----BEGIN %s-----\n%s\n-----END %s-----\n" % (label, "\n".join(lines), label)


def _pem_key(d: int) -> str:
    # SEC1 ECPrivateKey (RFC 5915) con parámetros de curva y clave pública.
    pub = _mul(d, (GX, GY))
    point = b"\x04" + pub[0].to_bytes(32, "big") + pub[1].to_bytes(32, "big")
    der = der_seq(
        _der_int(1),
        _der_octets(d.to_bytes(32, "big")),
        _tlv(0xA0, _der_oid("1.2.840.10045.3.1.7")),
        _tlv(0xA1, _der_bitstring(point)),
    )
    return pem("EC PRIVATE KEY", der)


def _load_key_pem(text: str) -> int:
    body = "".join(line.strip() for line in text.splitlines() if not line.startswith("-----"))
    der = base64.b64decode(body)
    # ECPrivateKey: SEQUENCE { version INTEGER, privateKey OCTET STRING, ... }
    pos = 0

    def read_tlv(buf, p):
        tag = buf[p]
        p += 1
        n = buf[p]
        p += 1
        if n & 0x80:
            ln = n & 0x7F
            n = int.from_bytes(buf[p:p + ln], "big")
            p += ln
        return tag, buf[p:p + n], p + n

    tag, seq, _ = read_tlv(der, pos)
    q = 0
    _, _, q = read_tlv(seq, q)          # version
    _, key_bytes, q = read_tlv(seq, q)  # privateKey
    return int.from_bytes(key_bytes, "big")


def create_ca(common_name: str = "AutoServer AI Portable CA", days: int = 3650) -> dict:
    key = _keygen()
    der = _certificate(subject_cn=common_name, issuer_cn=common_name, subject_key=key,
                       issuer_key=key, issuer_pub=key[1], is_ca=True, days=days)
    return {"key": _pem_key(key[0]), "cert": pem("CERTIFICATE", der), "key_raw": key[0]}


def create_server_cert(ca_key_pem: str, ca_cert_pem: str, common_name: str,
                       dns_names, ips, days: int = 397) -> dict:
    ca_d = _load_key_pem(ca_key_pem)
    ca_pub = _mul(ca_d, (GX, GY))
    key = _keygen()
    der = _certificate(subject_cn=common_name, issuer_cn="AutoServer AI Portable CA",
                       subject_key=key, issuer_key=(ca_d, ca_pub), issuer_pub=ca_pub,
                       is_ca=False, dns_names=dns_names, ips=ips, days=days)
    return {"key": _pem_key(key[0]), "cert": pem("CERTIFICATE", der)}
