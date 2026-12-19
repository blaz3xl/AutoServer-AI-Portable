"""Catálogo de modelos, cuantizaciones y requisitos.

- Catálogo integrado (catalog/models.json) con packs Basalt y GGUF verificados.
- Cálculo de requisitos (VRAM/RAM/disco) por cuantización.
- Búsqueda en vivo en Hugging Face, GitHub y Google (enlace o API CSE opcional).
"""
from __future__ import annotations

import functools
import json
import math
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

from as_core import CATALOG_DIR, MODEL_DIR, ROOT, STATE, USER_AGENT, read_json, safe_path, save_json

TIERS = [2, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024]


def tier(value: float) -> int:
    for t in TIERS:
        if value <= t:
            return t
    return int(math.ceil(value / 128.0) * 128)


def _round_tier(value: float) -> int:
    return tier(value)


def estimate_gguf(model_type: str, size_bytes: int, quant: str = "", context: int = 32768,
                  shards: list[int] | None = None) -> dict:
    """Estimación transparente de requisitos para un archivo GGUF (llama.cpp).

    - MoE: mayoría de expertos en RAM; VRAM para capas densas/KV y expertos activos.
    - Denso: VRAM = pesos + KV/buffers (~28 % extra); alternativa solo CPU = RAM.
    """
    size_gb = size_bytes / 1e9
    if str(model_type).lower() in ("moe", "moe-hybrid"):
        if size_gb <= 8:
            vram = tier(max(4, size_gb * 0.9 + 1.0))
            ram = tier(size_gb * 1.1 + 6)
        else:
            vram = tier(min(24, max(8, size_gb * 0.4 + 2.0)))
            ram = tier(size_gb * 1.05 + 8)
        return {
            "mode": "moe",
            "min_vram_gb": vram,
            "min_ram_gb": ram,
            "cpu_only_ram_gb": tier(size_gb * 1.15 + 8),
            "disk_gb": int(math.ceil(size_gb * 1.15 + 10)),
            "estimated": True,
        }
    vram = tier(size_gb * 1.28 + 1.0)
    ram = tier(size_gb * 1.15 + 5)
    return {
        "mode": "dense",
        "min_vram_gb": vram,
        "min_ram_gb": tier(max(8, size_gb * 0.35 + 4)),
        "cpu_only_ram_gb": ram,
        "disk_gb": int(math.ceil(size_gb * 1.15 + 6)),
        "estimated": True,
    }


def fmt_gb(n, lang: str = "es") -> str:
    try:
        v = float(n)
    except (TypeError, ValueError):
        return str(n)
    if v >= 100:
        s = f"{v:,.0f}"
    else:
        s = f"{v:,.1f}".rstrip("0").rstrip(".")
    if lang == "es":
        s = s.replace(",", "_").replace(".", ",").replace("_", ".")
    else:
        s = s.replace(",", "")
    return s


@functools.lru_cache(maxsize=1)
def _load_builtin() -> dict:
    data = read_json(CATALOG_DIR / "models.json", None)
    if not isinstance(data, dict):
        data = {"schema": 1, "models": []}
    return data


def reload_catalog() -> None:
    _load_builtin.cache_clear()


def catalog() -> dict:
    return _load_builtin()


def custom_models() -> list[dict]:
    data = read_json(STATE / "custom_packs.json", None)
    if not isinstance(data, dict):
        return []
    return [m for m in data.get("models", []) if isinstance(m, dict)]


def all_models() -> list[dict]:
    builtin = list(catalog().get("models", []))
    ids = {m.get("id") for m in builtin}
    out = builtin + [m for m in custom_models() if m.get("id") not in ids]
    return out


def _file_ok(dest, size, sha256) -> bool:
    try:
        p = Path(dest)
        if not p.is_file():
            return False
        if size and p.stat().st_size != int(size):
            return False
        return True
    except OSError:
        return False


