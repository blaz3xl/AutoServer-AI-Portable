"""Genera catalog/models.json (catálogo integrado de modelos y cuantizaciones).

Uso:
    python3 tools/build_catalog.py            # consulta Hugging Face en vivo
    python3 tools/build_catalog.py --offline  # usa datos ya descargados si existen

Para cada modelo se guardan sus packs (Basalt o GGUF) con archivos, tamaños,
SHA-256 y requisitos orientativos (VRAM, RAM, disco, descarga). Los requisitos
GGUF se estiman con catalog.estimate_gguf; los de Basalt salen de las fichas
oficiales de cada pack.
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import catalog  # noqa: E402

USER_AGENT = "AutoServer-AI-Catalog/1.0"
DUMP_BASALT = Path(os.environ.get("HF_BASALT_DUMP", "/tmp/hf_basalt.json"))
DUMP_GGUF = Path(os.environ.get("HF_GGUF_DUMP", "/tmp/hf_gguf.json"))


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------
def hf_repo_files(repo: str, offline: bool, dump: Path | None = None) -> list[dict]:
    if dump is not None and dump.is_file():
        data = json.loads(dump.read_text(encoding="utf-8"))
        if repo in data:
            return data[repo]["files"]
    if offline:
        raise RuntimeError("sin datos offline para " + repo)
    url = "https://huggingface.co/api/models/" + urllib.parse.quote(repo, safe="/") + "?blobs=true"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.loads(r.read().decode("utf-8"))
    out = []
    for s in d.get("siblings", []):
        out.append({"path": s.get("rfilename"), "size": s.get("size"),
                    "sha256": ((s.get("lfs") or {}).get("sha256") or None)})
    return out


def file_entry(repo: str, path: str, offline: bool = True, dump: Path | None = None,
               all_files: list[dict] | None = None) -> dict:
    files = all_files if all_files is not None else hf_repo_files(repo, offline, dump)
    for f in files:
        if f.get("path") == path:
            return {"path": path, "size": int(f.get("size") or 0), "sha256": f.get("sha256")}
    raise RuntimeError(f"{path} no está en {repo}")


def disk_for(size_bytes: int) -> int:
    return int(math.ceil(size_bytes / 1e9 * 1.1 + 8))


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


# ---------------------------------------------------------------------------
# Definición de familias y packs Basalt (requisitos según fichas oficiales)
# ---------------------------------------------------------------------------
def R(vram, ram, gpu="NVIDIA Blackwell (sm_120)", disk=None, cpu_only=None):
    r = {"min_vram_gb": vram, "min_ram_gb": ram, "gpu_short": gpu}
    if disk:
        r["disk_gb"] = disk
    if cpu_only:
        r["cpu_only_ram_gb"] = cpu_only
    return r


BASALT = [
    {
        "id": "qwen4-35b-a3b", "family": "Qwen4-35B-A3B", "vendor": "Alibaba · Qwen", "license": "Apache-2.0",
        "model_type": "moe", "params_b": 35, "active_b": 3, "repo": "jesdga/Qwen4-35B-A3B-Basalt",
        "notes": {"es": "Modelo estrella por defecto: MoE de 35B con 3B activos y borrador DFlash 2. Máxima velocidad y calidad en NVIDIA Blackwell.",
                  "en": "Default flagship: 35B MoE with 3B active and DFlash 2 drafter. Top speed and quality on NVIDIA Blackwell."},
        "links": {"huggingface": "https://huggingface.co/jesdga/Qwen4-35B-A3B-Basalt",
                  "github": "https://github.com/jesdga95/basalt"},
        "packs": [
            {"id": "nvfp4-basalt", "label": "NVFP4 · Basalt (recomendado)", "file": "Qwen4-35B-A3B-NVFP4.basalt",
             "default": True, "req": R(12, 32, disk=45),
             "basalt": {"uses_verified_profile": True,
                        "engine": {"kv": "int8", "drafter": "dflash2", "spec": 6, "ple-io": "direct",
                                   "vram-reserve-mib": 832, "ram-reserve-mib": 3072},
                        "model_options": {"vision": "off", "reasoning-effort": "high"}}},
            {"id": "mxfp8-basalt", "label": "MXFP8 · Basalt (máxima calidad)", "file": "Qwen4-35B-A3B-MXFP8.basalt",
             "req": R(24, 64),
             "basalt": {"context": 32768, "output": 8192,
                        "engine": {"kv": "int8", "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 3072},
                        "model_options": {"vision": "off", "reasoning-effort": "high"}}},
            {"id": "abliterated-nvfp4-basalt", "label": "NVFP4 · Basalt · abliterated (sin censura)",
             "repo": "SC117/Qwen4-35B-A3B-abliterated-Basalt", "file": "Qwen4-35B-A3B-abliterated-NVFP4.basalt",
             "req": R(12, 32, disk=45),
             "basalt": {"uses_verified_profile": True,
                        "engine": {"kv": "int8", "drafter": "dflash2", "spec": 6, "ple-io": "direct",
                                   "vram-reserve-mib": 832, "ram-reserve-mib": 3072},
                        "model_options": {"vision": "off", "reasoning-effort": "high"}}},
        ],
    },
    {
        "id": "qwen3.8-flash-next", "family": "Qwen3.8-Flash-Next", "vendor": "Alibaba · Qwen", "license": "Qwen (other)",
        "model_type": "moe", "params_b": None, "active_b": None, "repo": "jesdga/Qwen3.8-Flash-Next-Basalt",
        "notes": {"es": "Modelo gigante de contexto largo (MoE). Necesita mucha RAM; los packs pequeños caben en 8 GB de VRAM.",
                  "en": "Giant long-context MoE model. Needs lots of RAM; small packs fit in 8 GB of VRAM."},
        "links": {"huggingface": "https://huggingface.co/jesdga/Qwen3.8-Flash-Next-Basalt",
                  "github": "https://github.com/jesdga95/basalt"},
        "packs": [],
        "basalt_auto": {"repo": "jesdga/Qwen3.8-Flash-Next-Basalt", "prefix": "Qwen3.8-FN-",
                        "engine": {"kv": "int8", "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 3072},
                        "context": 32768, "output": 8192, "vram": 8,
                        "info": {
                            "NVFP4-DQ6_K": "NVFP4-DQ6_K · Basalt (recomendado)",
                            "NVFP4-DQ8": "NVFP4-DQ8 · Basalt",
                        },
                        "ram": lambda gb: 64 if gb <= 80 else (96 if gb <= 140 else (128 if gb <= 180 else 192))},
    },
    {
        "id": "deepseek-v4.1-flash", "family": "DeepSeek-V4.1-Flash", "vendor": "DeepSeek", "license": "MIT",
        "model_type": "moe", "params_b": None, "active_b": None, "repo": "jesdga/DeepSeek-V4.1-Flash-1017-Basalt",
        "notes": {"es": "Modelo frontera de razonamiento (MoE) con borrador DSpark. Pensado para equipos con 128 GB de RAM o más.",
                  "en": "Frontier reasoning MoE model with DSpark drafter. Intended for machines with 128 GB of RAM or more."},
        "links": {"huggingface": "https://huggingface.co/jesdga/DeepSeek-V4.1-Flash-1017-Basalt",
                  "github": "https://github.com/jesdga95/basalt"},
        "packs": [
            {"id": "ds1017-ud-iq1_m-basalt", "label": "UD-IQ1_M · 1017 · Basalt (recomendado)",
             "repo": "jesdga/DeepSeek-V4.1-Flash-1017-Basalt", "file": "DeepSeek-V4.1-Flash-1017-UD-IQ1_M.basalt",
             "req": R(8, 128), "basalt": {"context": 32768, "output": 8192,
                                        "engine": {"kv": "fp8", "spec": 6, "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 4096},
                                        "model_options": {"vision": "off", "reasoning-effort": "high"}}},
            {"id": "ds1017-ud-iq2_xxs-basalt", "label": "UD-IQ2_XXS · 1017 · Basalt",
             "repo": "jesdga/DeepSeek-V4.1-Flash-1017-Basalt", "file": "DeepSeek-V4.1-Flash-1017-UD-IQ2_XXS.basalt",
             "req": R(8, 192), "basalt": {"context": 32768, "output": 8192,
                                        "engine": {"kv": "fp8", "spec": 6, "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 4096},
                                        "model_options": {"vision": "off", "reasoning-effort": "high"}}},
            {"id": "ds1214-ud-iq1_m-basalt", "label": "UD-IQ1_M · 1214 · Basalt",
             "repo": "jesdga/DeepSeek-V4.1-Flash-1214-Basalt", "file": "DeepSeek-V4.1-Flash-1214-UD-IQ1_M.basalt",
             "req": R(8, 192), "basalt": {"context": 32768, "output": 8192,
                                        "engine": {"kv": "fp8", "spec": 6, "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 4096},
                                        "model_options": {"vision": "off", "reasoning-effort": "high"}}},
            {"id": "ds1017-nvfp4-basalt", "label": "NVFP4 · 1017 · Basalt (máxima calidad)",
             "repo": "jesdga/DeepSeek-V4.1-Flash-1017-Basalt", "file": "DeepSeek-V4.1-Flash-1017-NVFP4.basalt",
             "req": R(8, 384), "basalt": {"context": 32768, "output": 8192,
                                         "engine": {"kv": "fp8", "spec": 6, "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 4096},
                                         "model_options": {"vision": "off", "reasoning-effort": "high"}}},
            {"id": "ds1214-parts-basalt", "label": "BF16 nativo (2 partes) · 1214 · Basalt",
             "repo": "jesdga/DeepSeek-V4.1-Flash-1214-Basalt",
             "files": ["DeepSeek-V4.1-Flash-1214-01.basalt", "DeepSeek-V4.1-Flash-1214-02.basalt"],
             "primary": "DeepSeek-V4.1-Flash-1214-01.basalt", "req": R(8, 448, disk=600),
             "basalt": {"context": 32768, "output": 8192,
                        "engine": {"kv": "fp8", "spec": 6, "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 4096},
                        "model_options": {"vision": "off", "reasoning-effort": "high"}}},
        ],
    },
    {
        "id": "hy4-flash", "family": "Hy4-flash", "vendor": "Tencent · Hunyuan", "license": "Tencent Hy License 1.0",
        "model_type": "moe", "params_b": None, "active_b": None, "repo": "jesdga/Hy4-flash-Basalt",
        "notes": {"es": "MoE enorme de Tencent con visión y borrador DFly2. Requiere 96–128 GB de RAM; la GPU solo pone pesos densos y caché.",
                  "en": "Huge Tencent MoE with vision and DFly2 drafter. Requires 96–128 GB RAM; the GPU only holds dense weights and cache."},
        "links": {"huggingface": "https://huggingface.co/jesdga/Hy4-flash-Basalt",
                  "github": "https://github.com/jesdga95/basalt"},
        "packs": [
            {"id": "nvfp4-basalt", "label": "NVFP4 · Basalt (recomendado)", "file": "Hy4-flash-NVFP4.basalt",
             "req": R(8, 128, disk=185), "basalt": {"context": 32768, "output": 8192,
                                                   "engine": {"kv": "fp8", "spec": 6, "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 4096},
                                                   "model_options": {"reasoning-effort": "high"}}},
            {"id": "hybrid-q4-q3-basalt", "label": "Hybrid 25L-Q4_K/16L-Q3_K · Basalt",
             "repo": "florian862-art/Hy4-flash-Hybrid-Q4_K-Q3_K-Basalt",
             "file": "Hy4-flash-Hybrid-25L-Q4_K-16L-Q3_K.basalt",
             "req": R(8, 96), "basalt": {"context": 32768, "output": 8192,
                                        "engine": {"kv": "fp8", "spec": 6, "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 4096},
                                        "model_options": {"reasoning-effort": "high"}}},
            {"id": "stq-4.0bpw-basalt", "label": "STQ 4.0 bpw · Basalt",
             "repo": "florian862-art/Hy4-flash-STQ-Basalt", "file": "Hy4-Flash-STQ-4.000bpw-FullLDLQ.basalt",
             "req": R(8, 96), "basalt": {"context": 32768, "output": 8192,
                                        "engine": {"kv": "fp8", "spec": 6, "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 4096},
                                        "model_options": {"reasoning-effort": "high"}}},
        ],
    },
    {
        "id": "qwen3.8-27b", "family": "Qwen3.8-27B", "vendor": "Alibaba · Qwen", "license": "Apache-2.0",
        "model_type": "dense", "params_b": 27, "active_b": 27, "repo": "jesdga/Qwen3.8-27B-Basalt",
        "notes": {"es": "Modelo denso de 27B con cuantización NVFP4 QUASAR y borrador DFlash 2. Cabe entero en una GPU de 16 GB.",
                  "en": "27B dense model with QUASAR NVFP4 quantization and DFlash 2 drafter. Fits entirely in a 16 GB GPU."},
        "links": {"huggingface": "https://huggingface.co/jesdga/Qwen3.8-27B-Basalt",
                  "github": "https://github.com/jesdga95/basalt"},
        "packs": [
            {"id": "quasar-nvfp4-basalt", "label": "QUASAR-NVFP4 · Basalt (recomendado)",
             "file": "Qwen3.8-27B-QUASAR-NVFP4.basalt", "req": R(16, 16, disk=30),
             "basalt": {"context": 32768, "output": 8192,
                        "engine": {"kv": "int8", "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 3072},
                        "model_options": {"reasoning-effort": "high"}}},
        ],
    },
    {
        "id": "qwen3.6-35b-a3b", "family": "Qwen3.6-35B-A3B", "vendor": "Alibaba · Qwen", "license": "Apache-2.0",
        "model_type": "moe", "params_b": 35, "active_b": 3, "repo": "jesdga/Qwen3.6-35B-A3B-Basalt",
        "notes": {"es": "Generación anterior a Qwen4: MoE de 35B con 3B activos, también muy rápido en Blackwell.",
                  "en": "Predecessor of Qwen4: 35B MoE with 3B active, also very fast on Blackwell."},
        "links": {"huggingface": "https://huggingface.co/jesdga/Qwen3.6-35B-A3B-Basalt",
                  "github": "https://github.com/jesdga95/basalt"},
        "packs": [
            {"id": "nvfp4-basalt", "label": "NVFP4 · Basalt (recomendado)",
             "file": "Qwen3.6-35B-A3B-NVFP4.basalt", "req": R(12, 32),
             "basalt": {"context": 32768, "output": 8192,
                        "engine": {"kv": "int8", "spec": 8, "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 3072},
                        "model_options": {"reasoning-effort": "high"}}},
        ],
    },
    {
        "id": "inkling-2-mini", "family": "Inkling-2-Mini", "vendor": "Inkling", "license": "Apache-2.0",
        "model_type": "moe", "params_b": None, "active_b": None, "repo": "jesdga/Inkling-2-Mini-Basalt",
        "notes": {"es": "MoE compacto con borrador DSpark; los expertos que no caben en la GPU se reparten en RAM.",
                  "en": "Compact MoE with DSpark drafter; experts that do not fit on the GPU spill into RAM."},
        "links": {"huggingface": "https://huggingface.co/jesdga/Inkling-2-Mini-Basalt",
                  "github": "https://github.com/jesdga95/basalt"},
        "packs": [
            {"id": "nvfp4-mx8-basalt", "label": "NVFP4-MX8 · Basalt (recomendado)",
             "file": "Inkling-2-Mini-NVFP4-MX8.basalt", "req": R(12, 48, disk=33),
             "basalt": {"context": 32768, "output": 8192,
                        "engine": {"kv": "int8", "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 3072},
                        "model_options": {"reasoning-effort": "high"}}},
        ],
    },
    {
        "id": "gemma-4-12b", "family": "Gemma 4 · 12B", "vendor": "Google · Gemma", "license": "Gemma Terms of Use",
        "model_type": "dense", "params_b": 12, "active_b": 12, "repo": "jesdga/Gemma-4-Basalt",
        "notes": {"es": "Modelo denso ligero de Google, ágil en GPU de 16 GB y con buena calidad multilingüe.",
                  "en": "Lightweight Google dense model, nimble on a 16 GB GPU with solid multilingual quality."},
        "links": {"huggingface": "https://huggingface.co/jesdga/Gemma-4-Basalt",
                  "github": "https://github.com/jesdga95/basalt"},
        "packs": [
            {"id": "f8-basalt", "label": "F8 · Basalt (recomendado)", "file": "Gemma-4-12B-it-F8.basalt",
             "req": R(16, 16, disk=27), "basalt": {"context": 32768, "output": 8192,
                                                  "engine": {"ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 3072}}},
        ],
    },
    {
        "id": "gemma-4-26b-a4b", "family": "Gemma 4 · 26B-A4B", "vendor": "Google · Gemma", "license": "Gemma Terms of Use",
        "model_type": "moe", "params_b": 26, "active_b": 4, "repo": "jesdga/Gemma-4-Basalt",
        "notes": {"es": "MoE de Google con 4B activos: rápido y con visión; los expertos que sobran van a RAM.",
                  "en": "Google MoE with 4B active: fast and multimodal; extra experts spill into RAM."},
        "links": {"huggingface": "https://huggingface.co/jesdga/Gemma-4-Basalt",
                  "github": "https://github.com/jesdga95/basalt"},
        "packs": [
            {"id": "nvfp4-f8-basalt", "label": "NVFP4-F8 · Basalt (recomendado)",
             "file": "Gemma-4-26B-A4B-it-NVFP4-F8.basalt", "req": R(16, 32, disk=32),
             "basalt": {"context": 32768, "output": 8192,
                        "engine": {"ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 3072}}},
        ],
    },
    {
        "id": "gemma-4-31b", "family": "Gemma 4 · 31B", "vendor": "Google · Gemma", "license": "Gemma Terms of Use",
        "model_type": "dense", "params_b": 31, "active_b": 31, "repo": "jesdga/Gemma-4-Basalt",
        "notes": {"es": "El Gemma 4 denso más grande: necesita una GPU de 24 GB o más.",
                  "en": "The largest dense Gemma 4: needs a 24 GB GPU or better."},
        "links": {"huggingface": "https://huggingface.co/jesdga/Gemma-4-Basalt",
                  "github": "https://github.com/jesdga95/basalt"},
        "packs": [
            {"id": "nvfp4-f8-basalt", "label": "NVFP4-F8 · Basalt (recomendado)",
             "file": "Gemma-4-31B-it-NVFP4-F8.basalt", "req": R(24, 32, disk=41),
             "basalt": {"context": 32768, "output": 8192,
                        "engine": {"ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 3072}}},
        ],
    },
    {
        "id": "mistral-5-nano", "family": "Mistral-5-Nano", "vendor": "Mistral AI", "license": "Mistral / other",
        "model_type": "dense", "params_b": None, "active_b": None, "repo": "jesdga/Mistral-5-Nano-Basalt",
        "notes": {"es": "Modelo Mistral con pesos MXFP4; buena alternativa europea con 12 GB de VRAM y 64 GB de RAM.",
                  "en": "Mistral model with MXFP4 weights; a solid European alternative with 12 GB VRAM and 64 GB RAM."},
        "links": {"huggingface": "https://huggingface.co/jesdga/Mistral-5-Nano-Basalt",
                  "github": "https://github.com/jesdga95/basalt"},
        "packs": [
            {"id": "mxfp4-basalt", "label": "MXFP4 · Basalt (recomendado)",
             "file": "Mistral-5-Nano-Preview-MXFP4.basalt", "req": R(12, 64, disk=70),
             "basalt": {"context": 32768, "output": 8192,
                        "engine": {"ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 3072}}},
        ],
    },
    {
        "id": "ernie-5.5-flash", "family": "ERNIE-5.5-Flash", "vendor": "Baidu · ERNIE", "license": "Apache-2.0",
        "model_type": "moe", "params_b": None, "active_b": None, "repo": "florian862-art/ERNIE-5.5-Flash-Preview-Basalt",
        "notes": {"es": "MoE grande de Baidu con borrador DSpark; pensado para 192 GB de RAM y GPU de 16 GB.",
                  "en": "Large Baidu MoE with DSpark drafter; designed for 192 GB RAM and a 16 GB GPU."},
        "links": {"huggingface": "https://huggingface.co/florian862-art/ERNIE-5.5-Flash-Preview-Basalt",
                  "github": "https://github.com/jesdga95/basalt"},
        "packs": [
            {"id": "mxfp4-basalt", "label": "MXFP4 · Basalt (recomendado)",
             "file": "ERNIE-5.5-Flash-Preview-MXFP4.basalt", "req": R(16, 192, disk=195),
             "basalt": {"context": 32768, "output": 8192,
                        "engine": {"kv": "fp8", "spec": 8, "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 4096}}},
        ],
    },
]

# Packs STQ de Qwen4 (comunidad, florian862-art)
QWEN4_STQ = [
    ("stq-4.0bpw-basalt", "STQ 4.0 bpw (24 GB) · Basalt", "Qwen4-35B-A3B-STQ-4.000bpw-24GB.basalt", 24, 131072, None),
    ("stq-3.0bpw-basalt", "STQ 3.0 bpw (16 GB) · Basalt", "Qwen4-35B-A3B-STQ-3.000bpw-16GB.basalt", 16, 131072, None),
    ("stq-2.75bpw-basalt", "STQ 2.75 bpw (12 GB) · Basalt", "Qwen4-35B-A3B-STQ-2.750bpw-12GB.basalt", 12, 131072, None),
    ("stq-2.5bpw-basalt", "STQ 2.5 bpw (8 GB) · Basalt", "Qwen4-35B-A3B-STQ-2.500bpw-8GB.basalt", 8, 32768, "mtp"),
    ("stq-2.0bpw-basalt", "STQ 2.0 bpw (6-8 GB) · Basalt", "Qwen4-35B-A3B-STQ-2.000bpw-6GB-8GB.basalt", 6, 32768, "mtp"),
]
STQ_REPO = "florian862-art/Qwen4-35B-A3B-STQ-Basalt"

# Repos GGUF (llama.cpp) que se incorporan al catálogo integrado
GGUF_REPOS = [
    ("qwen4-35b-a3b", "unsloth/Qwen4-35B-A3B-GGUF", "moe"),
    ("qwen4-35b-a3b", "SC117/Qwen4-35B-A3B-abliterated-UD-GGUF", "moe"),
    ("qwen3.8-flash-next", "unsloth/Qwen3.8-Flash-Next-GGUF", "moe"),
    ("deepseek-v4.1-flash", "unsloth/DeepSeek-V4.1-Flash-1214-GGUF", "moe"),
    ("hy4-flash", "unsloth/Hy4-flash-GGUF", "moe"),
    ("qwen3.8-27b", "unsloth/Qwen3.8-27B-GGUF", "dense"),
    ("qwen3.6-35b-a3b", "unsloth/Qwen3.6-35B-A3B-GGUF", "moe"),
    ("inkling-2-mini", "unsloth/Inkling-2-Mini-GGUF", "moe"),
    ("gemma-4-12b", "unsloth/gemma-4-12b-it-GGUF", "dense"),
    ("gemma-4-26b-a4b", "unsloth/gemma-4-26B-A4B-it-GGUF", "moe"),
    ("gemma-4-31b", "unsloth/gemma-4-31B-it-GGUF", "dense"),
    ("mistral-5-nano", "unsloth/Mistral-5-Nano-GGUF", "dense"),
    ("ernie-5.5-flash", "unsloth/ERNIE-5.5-Flash-GGUF", "moe"),
]

GGUF_ONLY_FAMILIES = [
    {"id": "gemma-4-e4b", "family": "Gemma 4 · E4B", "vendor": "Google · Gemma", "license": "Gemma Terms of Use",
     "model_type": "dense", "params_b": 4, "active_b": 4, "repo": "unsloth/gemma-4-E4B-it-GGUF",
     "notes": {"es": "Gemma 4 pequeño para equipos modestos o solo CPU.",
               "en": "Small Gemma 4 for modest machines or CPU-only."},
     "links": {"huggingface": "https://huggingface.co/unsloth/gemma-4-E4B-it-GGUF"}, "packs": []},
    {"id": "qwen3.5-9b", "family": "Qwen3.5-9B", "vendor": "Alibaba · Qwen", "license": "Apache-2.0",
     "model_type": "dense", "params_b": 9, "active_b": 9, "repo": "unsloth/Qwen3.5-9B-GGUF",
     "notes": {"es": "Modelo denso de 9B: funciona bien en GPU de 8 GB y también solo con CPU.",
               "en": "9B dense model: runs well on 8 GB GPUs and also CPU-only."},
     "links": {"huggingface": "https://huggingface.co/unsloth/Qwen3.5-9B-GGUF"}, "packs": []},
    {"id": "qwen3.5-4b", "family": "Qwen3.5-4B", "vendor": "Alibaba · Qwen", "license": "Apache-2.0",
     "model_type": "dense", "params_b": 4, "active_b": 4, "repo": "unsloth/Qwen3.5-4B-GGUF",
     "notes": {"es": "Modelo ligero de 4B para portátiles sin GPU dedicada.",
               "en": "Lightweight 4B model for laptops without a dedicated GPU."},
     "links": {"huggingface": "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF"}, "packs": []},
    {"id": "ornith-1.5-9b", "family": "Ornith-1.5-9B", "vendor": "Ornith AI", "license": "Ver repositorio",
     "model_type": "dense", "params_b": 9, "active_b": 9, "repo": "ornith-ai/Ornith-1.5-9B-GGUF",
     "notes": {"es": "Modelo de 9B en GGUF, alternativa ligera para GPU de 8 GB o CPU.",
               "en": "9B GGUF model, a light alternative for 8 GB GPUs or CPU."},
     "links": {"huggingface": "https://huggingface.co/ornith-ai/Ornith-1.5-9B-GGUF"}, "packs": []},
]


# ---------------------------------------------------------------------------
# Construcción
# ---------------------------------------------------------------------------
def pick_gguf_quants(quants: list[dict], max_n: int = 7) -> list[dict]:
    """Selecciona cuantizaciones representativas (de la más pequeña a la mayor)."""
    if len(quants) <= max_n:
        return quants
    picked = {0: quants[0], len(quants) - 1: quants[-1]}
    preferred = ["UD-Q2_K_XL", "UD-IQ3_XXS", "UD-Q3_K_XL", "UD-Q4_K_M", "UD-Q4_K_XL", "Q4_K_M",
                 "UD-Q5_K_M", "UD-Q5_K_XL", "Q5_K_M", "MXFP4_MOE", "UD-Q6_K_XL", "Q6_K"]
    sizes = [max(q["download_bytes"], 1) for q in quants]
    for label in preferred:
        if len(picked) >= max_n:
            break
        cand = [i for i, q in enumerate(quants) if q["label"] == label and i not in picked]
        if not cand:
            continue
        i = cand[0]
        if any(abs(sizes[i] - sizes[j]) / max(sizes[i], sizes[j]) < 0.09 for j in picked):
            continue
        picked[i] = quants[i]
    # huecos restantes: elegir el más alejado en tamaño de los ya elegidos
    while len(picked) < max_n:
        best_i, best_d = None, -1
        for i in range(len(quants)):
            if i in picked:
                continue
            d = min(abs(math.log(sizes[i] / sizes[j])) for j in picked)
            if d > best_d:
                best_i, best_d = i, d
        if best_i is None:
            break
        picked[best_i] = quants[best_i]
    return [picked[i] for i in sorted(picked)]


def add_basalt(models_by_id: dict, offline: bool) -> None:
    basalt_dump = DUMP_BASALT if DUMP_BASALT.is_file() else None
    for spec in BASALT:
        model = models_by_id.get(spec["id"])
        if model is None:
            model = {k: spec[k] for k in ("id", "family", "vendor", "license", "model_type", "params_b",
                                          "active_b", "notes", "links")}
            model["packs"] = []
            models_by_id[spec["id"]] = model
        model["links"] = dict(model.get("links", {}), **spec.get("links", {}))
        # packs manuales
        for p in spec.get("packs", []):
            repo = p.get("repo") or spec["repo"]
            files = hf_repo_files(repo, offline, basalt_dump)
            names = p.get("files") or [p["file"]]
            ents = [file_entry(repo, n, offline, all_files=files) for n in names]
            total = sum(e["size"] for e in ents)
            req = dict(p["req"])
            req.setdefault("disk_gb", disk_for(total))
            req["mode"] = "moe" if spec["model_type"] == "moe" else "dense"
            pack = {
                "id": p["id"], "label": p["label"], "engine": "basalt", "format": "basalt",
                "source": repo, "files": ents, "primary": p.get("primary") or ents[0]["path"],
                "download_bytes": total, "requirements": req, "context": p["basalt"].get("context"),
                "output": p["basalt"].get("output", 8192), "basalt": p["basalt"],
                "default": bool(p.get("default")),
            }
            model["packs"].append(pack)
        # packs STQ de Qwen4
        if spec["id"] == "qwen4-35b-a3b":
            files = hf_repo_files(STQ_REPO, offline, basalt_dump)
            for pid, label, fname, vram, ctx, drafter in QWEN4_STQ:
                ent = file_entry(STQ_REPO, fname, offline, all_files=files)
                engine = {"kv": "nvfp4", "ple-io": "direct", "vram-reserve-mib": 1024, "ram-reserve-mib": 3072}
                if drafter:
                    engine["drafter"] = drafter
                req = R(vram, 32)
                req["disk_gb"] = disk_for(ent["size"])
                req["mode"] = "moe"
                model["packs"].append({
                    "id": pid, "label": label, "engine": "basalt", "format": "basalt-stq",
                    "source": STQ_REPO, "files": [ent], "primary": ent["path"],
                    "download_bytes": ent["size"], "requirements": req, "context": ctx, "output": 8192,
                    "basalt": {"context": ctx, "output": 8192, "engine": engine,
                               "model_options": {"reasoning-effort": "high", "vision": "off"}},
                })
        # packs automáticos (todos los .basalt de un repo)
        auto = spec.get("basalt_auto")
        if auto:
            files = hf_repo_files(auto["repo"], offline, basalt_dump)
            for f in sorted(files, key=lambda x: int(x.get("size") or 0)):
                name = f.get("path") or ""
                if not name.endswith(".basalt") or int(f.get("size") or 0) < 1_000_000_000:
                    continue
                label = name[:-len(".basalt")]
                if auto.get("prefix") and label.startswith(auto["prefix"]):
                    label = label[len(auto["prefix"]):]
                desc = (auto.get("info") or {}).get(label)
                gb = f["size"] / 1e9
                req = R(auto["vram"], auto["ram"](gb))
                req["disk_gb"] = disk_for(f["size"])
                req["mode"] = spec["model_type"]
                pid = "basalt-" + slug(label)
                model["packs"].append({
                    "id": pid, "label": desc or (label + " · Basalt"), "engine": "basalt",
                    "format": "basalt", "source": auto["repo"],
                    "files": [{"path": name, "size": int(f["size"]), "sha256": f.get("sha256")}],
                    "primary": name, "download_bytes": int(f["size"]), "requirements": req,
                    "context": auto["context"], "output": auto["output"],
                    "basalt": {"context": auto["context"], "output": auto["output"],
                               "engine": dict(auto["engine"]),
                               "model_options": {"reasoning-effort": "high", "vision": "off"}},
                })
        # ordenar: Basalt recomendado primero
        model["packs"].sort(key=lambda p: (0 if p.get("default") else 1, 0 if p["engine"] == "basalt" else 1,
                                           int(p.get("download_bytes") or 0)))


def add_gguf(models_by_id: dict, offline: bool) -> None:
    gguf_dump = None
    if DUMP_GGUF.is_file():
        gguf_dump = json.loads(DUMP_GGUF.read_text(encoding="utf-8"))
    for fam_id, repo, mtype in GGUF_REPOS:
        model = models_by_id.get(fam_id)
        if model is None:
            continue  # familia no presente en el catálogo base (se omite)
        try:
            if gguf_dump is not None and repo in gguf_dump:
                quants = gguf_dump[repo]
            elif offline:
                print("  · sin datos offline para", repo)
                continue
            else:
                quants = catalog.quants_from_hf(repo, mtype, limit=0)
        except Exception as e:  # repo ausente o red caída: no romper la build
            print(f"  · {repo}: {type(e).__name__}: {str(e)[:80]}")
            continue
        abliterated = "abliterated" in repo
        picked = pick_gguf_quants(quants, max_n=9 if abliterated else 7)
        for q in picked:
            size = int(q["download_bytes"] or 0)
            req = catalog.estimate_gguf(mtype, size)
            req["mode"] = mtype
            ctx = 32768 if size > 4.5e9 else 16384
            label = q["label"]
            # repos abliterated: se marca en el id y la etiqueta visible; format/quant quedan limpios
            shown = label + " abliterated" if abliterated and "abliterated" not in label.lower() else label
            pack = {
                "id": "gguf-" + slug(shown), "label": f"GGUF {shown} · llama.cpp", "engine": "llamacpp",
                "format": label, "source": repo,
                "files": [{"path": f["path"], "size": int(f.get("size") or 0), "sha256": f.get("sha256")}
                          for f in q["files"]],
                "primary": q["primary"], "download_bytes": size, "requirements": req,
                "context": ctx, "output": 8192, "quant": label,
            }
            model["packs"].append(pack)


def add_gguf_only(models_by_id: dict, offline: bool) -> None:
    gguf_dump = json.loads(DUMP_GGUF.read_text(encoding="utf-8")) if DUMP_GGUF.is_file() else None
    for spec in GGUF_ONLY_FAMILIES:
        repo = spec["repo"]
        try:
            if gguf_dump is not None and repo in gguf_dump:
                quants = gguf_dump[repo]
            elif offline:
                print("  · sin datos offline para", repo)
                continue
            else:
                quants = catalog.quants_from_hf(repo, spec["model_type"], limit=0)
        except Exception as e:
            print(f"  · {repo}: {type(e).__name__}: {str(e)[:80]}")
            continue
        model = {k: spec[k] for k in ("id", "family", "vendor", "license", "model_type", "params_b",
                                      "active_b", "notes", "links")}
        model["packs"] = []
        for q in pick_gguf_quants(quants, max_n=6):
            size = int(q["download_bytes"] or 0)
            req = catalog.estimate_gguf(spec["model_type"], size)
            req["mode"] = spec["model_type"]
            ctx = 32768 if size > 3.5e9 else 16384
            model["packs"].append({
                "id": "gguf-" + slug(q["label"]), "label": f"GGUF {q['label']} · llama.cpp", "engine": "llamacpp",
                "format": q["label"], "source": repo,
                "files": [{"path": f["path"], "size": int(f.get("size") or 0), "sha256": f.get("sha256")}
                          for f in q["files"]],
                "primary": q["primary"], "download_bytes": size, "requirements": req,
                "context": ctx, "output": 8192, "quant": q["label"],
            })
        # cuantización recomendada: la de Q4_K_M / UD-Q4_K_M si existe; si no, la mediana
        rec = next((p for p in model["packs"] if p["format"] in ("UD-Q4_K_M", "Q4_K_M", "UD-Q4_K_XL")), None)
        if rec is None and model["packs"]:
            rec = model["packs"][len(model["packs"]) // 2]
        if rec:
            rec["recommended"] = True
        model["packs"].sort(key=lambda p: int(p.get("download_bytes") or 0))
        models_by_id[spec["id"]] = model


def main() -> int:
    offline = "--offline" in sys.argv
    order = [s["id"] for s in BASALT] + [s["id"] for s in GGUF_ONLY_FAMILIES]
    models_by_id: dict[str, dict] = {}
    print("· Packs Basalt…")
    add_basalt(models_by_id, offline)
    print("· Packs GGUF en familias existentes…")
    add_gguf(models_by_id, offline)
    print("· Familias solo GGUF…")
    add_gguf_only(models_by_id, offline)
    models = [models_by_id[i] for i in order if i in models_by_id and models_by_id[i].get("packs")]
    # sanear: ids de pack únicos en todo el catálogo (el pack por defecto conserva su id corto)
    seen = set()
    for m in models:
        packs = []
        local = set()
        for p in m["packs"]:
            pid = p["id"]
            if not (m["id"] == "qwen4-35b-a3b" and pid == "nvfp4-basalt"):
                pid = m["id"] + "--" + pid
            if pid in seen or p["id"] in local:
                continue
            seen.add(pid)
            local.add(p["id"])
            p["id"] = pid
            packs.append(p)
        m["packs"] = packs
        if not any(p.get("default") for p in packs):
            for p in packs:
                if p["engine"] == "basalt":
                    p["default"] = True
                    break
    out = {"schema": 1, "generated": time.strftime("%Y-%m-%d"), "models": models}
    path = ROOT / "catalog" / "models.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    n_packs = sum(len(m["packs"]) for m in models)
    print(f"OK: {len(models)} modelos, {n_packs} packs -> {path} ({path.stat().st_size // 1024} KB)")
    for m in models:
        nb = sum(1 for p in m["packs"] if p["engine"] == "basalt")
        ng = len(m["packs"]) - nb
        print(f"  {m['id']:24s} basalt={nb:2d} gguf={ng}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
