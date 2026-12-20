"""Trabajos en segundo plano (descargas e instalaciones) lanzados por el panel.

Uso interno: python app/worker.py <job.json> (el panel escribe el trabajo en state/jobs/).
El progreso se publica en state/progress.json a través de app/installer.py.
"""
from __future__ import annotations

import contextlib
import logging
import logging.handlers
import os
import sys
import time
import traceback
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import catalog  # noqa: E402
import clients  # noqa: E402
import hardware  # noqa: E402
import installer  # noqa: E402
import runners  # noqa: E402
from as_core import (LOGS, STATE, file_lock, language, load_settings, read_json, save_json, utc)  # noqa: E402

LOG = logging.getLogger("AutoServerWorker")


def _setup_logging() -> None:
    LOG.setLevel(logging.INFO)
    LOGS.mkdir(parents=True, exist_ok=True)
    try:
        h = logging.handlers.RotatingFileHandler(str(LOGS / "worker.log"), maxBytes=524_288, backupCount=2,
                                                  encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
        LOG.addHandler(h)
        LOG.propagate = False
    except OSError:
        pass


JOB_FILE = STATE / "job.json"


def _update(job_id: str, **fields) -> None:
    cur = read_json(JOB_FILE, {}) or {}
    if cur.get("id") and cur.get("id") != job_id:
        return
    cur.update(fields)
    cur["updated"] = time.time()
    with contextlib.suppress(OSError):
        save_json(JOB_FILE, cur)


def run_job(job: dict) -> dict:
    op = job.get("op")
    args = job.get("args") or {}
    cfg = load_settings()
    lang = language(cfg)
    if op == "install_pack":
        return installer.install_pack(str(args.get("pack_id")), lang)
    if op == "install_hf_quant":
        return installer.install_hf_quant(str(args.get("repo")), str(args.get("quant_id")),
                                          model_type=args.get("model_type"), name=args.get("name"), lang=lang)
    if op == "install_engine":
        return installer.install_engine(str(args.get("engine")), lang)
    if op == "update_engine":
        return installer.update_engine(str(args.get("engine")), lang)
    if op == "install_client":
        return installer.install_client(str(args.get("client")), lang)
    if op == "update_client":
        return clients.maybe_update_portable(str(args.get("client")), lang, force=True)
    if op == "install_tool":
        if args.get("tool") == "cloudflared":
            return installer.install_cloudflared(lang)
        raise installer.InstallError("err.unknown")
    if op == "setup":
        # Prepara el motor y el modelo activos para dejar el servidor listo
        model, pack = runners.active_selection(cfg)
        engine = runners.engine_of(pack)
        out = {}
        out["engine"] = installer.install_engine(engine, lang)
        out["model"] = installer.install_pack(pack["id"], lang)
        return out
    raise installer.InstallError("err.unknown")


def main(argv: list[str]) -> int:
    _setup_logging()
    if len(argv) < 2:
        return 2
    job = read_json(Path(argv[1]), None)
    if not isinstance(job, dict) or not job.get("id"):
        return 2
    job_id = str(job["id"])
    lock = file_lock("job")
    if not lock.acquire(blocking=False):
        _update(job_id, status="error", error_key="err.busy", error=None, finished=time.time())
        return 3
    try:
        _update(job_id, status="running", pid=os.getpid(), started=time.time())
        LOG.info("Trabajo %s iniciado: %s %s", job_id, job.get("op"), job.get("args"))
        result = run_job(job)
        _update(job_id, status="done", finished=time.time(), result=_safe_result(result))
        LOG.info("Trabajo %s terminado", job_id)
        return 0
    except installer.InstallError as e:
        LOG.warning("Trabajo %s falló: %s %s", job_id, e.key, e.kw)
        installer.set_progress(task="job", target=job.get("op"), status="error", error=e.key, message=None)
        _update(job_id, status="error", finished=time.time(), error_key=e.key, error_kw=e.kw or {}, error=None)
        return 1
    except KeyboardInterrupt:
        _update(job_id, status="error", finished=time.time(), error_key="err.interrupted", error=None)
        return 130
    except Exception as e:
        LOG.error("Trabajo %s: error inesperado\n%s", job_id, traceback.format_exc(limit=6))
        installer.set_progress(task="job", target=job.get("op"), status="error", error=str(e)[:200], message=None)
        _update(job_id, status="error", finished=time.time(), error_key=None,
                error=f"{type(e).__name__}: {str(e)[:300]}")
        return 1
    finally:
        lock.release()


def _safe_result(result) -> dict:
    if not isinstance(result, dict):
        return {"value": str(result)[:200]}
    out = {}
    for k, v in result.items():
        if isinstance(v, (str, int, float, bool)) or v is None:
            out[k] = v
        elif isinstance(v, (list, tuple)):
            out[k] = [x for x in v if isinstance(x, (str, int, float, bool))][:50]
        elif isinstance(v, dict):
            out[k] = {kk: vv for kk, vv in list(v.items())[:20]
                      if isinstance(vv, (str, int, float, bool)) or vv is None}
    return out


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