def hf_model_type(repo: str, name: str = "") -> str:
    text = (repo + " " + (name or "")).lower()
    if re.search(r"a\d+(?:\.\d+)?b\b", text) or any(k in text for k in ("moe", "mixtral", "deepseek", "qwen4", "qwen3.6-35b", "qwen3.8-flash", "inkling", "hy4", "ernie", "nemotron", "chonk")):
        return "moe"
    return "dense"


def hf_repo_quants(repo: str, model_type: str | None = None, limit: int = 14) -> dict:
    """Cuantizaciones GGUF de un repo de Hugging Face con sus requisitos."""
    q = quants_from_hf(repo, model_type or hf_model_type(repo), limit=0)
    if limit and len(q) > limit:
        step = max(1, len(q) // limit)
        picked = q[::step][:limit]
        if q[-1] not in picked:
            picked[-1] = q[-1]
        q = picked
    return {"repo": repo, "model_type": model_type or hf_model_type(repo), "quants": q}


def register_custom_pack(repo: str, quant: dict, name: str | None = None) -> dict:
    """Guarda un pack GGUF descubierto en HF como modelo instalable/activable."""
    slug = re.sub(r"[^a-z0-9]+", "-", repo.lower()).strip("-")[:60]
    model_id = "hf-" + slug
    pack_id = "hf-" + quant["id"]
    pack = {
        "id": pack_id,
        "label": quant.get("label") or quant["id"],
        "engine": "llamacpp",
        "format": quant.get("format") or quant.get("label"),
        "source": repo,
        "files": quant.get("files") or [],
        "primary": quant.get("primary") or (quant.get("files") or [{}])[0].get("path"),
        "download_bytes": quant.get("download_bytes") or sum(int(f.get("size") or 0) for f in quant.get("files") or []),
        "requirements": quant.get("requirements") or estimate_gguf(hf_model_type(repo), int(quant.get("download_bytes") or 0)),
        "quant": quant.get("label") or quant.get("id"),
        "custom": True,
    }
    custom = read_json(STATE / "custom_packs.json", None)
    if not isinstance(custom, dict) or not isinstance(custom.get("models"), list):
        custom = {"models": []}
    friendly = name or repo.split("/")[-1]
    model = {"id": model_id, "family": friendly, "name": {"es": friendly, "en": friendly},
             "vendor": repo.split("/")[0] if "/" in repo else "", "license": "",
             "model_type": hf_model_type(repo), "params_b": None, "active_b": None,
             "notes": {"es": f"Pack GGUF de Hugging Face ({repo})", "en": f"GGUF pack from Hugging Face ({repo})"},
             "links": {"huggingface": "https://huggingface.co/" + repo}, "packs": []}
    existing = next((m for m in custom["models"] if m.get("id") == model_id), None)
    if existing is None:
        existing = model
        custom["models"].append(existing)
    packs = [p for p in existing.get("packs", []) if p.get("id") != pack_id]
    packs.append(pack)
    existing["packs"] = packs
    save_json(STATE / "custom_packs.json", custom)
    return existing


def unregister_custom_pack(pack_id: str) -> None:
    custom = read_json(STATE / "custom_packs.json", None)
    if not isinstance(custom, dict) or not isinstance(custom.get("models"), list):
        return
    changed = False
    for m in custom["models"]:
        before = len(m.get("packs", []))
        m["packs"] = [p for p in m.get("packs", []) if p.get("id") != pack_id]
        changed = changed or before != len(m["packs"])
    custom["models"] = [m for m in custom["models"] if m.get("packs")]
    if changed:
        save_json(STATE / "custom_packs.json", custom)


def model_of_pack(pack_id: str):
    for m, p in all_packs():
        if p.get("id") == pack_id:
            return m, p
    return None, None


def all_packs() -> list[tuple[dict, dict]]:
    out = []
    for m in all_models():
        for p in m.get("packs", []):
            out.append((m, p))
    return out


def get_pack(pack_id: str):
    for m, p in all_packs():
        if p.get("id") == pack_id:
            return m, p
    return None, None


def default_pack():
    for m, p in all_packs():
        if p.get("default"):
            return m, p
    packs = all_packs()
    return packs[0] if packs else (None, None)


def hf_url(repo: str, path: str) -> str:
    return "https://huggingface.co/" + repo + "/resolve/main/" + urllib.parse.quote(path)


def pack_files(pack: dict) -> list[dict]:
    """Lista de archivos a descargar: {url, path, size, sha256}."""
    repo = pack.get("source") or ""
    out = []
    for f in pack.get("files", []):
        path = f["path"]
        if f.get("url"):
            url = f["url"]
        elif repo:
            url = hf_url(repo, path)
        else:
            url = ""
        out.append({
            "url": url,
            "path": f.get("local", path),
            "size": f.get("size"),
            "sha256": f.get("sha256"),
        })
    return out


def pack_dir(model: dict, pack: dict) -> Path:
    return MODEL_DIR / model["id"] / pack["id"]


def primary_file(model: dict, pack: dict) -> Path:
    files = pack_files(pack)
    if not files:
        return pack_dir(model, pack)
    primary = pack.get("primary") or files[0]["path"]
    return pack_dir(model, pack) / primary


def installed(model: dict, pack: dict) -> bool:
    files = pack_files(pack)
    if not files:
        return False
    base = pack_dir(model, pack)
    for f in files:
        p = base / f["path"]
        if not p.is_file():
            return False
        if f.get("size") and p.stat().st_size != int(f["size"]):
            return False
    return True


def _reqs(pack: dict) -> dict:
    return pack.get("requirements") or {}


def requirements_text(model: dict, pack: dict, lang: str = "es") -> str:
    """Texto entre paréntesis con lo que necesita y consume cada modelo/cuantización."""
    r = _reqs(pack)
    size_bytes = pack.get("download_bytes")
    if size_bytes is None:
        size_bytes = sum(int(f.get("size") or 0) for f in pack_files(pack))
    size_gb = size_bytes / 1e9
    vram = r.get("min_vram_gb")
    ram = r.get("min_ram_gb")
    gpu = r.get("gpu_short")
    if lang == "en":
        parts = []
        if vram is not None:
            parts.append(f"min. {fmt_gb(vram)} GB VRAM" + (f" {gpu}" if gpu else ""))
        if ram is not None:
            parts.append(f"{fmt_gb(ram)} GB RAM")
        if r.get("mode") == "dense" and r.get("cpu_only_ram_gb"):
            parts.append(f"CPU only: {fmt_gb(r['cpu_only_ram_gb'])} GB RAM")
        text = " + ".join(parts) if parts else "requirements unknown"
        if r.get("estimated"):
            text += " (est.)"
        text += f" · download {fmt_gb(size_gb, 'en')} GB"
        if r.get("disk_gb"):
            text += f" · disk {fmt_gb(r['disk_gb'], 'en')} GB"
        return text
    parts = []
    if vram is not None:
        parts.append(f"mín. {fmt_gb(vram)} GB VRAM" + (f" {gpu}" if gpu else ""))
    if ram is not None:
        parts.append(f"{fmt_gb(ram)} GB RAM")
    if r.get("mode") == "dense" and r.get("cpu_only_ram_gb"):
        parts.append(f"solo CPU: {fmt_gb(r['cpu_only_ram_gb'])} GB RAM")
    text = " + ".join(parts) if parts else "requisitos desconocidos"
    if r.get("estimated"):
        text += " (est.)"
    text += f" · descarga {fmt_gb(size_gb)} GB"
    if r.get("disk_gb"):
        text += f" · disco {fmt_gb(r['disk_gb'])} GB"
    return text


def display_name(model: dict, pack: dict) -> str:
    return f"{model.get('family') or model['name']} · {pack.get('label')}"


def line_with_requirements(model: dict, pack: dict, lang: str = "es") -> str:
    return f"{display_name(model, pack)} ({requirements_text(model, pack, lang)})"


def pack_engine(pack: dict) -> str:
    return (pack.get("engine") or "basalt").lower()


def language_pick(obj, lang: str, default: str = "") -> str:
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        return obj.get(lang) or obj.get("es") or obj.get("en") or default
    return default


# ---------------------------------------------------------------------------
# Hugging Face: descubrimiento de cuantizaciones GGUF
# ---------------------------------------------------------------------------
def _http_json(url: str, timeout: int = 20):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


_QUANT_BAD = re.compile(r"(?i)(mmproj|projector|^BF16|^F16|^F32|^FP16|imatrix|mtp|dspark|^MTP/)")


def quants_from_hf(repo: str, model_type: str = "moe", limit: int = 14) -> list[dict]:
    """Lee las cuantizaciones GGUF de un repo de Hugging Face y calcula requisitos."""
    data = _http_json("https://huggingface.co/api/models/" + urllib.parse.quote(repo, safe="/") + "?blobs=true")
    siblings = data.get("siblings") or []
    groups: dict[str, dict] = {}
    for s in siblings:
        name = s.get("rfilename") or ""
        if not name.lower().endswith(".gguf"):
            continue
        size = int(s.get("size") or 0)
        if size < 100_000_000:
            continue
        base = name.split("/")[-1]
        if _QUANT_BAD.search(name) or _QUANT_BAD.search(base):
            continue
        # agrupar shards: ...-00001-of-00003.gguf
        m = re.match(r"^(.*)-(\d{5})-of-(\d{5})\.gguf$", name, re.I)
        folder = name.rsplit("/", 1)[0] if "/" in name else ""
        if m:
            label = m.group(1)
            key = label
        else:
            label = name[len(folder) + 1:] if folder else name
            key = name
        g = groups.setdefault(key, {"label": label, "folder": folder, "files": [], "total": 0})
        g["files"].append({
            "path": name,
            "size": size,
            "sha256": ((s.get("lfs") or {}).get("sha256") or None),
        })
        g["total"] += size
    quants = []
    for key, g in groups.items():
        g["files"].sort(key=lambda x: x["path"])
        qname = g["label"]
        if g["folder"] and qname.startswith(g["folder"] + "/"):
            qname = qname[len(g["folder"]) + 1:]
        qname = re.sub(r"\.gguf$", "", qname, flags=re.I)
        qname = re.sub(r"[-_]?(000\d\d[-_]of[-_]\d{5})$", "", qname)
        # nombre corto de la cuantización (Q4_K_M, UD-Q4_K_XL, MXFP4_MOE, IQ4_XS...)
        short = qname
        short = re.sub(r"(?i)\.?(gguf)$", "", short)
        short = re.sub(r"(?i)^(.*?)(UD-[A-Z0-9_]+|IQ\d[_A-Z0-9]*|Q\d[_A-Z0-9]*|MXFP\d[_A-Z]*|BF16|F16)$", r"\2", short)
        short = short or qname
        est = estimate_gguf(model_type, g["total"], qname)
        quants.append({
            "id": re.sub(r"[^a-z0-9]+", "-", short.lower()).strip("-"),
            "label": short,
            "engine": "llamacpp",
            "format": short,
            "source": repo,
            "files": g["files"],
            "primary": g["files"][0]["path"],
            "download_bytes": g["total"],
            "requirements": est,
            "quant": short,
        })
    quants.sort(key=lambda x: x["download_bytes"])
    if limit and len(quants) > limit:
        # conservar una selección representativa por tamaño
        step = max(1, len(quants) // limit)
        picked = quants[::step][:limit]
        if quants[-1] not in picked:
            picked[-1] = quants[-1]
        quants = picked
    return quants


# ---------------------------------------------------------------------------
# Búsqueda en vivo: Hugging Face, GitHub y Google
# ---------------------------------------------------------------------------
def search_hf(query: str, limit: int = 12) -> list[dict]:
    q = urllib.parse.quote(query)
    url = (f"https://huggingface.co/api/models?search={q}&sort=downloads&direction=-1&limit={int(limit)}"
           "&full=false")
    data = _http_json(url)
    out = []
    for m in data or []:
        tags = m.get("tags") or []
        repo = m.get("id") or ""
        out.append({
            "source": "huggingface",
            "id": repo,
            "name": repo,
            "url": "https://huggingface.co/" + repo,
            "downloads": m.get("downloads"),
            "likes": m.get("likes"),
            "updated": m.get("lastModified"),
            "formats": [t for t in tags if t.lower() in ("gguf", "basalt", "safetensors", "mlx") or t.lower().startswith("license:")][:5],
            "is_gguf": "gguf" in [t.lower() for t in tags],
            "is_basalt": "basalt" in [t.lower() for t in tags],
        })
    return out


def search_github(query: str, limit: int = 8) -> list[dict]:
    q = urllib.parse.quote(query + " in:name,description,readme")
    url = f"https://api.github.com/search/repositories?q={q}&sort=stars&order=desc&per_page={int(limit)}"
    data = _http_json(url, timeout=20)
    out = []
    for r in (data or {}).get("items", []):
        out.append({
            "source": "github",
            "id": r.get("full_name"),
            "name": r.get("full_name"),
            "url": r.get("html_url"),
            "description": r.get("description"),
            "stars": r.get("stargazers_count"),
            "updated": r.get("pushed_at"),
        })
    return out


def search_google(query: str, lang: str = "es") -> list[dict]:
    """Google: usa Custom Search JSON API si hay GOOGLE_CSE_KEY/GOOGLE_CSE_CX;
    si no, devuelve enlaces directos de búsqueda para abrir en el navegador."""
    key = os.environ.get("GOOGLE_CSE_KEY") or os.environ.get("GOOGLE_API_KEY")
    cx = os.environ.get("GOOGLE_CSE_CX") or os.environ.get("GOOGLE_CX")
    q = urllib.parse.quote_plus(query)
    link = f"https://www.google.com/search?q={q}&hl={lang}"
    results = []
    if key and cx:
        try:
            url = ("https://www.googleapis.com/customsearch/v1?" + urllib.parse.urlencode(
                {"key": key, "cx": cx, "q": query, "num": 8, "hl": lang}))
            data = _http_json(url, timeout=15)
            for it in data.get("items", []):
                results.append({
                    "source": "google", "id": it.get("link"), "name": it.get("title"),
                    "url": it.get("link"), "description": it.get("snippet"),
                })
        except Exception:
            results = []
    return results or [{
        "source": "google",
        "id": "google-link",
        "name": query,
        "url": link,
        "description": ("Abrir búsqueda en Google" if lang == "es" else "Open Google search"),
        "link_only": True,
    }]


def search_all(query: str, sources: list[str] | None = None, lang: str = "es") -> dict:
    sources = sources or ["huggingface", "github", "google"]
    out = {"query": query, "huggingface": [], "github": [], "google": [], "errors": {}}
    if "huggingface" in sources:
        try:
            out["huggingface"] = search_hf(query)
        except Exception as e:
            out["errors"]["huggingface"] = str(e)[:200]
    if "github" in sources:
        try:
            out["github"] = search_github(query)
        except Exception as e:
            out["errors"]["github"] = str(e)[:200]
    if "google" in sources:
        try:
            out["google"] = search_google(query, lang)
        except Exception as e:
            out["errors"]["google"] = str(e)[:200]
    return out


def catalog_search(query: str, lang: str = "es") -> list[dict]:
    """Filtra el catálogo integrado por texto libre."""
    q = (query or "").strip().lower()
    out = []
    for m, p in all_packs():
        hay = " ".join(str(x) for x in [m.get("id"), m.get("family"), m.get("name"), p.get("label"),
                                        p.get("format"), p.get("engine"), m.get("vendor")]).lower()
        if not q or all(tok in hay for tok in q.split()):
            out.append({
                "model_id": m["id"], "pack_id": p["id"],
                "name": display_name(m, p),
                "requirements": requirements_text(m, p, lang),
                "engine": pack_engine(p),
                "installed": installed(m, p),
                "default": bool(p.get("default")),
            })
    return out
