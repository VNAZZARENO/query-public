"""Jobs d'exécution en thread : le proxy du portail coupe à 120 s, la page interroge /api/jobs/{id}."""
from __future__ import annotations

import logging
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from config import settings
from . import acces, catalog, engine
from .provenance import SourceError
from .schema import Query
from .steps import StepError

log = logging.getLogger("query.jobs")
_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="query-job")
_JOBS: dict[str, dict] = {}
_RESULTS: dict[str, engine.Result] = {}
_LOCK = threading.Lock()

DTYPE_LABEL = {"f": "float", "i": "int", "u": "int", "b": "bool", "M": "date"}


def _dtype_label(s: pd.Series) -> str:
    if isinstance(s.dtype, pd.StringDtype) or s.dtype == object:
        return "str"
    if str(s.dtype) in ("Int64", "Int32"):
        return "int"
    if str(s.dtype) == "boolean":
        return "bool"
    if str(s.dtype) in ("Float64", "Float32"):
        return "float"
    return DTYPE_LABEL.get(s.dtype.kind, "str")


def _jsonable(v):
    if v is None or v is pd.NA or v is pd.NaT:
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return None if np.isnan(v) else float(v)
    if isinstance(v, (pd.Timestamp,)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, (np.bool_,)):
        return bool(v)
    return v


def preview(df: pd.DataFrame, limit: int) -> tuple[list[dict], list[list]]:
    columns = [{"name": str(c), "dtype": _dtype_label(df[c])} for c in df.columns]
    rows = [[_jsonable(v) for v in row] for row in df.head(limit).itertuples(index=False, name=None)]
    return columns, rows


def _work(job_id: str, fn) -> None:
    t0 = time.perf_counter()
    with _LOCK:
        _JOBS[job_id]["status"] = "running"
    try:
        fields = fn(job_id)
        with _LOCK:
            _JOBS[job_id].update(status="partial" if fields.get("warnings") else "done", **fields)
    except acces.AccesVerrouille as e:       # jeton expiré en cours de route : la page redemande le mot de passe
        with _LOCK:
            _JOBS[job_id].update(status="error", error=str(e), error_code=acces.CODE)
    except (SourceError, StepError, ValueError) as e:
        with _LOCK:
            _JOBS[job_id].update(status="error", error=str(e))
    except Exception as e:  # bug : on le journalise entier, on rend un message court
        if _JOBS[job_id]["protection"]:      # le message d'une exception peut citer une valeur : lieu de l'erreur seulement
            lieu = traceback.extract_tb(e.__traceback__)[-1]
            log.error("job %s (données protégées) : %s, %s:%s", job_id, type(e).__name__, lieu.filename, lieu.lineno)
        else:
            log.error("job %s : %s\n%s", job_id, e, traceback.format_exc())
        with _LOCK:
            _JOBS[job_id].update(status="error", error=f"erreur interne : {type(e).__name__} : {e}")
    finally:
        with _LOCK:
            _JOBS[job_id]["elapsed_s"] = round(time.perf_counter() - t0, 2)


def submit_task(name: str, fn, as_of: str = "", protection=()) -> str:
    """Lance `fn(job_id)` en thread et rend l'identifiant du job. `fn` rend les champs du job (dont « warnings » :
    non vide = statut partial) ; SourceError, StepError et ValueError deviennent le message d'erreur du job.
    `protection` : protections des données lues ; les routes ne rendent un job protégé qu'avec un jeton."""
    purge()
    job_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _JOBS[job_id] = {"job_id": job_id, "status": "queued", "created_at": time.time(), "name": name,
                         "as_of": as_of, "warnings": [], "warning_blocks": [], "provenance": [], "columns": [], "rows": [],
                         "n_rows": 0, "error": None, "elapsed_s": None, "rows_after": [], "branch_rows": {},
                         "error_code": None, "protection": list(protection)}
    _POOL.submit(acces.dans_contexte(_work, job_id, fn))
    return job_id


def submit(query: Query, no_cache: bool = False) -> str:
    def fn(job_id: str) -> dict:
        result = engine.run(query, no_cache=no_cache)
        columns, rows = preview(result.df, settings.preview_rows)
        with _LOCK:
            _RESULTS[job_id] = result
        return dict(warnings=result.warnings, warning_blocks=result.warning_blocks,
                    provenance=[p.to_dict() for p in result.provenance], columns=columns, rows=rows,
                    n_rows=int(len(result.df)), rows_after=result.rows_after, branch_rows=result.branch_rows)
    return submit_task(query.name, fn, query.as_of, catalog.protections(query))


def get(job_id: str) -> dict | None:
    with _LOCK:
        j = _JOBS.get(job_id)
        if j and j["status"] in ("queued", "running") and time.time() - j["created_at"] > settings.job_timeout_s:
            j.update(status="error", error=f"délai dépassé ({settings.job_timeout_s} s)")
        return dict(j) if j else None


def get_result(job_id: str) -> engine.Result | None:
    with _LOCK:
        return _RESULTS.get(job_id)


def purge() -> None:
    limit = time.time() - settings.job_ttl_s
    with _LOCK:
        for k in [k for k, j in _JOBS.items() if j["created_at"] < limit]:
            _JOBS.pop(k, None)
            _RESULTS.pop(k, None)
